"""圈選畫面模式：不是 BlueStacks／雷電（沒有 ADB）也能用。

跟水果 2048 輔助器一樣：玩家先在桌面上框出遊戲畫面的位置，輔助器之後只看那塊範圍、
用「真滑鼠」點下去。對 bot 來說 ScreenDevice 跟 adb_io.AdbDevice 長得一樣
（screenshot() 回 1280×720、tap(x, y) 用 1280×720 座標），所以 bot 本身不用改。

限制（介面上也會說）：
  * 真滑鼠會被占用，遊戲視窗不能被蓋住或縮到最小；F8 緊急停止。
  * 範圍不是 16:9 會被拉伸成 1280×720，辨識座標按比例換算（會警告）。
  * 要精準圈選，行程必須是 DPI aware（enable_dpi_awareness()，要在建 Tk 之前呼叫）。

這個檔案在 C:\\Merry-Merge-Assistant 是正本，攻城牆輔助器放一份一模一樣的，改了要同步。
"""
from __future__ import annotations

import ctypes
import os
import re
import subprocess
import sys
import time
from ctypes import wintypes
from typing import Callable, Dict, Optional, Tuple

import numpy as np
from PIL import Image

from adb_io import AdbError
from i18n import tr

WORK_W, WORK_H = 1280, 720
SERIAL = "screen"

# Android keycode → Windows 虛擬鍵（Wall 的 bot 用 adb keyevent 清輸入框、打數字）
_ANDROID_TO_VK = {123: (0x23, True), 67: (0x08, False)}      # MOVE_END → End、DEL → Backspace

_AWARE = False


class ScreenError(AdbError):
    """抓不到畫面或點不下去。繼承 AdbError，bot 現有的錯誤處理直接適用。"""


# ---------------------------------------------------------------- DPI／Win32
def enable_dpi_awareness() -> bool:
    """宣告 per-monitor DPI aware。要在建立 Tk 之前呼叫，之後螢幕座標才是真實像素。"""
    global _AWARE
    if os.name != "nt":
        return False
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        _AWARE = True
    except Exception:  # noqa: BLE001 — 已經設過（E_ACCESSDENIED）或舊 Windows
        try:
            _AWARE = bool(ctypes.windll.user32.SetProcessDPIAware())
        except Exception:  # noqa: BLE001
            pass
    if not _AWARE:
        _AWARE = dpi_is_aware()
    return _AWARE


def dpi_is_aware() -> bool:
    if os.name != "nt":
        return True
    try:
        return bool(ctypes.windll.user32.IsProcessDPIAware())
    except Exception:  # noqa: BLE001
        return False


def relaunch() -> None:
    """用同樣的參數重新開自己（切到圈選模式要先 DPI aware，得重開）。"""
    args = [sys.executable] + (sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv)
    subprocess.Popen(args, close_fds=True)


_PY_EXE = re.compile(r"(py|pyw|python[\d.]*w?)\.exe", re.I)


def _process_name(pid: int) -> str:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(0x1000, False, pid)            # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if not k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return ""
        return os.path.basename(buf.value)
    finally:
        k32.CloseHandle(h)


def console_is_ours(names) -> bool:
    """這個主控台裡只有 Python 自己（py.exe／python.exe）＝雙擊 app.py 時專門為我們開的。"""
    names = list(names)
    return bool(names) and all(n and _PY_EXE.fullmatch(n) for n in names)


def hide_launcher_console() -> bool:
    """雙擊 app.py（或用 py.exe 開）會多一個黑色主控台視窗、工作列多一個圖示，把它藏起來。
    從 cmd／PowerShell 打指令開的（主控台裡還有 cmd.exe／powershell.exe）就不動。"""
    if os.name != "nt":
        return False
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetConsoleWindow.restype = wintypes.HWND
        hwnd = k32.GetConsoleWindow()
        if not hwnd:
            return False
        pids = (wintypes.DWORD * 32)()
        n = k32.GetConsoleProcessList(pids, 32)
        if n <= 0 or n > 32:
            return False
        if not console_is_ours(_process_name(int(pid)) for pid in pids[:n]):
            return False
        ctypes.windll.user32.ShowWindow(hwnd, 0)       # SW_HIDE（錯誤照樣寫進 app_log.txt）
        return True
    except Exception:  # noqa: BLE001 — 藏不掉就算了
        return False


if os.name == "nt":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

    class POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _InputUnion(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _InputUnion)]

    user32.WindowFromPoint.restype = wintypes.HWND
    user32.WindowFromPoint.argtypes = [POINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(POINT)]

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_MOVE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0001, 0x0002, 0x0004
MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_VIRTUALDESK = 0x8000, 0x4000
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 0x0001, 0x0002, 0x0008


def virtual_screen() -> Tuple[int, int, int, int]:
    """(left, top, width, height) 整個虛擬桌面（含多螢幕）。"""
    return (user32.GetSystemMetrics(76), user32.GetSystemMetrics(77),
            user32.GetSystemMetrics(78), user32.GetSystemMetrics(79))


def cursor_position() -> Tuple[int, int]:
    pt = POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def _send(*inputs) -> None:
    arr = (INPUT * len(inputs))(*inputs)
    sent = user32.SendInput(len(inputs), ctypes.byref(arr), ctypes.sizeof(INPUT))
    if sent != len(inputs):
        raise ScreenError("screen: " + tr(
            "滑鼠／鍵盤事件被擋下來了。如果模擬器是用「以系統管理員身分執行」開的，這個輔助器也要用系統管理員身分開。",
            "Mouse/keyboard input was blocked. If the emulator runs as administrator, run this app as administrator too."))


def _mouse(flags: int, x: Optional[int] = None, y: Optional[int] = None):
    dx = dy = 0
    if x is not None and y is not None:
        vx, vy, vw, vh = virtual_screen()
        dx = max(0, min(65535, int(round((x - vx) * 65535 / max(1, vw - 1)))))
        dy = max(0, min(65535, int(round((y - vy) * 65535 / max(1, vh - 1)))))
        flags |= MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
    inp = INPUT(type=INPUT_MOUSE)
    inp.mi = MOUSEINPUT(dx, dy, 0, flags, 0, 0)
    return inp


# 點擊的節奏。遊戲是每一格畫面（30～60 fps）才去讀一次滑鼠位置，所以每一步都要停超過一格。
# 12/20 PC 版 Infinity Kingdom 實測：上面等著要放的球會「跟著滑鼠走」，原本點完馬上把游標移回原位
# （通常在右邊的輔助器面板上），球就跟過去、每次都掉在最右邊。所以 ScreenDevice 點完不移回游標
# （執行中滑鼠本來就被占用），移過去之後也多等一下，讓球先滑到位置再按。
CLICK_MOVE_SETTLE = 0.15      # 移過去 → 按下（等跟著滑鼠走的東西到位）
CLICK_HOLD = 0.08             # 按住多久
CLICK_RELEASE_SETTLE = 0.15   # 放開 → 游標移回原位（restore=True 時）


def click_at(x: int, y: int, restore: bool = True) -> None:
    """在螢幕座標 (x, y) 按一下左鍵，做完（等遊戲讀到位置後）把游標放回原位。"""
    origin = cursor_position() if restore else None
    try:
        _send(_mouse(MOUSEEVENTF_MOVE, x, y))
        time.sleep(CLICK_MOVE_SETTLE)
        _send(_mouse(MOUSEEVENTF_LEFTDOWN))
        time.sleep(CLICK_HOLD)
        _send(_mouse(MOUSEEVENTF_LEFTUP))
        if origin is not None:
            time.sleep(CLICK_RELEASE_SETTLE)
    finally:
        if origin is not None:
            try:
                _send(_mouse(MOUSEEVENTF_MOVE, *origin))
            except ScreenError:
                pass


def press_vk(vk: int, extended: bool = False, hold: float = 0.03) -> None:
    scan = user32.MapVirtualKeyW(vk, 0)
    flags = KEYEVENTF_SCANCODE | (KEYEVENTF_EXTENDEDKEY if extended else 0)
    down = INPUT(type=INPUT_KEYBOARD)
    down.ki = KEYBDINPUT(0, scan, flags, 0, 0)
    up = INPUT(type=INPUT_KEYBOARD)
    up.ki = KEYBDINPUT(0, scan, flags | KEYEVENTF_KEYUP, 0, 0)
    _send(down)
    time.sleep(hold)
    _send(up)


def window_root_at(x: int, y: int) -> Optional[int]:
    hwnd = user32.WindowFromPoint(POINT(x, y))
    if not hwnd:
        return None
    return int(user32.GetAncestor(hwnd, 2) or hwnd)        # GA_ROOT


def window_title(hwnd: int) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def window_rect(hwnd: int) -> Optional[Tuple[int, int, int, int]]:
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return rect.left, rect.top, rect.right, rect.bottom


def client_rect(hwnd: int) -> Optional[Tuple[int, int, int, int]]:
    """視窗內容區（不含標題列、邊框）的螢幕座標 (left, top, right, bottom)。"""
    rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    pt = POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    return pt.x, pt.y, pt.x + rect.right, pt.y + rect.bottom


def snap_to_client(box: Tuple[int, int, int, int], client: Optional[Tuple[int, int, int, int]]) -> Tuple[int, int, int, int]:
    """手拉的框跟視窗內容區差不多（每邊差不到 4%）就直接用內容區，對到每一個像素。

    辨識靠固定位置的小塊樣板，框歪 3 個像素就認不出畫面（12/20 PC 版 Infinity Kingdom 實測）；
    遊戲自己就是一個視窗（PC 版、投屏）時，內容區剛好就是遊戲畫面。框的是模擬器裡面的一塊
    （外面還有工具列）就差很多，不會被吸過去。box／client 都是 (left, top, right, bottom)。"""
    if not client:
        return box
    l, t, r, b = box
    cl, ct, cr, cb = client
    if cr - cl < 100 or cb - ct < 60:
        return box
    tx, ty = max(8, 0.04 * (cr - cl)), max(8, 0.04 * (cb - ct))
    if abs(l - cl) <= tx and abs(r - cr) <= tx and abs(t - ct) <= ty and abs(b - cb) <= ty:
        return client
    return box


def find_window(title: str) -> Optional[int]:
    hwnd = user32.FindWindowW(None, title)
    return int(hwnd) if hwnd else None


def is_minimized(hwnd: int) -> bool:
    return bool(user32.IsIconic(hwnd))


def grab_screen(left: int, top: int, width: int, height: int) -> np.ndarray:
    from PIL import ImageGrab
    im = ImageGrab.grab(bbox=(left, top, left + width, top + height), all_screens=True).convert("RGB")
    return np.asarray(im)


# ---------------------------------------------------------------- 設定
def make_region(left: int, top: int, width: int, height: int,
                title: str = "", off: Tuple[int, int] = (0, 0)) -> Dict:
    d = {"left": int(left), "top": int(top), "width": int(width), "height": int(height)}
    if title:
        d.update(title=title, off_x=int(off[0]), off_y=int(off[1]))
    return d


def region_ok(d) -> bool:
    try:
        return bool(d) and int(d["width"]) >= 100 and int(d["height"]) >= 60
    except (KeyError, TypeError, ValueError):
        return False


def ratio_off(width: int, height: int) -> float:
    """離 16:9 多遠（0.05 ＝ 差 5%）。"""
    if width <= 0 or height <= 0:
        return 1.0
    return abs(width / height - 16 / 9) / (16 / 9)


def describe(d) -> str:
    if not region_ok(d):
        return tr("還沒圈選", "Not selected yet")
    s = f"{d['width']}×{d['height']} @ ({d['left']}, {d['top']})"
    if d.get("title"):
        s += tr(f"　鎖定視窗「{d['title']}」", f"   locked to “{d['title']}”")
    return s


# ---------------------------------------------------------------- 裝置
class ScreenDevice:
    """跟 AdbDevice 同介面：screenshot() → 1280×720 RGB、tap(x, y) 用 1280×720 座標。"""

    serial = SERIAL

    def __init__(self, region: Dict, grab: Optional[Callable[[int, int, int, int], np.ndarray]] = None,
                 click: Optional[Callable[[int, int], None]] = None,
                 key: Optional[Callable[[int, bool], None]] = None) -> None:
        if not region_ok(region):
            raise ScreenError("screen: " + tr("還沒圈選遊戲畫面。", "The game area hasn't been selected yet."))
        self.region = dict(region)
        self._grab = grab or grab_screen
        self._click = click or (lambda x, y: click_at(x, y, restore=False))   # 點完不移回游標，見 CLICK_MOVE_SETTLE 註解
        self._key = key or press_vk
        self.dev_size: Optional[Tuple[int, int]] = (int(region["width"]), int(region["height"]))
        self._rect = (int(region["left"]), int(region["top"]), int(region["width"]), int(region["height"]))

    # -- 目前範圍（鎖了視窗就跟著視窗走）
    def rect(self) -> Tuple[int, int, int, int]:
        title = self.region.get("title")
        if title:
            hwnd = find_window(title)
            if not hwnd:
                raise ScreenError("screen: " + tr(f"找不到視窗「{title}」（關掉了？）。", f"Window “{title}” not found (closed?)."))
            if is_minimized(hwnd):
                raise ScreenError("screen: " + tr(f"視窗「{title}」縮到最小了，請還原。", f"Window “{title}” is minimised – restore it."))
            wr = window_rect(hwnd)
            if wr:
                l, t = wr[0] + int(self.region.get("off_x", 0)), wr[1] + int(self.region.get("off_y", 0))
                w, h = int(self.region["width"]), int(self.region["height"])
                try:                                    # 舊版存的手拉框也一併對齊視窗內容區
                    l, t, r, b = snap_to_client((l, t, l + w, t + h), client_rect(hwnd))
                    w, h = r - l, b - t
                except Exception:  # noqa: BLE001
                    pass
                self._rect = (l, t, w, h)
        return self._rect

    def forget(self) -> None:
        pass

    def screenshot(self) -> np.ndarray:
        left, top, w, h = self.rect()
        try:
            img = self._grab(left, top, w, h)
        except (OSError, ValueError) as e:
            raise ScreenError("screen: " + tr(f"抓不到畫面：{e}", f"Couldn't capture the screen: {e}")) from e
        self.dev_size = (img.shape[1], img.shape[0])
        if img.shape[1] == WORK_W and img.shape[0] == WORK_H:
            return img
        return np.asarray(Image.fromarray(img).resize((WORK_W, WORK_H), Image.BILINEAR))

    def to_screen(self, x: float, y: float) -> Tuple[int, int]:
        left, top, w, h = self.rect()
        sx = left + int(round(min(max(x, 0), WORK_W - 1) * w / WORK_W))
        sy = top + int(round(min(max(y, 0), WORK_H - 1) * h / WORK_H))
        return sx, sy

    def tap(self, x: float, y: float) -> None:
        sx, sy = self.to_screen(x, y)
        self._click(sx, sy)

    def keys(self, *codes: int) -> None:
        for c in codes:
            if int(c) not in _ANDROID_TO_VK:
                raise ValueError(f"unsupported key {c}")
            vk, ext = _ANDROID_TO_VK[int(c)]
            self._key(vk, ext)

    def text(self, s: str) -> None:
        if not s.isdigit():
            raise ValueError("only digits are typed")
        for ch in s:
            self._key(0x30 + int(ch), False)


# ---------------------------------------------------------------- 圈選介面
UI_FONT = "Microsoft JhengHei UI"


PICK_TIMEOUT_MS = 180_000      # 圈選畫面放著不動這麼久就自動取消，把輔助器視窗叫回來


def _show_master(master) -> None:
    """把輔助器主視窗叫回來（縮在工作列／藏起來都適用）。"""
    try:
        if master.state() in ("iconic", "withdrawn"):
            master.deiconify()
        master.lift()
        master.focus_force()
    except Exception:  # noqa: BLE001 — 視窗已經關掉
        pass


def pick_region(master, on_done: Callable[[Optional[Dict]], None], current: Optional[Dict] = None) -> None:
    """全螢幕變暗，拖一個框出遊戲畫面 → 預覽確認 → on_done(region 設定 dict；取消為 None)。

    主視窗由這裡負責收起來、叫回來，呼叫端不要自己 withdraw：
      * 收起來用 iconify（縮到工作列），不用 withdraw——工作列圖示要留著，使用者才知道程式還在。
      * 確認視窗是 transient(master)，Tk 會讓它跟著 master 的狀態；master 沒叫回來，確認視窗就
        「建好了但永遠不顯示」，整個程式看起來像消失了（12/20 別台電腦實際遇到）。所以截完圖、
        開確認視窗之前一定先 _show_master()。
    """
    import tkinter as tk

    try:
        if master.state() == "normal":
            master.iconify()
    except tk.TclError:
        pass
    master.after(300, lambda: _overlay(master, on_done, current))


def _overlay(master, on_done: Callable[[Optional[Dict]], None], current: Optional[Dict]) -> None:
    import tkinter as tk
    from PIL import ImageTk

    vx, vy, vw, vh = virtual_screen()
    ov = tk.Toplevel(master)
    ov.overrideredirect(True)
    ov.geometry(f"{vw}x{vh}{vx:+d}{vy:+d}")
    ov.attributes("-topmost", True)
    ov.attributes("-alpha", 0.45)
    ov.configure(bg="#000000")
    cv = tk.Canvas(ov, bg="#000000", highlightthickness=0, cursor="crosshair")
    cv.pack(fill="both", expand=True)
    # 文字放在滑鼠所在的那個螢幕中間（多螢幕時不會跑到另一台）
    try:
        cx, _cy = cursor_position()
        mid = min(max(cx - vx, 400), max(vw - 400, 400))
    except Exception:  # noqa: BLE001
        mid = vw // 2
    cv.create_text(mid, 54, fill="#ffffff", font=(UI_FONT, 24, "bold"),
                   text=tr("拖曳框出遊戲畫面", "Drag a box around the game screen"))
    cv.create_text(mid, 96, fill="#e0e3e8", font=(UI_FONT, 14),
                   text=tr("只框遊戲畫面本身（不含模擬器的工具列、邊框）。建議框成 16:9 橫版。",
                           "Box just the game picture (no emulator toolbars or borders), ideally 16:9 landscape."))
    cv.create_text(mid, 126, fill="#c8ccd2", font=(UI_FONT, 12),
                   text=tr("輔助器視窗先縮到工作列，框完會自己回來。按 Esc、滑鼠右鍵或下面的按鈕取消。",
                           "The helper window is minimised meanwhile and comes back when you finish. Esc, right-click or the button below cancels."))
    err = cv.create_text(mid, 160, fill="#ff8a8a", font=(UI_FONT, 14, "bold"), text="")
    state = {"start": None, "band": None, "closed": False}

    def close_overlay() -> None:
        state["closed"] = True
        try:
            ov.grab_release()
        except tk.TclError:
            pass
        try:
            ov.destroy()
        except tk.TclError:
            pass

    def cancel(_e=None) -> None:
        if state["closed"]:
            return
        close_overlay()
        _show_master(master)
        on_done(None)

    btn = tk.Button(cv, text=tr("✕ 取消", "✕ Cancel"), font=(UI_FONT, 13, "bold"), fg="#ffffff",
                    bg="#c0392b", activebackground="#e74c3c", activeforeground="#ffffff",
                    relief="flat", padx=16, pady=4, cursor="hand2", command=cancel)
    cv.create_window(mid, 200, window=btn)

    def press(ev) -> None:
        state["start"] = (ev.x, ev.y)
        if state["band"]:
            cv.delete(state["band"])
        state["band"] = cv.create_rectangle(ev.x, ev.y, ev.x, ev.y, outline="#5ac36a", width=3)

    def drag(ev) -> None:
        if state["start"] and state["band"]:
            cv.coords(state["band"], state["start"][0], state["start"][1], ev.x, ev.y)

    def release(ev) -> None:
        if not state["start"] or state["closed"]:
            return
        x0, y0 = state["start"]
        w, h = abs(ev.x - x0), abs(ev.y - y0)
        if w < 100 or h < 60:
            cv.itemconfig(err, text=tr("框太小了，請重拉一次", "Too small – drag again"))
            return
        close_overlay()
        left, top = vx + min(x0, ev.x), vy + min(y0, ev.y)
        master.after(200, lambda: confirm(left, top, w, h))

    cv.bind("<ButtonPress-1>", press)
    cv.bind("<B1-Motion>", drag)
    cv.bind("<ButtonRelease-1>", release)
    cv.bind("<ButtonRelease-3>", cancel)
    ov.bind("<Escape>", cancel)
    master.after(PICK_TIMEOUT_MS, cancel)           # 保險：放著不管也不會讓輔助器一直藏著

    def grab_focus() -> None:
        if state["closed"]:
            return
        try:
            ov.lift()
            ov.focus_force()
            ov.grab_set()
        except tk.TclError:
            pass
    grab_focus()
    ov.after(150, grab_focus)                       # 有些電腦第一次搶不到焦點（Esc 會沒反應）

    def anchor(left: int, top: int, w: int, h: int) -> Dict:
        """範圍中心底下是哪個視窗？認得到就鎖定，之後視窗搬位置也跟得上。"""
        try:
            hwnd = window_root_at(left + w // 2, top + h // 2)
            own = int(user32.GetAncestor(master.winfo_id(), 2) or 0)
            title = window_title(hwnd) if hwnd and hwnd != own else ""
            wr = window_rect(hwnd) if title else None
            if title and wr and title not in ("Program Manager",):
                l, t, r, b = snap_to_client((left, top, left + w, top + h), client_rect(hwnd))
                return make_region(l, t, r - l, b - t, title, (l - wr[0], t - wr[1]))
        except Exception:  # noqa: BLE001 — 鎖不到視窗就退回固定位置
            pass
        return make_region(left, top, w, h)

    def confirm(left: int, top: int, w: int, h: int) -> None:
        try:
            region = anchor(left, top, w, h)          # 可能吸附到視窗內容區（位置、大小會微調）
            snapped = (region["left"], region["top"], region["width"], region["height"]) != (left, top, w, h)
            left, top, w, h = region["left"], region["top"], region["width"], region["height"]
            shot = grab_screen(left, top, w, h)        # 主視窗還縮著，才不會被截進去
        except Exception as e:  # noqa: BLE001 — 任何錯都要把主視窗叫回來，不能讓程式「消失」
            _show_master(master)
            from tkinter import messagebox
            messagebox.showerror("", tr(f"抓不到畫面：{e}", f"Couldn't capture the screen: {e}"), parent=master)
            on_done(None)
            return
        _show_master(master)                           # 一定要先叫回來：transient 視窗跟著 master，master 縮著它就不會出現
        win = tk.Toplevel(master)
        win.title(tr("確認遊戲畫面範圍", "Confirm the game area"))
        win.transient(master)
        scale = min(1.0, 640 / w, 360 / h)
        im = Image.fromarray(shot).resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.BILINEAR)
        photo = ImageTk.PhotoImage(im)
        lbl = tk.Label(win, image=photo)
        lbl.image = photo
        lbl.pack(padx=8, pady=8)
        info = tr(f"範圍 {w}×{h}", f"Area {w}×{h}")
        if snapped:
            info += tr("（已自動對齊遊戲視窗的邊）", " (snapped to the game window's edges)")
        if region.get("title"):
            info += tr(f"　已鎖定視窗「{region['title']}」（搬動視窗會跟著走，改大小要重新圈選）",
                       f"   locked to “{region['title']}” (follows the window if you move it; resize → select again)")
        tk.Label(win, text=info, wraplength=640, justify="left").pack(anchor="w", padx=8)
        if ratio_off(w, h) > 0.05:
            tk.Label(win, text=tr("⚠ 長寬比不是 16:9，畫面會被拉伸，辨識可能變差。建議重框成 16:9。",
                                  "⚠ Not 16:9: the picture will be stretched and recognition may suffer. Re-select as 16:9 if you can."),
                     fg="#c0392b", wraplength=640, justify="left").pack(anchor="w", padx=8, pady=(2, 0))
        tk.Label(win, text=tr("上面這張就是輔助器以後看到的畫面。遊戲視窗之後不能被其他視窗蓋住或縮到最小，執行時滑鼠會被占用（F8 停止）。",
                              "This is what the helper will see. Keep the game window uncovered and not minimised; the mouse is in use while it runs (F8 stops)."),
                 fg="#555", wraplength=640, justify="left").pack(anchor="w", padx=8, pady=4)
        row = tk.Frame(win)
        row.pack(pady=8)

        def ok() -> None:
            win.destroy()
            on_done(region)

        def redo() -> None:
            win.destroy()
            pick_region(master, on_done, current)

        def no() -> None:
            win.destroy()
            on_done(None)

        tk.Button(row, text=tr("確定", "OK"), width=10, command=ok).pack(side="left", padx=4)
        tk.Button(row, text=tr("重新框選", "Select again"), width=10, command=redo).pack(side="left", padx=4)
        tk.Button(row, text=tr("取消", "Cancel"), width=10, command=no).pack(side="left", padx=4)
        win.protocol("WM_DELETE_WINDOW", no)
        win.bind("<Escape>", lambda _e: no())
        win.lift()
        win.focus_force()


__all__ = ["ScreenDevice", "ScreenError", "pick_region", "enable_dpi_awareness", "dpi_is_aware",
           "relaunch", "hide_launcher_console", "snap_to_client", "region_ok", "describe", "make_region", "ratio_off", "SERIAL"]
