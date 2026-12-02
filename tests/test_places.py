"""地圖資料（data/frozen_realm.json）與「要試哪幾格」的測試。

    python -m unittest discover -s tests
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import places as P  # noqa: E402


class RealmData(unittest.TestCase):
    def setUp(self):
        self.realm = P.load_realm()

    def test_counts(self):
        self.assertEqual(len(self.realm.of_type(P.CITY)), 80)
        self.assertEqual(len(self.realm.of_type(P.GATE)), 76)

    def test_find_from_config(self):
        svol = self.realm.find({"name": "Svol", "type": "city", "x": 861, "y": 120})
        self.assertEqual((svol.name, svol.name_zh, svol.level), ("Svol", "斯維爾", 15))
        self.assertIsNone(self.realm.find({"x": 1, "y": 1}))
        self.assertIsNone(self.realm.find(None))
        self.assertIsNone(self.realm.find({"x": "a"}))

    def test_map_alignment(self):
        """底圖對位：每個地點都要落在底圖裡。"""
        w, h = self.realm.image_size
        for p in self.realm.places:
            px, py = self.realm.to_pixel(p.x, p.y)
            self.assertTrue(0 <= px < w and 0 <= py < h, p)

    def test_place_of(self):
        roni = self.realm.find({"x": 335, "y": 73})
        self.assertEqual(roni.name_zh, "羅尼")
        self.assertEqual(P.place_of(self.realm.places, (335, 72)), roni)
        self.assertIsNone(P.place_of(self.realm.places, (330, 72)))


class Candidates(unittest.TestCase):
    def setUp(self):
        self.realm = P.load_realm()
        self.svol = self.realm.find({"x": 861, "y": 120})

    def test_svol_walls(self):
        """斯維爾實際是 X 861–864、Y 118–121：使用者打的 864,118～864,121 都要在候選格裡。"""
        c = P.wall_candidates(self.svol)
        for y in range(118, 122):
            self.assertIn((864, y), c)
        self.assertNotIn((862, 119), c)        # 兩種位置都是內圈的格子（守軍）不用試

    def test_draupnir_walls(self):
        d = self.realm.find({"x": 967, "y": 140})
        self.assertIn((967, 137), P.wall_candidates(d))

    def test_nearest_first(self):
        c = P.wall_candidates(self.svol, home=(866, 118))
        self.assertEqual(c[0], (864, 118))
        self.assertAlmostEqual(P.distance(self.svol, (866, 118)), 2.0)

    def test_checkpoint_anchor_first(self):
        gate = next(p for p in self.realm.of_type(P.GATE))
        c = P.wall_candidates(gate, home=(gate.x + 5, gate.y))
        self.assertEqual(c[0], gate.xy)
        self.assertEqual(len(c), 9)

    def test_nearest_city_to_emulator2_home(self):
        """第 2 台主城 330,72：最近的城堡是羅尼（335,73），城牆格 5 格外（舊版只找主城 ±4 格，找不到）。"""
        cities = sorted(self.realm.of_type(P.CITY), key=lambda p: P.distance(p, (330, 72)))
        self.assertEqual(cities[0].name_zh, "羅尼")
        self.assertEqual(P.wall_candidates(cities[0], (330, 72))[0], (335, 72))

    def test_describe(self):
        self.assertEqual(self.svol.describe("zh"), "斯維爾（城市 15 級，861,120）")
        self.assertEqual(self.svol.describe("en"), "Svol (city, level 15, 861,120)")
        self.assertEqual(self.svol.to_config(), {"name": "Svol", "type": "city", "x": 861, "y": 120})


if __name__ == "__main__":
    unittest.main()
