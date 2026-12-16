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


class LdPlayer(unittest.TestCase):
    """雷電＝protocol B（12/16 在 LDPlayer 14 上真的錄到的觸控事件）。"""

    def test_parse_real_protocol_b(self):
        with open(os.path.join(FIX, "getevent_ldplayer_b.txt"), encoding="utf-8") as f:
            m = M.parse_getevent(f.read().splitlines(), 1599, 899)
        self.assertEqual([a.kind for a in m.actions], ["tap", "tap", "tap"])
        self.assertEqual([(a.x, a.y) for a in m.actions], [(0x173, 0x2DF), (0x8A, 0x1EF), (0x73, 0x2DB)])
        self.assertAlmostEqual(m.actions[1].t, 0.993, places=3)
        self.assertAlmostEqual(m.actions[0].dur, 0.098, places=3)
        self.assertEqual(m.to_work(0x173, 0x2DF), (297, 589))
        self.assertEqual(m.actions[2].path, [])            # 動了 3 px 還是點擊

    def test_parse_b_swipe_keeps_unchanged_axis(self):
        def e(ts, code, val):
            typ = {"BTN_TOUCH": "EV_KEY", "SYN_REPORT": "EV_SYN"}.get(code, "EV_ABS")
            return f"[{ts:14.6f}] {typ:12} {code:20} {val}"
        lines = [e(10.0, "ABS_MT_TRACKING_ID", "00000001"), e(10.0, "BTN_TOUCH", "DOWN"),
                 e(10.0, "ABS_MT_POSITION_X", "00000064"), e(10.0, "ABS_MT_POSITION_Y", "000000c8"),
                 e(10.0, "SYN_REPORT", "00000000"),
                 e(10.1, "ABS_MT_POSITION_X", "00000190"), e(10.1, "SYN_REPORT", "00000000"),       # 只送 X
                 e(10.2, "ABS_MT_SLOT", "00000001"), e(10.2, "ABS_MT_TRACKING_ID", "00000002"),     # 第二指：不理
                 e(10.2, "ABS_MT_POSITION_X", "00000005"), e(10.2, "SYN_REPORT", "00000000"),
                 e(10.3, "ABS_MT_SLOT", "00000000"), e(10.3, "ABS_MT_TRACKING_ID", "ffffffff"),
                 e(10.3, "BTN_TOUCH", "UP"), e(10.3, "SYN_REPORT", "00000000")]
        m = M.parse_getevent(lines, 1599, 899)
        self.assertEqual(len(m.actions), 1)
        a = m.actions[0]
        self.assertEqual((a.kind, a.x, a.y, a.x2, a.y2), ("swipe", 100, 200, 400, 200))
        self.assertAlmostEqual(a.dur, 0.3, places=3)

    def test_touch_device_and_protocol(self):
        with open(os.path.join(FIX, "getevent_p_ldplayer.txt"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(M.find_touch_device(text), ("/dev/input/event4", 1599, 899))
        self.assertTrue(M.touch_is_protocol_b(text, "/dev/input/event4"))
        self.assertFalse(M.touch_is_protocol_b(GETEVENT_P, "/dev/input/event4"))      # BlueStacks＝A

    def _pipe(self, **kw):
        sent = []

        class P:
            def __init__(self, *a, **k):
                self.stdin = self

            def write(self, b):
                sent.append(b.decode("ascii"))

            def flush(self):
                pass
        return M.TouchPipe("adb", "s", "/dev/input/event4", popen=P, **kw), sent

    @staticmethod
    def _events(cmd):
        """printf '\\ooo…' > dev 裡的位元組 → [(type, code, value)]。"""
        out = []
        for part in cmd.split("printf '")[1:]:
            octs = part.split("'")[0].split("\\")[1:]
            data = bytes(int(o, 8) for o in octs)
            for k in range(0, len(data), 24):
                ev = data[k:k + 24]
                out.append((int.from_bytes(ev[16:18], "little"), int.from_bytes(ev[18:20], "little"),
                            int.from_bytes(ev[20:24], "little", signed=True)))
        return out

    def test_pipe_b_tap_and_scaling(self):
        pipe, sent = self._pipe(proto_b=True, src_max=(32767, 32767), dst_max=(1599, 899))
        pipe.tap(16384, 16384)
        ev = self._events(sent[0])
        self.assertEqual(ev[:6], [(3, 0x2F, 0), (3, 0x39, 1), (1, 0x14A, 1), (3, 0x35, 800), (3, 0x36, 450), (0, 0, 0)])
        self.assertEqual(ev[6:], [(3, 0x2F, 0), (3, 0x39, -1), (1, 0x14A, 0), (0, 0, 0)])
        pipe.tap(0, 0)
        self.assertEqual(self._events(sent[1])[1], (3, 0x39, 2))          # 每次按下換一個 tracking id

    def test_pipe_b_swipe_moves_without_new_touch(self):
        pipe, sent = self._pipe(proto_b=True)
        pipe.swipe([(0.0, 10, 20), (0.1, 30, 20)], 0.2)
        ev = self._events(sent[0])
        self.assertEqual(sum(1 for e in ev if e[:2] == (3, 0x39)), 2)          # 只有按下、放開兩次
        self.assertIn((3, 0x35, 30), ev)

    def test_pipe_a_unchanged(self):
        pipe, sent = self._pipe()
        pipe.tap(18074, 14591)
        self.assertEqual(self._events(sent[0]), self._events(f"printf '{M._printf(M._down(18074, 14591), 'd').split(chr(39))[1]}' > d")
                         + self._events(f"printf '{M._printf(M._up(), 'd').split(chr(39))[1]}' > d"))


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


def raw(x, y):
    """1280×720 工作座標 → 觸控原始座標（0～32767）。"""
    return round(x * 32767 / 1280), round(y * 32767 / 720)


def macro3(expect=("any", "any", "any"), pts=((100, 100), (200, 200), (300, 300))):
    return M.Macro("t", 32767, 32767, [M.Action(t, "tap", x, y, expect=e)
                                       for t, (x, y), e in zip((0.0, 0.5, 1.5), pts, expect)])


def player(screens, opts, macro=None, find_panel=None):
    c = Clock()
    dev, pipe = FakeDev(screens), FakePipe(c)
    p = M.Player(dev, pipe, macro or macro3(), opts, log=lambda s: None, stop_event=threading.Event(),
                 sleep=c.sleep, now=c.now, find_panel=find_panel)
    return p, dev, pipe, c


def one_tap(x, y, expect="any"):
    rx, ry = raw(x, y)
    return M.Macro("t", 32767, 32767, [M.Action(0.0, "tap", rx, ry, expect=expect)])


def play_once(screens, macro, **kw):
    p, dev, pipe, c = player(screens, M.PlayOptions(max_rounds=1, **kw), macro)
    with self_raises() as cm:
        p.run()
    return p, dev, pipe, cm


class self_raises:
    """with 區塊裡一定要丟 StopPlay（播完／暫停都是用 StopPlay 結束）。"""

    def __enter__(self):
        return self

    def __exit__(self, typ, val, tb):
        assert typ is M.StopPlay, f"expected StopPlay, got {typ}"
        self.reason = val.reason
        return True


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

    def test_taps_exact_recorded_raw_coordinates(self):
        """12/07 使用者：重播要點在我錄的同一個位置。送出去的就是錄到的原始座標，不換算。"""
        p, dev, pipe, _ = player(["map_idle"], M.PlayOptions(max_rounds=1))
        with self.assertRaises(M.StopPlay):
            p.run()
        self.assertEqual([(s[1], s[2]) for s in pipe.sent], [(100, 100), (200, 200), (300, 300)])

    def test_speedup_popup_skips_without_tapping_elsewhere(self):
        """使用者：絕對禁止點加速，也不要點到別的地方。小視窗上的那一下不點，也不會改點外面去關它。"""
        p, dev, pipe, _ = player(["map_idle", "popup_recall_speedup_1207", "map_idle"], M.PlayOptions(max_rounds=1))
        with self.assertRaises(M.StopPlay):
            p.run()
        self.assertEqual([s[1] for s in pipe.sent], [100, 300])
        self.assertEqual(dev.taps, [])
        self.assertEqual(p.skipped, 1)

    def test_popup_tap_outside_popup_is_kept(self):
        """錄的那一下本來就在小視窗外面（右邊地圖）：照點（跟使用者自己點一樣，會順便關掉小視窗）。"""
        _, dev, pipe, _ = play_once(["popup_recall_speedup_1207"], one_tap(1000, 600))
        self.assertEqual(len(pipe.sent), 1)
        self.assertEqual(dev.taps, [])
        _, _, pipe, _ = play_once(["popup_recall_speedup_1207"], one_tap(630, 260))   # 加速鈕
        self.assertEqual(pipe.sent, [])

    def test_popup_that_stays_open_pauses(self):
        m = M.Macro("t", 32767, 32767, [M.Action(0.0, "tap", *raw(630, 260))])
        p, dev, pipe, c = player(["popup_recall_speedup_1207"], M.PlayOptions(round_wait=5.0), m)
        with self.assertRaises(M.StopPlay) as cm:
            p.run()
        self.assertIn("小視窗", cm.exception.reason)
        self.assertEqual(pipe.sent, [])
        self.assertEqual(dev.taps, [])

    def test_attack_dialog_is_tapped(self):
        """進攻視窗（大卡片＋進攻鈕）是正常要點的畫面，不能當成小視窗擋掉。"""
        p, dev, pipe, _ = player(["dialog_team1_others_busy_1207"], M.PlayOptions(max_rounds=1))
        with self.assertRaises(M.StopPlay):
            p.run()
        self.assertEqual(len(pipe.sent), 3)
        self.assertEqual(dev.taps, [])

    def test_mail_is_skipped_not_closed(self):
        """戰鬥信件：那一下不點，也不自己去按 X（使用者：不要點到其他地方）。"""
        p, dev, pipe, _ = player(["mail_battle_report_1207", "map_idle"], M.PlayOptions(max_rounds=1))
        with self.assertRaises(M.StopPlay):
            p.run()
        self.assertEqual(dev.taps, [])
        self.assertEqual(len(pipe.sent), 2)

    def test_mail_that_stays_open_pauses(self):
        p, dev, pipe, _ = player(["mail_battle_report_1207"], M.PlayOptions(round_wait=2.0))
        with self.assertRaises(M.StopPlay) as cm:
            p.run()
        self.assertIn("信件", cm.exception.reason)
        self.assertEqual(pipe.sent, [])
        self.assertEqual(dev.taps, [])

    def test_waits_for_expected_screen(self):
        """錄的時候這一下前是進攻視窗：重播先等它出現才點（淡入中的那幾張不點）。"""
        m = macro3(expect=("any", "dialog", "any"))
        p, dev, pipe, c = player(["map_idle", "map_fading_1207", "map_fading_1207", "dialog_team1_others_busy_1207"],
                                 M.PlayOptions(max_rounds=1), m)
        with self.assertRaises(M.StopPlay):
            p.run()
        self.assertEqual(len(pipe.sent), 3)
        self.assertEqual(p.skipped, 0)

    def test_expected_screen_never_shows_skips(self):
        """等不到面板／進攻視窗：這一下不點（以前會照點，點到地圖上別的格子）。"""
        m = macro3(expect=("any", "panel", "dialog"))
        p, dev, pipe, c = player(["map_idle"], M.PlayOptions(max_rounds=1), m)
        with self.assertRaises(M.StopPlay):
            p.run()
        self.assertEqual([s[1] for s in pipe.sent], [100])
        self.assertEqual(p.skipped, 2)
        self.assertEqual(dev.taps, [])

    def test_minutes_limit(self):
        p, _, pipe, _ = player(["map_idle"], M.PlayOptions(max_minutes=0.1, round_wait=1.0))
        with self.assertRaises(M.StopPlay) as cm:
            p.run()
        r = cm.exception.reason
        self.assertTrue("分鐘" in r or "minutes" in r, r)
        self.assertGreater(p.rounds, 1)


class PanelTaps(unittest.TestCase):
    """面板上只准點紅色「攻擊」本身；點面板外面（關面板）照點。"""

    def test_red_attack_is_tapped(self):
        _, _, pipe, _ = play_once(["gate_zh_declared_attack_1207"], one_tap(985, 500, "panel"))
        self.assertEqual(len(pipe.sent), 1)

    def test_cancel_declaration_is_never_tapped(self):
        _, _, pipe, _ = play_once(["gate_zh_declared_attack_1207"], one_tap(850, 503, "panel"))
        self.assertEqual(pipe.sent, [])

    def test_tap_outside_panel_is_kept(self):
        _, _, pipe, _ = play_once(["gate_zh_declared_attack_1207"], one_tap(300, 600))
        self.assertEqual(len(pipe.sent), 1)

    def test_grey_attack_and_declare_war_are_not_tapped(self):
        _, _, pipe, _ = play_once(["gate_zh_declared_pending_1207"], one_tap(1010, 450, "panel"))
        self.assertEqual(pipe.sent, [])
        _, _, pipe, _ = play_once(["panel_zh_protected"], one_tap(1010, 546, "panel"))
        self.assertEqual(pipe.sent, [])

    def test_other_players_city_panel_is_not_tapped(self):
        """別人主城的面板也有紅色 Attack：不是城堡／關口面板，點在面板上的一律不點。"""
        _, _, pipe, _ = play_once(["other_city"], one_tap(950, 300))
        self.assertEqual(pipe.sent, [])
        _, _, pipe, _ = play_once(["other_city"], one_tap(200, 600))
        self.assertEqual(len(pipe.sent), 1)


class DurabilityStop(unittest.TestCase):
    """12/07 使用者：重播時耐久度到預設的數字就自動暫停。每次要按攻擊前讀面板，連讀兩張確認。"""

    def test_stops_at_limit_before_tapping(self):
        p, _, pipe, cm = play_once(["gate_zh_declared_attack_1207"], one_tap(985, 500, "panel"), stop_at=2_000_000_000)
        self.assertEqual(pipe.sent, [])
        self.assertIn("停手線", cm.reason)
        self.assertEqual(p.durability, 1_800_000_000)

    def test_above_limit_keeps_playing(self):
        _, _, pipe, _ = play_once(["gate_zh_declared_attack_1207"], one_tap(985, 500, "panel"), stop_at=300_000_000)
        self.assertEqual(len(pipe.sent), 1)

    def test_wall_down_stops_even_without_limit(self):
        _, _, pipe, cm = play_once(["panel_en_wall_down"], one_tap(1011, 521, "panel"))
        self.assertEqual(pipe.sent, [])
        self.assertTrue("已破" in cm.reason or "broken" in cm.reason, cm.reason)

    def test_one_misread_does_not_stop(self):
        """OCR 偶爾少讀一位數：第一張讀到 1.8 億、第二張 18 億 → 不停，照點。"""
        real = V.find_castle_panel(load("gate_zh_declared_attack_1207"))
        vals = iter([180_000_000, 1_800_000_000])

        def fake(img):
            p = V.find_castle_panel(img)
            if p is not None:
                p.durability = next(vals)
            return p
        p, dev, pipe, c = player(["gate_zh_declared_attack_1207"], M.PlayOptions(max_rounds=1, stop_at=300_000_000),
                                 one_tap(*real.button_xy, "panel"), find_panel=fake)
        with self.assertRaises(M.StopPlay) as cm:
            p.run()
        self.assertNotIn("停手線", cm.exception.reason)
        self.assertEqual(len(pipe.sent), 1)

    def test_progress_reports_durability(self):
        seen = []
        c = Clock()
        dev, pipe = FakeDev(["gate_zh_declared_attack_1207"]), FakePipe(c)
        p = M.Player(dev, pipe, one_tap(985, 500, "panel"), M.PlayOptions(max_rounds=1), log=lambda s: None,
                     stop_event=threading.Event(), sleep=c.sleep, now=c.now,
                     on_progress=lambda r, t, d: seen.append((r, t, d)))
        with self.assertRaises(M.StopPlay):
            p.run()
        self.assertEqual(seen, [(1, 1, 1_800_000_000)])


class Expectations(unittest.TestCase):
    def test_assign_from_frames(self):
        acts = [M.Action(0.0, "tap", 1, 1, dur=0.08), M.Action(0.6, "tap", 1, 1, dur=0.08),
                M.Action(1.2, "tap", 1, 1, dur=0.08), M.Action(1.5, "tap", 1, 1, dur=0.08)]
        press = [10.0, 10.6, 11.2, 11.5]
        frames = [(9.5, "map"), (10.1, "panel"),            # 10.1 太靠近第 1 下（殘影）不算
                  (10.4, "panel"),                          # 第 2 下前 → panel
                  (10.9, "dialog"),                         # 第 3 下前 → dialog
                  (11.35, "dialog")]                        # 第 4 下：上一下 11.2 放開後 0.2 秒內，不算 → any
        M.assign_expectations(acts, press, frames)
        self.assertEqual([a.expect for a in acts], ["any", "panel", "dialog", "any"])

    def test_clock_offset_uses_least_delayed_line(self):
        lines = [(105.30, ev(100.0, "SYN_REPORT")), (105.31, ev(100.2, "SYN_REPORT")), (105.9, ev(100.5, "SYN_REPORT"))]
        self.assertAlmostEqual(M.clock_offset(lines), 5.11, places=3)

    def test_expect_survives_save_load(self):
        import tempfile
        m = macro3(expect=("any", "panel", "dialog"))
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "m.json")
            m.save(path)
            self.assertEqual([a.expect for a in M.Macro.load(path).actions], ["any", "panel", "dialog"])

    def test_old_macro_without_expect_loads(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "old.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"name": "old", "max_x": 32767, "max_y": 32767,
                           "actions": [{"t": 0, "kind": "tap", "x": 1, "y": 2, "x2": 0, "y2": 0, "dur": 0.1, "path": []}]}, f)
            self.assertEqual(M.Macro.load(path).actions[0].expect, "any")

    def test_parse_sets_origin(self):
        lines = touch(50.0, [(50.0, 1000, 1000)], 50.08) + touch(50.5, [(50.5, 2000, 2000)], 50.6)
        m = M.parse_getevent(lines)
        self.assertAlmostEqual(m.origin, 50.0)
        self.assertEqual(len(m.actions), 2)

    def test_screen_states(self):
        self.assertEqual(M.screen_state(load("map_idle")), "map")
        self.assertEqual(M.screen_state(load("gate_zh_declared_attack_1207")), "panel")
        self.assertEqual(M.screen_state(load("dialog_team1")), "dialog")
        self.assertEqual(M.screen_state(load("popup_recall_speedup_1207")), "popup")
        self.assertEqual(M.screen_state(load("mail_battle_report_1207")), "mail")
        self.assertEqual(M.screen_state(load("panel_zh_protected")), "panel")     # 不能被當成進攻視窗


if __name__ == "__main__":
    unittest.main()
