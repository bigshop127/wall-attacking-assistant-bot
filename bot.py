"""攻城牆的主流程（跟介面分開，測試時換成假的裝置）。

目標怎麼找（prepare）：
  * 介面上選了城市／關口（Settings.place）→ 只試那個地點的格子，離主城近的先試
  * 沒選＝自動：按左下主城鈕讀出主城座標 → 用 data/frozen_realm.json 算出離主城最近的城堡，
    一格一格試它的外圈格（近的先）；自己聯盟的城（面板上是駐守＋捐獻）跳過、換下一座

一次出兵＝三下（跟使用者原本的巨集一樣），但每一下之前都先看畫面確認：
  1. 鏡頭在目標格上（上方座標＝目標；不是就用座標跳轉過去，跳轉後點 (640,265) 就是那一格）
  2. 左側隊伍欄有勾選的隊伍是空閒的（駐防中／待命中；行軍中＝紅色交叉劍＝等）
  3. 點目標格 → 城堡面板（認「Wall Durability／城牆耐久度」標籤）→ 讀耐久度、看按鈕顏色
       紅色 Attack＋耐久度 > 0 → 點下去
       耐久度＝0（連續兩次）→ 第一階段結束，等下一輪
       黃色 Declare war／宣戰 → 保護期，等下一輪
  4. 「Attack city／進攻城市」視窗 → 確認選中的是勾選且空閒的隊伍（不是就點那一隊的卡片）→ 點黃色 Attack

快速出兵（12/06）：每隊第一次照上面一步一步確認，並記下「選中這隊時進攻鈕的位置」（視窗會對齊選中那隊的卡片）；
之後按完紅色攻擊就不再截圖，直接（點卡片換隊→）點記下的進攻鈕，最後截一張確認出發了。視窗還開著＝點太早，
這次照畫面慢慢來、之後等久一點；面板還在或畫面不對就關掉重來，連續 3 次不行就這次執行改回慢速。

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

import places as P
import vision as V
import i18n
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
PROBE_WAIT = 3.5
TILE_TAP_TRIES = 3          # 出兵時點目標格沒開面板：最多點幾次
FAST_STEP = 0.12            # 出兵流程裡點完一下到截圖之間等多久（截一張本身就要 0.3～0.45 秒）
TILE_TAP_WAIT = 1.5          # 前幾次每次等多久                 # 找目標時點一格後最多等面板幾秒
# 快速出兵（12/06）：進攻視窗會對齊「選中那隊」的卡片，所以每隊的進攻鈕位置固定。
# 每隊第一次照舊截圖確認並記下位置，之後按完攻擊就直接點卡片／進攻，最後只截一張確認。
FAST_DIALOG_WAIT = 0.45      # 按攻擊後等進攻視窗淡入多久再點（點太早視窗還在→自動加長）
FAST_DIALOG_MAX = 1.0
FAST_CARD_WAIT = 0.35        # 點卡片換隊後，等視窗移到那隊旁邊
FAST_GIVE_UP = 3             # 連續幾次快速出兵不成功就這次執行都改回慢速


_UNITS = {"億": 100_000_000, "亿": 100_000_000, "萬": 10_000, "万": 10_000,
          "b": 1_000_000_000, "m": 1_000_000, "k": 1_000}


def parse_amount(text: str) -> Optional[int]:
    """「2億」「2.5億」「5000萬」「1,200,000,000」「300m」「1.5b」→ 整數；空白＝0；看不懂＝None。"""
    t = text.strip().lower().replace(",", "").replace("，", "").replace(" ", "")
    if not t:
        return 0
    mult = 1
    for u, m in _UNITS.items():
        if t.endswith(u):
            t, mult = t[:-len(u)], m
            break
    try:
        v = float(t)
    except ValueError:
        return None
    if v < 0:
        return None
    return int(round(v * mult))


def fmt_amount(v: int) -> str:
    """給人看的：中文 2億、5000萬；英文 200M、1.5B。"""
    units = (("B", 1_000_000_000), ("M", 1_000_000)) if i18n.LANG == "en" else (("億", 100_000_000), ("萬", 10_000))
    for u, m in units:
        if v >= m:
            return f"{v / m:g}{u}"
    return f"{v:,}"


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
    probe_radius: int = 4                         # 沒有地圖資料時：從主城往外找幾格
    place: Optional[P.Place] = None               # 在地圖上選的城市／關口；None＝自動找離主城最近的城堡
    auto_cities: int = 3                          # 自動模式最多試幾座最近的城堡（自己聯盟的城會跳過）
    walls: Dict[str, List[Tuple[int, int]]] = field(default_factory=dict)   # 記住的城牆格 {"錨點x,y": [格子…]}
    stop_at: int = 0                              # 城牆／關口耐久度剩這麼多（含）以下就停手；0＝打到破為止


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
                 now: Callable[[], float] = time.monotonic, realm: Optional[P.Realm] = None) -> None:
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
        self.low_seen = 0                # 連續幾次讀到耐久度 ≤ stop_at（讀錯一位數會變很小，所以要連兩次）
        self.misses = 0
        self._force_jump = False
        self._next_idx = 0               # 輪轉：下一個輪到第幾隊（勾選隊伍排序後的索引）
        self._realm = realm
        self.place: Optional[P.Place] = settings.place    # 目前在打的地點（自動模式找到後才知道）
        self._probe_img: Optional[np.ndarray] = None
        self.blocked: List[Tuple[int, int]] = []          # 這次執行中點不到的格子（換目標時跳過）
        self.dialog_misses = 0
        self._surveyed: set = set()
        self._last_img: Optional[np.ndarray] = None       # 上一次出兵完最後那張畫面（下一次直接拿來用）
        self.go_xy: Dict[int, Tuple[int, int]] = {}       # 每隊選中時進攻鈕的位置（慢速出兵時記下）
        self.dialog_wait = FAST_DIALOG_WAIT
        self.fast_fails = 0
        self.fast_sends = 0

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

    def ensure_map(self, first: Optional[np.ndarray] = None) -> Tuple[np.ndarray, Tuple[int, int]]:
        """回到「世界地圖、沒有開任何面板」的狀態，回傳 (畫面, 上方座標)。
        first＝剛剛截好的畫面（出兵後視窗關掉那張），先拿它判斷，省一次截圖。"""
        for attempt in range(8):
            img = first if (attempt == 0 and first is not None) else self.shot()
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
        for attempt in range(2):
            self.tap(field_xy)
            ok, img = self.wait_for(V.input_box_open, 2.5)
            if ok:
                break
            # 面板比預期晚出來（或剛好有人點了遊戲）會擋住座標欄：關掉面板再點一次
            self.close_any_panel(img)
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

    def realm(self) -> Optional[P.Realm]:
        if self._realm is None:
            try:
                self._realm = P.load_realm()
            except (OSError, ValueError, KeyError) as e:
                self.log(tr(f"讀不到地圖資料（{e}），改成從主城往外一格一格找",
                            f"Couldn't load the map data ({e}); searching tile by tile around your city"))
                self._realm = False  # type: ignore[assignment]
        return self._realm or None

    def candidates(self, home: Tuple[int, int]) -> List[Tuple[int, int]]:
        r = self.s.probe_radius
        out = [(home[0] + dx, home[1] + dy) for dx in range(-r, r + 1) for dy in range(-r, r + 1) if (dx, dy) != (0, 0)]
        out.sort(key=lambda p: ((p[0] - home[0]) ** 2 + (p[1] - home[1]) ** 2, abs(p[1] - home[1])))
        return out

    def probe(self, xy: Tuple[int, int]) -> Optional[V.CastlePanel]:
        """跳到這一格、點一下：是城牆格或關口就回傳面板（已關掉）。別的東西只點面板外面關掉，不按任何按鈕。"""
        self.jump(xy)
        self.tap(TILE_TAP)
        seen: Dict[str, object] = {"other": 0}

        def check(im: np.ndarray):
            p = V.find_castle_panel(im)
            if p is not None:
                seen["p"] = p
                if p.button != "none":      # 按鈕可能比面板晚一點出來
                    return p
                return None
            # 開的是別的面板（別人主城、內圈格…）連看到兩次就不用再等了
            if V.find_any_panel(im) is not None:
                seen["other"] = int(seen["other"]) + 1  # type: ignore[arg-type]
                if int(seen["other"]) >= 2:  # type: ignore[arg-type]
                    return "other"
            return None

        # 第 2 台（1600×900）截一張要 0.7 秒、面板有時 1 秒多才出來：等久一點
        panel, img = self.wait_for(check, PROBE_WAIT)
        if not isinstance(panel, V.CastlePanel):
            panel = seen.get("p")
        self._probe_img = img
        if panel is not None:
            self.close_panel(panel)
            return panel
        # 不是城牆格：可能開了別人／自己主城、內圈格的面板 → 只點外面關掉；什麼都沒開就不點
        self.close_any_panel(img)
        return None

    def search_place(self, place: P.Place, home: Optional[Tuple[int, int]]
                     ) -> Tuple[Optional[Tuple[int, int]], str, Optional[V.CastlePanel]]:
        """一格一格試這個地點（離主城近的先），回傳 (格子, 狀態, 面板)。
        狀態：found＝找到可以打（紅）或保護期（黃）的格子；own＝自己聯盟的城；closed＝關口現在沒有攻擊按鈕；none＝都不是。"""
        want = "wall" if place.is_city else "gate"
        for c in self.ordered_candidates(place, home):
            if c in self.blocked:
                continue
            self.log(tr(f"看看 {c[0]},{c[1]}…", f"Checking {c[0]},{c[1]}…"))
            panel = self.probe(c)
            if panel is None or panel.kind != want:
                continue
            if want == "wall":
                self.remember_wall(place, c)
            if panel.button == "own":
                return c, "own", panel
            if panel.button in ("red", "yellow"):
                return c, "found", panel
            if want == "gate":
                return c, "closed", panel
        return None, "none", None

    # ------------------------------------------------------------ 記住城牆格、點不到就換
    @staticmethod
    def place_key(place: P.Place) -> str:
        return f"{place.x},{place.y}"

    def known_walls(self, place: Optional[P.Place]) -> List[Tuple[int, int]]:
        if place is None or not place.is_city:
            return []
        return [tuple(c) for c in self.s.walls.get(self.place_key(place), [])]  # type: ignore[misc]

    def remember_wall(self, place: P.Place, xy: Tuple[int, int]) -> None:
        if not place.is_city:
            return
        walls = self.s.walls.setdefault(self.place_key(place), [])
        if tuple(xy) not in [tuple(c) for c in walls]:
            walls.append(tuple(xy))

    def by_distance(self, tiles, home: Optional[Tuple[int, int]]) -> List[Tuple[int, int]]:
        tiles = [tuple(t) for t in tiles]
        if home is None:
            return tiles  # type: ignore[return-value]
        return sorted(tiles, key=lambda c: ((c[0] - home[0]) ** 2 + (c[1] - home[1]) ** 2, abs(c[1] - home[1])))

    def ordered_candidates(self, place: P.Place, home: Optional[Tuple[int, int]]) -> List[Tuple[int, int]]:
        """記住的城牆格（近的先）排前面；12 格都記住了就不用再試別的格子。"""
        known = self.by_distance(self.known_walls(place), home)
        if len(known) >= 12:
            return known
        return known + [c for c in P.wall_candidates(place, home) if c not in known]

    def survey_walls(self, place: Optional[P.Place]) -> None:
        """等下一輪的空檔：把這座城外圈 12 格都點一遍記起來（只看面板、不按任何按鈕）。"""
        if place is None or not place.is_city or self.place_key(place) in self._surveyed:
            return
        self._surveyed.add(self.place_key(place))
        if len(self.known_walls(place)) >= 12:
            return
        self.set_state(tr(f"記下 {place.label()} 的城牆格", f"Recording the wall tiles of {place.label()}"))
        known = self.known_walls(place)
        for c in P.wall_candidates(place, self.s.home):
            if c in known:
                continue
            panel = self.probe(c)
            if panel is not None and panel.kind == "wall":
                self.remember_wall(place, c)
            if len(self.known_walls(place)) >= 12:
                break
        self.log(tr(f"記下 {place.label()} 的城牆格 {len(self.known_walls(place))} 格",
                    f"Recorded {len(self.known_walls(place))} wall tiles of {place.label()}"))
        self.force_rejump()

    def switch_target(self, img: np.ndarray, why: str) -> None:
        """目標格點不到（面板開不了、進攻視窗出不來）：換這座城離主城次近的城牆格。"""
        old = tuple(self.s.target)  # type: ignore[arg-type]
        if old not in self.blocked:
            self.blocked.append(old)
        self.misses = 0
        self.dialog_misses = 0
        self.force_rejump()
        nxt = [c for c in self.by_distance(self.known_walls(self.place), self.s.home) if c not in self.blocked]
        if nxt:
            self.s.target = nxt[0]
        elif self.place is not None:
            xy, status, _ = self.search_place(self.place, self.s.home)
            if status != "found":
                self.fail(img, tr(f"{self.place.describe()} 的城牆格都點不到（{why}）。",
                                  f"None of the wall tiles of {self.place.describe()} can be reached ({why})."), "no_panel")
            self.s.target = xy
        else:
            self.fail(img, tr(f"點目標格一直{why}。", f"The target tile keeps failing: {why}."), "no_panel")
        self.log(tr(f"{old[0]},{old[1]} 點不到（{why}），改打 {self.s.target[0]},{self.s.target[1]}",
                    f"{old[0]},{old[1]} can't be reached ({why}); switching to {self.s.target[0]},{self.s.target[1]}"))

    def find_target(self, home: Tuple[int, int]) -> Tuple[int, int]:
        if self.s.place is not None:
            return self.find_in_place(self.s.place, home)
        realm = self.realm()
        if realm is None:
            return self.find_target_nearby(home)
        self.set_state(tr("找離主城最近的城堡", "Finding the castle nearest your city"))
        cities = sorted(realm.of_type(P.CITY), key=lambda p: (P.distance(p, home), p.x, p.y))
        tried = []
        for city in cities[:max(1, self.s.auto_cities)]:
            self.log(tr(f"離主城最近的城堡：{city.describe()}，約 {P.distance(city, home):.0f} 格",
                        f"Nearest castle: {city.describe()}, about {P.distance(city, home):.0f} tiles away"))
            xy, status, panel = self.search_place(city, home)
            if status == "found":
                self.place = city
                self.log_target(xy, panel)
                return xy  # type: ignore[return-value]
            if status == "own":
                self.log(tr(f"{city.label()} 是你們聯盟的城（只能駐守／捐獻），換下一座",
                            f"{city.label()} belongs to your alliance (Garrison/Donate only), trying the next one"))
            else:
                self.log(tr(f"{city.label()} 找不到城牆格，換下一座", f"No wall tile found at {city.label()}, trying the next one"))
            tried.append(city.label())
        self.fail(self.shot(), tr(f"離主城最近的 {len(tried)} 座城堡（{'、'.join(tried)}）都不能打。請按「選擇目標」在地圖上指定要打哪一座。",
                                  f"None of the {len(tried)} castles nearest your city ({', '.join(tried)}) can be attacked. "
                                  "Use \"Choose target\" to pick one on the map."), "no_target")
        raise AssertionError  # pragma: no cover

    def find_in_place(self, place: P.Place, home: Optional[Tuple[int, int]]) -> Tuple[int, int]:
        self.set_state(tr(f"找 {place.label()} 離主城最近的格子", f"Finding the tile of {place.label()} nearest your city"))
        xy, status, panel = self.search_place(place, home)
        img = self._probe_img if self._probe_img is not None else self.shot()
        if status == "found":
            self.place = place
            self.log_target(xy, panel)
            return xy  # type: ignore[return-value]
        if status == "own":
            self.fail(img, tr(f"{place.describe()} 是你們聯盟的城（面板上只有駐守／捐獻），不能攻打。請選別的目標。",
                              f"{place.describe()} belongs to your alliance (only Garrison/Donate), so it can't be attacked. "
                              "Pick another target."), "own_castle")
        if status == "closed":
            self.fail(img, tr(f"{place.describe()} 現在不能攻打（關口面板上沒有攻擊按鈕，例如「只有指定陣營的聯盟可攻打」）。截圖已存到 debug 資料夾。",
                              f"{place.describe()} can't be attacked now (no attack button on the checkpoint panel). "
                              "A screenshot was saved to the debug folder."), "gate_closed")
        what = tr("城牆格", "wall tile") if place.is_city else tr("關口面板", "checkpoint panel")
        self.fail(img, tr(f"在 {place.describe()} 找不到{what}。", f"Couldn't find a {what} at {place.describe()}."), "no_target")
        raise AssertionError  # pragma: no cover

    def find_target_nearby(self, home: Tuple[int, int]) -> Tuple[int, int]:
        """沒有地圖資料時的舊做法：從主城往外一格一格找。"""
        self.set_state(tr("找離主城最近的城牆格", "Finding the wall tile nearest your city"))
        for c in self.candidates(home):
            self.log(tr(f"看看 {c[0]},{c[1]}…", f"Checking {c[0]},{c[1]}…"))
            panel = self.probe(c)
            if panel is not None and panel.kind == "wall" and panel.button in ("red", "yellow"):
                self.log_target(c, panel)
                return c
        self.fail(self.shot(), tr("主城附近找不到城堡的城牆格。可以在介面上手動填目標格座標。",
                                  "No castle wall tile found near your city. You can type the target tile manually."),
                  "no_target")
        raise AssertionError  # pragma: no cover

    def log_target(self, xy, panel: Optional[V.CastlePanel]) -> None:
        dur = fmt(panel.durability if panel else None)
        if panel is not None and panel.kind == "gate":
            self.log(tr(f"目標格：{xy[0]},{xy[1]}（關口耐久度 {dur}）", f"Target tile: {xy[0]},{xy[1]} (checkpoint durability {dur})"))
        else:
            self.log(tr(f"目標格：{xy[0]},{xy[1]}（城牆耐久度 {dur}）", f"Target tile: {xy[0]},{xy[1]} (wall durability {dur})"))

    def verify_target(self, xy: Tuple[int, int]) -> bool:
        panel = self.probe(xy)
        if panel is None or panel.button not in ("red", "yellow"):
            return False
        return self.s.place is None or panel.kind == ("wall" if self.s.place.is_city else "gate")

    def prepare(self) -> None:
        place = self.s.place
        # 沒勾「每次重新找」而且目標格已經設好（例如在示意圖上點過）：直接打，不回主城、不重新找
        stale = place is not None and self.s.target is not None and not P.belongs_to(place, self.s.target)
        if self.s.auto_target or self.s.target is None or stale:
            home = self.detect_home()
            # 鏡頭回主城時停的格子會差一兩格（同一座主城量過 865,119 和 866,118），差 2 格內算同一個
            moved = self.s.home is None or max(abs(home[0] - self.s.home[0]), abs(home[1] - self.s.home[1])) > 2
            kept = self.s.target is not None and (place is None or P.belongs_to(place, self.s.target))
            if moved or not kept or not self.verify_target(self.s.target):
                self.s.home = home
                self.place = place
                self.s.target = self.find_target(home)
        realm = self.realm()
        if self.place is None and realm is not None:
            self.place = P.place_of(realm.places, self.s.target)
        where = (tr(f"{self.place.describe()}的 ", f"{self.place.describe()}, tile ") if self.place else "")
        self.log(tr(f"開始攻打 {where}{self.s.target[0]},{self.s.target[1]}，使用第 {list_teams(self.s.teams)} 隊",
                    f"Attacking {where}{self.s.target[0]},{self.s.target[1]} with team(s) {list_teams(self.s.teams)}"))

    # ------------------------------------------------------------ 出兵
    def open_panel(self, coords: Optional[Tuple[int, int]] = None) -> Tuple[Optional[V.CastlePanel], np.ndarray]:
        """確保鏡頭在目標格上，點它，等面板（按鈕顏色出來）。coords＝剛剛讀到的上方座標（省一次截圖）。"""
        if coords is None:
            _, coords = self.ensure_map()
        if coords != tuple(self.s.target) or self._force_jump:
            self.jump(self.s.target)
            self._force_jump = False
        seen: Dict[str, V.CastlePanel] = {}

        def check(im: np.ndarray):
            p = V.find_castle_panel(im)
            if p is not None:
                seen["p"] = p
                if p.button != "none":
                    return p
            return None

        # 主城離目標很近時，自己的隊伍會走在這一格上，點到隊伍面板就不會開（12/03 赫爾斯科，主城差 2 格）。
        # 沒開就隔一下再點同一格，比等滿 3.5 秒再重新跳座標（約 10 秒）快很多。
        for attempt in range(TILE_TAP_TRIES):
            self.tap(TILE_TAP)
            self.sleep(FAST_STEP)       # 面板彈出動畫（check 要等按鈕顏色出來，太早截到也只是再截一張）
            last = attempt == TILE_TAP_TRIES - 1
            panel, img = self.wait_for(check, PROBE_WAIT if last else TILE_TAP_WAIT, FAST_STEP)
            if panel or seen.get("p") is not None or V.find_any_panel(img) is not None:
                break
        return (panel or seen.get("p")), img  # type: ignore[return-value]

    def idle_teams(self, img: np.ndarray) -> Tuple[List[int], bool]:
        """左側隊伍欄：(勾選且空閒的隊伍, 看得懂隊伍欄嗎)。"""
        st = V.team_status(img)
        known = any(v != "unknown" for v in st.values())
        return [t for t in self.s.teams if st.get(t) == "idle"], known

    def attack_once(self) -> str:
        """出一隊。回傳 sent / busy / wall_down / protected / retry。"""
        last, self._last_img = self._last_img, None
        img, coords = self.ensure_map(last)
        if coords == tuple(self.s.target) and V.wall_broken_beams(img):
            # 城堡中間冒出光柱＝城牆已破（顏色不一定）：一看到就停手，不用再點面板確認
            self.zero_seen = 0
            self.stats.durability = 0
            self.log(tr("城堡裡冒出光柱＝城牆已破，停手", "Light beams rose inside the castle = the wall is down, stopping attacks"))
            return "wall_down"
        idle, known = self.idle_teams(img)
        if known and not idle:
            return "busy"
        sidebar = V.team_status(img)
        panel, img = self.open_panel(coords)
        if panel is not None and panel.button == "own":
            self.close_panel(panel)
            self.fail(img, self.own_message(), "own_castle")
        if panel is not None and panel.button == "none":
            # 城牆面板但按鈕還沒出來：當作沒打開（下面 close_any_panel 會關掉它，只關一次）
            if panel.kind == "gate":
                self.close_panel(panel)
                self.fail(img, tr("關口面板上沒有攻擊按鈕（可能不是你們陣營可以打的關口）。截圖已存到 debug 資料夾。",
                                  "The checkpoint panel has no attack button (your faction may not be allowed to attack it). "
                                  "A screenshot was saved to the debug folder."), "gate_closed")
            panel = None
        if panel is None:
            self.misses += 1
            if self.misses >= 2:
                self.close_any_panel(img)
                self.switch_target(img, tr("打不開城堡面板", "the castle panel won't open"))
                return "retry"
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
            if self.zero_seen < 2:
                return "retry"
            return "gate_down" if panel.kind == "gate" else "wall_down"
        self.zero_seen = 0
        if panel.durability is None:
            self.close_panel(panel)
            self.log(tr("讀不出城牆耐久度，再看一次", "Couldn't read the wall durability, checking again"))
            return "retry"
        if self.s.stop_at > 0 and panel.durability <= self.s.stop_at:
            # 耐久度到使用者設定的停手線：連讀兩次都到才停（OCR 偶爾少讀一位數，數字會突然變很小）
            self.close_panel(panel)
            self.low_seen += 1
            if self.low_seen < 2:
                return "retry"
            return "stop_at"
        self.low_seen = 0
        # 紅色 Attack、耐久度 > 0
        fast = self.fast_plan(sidebar)
        if fast is not None:
            r, dialog, img = self.fast_send(panel, *fast)
            if r is not None:
                return r
            # dialog＝視窗還開著（點太早／換隊沒換過去）：接下面的慢速流程，照畫面上的視窗出兵
        else:
            self.tap(panel.button_xy)
            self.sleep(FAST_STEP)           # 進攻視窗淡入
            dialog, img = self.wait_for(lambda im: V.find_castle_panel(im) is None and V.find_attack_dialog(im), 3.0, FAST_STEP)
        if not dialog:
            self.save_debug(img, "no_dialog")
            self.dialog_misses += 1
            if self.dialog_misses >= 3:
                self.ensure_map()
                self.switch_target(img, tr("按了攻擊但進攻視窗出不來", "the attack window won't open"))
                return "retry"
            self.log(tr("按了 Attack 但沒看到進攻視窗，重來", "Tapped Attack but the attack window didn't show up, retrying"))
            return "retry"
        self.dialog_misses = 0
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
        self.sleep(FAST_STEP)
        # 視窗關掉＝出發了；這張畫面留給下一次出兵當第一張（省一次截圖）
        gone, img = self.wait_for(lambda im: not V.find_attack_dialog(im), 2.5, FAST_STEP)
        if gone:
            self._last_img = img
            if dialog.selected == choice:
                self.go_xy[choice] = dialog.attack_xy     # 記下這隊的進攻鈕位置，下次快速出兵用
        return self.sent(choice, panel)

    def sent(self, choice: int, panel: V.CastlePanel, fast: bool = False) -> str:
        self.stats.attacks += 1
        self.advance_rotation(choice)
        what = tr("關口耐久度", "checkpoint durability") if panel.kind == "gate" else tr("城牆耐久度", "wall durability")
        tag = tr("（快速）", " (fast)") if fast else ""
        self.log(tr(f"第 {choice} 隊出發{tag}（{what} {fmt(panel.durability)}）",
                    f"Team {choice} sent{tag} ({what} {fmt(panel.durability)})"))
        self.set_state(tr("攻擊中", "Attacking"))
        return "sent"

    # ------------------------------------------------------------ 快速出兵
    def fast_plan(self, sidebar: Dict[int, str]) -> Optional[Tuple[int, int]]:
        """能不能快速出兵：回傳 (要派的隊, 遊戲會預選的隊)，不行就 None。

        遊戲打開進攻視窗時預選「編號最小的空閒隊」（12/06 錄影證實，跟左側隊伍欄一致）。
        要派的隊＝輪轉順序裡第一支空閒的勾選隊伍；兩隊不同就點卡片換。
        兩隊的進攻鈕位置都要已經記下來（各自慢速出兵過一次）。
        """
        if self.fast_fails >= FAST_GIVE_UP:
            return None
        preset = None
        for t in sorted(V.TEAM_ROWS):
            st = sidebar.get(t, "unknown")
            if st == "unknown":
                return None             # 隊伍欄看不清楚就不猜
            if st == "idle":
                preset = t
                break
        if preset is None:
            return None
        choice = next((t for t in self.rotation() if sidebar.get(t) == "idle"), None)
        if choice is None or choice not in self.go_xy or preset not in self.go_xy:
            return None
        return choice, preset

    def fast_send(self, panel: V.CastlePanel, choice: int, preset: int
                  ) -> Tuple[Optional[str], Optional[V.AttackDialog], np.ndarray]:
        """按攻擊 →（換隊）→ 進攻，中間不截圖；最後截一兩張確認。

        回傳 (結果, 還開著的進攻視窗, 最後那張畫面)：結果不是 None 就直接回給 attack_once；
        結果是 None＝視窗還開著，交給慢速流程照畫面處理。
        """
        self.tap(panel.button_xy)
        self.sleep(self.dialog_wait)
        if choice != preset:
            self.tap(V.DIALOG_CARD_CENTERS[choice])
            self.sleep(FAST_CARD_WAIT)
        self.tap(self.go_xy[choice])
        self.sleep(FAST_STEP)
        # 最多看兩張：視窗、面板都不在而且那隊在隊伍欄變「行軍中」＝出發了（出發後約 0.4 秒內就會變）。
        # 那隊還是空閒＝攻擊可能沒按到、進攻那下只是把面板點掉了（或視窗晚出來）→ 隔 0.3 秒再看一張。
        for look in range(2):
            img = self.shot()
            dialog = V.find_attack_dialog(img)
            if dialog is not None or V.find_castle_panel(img) is not None or V.find_any_panel(img) is not None:
                break
            if V.team_status(img).get(choice, "unknown") != "idle":     # 被戰報蓋住看不清楚也算出發
                self.fast_fails = 0
                self.fast_sends += 1
                self._last_img = img
                return self.sent(choice, panel, fast=True), None, img
            if look == 0:
                self.sleep(0.3)
        else:
            self.fast_fails += 1
            self.log(tr(f"快速出兵後第 {choice} 隊沒有出發（攻擊可能沒按到），重來",
                        f"Team {choice} didn't leave after the fast taps (Attack may not have registered), retrying"))
            self._last_img = img
            self.note_give_up()
            return "retry", None, img
        if dialog is not None:
            # 進攻點太早（視窗還在淡入）或換隊沒換過去：等久一點，這次照畫面上的視窗慢慢來
            if self.dialog_wait >= FAST_DIALOG_MAX:
                self.fast_fails += 1        # 已經等到最久還是這樣才算失敗
            self.dialog_wait = min(FAST_DIALOG_MAX, self.dialog_wait + 0.1)
            if dialog.selected in self.go_xy and dialog.selected is not None:
                gx, gy = self.go_xy[dialog.selected]
                if abs(gx - dialog.attack_xy[0]) > 12 or abs(gy - dialog.attack_xy[1]) > 12:
                    self.go_xy[dialog.selected] = dialog.attack_xy      # 位置變了：重記
            self.log(tr(f"快速出兵時進攻視窗還開著，改慢速（之後按攻擊後等 {self.dialog_wait:.2f} 秒）",
                        f"Attack window still open after the fast taps, finishing slowly (now waiting {self.dialog_wait:.2f}s)"))
            return None, dialog, img
        # 攻擊沒按到（面板還在）或點到別的東西：關掉，下次從頭來
        self.fast_fails += 1
        self.log(tr("快速出兵沒成功（畫面上不是預期的樣子），關掉重來", "Fast send didn't go through, closing and retrying"))
        self.close_any_panel(img)       # 只認得面板才關；認不出的畫面交給下一次 ensure_map，不亂點
        self.note_give_up()
        return "retry", None, img

    def note_give_up(self) -> None:
        if self.fast_fails == FAST_GIVE_UP:
            self.log(tr(f"快速出兵連續 {FAST_GIVE_UP} 次不成功，這次改回慢速出兵",
                        f"Fast send failed {FAST_GIVE_UP} times in a row, using the careful mode for this run"))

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

    def own_message(self) -> str:
        name = self.place.describe() if self.place else tr("目標", "The target")
        return tr(f"{name} 現在是你們聯盟的城（面板上只有駐守／捐獻），停止攻打。",
                  f"{name} now belongs to your alliance (only Garrison/Donate on the panel), stopping.")

    def force_rejump(self) -> None:
        self._force_jump = True

    # ------------------------------------------------------------ 等下一輪
    def wait_next_round(self, why: str) -> None:
        self.set_state(why)
        self.log(why)
        self.survey_walls(self.place)
        self.set_state(why)
        misses = 0
        while True:
            self.sleep(self.s.wait_poll)
            panel, img = self.open_panel()
            if panel is None:
                self.close_any_panel(img)
                self.force_rejump()
                misses += 1
                if misses >= 2:
                    misses = 0
                    self.switch_target(img, tr("打不開城堡面板", "the castle panel won't open"))
                continue
            misses = 0
            if panel.durability is not None:
                self.stats.durability = panel.durability
            self.close_panel(panel)
            if panel.button == "own":
                self.fail(img, self.own_message(), "own_castle")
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
                self.sleep(0.3)
                continue
            busy_since = None
            if r == "retry":
                self.sleep(0.3)
                continue
            if r == "stop_at":
                what = tr("關口", "checkpoint") if self.place and not self.place.is_city else tr("城牆", "wall")
                raise StopBot(tr(f"{what}耐久度剩 {fmt(self.stats.durability)}，已到設定的 {fmt_amount(self.s.stop_at)} 以下，"
                                 f"停手（共出兵 {self.stats.attacks} 次）",
                                 f"The {what} durability is down to {fmt(self.stats.durability)}, at or below your limit of "
                                 f"{fmt_amount(self.s.stop_at)}. Stopping ({self.stats.attacks} attacks sent)"))
            if r == "gate_down":
                self.stats.rounds += 1
                raise StopBot(tr(f"關口已破（耐久度 0），共出兵 {self.stats.attacks} 次，停止",
                                 f"The checkpoint is down (durability 0). {self.stats.attacks} attacks sent, stopping"))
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
