"""圈選畫面模式（screen_io）的離線測試：抓圖與點擊都換成假的，不動真滑鼠（兩個輔助器共用，正本在 Merry-Merge-Assistant）。"""
from __future__ import annotations

import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.dirname(HERE)):
    if os.path.exists(os.path.join(_p, "screen_io.py")) and _p not in sys.path:
        sys.path.insert(0, _p)

import screen_io as S  # noqa: E402
from adb_io import AdbError  # noqa: E402


def dev_for(region, clicks=None, keys=None, frame=None):
    grabbed = []

    def grab(l, t, w, h):
        grabbed.append((l, t, w, h))
        return frame if frame is not None else np.zeros((h, w, 3), np.uint8)
    d = S.ScreenDevice(region, grab=grab, click=lambda x, y: clicks.append((x, y)) if clicks is not None else None,
                       key=lambda vk, ext: keys.append((vk, ext)) if keys is not None else None)
    d.grabbed = grabbed
    return d


class ScreenDeviceTests(unittest.TestCase):
    def test_needs_region(self):
        with self.assertRaises(S.ScreenError):
            S.ScreenDevice(None)
        with self.assertRaises(AdbError):                      # bot 的錯誤處理靠這個
            S.ScreenDevice({"left": 0, "top": 0, "width": 10, "height": 10})

    def test_screenshot_resized_to_work_size(self):
        d = dev_for(S.make_region(100, 50, 1920, 1080))
        img = d.screenshot()
        self.assertEqual(img.shape, (720, 1280, 3))
        self.assertEqual(d.grabbed[-1], (100, 50, 1920, 1080))
        self.assertEqual(d.dev_size, (1920, 1080))

    def test_screenshot_exact_size_not_resized(self):
        frame = np.full((720, 1280, 3), 7, np.uint8)
        d = dev_for(S.make_region(0, 0, 1280, 720), frame=frame)
        self.assertIs(d.screenshot(), frame)

    def test_tap_maps_work_coords_to_screen(self):
        clicks = []
        d = dev_for(S.make_region(200, 100, 1920, 1080), clicks)
        d.tap(640, 360)
        d.tap(0, 0)
        d.tap(1279, 719)
        self.assertEqual(clicks[0], (200 + 960, 100 + 540))
        self.assertEqual(clicks[1], (200, 100))
        self.assertEqual(clicks[2], (200 + round(1279 * 1.5), 100 + round(719 * 1.5)))

    def test_tap_negative_origin_second_monitor(self):
        clicks = []
        d = dev_for(S.make_region(-1920, 0, 1280, 720), clicks)
        d.tap(100, 200)
        self.assertEqual(clicks, [(-1820, 200)])

    def test_tap_clamped_inside_area(self):
        clicks = []
        d = dev_for(S.make_region(0, 0, 1280, 720), clicks)
        d.tap(5000, -5)
        self.assertEqual(clicks, [(1279, 0)])

    def test_keys_and_text(self):
        keys = []
        d = dev_for(S.make_region(0, 0, 1280, 720), keys=keys)
        d.keys(123, 67, 67)
        d.text("205")
        self.assertEqual(keys, [(0x23, True), (0x08, False), (0x08, False), (0x32, False), (0x30, False), (0x35, False)])
        with self.assertRaises(ValueError):
            d.keys(4)
        with self.assertRaises(ValueError):
            d.text("12a")

    def test_grab_failure_is_screen_error(self):
        def bad(*a):
            raise OSError("boom")
        d = S.ScreenDevice(S.make_region(0, 0, 1280, 720), grab=bad)
        with self.assertRaises(AdbError):
            d.screenshot()

    def test_locked_window_missing_or_minimised(self):
        reg = S.make_region(50, 60, 1280, 720, "Emu", (10, 20))
        d = dev_for(reg)
        orig = (S.find_window, S.is_minimized, S.window_rect)
        try:
            S.find_window = lambda t: None
            with self.assertRaises(S.ScreenError):
                d.screenshot()
            S.find_window = lambda t: 5
            S.is_minimized = lambda h: True
            with self.assertRaises(S.ScreenError):
                d.screenshot()
            S.is_minimized = lambda h: False
            S.window_rect = lambda h: (300, 400, 2000, 1200)       # 視窗搬到別處：範圍跟著走
            d.screenshot()
            self.assertEqual(d.grabbed[-1], (310, 420, 1280, 720))
        finally:
            S.find_window, S.is_minimized, S.window_rect = orig


class HelperTests(unittest.TestCase):
    def test_region_ok_and_ratio(self):
        self.assertFalse(S.region_ok(None))
        self.assertFalse(S.region_ok({"width": 50, "height": 50}))
        self.assertTrue(S.region_ok(S.make_region(0, 0, 640, 360)))
        self.assertLess(S.ratio_off(1280, 720), 0.001)
        self.assertGreater(S.ratio_off(1000, 1000), 0.3)

    def test_describe(self):
        self.assertTrue(S.describe(None))
        self.assertIn("1280", S.describe(S.make_region(1, 2, 1280, 720, "X")))

    def test_snap_to_client(self):
        client = (100, 200, 1780, 1145)                     # PC 版遊戲視窗的內容區 1680×945
        self.assertEqual(S.snap_to_client((104, 197, 1776, 1150), client), client)   # 手拉歪幾像素 → 吸過去
        self.assertEqual(S.snap_to_client((160, 260, 1700, 1100), client), (160, 260, 1700, 1100))  # 只框裡面一塊 → 不動
        self.assertEqual(S.snap_to_client((104, 197, 1776, 1150), None), (104, 197, 1776, 1150))
        self.assertEqual(S.snap_to_client((0, 0, 50, 50), (0, 0, 52, 52)), (0, 0, 50, 50))          # 太小的視窗不理

    def test_saved_region_snaps_at_runtime(self):
        region = S.make_region(105, 203, 1670, 940, "Infinity Kingdom", (13, 41))
        orig = (S.find_window, S.is_minimized, S.window_rect, S.client_rect)
        S.find_window = lambda t: 1234
        S.is_minimized = lambda h: False
        S.window_rect = lambda h: (92, 162, 1788, 1153)
        S.client_rect = lambda h: (100, 200, 1780, 1145)
        try:
            self.assertEqual(S.ScreenDevice(region).rect(), (100, 200, 1680, 945))
        finally:
            S.find_window, S.is_minimized, S.window_rect, S.client_rect = orig

    def test_click_waits_before_moving_cursor_back(self):
        """放開後要等遊戲讀到位置才移回原位（12/20：馬上移回去，球每次都掉在最右邊）。"""
        events = []
        orig = (S._send, S.time.sleep, S.cursor_position, S.virtual_screen)
        S._send = lambda *inp: events.append(("send", inp[0].mi.dwFlags))
        S.time.sleep = lambda t: events.append(("sleep", t))
        S.cursor_position = lambda: (2000, 500)
        S.virtual_screen = lambda: (0, 0, 2560, 1440)
        try:
            S.click_at(800, 400)
        finally:
            S._send, S.time.sleep, S.cursor_position, S.virtual_screen = orig
        sends = [i for i, e in enumerate(events) if e[0] == "send"]
        self.assertEqual(len(sends), 4)                     # 移過去、按下、放開、移回來
        up, back = sends[2], sends[3]
        self.assertTrue(events[up][1] & S.MOUSEEVENTF_LEFTUP)
        waited = sum(e[1] for e in events[up:back] if e[0] == "sleep")
        self.assertGreaterEqual(waited, 0.1)
        for a, b in zip(sends, sends[1:]):                  # 每一步之間都至少停一格畫面
            self.assertGreaterEqual(sum(e[1] for e in events[a:b] if e[0] == "sleep"), 0.034)

    def test_device_tap_leaves_cursor_on_target(self):
        """PC 版球會跟著滑鼠走：執行中點完不能把游標移回去（12/20 球每次都掉在最右邊）。"""
        calls = []
        orig = S.click_at
        S.click_at = lambda x, y, restore=True: calls.append((x, y, restore))
        try:
            d = S.ScreenDevice(S.make_region(100, 50, 1280, 720))
            d.tap(640, 300)
        finally:
            S.click_at = orig
        self.assertEqual(calls, [(740, 350, False)])

    def test_console_is_ours(self):
        # 雙擊 app.py：主控台裡只有 py.exe＋python.exe → 藏
        self.assertTrue(S.console_is_ours(["py.exe", "python.exe"]))
        self.assertTrue(S.console_is_ours(["python3.12.exe"]))
        self.assertTrue(S.console_is_ours(["PYTHON.EXE", "pythonw.exe"]))
        # 從 cmd／PowerShell／終端機打指令開的 → 不動
        self.assertFalse(S.console_is_ours(["cmd.exe", "python.exe"]))
        self.assertFalse(S.console_is_ours(["powershell.exe", "py.exe", "python.exe"]))
        self.assertFalse(S.console_is_ours(["", "python.exe"]))       # 查不到名字的寧可不藏
        self.assertFalse(S.console_is_ours([]))
        self.assertFalse(S.console_is_ours(["pycharm64.exe", "python.exe"]))


if __name__ == "__main__":
    unittest.main()
