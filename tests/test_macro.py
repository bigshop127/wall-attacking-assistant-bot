"""錄製／重播腳本（macro.py）測試：解析 getevent、觸控事件編碼、重播節奏與安全檢查（不碰真的模擬器）。"""
import os
import sys
import threading
import unittest

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import macro as M  # noqa: E402
import vision as V  # noqa: E402

FIX = os.path.join(HERE, "fixtures")


def load(name):
    return np.asarray(Image.open(os.path.join(FIX, name + ".webp")).convert("RGB"))


def ev(ts, code, val=0):
    typ = "EV_ABS" if code.startswith("ABS") else "EV_SYN"
    return f"[{ts:14.6f}] {typ:12} {code:20} {val:08x}"


def touch(ts, pts, up):
    """一次按下：pts＝[(時間, x, y)…]，up＝放開時間。"""
    out = []
    for t, x, y in pts:
        out += [ev(t, "ABS_MT_POSITION_X", x), ev(t, "ABS_MT_POSITION_Y", y), ev(t, "SYN_MT_REPORT"), ev(t, "SYN_REPORT")]
    out += [ev(up, "SYN_MT_REPORT"), ev(up, "SYN_REPORT")]
    return out


GETEVENT_P = """add device 1: /dev/input/event6
  name:     "Android Power Button"
add device 4: /dev/input/event4
  name:     "BlueStacks Virtual Touch"
  events:
    ABS (0003): ABS_MT_POSITION_X     : value 0, min 0, max 32767, fuzz 0, flat 0, resolution 0
                ABS_MT_POSITION_Y     : value 0, min 0, max 32767, fuzz 0, flat 0, resolution 0
add device 5: /dev/input/event5
  name:     "VirtualBox mouse integration"
"""


class Parse(unittest.TestCase):
    def test_taps_and_swipe(self):
        lines = (touch(100.0, [(100.0, 18074, 14591)], 100.08)
                 + touch(100.58, [(100.58, 12788, 20613)], 100.65)
                 + touch(101.5, [(101.5, 10000, 10000), (101.6, 15000, 10000), (101.7, 20000, 10000)], 101.75))
        m = M.parse_getevent(lines)
        self.assertEqual([a.kind for a in m.actions], ["tap", "tap", "swipe"])
        self.assertAlmostEqual(m.actions[1].t, 0.58, places=3)
        self.assertEqual(m.to_work(m.actions[0].x, m.actions[0].y), (706, 321))     # 12/06 錄影第一下
        sw = m.actions[2]
        self.assertEqual((sw.x, sw.x2), (10000, 20000))
        self.assertAlmostEqual(sw.dur, 0.25, places=3)
        self.assertEqual(len(sw.path), 3)

    def test_save_load_roundtrip(self):
        import tempfile
        m = M.parse_getevent(touch(5.0, [(5.0, 100, 200)], 5.05) + touch(6.0, [(6.0, 300, 400)], 6.05), name="x")
        p = os.path.join(tempfile.mkdtemp(), "x.json")
        m.save(p)
        m2 = M.Macro.load(p)
        self.assertEqual([(a.t, a.x, a.y) for a in m2.actions], [(a.t, a.x, a.y) for a in m.actions])

    def test_find_touch_device(self):
        self.assertEqual(M.find_touch_device(GETEVENT_P), ("/dev/input/event4", 32767, 32767))


class Encode(unittest.TestCase):
    def test_down_up_events(self):
        d = M._down(18074, 14591)
        self.assertEqual(len(d), 4 * 24)
        typ, code, val = (int.from_bytes(d[16:18], "little"), int.from_bytes(d[18:20], "little"),
                          int.from_bytes(d[20:24], "little"))
        self.assertEqual((typ, code, val), (3, 0x35, 18074))
        self.assertEqual(M._up(), M._ev(0, 2, 0) + M._ev(0, 0, 0))

    def test_printf_is_octal_only(self):
        cmd = M._printf(M._down(1, 2), "/dev/input/event4")
        body = cmd.split("'")[1]
        self.assertTrue(all(ch in "\\01234567" for ch in body))


class FakeDev:
    def __init__(self, screens):
        self.screens = screens          # 依序回傳的畫面名稱（用完就一直回最後一張）
        self.taps = []
        self.n = 0

    def screenshot(self):
        name = self.screens[min(self.n, len(self.screens) - 1)]
        self.n += 1
        return load(name)

    def tap(self, x, y):
        self.taps.append((x, y))


class FakePipe:
    def __init__(self, clock):
        self.clock = clock
        self.sent = []

    def tap(self, x, y, hold=M.TAP_HOLD):
        self.sent.append(("tap", x, y, round(self.clock.t, 3)))

    def swipe(self, path, dur):
        self.sent.append(("swipe", path[0][1], path[0][2], round(self.clock.t, 3)))


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


class NoWatch(M.DurabilityWatch):
    def __init__(self, reason=None):
        self.reason = reason
        self.durability = None

    def feed(self, img):
        pass

    def close(self):
        pass


def macro3():
    return M.Macro("t", 32767, 32767, [M.Action(0.0, "tap", 100, 100), M.Action(0.5, "tap", 200, 200),
                                       M.Action(1.5, "tap", 300, 300)])


def player(screens, opts, watch=None):
    c = Clock()
    dev, pipe = FakeDev(screens), FakePipe(c)
    p = M.Player(dev, pipe, macro3(), opts, log=lambda s: None, stop_event=threading.Event(),
                 sleep=c.sleep, now=c.now, watch=watch or NoWatch())
    return p, dev, pipe, c


class Play(unittest.TestCase):
    def test_recorded_timing_and_rounds(self):
        p, dev, pipe, c = player(["map_idle"], M.PlayOptions(max_rounds=2, round_wait=3.0))
        with self.assertRaises(M.StopPlay):
            p.run()
        times = [s[3] for s in pipe.sent]
        self.assertEqual(len(times), 6)
        self.assertAlmostEqual(times[1] - times[0], 0.5, places=2)
        self.assertAlmostEqual(times[2] - times[1], 1.0, places=2)
        self.assertAlmostEqual(times[3] - times[2], 3.0, places=2)      # 每輪播完等 3 秒
        self.assertEqual(dev.taps, [])

    def test_speed_and_fixed(self):
        p, _, pipe, _ = player(["map_idle"], M.PlayOptions(max_rounds=1, speed=2.0))
        with self.assertRaises(M.StopPlay):
            p.run()
        t = [s[3] for s in pipe.sent]
        self.assertAlmostEqual(t[2] - t[0], 0.75, places=2)
        p, _, pipe, _ = player(["map_idle"], M.PlayOptions(max_rounds=1, mode="fixed", interval=0.3))
        with self.assertRaises(M.StopPlay):
            p.run()
        t = [s[3] for s in pipe.sent]
        self.assertAlmostEqual(t[2] - t[0], 0.6, places=2)

    def test_speedup_popup_is_closed_not_tapped(self):
        """使用者：絕對禁止點加速。小視窗出現時這一下不點，改點外面關掉。"""
        p, dev, pipe, _ = player(["map_idle", "popup_recall_speedup_1207", "map_idle"], M.PlayOptions(max_rounds=1))
        with self.assertRaises(M.StopPlay):
            p.run()
        self.assertEqual([s[1] for s in pipe.sent], [100, 300])
        self.assertEqual(dev.taps, [M.CLOSE_DIALOG])
        self.assertEqual(p.skipped, 1)

    def test_attack_dialog_is_tapped(self):
        """進攻視窗（大卡片＋進攻鈕）是正常要點的畫面，不能當成小視窗擋掉。"""
        p, dev, pipe, _ = player(["dialog_team1_others_busy_1207"], M.PlayOptions(max_rounds=1))
        with self.assertRaises(M.StopPlay):
            p.run()
        self.assertEqual(len(pipe.sent), 3)
        self.assertEqual(dev.taps, [])

    def test_mail_is_closed(self):
        p, dev, pipe, _ = player(["mail_battle_report_1207", "map_idle"], M.PlayOptions(max_rounds=1))
        with self.assertRaises(M.StopPlay):
            p.run()
        self.assertEqual(dev.taps, [V.MAIL_CLOSE])
        self.assertEqual(len(pipe.sent), 2)

    def test_durability_stop(self):
        p, _, pipe, _ = player(["map_idle"], M.PlayOptions(), watch=NoWatch("耐久度到了"))
        with self.assertRaises(M.StopPlay) as cm:
            p.run()
        self.assertIn("耐久度", cm.exception.reason)
        self.assertEqual(pipe.sent, [])

    def test_minutes_limit(self):
        p, _, pipe, _ = player(["map_idle"], M.PlayOptions(max_minutes=0.1, round_wait=1.0))
        with self.assertRaises(M.StopPlay) as cm:
            p.run()
        r = cm.exception.reason
        self.assertTrue("分鐘" in r or "minutes" in r, r)
        self.assertGreater(p.rounds, 1)


class Watch(unittest.TestCase):
    class P:
        def __init__(self, d, zero=False):
            self.durability, self.wall_down, self.button, self.kind = d, zero, "red", "gate"

    def test_two_low_readings_stop(self):
        vals = iter([self.P(400_000_000), self.P(290_000_000), self.P(280_000_000)])
        w = M.DurabilityWatch(300_000_000, lambda s: None, find_panel=lambda img: next(vals))
        try:
            w.check(None)
            w.check(None)
            self.assertIsNone(w.reason)
            w.check(None)
            self.assertIsNotNone(w.reason)
        finally:
            w.close()

    def test_zero_twice_stops_even_without_limit(self):
        vals = iter([self.P(0, True), self.P(0, True)])
        w = M.DurabilityWatch(0, lambda s: None, find_panel=lambda img: next(vals))
        try:
            w.check(None)
            w.check(None)
            self.assertIsNotNone(w.reason)
        finally:
            w.close()


if __name__ == "__main__":
    unittest.main()
