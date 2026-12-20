"""背景操控：畫面用 adb 從模擬器裡抓、點擊與打字用 adb 送進模擬器，完全不碰滑鼠鍵盤。
模擬器被別的視窗蓋住、縮到最小都照跑（跟永夜迷城、水果 2048 輔助器同一套做法）。

BlueStacks 要在「設定 → 進階 → Android 偵錯橋（ADB）」打開。多開時每個實例的埠 +10（5555＝「1」、5565＝「2」…）。
雷電要在「設定 → 其他設定 → ADB 調試 → 開啟本地連接」打開，位址是 127.0.0.2:5555（第 n 台 5555＋2n，見 ldplayer.py）。
遊戲畫面以 1280×720 為準；模擬器是別的 16:9 解析度時，截圖會縮成 1280×720、點擊座標再換算回去。
"""
from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import threading
import time
from typing import Callable, List, Optional, Tuple

import numpy as np
from PIL import Image

_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0     # 不然每呼叫一次 adb 就閃一個黑色主控台視窗
_DEVICE_LINE = re.compile(r"^(\S+)\s+(\w+)")
_COMMON_PORTS = (5555, 5565, 5575, 5585, 5595, 5557, 5559, 5561, 7555, 16384, 16416, 62001, 62025)   # ＋雷電多開 5557/5559…
_BLUESTACKS_CONF = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "BlueStacks_nxt", "bluestacks.conf")
_PORT_LINE = re.compile(r'^bst\.instance\.[^.]+\.status\.adb_port="(\d+)"', re.M)

DEFAULT_SERIAL = "127.0.0.1:5555"
WORK_W, WORK_H = 1280, 720


class AdbError(OSError):
    """adb 出問題（找不到 adb、連不上模擬器、截圖失敗…）。"""


# adb 背景服務被別的程式重啟（例如 BlueStacks 開第二台時用它自己的舊版 adb：
# 「adb server version (36) doesn't match this client (41); killing...」）→ 網路連線斷掉、「device not found」。
# 這種錯誤代表指令根本沒送到模擬器，重新連線再做一次是安全的（12/20 寶石排序實機第 33 關因此停手）。
_CONN_LOST = ("not found", "offline", "error: closed", "no devices", "no emulators", "doesn't match this client")


def connection_lost(stderr: bytes) -> bool:
    text = stderr.decode("utf-8", "replace").lower()
    return any(k in text for k in _CONN_LOST)


def find_adb() -> str:
    found = shutil.which("adb")
    if found:
        return found
    cands = [os.path.expandvars(r"%LOCALAPPDATA%\Android\platform-tools\adb.exe")]
    for root in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
        cands += [os.path.join(root, "BlueStacks_nxt", "HD-Adb.exe"), os.path.join(root, "BlueStacks", "HD-Adb.exe")]
    try:
        import ldplayer
        cands += ldplayer.adb_paths()          # 只裝雷電的人：用雷電附的 adb.exe
    except Exception:  # noqa: BLE001 — 找不到就算了
        pass
    for c in cands:
        if c and "%" not in c and os.path.exists(c):
            return c
    raise AdbError("adb_missing")


def run(adb_path: str, *args: str, timeout: float = 10.0) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([adb_path, *args], capture_output=True, timeout=timeout,
                              creationflags=_CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired as e:
        raise AdbError(f"adb timeout ({timeout:.0f}s): {' '.join(args)}") from e
    except OSError as e:
        raise AdbError(f"adb failed: {e}") from e


def list_devices(adb_path: str) -> List[Tuple[str, str]]:
    out = run(adb_path, "devices").stdout.decode("utf-8", "replace")
    devs = []
    for line in out.splitlines()[1:]:
        m = _DEVICE_LINE.match(line.strip())
        if m:
            devs.append((m.group(1), m.group(2)))
    return devs


def _port_open(serial: str, timeout: float = 0.3) -> bool:
    host, _, port = serial.rpartition(":")
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def try_connect(adb_path: str, serial: str) -> bool:
    if ":" in serial and not _port_open(serial):
        return False
    if ":" in serial:
        try:
            run(adb_path, "connect", serial, timeout=4.0)
        except AdbError:
            return False
    try:
        return any(s == serial and st == "device" for s, st in list_devices(adb_path))
    except AdbError:
        return False


def emulator_ports() -> List[int]:
    ports: List[int] = []
    try:
        with open(_BLUESTACKS_CONF, encoding="utf-8", errors="replace") as f:
            ports += [int(x) for x in _PORT_LINE.findall(f.read())]
    except OSError:
        pass
    return list(dict.fromkeys(ports + list(_COMMON_PORTS)))


def emulator_serials(host: str = "127.0.0.1") -> List[str]:
    """自動找模擬器時要試的位址：BlueStacks／常見埠＋雷電每一台（127.0.0.2:埠，見 ldplayer.py）。"""
    out = [f"{host}:{p}" for p in emulator_ports()]
    try:
        import ldplayer
        out += [i.serial for i in ldplayer.instances()]
    except Exception:  # noqa: BLE001
        pass
    return list(dict.fromkeys(out))


def decode_raw_screencap(data: bytes) -> np.ndarray:
    """`screencap`（不加 -p）的原始輸出：表頭 12 或 16 bytes（寬、高、格式[、色域]）＋RGBA。比 PNG 快很多。"""
    if len(data) < 12:
        raise AdbError(f"screencap too short ({len(data)} bytes)")
    w, h, fmt = (int(v) for v in np.frombuffer(data[:12], dtype="<u4"))
    body = w * h * 4
    header = len(data) - body
    if w <= 0 or h <= 0 or header not in (12, 16) or fmt not in (1, 2):
        raise AdbError(f"unknown screencap format ({w}x{h} fmt {fmt}, {len(data)} bytes)")
    px = np.frombuffer(data, dtype=np.uint8, count=body, offset=header).reshape(h, w, 4)
    return px[..., :3].copy()


class AdbDevice:
    """畫面＋點擊＋打字全走 adb。對外的座標一律是 1280×720 的工作座標。"""

    def __init__(self, serial: Optional[str] = None, adb_path: Optional[str] = None,
                 runner: Optional[Callable[..., subprocess.CompletedProcess]] = None) -> None:
        self.serial_wanted = serial or DEFAULT_SERIAL
        self._adb_path = adb_path
        self._run = runner or run
        self._serial: Optional[str] = None
        self._last_good: Optional[str] = None   # 上一次成功的那台：斷線重連時先試它（開著好幾台時不會跑錯台）
        self.dev_size: Optional[Tuple[int, int]] = None
        self._lock = threading.Lock()

    @property
    def serial(self) -> Optional[str]:
        return self._serial

    def _path(self) -> str:
        if self._adb_path is None:
            self._adb_path = find_adb()
        return self._adb_path

    def _resolve(self) -> str:
        if self._serial is not None:
            return self._serial
        path = self._path()
        if self._last_good and self._last_good != self.serial_wanted and try_connect(path, self._last_good):
            self._serial = self._last_good
            return self._serial
        if try_connect(path, self.serial_wanted):
            self._serial = self.serial_wanted
            return self._serial
        host = self.serial_wanted.rsplit(":", 1)[0] if ":" in self.serial_wanted else "127.0.0.1"
        # BlueStacks 一律在 127.0.0.1；存的位址若是雷電的 127.0.0.2:…，只掃那個主機會永遠找不到 BlueStacks
        # （12/20 寶石排序實機：測過雷電後 adb_serial 留在 127.0.0.2:5555，改開 BlueStacks 就一直「連不到模擬器」）
        cands = emulator_serials(host) + (emulator_serials() if host != "127.0.0.1" else [])
        alive = [sr for sr in dict.fromkeys(cands) if try_connect(path, sr)]
        if not alive:
            raise AdbError("no_emulator")
        self._serial = alive[0]
        return self._serial

    def forget(self) -> None:
        self._serial = None
        self.dev_size = None

    # -- 畫面 --
    def device_frame(self) -> np.ndarray:
        with self._lock:
            serial = self._resolve()
            proc = self._run(self._path(), "-s", serial, "exec-out", "screencap", timeout=8.0)
            if proc.returncode != 0 or not proc.stdout:
                # 斷線（見 connection_lost）重新連一次通常就好
                self.forget()
                time.sleep(0.5)
                serial = self._resolve()
                proc = self._run(self._path(), "-s", serial, "exec-out", "screencap", timeout=8.0)
                if proc.returncode != 0 or not proc.stdout:
                    self.forget()
                    raise AdbError("screencap failed: " + proc.stderr.decode("utf-8", "replace").strip())
            self._last_good = serial
            img = decode_raw_screencap(proc.stdout)
        self.dev_size = (img.shape[1], img.shape[0])
        return img

    def screenshot(self) -> np.ndarray:
        img = self.device_frame()
        if img.shape[1] == WORK_W and img.shape[0] == WORK_H:
            return img
        return np.asarray(Image.fromarray(img).resize((WORK_W, WORK_H), Image.BILINEAR))

    # -- 動作 --
    def to_device(self, x: float, y: float) -> Tuple[int, int]:
        if self.dev_size is None:
            self.device_frame()
        dw, dh = self.dev_size  # type: ignore[misc]
        dx = int(round(x * dw / WORK_W))
        dy = int(round(y * dh / WORK_H))
        return min(max(dx, 0), dw - 1), min(max(dy, 0), dh - 1)

    def _shell(self, *args: str, timeout: float = 8.0) -> None:
        with self._lock:
            serial = self._resolve()
            proc = self._run(self._path(), "-s", serial, "shell", *args, timeout=timeout)
            if proc.returncode != 0 and connection_lost(proc.stderr):
                self.forget()
                time.sleep(0.5)
                serial = self._resolve()
                proc = self._run(self._path(), "-s", serial, "shell", *args, timeout=timeout)
            if proc.returncode == 0:
                self._last_good = serial
        if proc.returncode != 0:
            self.forget()
            raise AdbError(f"adb {' '.join(args[:2])} failed: {proc.stderr.decode('utf-8', 'replace').strip()}")

    def tap(self, x: float, y: float) -> None:
        dx, dy = self.to_device(x, y)
        self._shell("input", "tap", str(dx), str(dy))

    def keys(self, *codes: int) -> None:
        self._shell("input", "keyevent", *[str(int(c)) for c in codes])

    def text(self, s: str) -> None:
        if not re.fullmatch(r"[0-9]+", s):
            raise ValueError("only digits are typed")
        self._shell("input", "text", s)


__all__ = ["AdbError", "AdbDevice", "find_adb", "decode_raw_screencap", "emulator_ports", "emulator_serials", "DEFAULT_SERIAL"]
