"""從已知座標的截圖做上方座標列的「小字」數字樣板（templates/top_digits/<d>_s1.png）。

模擬器不是 1280×720（例如 1600×900）時，遊戲的字比較小、縮成 1280×720 後字高 13 px、筆畫也糊，
用原本 14 px 的樣板會把 6 讀成 5、9 讀成 3、8 讀成 3。這裡把每個已知數字的二值字形對齊左上角、平均起來，
過半就當筆畫，存成第二套樣板；DigitReader 會兩套一起比、取最像的。

  python tools/make_top_digits.py            # 用 dev_samples/emu2_*_top_<X>_<Y>.png（檔名就是正確答案）
  python tools/make_top_digits.py --check    # 只檢查：每張都讀得對嗎（不寫檔）
"""
from __future__ import annotations

import glob
import os
import re
import sys
from collections import defaultdict

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import vision as V  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = re.compile(r"top_(\d+)_(\d+)\.png$")


def samples():
    out = []
    for f in sorted(glob.glob(os.path.join(ROOT, "dev_samples", "emu2_*top_*.png"))):
        m = NAME.search(f)
        if m:
            out.append((f, int(m.group(1)), int(m.group(2))))
    return out


def glyphs(img: np.ndarray, span):
    band = V._white_mask(img[V.TOP_Y[0]:V.TOP_Y[1]])[:, span[0]:span[1]]
    out = []
    for x0, x1 in V.runs(band.any(0)):
        col = band[:, x0:x1 + 1]
        rows = np.flatnonzero(col.any(1))
        if len(rows) and rows[-1] - rows[0] + 1 >= 8:
            out.append(col[rows[0]:rows[-1] + 1])
    return out


def main() -> None:
    check = "--check" in sys.argv
    bad = 0
    if check:
        for f, x, y in samples():
            got = V.read_top_coords(V.load_png(f))
            ok = got == (x, y)
            bad += not ok
            print(("OK  " if ok else "BAD ") + os.path.basename(f), got)
        sys.exit(1 if bad else 0)
    per = defaultdict(list)
    for f, x, y in samples():
        img = V.load_png(f)
        for span, val in ((V.TOP_X_SPAN, x), (V.TOP_Y_SPAN, y)):
            gs = glyphs(img, span)
            if len(gs) != len(str(val)):
                print("skip", os.path.basename(f), val, "found", len(gs), "glyphs")
                continue
            for g, d in zip(gs, str(val)):
                per[d].append(g)
    out_dir = os.path.join(ROOT, "templates", "top_digits")
    for d in "0123456789":
        gs = per.get(d)
        if not gs:
            print("no samples for", d)
            continue
        h = int(round(np.median([g.shape[0] for g in gs])))
        w = int(round(np.median([g.shape[1] for g in gs])))
        acc = np.zeros((h, w))
        for g in gs:
            gi = np.asarray(Image.fromarray((g * 255).astype(np.uint8)).resize((w, h), Image.NEAREST)) > 127
            acc += gi
        tmpl = (acc / len(gs)) >= 0.5
        Image.fromarray((tmpl * 255).astype(np.uint8)).save(os.path.join(out_dir, f"{d}_s1.png"))
        print(d, f"{len(gs)} samples -> {w}x{h}")


if __name__ == "__main__":
    main()
