"""攻城牆的主流程（跟介面分開，測試時換成假的裝置）。

一次出兵＝三下（跟使用者原本的巨集一樣），但每一下之前都先看畫面確認：
  1. 鏡頭在目標格上（上方座標＝目標；不是就用座標跳轉過去，跳轉後點 (640,265) 就是那一格）
  2. 左側隊伍欄有勾選的隊伍是空閒的（駐防中／待命中；行軍中＝紅色交叉劍＝等）
  3. 點目標格 → 城堡面板（認「Wall Durability／城牆耐久度」標籤）→ 讀耐久度、看按鈕顏色
       紅色 Attack＋耐久度 > 0 → 點下去
       耐久度＝0（連續兩次）→ 第一階段結束，等下一輪
       黃色 Declare war／宣戰 → 保護期，等下一輪
  4. 「Attack city／進攻城市」視窗 → 確認選中的是勾選且空閒的隊伍（不是就點那一隊的卡片）→ 點黃色 Attack

不是城堡面板（別人主城、自己主城、空地…）絕對不按任何按鈕，只點面板外面關掉。
看不懂的畫面就停下來、存一張截圖到 debug\\，不亂點。
"""
from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

import vision as V
from i18n import tr

TILE_TAP = (640, 265)           # 座標跳轉後，目標格在畫面上的位置（12/01 實測多格都中）
X_FIELD, Y_FIELD = (570, 28), (650, 28)
INPUT_OK = (1196, 668)           # Android 輸入列右邊的「確定／OK」
JUMP_PIN = (711, 27)             # 座標列右邊的定位圖示＝跳過去
HOME_BUTTON = (58, 660)          # 左下角主城鈕：在世界地圖上按＝鏡頭飛回主城；鏡頭已在主城上再按＝進城
CLOSE_LEFT_PANEL = (1000, 300)   # 面板在左邊時點這裡關（面板外面）
CLOSE_RIGHT_PANEL = (250, 450)   # 面板在右邊／中間時點這裡關
CLOSE_DIALOG = (1000, 400)       # 進攻視窗外面
KEY_MOVE_END, KEY_DEL = 123, 67


class StopBot(Exception):
    """要停下來（使用者按停止／F8、或遇到看不懂的畫面）。reason 給人看；shot 是存下來的截圖路徑。"""

    def __init__(self, reason: str, shot: Optional[str] = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.shot = shot


@dataclass
class Settings:
    teams: List[int] = field(default_factory=lambda: [1, 2, 3, 4])
    home: Optional[Tuple[int, int]] = None        # 主城座標（自動偵測；鏡頭回主城時上方顯示的座標）
    target: Optional[Tuple[int, int]] = None      # 要打的外圈格（自動找或手動填）
    auto_target: bool = True                      # 每次開始都重新確認目標（主城搬家也找得到）
    wait_poll: float = 20.0                       # 等下一輪時多久看一次
    max_rounds: int = 0                           # 打完幾輪就停（0＝不限）
    probe_radius: int = 4                         # 找目標格時從主城往外找幾格


@dataclass
class Stats:
    attacks: int = 0
    rounds: int = 0
    durability: Optional[int] = None
    state: str = ""


class Bot:
    def __init__(self, device, settings: Settings, log: Callable[[str], None] = print,
                 stop_event: Optional[threading.Event] = None, debug_dir: Optional[str] = None,
                 on_stats: Optional[Callable[[Stats], None]] = None, sleep: Callable[[float], None] = None,
                 now: Callable[[], float] = time.monotonic) -> None:
        self.dev = device
        self.s = settings
        self.log = log
        self.stop_event = stop_event or threading.Event()
        self.debug_dir = debug_dir
        self.on_stats = on_stats
        self._sleep = sleep or self._real_sleep
        self._now = now
        self.stats = Stats()
        self.zero_seen = 0
        self.misses = 0
        self._force_jump = False
        self._next_idx = 0               # 輪轉：下一個輪到第幾隊（勾選隊伍排序後的索引）

    # ------------------------------------------------------------ 基本動作
    def _real_sleep(self, sec: float) -> None:
        if self.stop_event.wait(sec):
            raise StopBot(tr("已停止", "Stopped"))

    def sleep(self, sec: float) -> None:
        self.check_stop()
        self._sleep(sec)
        self.check_stop()

    def check_stop(self) -> None:
        if self.stop_event.is_set():
            raise StopBot(tr("已停止", "Stopped"))

    def shot(self) -> np.ndarray:
        self.check_stop()
        return self.dev.screenshot()

    def tap(self, xy: Tuple[int, int]) -> None:
        self.check_stop()
        self.dev.tap(int(xy[0]), int(xy[1]))

    def set_state(self, text: str) -> None:
        self.stats.state = text
        if self.on_stats:
            self.on_stats(self.stats)

    def save_debug(self, img: np.ndarray, name: str) -> Optional[str]:
        if not self.debug_dir:
            return None
        os.makedirs(self.debug_dir, exist_ok=True)
        path = os.path.join(self.debug_dir, time.strftime("%Y%m%d_%H%M%S_") + name + ".png")
        Image.fromarray(img).save(path)
        return path

    def fail(self, img: np.ndarray, reason: str, name: str = "unknown") -> None:
        raise StopBot(reason, self.save_debug(img, name))

    def wait_for(self, check: Callable[[np.ndarray], object], timeout: float, interval: float = 0.25
                 ) -> Tuple[object, np.ndarray]:
        """一直截圖直到 check(畫面) 回傳有值的東西，或逾時（回傳 (None, 最後一張)）。"""
        end = self._now() + timeout
        while True:
            img = self.shot()
            res = check(img)
            if res:
                return res, img
            if self._now() >= end:
                return None, img
            self.sleep(interval)

    # ------------------------------------------------------------ 畫面狀態
    def close_panel(self, panel: V.CastlePanel) -> None:
        self.tap(CLOSE_LEFT_PANEL if panel.side == "left" else CLOSE_RIGHT_PANEL)
        self.sleep(0.5)

    def close_any_panel(self, img: np.ndarray) -> bool:
        """畫面上有任何地圖面板（認右上角的星星＋分享旗子）就點面板外面關掉，不按面板上的按鈕。"""
        star = V.find_any_panel(img)
        if star is None:
            return False
        self.tap(V.close_point(star[0]))
        self.sleep(0.5)
        return True

    def ensure_map(self) -> Tuple[np.ndarray, Tuple[int, int]]:
        """回到「世界地圖、沒有開任何面板」的狀態，回傳 (畫面, 上方座標)。"""
        for attempt in range(8):
            img = self.shot()
            if self.close_any_panel(img):
                continue
            if V.input_box_open(img):
                self.tap(INPUT_OK)
                self.sleep(0.6)
                continue
            if V.find_attack_dialog(img) is not None:
                self.tap(CLOSE_DIALOG)
                self.sleep(0.8)
                continue
            coords = V.read_top_coords(img)
            if coords is not None:
                return img, coords
            # 動畫、提示字、行軍結果蓋住上方座標列：等一下再看
            self.sleep(0.6 if attempt < 5 else 1.2)
        self.fail(img, tr("看不懂目前的畫面（不是世界地圖，也不是城堡面板或進攻視窗）。截圖已存到 debug 資料夾。",
                          "Can't recognise the current screen (not the world map, castle panel or attack window). "
                          "A screenshot was saved to the debug folder."))
        raise AssertionError  # pragma: no cover

    def type_field(self, field_xy: Tuple[int, int], value: int) -> None:
        self.tap(field_xy)
        ok, img = self.wait_for(V.input_box_open, 2.5)
        if not ok:
            self.fail(img, tr("點了座標欄，但沒有出現輸入框。", "Tapped the coordinate field but no input box appeared."),
                      "no_input")
        self.dev.keys(KEY_MOVE_END, *([KEY_DEL] * 6))
        self.dev.text(str(int(value)))
        self.tap(INPUT_OK)
        self.wait_for(lambda im: not V.input_box_open(im), 2.0)

    def jump(self, xy: Tuple[int, int]) -> np.ndarray:
        """座標跳轉：跳完鏡頭中心就是這一格，縮放也會重設，點 TILE_TAP 就是它。"""
        for attempt in range(2):
            self.type_field(X_FIELD, xy[0])
            self.type_field(Y_FIELD, xy[1])
            self.tap(JUMP_PIN)
            got, img = self.wait_for(lambda im: V.read_top_coords(im) == tuple(xy), 4.0, 0.4)
            if got:
                self.sleep(0.5)       # 鏡頭還在滑：等它停
                return self.shot()
        self.fail(img, tr(f"跳不到座標 {xy[0]},{xy[1]}。", f"Couldn't jump to {xy[0]},{xy[1]}."), "jump")
        raise AssertionError  # pragma: no cover

    # ------------------------------------------------------------ 主城與目標格
    def detect_home(self) -> Tuple[int, int]:
        self.set_state(tr("找主城位置", "Locating your city"))
        self.ensure_map()
        for attempt in range(3):
            self.tap(HOME_BUTTON)
            self.sleep(1.5)
            prev = None
            end = self._now() + 4.0
            while self._now() < end:
                c = V.read_top_coords(self.shot())
                if c is not None and c == prev:
                    self.log(tr(f"主城在 {c[0]},{c[1]}", f"Your city is at {c[0]},{c[1]}"))
                    return c
                prev = c
                self.sleep(0.5)
            # 讀不到座標＝進城了（鏡頭本來就在主城上）；再按一次回世界地圖
        self.fail(self.shot(), tr("找不到主城座標（按左下主城鈕後讀不到上方座標）。",
                                  "Couldn't read your city's coordinates after tapping the city button."), "home")
        raise AssertionError  # pragma: no cover

    def candidates(self, home: Tuple[int, int]) -> List[Tuple[int, int]]:
        r = self.s.probe_radius
        out = [(home[0] + dx, home[1] + dy) for dx in range(-r, r + 1) for dy in range(-r, r + 1) if (dx, dy) != (0, 0)]
        out.sort(key=lambda p: ((p[0] - home[0]) ** 2 + (p[1] - home[1]) ** 2, abs(p[1] - home[1])))
        return out

    def probe(self, xy: Tuple[int, int]) -> Optional[V.CastlePanel]:
        """跳到這一格、點一下：是城堡外圈格就回傳面板（已關掉）。別的東西只點面板外面關掉，不按任何按鈕。"""
        self.jump(xy)
        self.tap(TILE_TAP)
        panel, img = self.wait_for(V.find_castle_panel, 1.8)
        if panel is not None:
            self.close_panel(panel)
            return panel
        # 不是城堡外圈格：可能開了別人／自己主城、內圈格的面板 → 只點外面關掉；什麼都沒開就不點
        self.close_any_panel(img)
        return None

    def find_target(self, home: Tuple[int, int]) -> Tuple[int, int]:
        self.set_state(tr("找離主城最近的城牆格", "Finding the wall tile nearest your city"))
        for c in self.candidates(home):
            self.log(tr(f"看看 {c[0]},{c[1]}…", f"Checking {c[0]},{c[1]}…"))
            panel = self.probe(c)
            if panel is not None and panel.button in ("red", "yellow"):
                self.log(tr(f"目標格：{c[0]},{c[1]}（城牆耐久度 {fmt(panel.durability)}）",
                            f"Target tile: {c[0]},{c[1]} (wall durability {fmt(panel.durability)})"))
                return c
        self.fail(self.shot(), tr("主城附近找不到城堡的城牆格。可以在介面上手動填目標格座標。",
                                  "No castle wall tile found near your city. You can type the target tile manually."),
                  "no_target")
        raise AssertionError  # pragma: no cover

    def verify_target(self, xy: Tuple[int, int]) -> bool:
        panel = self.probe(xy)
        return panel is not None and panel.button in ("red", "yellow")

    def prepare(self) -> None:
        if self.s.auto_target or self.s.target is None:
            home = self.detect_home()
            # 鏡頭回主城時停的格子會差一兩格（同一座主城量過 865,119 和 866,118），差 2 格內算同一個
            moved = self.s.home is None or max(abs(home[0] - self.s.home[0]), abs(home[1] - self.s.home[1])) > 2
            if moved or self.s.target is None or not self.verify_target(self.s.target):
                self.s.home = home
                self.s.target = self.find_target(home)
        self.log(tr(f"開始攻打 {self.s.target[0]},{self.s.target[1]}，使用第 {list_teams(self.s.teams)} 隊",
                    f"Attacking {self.s.target[0]},{self.s.target[1]} with team(s) {list_teams(self.s.teams)}"))

    # ------------------------------------------------------------ 出兵
    def open_panel(self, coords: Optional[Tuple[int, int]] = None) -> Tuple[Optional[V.CastlePanel], np.ndarray]:
        """確保鏡頭在目標格上，點它，等面板（按鈕顏色出來）。coords＝剛剛讀到的上方座標（省一次截圖）。"""
        if coords is None:
            _, coords = self.ensure_map()
        if coords != tuple(self.s.target) or self._force_jump:
            self.jump(self.s.target)
            self._force_jump = False
        self.tap(TILE_TAP)
        self.sleep(0.3)                 # 面板彈出動畫
        panel, img = self.wait_for(lambda im: (p := V.find_castle_panel(im)) is not None and p.button != "none" and p,
                                   2.5)
        return panel, img  # type: ignore[return-value]

    def idle_teams(self, img: np.ndarray) -> Tuple[List[int], bool]:
        """左側隊伍欄：(勾選且空閒的隊伍, 看得懂隊伍欄嗎)。"""
        st = V.team_status(img)
        known = any(v != "unknown" for v in st.values())
        return [t for t in self.s.teams if st.get(t) == "idle"], known

    def attack_once(self) -> str:
        """出一隊。回傳 sent / busy / wall_down / protected / retry。"""
        img, coords = self.ensure_map()
        idle, known = self.idle_teams(img)
        if known and not idle:
            return "busy"
        panel, img = self.open_panel(coords)
        if panel is None:
            self.misses += 1
            if self.misses >= 4:
                self.fail(img, tr("點目標格一直打不開城堡面板。", "Tapping the target tile keeps failing to open the castle panel."),
                          "no_panel")
            # 可能鏡頭被移動過：關掉開到的東西，下次重新跳一次
            self.close_any_panel(img)
            self.force_rejump()
            return "retry"
        self.misses = 0
        if panel.durability is not None:
            self.stats.durability = panel.durability
        if panel.button == "yellow":
            self.close_panel(panel)
            self.zero_seen = 0
            return "protected"
        if panel.wall_down:
            self.close_panel(panel)
            self.zero_seen += 1
            return "wall_down" if self.zero_seen >= 2 else "retry"
        self.zero_seen = 0
        if panel.durability is None:
            self.close_panel(panel)
            self.log(tr("讀不出城牆耐久度，再看一次", "Couldn't read the wall durability, checking again"))
            return "retry"
        # 紅色 Attack、耐久度 > 0
        self.tap(panel.button_xy)
        self.sleep(0.3)                 # 進攻視窗淡入
        dialog, img = self.wait_for(lambda im: V.find_castle_panel(im) is None and V.find_attack_dialog(im), 3.0)
        if not dialog:
            self.save_debug(img, "no_dialog")
            self.log(tr("按了 Attack 但沒看到進攻視窗，重來", "Tapped Attack but the attack window didn't show up, retrying"))
            return "retry"
        choice = self.pick_team(dialog)
        if choice is None:
            self.tap(CLOSE_DIALOG)
            self.sleep(0.8)
            return "busy"
        if dialog.selected != choice:
            preset = dialog.selected
            self.tap(V.DIALOG_CARD_CENTERS[choice])
            self.sleep(0.5)
            d2, img = self.wait_for(lambda im: (d := V.find_attack_dialog(im)) is not None and d.selected == choice and d,
                                    1.5)
            if d2:
                dialog = d2
            else:
                d3 = V.find_attack_dialog(img)
                fallback = d3.selected if d3 else None
                if d3 is None or fallback not in self.s.teams or d3.cards.get(fallback, {}).get("busy", True):
                    self.log(tr(f"選不到第 {choice} 隊，重來", f"Couldn't select team {choice}, retrying"))
                    self.tap(CLOSE_DIALOG)
                    self.sleep(0.8)
                    return "retry"
                # 點卡片沒換過去（還是遊戲預選的那隊）：照預選的出兵，不卡在這裡
                self.log(tr(f"換不到第 {choice} 隊，改派第 {fallback} 隊", f"Couldn't switch to team {choice}, sending team {fallback}"))
                dialog, choice = d3, fallback
        self.tap(dialog.attack_xy)
        self.sleep(0.3)
        # 視窗關掉＝出發了
        self.wait_for(lambda im: not V.find_attack_dialog(im), 2.5)
        self.stats.attacks += 1
        self.advance_rotation(choice)
        self.log(tr(f"第 {choice} 隊出發（城牆耐久度 {fmt(panel.durability)}）",
                    f"Team {choice} sent (wall durability {fmt(panel.durability)})"))
        self.set_state(tr("攻擊中", "Attacking"))
        return "sent"

    def rotation(self) -> List[int]:
        """勾選的隊伍，從「輪到的那隊」開始排：四隊輪流出兵，每隊損兵平均。"""
        teams = sorted(self.s.teams)
        k = self._next_idx % len(teams)
        return teams[k:] + teams[:k]

    def advance_rotation(self, sent: int) -> None:
        teams = sorted(self.s.teams)
        if sent in teams:
            self._next_idx = (teams.index(sent) + 1) % len(teams)

    def pick_team(self, dialog: V.AttackDialog) -> Optional[int]:
        """照輪轉順序挑第一支空閒的勾選隊伍（輪到的那隊還在行軍就換下一隊）。"""
        for t in self.rotation():
            if t in dialog.cards and not dialog.cards[t]["busy"]:
                return t
        return None

    def force_rejump(self) -> None:
        self._force_jump = True

    # ------------------------------------------------------------ 等下一輪
    def wait_next_round(self, why: str) -> None:
        self.set_state(why)
        self.log(why)
        while True:
            self.sleep(self.s.wait_poll)
            panel, img = self.open_panel()
            if panel is None:
                self.close_any_panel(img)
                self.force_rejump()
                continue
            if panel.durability is not None:
                self.stats.durability = panel.durability
            self.close_panel(panel)
            if panel.attackable:
                self.log(tr("新的一輪開始了，繼續攻擊", "A new round has started, attacking again"))
                return
            if self.on_stats:
                self.on_stats(self.stats)

    # ------------------------------------------------------------ 主迴圈
    def run(self) -> None:
        self.prepare()
        self.set_state(tr("攻擊中", "Attacking"))
        busy_since: Optional[float] = None
        while True:
            r = self.attack_once()
            if r == "sent":
                busy_since = None
                continue
            if r == "busy":
                if busy_since is None:
                    busy_since = self._now()
                    self.set_state(tr("等隊伍回來", "Waiting for a team to come back"))
                self.sleep(0.6)
                continue
            busy_since = None
            if r == "retry":
                self.sleep(0.3)
                continue
            if r == "wall_down":
                self.stats.rounds += 1
                self.zero_seen = 0
                self.log(tr(f"城牆已破（第一階段結束），這一輪共出兵 {self.stats.attacks} 次",
                            f"The wall is down (stage 1 over). {self.stats.attacks} attacks sent so far"))
                if self.s.max_rounds and self.stats.rounds >= self.s.max_rounds:
                    raise StopBot(tr(f"已打完 {self.stats.rounds} 輪，停止", f"Finished {self.stats.rounds} round(s), stopping"))
                self.wait_next_round(tr("第二階段中，等下一輪", "Stage 2 in progress, waiting for the next round"))
                continue
            if r == "protected":
                self.wait_next_round(tr("保護期中，等人宣戰", "Protection barrier active, waiting for the next siege"))
                continue


def fmt(v: Optional[int]) -> str:
    return "?" if v is None else f"{v:,}"


def list_teams(teams: List[int]) -> str:
    return "、".join(str(t) for t in teams) if tr("zh", "en") == "zh" else ", ".join(str(t) for t in teams)


__all__ = ["Bot", "Settings", "Stats", "StopBot", "TILE_TAP"]
