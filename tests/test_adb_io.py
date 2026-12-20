"""adb 自動尋找模擬器（12/20：存的是雷電位址，開的是 BlueStacks 也要找得到）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import adb_io as A  # noqa: E402


class ResolveTest(unittest.TestCase):
    def setUp(self):
        self.orig = A.try_connect

    def tearDown(self):
        A.try_connect = self.orig

    def test_saved_ldplayer_serial_finds_bluestacks(self):
        # 測過雷電後 adb_serial 留在 127.0.0.2:5555；舊版只掃 127.0.0.2 上的埠，BlueStacks（127.0.0.1）永遠找不到
        A.try_connect = lambda path, serial: serial == "127.0.0.1:5555"
        self.assertEqual(A.AdbDevice("127.0.0.2:5555", adb_path="adb")._resolve(), "127.0.0.1:5555")

    def test_ldplayer_still_preferred_when_running(self):
        A.try_connect = lambda path, serial: serial in ("127.0.0.2:5555", "127.0.0.1:5555")
        self.assertEqual(A.AdbDevice("127.0.0.2:5555", adb_path="adb")._resolve(), "127.0.0.2:5555")


class ReconnectTest(unittest.TestCase):
    """12/20：BlueStacks 開第二台時 adb 服務被重啟、連線斷掉 → 舊版截圖／點擊失敗一次就停。"""

    def setUp(self):
        self.orig = (A.try_connect, A.time.sleep)
        A.try_connect = lambda path, serial: serial in ("127.0.0.1:5555", "127.0.0.1:5565")
        A.time.sleep = lambda s: None
        self.calls = []

    def tearDown(self):
        A.try_connect, A.time.sleep = self.orig

    def runner(self, fails, err=b"error: device '127.0.0.1:5555' not found"):
        import numpy as np
        state = {"n": fails}

        class P:
            def __init__(self, out=b"", rc=0, e=b""):
                self.stdout, self.returncode, self.stderr = out, rc, e

        def run(path, *args, timeout=10.0):
            self.calls.append(args)
            if state["n"] > 0:
                state["n"] -= 1
                return P(rc=1, e=err)
            if args[-1] == "screencap":
                w, h = 1280, 720
                return P(np.array([w, h, 1, 0], dtype="<u4").tobytes() + bytes(w * h * 4))
            return P()
        return run

    def test_screencap_reconnects_to_last_good(self):
        dev = A.AdbDevice("127.0.0.1:5565", adb_path="adb", runner=self.runner(1))
        dev._last_good = "127.0.0.1:5555"
        img = dev.device_frame()
        self.assertEqual(img.shape[:2], (720, 1280))
        self.assertEqual(self.calls[-1][1], "127.0.0.1:5555")      # 重連先試上次成功的那台

    def test_tap_resent_only_when_connection_lost(self):
        dev = A.AdbDevice("127.0.0.1:5555", adb_path="adb", runner=self.runner(1))
        dev.dev_size = (1280, 720)
        dev.tap(100, 100)
        self.assertEqual(sum(1 for c in self.calls if "tap" in c), 2)

    def test_tap_not_resent_on_other_errors(self):
        self.calls = []
        dev = A.AdbDevice("127.0.0.1:5555", adb_path="adb", runner=self.runner(1, err=b"some other failure"))
        dev.dev_size = (1280, 720)
        with self.assertRaises(A.AdbError):
            dev.tap(100, 100)
        self.assertEqual(sum(1 for c in self.calls if "tap" in c), 1)


if __name__ == "__main__":
    unittest.main()
