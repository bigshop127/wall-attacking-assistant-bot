"""看畫面的測試：tests/fixtures 是 2026-12-01 真遊戲的截圖（無損 WebP，聊天框塗黑）。

    python -m unittest discover -s tests
"""
import os
import sys
import unittest

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import vision as V  # noqa: E402

FIX = os.path.join(HERE, "fixtures")


def load(name: str) -> np.ndarray:
    return np.asarray(Image.open(os.path.join(FIX, name + ".webp")).convert("RGB"))


class TopCoords(unittest.TestCase):
    def test_reads_coordinates(self):
        cases = {"map_far": (735, 260), "map_idle": (864, 119), "map_marching": (864, 119),
                 "map_after_jump": (864, 118), "other_city": (868, 121), "own_city": (866, 118),
                 "panel_en_wall_down": (864, 118), "inner_tile_zh": (862, 120), "panel_zh_protected": (861, 119)}
        for name, want in cases.items():
            with self.subTest(name=name):
                self.assertEqual(V.read_top_coords(load(name)), want)

    def test_none_when_covered(self):
        for name in ("city_view", "dialog_team1", "input_box"):
            with self.subTest(name=name):
                self.assertIsNone(V.read_top_coords(load(name)))

    def test_wrong_size(self):
        self.assertIsNone(V.read_top_coords(np.zeros((360, 640, 3), np.uint8)))

    def test_emulator_1600x900(self):
        """模擬器 1600×900 縮成 1280×720 後字比較小：舊版把 8 讀成 3、6 讀成 5、9 讀成 3。"""
        import json
        strip = np.asarray(Image.open(os.path.join(FIX, "top_coords_1600x900.webp")).convert("RGB"))
        with open(os.path.join(FIX, "top_coords_1600x900.json")) as f:
            want = [tuple(v) for v in json.load(f)]
        self.assertEqual(strip.shape[0], 44 * len(want))
        for i, xy in enumerate(want):
            img = np.zeros((720, 1280, 3), np.uint8)
            img[0:44, 530:730] = strip[44 * i:44 * (i + 1)]
            with self.subTest(xy=xy):
                self.assertEqual(V.read_top_coords(img), xy)

    def test_emulator_1280_bright_background(self):
        """背景亮時「3」多一欄雜點（9 px 寬），舊版縮放比對把 238 讀成 288（12/03 第 1 台）。"""
        import json
        strip = np.asarray(Image.open(os.path.join(FIX, "top_coords_1280_bright.webp")).convert("RGB"))
        with open(os.path.join(FIX, "top_coords_1280_bright.json")) as f:
            want = [tuple(v) for v in json.load(f)]
        for i, xy in enumerate(want):
            img = np.zeros((720, 1280, 3), np.uint8)
            img[0:44, 530:730] = strip[44 * i:44 * (i + 1)]
            with self.subTest(xy=xy):
                self.assertEqual(V.read_top_coords(img), xy)


class CastlePanel(unittest.TestCase):
    def test_attack_panel(self):
        p = V.find_castle_panel(load("panel_en_red_left"))
        self.assertIsNotNone(p)
        self.assertEqual((p.lang, p.button, p.side, p.durability), ("en", "red", "left", 1304617303))
        self.assertTrue(p.attackable)
        self.assertFalse(p.wall_down)
        x, y = p.button_xy
        self.assertTrue(400 < x < 500 and 550 < y < 610)

    def test_durability_13m(self):
        p = V.find_castle_panel(load("panel_en_13m"))
        self.assertEqual(p.durability, 13792108)

    def test_durability_eights_and_zeros(self):
        """v1.0.0 二值比對會把 8 讀成 3／0；灰階樣板要讀對。"""
        p = V.find_castle_panel(load("panel_en_834m"))
        self.assertEqual((p.durability, p.digits), (834090988, 9))

    def test_wall_down(self):
        for name, side in (("panel_en_wall_down", "right"), ("panel_en_wall_down_left", "left")):
            with self.subTest(name=name):
                p = V.find_castle_panel(load(name))
                self.assertEqual((p.durability, p.digits, p.button, p.side), (0, 1, "red", side))
                self.assertTrue(p.wall_down)
                self.assertFalse(p.attackable)

    def test_protection(self):
        for name, lang in (("panel_zh_protected", "zh"), ("panel_en_protected", "en")):
            with self.subTest(name=name):
                p = V.find_castle_panel(load(name))
                self.assertEqual((p.lang, p.button, p.durability), (lang, "yellow", 1648000000))
                self.assertFalse(p.attackable)

    def test_own_alliance_castle(self):
        """自己聯盟的城：查看＋駐守＋捐獻（兩顆黃鈕），不是保護期。"""
        for name, lang, dur in (("panel_en_own", "en", 1616000000), ("panel_zh_own_1600", "zh", 1267731235)):
            with self.subTest(name=name):
                p = V.find_castle_panel(load(name))
                self.assertEqual((p.kind, p.lang, p.button, p.durability), ("wall", lang, "own", dur))
                self.assertFalse(p.attackable)

    def test_checkpoint_panel(self):
        """關口面板：「耐久度」＋守軍數量；沒開打時只有一行字、沒有按鈕。"""
        p = V.find_castle_panel(load("gate_zh_closed_1600"))
        self.assertEqual((p.kind, p.lang, p.button, p.durability, p.side), ("gate", "zh", "none", 1800000000, "right"))
        self.assertFalse(p.attackable)

    def test_wall_panels_are_not_gates(self):
        for name in ("panel_en_red_left", "panel_zh_protected", "panel_en_wall_down"):
            with self.subTest(name=name):
                self.assertEqual(V.find_castle_panel(load(name)).kind, "wall")

    def test_not_castle(self):
        """內圈格（守軍數量）、別人主城（有紅色 Attack！）、自己主城、一般地圖都不能當成城堡面板。"""
        for name in ("inner_tile_zh", "other_city", "own_city", "map_idle", "map_after_jump", "dialog_team1", "city_view"):
            with self.subTest(name=name):
                self.assertIsNone(V.find_castle_panel(load(name)))


class AnyPanel(unittest.TestCase):
    def test_panels_found(self):
        for name in ("panel_en_red_left", "panel_en_wall_down", "panel_zh_protected", "inner_tile_zh", "other_city", "own_city"):
            with self.subTest(name=name):
                self.assertIsNotNone(V.find_any_panel(load(name)))

    def test_no_panel(self):
        for name in ("map_idle", "map_far", "map_marching", "map_after_jump", "dialog_team1", "city_view"):
            with self.subTest(name=name):
                self.assertIsNone(V.find_any_panel(load(name)))

    def test_close_point_outside_panel(self):
        """關面板的點一定在面板外面，也不能點到別人主城面板上的 Attack (990,294)。"""
        for name in ("panel_en_red_left", "panel_en_wall_down", "inner_tile_zh", "other_city", "own_city"):
            with self.subTest(name=name):
                sx, sy = V.find_any_panel(load(name))
                cx, cy = V.close_point(sx)
                self.assertFalse(sx - 355 <= cx <= sx + 90, (name, sx, cx))
        self.assertEqual(V.close_point(V.find_any_panel(load("other_city"))[0]), V.CLOSE_POINT_LEFT)


class AttackDialog(unittest.TestCase):
    def test_dialog(self):
        d = V.find_attack_dialog(load("dialog_team1"))
        self.assertIsNotNone(d)
        self.assertEqual(d.selected, 1)
        self.assertTrue(all(not c["busy"] for c in d.cards.values()))
        x, y = d.attack_xy
        self.assertTrue(580 < x < 670 and 230 < y < 275)

    def test_pressed_button_not_ready(self):
        self.assertIsNone(V.find_attack_dialog(load("dialog_pressed")))

    def test_cards_busy_and_selected(self):
        cards = V.dialog_cards(load("dialog_pressed"))
        self.assertEqual([t for t, c in cards.items() if c["busy"]], [1, 2, 3])
        self.assertEqual([t for t, c in cards.items() if c["selected"]], [4])

    def test_no_dialog_on_map_or_attack_panel(self):
        for name in ("map_idle", "panel_en_red_left", "other_city"):
            with self.subTest(name=name):
                self.assertIsNone(V.find_attack_dialog(load(name)))


class Teams(unittest.TestCase):
    def test_marching(self):
        self.assertEqual(set(V.team_status(load("map_marching")).values()), {"busy"})

    def test_idle(self):
        self.assertEqual(set(V.team_status(load("map_idle")).values()), {"idle"})


class InputBox(unittest.TestCase):
    def test_input_box(self):
        self.assertTrue(V.input_box_open(load("input_box")))
        self.assertFalse(V.input_box_open(load("map_idle")))


class Helpers(unittest.TestCase):
    def test_runs(self):
        self.assertEqual(V.runs(np.array([0, 1, 1, 0, 1, 0, 0, 1], bool)), [(1, 2), (4, 4), (7, 7)])
        self.assertEqual(V.runs(np.array([1, 0, 1], bool), min_gap=2), [(0, 2)])

    def test_components(self):
        m = np.zeros((10, 10), bool)
        m[1:3, 1:4] = True
        m[6:9, 6:8] = True
        m[2:6, 3] = True        # 把兩塊之間連起來的一條
        m[5, 3:7] = True
        boxes = V.components(m)
        self.assertEqual(len(boxes), 1)
        self.assertEqual(boxes[0][:4], (1, 1, 7, 8))

    def test_ncc_finds_patch(self):
        rng = np.random.default_rng(1)
        g = rng.uniform(0, 255, (80, 120)).astype(np.float32)
        t = g[30:45, 50:75].copy()
        s, x, y = V.best_match(g, t)
        self.assertEqual((x, y), (50, 30))
        self.assertAlmostEqual(s, 1.0, places=3)



class BeamTest(unittest.TestCase):
    """城牆破了城堡裡冒出的光柱（12/04）。"""

    def test_stage2_frames(self):
        for name in ("map_idle", "map_after_jump", "input_box", "panel_en_wall_down", "map_beams_1204"):
            self.assertTrue(V.wall_broken_beams(load(name)), name)

    def test_no_beams(self):
        for name in ("map_far", "map_marching", "dialog_team1", "dialog_pressed", "city_view", "other_city",
                     "own_city", "panel_en_red_left", "panel_en_protected", "panel_en_13m", "panel_zh_protected",
                     "inner_tile_zh", "panel_en_wall_down_left"):
            self.assertFalse(V.wall_broken_beams(load(name)), name)

    def test_single_marker_beam_is_not_enough(self):
        """地圖上單獨一道綠色標記光柱（map_idle 右邊 x≈786）不算。"""
        img = load("map_idle").copy()
        self.assertIn(True, [abs(b[0] - 786) <= 3 for b in V.siege_beams(img)])
        img[:, :700] = (70, 90, 70)
        self.assertFalse(V.wall_broken_beams(img))


class CardsOverlay(unittest.TestCase):
    """12/07 實機：進攻視窗／撤軍中小視窗的大卡片會蓋住隊伍欄，曾被看成「待命中」而點到加速。"""

    def test_popup_hides_sidebar(self):
        img = load("popup_recall_speedup_1207")
        self.assertTrue(V.cards_overlay_open(img))
        self.assertIsNone(V.find_attack_dialog(img))
        self.assertEqual(set(V.team_status(img).values()), {"unknown"})

    def test_dialog_cards_busy(self):
        d = V.find_attack_dialog(load("dialog_all_busy_1207"))
        self.assertTrue(all(c["busy"] for c in d.cards.values()))
        d = V.find_attack_dialog(load("dialog_team1_others_busy_1207"))
        self.assertEqual(d.selected, 1)
        self.assertFalse(d.cards[1]["busy"])
        self.assertTrue(d.cards[2]["busy"] and d.cards[3]["busy"])

    def test_fading_frame_not_trusted(self):
        st = V.team_status(load("map_fading_1207"))
        self.assertLess(sum(v != "unknown" for v in st.values()), 2)

    def test_plain_map_not_overlay(self):
        self.assertFalse(V.cards_overlay_open(load("map_idle")))
        self.assertFalse(V.cards_overlay_open(load("map_marching")))


class MailWindow(unittest.TestCase):
    def test_mail_detected(self):
        self.assertTrue(V.mail_open(load("mail_battle_report_1207")))

    def test_not_mail(self):
        for name in ("map_idle", "panel_en_red_left", "dialog_team1", "popup_recall_speedup_1207", "map_fading_1207"):
            self.assertFalse(V.mail_open(load(name)), name)

    def test_close_point_avoids_report_toast(self):
        """12/07：關右邊面板點 (250,450) 點到「進攻失敗」戰報小卡 → 打開信件。"""
        x, y = V.close_point(900)
        self.assertFalse(95 <= x <= 355 and 420 <= y <= 570)


class DeclaredByUs(unittest.TestCase):
    """12/07：我們聯盟宣戰的關口有「取消宣戰」紅鈕，曾被當成攻擊按下去。"""

    def test_pending_declaration_waits(self):
        p = V.find_castle_panel(load("gate_zh_declared_pending_1207"))
        self.assertEqual(p.button, "wait")
        self.assertIsNone(p.button_xy)
        self.assertFalse(p.attackable)

    def test_attack_is_rightmost_not_cancel(self):
        p = V.find_castle_panel(load("gate_zh_declared_attack_1207"))
        self.assertEqual(p.button, "red")
        self.assertGreater(p.button_xy[0], 940)          # 攻擊 (982,503)；取消宣戰在 (850,503)


if __name__ == "__main__":
    unittest.main()
