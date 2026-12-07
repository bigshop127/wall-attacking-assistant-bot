"""錄製／重播腳本（12/07 使用者要求）：在 BlueStacks 裡手動操作一次，輔助器記下每一下點擊／滑動和間隔，
按「重播」就反覆照著播，直到按停止／F8、播滿輪數或分鐘、或耐久度到停手線。

錄製：`adb shell getevent -lt <觸控裝置>` 讀模擬器的觸控事件（用模擬器自己的時間戳，間隔準）。
BlueStacks 的觸控是 protocol A：每一格 ABS_MT_POSITION_X/Y＋SYN_MT_REPORT＋SYN_REPORT；
沒有座標的 SYN_REPORT＝手指放開。座標 0～32767（getevent -p 讀得到上限）。

重播：開一條一直連著的 `adb shell`，把 input_event（24 bytes：時間 16＋type 2＋code 2＋value 4）
用 printf 直接寫進觸控裝置——一下點擊約 0.1 秒，比 `input tap`（每次啟動一個 Java 程式）快很多。

安全（使用者：絕對禁止點加速、不准點戰報）：每一下前先截一張圖——
  * 「行軍中／撤軍中」小視窗（左邊大卡片在、卻不是進攻視窗）→ 這一下不點，點右邊地圖空白處關掉；
  * 戰鬥信件開著 → 這一下不點，按右上角 X 關掉。
另外背景執行緒拿最新的畫面認城堡／關口面板讀耐久度：連兩次 ≤ 停手線（或 0）就停。
"""
from __future__ import annotations

import json
import os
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
CLOSE_DIALOG = (1000, 400)     # 跟 bot.CLOSE_DIALOG 同一點（地圖右邊空白處，避開小視窗的加速／立即召回）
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


@dataclass
class Macro:
    name: str
    max_x: int
    max_y: int
    actions: List[Action]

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
        acts = [Action(**{**a, "path": [tuple(p) for p in a.get("path", [])]}) for a in d["actions"]]
        return Macro(d.get("name", os.path.splitext(os.path.basename(path))[0]),
                     int(d.get("max_x", TOUCH_MAX_DEFAULT)), int(d.get("max_y", TOUCH_MAX_DEFAULT)), acts)


# ------------------------------------------------------------------ 解析 getevent
def parse_getevent(lines, max_x: int = TOUCH_MAX_DEFAULT, max_y: int = TOUCH_MAX_DEFAULT, name: str = "macro") -> Macro:
    """getevent -lt 的輸出 → Macro。只看 protocol A（BlueStacks Virtual Touch）。多指只取第一指。"""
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
    return Macro(name, max_x, max_y, actions)


def _make_action(pts, up_ts: float, t0: float, max_x: int, max_y: int) -> Action:
    s, e = pts[0], pts[-1]
    dx = (e[1] - s[1]) * 1280 / max_x
    dy = (e[2] - s[2]) * 720 / max_y
    dur = max(0.0, up_ts - s[0])
    if (dx * dx + dy * dy) ** 0.5 > SWIPE_MIN_PX:
        path = [(round(p[0] - s[0], 3), p[1], p[2]) for p in pts]
        return Action(round(s[0] - t0, 3), "swipe", s[1], s[2], e[1], e[2], round(dur, 3), path)
    return Action(round(s[0] - t0, 3), "tap", s[1], s[2], dur=round(dur, 3))


def find_touch_device(getevent_p: str) -> Tuple[Optional[str], int, int]:
    """getevent -pl 的輸出 → (有 ABS_MT_POSITION_X 的裝置, x 上限, y 上限)。"""
    dev = None
    best = (None, TOUCH_MAX_DEFAULT, TOUCH_MAX_DEFAULT)
    mx = my = None
    for line in getevent_p.splitlines():
        m = re.match(r"add device \d+:\s+(\S+)", line)
        if m:
            if dev and mx:
                return dev, mx, my or mx
            dev, mx, my = m.group(1), None, None
            continue
        m = re.search(r"ABS_MT_POSITION_([XY])\s*:.*max (\d+)", line)
        if m:
            if m.group(1) == "X":
                mx = int(m.group(2))
            else:
                my = int(m.group(2))
    if dev and mx:
        return dev, mx, my or mx
    return best


# ------------------------------------------------------------------ 送觸控
def _ev(typ: int, code: int, value: int) -> bytes:
    return b"\0" * 16 + typ.to_bytes(2, "little") + code.to_bytes(2, "little") + (value & 0xFFFFFFFF).to_bytes(4, "little")


def _down(x: int, y: int) -> bytes:
    return _ev(3, 0x35, x) + _ev(3, 0x36, y) + _ev(0, 2, 0) + _ev(0, 0, 0)


def _up() -> bytes:
    return _ev(0, 2, 0) + _ev(0, 0, 0)


def _printf(data: bytes, dev: str) -> str:
    return "printf '" + "".join(f"\\{b:03o}" for b in data) + f"' > {dev}"


class TouchPipe:
    """一條一直開著的 adb shell，把觸控事件直接寫進觸控裝置。命令是排隊執行的（不等它做完）。"""

    def __init__(self, adb_path: str, serial: str, dev: str, popen=subprocess.Popen) -> None:
        self.dev = dev
        self.p = popen([adb_path, "-s", serial, "shell"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, creationflags=_NOWIN)

    def _send(self, cmd: str) -> None:
        self.p.stdin.write((cmd + "\n").encode("ascii"))
        self.p.stdin.flush()

    def tap(self, x: int, y: int, hold: float = TAP_HOLD) -> None:
        self._send(f"{_printf(_down(x, y), self.dev)}; sleep {hold:.3f}; {_printf(_up(), self.dev)}")

    def swipe(self, path: List[Tuple[float, int, int]], dur: float) -> None:
        parts = []
        prev = 0.0
        for t, x, y in path:
            if t - prev > 0.005:
                parts.append(f"sleep {t - prev:.3f}")
            parts.append(_printf(_down(x, y), self.dev))
            prev = t
        if dur - prev > 0.005:
            parts.append(f"sleep {dur - prev:.3f}")
        parts.append(_printf(_up(), self.dev))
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


# ------------------------------------------------------------------ 錄製
class Recorder:
    """按「開始錄製」→ 背景讀 getevent；按「停止錄製」→ 解析成 Macro。"""

    def __init__(self, adb_path: str, serial: str, dev: str, max_x: int, max_y: int) -> None:
        self.max_x, self.max_y = max_x, max_y
        self.lines: List[str] = []
        self.p = subprocess.Popen([adb_path, "-s", serial, "shell", "getevent", "-lt", dev],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_NOWIN)
        self.th = threading.Thread(target=self._read, daemon=True)
        self.th.start()

    def _read(self) -> None:
        for raw in iter(self.p.stdout.readline, b""):
            self.lines.append(raw.decode("utf-8", "replace"))

    def stop(self, name: str) -> Macro:
        time.sleep(0.6)            # adb 會一批一批送：等最後一批（停止錄製那下是在電腦上按的，不在模擬器裡）
        self.p.kill()
        self.th.join(timeout=2)
        return parse_getevent(self.lines, self.max_x, self.max_y, name)


# ------------------------------------------------------------------ 重播
@dataclass
class PlayOptions:
    mode: str = "recorded"         # recorded＝照錄的節奏；fixed＝固定間隔
    speed: float = 1.0             # recorded：幾倍速
    interval: float = 0.4          # fixed：每下隔幾秒
    round_wait: float = 0.0        # 每輪播完後等幾秒
    max_rounds: int = 0            # 0＝不限
    max_minutes: float = 0.0       # 0＝不限
    stop_at: int = 0               # 耐久度 ≤ 這個就停（0＝只在耐久度 0 時停）


class StopPlay(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class DurabilityWatch:
    """背景認最新一張畫面上的城堡／關口面板、讀耐久度（認面板一張要約 0.4 秒，不能卡住重播）。"""

    def __init__(self, stop_at: int, log: Callable[[str], None], find_panel=V.find_castle_panel) -> None:
        self.stop_at = stop_at
        self.log = log
        self.find_panel = find_panel
        self._img: Optional[np.ndarray] = None
        self._cv = threading.Condition()
        self._quit = False
        self.low = 0
        self.zero = 0
        self.durability: Optional[int] = None
        self.reason: Optional[str] = None
        self.th = threading.Thread(target=self._run, daemon=True)
        self.th.start()

    def feed(self, img: np.ndarray) -> None:
        with self._cv:
            self._img = img
            self._cv.notify()

    def close(self) -> None:
        with self._cv:
            self._quit = True
            self._cv.notify()

    def check(self, img: np.ndarray) -> None:
        p = self.find_panel(img)
        if p is None or p.button in ("own",) or p.durability is None:
            return
        self.durability = p.durability
        if p.wall_down:
            self.zero += 1
            self.low = 0
            if self.zero >= 2:
                what = tr("關口", "checkpoint") if p.kind == "gate" else tr("城牆", "wall")
                self.reason = tr(f"{what}耐久度 0（已破），停止重播", f"The {what} durability is 0 (broken), stopping playback")
            return
        self.zero = 0
        if self.stop_at > 0 and p.durability <= self.stop_at:
            self.low += 1
            if self.low >= 2:
                self.reason = tr(f"耐久度剩 {p.durability:,}，已到停手線，停止重播",
                                 f"Durability is down to {p.durability:,}, at your stop limit; stopping playback")
        else:
            self.low = 0

    def _run(self) -> None:
        while True:
            with self._cv:
                while self._img is None and not self._quit:
                    self._cv.wait()
                if self._quit:
                    return
                img, self._img = self._img, None
            try:
                self.check(img)
            except Exception as e:  # noqa: BLE001  背景認圖出錯不影響重播
                self.log(f"durability watch: {type(e).__name__}: {e}")


class Player:
    """反覆播放腳本。dev＝AdbDevice（截圖、安全的關閉點擊）；pipe＝TouchPipe（照錄的座標快速點）。"""

    def __init__(self, dev, pipe, macro: Macro, opts: PlayOptions, log: Callable[[str], None],
                 stop_event: threading.Event, sleep: Optional[Callable[[float], None]] = None,
                 now: Callable[[], float] = time.monotonic, watch: Optional[DurabilityWatch] = None,
                 on_progress: Optional[Callable[[int, int, Optional[int]], None]] = None) -> None:
        self.dev, self.pipe, self.m, self.o = dev, pipe, macro, opts
        self.log = log
        self.stop_event = stop_event
        self._sleep = sleep or self._real_sleep
        self._now = now
        self.watch = watch if watch is not None else DurabilityWatch(opts.stop_at, log)
        self.on_progress = on_progress
        self.rounds = 0
        self.taps = 0
        self.skipped = 0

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

    def safe_to_tap(self) -> bool:
        """截一張看看：危險畫面就關掉、這一下不點。"""
        img = self.dev.screenshot()
        self.watch.feed(img)
        if V.mail_open(img):
            self.dev.tap(*V.MAIL_CLOSE)
            self.skipped += 1
            self.log(tr("戰鬥信件開著：按 X 關掉，這一下不點", "Battle report open: closed it with X, skipped this tap"))
            return False
        if V.cards_overlay_open(img) and V.find_attack_dialog(img) is None:
            self.dev.tap(*CLOSE_DIALOG)
            self.skipped += 1
            self.log(tr("跳出行軍中／撤軍中小視窗（上面有加速）：點外面關掉，這一下不點",
                        "A marching/returning popup (with Speed Up) appeared: closed it from outside, skipped this tap"))
            return False
        return True

    def play_round(self) -> None:
        last = self._now()
        for i, a in enumerate(self.m.actions):
            if self.watch.reason:
                raise StopPlay(self.watch.reason)
            target = last + self.gap(i)
            # 安全檢查的截圖約 0.2 秒：提早一點截，點擊仍照節奏
            self.sleep(target - self._now() - 0.2)
            ok = self.safe_to_tap()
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
        self.log(tr(f"開始重播「{self.m.name}」：{len(self.m.actions)} 下，一輪約 {self.round_seconds():.1f} 秒",
                    f"Playing \"{self.m.name}\": {len(self.m.actions)} actions, about {self.round_seconds():.1f}s per round"))
        try:
            while True:
                self.play_round()
                self.rounds += 1
                if self.on_progress:
                    self.on_progress(self.rounds, self.taps, self.watch.durability)
                if self.o.max_rounds and self.rounds >= self.o.max_rounds:
                    raise StopPlay(tr(f"已播完 {self.rounds} 輪，停止", f"Played {self.rounds} round(s), stopping"))
                if self.o.max_minutes and self._now() - start >= self.o.max_minutes * 60:
                    raise StopPlay(tr(f"已播滿 {self.o.max_minutes:g} 分鐘（{self.rounds} 輪），停止",
                                      f"Played for {self.o.max_minutes:g} minutes ({self.rounds} rounds), stopping"))
                if self.watch.reason:
                    raise StopPlay(self.watch.reason)
                self.sleep(self.o.round_wait)
        finally:
            self.watch.close()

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


def touch_info(adb_path: str, serial: str) -> Tuple[str, int, int]:
    """找模擬器的觸控裝置（BlueStacks 是 /dev/input/event4「BlueStacks Virtual Touch」）。"""
    out = subprocess.run([adb_path, "-s", serial, "shell", "getevent", "-pl"], capture_output=True, timeout=8,
                         creationflags=_NOWIN).stdout.decode("utf-8", "replace")
    dev, mx, my = find_touch_device(out)
    if dev is None:
        raise OSError(tr("找不到模擬器的觸控裝置", "Couldn't find the emulator's touch device"))
    return dev, mx, my
