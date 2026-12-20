"""攻城牆輔助器（Wall-Attacking Assistant Bot）——Infinity Kingdom 反覆攻擊城牆，背景操控 BlueStacks／雷電模擬器。

  ▶ 開始   自動找主城 → 找目標格（在地圖上選的城市／關口，沒選就找離主城最近的城堡）→ 有空閒的隊伍就出兵；
           城牆破了（第二階段）或保護期就等下一輪
  🗺 選擇目標  開極北之地全圖，城市／關口分開，點一下選要打哪一個
  ● 錄製／▶ 重播腳本  自己在模擬器裡操作一次錄下來，之後反覆照播（12/07）
  ■ 停止   或按 F8（不用切到這個視窗）
設定、記錄都放在程式旁邊：config.json、app_log.txt、debug\\（看不懂的畫面截圖）。
"""
from __future__ import annotations

import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Optional

import i18n
import screen_io
import updater
from i18n import tr

APP_DIR = i18n.app_dir()
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
LOG_PATH = os.path.join(APP_DIR, "app_log.txt")
DEBUG_DIR = os.path.join(APP_DIR, "debug")
VERSION = "1.10.1"
LAYOUT_PX = 264                # 城堡示意圖 8×8 格，每格 33 px
VK_F8 = 0x77


def load_config() -> dict:
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(cfg: dict) -> None:
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)


def parse_xy(text: str):
    parts = [p for p in text.replace("，", ",").replace(" ", ",").split(",") if p]
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return None
    return int(parts[0]), int(parts[1])


def f8_pressed() -> bool:
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.user32.GetAsyncKeyState(VK_F8) & 0x8000)
    except Exception:
        return False


class App:
    def __init__(self, root: tk.Tk, autostart: bool = False) -> None:
        self.root = root
        self.cfg = load_config()
        self.q: "queue.Queue[tuple]" = queue.Queue()
        self.worker: Optional[threading.Thread] = None
        self.stop_event = threading.Event()
        self.widgets = {}

        root.resizable(True, True)
        try:
            root.iconbitmap(os.path.join(getattr(sys, "_MEIPASS", APP_DIR), "icon.ico"))
        except tk.TclError:
            pass

        self.v_serial = tk.StringVar(value=self.cfg.get("serial", "127.0.0.1:5555"))
        self.instances = []
        try:
            import emulators
            self.instances = emulators.instances()       # BlueStacks＋雷電
        except Exception:  # noqa: BLE001 — 清單只是方便選，讀不到就手動填位址
            pass
        self.v_inst = tk.StringVar()
        self.v_adb = tk.StringVar()
        self.v_source = tk.StringVar(value="screen" if self.cfg.get("source") == "screen" else "adb")
        self.v_region = tk.StringVar()
        teams = self.cfg.get("teams", [1, 2, 3, 4])
        self.v_teams = {t: tk.BooleanVar(value=t in teams) for t in (1, 2, 3, 4)}
        tgt = self.cfg.get("target")
        self.v_target = tk.StringVar(value=f"{tgt[0]},{tgt[1]}" if tgt else "")
        self.v_auto = tk.BooleanVar(value=self.cfg.get("auto_target", True))
        self.v_poll = tk.StringVar(value=str(self.cfg.get("wait_poll", 20)))
        self.v_rounds = tk.StringVar(value=str(self.cfg.get("max_rounds", 0)))
        from bot import fmt_amount
        stop_at = int(self.cfg.get("stop_at") or 0)
        self.v_stop_at = tk.StringVar(value=fmt_amount(stop_at) if stop_at else "0")
        self.v_lang = tk.StringVar(value="English" if i18n.LANG == "en" else "中文")
        self.v_state = tk.StringVar()
        self.v_stats = tk.StringVar()
        self.v_place = tk.StringVar()
        mc = self.cfg.get("macro") or {}
        self.v_macro = tk.StringVar(value=mc.get("name", ""))
        self.v_mmode = tk.StringVar(value=mc.get("mode", "recorded"))
        self.v_mspeed = tk.StringVar(value=str(mc.get("speed", 1.0)))
        self.v_minterval = tk.StringVar(value=str(mc.get("interval", 0.4)))
        self.v_mwait = tk.StringVar(value=str(mc.get("round_wait", 0)))
        self.v_mrounds = tk.StringVar(value=str(mc.get("rounds", 0)))
        self.v_mminutes = tk.StringVar(value=str(mc.get("minutes", 0)))
        self.v_minfo = tk.StringVar()
        self.recorder = None
        self.realm = None
        try:
            import places
            self.realm = places.load_realm()
        except (OSError, ValueError, KeyError):
            pass
        self.place = self.realm.find(self.cfg.get("place")) if self.realm else None
        self.auto_found = None                 # 自動模式上次找到的城堡（只顯示用）

        self.build()
        self.retext()
        self.set_busy_ui(False)                # 圈選模式啟動時先把錄製／重播灰掉
        self.root.after(100, self.pump)
        self.root.after(60, self.watch_f8)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        if autostart:
            self.root.after(800, self.start)

    # ------------------------------------------------------------ 版面
    def build(self) -> None:
        pad = {"padx": 8, "pady": 4}
        W = self.widgets
        top = ttk.Frame(self.root)
        top.pack(fill="x", **pad)
        W["lang_lbl"] = ttk.Label(top)
        W["lang_lbl"].pack(side="right")
        lang = ttk.Combobox(top, textvariable=self.v_lang, values=["中文", "English"], width=8, state="readonly")
        lang.pack(side="right", padx=4)
        lang.bind("<<ComboboxSelected>>", lambda e: self.change_lang())
        W["update"] = ttk.Button(top, command=lambda: self.updater.start())
        W["update"].pack(side="right", padx=(0, 8))
        self.updater = updater.UpdateUI(
            self.root,
            updater.Config(repo="bigshop127/wall-attacking-assistant-bot", version=VERSION,
                           program_dir=updater.program_dir(__file__), lang=lambda: i18n.LANG),
            is_busy=lambda: self.worker is not None or self.recorder is not None,
            quit_app=self.on_close, log=self.log, button=W["update"])
        updater.cleanup_old(updater.program_dir(__file__))
        W["title"] = ttk.Label(top, font=("Microsoft JhengHei UI", 13, "bold"))
        W["title"].pack(side="left")

        dev = ttk.LabelFrame(self.root)
        dev.pack(fill="x", **pad)
        W["dev"] = dev
        srow = ttk.Frame(dev)
        srow.pack(fill="x", padx=6, pady=2)
        for key in ("adb", "screen"):
            W["src_" + key] = ttk.Radiobutton(srow, variable=self.v_source, value=key, command=self.change_source)
            W["src_" + key].pack(side="left", padx=(0, 8))
        self.adb_box = ttk.Frame(dev)
        self.screen_box = ttk.Frame(dev)
        dev = self.adb_box
        W["serial_lbl"] = ttk.Label(dev)
        W["serial_lbl"].grid(row=0, column=0, sticky="w", padx=6, pady=4)
        ttk.Entry(dev, textvariable=self.v_serial, width=18).grid(row=0, column=1, sticky="w")
        W["test"] = ttk.Button(dev, command=self.test_connection)
        W["test"].grid(row=0, column=2, padx=6)
        W["inst_lbl"] = ttk.Label(dev)
        W["inst_lbl"].grid(row=1, column=0, sticky="w", padx=6, pady=(0, 4))
        W["inst"] = ttk.Combobox(dev, textvariable=self.v_inst, width=30, state="readonly")
        W["inst"].grid(row=1, column=1, sticky="w", pady=(0, 4))
        W["inst"].bind("<<ComboboxSelected>>", lambda e: self.pick_instance())
        W["adb"] = ttk.Button(dev, command=self.enable_adb)
        W["adb"].grid(row=1, column=2, padx=6, pady=(0, 4))
        ttk.Label(dev, textvariable=self.v_adb, foreground="#666").grid(row=2, column=0, columnspan=3, sticky="w",
                                                                         padx=6, pady=(0, 4))
        sb = self.screen_box
        sr = ttk.Frame(sb)
        sr.pack(fill="x", padx=6, pady=2)
        W["pick_screen"] = ttk.Button(sr, command=self.pick_screen)
        W["pick_screen"].pack(side="left")
        W["test2"] = ttk.Button(sr, command=self.test_connection)
        W["test2"].pack(side="left", padx=6)
        ttk.Label(sb, textvariable=self.v_region, foreground="#666", wraplength=420).pack(anchor="w", padx=6)
        W["screen_hint"] = ttk.Label(sb, foreground="#666", wraplength=420, justify="left")
        W["screen_hint"].pack(anchor="w", padx=6, pady=(0, 4))
        self.apply_source()

        tm = ttk.LabelFrame(self.root)
        tm.pack(fill="x", **pad)
        W["teams"] = tm
        for i, t in enumerate((1, 2, 3, 4)):
            cb = ttk.Checkbutton(tm, variable=self.v_teams[t])
            cb.grid(row=0, column=i, padx=8, pady=4, sticky="w")
            W[f"team{t}"] = cb
        W["teams_hint"] = ttk.Label(tm, foreground="#666")
        W["teams_hint"].grid(row=1, column=0, columnspan=4, sticky="w", padx=6, pady=(0, 4))

        tg = ttk.LabelFrame(self.root)
        tg.pack(fill="x", **pad)
        W["tgt"] = tg
        pf = ttk.Frame(tg)
        pf.grid(row=0, column=0, columnspan=3, sticky="we", padx=6, pady=(4, 2))
        W["place_lbl"] = ttk.Label(pf)
        W["place_lbl"].pack(side="left")
        ttk.Label(pf, textvariable=self.v_place, font=("Microsoft JhengHei UI", 10, "bold")).pack(side="left", padx=4)
        bf = ttk.Frame(tg)
        bf.grid(row=1, column=0, columnspan=3, sticky="w", padx=6, pady=2)
        W["pick"] = ttk.Button(bf, command=self.open_map)
        W["pick"].pack(side="left")
        W["clear"] = ttk.Button(bf, command=self.clear_place)
        W["clear"].pack(side="left", padx=6)
        if self.realm is None:
            W["pick"].configure(state="disabled")
        W["auto"] = ttk.Checkbutton(tg, variable=self.v_auto)
        W["auto"].grid(row=2, column=0, columnspan=3, sticky="w", padx=6, pady=2)
        W["target_lbl"] = ttk.Label(tg)
        W["target_lbl"].grid(row=3, column=0, sticky="w", padx=6, pady=2)
        ttk.Entry(tg, textvariable=self.v_target, width=12).grid(row=3, column=1, sticky="w")
        W["home_lbl"] = ttk.Label(tg, foreground="#666")
        W["home_lbl"].grid(row=3, column=2, sticky="w", padx=8)
        W["poll_lbl"] = ttk.Label(tg)
        W["poll_lbl"].grid(row=4, column=0, sticky="w", padx=6, pady=2)
        ttk.Entry(tg, textvariable=self.v_poll, width=6).grid(row=4, column=1, sticky="w")
        W["rounds_lbl"] = ttk.Label(tg)
        W["rounds_lbl"].grid(row=5, column=0, sticky="w", padx=6, pady=2)
        ttk.Entry(tg, textvariable=self.v_rounds, width=6).grid(row=5, column=1, sticky="w")
        W["stop_at_lbl"] = ttk.Label(tg)
        W["stop_at_lbl"].grid(row=6, column=0, sticky="w", padx=6, pady=(2, 6))
        ttk.Entry(tg, textvariable=self.v_stop_at, width=12).grid(row=6, column=1, sticky="w", pady=(2, 6))
        W["stop_at_hint"] = ttk.Label(tg, foreground="#666")
        W["stop_at_hint"].grid(row=6, column=2, sticky="w", padx=8, pady=(2, 6))

        # 12/07 使用者：城堡示意圖做成收合的，點開才顯示（預設收起；標題那行照樣看得到目前要打哪裡）
        lw = ttk.Frame(self.root)
        lw.pack(fill="x", **pad)
        lhead = ttk.Frame(lw)
        lhead.pack(fill="x")
        W["layout_toggle"] = ttk.Button(lhead, command=self.toggle_layout)
        W["layout_toggle"].pack(side="left")
        self.layout_title = tk.StringVar()
        ttk.Label(lhead, textvariable=self.layout_title, font=("Microsoft JhengHei UI", 10, "bold")).pack(side="left", padx=8)
        lay = ttk.LabelFrame(lw)
        W["layout"] = lay
        self.layout_open = False
        self.canvas = tk.Canvas(lay, width=LAYOUT_PX, height=LAYOUT_PX, bg="#e9efe6", highlightthickness=0)
        self.canvas.pack(side="left", padx=6, pady=4)
        self.canvas.bind("<Button-1>", self.on_layout_click)
        W["layout_hint"] = ttk.Label(lay, foreground="#555", wraplength=300, justify="left")
        W["layout_hint"].pack(side="left", anchor="n", padx=6, pady=6)
        self._bot = None

        self.build_macro(pad)

        run = ttk.Frame(self.root)
        run.pack(fill="x", **pad)
        W["start"] = ttk.Button(run, command=self.start)
        W["start"].pack(side="left")
        W["stop"] = ttk.Button(run, command=self.stop, state="disabled")
        W["stop"].pack(side="left", padx=6)
        W["f8"] = ttk.Label(run, foreground="#a00")
        W["f8"].pack(side="left", padx=6)

        st = ttk.Frame(self.root)
        st.pack(fill="x", **pad)
        ttk.Label(st, textvariable=self.v_state, font=("Microsoft JhengHei UI", 11, "bold")).pack(anchor="w")
        ttk.Label(st, textvariable=self.v_stats).pack(anchor="w")

        lf = ttk.Frame(self.root)
        lf.pack(fill="both", expand=True, **pad)
        self.logbox = tk.Text(lf, height=10, width=70, state="disabled", wrap="word")
        sb = ttk.Scrollbar(lf, command=self.logbox.yview)
        self.logbox.configure(yscrollcommand=sb.set)
        self.logbox.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

    def toggle_layout(self) -> None:
        self.layout_open = not self.layout_open
        if self.layout_open:
            self.widgets["layout"].pack(fill="x", pady=(4, 0))
        else:
            self.widgets["layout"].pack_forget()
        self.retext_layout_toggle()

    def retext_layout_toggle(self) -> None:
        self.widgets["layout_toggle"].configure(
            text=tr("▼ 城堡示意圖（點此收起）", "▼ Castle layout (hide)") if self.layout_open
            else tr("▶ 城堡示意圖（點此展開）", "▶ Castle layout (show)"))

    def build_macro(self, pad) -> None:
        W = self.widgets
        mf = ttk.LabelFrame(self.root)
        mf.pack(fill="x", **pad)
        W["macro"] = mf
        r0 = ttk.Frame(mf)
        r0.grid(row=0, column=0, columnspan=6, sticky="w", padx=6, pady=(4, 2))
        W["rec"] = ttk.Button(r0, command=self.start_record)
        W["rec"].pack(side="left")
        W["rec_stop"] = ttk.Button(r0, command=self.stop_record, state="disabled")
        W["rec_stop"].pack(side="left", padx=6)
        W["macro_lbl"] = ttk.Label(r0)
        W["macro_lbl"].pack(side="left", padx=(10, 2))
        W["macro_box"] = ttk.Combobox(r0, textvariable=self.v_macro, width=16, state="readonly")
        W["macro_box"].pack(side="left")
        W["macro_box"].bind("<<ComboboxSelected>>", lambda e: self.show_macro_info())
        ttk.Label(mf, textvariable=self.v_minfo, foreground="#555").grid(row=1, column=0, columnspan=6, sticky="w", padx=6)
        W["m_rec"] = ttk.Radiobutton(mf, variable=self.v_mmode, value="recorded")
        W["m_rec"].grid(row=2, column=0, sticky="w", padx=6, pady=2)
        ttk.Entry(mf, textvariable=self.v_mspeed, width=5).grid(row=2, column=1, sticky="w")
        W["m_speed_unit"] = ttk.Label(mf)
        W["m_speed_unit"].grid(row=2, column=2, sticky="w")
        W["m_fix"] = ttk.Radiobutton(mf, variable=self.v_mmode, value="fixed")
        W["m_fix"].grid(row=2, column=3, sticky="w", padx=(12, 0))
        ttk.Entry(mf, textvariable=self.v_minterval, width=5).grid(row=2, column=4, sticky="w")
        W["m_int_unit"] = ttk.Label(mf)
        W["m_int_unit"].grid(row=2, column=5, sticky="w")
        W["m_wait"] = ttk.Label(mf)
        W["m_wait"].grid(row=3, column=0, sticky="w", padx=6, pady=2)
        ttk.Entry(mf, textvariable=self.v_mwait, width=5).grid(row=3, column=1, sticky="w")
        W["m_rounds"] = ttk.Label(mf)
        W["m_rounds"].grid(row=4, column=0, sticky="w", padx=6, pady=2)
        ttk.Entry(mf, textvariable=self.v_mrounds, width=5).grid(row=4, column=1, sticky="w")
        W["m_minutes"] = ttk.Label(mf)
        W["m_minutes"].grid(row=4, column=3, sticky="w", padx=(12, 0))
        ttk.Entry(mf, textvariable=self.v_mminutes, width=5).grid(row=4, column=4, sticky="w")
        r5 = ttk.Frame(mf)
        r5.grid(row=5, column=0, columnspan=6, sticky="w", padx=6, pady=(2, 6))
        W["play"] = ttk.Button(r5, command=self.start_play)
        W["play"].pack(side="left")
        W["play_hint"] = ttk.Label(r5, foreground="#666", wraplength=420, justify="left")
        W["play_hint"].pack(side="left", padx=8)
        self.refresh_macros()

    def retext(self) -> None:
        W = self.widgets
        self.root.title(tr("攻城牆輔助器", "Wall-Attacking Assistant") + f"  v{VERSION}")
        W["title"].configure(text=tr("攻城牆輔助器（Infinity Kingdom）", "Wall-Attacking Assistant (Infinity Kingdom)"))
        W["lang_lbl"].configure(text=tr("語言", "Language"))
        W["update"].configure(text=tr("檢查更新", "Check for updates"))
        W["dev"].configure(text=tr("模擬器", "Emulator"))
        W["serial_lbl"].configure(text=tr("ADB 位址", "ADB address"))
        W["test"].configure(text=tr("測試連線", "Test connection"))
        W["test2"].configure(text=tr("測試畫面", "Test capture"))
        W["src_adb"].configure(text=tr("模擬器（ADB，背景）", "Emulator (ADB, background)"))
        W["src_screen"].configure(text=tr("圈選畫面（其他模擬器）", "Select screen area (other emulators)"))
        W["pick_screen"].configure(text=tr("圈選遊戲畫面", "Select game area"))
        W["screen_hint"].configure(text=tr(
            "用滑鼠真的點下去：遊戲視窗不能被蓋住或縮小，執行時滑鼠會被占用，F8 停止。最好是 16:9 橫版、1280×720 以上。"
            "錄製／重播腳本在這個模式用不了（只有自動攻城牆）。",
            "Uses the real mouse: keep the game window uncovered and not minimised; the mouse is busy while running, F8 stops. "
            "Best at 16:9 landscape, 1280×720 or larger. Record/play scripts are not available in this mode (auto wall attack only)."))
        self.v_region.set(screen_io.describe(self.cfg.get("screen_region")))
        W["inst_lbl"].configure(text=tr("選模擬器", "Pick emulator"))
        W["adb"].configure(text=tr("開啟 ADB", "Turn on ADB"))
        W["inst"].configure(values=[i.label for i in self.instances])
        self.v_inst.set(next((i.label for i in self.instances if i.serial == self.v_serial.get().strip()), ""))
        self.refresh_adb_hint()
        W["teams"].configure(text=tr("要派哪幾隊", "Teams to use"))
        for t in (1, 2, 3, 4):
            W[f"team{t}"].configure(text=tr(f"第 {t} 隊", f"Team {t}"))
        W["teams_hint"].configure(text=tr("只派勾選的隊伍，照編號輪流派；輪到的還在行軍就換下一隊。",
                                          "Only ticked teams are sent, taking turns; a team still marching is skipped."))
        W["tgt"].configure(text=tr("目標", "Target"))
        W["place_lbl"].configure(text=tr("要打：", "Attack:"))
        W["pick"].configure(text=tr("🗺 選擇目標…", "🗺 Choose target…"))
        W["clear"].configure(text=tr("清除（改回自動）", "Clear (automatic)"))
        self.show_place()
        W["auto"].configure(text=tr("每次開始都重新找主城、確認目標格", "Re-locate your city and re-check the target tile every time I start"))
        W["target_lbl"].configure(text=tr("目標格座標 X,Y", "Target tile X,Y"))
        W["poll_lbl"].configure(text=tr("等下一輪時每幾秒看一次", "While waiting, check every (seconds)"))
        W["rounds_lbl"].configure(text=tr("打完幾輪就停（0＝不限）", "Stop after N rounds (0 = no limit)"))
        W["stop_at_lbl"].configure(text=tr("耐久度剩多少就停手", "Stop when durability is at or below"))
        W["stop_at_hint"].configure(text=tr("例：2億、5000萬；0＝打到破為止", "e.g. 200M, 1.5B; 0 = until it breaks"))
        W["layout"].configure(text=tr("城堡示意圖", "Castle layout"))
        self.retext_layout_toggle()
        W["layout_hint"].configure(text=tr(
            "中間 4×4 是城堡：外圈 12 格是城牆、中間 4 格是守軍（第二階段）；外面一圈是 12 個領地（主城 2×2）。\n\n"
            "• 點領地＝你的主城在這裡，自動選最近的城牆格\n• 點城牆格＝直接指定打這格\n\n"
            "點過之後會取消「每次開始都重新找」，按開始就直接打，不用再回主城定位。點不到時照近到遠換下一格。",
            "The 4x4 in the middle is the castle: the 12 outer tiles are walls, the 4 inner ones the garrison (stage 2). "
            "Around it are 12 territory slots (2x2 cities).\n\n"
            "• Click a slot = your city is here; the nearest wall tile is chosen\n• Click a wall tile = attack that tile\n\n"
            "After a click, \"re-check every time\" is turned off, so Start attacks straight away without "
            "re-locating your city. If a tile can't be reached, the next nearest is used."))
        self.draw_layout()
        W["macro"].configure(text=tr("錄製／重播腳本", "Record / replay a script"))
        W["rec"].configure(text=tr("● 開始錄製", "● Record"))
        W["rec_stop"].configure(text=tr("■ 停止錄製", "■ Stop recording"))
        W["macro_lbl"].configure(text=tr("腳本：", "Script:"))
        W["m_rec"].configure(text=tr("照錄的節奏，倍速", "Recorded timing, speed ×"))
        W["m_speed_unit"].configure(text=tr("倍", ""))
        W["m_fix"].configure(text=tr("固定間隔", "Fixed interval"))
        W["m_int_unit"].configure(text=tr("秒", "s"))
        W["m_wait"].configure(text=tr("每輪播完後等（秒）", "Wait after each round (s)"))
        W["m_rounds"].configure(text=tr("播幾輪（0＝不限）", "Rounds (0 = no limit)"))
        W["m_minutes"].configure(text=tr("播幾分鐘（0＝不限）", "Minutes (0 = no limit)"))
        W["play"].configure(text=tr("▶ 重播腳本", "▶ Play script"))
        W["play_hint"].configure(text=tr(
            "按「開始錄製」後到模擬器裡操作一輪，再按「停止錄製」。重播只點你錄的位置，不會自己點別的地方："
            "錄的時候是面板／進攻視窗才點的那幾下，會等畫面出現才點（等不到就跳過）；面板上只點紅色攻擊；"
            "有「加速」的小視窗或戰鬥信件開著時，會點到它的那幾下跳過。"
            "每次要按攻擊前讀耐久度，到上面的停手線（或 0）就自動暫停；按停止／F8 也會停。",
            "Press Record, do one round in the emulator, then Stop recording. Playback only taps where you tapped, never "
            "anywhere else: taps made on a panel/attack window wait for it to appear (skipped if it doesn't); on the panel "
            "only the red Attack is tapped; taps that would hit a Speed Up popup or a battle report are skipped. "
            "Durability is read before every Attack and playback pauses at the limit above (or 0); Stop / F8 also stop it."))
        self.show_macro_info()
        W["start"].configure(text=tr("▶ 開始", "▶ Start"))
        W["stop"].configure(text=tr("■ 停止", "■ Stop"))
        W["f8"].configure(text=tr("F8＝緊急停止", "F8 = emergency stop"))
        home = self.cfg.get("home")
        W["home_lbl"].configure(text=tr(f"主城 {home[0]},{home[1]}", f"Your city {home[0]},{home[1]}") if home else "")
        if not self.v_state.get() or self.worker is None:
            self.v_state.set(tr("待命", "Ready"))
        self.show_stats(None)

    def show_place(self) -> None:
        if self.place is not None:
            self.v_place.set(self.place.describe())
        else:
            text = tr("自動：離主城最近的城堡（自己聯盟的城會跳過）",
                      "Automatic: the castle nearest your city (your alliance's castles are skipped)")
            if self.auto_found is not None:
                text += "\n" + tr(f"這次找到：{self.auto_found.describe()}", f"Found: {self.auto_found.describe()}")
            self.v_place.set(text)

    def open_map(self) -> None:
        if self.realm is None or self.worker is not None:
            return
        from map_picker import MapPicker
        home = tuple(self.cfg["home"]) if self.cfg.get("home") else None
        MapPicker(self.root, self.realm, self.place, home, self.set_place)

    def set_place(self, place) -> None:
        import places
        old = self.place
        self.place = place
        self.cfg["place"] = place.to_config()
        tgt = parse_xy(self.v_target.get()) if self.v_target.get().strip() else None
        if place != old and (tgt is None or not places.belongs_to(place, tgt)):
            self.v_target.set("")          # 舊的目標格不是這個地點的：開始時重新找
            self.cfg["target"] = None
        self.persist()
        self.show_place()
        self.log(tr(f"目標改成 {place.describe()}", f"Target set to {place.describe()}"))

    def clear_place(self) -> None:
        if self.worker is not None or self.place is None:
            return
        self.place = None
        self.cfg["place"] = None
        self.v_target.set("")
        self.cfg["target"] = None
        self.persist()
        self.show_place()
        self.log(tr("目標改回自動（離主城最近的城堡）", "Target set back to automatic (the castle nearest your city)"))

    # ------------------------------------------------------------ 城堡示意圖
    def layout_place(self):
        """示意圖要畫哪座城：選的 > 執行中在打的 > 自動找到的 > 目標格所在的城。"""
        if self.place is not None:
            return self.place
        if self._bot is not None and self._bot.place is not None:
            return self._bot.place
        if self.auto_found is not None:
            return self.auto_found
        if self.realm is not None:
            import places
            return places.place_of(self.realm.places, self.current_target())
        return None

    def current_target(self):
        if self._bot is not None and self._bot.s.target:
            return tuple(self._bot.s.target)
        return parse_xy(self.v_target.get()) if self.v_target.get().strip() else None

    def current_layout(self):
        import siege_layout as SL
        place = self.layout_place()
        if place is None or not place.is_city:
            return None, None
        walls = (self.cfg.get("walls") or {}).get(f"{place.x},{place.y}", [])
        return place, SL.layout_for(place, [tuple(w) for w in walls], self.current_target())

    def draw_layout(self) -> None:
        import siege_layout as SL
        c = self.canvas
        c.delete("all")
        place, lay = self.current_layout()
        if lay is None:
            gate = self.layout_place()
            if gate is not None and not gate.is_city:
                self.layout_title.set(tr("目前目標是關口，沒有城堡示意圖", "The target is a checkpoint: no castle layout"))
            else:
                self.layout_title.set(tr("還不知道要打哪座城：先按「選擇目標」，或按開始讓它自動找一次。",
                                         "No castle yet: choose a target on the map, or press Start once to find one."))
            return
        self.layout_title.set(place.describe())
        cell = LAYOUT_PX / SL.GRID
        home = tuple(self.cfg["home"]) if self.cfg.get("home") else None
        if self._bot is not None and self._bot.s.home:
            home = tuple(self._bot.s.home)
        home_slot = lay.slot_of(home)
        target = self.current_target()
        blocked = set(map(tuple, self._bot.blocked)) if self._bot is not None else set()

        def box(xy, w, h, **kw):
            col, row = lay.xy_to_cell(xy)
            return c.create_rectangle(col * cell + 2, row * cell + 2, (col + w) * cell - 2, (row + h) * cell - 2, **kw)

        for s in lay.slots():
            mine = s == home_slot
            top_left = (s[0], s[1] - 1)
            box(top_left, 2, 2, fill="#f3c64b" if mine else "#cfe3c6", outline="#8a6d12" if mine else "#7fa06f",
                width=2 if mine else 1, tags=("slot", f"slot:{s[0]},{s[1]}"))
            col, row = lay.xy_to_cell(top_left)
            cx, cy = (col + 1) * cell, (row + 1) * cell
            if mine:
                c.create_text(cx, cy - 7, text=tr("主城", "You"), font=("Microsoft JhengHei UI", 9, "bold"))
            c.create_text(cx, cy + (7 if mine else 0), text=f"{s[0]},{s[1]}", font=("Consolas", 8), fill="#333")
        for t in lay.tiles():
            wall = lay.is_wall(t)
            is_t = target is not None and tuple(target) == t
            fill = "#1d2733" if is_t else ("#8e9aa8" if wall else "#5b636c")
            box(t, 1, 1, fill=fill, outline="#d33" if t in blocked else "#cfd6dd", width=2 if t in blocked else 1)
            if is_t:
                col, row = lay.xy_to_cell(t)
                c.create_text((col + .5) * cell, (row + .5) * cell, text=tr("打", "▶"), fill="white",
                              font=("Microsoft JhengHei UI", 9, "bold"))
        col, row = lay.xy_to_cell((lay.x0, lay.y0))
        c.create_text((col + 2) * cell, (row + 2) * cell, text=tr("守軍", "garrison"), fill="#e6e6e6",
                      font=("Microsoft JhengHei UI", 8))

    def on_layout_click(self, ev) -> None:
        import siege_layout as SL
        if self.worker is not None:
            return
        place, lay = self.current_layout()
        if lay is None:
            return
        cell = LAYOUT_PX / SL.GRID
        col, row = int(ev.x // cell), int(ev.y // cell)
        if not (0 <= col < SL.GRID and 0 <= row < SL.GRID):
            return
        xy = lay.cell_to_xy(col, row)
        slot = next((s for s in lay.slots() if xy in lay.slot_tiles(s)), None)
        if slot is not None:
            target = lay.nearest_walls(slot)[0]
            self.cfg["home"] = list(slot)
            self.log(tr(f"主城設在 {slot[0]},{slot[1]}，改打最近的城牆格 {target[0]},{target[1]}",
                        f"Your city set to {slot[0]},{slot[1]}; attacking the nearest wall tile {target[0]},{target[1]}"))
        elif lay.is_wall(xy):
            target = xy
            self.log(tr(f"目標格改成 {xy[0]},{xy[1]}", f"Target tile set to {xy[0]},{xy[1]}"))
        else:
            return
        # 記下的城牆格順序照新的主城重排（點不到時換次近的用得到）
        walls = self.cfg.setdefault("walls", {})
        if len(walls.get(f"{place.x},{place.y}", [])) < 12:     # 還沒實際記滿 12 格：先用示意圖的 12 格
            walls[f"{place.x},{place.y}"] = [list(w) for w in lay.walls()]
        self.place = place
        self.cfg["place"] = place.to_config()
        self.v_target.set(f"{target[0]},{target[1]}")
        self.cfg["target"] = list(target)
        self.v_auto.set(False)
        self.cfg["auto_target"] = False
        self.persist()
        self.show_place()
        self.retext_home()
        self.draw_layout()

    def retext_home(self) -> None:
        home = self.cfg.get("home")
        self.widgets["home_lbl"].configure(
            text=tr(f"主城 {home[0]},{home[1]}", f"Your city {home[0]},{home[1]}") if home else "")

    def change_lang(self) -> None:
        lang = "en" if self.v_lang.get() == "English" else "zh"
        i18n.set_lang(lang)
        self.cfg["language"] = lang
        self.persist()
        self.retext()

    # ------------------------------------------------------------ 記錄
    def log(self, msg: str) -> None:
        self.q.put(("log", msg))

    def _append(self, msg: str) -> None:
        line = time.strftime("%H:%M:%S ") + msg
        self.logbox.configure(state="normal")
        self.logbox.insert("end", line + "\n")
        if int(self.logbox.index("end-1c").split(".")[0]) > 2000:
            self.logbox.delete("1.0", "500.0")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d ") + line + "\n")
        except OSError:
            pass

    def show_stats(self, stats) -> None:
        if stats is None:
            self.v_stats.set("")
            return
        dur = "?" if stats.durability is None else f"{stats.durability:,}"
        self.v_stats.set(tr(f"已出兵 {stats.attacks} 次　已打完 {stats.rounds} 輪　城牆耐久度 {dur}",
                            f"Attacks sent {stats.attacks}   Rounds done {stats.rounds}   Wall durability {dur}"))

    def pump(self) -> None:
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self._append(payload)
                elif kind == "stats":
                    self.v_state.set(payload.state)
                    self.show_stats(payload)
                    self.draw_layout()
                elif kind == "macro_stats":
                    self.v_stats.set(payload)
                elif kind == "done":
                    self.finish(payload)
                elif kind == "info":
                    messagebox.showinfo(tr("攻城牆輔助器", "Wall-Attacking Assistant"), payload)
                elif kind == "adb_done":
                    self.refresh_adb_hint()
        except queue.Empty:
            pass
        self.root.after(100, self.pump)

    def watch_f8(self) -> None:
        if self.worker is not None and f8_pressed() and not self.stop_event.is_set():
            self.log(tr("按了 F8，緊急停止", "F8 pressed, emergency stop"))
            self.stop()
        self.root.after(60, self.watch_f8)

    # ------------------------------------------------------------ 設定
    def read_form(self) -> Optional[dict]:
        teams = [t for t in (1, 2, 3, 4) if self.v_teams[t].get()]
        if not teams:
            messagebox.showwarning("", tr("至少要勾一隊。", "Tick at least one team."))
            return None
        target = None
        if self.v_target.get().strip():
            target = parse_xy(self.v_target.get())
            if target is None:
                messagebox.showwarning("", tr("目標格座標請填成「864,119」這樣。", "Type the target tile like \"864,119\"."))
                return None
        if not self.v_auto.get() and target is None and self.place is None:
            messagebox.showwarning("", tr("沒有勾自動找目標，就要填目標格座標。",
                                          "Type a target tile, or tick automatic target finding."))
            return None
        try:
            poll = max(5.0, float(self.v_poll.get()))
            rounds = max(0, int(self.v_rounds.get()))
        except ValueError:
            messagebox.showwarning("", tr("秒數和輪數要填數字。", "Seconds and rounds must be numbers."))
            return None
        from bot import parse_amount
        stop_at = parse_amount(self.v_stop_at.get())
        if stop_at is None:
            messagebox.showwarning("", tr("停手的耐久度請填成「2億」「5000萬」或數字（0＝打到破為止）。",
                                          "Type the stop durability like \"200M\", \"1.5B\" or a plain number (0 = until it breaks)."))
            return None
        self.cfg.update({"serial": self.v_serial.get().strip() or "127.0.0.1:5555", "teams": teams,
                         "target": list(target) if target else None, "auto_target": bool(self.v_auto.get()),
                         "wait_poll": poll, "max_rounds": rounds, "stop_at": stop_at,
                         "place": self.place.to_config() if self.place else None})
        self.persist()
        return self.cfg

    def persist(self) -> None:
        try:
            save_config(self.cfg)
        except OSError as e:
            self._append(tr(f"存設定失敗：{e}", f"Couldn't save settings: {e}"))

    # ------------------------------------------------------------ 執行
    def is_screen(self) -> bool:
        return self.v_source.get() == "screen"

    def apply_source(self) -> None:
        if self.is_screen():
            self.adb_box.pack_forget()
            self.screen_box.pack(fill="x")
        else:
            self.screen_box.pack_forget()
            self.adb_box.pack(fill="x")

    def change_source(self) -> None:
        title = tr("攻城牆輔助器", "Wall-Attacking Assistant")
        if self.worker is not None or self.recorder is not None:
            self.v_source.set("screen" if self.cfg.get("source") == "screen" else "adb")
            return
        self.cfg["source"] = self.v_source.get()
        self.persist()
        self.apply_source()
        self.set_busy_ui(False)
        if self.is_screen() and not screen_io.dpi_is_aware():
            if messagebox.askyesno(title, tr("圈選畫面模式要先重新開啟輔助器才能精準對位（螢幕縮放設定）。現在重開嗎？",
                                             "Screen-area mode needs a restart to line up exactly (display scaling). Restart now?")):
                self.root.destroy()
                screen_io.relaunch()
            else:
                self.log(tr("請手動關掉再重開輔助器，圈選才會準。", "Please close and reopen the app, otherwise the selection will be off."))

    def pick_screen(self) -> None:
        if self.worker is not None or self.recorder is not None:
            return
        if not screen_io.dpi_is_aware():
            messagebox.showinfo(tr("攻城牆輔助器", "Wall-Attacking Assistant"),
                                tr("請先關掉輔助器再重開（切到圈選模式後會自動處理）。", "Please close and reopen the app first."))
            return

        def done(region) -> None:
            self.root.deiconify()
            if region:
                self.cfg["screen_region"] = region
                self.persist()
                self.v_region.set(screen_io.describe(region))
                self.log(tr("已圈選遊戲畫面：", "Game area selected: ") + screen_io.describe(region))
        screen_io.pick_region(self.root, done, self.cfg.get("screen_region"))   # 主視窗由它縮到工作列、框完叫回來

    def make_device(self):
        if self.is_screen():
            return screen_io.ScreenDevice(self.cfg.get("screen_region"))
        from adb_io import AdbDevice
        return AdbDevice(self.cfg.get("serial", "127.0.0.1:5555"))

    # ------------------------------------------------------------ 模擬器（BlueStacks／雷電）
    def pick_instance(self) -> None:
        for i in self.instances:
            if i.label == self.v_inst.get():
                self.v_serial.set(i.serial)
        self.refresh_adb_hint()

    def refresh_adb_hint(self) -> None:
        try:
            import emulators
            self.v_adb.set(emulators.adb_status_text(emulators.selected(self.v_serial.get().strip(), self.instances)))
        except Exception:  # noqa: BLE001
            self.v_adb.set("")

    def enable_adb(self) -> None:
        import emulators
        emu = emulators.selected(self.v_serial.get().strip(), self.instances)
        on = emulators.adb_enabled(emu)
        title = tr("攻城牆輔助器", "Wall-Attacking Assistant")
        if emu is None or on is None:
            messagebox.showinfo(title, emulators.adb_status_text(emu) + "\n\n" + emulators.manual_hint(emu.kind if emu else None))
            return
        if on:
            self.log(tr("這台模擬器的 ADB 已經是開的，直接按「測試連線」即可。", "ADB is already on for this emulator. Just press “Test connection”."))
            return
        if self.worker is not None or self.recorder is not None:
            return
        if emulators.needs_close(emu) and not messagebox.askyesno(title, emulators.close_warning(emu)):
            return
        self.v_serial.set(emu.serial)
        self.v_inst.set(emu.label)

        def job():
            try:
                ok = emulators.enable_adb(emu, log=self.log)
            except Exception as e:  # noqa: BLE001
                self.log(tr(f"開啟 ADB 失敗：{e}", f"Turning on ADB failed: {e}"))
                ok = False
            self.q.put(("adb_done", ok))
        threading.Thread(target=job, daemon=True).start()

    def test_connection(self) -> None:
        if self.read_form() is None:
            return

        def work():
            import vision as V
            from adb_io import AdbError
            try:
                dev = self.make_device()
                img = dev.screenshot()
                c = V.read_top_coords(img)
                w, h = dev.dev_size
                msg = tr(f"連上 {dev.serial}（{w}×{h}）。", f"Connected to {dev.serial} ({w}x{h}).")
                if self.is_screen():
                    msg = tr(f"抓到遊戲畫面（{w}×{h}）。", f"Captured the game area ({w}x{h}).")
                elif w * 9 != h * 16:
                    msg += tr("\n模擬器解析度不是 16:9，請改成 1280×720（雷電：設定 → 進階設定 → 解析度）。",
                              "\nThe emulator isn't 16:9 - set it to 1280x720 (LDPlayer: Settings → Advanced → Resolution).")
                msg += (tr(f"\n目前鏡頭座標 {c[0]},{c[1]}。", f"\nCamera is at {c[0]},{c[1]}.") if c else
                        tr("\n讀不到上方座標：請讓遊戲停在世界地圖上。", "\nCan't read the map coordinates - leave the game on the world map."))
                self.q.put(("info", msg))
            except AdbError as e:
                self.q.put(("info", adb_message(e)))

        threading.Thread(target=work, daemon=True).start()

    def start(self) -> None:
        if self.worker is not None:
            return
        cfg = self.read_form()
        if cfg is None:
            return
        if self.is_screen():
            title = tr("攻城牆輔助器", "Wall-Attacking Assistant")
            if not screen_io.region_ok(self.cfg.get("screen_region")):
                messagebox.showinfo(title, tr("先按「圈選遊戲畫面」框出遊戲的位置。", "Press “Select game area” first."))
                return
            if not screen_io.dpi_is_aware():
                messagebox.showinfo(title, tr("請先關掉輔助器再重開，圈選才準。", "Please close and reopen the app first."))
                return
        from bot import Bot, Settings
        s = Settings(teams=cfg["teams"], home=tuple(cfg["home"]) if cfg.get("home") else None,
                     target=tuple(cfg["target"]) if cfg.get("target") else None, auto_target=cfg["auto_target"],
                     wait_poll=cfg["wait_poll"], max_rounds=cfg["max_rounds"], place=self.place,
                     stop_at=int(cfg.get("stop_at") or 0),
                     walls={k: [tuple(c) for c in v] for k, v in (self.cfg.get("walls") or {}).items()})
        self.stop_event = threading.Event()
        self.set_busy_ui(True)
        self.v_state.set(tr("啟動中…", "Starting…"))
        self.log(tr("開始", "Start"))

        def work():
            from adb_io import AdbError
            from bot import StopBot
            bot = None
            result = ("ok", "")
            try:
                bot = Bot(self.make_device(), s, log=self.log, stop_event=self.stop_event, debug_dir=DEBUG_DIR,
                          on_stats=lambda st: self.q.put(("stats", st)))
                self._bot = bot
                bot.run()
            except StopBot as e:
                result = ("stop", e.reason + (tr(f"\n截圖：{e.shot}", f"\nScreenshot: {e.shot}") if e.shot else ""))
            except AdbError as e:
                result = ("error", adb_message(e))
            except Exception as e:  # 不讓背景執行緒默默死掉
                import traceback
                traceback.print_exc()
                result = ("error", f"{type(e).__name__}: {e}")
            finally:
                if bot is not None:
                    if self.place is None:
                        self.auto_found = bot.place
                    self.cfg["home"] = list(bot.s.home) if bot.s.home else None
                    if bot.s.target:
                        self.cfg["target"] = list(bot.s.target)
                    self.cfg["walls"] = {k: [list(c) for c in v] for k, v in bot.s.walls.items()}
                self.q.put(("done", result))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    # ------------------------------------------------------------ 錄製／重播
    def macro_path(self, name: str) -> str:
        import macro as M
        return os.path.join(M.macros_dir(APP_DIR), name + ".json")

    def refresh_macros(self) -> None:
        import macro as M
        names = M.list_macros(APP_DIR)
        self.widgets["macro_box"].configure(values=names)
        if self.v_macro.get() not in names:
            self.v_macro.set(names[0] if names else "")
        self.show_macro_info()

    def show_macro_info(self) -> None:
        import macro as M
        name = self.v_macro.get()
        if not name:
            self.v_minfo.set(tr("還沒有腳本：按「開始錄製」錄一份。", "No script yet: press Record to make one."))
            return
        try:
            m = M.Macro.load(self.macro_path(name))
        except (OSError, ValueError, KeyError, TypeError):
            self.v_minfo.set(tr("讀不到這份腳本。", "Couldn't read this script."))
            return
        taps = sum(a.kind == "tap" for a in m.actions)
        swipes = len(m.actions) - taps
        waits = sum(a.expect != "any" for a in m.actions)
        info = tr(f"{taps} 下點擊、{swipes} 次滑動，錄的時候一輪 {m.length:.1f} 秒；{waits} 下會先等面板／進攻視窗出現",
                  f"{taps} taps, {swipes} swipes, {m.length:.1f}s per round as recorded; {waits} wait for the panel/attack window")
        if waits == 0:
            info += tr("（舊版錄的沒有記畫面，建議重錄一份）", " (recorded by an older version without screens: re-record it)")
        self.v_minfo.set(info)

    def set_busy_ui(self, busy: bool, recording: bool = False) -> None:
        W = self.widgets
        st = "disabled" if busy else "normal"
        for k in ("start", "play", "rec", "pick", "clear"):
            W[k].configure(state=st)
        if self.realm is None:
            W["pick"].configure(state="disabled")
        if self.is_screen():                         # 巨集靠 adb 低階觸控，圈選模式用不了
            W["rec"].configure(state="disabled")
            W["play"].configure(state="disabled")
        W["rec_stop"].configure(state="normal" if recording else "disabled")
        W["stop"].configure(state="normal" if (busy and not recording) else "disabled")

    def start_record(self) -> None:
        if self.worker is not None or self.recorder is not None:
            return
        if self.read_form() is None:
            return
        import macro as M
        from adb_io import AdbError
        try:
            dev = self.make_device()
            serial = dev._resolve()
            dev_path, mx, my = M.touch_info(dev._path(), serial)
            self.recorder = M.Recorder(dev._path(), serial, dev_path, mx, my, screen=dev)
        except (AdbError, OSError, subprocess.SubprocessError) as e:
            messagebox.showerror(tr("攻城牆輔助器", "Wall-Attacking Assistant"),
                                 adb_message(e) if isinstance(e, AdbError) else str(e))
            return
        self.set_busy_ui(True, recording=True)
        self.v_state.set(tr("錄製中…到模擬器裡操作，做完按「停止錄製」", "Recording… do it in the emulator, then press Stop recording"))
        self.log(tr("開始錄製", "Recording started"))

    def stop_record(self) -> None:
        if self.recorder is None:
            return
        rec, self.recorder = self.recorder, None
        name = time.strftime("%m%d_%H%M%S")
        m = rec.stop(name)
        self.set_busy_ui(False)
        self.v_state.set(tr("待命", "Ready"))
        if not m.actions:
            messagebox.showwarning(tr("攻城牆輔助器", "Wall-Attacking Assistant"),
                                   tr("沒有錄到任何點擊。錄製時要在模擬器視窗裡點。", "Nothing was recorded. Tap inside the emulator while recording."))
            return
        m.save(self.macro_path(name))
        self.v_macro.set(name)
        self.refresh_macros()
        self.save_macro_cfg()
        self.log(tr(f"錄好了：{name}（{len(m.actions)} 下，{m.length:.1f} 秒）",
                    f"Recorded {name} ({len(m.actions)} actions, {m.length:.1f}s)"))

    def read_macro_form(self):
        import macro as M
        try:
            opts = M.PlayOptions(mode=self.v_mmode.get(), speed=float(self.v_mspeed.get()),
                                 interval=float(self.v_minterval.get()), round_wait=float(self.v_mwait.get()),
                                 max_rounds=int(self.v_mrounds.get()), max_minutes=float(self.v_mminutes.get()),
                                 stop_at=int(self.cfg.get("stop_at") or 0))
        except ValueError:
            messagebox.showwarning("", tr("倍速、秒數、輪數、分鐘要填數字。", "Speed, seconds, rounds and minutes must be numbers."))
            return None
        if not (0.1 <= opts.speed <= 5) or opts.interval < 0.05 or opts.round_wait < 0 or opts.max_rounds < 0 or opts.max_minutes < 0:
            messagebox.showwarning("", tr("倍速 0.1～5、間隔至少 0.05 秒，其他不能是負的。",
                                          "Speed 0.1-5, interval at least 0.05s, nothing negative."))
            return None
        return opts

    def save_macro_cfg(self) -> None:
        self.cfg["macro"] = {"name": self.v_macro.get(), "mode": self.v_mmode.get(), "speed": self.v_mspeed.get(),
                             "interval": self.v_minterval.get(), "round_wait": self.v_mwait.get(),
                             "rounds": self.v_mrounds.get(), "minutes": self.v_mminutes.get()}
        self.persist()

    def start_play(self) -> None:
        if self.worker is not None or self.recorder is not None:
            return
        if self.read_form() is None:
            return
        opts = self.read_macro_form()
        if opts is None:
            return
        import macro as M
        name = self.v_macro.get()
        try:
            m = M.Macro.load(self.macro_path(name))
        except (OSError, ValueError, KeyError, TypeError):
            messagebox.showwarning("", tr("先錄一份腳本。", "Record a script first."))
            return
        self.save_macro_cfg()
        self.stop_event = threading.Event()
        self.set_busy_ui(True)
        self.v_state.set(tr("重播中", "Playing"))

        def work():
            from adb_io import AdbError
            result = ("ok", "")
            pipe = None
            try:
                dev = self.make_device()
                serial = dev._resolve()
                dev_path, mx, my, proto_b = M.touch_details(dev._path(), serial)
                # 腳本在別台（例如 BlueStacks 錄、雷電播）錄的：座標照兩台的上限換算
                pipe = M.TouchPipe(dev._path(), serial, dev_path, proto_b=proto_b,
                                   src_max=(m.max_x, m.max_y), dst_max=(mx, my))

                def prog(rounds, taps, dur):
                    d = "?" if dur is None else f"{dur:,}"
                    self.q.put(("macro_stats", tr(f"已播 {rounds} 輪、點了 {taps} 下　耐久度 {d}",
                                                  f"Rounds {rounds}, taps {taps}   durability {d}")))
                M.Player(dev, pipe, m, opts, self.log, self.stop_event, on_progress=prog).run()
            except M.StopPlay as e:
                result = ("stop", e.reason)
            except AdbError as e:
                result = ("error", adb_message(e))
            except Exception as e:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                result = ("error", f"{type(e).__name__}: {e}")
            finally:
                if pipe is not None:
                    pipe.close()
                self.q.put(("done", result))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.v_state.set(tr("停止中…", "Stopping…"))

    def finish(self, result) -> None:
        kind, msg = result
        self.worker = None
        self.persist()
        self._bot = None
        self.retext_home()
        self.draw_layout()
        tgt = self.cfg.get("target")
        if tgt:
            self.v_target.set(f"{tgt[0]},{tgt[1]}")
        self.set_busy_ui(False)
        self.retext()
        if kind == "stop":
            self.log(msg)
            self.v_state.set(msg.splitlines()[0])
            if not self.stop_event.is_set():       # 不是使用者自己按停：跳出來提醒
                messagebox.showwarning(tr("攻城牆輔助器", "Wall-Attacking Assistant"), msg)
        elif kind == "error":
            self.log(msg)
            self.v_state.set(tr("出錯停止", "Stopped on an error"))
            messagebox.showerror(tr("攻城牆輔助器", "Wall-Attacking Assistant"), msg)
        else:
            self.v_state.set(tr("待命", "Ready"))

    def on_close(self) -> None:
        self.stop_event.set()
        if self.recorder is not None:
            try:
                self.recorder.p.kill()
            except OSError:
                pass
        # 執行中直接關視窗：等背景執行緒收尾（它會把主城、目標、記下的城牆格寫回 cfg）再存檔
        if self.worker is not None:
            self.worker.join(timeout=5)
        self.persist()
        self.root.destroy()


def adb_message(e: Exception) -> str:
    text = str(e)
    if text.startswith("screen: "):
        return text[len("screen: "):]
    if text == "adb_missing":
        return tr("找不到 adb.exe。請確認 BlueStacks／雷電有裝好，或安裝 Android Platform-Tools。",
                  "adb.exe not found. Make sure BlueStacks/LDPlayer is installed, or install Android Platform-Tools.")
    if text == "no_emulator":
        return tr("連不到模擬器。請確認模擬器（BlueStacks 或雷電）有開、ADB 已打開（可按「開啟 ADB」）。",
                  "Can't reach the emulator. Make sure the emulator (BlueStacks or LDPlayer) is running and ADB is on (try “Turn on ADB”).")
    return tr(f"adb 出錯：{text}", f"adb error: {text}")


def main() -> None:
    screen_io.hide_launcher_console()                   # 雙擊 app.py 時多出來的黑色主控台
    if load_config().get("source") == "screen":
        screen_io.enable_dpi_awareness()                # 要在建 Tk 之前
    root = tk.Tk()
    App(root, autostart="--autostart" in sys.argv)
    root.mainloop()


if __name__ == "__main__":
    main()
