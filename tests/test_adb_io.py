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


if __name__ == "__main__":
    unittest.main()
