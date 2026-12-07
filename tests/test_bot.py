"""主流程測試：用真遊戲截圖拼出一個「假遊戲」，照點擊位置切換畫面，檢查輔助器每一步點對地方。

    python -m unittest discover -s tests
"""
import os
import sys
import threading
import unittest

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import bot as B  # noqa: E402
import places as P  # noqa: E402
import vision as V  # noqa: E402

FIX = os.path.join(HERE, "fixtures")
_cache = {}


def load(name: str) -> np.ndarray:
    if name not in _cache:
        _cache[name] = np.asarray(Image.open(os.path.join(FIX, name + ".webp")).convert("RGB"))
    return _cache[name].copy()


def no_beams(img: np.ndarray) -> np.ndarray:
    """把第二階段的光柱塗掉（map_idle 是 12/01 第二階段截的，當「還在打第一階段」的地圖用）。"""
    img = img.copy()
    for x, top, bot in V.siege_beams(img):
        img[max(0, top - 10):bot + 10, x - 9:x + 10] = (70, 90, 70)
    return img


_digits = {d: np.asarray(Image.open(os.path.join(ROOT, "templates", "top_digits", f"{d}.png")).convert("L")) > 127
           for d in "0123456789"}


def render_coords(img: np.ndarray, xy) -> np.ndarray:
    """把上方座標列的數字換成 xy（用數字樣板畫上去）。"""
    img = img.copy()
    img[19:37, 550:630] = (40, 50, 70)
    img[19:37, 633:712] = (40, 50, 70)
    for start, val in ((556, xy[0]), (640, xy[1])):
        for i, ch in enumerate(str(val)):
            t = _digits[ch]
            h, w = t.shape
            x = start + 12 * i
            img[21:21 + h, x:x + w][t] = (255, 255, 255)
    return img


def near(a, b, tol=6):
    return abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol


CASTLE = {(x, y) for x in range(861, 865) for y in range(118, 122)}
OUTER = {p for p in CASTLE if p[0] in (861, 864) or p[1] in (118, 121)}


class FakeGame:
    """畫面狀態機。phase 決定點城堡外圈格時出哪一種面板：attack / wall_down / protected。"""

    def __init__(self, camera=(864, 119), home=(866, 118), phase="attack"):
        self.camera = camera
        self.home = home
        self.phase = phase
        self.state = "map"
        self.selected = 1
        self.busy = set()
        self.typed = []
        self.field = None
        self.sent = []
        self.forbidden = []          # 不該發生的點擊
        self.taps = []
        self.panel_img = None
        self.in_city = False
        self.cards_work = True       # False＝點卡片沒反應（測退路）
        self.extra = {}              # 其他格子點下去出哪一張面板：{(x, y): 截圖名稱}
        self.jumps = []              # 跳轉過的座標
        self.now = lambda: 0.0       # Harness 會換成假時鐘
        self.dialog_at = 0.0
        self.ready_after = 0.0       # 進攻視窗打開後幾秒內點進攻沒反應（淡入中）
        self.ignore_attack = 0       # 接下來幾次按面板攻擊沒反應
        self.march = 0.5             # 出發後隊伍欄顯示「行軍中」幾秒
        self.busy_until = {}
        self.sidebar_lies = False    # True＝隊伍欄看起來全部空閒（模擬看錯），其實照 busy_until

    def is_busy(self, t):
        return self.busy_until.get(t, -1.0) > self.now()

    def sidebar(self, img):
        """左側隊伍欄照目前哪隊在行軍畫（行軍中的列從 map_marching 抄過來）。"""
        img = img.copy()
        marching = load("map_marching")
        x0, x1 = V.TEAM_STATUS_X
        for t, y in V.TEAM_ROWS.items():
            if self.is_busy(t) and not self.sidebar_lies:
                img[y:y + V.TEAM_ROW_H, x0:x1] = marching[y:y + V.TEAM_ROW_H, x0:x1]
        return img

    # -- 畫面 --
    def screenshot(self):
        if self.state == "map":
            base = load("map_idle") if self.phase == "wall_down" else no_beams(load("map_idle"))
            return self.sidebar(render_coords(base, self.camera))
        if self.state == "input":
            return load("input_box")
        if self.state == "panel":
            return self.panel_img
        if self.state == "other":
            return render_coords(load("other_city"), self.camera)
        if self.state == "city":
            return load("city_view")
        if self.state == "dialog" and self.now() - self.dialog_at < self.ready_after:
            return self.sidebar(render_coords(no_beams(load("map_idle")), self.camera))   # 視窗還在淡入（還看不出來）
        if self.state == "popup":
            return load("popup_recall_speedup_1207")
        if self.state == "mail":
            return load("mail_battle_report_1207")
        if self.state == "dialog":
            img = load("dialog_team1")
            col = img[52:142, 224:236].copy()           # 第 1 隊卡片的亮白右框
            plain = img[197:287, 224:236].copy()        # 第 2 隊（沒選）的右框
            swords = load("dialog_all_busy_1207")       # 行軍中的卡片右上有紅色交叉劍
            for t, top in V.DIALOG_CARD_TOPS.items():
                img[top + 30:top + 120, 224:236] = col if t == self.selected else plain
                if self.is_busy(t):
                    img[top:top + 40, 190:224] = swords[top:top + 40, 190:224]
            return img
        raise AssertionError(self.state)

    def _panel_for(self):
        if self.phase == "attack":
            return load("panel_en_red_left")
        if self.phase == "wall_down":
            return load("panel_en_wall_down_left")
        if self.phase == "own":
            return load("panel_en_own")
        return load("panel_en_protected")

    # -- 動作 --
    def tap(self, x, y):
        p = (x, y)
        self.taps.append(p)
        if self.state == "map":
            if near(p, B.X_FIELD) or near(p, B.Y_FIELD):
                self.field = "x" if near(p, B.X_FIELD) else "y"
                self.state = "input"
            elif near(p, B.JUMP_PIN):
                if len(self.typed) >= 2:
                    self.camera = (self.typed[-2], self.typed[-1])
                    self.jumps.append(self.camera)
            elif near(p, B.HOME_BUTTON):
                if self.camera == self.home:
                    self.state = "city"
                else:
                    self.camera = self.home
            elif near(p, B.TILE_TAP):
                if self.camera in self.extra:
                    self.panel_img = load(self.extra[self.camera])
                    self.state = "panel"
                elif self.camera in OUTER:
                    self.panel_img = self._panel_for()
                    self.state = "panel"
                elif self.camera in CASTLE:
                    pass                     # 內圈格：這個假遊戲不開面板
                else:
                    self.state = "other"     # 別人主城（有紅色 Attack，絕對不能按）
        elif self.state == "input":
            if near(p, B.INPUT_OK, 30):
                self.state = "map"
        elif self.state == "city":
            if near(p, B.HOME_BUTTON):
                self.state = "map"
        elif self.state == "other":
            if near(p, (990, 294), 70):                      # 別人主城面板上的紅色 Attack
                self.forbidden.append(("other_city_attack", p))
            self.state = "map"
        elif self.state == "panel":
            panel = V.find_castle_panel(self.panel_img)
            if panel.button_xy is not None and near(p, panel.button_xy, 40):
                if panel.button != "red" or panel.wall_down:
                    self.forbidden.append(("pressed_" + self.phase, p))
                if self.ignore_attack > 0:
                    self.ignore_attack -= 1
                    return
                self.state = "dialog"
                self.dialog_at = self.now()
                # 遊戲預選編號最小的空閒隊伍；都在忙就跳出第 1 隊的「行軍中／撤軍中」小視窗（上面有加速）
                self.selected = next((t for t in (1, 2, 3, 4) if not self.is_busy(t)), 1)
                if all(self.is_busy(t) for t in (1, 2, 3, 4)):
                    self.state = "popup"
            else:
                self.state = "map"
        elif self.state == "mail":
            if near(p, V.MAIL_CLOSE, 20):
                self.state = "map"
        elif self.state == "popup":
            if 290 <= x <= 770 and 55 <= y <= 315:
                if 330 <= x <= 720 and 225 <= y <= 300:
                    self.forbidden.append(("speedup_or_recall", p))   # 加速／立即召回
                return
            if x > 240:
                self.state = "map"
        elif self.state == "dialog":
            for t, c in V.DIALOG_CARD_CENTERS.items():
                if near(p, c, 40):
                    if self.is_busy(t):
                        self.selected = t
                        self.state = "popup"     # 點行軍中的卡片也會跳小視窗
                    elif self.cards_work:
                        self.selected = t
                    return
            if near(p, (622, 252), 40):
                if self.now() - self.dialog_at < self.ready_after:
                    return                   # 視窗還在淡入，點了沒反應
                if self.is_busy(self.selected):
                    self.state = "popup"
                    return
                self.sent.append(self.selected)
                self.busy_until[self.selected] = self.now() + self.march
                self.state = "map"
            else:
                self.state = "map"

    def keys(self, *codes):
        pass

    def text(self, s):
        if self.field == "x":
            self.typed = [int(s)]
        else:
            self.typed = self.typed[:1] + [int(s)]


class Harness:
    def __init__(self, game, settings, stop_after_waits=1, max_sleeps=4000):
        self.game = game
        self.stop = threading.Event()
        self.logs = []
        self.waits = 0
        self.sleeps = 0
        self.t = 0.0
        self.stop_after_waits = stop_after_waits
        self.max_sleeps = max_sleeps
        self.bot = B.Bot(game, settings, log=self.logs.append, stop_event=self.stop, sleep=self.sleep, now=self.now)
        game.now = self.now

    def now(self):
        return self.t

    def sleep(self, sec):
        self.t += sec
        self.sleeps += 1
        if sec >= 5:                       # 等下一輪的那種長等待
            self.waits += 1
            if self.waits >= self.stop_after_waits:
                self.stop.set()
        if self.sleeps > self.max_sleeps:
            raise AssertionError("bot looped too long")

    def run(self):
        try:
            self.bot.run()
        except B.StopBot as e:
            return e
        return None


class AttackFlow(unittest.TestCase):
    def test_sends_attacks_then_stops_when_wall_down(self):
        game = FakeGame()
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False))
        orig = game.tap

        def tap(x, y):
            orig(x, y)
            if len(game.sent) >= 3 and game.phase == "attack":
                game.phase = "wall_down"
        game.tap = tap
        h.run()
        self.assertEqual(len(game.sent), 3)
        self.assertEqual(game.forbidden, [])
        self.assertEqual(h.bot.stats.rounds, 1)
        self.assertTrue(any("城牆已破" in m or "wall is down" in m for m in h.logs))

    def test_protection_waits_without_pressing(self):
        game = FakeGame(phase="protected")
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False), stop_after_waits=3)
        h.run()
        self.assertEqual(game.sent, [])
        self.assertEqual(game.forbidden, [])
        self.assertGreaterEqual(h.waits, 3)

    def test_round_resumes_after_protection(self):
        game = FakeGame(phase="protected")
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False), stop_after_waits=99)
        orig = h.sleep

        def sleep(sec):
            orig(sec)
            if h.waits == 2:
                game.phase = "attack"
            if len(game.sent) >= 2:
                h.stop.set()
        h.bot._sleep = sleep
        h.run()
        self.assertGreaterEqual(len(game.sent), 2)
        self.assertEqual(game.forbidden, [])

    def test_only_selected_team_is_sent(self):
        game = FakeGame()
        h = Harness(game, B.Settings(teams=[3], target=(864, 119), auto_target=False))
        orig = game.tap

        def tap(x, y):
            orig(x, y)
            if len(game.sent) >= 2:
                h.stop.set()
        game.tap = tap
        h.run()
        self.assertEqual(game.sent, [3, 3])

    def test_four_teams_rotate(self):
        """遊戲每次預選第 1 隊，輔助器要照 1→2→3→4→1 輪流換隊。"""
        game = FakeGame()
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False))
        orig = game.tap

        def tap(x, y):
            orig(x, y)
            if len(game.sent) >= 6:
                h.stop.set()
        game.tap = tap
        h.run()
        self.assertEqual(game.sent, [1, 2, 3, 4, 1, 2])

    def test_rotation_with_two_teams(self):
        game = FakeGame()
        h = Harness(game, B.Settings(teams=[2, 4], target=(864, 119), auto_target=False))
        orig = game.tap

        def tap(x, y):
            orig(x, y)
            if len(game.sent) >= 4:
                h.stop.set()
        game.tap = tap
        h.run()
        self.assertEqual(game.sent, [2, 4, 2, 4])

    def _run_until(self, game, h, n):
        orig = game.tap

        def tap(x, y):
            orig(x, y)
            if len(game.sent) >= n:
                h.stop.set()
        game.tap = tap
        shots = []
        orig_shot = game.screenshot

        def shot():
            shots.append(len(game.sent))
            return orig_shot()
        game.screenshot = shot
        h.run()
        return shots

    def test_sidebar_misread_never_touches_speedup(self):
        """12/07：隊伍欄看起來空閒、其實四隊都在行軍 → 按攻擊跳出「撤軍中＋加速」小視窗：只點外面關掉，絕不點加速。"""
        game = FakeGame()
        game.sidebar_lies = True
        game.busy_until = {t: 1e9 for t in (1, 2, 3, 4)}
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False))
        for _ in range(6):
            r = h.bot.attack_once()
            self.assertIn(r, ("busy", "retry", "settle"))
        self.assertEqual(game.sent, [])
        self.assertEqual(game.forbidden, [])
        self.assertIn(B.CLOSE_DIALOG, game.taps)

    def test_popup_on_screen_is_closed_from_outside(self):
        """畫面上已經是「撤軍中＋加速」小視窗（例如上一張留下來的）：點右邊地圖關掉，不碰視窗裡的按鈕。"""
        game = FakeGame()
        game.state = "popup"
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False))
        img, coords = h.bot.ensure_map()
        self.assertEqual(coords, (864, 119))
        self.assertEqual(game.taps, [B.CLOSE_DIALOG])
        self.assertEqual(game.forbidden, [])

    def test_mail_window_closed_with_x(self):
        """戰鬥信件開著：按右上角 X 關掉，回到地圖繼續（不停下來）。"""
        game = FakeGame()
        game.state = "mail"
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False))
        img, coords = h.bot.ensure_map()
        self.assertEqual(coords, (864, 119))
        self.assertEqual(game.taps, [V.MAIL_CLOSE])

    def test_stale_fading_frame_is_not_trusted(self):
        """出兵後介面淡入那張（隊伍欄只看得到一兩個字）不拿來判斷、也不在這時點格子：再截一張。"""
        game = FakeGame()
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False))
        h.bot._last_img = render_coords(load("map_fading_1207"), (864, 119))
        self.assertEqual(h.bot.attack_once(), "settle")
        self.assertNotIn(B.TILE_TAP, game.taps)

    def test_returning_team_not_sent_until_back(self):
        """隊伍欄有倒數（行軍中）就不派；回來（待命中）立刻派，沒有點到加速。"""
        game = FakeGame()
        game.busy_until = {1: 3.0, 2: 1e9, 3: 1e9, 4: 1e9}
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False))
        self.assertEqual(h.bot.attack_once(), "busy")
        self.assertNotIn(B.TILE_TAP, game.taps)
        h.t = 3.5
        self.assertEqual(h.bot.attack_once(), "sent")
        self.assertEqual(game.sent, [1])
        self.assertEqual(game.forbidden, [])

    def test_parse_amount(self):
        self.assertEqual(B.parse_amount("2億"), 200_000_000)
        self.assertEqual(B.parse_amount("2.5億"), 250_000_000)
        self.assertEqual(B.parse_amount("5000萬"), 50_000_000)
        self.assertEqual(B.parse_amount("1,200,000,000"), 1_200_000_000)
        self.assertEqual(B.parse_amount("300M"), 300_000_000)
        self.assertEqual(B.parse_amount("1.5b"), 1_500_000_000)
        self.assertEqual(B.parse_amount(""), 0)
        self.assertEqual(B.parse_amount("0"), 0)
        self.assertIsNone(B.parse_amount("abc"))
        self.assertIsNone(B.parse_amount("-1"))

    def test_stop_at_stops_before_attacking(self):
        """耐久度（13 億）已經在停手線（14 億）以下：連讀兩次確認後停，一次都不出兵。"""
        game = FakeGame()
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False, stop_at=B.parse_amount("14億")))
        e = h.run()
        self.assertEqual(game.sent, [])
        self.assertEqual(game.forbidden, [])
        self.assertIsNotNone(e)
        self.assertTrue("停手" in e.reason or "Stopping" in e.reason)

    def test_stop_at_above_durability_keeps_attacking(self):
        game = FakeGame()
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False, stop_at=B.parse_amount("13億")))
        orig = game.tap

        def tap(x, y):
            orig(x, y)
            if len(game.sent) >= 3:
                h.stop.set()
        game.tap = tap
        h.run()
        self.assertEqual(len(game.sent), 3)

    def test_stop_at_ignores_single_misread(self):
        """OCR 偶爾少讀一位數（13 億讀成 1379 萬）：只讀到一次低於停手線不停。"""
        game = FakeGame()
        panels = ["panel_en_13m"]
        game._panel_for = lambda: load(panels.pop(0)) if panels else load("panel_en_red_left")
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False, stop_at=B.parse_amount("1億")))
        orig = game.tap

        def tap(x, y):
            orig(x, y)
            if len(game.sent) >= 2:
                h.stop.set()
        game.tap = tap
        e = h.run()
        self.assertEqual(len(game.sent), 2)
        self.assertFalse(e is not None and "停手（" in e.reason)

    def test_card_tap_ignored_falls_back_to_preset(self):
        """點卡片換不過去：照遊戲預選的隊出兵，不卡住。"""
        game = FakeGame()
        game.cards_work = False
        game.march = 0.0             # 隊伍馬上回來：遊戲每次都預選第 1 隊
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False))
        orig = game.tap

        def tap(x, y):
            orig(x, y)
            if len(game.sent) >= 3:
                h.stop.set()
        game.tap = tap
        h.run()
        self.assertEqual(game.sent, [1, 1, 1])
        self.assertTrue(any("改派" in m or "sending team" in m for m in h.logs))

    def test_jumps_when_camera_elsewhere(self):
        game = FakeGame(camera=(735, 260))
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False))
        orig = game.tap

        def tap(x, y):
            orig(x, y)
            if game.sent:
                h.stop.set()
        game.tap = tap
        h.run()
        self.assertEqual(game.camera, (864, 119))
        self.assertEqual(len(game.sent), 1)


class Targeting(unittest.TestCase):
    def test_finds_nearest_outer_tile_without_pressing_others(self):
        game = FakeGame(camera=(735, 260), home=(866, 118))
        h = Harness(game, B.Settings())
        h.stop_after_waits = 99
        h.bot.prepare()
        self.assertEqual(h.bot.s.home, (866, 118))
        self.assertEqual(h.bot.s.target, (864, 118))
        self.assertEqual(game.forbidden, [])
        self.assertEqual(game.sent, [])

    def test_home_when_camera_already_home(self):
        """鏡頭本來就在主城：按主城鈕會進城，要再按一次回世界地圖。"""
        game = FakeGame(camera=(866, 118), home=(866, 118))
        h = Harness(game, B.Settings())
        self.assertEqual(h.bot.detect_home(), (866, 118))

    def test_candidates_order(self):
        b = B.Bot(FakeGame(), B.Settings(probe_radius=2))
        c = b.candidates((10, 10))
        self.assertEqual(len(c), 24)
        self.assertEqual(c[:2], [(9, 10), (11, 10)])
        self.assertNotIn((10, 10), c)


SVOL = P.Place("Svol", "斯維爾", P.CITY, 15, 861, 120)
OWN = P.Place("Ourtown", "自己城", P.CITY, 15, 867, 122)      # 牆在 X 867–870、Y 119–123，比斯維爾離主城近
GATE = P.Place("Neti Gate", "涅蒂門", P.GATE, 16, 809, 85)


def realm(*places):
    return P.Realm("Test", "測試", list(places), None, (0, 0), None)


def own_tiles():
    return {(x, y): "panel_en_own" for x in range(867, 871) for y in range(119, 124)}


class MapTargets(unittest.TestCase):
    def harness(self, game, settings, places):
        h = Harness(game, settings)
        h.stop_after_waits = 99
        h.bot._realm = realm(*places)
        return h

    def test_auto_skips_own_alliance_castle(self):
        """最近的城是自己聯盟的（駐守／捐獻）：跳過、改打下一座最近的。"""
        game = FakeGame(camera=(735, 260), home=(866, 118))
        game.extra = own_tiles()
        h = self.harness(game, B.Settings(), [OWN, SVOL])
        h.bot.prepare()
        self.assertEqual(h.bot.s.target, (864, 118))
        self.assertEqual(h.bot.place, SVOL)
        self.assertEqual(game.forbidden, [])
        self.assertTrue(any("自己城" in m or "Ourtown" in m for m in h.logs))
        self.assertTrue(any("斯維爾" in m or "Svol" in m for m in h.logs if "開始攻打" in m or "Attacking" in m))

    def test_auto_finds_castle_beyond_old_radius(self):
        """主城離城牆 5 格以上（舊版 ±4 格找不到）：用地圖資料直接算。"""
        game = FakeGame(camera=(735, 260), home=(870, 119))
        h = self.harness(game, B.Settings(), [SVOL])
        h.bot.prepare()
        self.assertEqual(h.bot.s.target, (864, 119))
        self.assertLessEqual(len(game.jumps), 6)

    def test_late_panel_does_not_block_jump(self):
        """面板在 probe 放棄之後才出來、擋住座標欄（12/03 第 1 台）：關掉面板再點一次，不要停。"""
        game = FakeGame(camera=(864, 119))
        game.state, game.panel_img = "panel", load("panel_en_red_left")
        orig = game.tap

        def tap(x, y):
            if game.state == "panel" and (near((x, y), B.X_FIELD) or near((x, y), B.Y_FIELD)):
                game.taps.append((x, y))     # 真遊戲：點座標欄沒反應，面板還開著
                return
            orig(x, y)
        game.tap = tap
        h = Harness(game, B.Settings())
        h.bot.jump((870, 120))
        self.assertEqual(game.camera, (870, 120))
        self.assertEqual(game.forbidden, [])

    def test_tile_tap_blocked_by_own_troop_retaps(self):
        """點目標格剛好點到自己走過去的隊伍、面板沒開：再點一次就好，不要重新跳座標。"""
        game = FakeGame(camera=(864, 119))
        orig = game.tap
        blocked = {"n": 0}

        def tap(x, y):
            if game.state == "map" and near((x, y), B.TILE_TAP) and blocked["n"] < 1:
                blocked["n"] += 1
                game.taps.append((x, y))
                return
            orig(x, y)
        game.tap = tap
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False))
        h.bot._next_idx = 0
        self.assertEqual(h.bot.attack_once(), "sent")
        self.assertEqual(game.jumps, [])

    def test_blocked_target_switches_to_next_nearest_wall(self):
        """目標格點不到（面板一直開不了）：換這座城離主城次近、記住的城牆格，繼續打。"""
        game = FakeGame(camera=(864, 119), home=(866, 118))
        orig = game.tap

        def tap(x, y):
            if game.state == "map" and game.camera == (864, 119) and near((x, y), B.TILE_TAP):
                game.taps.append((x, y))     # 這一格被擋住：點了沒反應
                return
            orig(x, y)
        game.tap = tap
        s = B.Settings(target=(864, 119), home=(866, 118), auto_target=False, place=SVOL,
                       walls={"861,120": sorted(OUTER)})
        h = self.harness(game, s, [SVOL])
        results = [h.bot.attack_once() for _ in range(4)]
        self.assertIn("sent", results)
        self.assertEqual(h.bot.s.target, (864, 118))
        self.assertIn((864, 119), h.bot.blocked)
        self.assertEqual(game.forbidden, [])
        self.assertTrue(any("改打 864,118" in m or "switching to 864,118" in m for m in h.logs))

    def test_fixed_target_skips_relocating(self):
        """在示意圖上設好（沒勾每次重新找、目標格屬於選的城）：開始時不回主城、不重新找，直接打。"""
        s = B.Settings(target=(864, 119), home=(866, 118), auto_target=False, place=SVOL)
        h = self.harness(FakeGame(), s, [SVOL])
        h.bot.detect_home = lambda: self.fail("不該回主城定位")
        h.bot.find_target = lambda home: self.fail("不該重新找目標")
        h.bot.prepare()
        self.assertEqual(h.bot.s.target, (864, 119))
        self.assertEqual(h.bot.place, SVOL)

    def test_target_of_other_place_still_relocates(self):
        """目標格不是選的這座城的（換了城）：還是要重新找。"""
        s = B.Settings(target=(100, 100), home=(866, 118), auto_target=False, place=SVOL)
        h = self.harness(FakeGame(), s, [SVOL])
        called = []
        h.bot.detect_home = lambda: called.append("home") or (866, 118)
        h.bot.find_target = lambda home: called.append("find") or (864, 119)
        h.bot.prepare()
        self.assertEqual(called, ["find"])        # 12/07：選好地點就不回主城定位，用記住的主城排順序

    def test_beams_stop_attacks_without_opening_panel(self):
        """城堡裡冒出光柱（12/04 使用者指定）：一看到就停手等下一輪，不再點面板、不再出兵。"""
        game = FakeGame()
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False))
        game.phase = "wall_down"
        self.assertEqual(h.bot.attack_once(), "wall_down")
        self.assertEqual(game.sent, [])
        self.assertNotIn(B.TILE_TAP, game.taps)
        self.assertTrue(any("光柱" in m or "beams" in m for m in h.logs))

    def test_known_walls_are_tried_first_and_only(self):
        h = self.harness(FakeGame(), B.Settings(walls={"861,120": sorted(OUTER)}), [SVOL])
        c = h.bot.ordered_candidates(SVOL, (866, 118))
        self.assertEqual(set(c), OUTER)
        self.assertEqual(c[0], (864, 118))

    def test_survey_records_twelve_walls(self):
        """等下一輪的空檔把外圈 12 格都點一遍記起來（內圈、城外的格子不算）。"""
        game = FakeGame(camera=(864, 119), home=(866, 118), phase="wall_down")
        h = self.harness(game, B.Settings(home=(866, 118), target=(864, 119)), [SVOL])
        h.bot.survey_walls(SVOL)
        self.assertEqual(set(h.bot.known_walls(SVOL)), OUTER)
        self.assertEqual(game.sent, [])
        self.assertEqual(game.forbidden, [])

    def test_selected_place_only_probes_its_tiles(self):
        game = FakeGame(camera=(735, 260), home=(866, 118))
        game.extra = own_tiles()
        h = self.harness(game, B.Settings(place=SVOL), [OWN, SVOL])
        h.bot.prepare()
        self.assertEqual(h.bot.s.target, (864, 118))
        cands = set(P.wall_candidates(SVOL))
        self.assertTrue(all(j in cands for j in game.jumps), game.jumps)
        self.assertEqual(game.forbidden, [])

    def test_selected_place_replaces_old_target(self):
        """設定裡的舊目標不屬於選的地點：重新找。"""
        game = FakeGame(camera=(735, 260), home=(866, 118))
        game.extra = own_tiles()
        h = self.harness(game, B.Settings(place=SVOL, home=(866, 118), target=(867, 119)), [OWN, SVOL])
        h.bot.prepare()
        self.assertEqual(h.bot.s.target, (864, 118))

    def test_selected_own_castle_stops(self):
        import tempfile
        game = FakeGame(camera=(735, 260), home=(866, 118))
        game.extra = own_tiles()
        h = self.harness(game, B.Settings(place=OWN), [OWN, SVOL])
        h.bot.debug_dir = tempfile.mkdtemp()
        e = h.run()
        self.assertIsNotNone(e)
        self.assertTrue("聯盟" in e.reason or "alliance" in e.reason)
        self.assertEqual(game.forbidden, [])
        self.assertEqual(game.sent, [])

    def test_closed_checkpoint_stops_with_screenshot(self):
        """關口面板沒有攻擊按鈕（只有指定陣營可攻打）：停下來存截圖，什麼都不按。"""
        import tempfile
        game = FakeGame(camera=(735, 260), home=(820, 90))
        game.extra = {(809, 85): "gate_zh_closed_1600"}
        h = self.harness(game, B.Settings(place=GATE), [GATE, SVOL])
        h.bot.debug_dir = tempfile.mkdtemp()
        e = h.run()
        self.assertIsNotNone(e)
        self.assertTrue("不能攻打" in e.reason or "can't be attacked" in e.reason)
        self.assertTrue(e.shot and os.path.exists(e.shot))
        self.assertEqual(game.jumps[0], (809, 85))      # 關口先試錨點
        self.assertEqual(game.sent, [])

    def test_target_turns_own_mid_run_stops(self):
        """打到一半城變成自己聯盟的（駐守／捐獻）：停下來，不按黃鈕。"""
        game = FakeGame(phase="own")
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False))
        h.bot._realm = realm(SVOL)
        e = h.run()
        self.assertIsNotNone(e)
        self.assertTrue("聯盟" in e.reason or "alliance" in e.reason)
        self.assertEqual(game.forbidden, [])


class UnknownScreen(unittest.TestCase):
    def test_stops_with_screenshot_on_unknown(self):
        class Black(FakeGame):
            def screenshot(self):
                return np.zeros((720, 1280, 3), np.uint8)
        import tempfile
        d = tempfile.mkdtemp()
        game = Black()
        h = Harness(game, B.Settings(target=(864, 119), auto_target=False))
        h.bot.debug_dir = d
        e = h.run()
        self.assertIsNotNone(e)
        self.assertTrue(e.shot and os.path.exists(e.shot))
        self.assertEqual(game.sent, [])


if __name__ == "__main__":
    unittest.main()
