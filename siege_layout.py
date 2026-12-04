"""城堡示意圖的幾何：4×4 城堡＋外面一圈 12 個 2×2 領地（主城）位置。

座標慣例（12/04 雅恩洛夫 829,183 實測）：
- 遊戲的 Y 往下變大；城堡面板上的小方格把錨點 829,183 畫在左下角 → 錨點＝最左欄、最下列。
- 主城佔 2×2，面板上顯示的座標也是左下角那格（點 834,185 開出 BobTron「833,185」）。
- 4×4 城堡外面剛好排得下一圈 12 個 2×2 領地：8×8 的方塊挖掉中間 4×4。
  上排 4 個、下排 4 個、左右各 2 個（實測 833,183、833,185 都是主城，827,185 是使用者主城）。
"""
from __future__ import annotations

from typing import Iterable, List, Optional, Sequence, Tuple

XY = Tuple[int, int]

GRID = 8          # 示意圖是 8×8 格
CASTLE = 4        # 城堡 4×4，放在 (2,2)～(5,5)
SLOT = 2          # 領地 2×2


class Layout:
    """以城堡實際佔的 16 格為準（左上角 x0,y0；y 往下變大）。"""

    def __init__(self, x0: int, y0: int) -> None:
        self.x0, self.y0 = x0, y0

    # ---------------------------------------------------------------- 建立
    @classmethod
    def from_tiles(cls, tiles: Iterable[XY]) -> Optional["Layout"]:
        """從記下的城牆格（或任何城堡的格子）推城堡範圍。"""
        tiles = [tuple(t) for t in tiles]
        if not tiles:
            return None
        xs = [t[0] for t in tiles]
        ys = [t[1] for t in tiles]
        if max(xs) - min(xs) != CASTLE - 1 or max(ys) - min(ys) != CASTLE - 1:
            return None
        return cls(min(xs), min(ys))

    @classmethod
    def from_anchor(cls, x: int, y: int) -> "Layout":
        """地圖資料的錨點＝最左欄、最下列。"""
        return cls(x, y - (CASTLE - 1))

    # ---------------------------------------------------------------- 格子
    @property
    def anchor(self) -> XY:
        return self.x0, self.y0 + CASTLE - 1

    def tiles(self) -> List[XY]:
        return [(x, y) for y in range(self.y0, self.y0 + CASTLE) for x in range(self.x0, self.x0 + CASTLE)]

    def walls(self) -> List[XY]:
        """外圈 12 格（城牆耐久度）。"""
        x1, y1 = self.x0 + CASTLE - 1, self.y0 + CASTLE - 1
        return [t for t in self.tiles() if t[0] in (self.x0, x1) or t[1] in (self.y0, y1)]

    def inner(self) -> List[XY]:
        """中間 4 格（守軍）。"""
        w = set(self.walls())
        return [t for t in self.tiles() if t not in w]

    def is_wall(self, xy: XY) -> bool:
        return tuple(xy) in self.walls()

    # ---------------------------------------------------------------- 領地
    def slots(self) -> List[XY]:
        """12 個領地的座標（2×2 的左下角，跟遊戲面板顯示的一樣），上排→左右→下排。"""
        left, right = self.x0 - SLOT, self.x0 + CASTLE
        cols = [self.x0 - SLOT + SLOT * i for i in range(4)]
        top = self.y0 - 1                       # 上排佔 y0-2..y0-1，左下角在 y0-1
        bottom = self.y0 + CASTLE + SLOT - 1    # 下排佔 y0+4..y0+5
        out = [(c, top) for c in cols]
        for row in (self.y0 + 1, self.y0 + 3):  # 左右兩欄各 2 個
            out.append((left, row))
            out.append((right, row))
        out += [(c, bottom) for c in cols]
        return out

    @staticmethod
    def slot_tiles(slot: XY) -> List[XY]:
        x, y = slot
        return [(x, y), (x + 1, y), (x, y - 1), (x + 1, y - 1)]

    def slot_of(self, xy: Optional[XY]) -> Optional[XY]:
        """主城座標在哪一個領地（差 1 格內也算：鏡頭回主城時停的格子會差一點）。"""
        if xy is None:
            return None
        best, best_d = None, 99
        for s in self.slots():
            d = min(max(abs(t[0] - xy[0]), abs(t[1] - xy[1])) for t in self.slot_tiles(s))
            if d < best_d:
                best, best_d = s, d
        return best if best_d <= 1 else None

    def nearest_walls(self, slot: XY) -> List[XY]:
        """從這個領地出發，城牆格由近到遠（點不到時照這個順序換）。"""
        st = self.slot_tiles(slot)
        cx = sum(t[0] for t in st) / 4
        cy = sum(t[1] for t in st) / 4

        def key(w: XY):
            d = min((w[0] - t[0]) ** 2 + (w[1] - t[1]) ** 2 for t in st)
            return d, (w[0] - cx) ** 2 + (w[1] - cy) ** 2, w[1], w[0]
        return sorted(self.walls(), key=key)

    # ---------------------------------------------------------------- 示意圖格子
    def cell_to_xy(self, col: int, row: int) -> XY:
        """示意圖 8×8 的第 col 欄、第 row 列（左上 0,0）→ 遊戲座標。"""
        return self.x0 - SLOT + col, self.y0 - SLOT + row

    def xy_to_cell(self, xy: XY) -> XY:
        return xy[0] - (self.x0 - SLOT), xy[1] - (self.y0 - SLOT)


def layout_for(place, known_walls: Sequence[XY] = (), target: Optional[XY] = None) -> Optional[Layout]:
    """這座城的示意圖：先用記下的 12 格城牆定範圍；沒有就用地圖錨點（最左欄、最下列）。"""
    lay = Layout.from_tiles(known_walls) if len(known_walls) >= 2 else None
    if lay is None and place is not None:
        if not getattr(place, "is_city", True):
            return None
        lay = Layout.from_anchor(place.x, place.y)
        # 錨點也可能在倒數第二列：目標格落在下面那種位置就往下挪一列
        if target is not None and not lay.is_wall(target):
            alt = Layout(lay.x0, lay.y0 + 1)
            if alt.is_wall(target):
                lay = alt
    return lay
