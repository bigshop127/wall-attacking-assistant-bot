"""地圖資料：Frozen Realm／極北之地全部 80 座城市＋76 個關口（data/frozen_realm.json）。

座標是區域地圖上點圖示時左上 X／Y 框顯示的「錨點」，2026-12-01 在世界地圖逐格量過：
  城市＝4×4 城堡，錨點一定是最左一欄（x＝最小 X），y 是最下一列或倒數第二列
        （Svol 861,120 → X 861–864、Y 118–121；Draupnir 967,140 → X 967–970、Y 137–140）。
        外圈 12 格是城牆（打的地方），中間 2×2 是守軍（第二階段）。
  關口＝錨點那一格點下去就是關口面板（「耐久度／Durability」＋守軍數量）。
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import i18n

CITY, GATE = "city", "checkpoint"


def data_dir() -> str:
    from vision import resource_dir
    return os.path.join(resource_dir(), "data")


@dataclass(frozen=True)
class Place:
    name: str               # 英文名（存設定用這個＋座標）
    name_zh: str
    type: str               # city / checkpoint
    level: int
    x: int
    y: int

    @property
    def xy(self) -> Tuple[int, int]:
        return self.x, self.y

    @property
    def is_city(self) -> bool:
        return self.type == CITY

    def label(self, lang: Optional[str] = None) -> str:
        lang = lang or i18n.LANG
        return self.name_zh if lang == "zh" else self.name

    def describe(self, lang: Optional[str] = None) -> str:
        """「斯維爾（城市 15 級，861,120）」"""
        lang = lang or i18n.LANG
        if lang == "zh":
            kind = "城市" if self.is_city else "關口"
            return f"{self.name_zh}（{kind} {self.level} 級，{self.x},{self.y}）"
        kind = "city" if self.is_city else "checkpoint"
        return f"{self.name} ({kind}, level {self.level}, {self.x},{self.y})"

    def to_config(self) -> Dict[str, object]:
        return {"name": self.name, "type": self.type, "x": self.x, "y": self.y}


@dataclass
class Realm:
    name: str
    name_zh: str
    places: List[Place]
    image_path: Optional[str]
    image_size: Tuple[int, int]
    affine: Optional[List[List[float]]]      # [x, y, 1] @ affine → 底圖像素

    def to_pixel(self, x: float, y: float) -> Tuple[float, float]:
        a = self.affine
        return (x * a[0][0] + y * a[1][0] + a[2][0], x * a[0][1] + y * a[1][1] + a[2][1])

    def find(self, cfg: Optional[dict]) -> Optional[Place]:
        """從 config.json 存的 {"name", "x", "y"} 找回地點（座標為主）。"""
        if not cfg:
            return None
        try:
            xy = (int(cfg["x"]), int(cfg["y"]))
        except (KeyError, TypeError, ValueError):
            return None
        for p in self.places:
            if p.xy == xy:
                return p
        return None

    def of_type(self, kind: str) -> List[Place]:
        return [p for p in self.places if p.type == kind]


_realm: Optional[Realm] = None


def load_realm(path: Optional[str] = None) -> Realm:
    global _realm
    default = path is None
    if _realm is not None and default:
        return _realm
    path = path or os.path.join(data_dir(), "frozen_realm.json")
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    places = [Place(p["name"], p.get("name_zh", p["name"]), p["type"], int(p["level"]), int(p["x"]), int(p["y"]))
              for p in d["places"]]
    m = d.get("map") or {}
    img = os.path.join(os.path.dirname(path), m["image"]) if m.get("image") else None
    realm = Realm(d.get("realm", ""), d.get("realm_zh", d.get("realm", "")), places,
                  img if img and os.path.exists(img) else None,
                  tuple(m.get("size", (0, 0))), m.get("affine"))
    if default:
        _realm = realm
    return realm


# ------------------------------------------------------------------ 要試哪幾格
def city_footprints(p: Place) -> List[List[Tuple[int, int]]]:
    """城堡可能的兩種位置（錨點在最下列／倒數第二列），各 16 格。"""
    out = []
    for top in (p.y - 3, p.y - 2):
        out.append([(x, y) for x in range(p.x, p.x + 4) for y in range(top, top + 4)])
    return out


def outer_ring(tiles: Sequence[Tuple[int, int]]) -> List[Tuple[int, int]]:
    xs = [t[0] for t in tiles]
    ys = [t[1] for t in tiles]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    return [t for t in tiles if t[0] in (x0, x1) or t[1] in (y0, y1)]


def wall_candidates(p: Place, home: Optional[Tuple[int, int]] = None) -> List[Tuple[int, int]]:
    """選了某座城市／關口時要一格一格試的座標，離主城近的先試。

    城市：兩種可能位置的外圈格合起來（試到「城牆耐久度」面板就是了；中間守軍格不會被當成城牆）。
    關口：錨點那一格先試，再試旁邊一圈（關口佔幾格還沒量過）。
    """
    if p.is_city:
        seen: List[Tuple[int, int]] = []
        for fp in city_footprints(p):
            for t in outer_ring(fp):
                if t not in seen:
                    seen.append(t)
        cands = seen
    else:
        cands = [p.xy] + [(p.x + dx, p.y + dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dx, dy) != (0, 0)]
    if home is not None:
        first = cands[0] if not p.is_city else None
        rest = [c for c in cands if c != first]
        rest.sort(key=lambda c: ((c[0] - home[0]) ** 2 + (c[1] - home[1]) ** 2, abs(c[1] - home[1])))
        cands = ([first] if first else []) + rest
    return cands


def belongs_to(p: Place, xy: Tuple[int, int]) -> bool:
    return tuple(xy) in wall_candidates(p)


def distance(p: Place, xy: Tuple[int, int]) -> float:
    """主城到這個地點最近一格（城牆格／關口）的直線距離（格）。"""
    return min(((c[0] - xy[0]) ** 2 + (c[1] - xy[1]) ** 2) ** 0.5 for c in wall_candidates(p))


def place_of(places: Sequence[Place], xy: Optional[Tuple[int, int]]) -> Optional[Place]:
    """這一格是哪個城市／關口的（記錄、介面顯示用）；都不是就 None。"""
    if xy is None:
        return None
    for p in places:
        if belongs_to(p, xy):
            return p
    return None


def nearest(places: Sequence[Place], xy: Tuple[int, int]) -> Optional[Place]:
    if not places:
        return None
    return min(places, key=lambda p: (p.x - xy[0]) ** 2 + (p.y - xy[1]) ** 2)
