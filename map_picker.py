"""「選擇目標」地圖視窗：極北之地／Frozen Realm 全圖，城市與關口分兩個圖層、右邊兩個分頁清單，點一下選要打哪一個。

  左邊：遊戲區域地圖的截圖（data/frozen_realm_map.jpg），城市畫圓點、關口畫菱形，顏色看等級；主城畫星星。
        滑過去下方顯示名稱／等級／座標／離主城幾格，點一下選取（橘色大圈）。
  右邊：搜尋框（中英文名、座標都能搜）＋「城市 80」「關口 76」兩個分頁，點清單也會在地圖上標出來，按兩下＝確定。
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageTk

import places as P
from i18n import tr

LEVEL_COLORS = {15: "#43a047", 16: "#1e88e5", 17: "#8e24aa", 18: "#e53935"}
PICK_COLOR = "#ff8f00"
HOME_COLOR = "#ffd600"


def level_color(level: int) -> str:
    return LEVEL_COLORS.get(level, "#757575")


def star_points(cx: float, cy: float, r: float) -> List[float]:
    import math
    pts = []
    for i in range(10):
        rr = r if i % 2 == 0 else r * 0.45
        a = -math.pi / 2 + i * math.pi / 5
        pts += [cx + rr * math.cos(a), cy + rr * math.sin(a)]
    return pts


def matches(p: P.Place, query: str) -> bool:
    q = query.strip().lower()
    if not q:
        return True
    return q in p.name.lower() or q in p.name_zh.lower() or q in f"{p.x},{p.y}" or q in f"{p.x} {p.y}"


class MapPicker:
    """模態視窗。on_done(place) 在按「確定」時呼叫；取消就不呼叫。"""

    def __init__(self, parent: tk.Misc, realm: P.Realm, current: Optional[P.Place],
                 home: Optional[Tuple[int, int]], on_done: Callable[[P.Place], None]) -> None:
        self.realm = realm
        self.home = home
        self.on_done = on_done
        self.selected: Optional[P.Place] = None
        self.win = tk.Toplevel(parent)
        self.win.title(tr(f"選擇目標：{realm.name_zh}", f"Choose target: {realm.name}"))
        self.win.transient(parent)
        self.v_cities = tk.BooleanVar(value=True)
        self.v_gates = tk.BooleanVar(value=True)
        self.v_search = tk.StringVar()
        self.v_hover = tk.StringVar()
        self.v_pick = tk.StringVar()
        self.items: Dict[int, P.Place] = {}        # canvas 物件 id → 地點
        self.trees: Dict[str, ttk.Treeview] = {}
        self.rows: Dict[str, P.Place] = {}         # Treeview iid → 地點

        self.scale = 1.0
        self.photo = None
        self.build()
        self.fill_trees()
        if current is not None:
            self.select(current, from_tree=False)
        self.win.grab_set()
        self.win.focus_set()
        self.win.bind("<Escape>", lambda e: self.win.destroy())

    # ------------------------------------------------------------ 版面
    def build(self) -> None:
        body = ttk.Frame(self.win)
        body.pack(fill="both", expand=True, padx=8, pady=8)

        left = ttk.Frame(body)
        left.pack(side="left", fill="both")
        bar = ttk.Frame(left)
        bar.pack(fill="x")
        ttk.Checkbutton(bar, text=tr("顯示城市（●）", "Show cities (●)"), variable=self.v_cities,
                        command=self.apply_layers).pack(side="left")
        ttk.Checkbutton(bar, text=tr("顯示關口（◆）", "Show checkpoints (◆)"), variable=self.v_gates,
                        command=self.apply_layers).pack(side="left", padx=8)
        legend = ttk.Frame(bar)
        legend.pack(side="right")
        for lv, col in LEVEL_COLORS.items():
            tk.Label(legend, text="■", fg=col).pack(side="left")
            ttk.Label(legend, text=tr(f"{lv} 級 ", f"Lv{lv} ")).pack(side="left")

        screen_h = self.win.winfo_screenheight()
        target_h = max(400, min(720, screen_h - 220))
        if self.realm.image_path:
            img = Image.open(self.realm.image_path).convert("RGB")
            self.scale = target_h / img.height
            img = img.resize((int(img.width * self.scale), target_h), Image.LANCZOS)
            self.photo = ImageTk.PhotoImage(img)
            w, h = img.width, img.height
        else:
            w = h = target_h
        self.canvas = tk.Canvas(left, width=w, height=h, bg="#1b2733", highlightthickness=0, cursor="hand2")
        self.canvas.pack(pady=(4, 0))
        if self.photo is not None:
            self.canvas.create_image(0, 0, image=self.photo, anchor="nw")
        self.draw_markers()
        ttk.Label(left, textvariable=self.v_hover, foreground="#444").pack(anchor="w", pady=(4, 0))
        self.canvas.bind("<Motion>", self.on_motion)
        self.canvas.bind("<Leave>", lambda e: self.v_hover.set(""))
        self.canvas.bind("<Button-1>", self.on_click)

        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True, padx=(10, 0))
        sf = ttk.Frame(right)
        sf.pack(fill="x")
        ttk.Label(sf, text=tr("搜尋", "Search")).pack(side="left")
        ent = ttk.Entry(sf, textvariable=self.v_search, width=24)
        ent.pack(side="left", fill="x", expand=True, padx=4)
        self.v_search.trace_add("write", lambda *a: self.fill_trees())
        self.nb = ttk.Notebook(right)
        self.nb.pack(fill="both", expand=True, pady=6)
        cols = ("name", "level", "xy", "dist")
        for kind, title in ((P.CITY, tr("城市", "Cities")), (P.GATE, tr("關口", "Checkpoints"))):
            fr = ttk.Frame(self.nb)
            tv = ttk.Treeview(fr, columns=cols, show="headings", height=22, selectmode="browse")
            tv.heading("name", text=tr("名稱", "Name"))
            tv.heading("level", text=tr("等級", "Lv"))
            tv.heading("xy", text=tr("座標", "X,Y"))
            tv.heading("dist", text=tr("離主城", "Distance"))
            tv.column("name", width=190)
            tv.column("level", width=44, anchor="center")
            tv.column("xy", width=76, anchor="center")
            tv.column("dist", width=64, anchor="e")
            sb = ttk.Scrollbar(fr, command=tv.yview)
            tv.configure(yscrollcommand=sb.set)
            tv.pack(side="left", fill="both", expand=True)
            sb.pack(side="right", fill="y")
            tv.bind("<<TreeviewSelect>>", lambda e, k=kind: self.on_tree_select(k))
            tv.bind("<Double-1>", lambda e: self.ok())
            self.nb.add(fr, text=f"{title} {len(self.realm.of_type(kind))}")
            self.trees[kind] = tv

        ttk.Label(right, textvariable=self.v_pick, font=("Microsoft JhengHei UI", 10, "bold"),
                  wraplength=380).pack(anchor="w")
        if self.home is None:
            ttk.Label(right, text=tr("（還不知道主城在哪：按一次「開始」後會顯示離主城的距離）",
                                     "(Your city isn't known yet - distances show after you press Start once)"),
                      foreground="#777", wraplength=380).pack(anchor="w")
        bf = ttk.Frame(right)
        bf.pack(fill="x", pady=(6, 0))
        self.ok_btn = ttk.Button(bf, text=tr("確定", "OK"), command=self.ok, state="disabled")
        self.ok_btn.pack(side="right")
        ttk.Button(bf, text=tr("取消", "Cancel"), command=self.win.destroy).pack(side="right", padx=6)
        ent.focus_set()

    def px(self, x: float, y: float) -> Tuple[float, float]:
        if self.realm.affine:
            u, v = self.realm.to_pixel(x, y)
            return u * self.scale, v * self.scale
        return x * self.scale, y * self.scale

    def draw_markers(self) -> None:
        c = self.canvas
        for p in self.realm.places:
            u, v = self.px(p.x, p.y)
            col = level_color(p.level)
            if p.is_city:
                i = c.create_oval(u - 5, v - 5, u + 5, v + 5, fill=col, outline="white", width=1.5, tags=("place", "city"))
            else:
                i = c.create_polygon(u, v - 6, u + 6, v, u, v + 6, u - 6, v, fill=col, outline="white", width=1.5,
                                     tags=("place", "gate"))
            self.items[i] = p
        if self.home is not None:
            u, v = self.px(*self.home)
            c.create_polygon(star_points(u, v, 10), fill=HOME_COLOR, outline="black", width=1, tags=("home",))
        self.pick_ring = c.create_oval(0, 0, 0, 0, outline=PICK_COLOR, width=3, state="hidden")

    def apply_layers(self) -> None:
        self.canvas.itemconfigure("city", state="normal" if self.v_cities.get() else "hidden")
        self.canvas.itemconfigure("gate", state="normal" if self.v_gates.get() else "hidden")

    # ------------------------------------------------------------ 清單
    def dist_text(self, p: P.Place) -> str:
        return f"{P.distance(p, self.home):.0f}" if self.home else ""

    def fill_trees(self) -> None:
        q = self.v_search.get()
        self.rows.clear()
        for kind, tv in self.trees.items():
            tv.delete(*tv.get_children())
            items = [p for p in self.realm.of_type(kind) if matches(p, q)]
            items.sort(key=(lambda p: (P.distance(p, self.home), p.name)) if self.home else (lambda p: (p.level, p.name)))
            for p in items:
                name = f"{p.name_zh}  {p.name}" if tr("zh", "en") == "zh" else p.name
                iid = tv.insert("", "end", values=(name, p.level, f"{p.x},{p.y}", self.dist_text(p)))
                self.rows[iid] = p
        if self.selected is not None:
            self.select(self.selected, from_tree=True)

    def on_tree_select(self, kind: str) -> None:
        sel = self.trees[kind].selection()
        if sel and sel[0] in self.rows:
            self.select(self.rows[sel[0]], from_tree=True)

    # ------------------------------------------------------------ 地圖
    def place_at(self, x: int, y: int) -> Optional[P.Place]:
        best, bd = None, 12.0 ** 2
        for i, p in self.items.items():
            if self.canvas.itemcget(i, "state") == "hidden":
                continue
            u, v = self.px(p.x, p.y)
            d = (u - x) ** 2 + (v - y) ** 2
            if d < bd:
                best, bd = p, d
        return best

    def info(self, p: P.Place) -> str:
        d = self.dist_text(p)
        extra = tr(f"，離主城 {d} 格", f", {d} tiles from your city") if d else ""
        other = p.name if tr("zh", "en") == "zh" else p.name_zh
        return f"{p.describe()}  {other}{extra}"

    def on_motion(self, e) -> None:
        p = self.place_at(e.x, e.y)
        self.v_hover.set(self.info(p) if p else "")

    def on_click(self, e) -> None:
        p = self.place_at(e.x, e.y)
        if p is not None:
            self.select(p, from_tree=False)

    def select(self, p: P.Place, from_tree: bool) -> None:
        self.selected = p
        u, v = self.px(p.x, p.y)
        self.canvas.coords(self.pick_ring, u - 11, v - 11, u + 11, v + 11)
        self.canvas.itemconfigure(self.pick_ring, state="normal")
        self.canvas.tag_raise(self.pick_ring)
        self.v_pick.set(tr("已選：", "Selected: ") + self.info(p))
        self.ok_btn.configure(state="normal")
        if not from_tree:
            tv = self.trees[p.type]
            self.nb.select(list(self.trees).index(p.type))
            for iid, q in self.rows.items():
                if q == p and tv.exists(iid):
                    tv.selection_set(iid)
                    tv.see(iid)
                    break

    def ok(self) -> None:
        if self.selected is None:
            return
        place = self.selected
        self.win.destroy()
        self.on_done(place)


__all__ = ["MapPicker", "matches", "level_color"]
