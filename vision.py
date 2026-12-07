"""看畫面：全部只用 numpy＋Pillow，對象是 BlueStacks 1280×720 的遊戲畫面（RGB uint8 陣列）。

這裡只回答「畫面上有什麼」，不做任何點擊：
  * read_top_coords   上方座標列「X: 864  Y: 119」→ (864, 119)；被視窗蓋住、在城裡時讀不到 → None
  * find_castle_panel 城堡面板（找「Wall Durability／城牆耐久度」標籤）→ 標籤位置、耐久度數字、右邊按鈕的顏色與位置
  * find_attack_dialog「Attack city／進攻城市」視窗的黃色 Attack 按鈕
  * team_busy         左側四支隊伍哪幾隊在行軍（紅色交叉劍＋紅字 Mar…／行軍中）

座標、顏色門檻都是 2026-12-01 在真遊戲（中文與英文介面）量的，量法寫在 DEVELOPMENT.md。
"""
from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

SCREEN_W, SCREEN_H = 1280, 720


def resource_dir() -> str:
    """樣板所在的資料夾：原始碼執行時是本檔旁邊；打包成 exe 時是 exe 旁邊（build_exe.ps1 會把 templates 複製過去）。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


TEMPLATE_DIR = os.path.join(resource_dir(), "templates")


# ------------------------------------------------------------------ 共用小工具
def to_gray(img: np.ndarray) -> np.ndarray:
    return (img[..., 0] * 0.299 + img[..., 1] * 0.587 + img[..., 2] * 0.114).astype(np.float32)


def runs(mask_1d: np.ndarray, min_gap: int = 1) -> List[Tuple[int, int]]:
    """一維布林陣列裡連續為 True 的區段 [(起, 迄)]（迄含）。間隔小於 min_gap 的兩段併成一段。"""
    idx = np.flatnonzero(mask_1d)
    out: List[Tuple[int, int]] = []
    for i in idx:
        i = int(i)
        if out and i - out[-1][1] <= min_gap:
            out[-1] = (out[-1][0], i)
        else:
            out.append((i, i))
    return out


def components(mask: np.ndarray) -> List[Tuple[int, int, int, int, int]]:
    """二值圖的連通區塊（4 連通），回傳 [(x0, y0, x1, y1, 像素數)]。用逐列掃描＋合併，避免額外套件。"""
    h, w = mask.shape
    labels = np.zeros((h, w), dtype=np.int32)
    parent = [0]

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    nxt = 1
    for y in range(h):
        row = mask[y]
        if not row.any():
            continue
        for x0, x1 in runs(row):
            above = labels[y - 1, x0:x1 + 1] if y > 0 else np.zeros(0, dtype=np.int32)
            ids = {int(v) for v in above if v}
            if not ids:
                parent.append(nxt)
                lab = nxt
                nxt += 1
            else:
                roots = sorted({find(i) for i in ids})
                lab = roots[0]
                for r in roots[1:]:
                    parent[r] = lab
            labels[y, x0:x1 + 1] = lab
    boxes: Dict[int, List[int]] = {}
    ys, xs = np.nonzero(labels)
    if len(ys) == 0:
        return []
    roots = np.array([find(int(v)) for v in range(nxt)], dtype=np.int32)
    flat = roots[labels[ys, xs]]
    for r in np.unique(flat):
        sel = flat == r
        bx, by = xs[sel], ys[sel]
        boxes[int(r)] = [int(bx.min()), int(by.min()), int(bx.max()), int(by.max()), int(sel.sum())]
    return [tuple(b) for b in boxes.values()]  # type: ignore[misc]


def ncc_map(gray: np.ndarray, tmpl: np.ndarray) -> np.ndarray:
    """正規化互相關（跟 OpenCV TM_CCOEFF_NORMED 一樣），用 FFT 算整張圖。回傳 (H-h+1, W-w+1) 的分數圖。"""
    H, W = gray.shape
    h, w = tmpl.shape
    if h > H or w > W:
        return np.zeros((0, 0), dtype=np.float32)
    t = tmpl.astype(np.float64) - tmpl.mean()
    tnorm = np.sqrt((t * t).sum())
    if tnorm < 1e-6:
        return np.zeros((H - h + 1, W - w + 1), dtype=np.float32)
    g = gray.astype(np.float64)
    fh, fw = H + h, W + w
    F = np.fft.rfft2(g, (fh, fw))
    T = np.fft.rfft2(t[::-1, ::-1], (fh, fw))
    corr = np.fft.irfft2(F * T, (fh, fw))[h - 1:H, w - 1:W]
    ii = np.pad(g, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    ii2 = np.pad(g * g, ((1, 0), (1, 0))).cumsum(0).cumsum(1)

    def box(s: np.ndarray) -> np.ndarray:
        return s[h:, w:] - s[:-h, w:] - s[h:, :-w] + s[:-h, :-w]

    n = h * w
    s1 = box(ii)
    var = box(ii2) - s1 * s1 / n
    den = np.sqrt(np.maximum(var, 0)) * tnorm
    # 幾乎一片平的區域（標準差 < 3）不算：FFT 的捨入誤差會讓分數暴衝
    ok = var > 9.0 * n
    out = np.where(ok, corr / np.where(ok, den, 1.0), 0.0)
    return np.clip(out, -1.0, 1.0).astype(np.float32)


def best_match(gray: np.ndarray, tmpl: np.ndarray, region: Optional[Tuple[int, int, int, int]] = None
               ) -> Tuple[float, int, int]:
    """在 region=(x0, y0, x1, y1) 裡找最像 tmpl 的位置 → (分數, x, y)，x/y 是樣板左上角在整張圖的座標。"""
    x0, y0 = 0, 0
    if region is not None:
        x0, y0, x1, y1 = region
        x0, y0 = max(0, x0), max(0, y0)
        gray = gray[y0:y1, x0:x1]
    m = ncc_map(gray, tmpl)
    if m.size == 0:
        return 0.0, 0, 0
    iy, ix = np.unravel_index(int(np.argmax(m)), m.shape)
    return float(m[iy, ix]), int(ix) + x0, int(iy) + y0


def load_png(path: str) -> np.ndarray:
    return np.asarray(Image.open(path).convert("RGB"))


# ------------------------------------------------------------------ 數字辨識（樣板比對，二值圖）
def _dice_shifted(glyph: np.ndarray, t: np.ndarray) -> float:
    """同高度、寬度差 1～2 px：不縮放，左右平移對齊取最像的。
    縮放會把字形拉歪：背景亮時「3」左邊多一欄雜點變 9 px 寬，縮回 8 px 後反而比較像「8」（12/03 第 1 台 238 讀成 288）。"""
    w = max(glyph.shape[1], t.shape[1])
    best = 0.0
    for gx in range(w - glyph.shape[1] + 1):
        for tx in range(w - t.shape[1] + 1):
            a = np.zeros((t.shape[0], w), bool)
            b = np.zeros((t.shape[0], w), bool)
            a[:, gx:gx + glyph.shape[1]] = glyph
            b[:, tx:tx + t.shape[1]] = t
            best = max(best, 2.0 * np.logical_and(a, b).sum() / max(1, a.sum() + b.sum()))
    return float(best)


class DigitReader:
    """把一排字切成一個個字元再跟 0–9 樣板比。樣板是二值 PNG（白＝筆畫），名稱 0.png … 9.png；
    同一個數字可以有好幾套（例如 8_s1.png＝模擬器 1600×900 縮下來的小字），全部都比、取最像的。"""

    def __init__(self, folder: str, height: int) -> None:
        self.height = height
        self.tmpl: List[Tuple[str, np.ndarray]] = []
        names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
        for n in names:
            m = re.fullmatch(r"([0-9])(?:_\w+)?\.png", n)
            if m:
                self.tmpl.append((m.group(1), np.asarray(Image.open(os.path.join(folder, n)).convert("L")) > 127))

    def classify(self, glyph: np.ndarray) -> Tuple[str, float]:
        """glyph：二值圖（已裁成字元外框）。回傳 (最像的數字, 相似度 0–1)。"""
        best, score = "?", 0.0
        g = Image.fromarray((glyph * 255).astype(np.uint8))
        for d, t in self.tmpl:
            th, tw = t.shape
            if abs(glyph.shape[1] - tw) > max(3, tw * 0.45):
                continue
            if glyph.shape[0] == th and abs(glyph.shape[1] - tw) <= 2:
                s = _dice_shifted(glyph, t)
            else:
                gi = np.asarray(g.resize((tw, th), Image.NEAREST)) > 127
                inter = np.logical_and(gi, t).sum()
                s = 2.0 * inter / max(1, gi.sum() + t.sum())
            if s > score:
                best, score = d, float(s)
        return best, score

    def read(self, mask: np.ndarray, min_score: float = 0.62, gap_split: int = 1) -> List[Tuple[int, str, float]]:
        """mask：一列文字的二值圖。回傳 [(字元左邊 x, 數字, 分數)]，分數不夠或太小的（逗號、雜點）會被丟掉。"""
        out = []
        for x0, x1 in runs(mask.any(0), min_gap=gap_split):
            col = mask[:, x0:x1 + 1]
            rows = np.flatnonzero(col.any(1))
            if len(rows) == 0:
                continue
            gh = rows[-1] - rows[0] + 1
            if gh < self.height * 0.6:          # 逗號、雜點
                continue
            glyph = col[rows[0]:rows[-1] + 1]
            d, s = self.classify(glyph)
            if s >= min_score:
                out.append((x0, d, s))
        return out


# ------------------------------------------------------------------ 上方座標列
TOP_Y = (19, 37)            # 數字的上下範圍（實測 21–34，多留一點）
TOP_X_SPAN = (550, 630)     # 「X:」後面的數字
TOP_Y_SPAN = (633, 712)     # 「Y:」後面的數字


def _white_mask(img: np.ndarray) -> np.ndarray:
    a = img.astype(np.int16)
    return (a.min(2) > 195) & ((a.max(2) - a.min(2)) < 45)


_top_reader: Optional[DigitReader] = None


def top_reader() -> DigitReader:
    global _top_reader
    if _top_reader is None:
        _top_reader = DigitReader(os.path.join(TEMPLATE_DIR, "top_digits"), height=14)
    return _top_reader


def _read_number(reader: DigitReader, mask: np.ndarray, max_gap: int) -> Optional[int]:
    """把一段裡的數字接起來；字跟字之間隔太遠（不是同一個數字）就只取第一串。"""
    found = reader.read(mask)
    if not found:
        return None
    digits = [found[0]]
    for item in found[1:]:
        if item[0] - digits[-1][0] > max_gap:
            break
        digits.append(item)
    return int("".join(d for _, d, _ in digits))


def read_top_coords(img: np.ndarray) -> Optional[Tuple[int, int]]:
    """世界地圖上方的鏡頭中心座標。讀不到（有視窗蓋住變暗、在城裡、畫面不對）就回 None。"""
    if img.shape[0] != SCREEN_H or img.shape[1] != SCREEN_W:
        return None
    band = _white_mask(img[TOP_Y[0]:TOP_Y[1]])
    vals = []
    for x0, x1 in (TOP_X_SPAN, TOP_Y_SPAN):
        v = _read_number(top_reader(), band[:, x0:x1], max_gap=16)
        if v is None:
            return None
        vals.append(v)
    return vals[0], vals[1]


# ------------------------------------------------------------------ 座標輸入框
def input_box_open(img: np.ndarray) -> bool:
    """點上方 X／Y 座標後，Android 會在畫面最下面開一條白色輸入列（右邊有「確定／OK」）。"""
    band = img[686:712, 660:1140].astype(np.int16)
    return bool((band.min(2) > 235).mean() > 0.85)


# ------------------------------------------------------------------ 任何地圖面板（城堡、別人主城、自己主城、內圈格…）
# 所有點地圖跳出來的面板右上角都有「黃色星星＋藍色分享」兩個小旗子，星星在左、分享在右邊 45 px。
# 實測：有面板 ≥0.96，沒有 ≤0.75。面板大約從星星左邊 355 px 到右邊 90 px。
BADGE_MIN_SCORE = 0.88
_badges: Optional[Tuple[np.ndarray, np.ndarray]] = None


def find_any_panel(img: np.ndarray) -> Optional[Tuple[int, int]]:
    """有面板就回傳星星旗子左上角 (x, y)。"""
    global _badges
    if _badges is None:
        _badges = (to_gray(load_png(os.path.join(TEMPLATE_DIR, "badge_star.png"))),
                   to_gray(load_png(os.path.join(TEMPLATE_DIR, "badge_share.png"))))
    gray = to_gray(img)
    s1, x, y = best_match(gray, _badges[0], (0, 0, SCREEN_W, 420))
    if s1 < BADGE_MIN_SCORE:
        return None
    s2, x2, y2 = best_match(gray, _badges[1], (x + 30, max(0, y - 6), x + 80, y + 36))
    if s2 < BADGE_MIN_SCORE or abs(x2 - x - 45) > 3 or abs(y2 - y) > 3:
        return None
    return x, y


CLOSE_POINT_LEFT = (300, 385)     # 面板偏右時點這裡。12/07：原本 (250,450) 會點到左邊「進攻失敗」戰報小卡（x 95–355、y 425–570）→ 打開戰鬥信件
CLOSE_POINT_RIGHT = (1000, 300)


def close_point(star_x: int) -> Tuple[int, int]:
    """關面板要點的地方（面板外面的地圖）：面板偏右就點左邊，偏左就點右邊。"""
    return CLOSE_POINT_LEFT if star_x - 355 > 380 else CLOSE_POINT_RIGHT


MAIL_CLOSE = (1238, 80)           # 信件視窗右上角的白色 X


def mail_open(img: np.ndarray) -> bool:
    """信件（戰鬥報告）視窗開著：右邊內文是米色、右上角有白色 X（12/07 點到戰報小卡打開過）。"""
    body = img[560:600, 540:760].reshape(-1, 3).astype(np.int16).mean(0)
    x = (img[65:95, 1225:1255].min(2) > 230).mean()
    return bool(body[0] > 225 and body[1] > 205 and body[2] > 185 and x >= 0.15)


# ------------------------------------------------------------------ 城堡面板
@dataclass
class CastlePanel:
    label_xy: Tuple[int, int]           # 「Wall Durability／城牆耐久度」（關口是「Durability／耐久度」）標籤左上角
    lang: str                           # 認出的是哪一種語言的標籤（en / zh）
    durability: Optional[int]           # 城牆耐久度；讀不出來是 None
    button: str                         # red＝攻擊、yellow＝宣戰（保護期）、own＝自己聯盟的城（駐守＋捐獻兩顆黃鈕）、wait＝最右邊的攻擊是灰的（宣戰還沒完成）、none＝沒找到
    button_xy: Optional[Tuple[int, int]]  # 右邊按鈕中心
    side: str                           # 面板在畫面左半還是右半（關面板要點另一邊）
    score: float = 0.0
    digits: int = 0                     # 耐久度認出幾個數字（「0」只有 1 個；用來確認真的是 0，不是認漏）
    kind: str = "wall"                  # wall＝城堡外圈格（城牆）、gate＝關口

    @property
    def wall_down(self) -> bool:
        """城牆已破（第一階段結束）：耐久度就是一個「0」。"""
        return self.durability == 0 and self.digits == 1

    @property
    def attackable(self) -> bool:
        return self.button == "red" and (self.durability or 0) > 0


_label_tmpls: Dict[str, Dict[str, np.ndarray]] = {}


def label_templates(kind: str = "wall") -> Dict[str, np.ndarray]:
    """kind＝wall：「Wall Durability／城牆耐久度」；gate：關口的「Durability／耐久度」（英文樣板是從城牆標籤裁的，還沒在英文關口面板上看過）。"""
    if kind not in _label_tmpls:
        out = {}
        for lang in ("en", "zh"):
            p = os.path.join(TEMPLATE_DIR, f"label_{kind}_{lang}.png")
            if os.path.exists(p):
                out[lang] = to_gray(load_png(p))
        _label_tmpls[kind] = out
    return _label_tmpls[kind]


LABEL_MIN_SCORE = 0.75
# 數值右緣＝標籤左緣＋268（中英文都量過）；數值那一列從標籤左緣＋120 開始找
VALUE_DX = (120, 280)


def _text_mask(img: np.ndarray, kind: str = "wall") -> np.ndarray:
    """面板上的字是藍灰色（約 74,113,156），底是淺藍（約 200,225,240）。關口面板的數字比較深、偏灰（約 80,87,106）。"""
    a = img.astype(np.int16)
    m = (a.max(2) < 185) & (a[..., 2] - a[..., 0] > 45)
    if kind == "gate":
        m |= (a.max(2) < 150) & (a[..., 2] - a[..., 0] > 10)
    return m


# 耐久度數字：字是反鋸齒的藍灰色，二值化後 3／8／0 容易混。改用灰階「墨水濃度」視窗（14×11）跟平均樣板做 NCC，
# 允許上下左右各偏 1 px。樣板 templates/panel_ink/0–9.png 是 12/01 多張已知數值的面板平均出來的。
INK_H, INK_W = 14, 11
_ink_tmpls: Optional[Dict[str, np.ndarray]] = None


def ink_templates() -> Dict[str, np.ndarray]:
    global _ink_tmpls
    if _ink_tmpls is None:
        _ink_tmpls = {}
        for d in "0123456789":
            p = os.path.join(TEMPLATE_DIR, "panel_ink", f"{d}.png")
            if os.path.exists(p):
                _ink_tmpls[d] = np.asarray(Image.open(p).convert("L")).astype(np.float64) / 255.0
    return _ink_tmpls


def _ink(img: np.ndarray) -> np.ndarray:
    """面板字的濃度 0–1：底色紅色通道約 205、字約 74。"""
    return np.clip((205.0 - img[..., 0].astype(np.float64)) / 125.0, 0.0, 1.0)


def _ncc(a: np.ndarray, b: np.ndarray) -> float:
    a = a - a.mean()
    b = b - b.mean()
    den = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / den) if den > 1e-9 else 0.0


def durability_glyphs(img: np.ndarray, lx: int, ly: int, lh: int, kind: str = "wall") -> List[np.ndarray]:
    """耐久度那一列的每個數字（逗號、雜點去掉），各自取成 14×11 的墨水視窗。"""
    y0, y1 = ly - 3, ly + lh + 3
    x0, x1 = lx + VALUE_DX[0], min(SCREEN_W, lx + VALUE_DX[1])
    if y0 < 0 or y1 > img.shape[0] or x0 >= x1:
        return []
    sub = img[y0:y1, x0:x1]
    mask = _text_mask(sub, kind)
    ink = _ink(sub)
    out = []
    for a, b in runs(mask.any(0)):
        rows = np.flatnonzero(mask[:, a:b + 1].any(1))
        if rows[-1] - rows[0] + 1 < 8:          # 逗號
            continue
        win = np.zeros((INK_H, INK_W))
        r0, c0 = max(0, rows[0] - 1), max(0, a - 1)
        w = ink[r0:r0 + INK_H, c0:c0 + INK_W]
        win[:w.shape[0], :w.shape[1]] = w
        out.append(win)
    return out


def classify_ink(win: np.ndarray) -> Tuple[str, float]:
    best, score = "?", -1.0
    for d, t in ink_templates().items():
        s = max(_ncc(np.roll(np.roll(win, dy, 0), dx, 1), t) for dy in (-1, 0, 1) for dx in (-1, 0, 1))
        if s > score:
            best, score = d, s
    return best, score


INK_MIN_SCORE = 0.6


def read_durability(img: np.ndarray, lx: int, ly: int, lh: int, kind: str = "wall") -> Tuple[Optional[int], int]:
    """回傳 (耐久度, 認出幾個數字)。有任何一個字認不出來就是 (None, 0)，寧可再看一次也不要猜。"""
    glyphs = durability_glyphs(img, lx, ly, lh, kind)
    if not glyphs:
        return None, 0
    digits = []
    for g in glyphs:
        d, s = classify_ink(g)
        if s < INK_MIN_SCORE:
            return None, 0
        digits.append(d)
    return int("".join(digits)), len(digits)


def _color_masks(img: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    a = img.astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    red = (r > 175) & (r - g > 85) & (r - b > 70) & (g < 125)
    yellow = (r > 200) & (g > 150) & (b < 120) & (r - b > 110)
    blue = (b > 190) & (b - r > 80) & (g > 110)
    return red, yellow, blue


def _big_blob(mask: np.ndarray, min_w: int, min_h: int, max_w: int = 400, max_h: int = 120
              ) -> Optional[Tuple[int, int, int, int, int]]:
    best = None
    for c in components(mask):
        x0, y0, x1, y1, n = c
        w, h = x1 - x0 + 1, y1 - y0 + 1
        if min_w <= w <= max_w and min_h <= h <= max_h and n > 0.45 * w * h:
            if best is None or n > best[4]:
                best = c
    return best


def _blobs(mask: np.ndarray, min_w: int, min_h: int, max_w: int = 400, max_h: int = 120
           ) -> List[Tuple[int, int, int, int, int]]:
    out = []
    for c in components(mask):
        x0, y0, x1, y1, n = c
        w, h = x1 - x0 + 1, y1 - y0 + 1
        if min_w <= w <= max_w and min_h <= h <= max_h and n > 0.45 * w * h:
            out.append(c)
    return out


def _find_label(gray: np.ndarray, kind: str) -> Optional[Tuple[float, int, int, str, int]]:
    best = None
    for lang, t in label_templates(kind).items():
        s, x, y = best_match(gray, t, (0, 60, SCREEN_W, 560))
        if s >= LABEL_MIN_SCORE and (best is None or s > best[0]):
            best = (s, x, y, lang, t.shape[0])
    return best


# 按鈕列在標籤下方的哪一段（y 相對標籤上緣）。關口面板多一行「守軍數量」、按鈕位置還沒看過（平常只寫「只有指定陣營的聯盟可攻打」），範圍放寬。
BUTTON_DY = {"wall": (300, 430), "gate": (240, 430)}


def find_castle_panel(img: np.ndarray) -> Optional[CastlePanel]:
    """畫面上有沒有城堡外圈格子（城牆）或關口的面板。內圈格子（守軍數量）、別的建築、空地都會回 None。

    「城牆耐久度」裡也有「耐久度」，所以先找城牆標籤，找不到才找關口標籤。
    """
    gray = to_gray(img)
    kind = "wall"
    best = _find_label(gray, "wall")
    if best is None:
        kind = "gate"
        best = _find_label(gray, "gate")
    if best is None:
        return None
    s, lx, ly, lang, lh = best
    dur, ndig = read_durability(img, lx, ly, lh, kind)
    # 按鈕列在標籤下方、從標籤左邊往左 180 到往右 320 的範圍
    dy0, dy1 = BUTTON_DY[kind]
    bx0, by0 = max(0, lx - 180), min(SCREEN_H, ly + dy0)
    bx1, by1 = min(SCREEN_W, lx + 320), min(SCREEN_H, ly + dy1)
    sub = img[by0:by1, bx0:bx1]
    button, bxy = "none", None
    if sub.size:
        red, yellow, blue = _color_masks(sub)
        reds, yellows, blues = _blobs(red, 70, 25), _blobs(yellow, 70, 25), _blobs(blue, 70, 25)
        # 12/07：我們聯盟宣戰的關口，面板是「查看（藍）＋取消宣戰（紅）＋攻擊」——攻擊在最右邊，宣戰還沒完成時是灰的。
        # 曾把「取消宣戰」當攻擊按下去。→ 動作鈕一律是那一排「最右邊」的按鈕；最右邊是灰的＝還不能打（wait）。
        row = [("red", b) for b in reds] + [("yellow", b) for b in yellows] + [("blue", b) for b in blues]
        if row:
            ys = [(b[1] + b[3]) / 2 for _, b in row]
            hs = [b[3] - b[1] + 1 for _, b in row]
            a = sub.astype(np.int16)
            grey = ((a.min(2) >= 115) & (a.max(2) <= 190) & ((a.max(2) - a.min(2)) <= 14))
            for b in _blobs(grey, 70, 25):
                cy = (b[1] + b[3]) / 2
                if any(abs(cy - y) <= 15 for y in ys) and min(abs((b[3] - b[1] + 1) - h) for h in hs) <= 15:
                    row.append(("grey", b))
        pick = None
        if row:
            color, right = max(row, key=lambda cb: cb[1][2])
            if color == "red":
                button, pick = "red", right
            elif color == "grey":
                button, pick = "wait", None
            elif len(yellows) >= 2:
                # 自己聯盟的城：查看（藍）＋駐守（黃）＋捐獻（黃）。保護期的敵城只有查看＋宣戰一顆黃鈕。
                button, pick = "own", max(yellows, key=lambda b: b[4])
            elif color == "yellow":
                button, pick = "yellow", right
        if pick is not None:
            x0, y0, x1, y1, _ = pick
            bxy = (bx0 + (x0 + x1) // 2, by0 + (y0 + y1) // 2)
    side = "left" if lx + 60 < SCREEN_W // 2 else "right"
    return CastlePanel((lx, ly), lang, dur, button, bxy, side, s, ndig, kind)


# ------------------------------------------------------------------ 進攻視窗
@dataclass
class AttackDialog:
    attack_xy: Tuple[int, int]                  # 黃色 Attack／進攻 按鈕中心
    refill_xy: Tuple[int, int]                  # 藍色 Refill／一鍵補兵 按鈕中心
    cards: Dict[int, Dict[str, bool]] = field(default_factory=dict)   # 左邊隊伍卡片 {隊: {busy, selected}}

    @property
    def selected(self) -> Optional[int]:
        for team, c in self.cards.items():
            if c["selected"]:
                return team
        return None


DIALOG_REGION = (250, 40, 1180, 660)
# 進攻視窗左邊的隊伍卡片（I～IV）：卡片上緣 y、點卡片中間就選那一隊
DIALOG_CARD_TOPS = {1: 22, 2: 167, 3: 312, 4: 457}
DIALOG_CARD_CENTERS = {t: (120, top + 70) for t, top in DIALOG_CARD_TOPS.items()}


def dialog_cards(img: np.ndarray) -> Dict[int, Dict[str, bool]]:
    """選中的卡片右邊框是一條亮白（左邊框會被 Facebook 浮動鈕擋到，所以看右邊）；忙的卡片右上角有紅色交叉劍。"""
    red, _, _ = _color_masks(img[:, :240])
    a = img[:, :240].astype(np.int16)
    out: Dict[int, Dict[str, bool]] = {}
    for team, top in DIALOG_CARD_TOPS.items():
        col = a[top + 30:top + 120, 224:236]
        white = ((col.min(2) > 190) & ((col.max(2) - col.min(2)) < 70)).sum()
        out[team] = {"busy": bool(red[top:top + 40, 190:232].sum() >= 6), "selected": bool(white >= 120)}
    return out


def find_attack_dialog(img: np.ndarray) -> Optional[AttackDialog]:
    """「Attack city／進攻城市」視窗：左邊藍色 Refill／一鍵補兵、右邊黃色 Attack／進攻，左側有隊伍卡片。

    城堡面板保護期也是「藍＋黃」兩顆鈕，所以呼叫端要先確認畫面上沒有城堡面板（find_castle_panel 是 None）。
    視窗還在淡入、或 Attack 剛被按下去（變暗）時，黃色不夠亮，會回 None，等下一張再看。
    """
    x0, y0, x1, y1 = DIALOG_REGION
    sub = img[y0:y1, x0:x1]
    _, yellow, blue = _color_masks(sub)
    yb = _big_blob(yellow, 90, 28, 260, 80)
    bb = _big_blob(blue, 90, 28, 260, 80)
    if yb is None or bb is None:
        return None
    # 藍鈕要在黃鈕左邊、同一列
    if not (bb[2] < yb[0] and abs((bb[1] + bb[3]) / 2 - (yb[1] + yb[3]) / 2) < 20):
        return None
    attack = (x0 + (yb[0] + yb[2]) // 2, y0 + (yb[1] + yb[3]) // 2)
    refill = (x0 + (bb[0] + bb[2]) // 2, y0 + (bb[1] + bb[3]) // 2)
    return AttackDialog(attack, refill, dialog_cards(img))


# ------------------------------------------------------------------ 左側隊伍狀態
# 四支隊伍的狀態格（頭像右邊那塊：圖示＋「Mar…／Gar…／Standby」）。每列 52 px。
# ------------------------------------------------------------------ 城牆破了：城堡裡冒出光柱
# 12/04 使用者指定：城牆被攻破後城堡中間會冒出四道光柱（顏色不一定，橘、紅、綠都有），一出現就停手。
# 光柱＝很窄（約 4 px）的白色亮芯＋兩旁有顏色的光暈，直直往下 40 px 以上。地圖上還有一種「單獨一道」的綠色
# 標記光柱（玩家標記點），所以要同時看到兩道以上、左右相隔 50～300 px、高度有重疊才算。
# 樣本：tests/fixtures/map_idle、map_after_jump、input_box、panel_en_wall_down（12/01 斯維爾第二階段）。
BEAM_X = (160, 1120)
BEAM_Y = (40, 620)
BEAM_MIN_RUN = 40


def siege_beams(img: np.ndarray) -> List[Tuple[int, int, int]]:
    """找畫面上的光柱，回傳 [(x, 上緣 y, 下緣 y)]。"""
    a = img[:, :, :3].astype(np.int16)
    mn, mx = a.min(axis=2), a.max(axis=2)
    white = mn >= 225
    glow = (mx >= 170) & ((mx - mn) >= 70)
    y0, y1 = BEAM_Y
    x0, x1 = BEAM_X
    counts = white[y0:y1, x0:x1].sum(axis=0)
    found: List[Tuple[int, int, int, int]] = []
    for x in (np.nonzero(counts >= BEAM_MIN_RUN)[0] + x0):
        best = cur = end = 0
        for i, v in enumerate(white[y0:y1, x]):
            cur = cur + 1 if v else 0
            if cur > best:
                best, end = cur, i
        if best < BEAM_MIN_RUN:
            continue
        top, bot = y0 + end - best + 1, y0 + end + 1
        side_white = max(white[top:bot, x - 7].mean(), white[top:bot, x + 7].mean())
        gl = glow[top:bot, x - 6:x - 2].any(axis=1).mean()
        gr = glow[top:bot, x + 3:x + 7].any(axis=1).mean()
        if side_white < 0.3 and gl > 0.5 and gr > 0.5:
            if found and x - found[-1][0] <= 6:          # 同一道光柱的相鄰欄：留最長的
                if best > found[-1][1]:
                    found[-1] = (int(x), best, top, bot)
            else:
                found.append((int(x), best, top, bot))
    return [(x, top, bot) for x, _, top, bot in found]


def wall_broken_beams(img: np.ndarray) -> bool:
    """城堡裡冒出兩道以上的光柱（城牆已破、第二階段）。"""
    b = siege_beams(img)
    for i in range(len(b)):
        for j in range(i + 1, len(b)):
            gap = abs(b[j][0] - b[i][0])
            overlap = min(b[i][2], b[j][2]) - max(b[i][1], b[j][1])
            if 50 <= gap <= 300 and overlap >= 20:
                return True
    return False


TEAM_ROWS = {1: 315, 2: 367, 3: 419, 4: 471}
TEAM_STATUS_X = (62, 142)
TEAM_ROW_H = 44


def team_cards_overlay(img: np.ndarray) -> float:
    """左下「隊伍調整」藍色大按鈕佔多少（0～1）。進攻視窗／「行軍中・撤軍中」小視窗打開時，
    左邊整欄換成四張大隊伍卡片＋這顆按鈕，會蓋住隊伍欄（12/07 實測：蓋住時 0.87，世界地圖 ≤ 0.03，淡入中 0.05）。"""
    a = img[632:676, 30:210].astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return float(((b > 200) & (g > 150) & (r < 160) & (b - r > 80)).mean())


def cards_overlay_open(img: np.ndarray) -> bool:
    """左邊是大隊伍卡片（進攻視窗或「行軍中／撤軍中＋加速」小視窗開著）。"""
    return team_cards_overlay(img) >= 0.3


def team_status(img: np.ndarray) -> Dict[int, str]:
    """每隊 'busy'（行軍中：紅色交叉劍／紅字）或 'idle'（駐防、待命）；那一列看起來不像隊伍欄就 'unknown'。

    左邊被大隊伍卡片蓋住（或正在淡入）時一律 'unknown'：卡片上的白字會被當成「待命中」，
    12/07 因此把撤軍中的第 1 隊當空閒、在「撤軍中」小視窗上點到了加速。"""
    if team_cards_overlay(img) >= 0.04:
        return {t: "unknown" for t in TEAM_ROWS}
    out: Dict[int, str] = {}
    red_all, _, _ = _color_masks(img)
    for team, y in TEAM_ROWS.items():
        x0, x1 = TEAM_STATUS_X
        red = red_all[y:y + TEAM_ROW_H, x0:x1]
        if red.sum() >= 25:
            out[team] = "busy"
            continue
        # 待命／駐防：有白色或灰色字（Standby、Gar… 都是淺色字）
        a = img[y:y + TEAM_ROW_H, x0:x1].astype(np.int16)
        light = (a.min(2) > 150) & ((a.max(2) - a.min(2)) < 50)
        out[team] = "idle" if light.sum() >= 20 else "unknown"
    return out


__all__ = ["read_top_coords", "find_any_panel", "close_point", "find_castle_panel", "find_attack_dialog", "dialog_cards", "team_status", "team_cards_overlay", "cards_overlay_open", "mail_open", "MAIL_CLOSE",
           "CastlePanel", "AttackDialog", "DIALOG_CARD_CENTERS", "load_png", "best_match", "ncc_map", "components"]
