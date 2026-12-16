"""錄製／重播腳本（12/07 使用者要求）：在 BlueStacks 裡手動操作一次，輔助器記下每一下點擊／滑動和間隔，
按「重播」就反覆照著播，直到按停止／F8、播滿輪數或分鐘、或耐久度到停手線。

錄製：`adb shell getevent -lt <觸控裝置>` 讀模擬器的觸控事件（用模擬器自己的時間戳，間隔準）。
BlueStacks 的觸控是 protocol A：每一格 ABS_MT_POSITION_X/Y＋SYN_MT_REPORT＋SYN_REPORT；
沒有座標的 SYN_REPORT＝手指放開。座標 0～32767（getevent -p 讀得到上限）。
雷電（12/16 實測 LDPlayer 14）是 protocol B：按下＝ABS_MT_TRACKING_ID n＋BTN_TOUCH DOWN＋X＋Y＋SYN_REPORT，
移動時只送有變的那一軸，放開＝TRACKING_ID ffffffff＋BTN_TOUCH UP。座標就是螢幕像素（0～1599／0～899）。
腳本存的是錄的那台的原始座標＋上限（max_x/max_y），重播時 TouchPipe 換算成這台的座標，所以 BlueStacks 錄的腳本雷電也能播。
錄製時另外一直截圖，記下「每一下按下去之前畫面是什麼」（面板／進攻視窗／其他）＝Action.expect。

重播：開一條一直連著的 `adb shell`，把 input_event（24 bytes：時間 16＋type 2＋code 2＋value 4）
用 printf 直接寫進觸控裝置——一下點擊約 0.1 秒，比 `input tap`（每次啟動一個 Java 程式）快很多。

12/07 晚使用者：「重播時要在我一樣的點擊位置重複我的操作，不要點到其他地方」。所以重播**只點錄到的座標**，
自己絕不多點任何一下（以前會點 (1000,400)／信件 X 關視窗）：
  * 錄的時候這一下前是面板／進攻視窗 → 重播先等畫面出現才點；等不到就這一下不點（不讓它點到地圖上別的格子）；
  * 面板上：只准點紅色「攻擊」本身，點下去前先讀耐久度（到停手線就暫停）；面板上的其他按鈕（宣戰、取消宣戰、
    駐守、別人主城的攻擊…）一律不點；點面板外面（關面板）照點；
  * 「行軍中／撤軍中」小視窗（上面有加速）開著 → 落在小視窗範圍的那幾下不點，等它自己關；
  * 戰鬥信件開著 → 不點，太久沒關就暫停，請使用者關掉。
"""
from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Callable, List, Optional, Tuple

import numpy as np

import vision as V
from i18n import tr

TOUCH_MAX_DEFAULT = 32767
SWIPE_MIN_PX = 15              # 按下到放開移動超過幾 px 算滑動
TAP_HOLD = 0.05                # 重播點擊時按住多久
EXPECT_TIMEOUT = 2.0           # 這一下要等的畫面（面板／進攻視窗）最多等幾秒，等不到就不點
EXPECT_POLL = 0.05
LEAD = 0.15                    # 截圖約 0.15 秒：提早一點開始看畫面，點擊仍照節奏
REC_AFTER_PREV = 0.2           # 錄製時：上一下按完多久之後的畫面才算「這一下之前的畫面」
REC_BEFORE = 0.08              # 錄製時：畫面要比這一下早多少（時間對齊的誤差）
MAIL_STOP = 6.0                # 戰鬥信件開著超過幾秒就暫停
POPUP_STOP = 25.0              # 行軍中小視窗開著超過幾秒就暫停
POPUP_X = (280, 780)           # 小視窗（立即召回＋加速）橫向範圍；上下位置跟著選中的隊伍卡片，所以整條都算（左邊是隊伍卡片，也不點）
ATTACK_BTN_HALF = (65, 30)     # 紅色「攻擊」鈕半寬、半高（約 120×55）
_NOWIN = 0x08000000 if os.name == "nt" else 0

_EV_LINE = re.compile(r"\[\s*([0-9.]+)\]\s+(\S+)\s+(\S+)\s+(\S+)")


@dataclass
class Action:
    t: float                       # 從腳本開始算幾秒
    kind: str                      # tap / swipe
    x: int                         # 觸控裝置原始座標（0～max）
    y: int
    x2: int = 0
    y2: int = 0
    dur: float = 0.0               # 按下到放開幾秒
    path: List[Tuple[float, int, int]] = field(default_factory=list)   # 滑動軌跡（相對時間, x, y）
    expect: str = "any"            # 錄的時候這一下前的畫面：panel（城堡／關口面板）、dialog（進攻視窗）、any（不用等）


@dataclass
class Macro:
    name: str
    max_x: int
    max_y: int
    actions: List[Action]
    origin: float = 0.0            # 第一下在模擬器時鐘的時間（只有剛錄好時有，用來對齊截圖；不存檔）

    @property
    def length(self) -> float:
        if not self.actions:
            return 0.0
        a = self.actions[-1]
        return a.t + a.dur

    def to_work(self, x: int, y: int) -> Tuple[int, int]:
        """原始座標 → 1280×720 工作座標（顯示、比對用）。"""
        return round(x * 1280 / self.max_x), round(y * 720 / self.max_y)

    def save(self, path: str) -> None:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"name": self.name, "max_x": self.max_x, "max_y": self.max_y,
                       "actions": [asdict(a) for a in self.actions]}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)

    @staticmethod
    def load(path: str) -> "Macro":
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        acts = [Action(**{**a, "path": [tuple(p) for p in a.get("path", [])], "expect": a.get("expect", "any")})
                for a in d["actions"]]
        return Macro(d.get("name", os.path.splitext(os.path.basename(path))[0]),
                     int(d.get("max_x", TOUCH_MAX_DEFAULT)), int(d.get("max_y", TOUCH_MAX_DEFAULT)), acts)


# ------------------------------------------------------------------ 解析 getevent
def parse_getevent(lines, max_x: int = TOUCH_MAX_DEFAULT, max_y: int = TOUCH_MAX_DEFAULT, name: str = "macro") -> Macro:
    """getevent -lt 的輸出 → Macro。protocol A（BlueStacks）跟 B（雷電）都認得。多指只取第一指。"""
    lines = list(lines)
    if not any("SYN_MT_REPORT" in ln for ln in lines) and any("ABS_MT_TRACKING_ID" in ln for ln in lines):
        return _parse_b(lines, max_x, max_y, name)
    actions: List[Action] = []
    x = y = None
    frame: List[Tuple[int, int]] = []
    cur: Optional[List[Tuple[float, int, int]]] = None
    t0: Optional[float] = None
    for line in lines:
        m = _EV_LINE.search(line)
        if not m:
            continue
        ts, _typ, code, val = float(m.group(1)), m.group(2), m.group(3), m.group(4)
        if code == "ABS_MT_POSITION_X":
            x = int(val, 16)
        elif code == "ABS_MT_POSITION_Y":
            y = int(val, 16)
        elif code == "SYN_MT_REPORT":
            if x is not None and y is not None:
                frame.append((x, y))
            x = y = None
        elif code == "SYN_REPORT":
            if frame:
                if cur is None:
                    cur = []
                cur.append((ts, frame[0][0], frame[0][1]))
            elif cur:
                if t0 is None:
                    t0 = cur[0][0]
                actions.append(_make_action(cur, ts, t0, max_x, max_y))
                cur = None
            frame = []
            x = y = None
    if cur:
        if t0 is None:
            t0 = cur[0][0]
        actions.append(_make_action(cur, cur[-1][0], t0, max_x, max_y))
    return Macro(name, max_x, max_y, actions, origin=t0 or 0.0)


def _parse_b(lines, max_x: int, max_y: int, name: str) -> Macro:
    """protocol B（雷電）：每個 slot 記著自己的座標，SYN_REPORT 時取 slot 0（第一指）的現況。"""
    actions: List[Action] = []
    slot = 0
    x = y = None
    touching = False
    went_down = went_up = moved = False
    cur: Optional[List[Tuple[float, int, int]]] = None
    t0: Optional[float] = None
    for line in lines:
        m = _EV_LINE.search(line)
        if not m:
            continue
        ts, code, val = float(m.group(1)), m.group(3), m.group(4)
        if code == "ABS_MT_SLOT":
            slot = int(val, 16)
        elif slot != 0:
            continue
        elif code == "ABS_MT_TRACKING_ID":
            if val.lower() == "ffffffff":
                went_up = True
            else:
                went_down = True
        elif code == "ABS_MT_POSITION_X":
            x, moved = int(val, 16), True
        elif code == "ABS_MT_POSITION_Y":
            y, moved = int(val, 16), True
        elif code == "SYN_REPORT":
            if went_down:
                touching, cur = True, []
            if touching and cur is not None and x is not None and y is not None and (moved or not cur):
                cur.append((ts, x, y))
            if went_up and touching:
                if cur:
                    if t0 is None:
                        t0 = cur[0][0]
                    actions.append(_make_action(cur, ts, t0, max_x, max_y))
                touching, cur = False, None
            went_down = went_up = moved = False
    if cur:
        if t0 is None:
            t0 = cur[0][0]
        actions.append(_make_action(cur, cur[-1][0], t0, max_x, max_y))
    return Macro(name, max_x, max_y, actions, origin=t0 or 0.0)


def _make_action(pts, up_ts: float, t0: float, max_x: int, max_y: int) -> Action:
    s, e = pts[0], pts[-1]
    dx = (e[1] - s[1]) * 1280 / max_x
    dy = (e[2] - s[2]) * 720 / max_y
    dur = max(0.0, up_ts - s[0])
    if (dx * dx + dy * dy) ** 0.5 > SWIPE_MIN_PX:
        path = [(round(p[0] - s[0], 3), p[1], p[2]) for p in pts]
        return Action(round(s[0] - t0, 3), "swipe", s[1], s[2], e[1], e[2], round(dur, 3), path)
    return Action(round(s[0] - t0, 3), "tap", s[1], s[2], dur=round(dur, 3))


def _device_blocks(getevent_p: str):
    """getevent -pl 的輸出 → [(裝置路徑, 那一段文字)]。"""
    out, dev, buf = [], None, []
    for line in getevent_p.splitlines():
        m = re.match(r"add device \d+:\s+(\S+)", line)
        if m:
            if dev:
                out.append((dev, "\n".join(buf)))
            dev, buf = m.group(1), []
        elif dev:
            buf.append(line)
    if dev:
        out.append((dev, "\n".join(buf)))
    return out


def find_touch_device(getevent_p: str) -> Tuple[Optional[str], int, int]:
    """getevent -pl 的輸出 → (有 ABS_MT_POSITION_X 的裝置, x 上限, y 上限)。"""
    for dev, text in _device_blocks(getevent_p):
        mx = re.search(r"ABS_MT_POSITION_X\s*:.*max (\d+)", text)
        if mx:
            my = re.search(r"ABS_MT_POSITION_Y\s*:.*max (\d+)", text)
            return dev, int(mx.group(1)), int(my.group(1)) if my else int(mx.group(1))
    return None, TOUCH_MAX_DEFAULT, TOUCH_MAX_DEFAULT


def touch_is_protocol_b(getevent_p: str, dev: str) -> bool:
    """這個觸控裝置是不是 protocol B（有 ABS_MT_SLOT／ABS_MT_TRACKING_ID，雷電）。BlueStacks 沒有＝A。"""
    for d, text in _device_blocks(getevent_p):
        if d == dev:
            return "ABS_MT_SLOT" in text or "ABS_MT_TRACKING_ID" in text
    return False


# ------------------------------------------------------------------ 送觸控
def _ev(typ: int, code: int, value: int) -> bytes:
    return b"\0" * 16 + typ.to_bytes(2, "little") + code.to_bytes(2, "little") + (value & 0xFFFFFFFF).to_bytes(4, "little")


def _down(x: int, y: int) -> bytes:
    return _ev(3, 0x35, x) + _ev(3, 0x36, y) + _ev(0, 2, 0) + _ev(0, 0, 0)


def _up() -> bytes:
    return _ev(0, 2, 0) + _ev(0, 0, 0)


# protocol B（雷電）：EV_ABS 0x2f＝SLOT、0x39＝TRACKING_ID、0x35/0x36＝X/Y；EV_KEY 0x14a＝BTN_TOUCH
def _down_b(x: int, y: int, tid: int) -> bytes:
    return (_ev(3, 0x2F, 0) + _ev(3, 0x39, tid) + _ev(1, 0x14A, 1) + _ev(3, 0x35, x) + _ev(3, 0x36, y)
            + _ev(0, 0, 0))


def _move_b(x: int, y: int) -> bytes:
    return _ev(3, 0x35, x) + _ev(3, 0x36, y) + _ev(0, 0, 0)


def _up_b() -> bytes:
    return _ev(3, 0x2F, 0) + _ev(3, 0x39, -1) + _ev(1, 0x14A, 0) + _ev(0, 0, 0)


def _printf(data: bytes, dev: str) -> str:
    return "printf '" + "".join(f"\\{b:03o}" for b in data) + f"' > {dev}"


class TouchPipe:
    """一條一直開著的 adb shell，把觸控事件直接寫進觸控裝置。命令是排隊執行的（不等它做完）。
    proto_b＝雷電那種 protocol B；src_max／dst_max＝腳本錄的那台／這台的座標上限（不一樣就換算）。"""

    def __init__(self, adb_path: str, serial: str, dev: str, popen=subprocess.Popen, proto_b: bool = False,
                 src_max: Optional[Tuple[int, int]] = None, dst_max: Optional[Tuple[int, int]] = None) -> None:
        self.dev = dev
        self.proto_b = proto_b
        self.src_max, self.dst_max = src_max, dst_max
        self._tid = 0
        self.p = popen([adb_path, "-s", serial, "shell"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, creationflags=_NOWIN)

    def _send(self, cmd: str) -> None:
        self.p.stdin.write((cmd + "\n").encode("ascii"))
        self.p.stdin.flush()

    def _map(self, x: int, y: int) -> Tuple[int, int]:
        if not self.src_max or not self.dst_max or tuple(self.src_max) == tuple(self.dst_max):
            return x, y
        (sx, sy), (dx, dy) = self.src_max, self.dst_max
        return (min(dx, max(0, round(x * dx / max(1, sx)))), min(dy, max(0, round(y * dy / max(1, sy)))))

    def _down(self, x: int, y: int) -> bytes:
        x, y = self._map(x, y)
        if self.proto_b:
            self._tid = (self._tid + 1) % 60000
            return _down_b(x, y, self._tid)
        return _down(x, y)

    def _move(self, x: int, y: int) -> bytes:
        x, y = self._map(x, y)
        return _move_b(x, y) if self.proto_b else _down(x, y)

    def _up(self) -> bytes:
        return _up_b() if self.proto_b else _up()

    def tap(self, x: int, y: int, hold: float = TAP_HOLD) -> None:
        self._send(f"{_printf(self._down(x, y), self.dev)}; sleep {hold:.3f}; {_printf(self._up(), self.dev)}")

    def swipe(self, path: List[Tuple[float, int, int]], dur: float) -> None:
        parts = []
        prev = 0.0
        for k, (t, x, y) in enumerate(path):
            if t - prev > 0.005:
                parts.append(f"sleep {t - prev:.3f}")
            parts.append(_printf(self._down(x, y) if k == 0 else self._move(x, y), self.dev))
            prev = t
        if dur - prev > 0.005:
            parts.append(f"sleep {dur - prev:.3f}")
        parts.append(_printf(self._up(), self.dev))
        self._send("; ".join(parts))

    def close(self) -> None:
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            self.p.wait(timeout=2)
        except Exception:
            self.p.kill()


# ------------------------------------------------------------------ 畫面狀態
def screen_state(img: np.ndarray) -> str:
    """mail（戰鬥信件）、dialog（進攻視窗）、popup（行軍中／撤軍中小視窗，上面有加速）、panel（有面板）、map（其他）。"""
    if V.mail_open(img):
        return "mail"
    if V.cards_overlay_open(img):
        return "dialog" if V.find_attack_dialog(img) is not None else "popup"
    if V.find_any_panel(img) is not None:
        return "panel"
    return "map"


def assign_expectations(actions: List[Action], press: List[float], frames: List[Tuple[float, str]]) -> None:
    """錄製時的截圖 → 每一下的 expect。press＝每一下按下的時間（跟 frames 同一個時鐘）；frames＝[(截圖時間, 狀態)]。
    只看「上一下放開 REC_AFTER_PREV 秒後～這一下前 REC_BEFORE 秒」的最後一張（太靠近上一下的還是上一個畫面的殘影）。
    只記 panel／dialog；地圖、小視窗、沒截到都當 any＝重播時不用等。"""
    frames = sorted(frames)
    for i, a in enumerate(actions):
        if i:
            prev = actions[i - 1]
            lo = press[i - 1] + prev.dur + REC_AFTER_PREV
        else:
            lo = press[i] - 1.0
        hi = press[i] - REC_BEFORE
        seen = [st for t, st in frames if lo <= t <= hi]
        a.expect = seen[-1] if seen and seen[-1] in ("panel", "dialog") else "any"


def clock_offset(lines: List[Tuple[float, str]]) -> Optional[float]:
    """getevent 一行一行的（電腦收到的時間, 內容）→ 電腦時間－模擬器時間。adb 會一批一批送，取最小值（最沒被延遲的那行）。"""
    best = None
    for pc, line in lines:
        m = _EV_LINE.search(line)
        if m:
            d = pc - float(m.group(1))
            best = d if best is None else min(best, d)
    return best


# ------------------------------------------------------------------ 錄製
class Recorder:
    """按「開始錄製」→ 背景讀 getevent、一直截圖認畫面；按「停止錄製」→ 解析成 Macro，並記下每一下前的畫面。"""

    def __init__(self, adb_path: str, serial: str, dev: str, max_x: int, max_y: int, screen=None,
                 popen=subprocess.Popen) -> None:
        self.max_x, self.max_y = max_x, max_y
        self.lines: List[Tuple[float, str]] = []
        self.frames: List[Tuple[float, str]] = []
        self.screen = screen
        self._quit = threading.Event()
        self.p = popen([adb_path, "-s", serial, "shell", "getevent", "-lt", dev],
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_NOWIN)
        self.threads = [threading.Thread(target=self._read, daemon=True)]
        if screen is not None:
            self._q: "queue.Queue" = queue.Queue()
            self.threads += [threading.Thread(target=self._capture, daemon=True),
                             threading.Thread(target=self._classify, daemon=True)]
        for th in self.threads:
            th.start()

    def _read(self) -> None:
        for raw in iter(self.p.stdout.readline, b""):
            self.lines.append((time.monotonic(), raw.decode("utf-8", "replace")))

    def _capture(self) -> None:
        while not self._quit.is_set():
            t0 = time.monotonic()
            try:
                img = self.screen.screenshot()
            except Exception:  # noqa: BLE001  截圖失敗就少一張，不影響錄觸控
                if self._quit.wait(0.3):
                    break
                continue
            self._q.put((t0 + 0.05, img))       # screencap 抓的是剛開始那一刻的畫面
        self._q.put(None)

    def _classify(self) -> None:
        while True:
            item = self._q.get()
            if item is None:
                return
            t, img = item
            try:
                st = screen_state(img)
            except Exception:  # noqa: BLE001
                st = "map"
            self.frames.append((t, st))

    def stop(self, name: str) -> Macro:
        time.sleep(0.6)            # adb 會一批一批送：等最後一批（停止錄製那下是在電腦上按的，不在模擬器裡）
        self._quit.set()
        self.p.kill()
        deadline = time.monotonic() + 4.0          # 這是在介面執行緒上跑：最多卡 4 秒（截圖卡住就少那幾張）
        for th in self.threads:
            th.join(timeout=max(0.0, deadline - time.monotonic()))
        m = parse_getevent([line for _, line in self.lines], self.max_x, self.max_y, name)
        off = clock_offset(self.lines)
        if self.frames and m.actions and off is not None:
            assign_expectations(m.actions, [m.origin + a.t + off for a in m.actions], self.frames)
        return m


# ------------------------------------------------------------------ 重播
@dataclass
class PlayOptions:
    mode: str = "recorded"         # recorded＝照錄的節奏；fixed＝固定間隔
    speed: float = 1.0             # recorded：幾倍速
    interval: float = 0.4          # fixed：每下隔幾秒
    round_wait: float = 0.0        # 每輪播完後等幾秒
    max_rounds: int = 0            # 0＝不限
    max_minutes: float = 0.0       # 0＝不限
    stop_at: int = 0               # 耐久度 ≤ 這個就暫停（0＝只在耐久度 0 時停）


class StopPlay(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _inside(x: int, y: int, rect: Tuple[int, int, int, int]) -> bool:
    return rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]


def castle_panel_rect(p) -> Tuple[int, int, int, int]:
    """城堡／關口面板大概的範圍（從「耐久度」標籤推；寧可大一點）。"""
    lx, ly = p.label_xy
    return lx - 170, ly - 115, lx + 310, ly + V.BUTTON_DY[p.kind][1]


def other_panel_rect(star: Tuple[int, int]) -> Tuple[int, int, int, int]:
    """別的面板（別人的城、空地…）大概的範圍（從右上角星星旗子推）。"""
    sx, sy = star
    return sx - 365, sy - 15, sx + 100, sy + 530


class Player:
    """反覆播放腳本。dev＝AdbDevice（只用來截圖）；pipe＝TouchPipe（照錄的座標快速點）。
    重播只點錄到的座標，不會自己多點任何一下；看到不能點的畫面就這一下不點。"""

    def __init__(self, dev, pipe, macro: Macro, opts: PlayOptions, log: Callable[[str], None],
                 stop_event: threading.Event, sleep: Optional[Callable[[float], None]] = None,
                 now: Callable[[], float] = time.monotonic, find_panel=None,
                 on_progress: Optional[Callable[[int, int, Optional[int]], None]] = None) -> None:
        self.dev, self.pipe, self.m, self.o = dev, pipe, macro, opts
        self.log = log
        self.stop_event = stop_event
        self._sleep = sleep or self._real_sleep
        self._now = now
        self.find_panel = find_panel or V.find_castle_panel
        self.on_progress = on_progress
        self.rounds = 0
        self.taps = 0
        self.skipped = 0
        self.durability: Optional[int] = None
        self._mail_since: Optional[float] = None
        self._popup_since: Optional[float] = None
        self._last_skip = ("", -1e9)

    def _real_sleep(self, sec: float) -> None:
        if self.stop_event.wait(sec):
            raise StopPlay(tr("已停止", "Stopped"))

    def sleep(self, sec: float) -> None:
        if self.stop_event.is_set():
            raise StopPlay(tr("已停止", "Stopped"))
        if sec > 0:
            self._sleep(sec)

    def gap(self, i: int) -> float:
        """第 i 下跟前一下隔幾秒。"""
        if i == 0:
            return 0.0
        if self.o.mode == "fixed":
            return max(0.0, self.o.interval)
        prev = self.m.actions[i - 1]
        return max(0.0, (self.m.actions[i].t - prev.t) / max(0.1, self.o.speed))

    # -------------------------------------------------- 看畫面
    def look(self) -> Tuple[np.ndarray, str]:
        img = self.dev.screenshot()
        return img, screen_state(img)

    def wait_screen(self, a: Action) -> Tuple[np.ndarray, str]:
        """錄的時候這一下前是面板／進攻視窗：等它出現（最多 EXPECT_TIMEOUT 秒）。"""
        deadline = self._now() + EXPECT_TIMEOUT
        while True:
            img, st = self.look()
            if a.expect in ("any", st) or st == "mail" or self._now() >= deadline:
                return img, st
            self.sleep(EXPECT_POLL)

    def skip(self, zh: str, en: str) -> bool:
        self.skipped += 1
        msg = tr(zh, en)
        last, at = self._last_skip
        if msg != last or self._now() - at > 30:          # 同一句 30 秒內只記一次
            self.log(msg)
            self._last_skip = (msg, self._now())
        return False

    def limit_hit(self, p) -> bool:
        return p.wall_down or (self.o.stop_at > 0 and p.durability <= self.o.stop_at)

    def limit_reason(self, p) -> str:
        what = tr("關口", "checkpoint") if p.kind == "gate" else tr("城牆", "wall")
        if p.wall_down:
            return tr(f"{what}耐久度 0（已破），自動暫停重播", f"The {what} durability is 0 (broken); playback paused")
        from bot import fmt_amount
        return tr(f"{what}耐久度剩 {p.durability:,}，已到停手線 {fmt_amount(self.o.stop_at)}，自動暫停重播"
                  f"（共點了 {self.taps} 下）",
                  f"The {what} durability is down to {p.durability:,}, at your limit of {fmt_amount(self.o.stop_at)}; "
                  f"playback paused ({self.taps} taps)")

    def durability_ok(self, p) -> bool:
        """面板上讀到的耐久度：到停手線（或 0）就再截一張確認（OCR 偶爾少讀一位數），確定了就暫停。
        回傳 False＝讀到停手線但確認不了，這一下先別按。"""
        if p.button == "own" or p.durability is None:
            return True
        self.durability = p.durability
        if not self.limit_hit(p):
            return True
        self.sleep(0.1)
        p2 = self.find_panel(self.dev.screenshot())
        if p2 is not None and p2.durability is not None:
            self.durability = p2.durability
            if self.limit_hit(p2):
                raise StopPlay(self.limit_reason(p2))
            return True                                     # 第二次沒到＝第一次讀錯
        return self.skip("讀到耐久度到停手線，但第二次確認時面板不見了：這一下先不點",
                         "Durability looked at the limit but the panel was gone on the re-check: skipping this tap")

    def panel_ok(self, img: np.ndarray, x: int, y: int) -> bool:
        p = self.find_panel(img)
        for _ in range(4):                                  # 面板淡入中按鈕還沒出來：再看一下
            if p is None or p.button != "none":
                break
            self.sleep(0.1)
            img = self.dev.screenshot()
            p = self.find_panel(img)
        if p is None:
            star = V.find_any_panel(img)
            if star is not None and _inside(x, y, other_panel_rect(star)):
                return self.skip("開著的不是城堡／關口面板（可能是別人的城或空地），這一下會點在面板上：不點",
                                 "The open panel isn't the castle/checkpoint (another city or an empty tile) and this tap "
                                 "would land on it: skipped")
            return True
        if not self.durability_ok(p):
            return False
        if not _inside(x, y, castle_panel_rect(p)):
            return True                                     # 點面板外面＝關面板，照點
        if p.button == "red" and p.button_xy is not None:
            bx, by = p.button_xy
            if abs(x - bx) <= ATTACK_BTN_HALF[0] and abs(y - by) <= ATTACK_BTN_HALF[1]:
                return True
            return self.skip("這一下會點在面板上、但不是紅色「攻擊」鈕（可能是取消宣戰等）：不點",
                             "This tap would land on the panel but not on the red Attack button (e.g. Cancel declaration): skipped")
        if p.button == "yellow":
            return self.skip("保護期（面板是黃色宣戰）：面板上的按鈕不點，等人宣戰",
                             "Protection period (yellow Declare war): not tapping the panel buttons")
        if p.button == "wait":
            return self.skip("宣戰還沒完成（攻擊是灰的）：面板上的按鈕不點",
                             "The declaration isn't active yet (Attack is grey): not tapping the panel buttons")
        if p.button == "own":
            return self.skip("這是自己聯盟的城（駐守／捐獻）：面板上的按鈕不點",
                             "This is your own alliance's castle (garrison/donate): not tapping the panel buttons")
        return self.skip("面板上的攻擊鈕還沒出來：這一下不點", "The Attack button hasn't appeared yet: skipped")

    def allowed(self, a: Action, img: np.ndarray, st: str) -> bool:
        """這一下能不能照錄的座標點下去。不能點的畫面只會「這一下不點」，絕不改點別的地方。"""
        x, y = self.m.to_work(a.x, a.y)
        now = self._now()
        if st != "mail":
            self._mail_since = None
        if st != "popup":
            self._popup_since = None
        if st == "mail":
            if self._mail_since is None:
                self._mail_since = now
            if now - self._mail_since >= MAIL_STOP:
                raise StopPlay(tr("戰鬥信件一直開著，自動暫停重播（輔助器不會自己去點別的地方關它）。關掉信件後再按「重播腳本」。",
                                  "A battle report stayed open, so playback paused (the assistant won't tap anywhere else to "
                                  "close it). Close it, then press Play again."))
            return self.skip("戰鬥信件開著：這一下不點", "A battle report is open: skipped this tap")
        if a.expect != "any" and st != a.expect:
            what = tr("城堡／關口面板", "the castle/checkpoint panel") if a.expect == "panel" else tr("進攻視窗", "the attack window")
            return self.skip(f"等了 {EXPECT_TIMEOUT:g} 秒沒看到{what}：這一下不點（以免點到地圖上別的地方）",
                             f"{what} didn't show up within {EXPECT_TIMEOUT:g}s: skipped this tap (so it doesn't hit "
                             f"something else on the map)")
        if st == "popup":
            if self._popup_since is None:
                self._popup_since = now
            if now - self._popup_since >= POPUP_STOP:
                raise StopPlay(tr("「行軍中／撤軍中」小視窗（上面有加速）一直開著，自動暫停重播。關掉它後再按「重播腳本」。",
                                  "A marching/returning popup (with Speed Up) stayed open, so playback paused. Close it, "
                                  "then press Play again."))
            if x <= POPUP_X[1]:
                return self.skip("「行軍中／撤軍中」小視窗開著（上面有加速），這一下會點在小視窗或隊伍卡片上：不點",
                                 "A marching/returning popup (with Speed Up) is open and this tap would land on it or on "
                                 "the team cards: skipped")
            return True
        if st == "panel":
            return self.panel_ok(img, x, y)
        return True

    # -------------------------------------------------- 播放
    def play_round(self) -> None:
        last = self._now()
        for i, a in enumerate(self.m.actions):
            target = last + self.gap(i)
            self.sleep(target - self._now() - LEAD)        # 提早一點開始看畫面，點擊仍照節奏
            img, st = self.wait_screen(a)
            ok = self.allowed(a, img, st)
            self.sleep(target - self._now())
            last = max(target, self._now())
            if not ok:
                continue
            if a.kind == "swipe" and a.path:
                self.pipe.swipe(a.path, a.dur)
            else:
                self.pipe.tap(a.x, a.y)
            self.taps += 1
        # 最後一下（滑動）要做完才算這輪結束
        tail = self.m.actions[-1].dur if self.m.actions else 0.0
        self.sleep(tail)

    def run(self) -> None:
        if not self.m.actions:
            raise StopPlay(tr("腳本是空的（錄製時沒有點到模擬器）", "The script is empty (nothing was tapped while recording)"))
        start = self._now()
        waits = sum(a.expect != "any" for a in self.m.actions)
        self.log(tr(f"開始重播「{self.m.name}」：{len(self.m.actions)} 下（{waits} 下會先等畫面出現），一輪約 {self.round_seconds():.1f} 秒",
                    f"Playing \"{self.m.name}\": {len(self.m.actions)} actions ({waits} wait for their screen), "
                    f"about {self.round_seconds():.1f}s per round"))
        while True:
            self.play_round()
            self.rounds += 1
            if self.on_progress:
                self.on_progress(self.rounds, self.taps, self.durability)
            if self.o.max_rounds and self.rounds >= self.o.max_rounds:
                raise StopPlay(tr(f"已播完 {self.rounds} 輪，停止", f"Played {self.rounds} round(s), stopping"))
            if self.o.max_minutes and self._now() - start >= self.o.max_minutes * 60:
                raise StopPlay(tr(f"已播滿 {self.o.max_minutes:g} 分鐘（{self.rounds} 輪），停止",
                                  f"Played for {self.o.max_minutes:g} minutes ({self.rounds} rounds), stopping"))
            self.sleep(self.o.round_wait)

    def round_seconds(self) -> float:
        n = len(self.m.actions)
        if self.o.mode == "fixed":
            body = max(0, n - 1) * self.o.interval
        else:
            body = (self.m.actions[-1].t / max(0.1, self.o.speed)) if n else 0.0
        return body + (self.m.actions[-1].dur if n else 0.0) + self.o.round_wait


def macros_dir(app_dir: str) -> str:
    d = os.path.join(app_dir, "macros")
    os.makedirs(d, exist_ok=True)
    return d


def list_macros(app_dir: str) -> List[str]:
    d = macros_dir(app_dir)
    files = [f for f in os.listdir(d) if f.endswith(".json")]
    files.sort(key=lambda f: os.path.getmtime(os.path.join(d, f)), reverse=True)
    return [os.path.splitext(f)[0] for f in files]


def touch_details(adb_path: str, serial: str) -> Tuple[str, int, int, bool]:
    """(觸控裝置, x 上限, y 上限, 是不是 protocol B)。"""
    out = subprocess.run([adb_path, "-s", serial, "shell", "getevent", "-pl"], capture_output=True, timeout=8,
                         creationflags=_NOWIN).stdout.decode("utf-8", "replace")
    dev, mx, my = find_touch_device(out)
    if dev is None:
        raise OSError(tr("找不到模擬器的觸控裝置", "Couldn't find the emulator's touch device"))
    return dev, mx, my, touch_is_protocol_b(out, dev)


def touch_info(adb_path: str, serial: str) -> Tuple[str, int, int]:
    """找模擬器的觸控裝置（BlueStacks 是 /dev/input/event4「BlueStacks Virtual Touch」）。"""
    out = subprocess.run([adb_path, "-s", serial, "shell", "getevent", "-pl"], capture_output=True, timeout=8,
                         creationflags=_NOWIN).stdout.decode("utf-8", "replace")
    dev, mx, my = find_touch_device(out)
    if dev is None:
        raise OSError(tr("找不到模擬器的觸控裝置", "Couldn't find the emulator's touch device"))
    return dev, mx, my
