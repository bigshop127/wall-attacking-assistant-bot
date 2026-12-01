"""介面語言（中文 / English）。程式裡每一句給使用者看的字都寫成 tr("中文", "English")，兩種語言並排、不會漏翻。

語言怎麼決定（先找到的算數）：
  1. 環境變數 WALLBOT_LANG=zh / en
  2. config.json 的 "language"
  3. 打包 exe 時寫進去的預設（_build_lang.py，tools/build_exe.ps1 產生）
  4. 都沒有就中文
介面上也可以直接切換（會存回 config.json）。
"""
from __future__ import annotations

import json
import os
import sys

SUPPORTED = ("zh", "en")


def app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.environ.get("WALLBOT_DATA_DIR") or os.path.dirname(os.path.abspath(__file__))


def detect() -> str:
    env = os.environ.get("WALLBOT_LANG", "").strip().lower()
    if env in SUPPORTED:
        return env
    try:
        with open(os.path.join(app_dir(), "config.json"), "r", encoding="utf-8") as f:
            lang = str(json.load(f).get("language", "")).strip().lower()
        if lang in SUPPORTED:
            return lang
    except (OSError, ValueError, AttributeError):
        pass
    try:
        from _build_lang import LANG as built  # type: ignore
        if built in SUPPORTED:
            return built
    except ImportError:
        pass
    return "zh"


LANG = detect()


def set_lang(lang: str) -> None:
    global LANG
    if lang in SUPPORTED:
        LANG = lang


def tr(zh: str, en: str) -> str:
    return en if LANG == "en" else zh
