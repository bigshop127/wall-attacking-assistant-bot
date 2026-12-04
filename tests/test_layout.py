import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import places as P  # noqa: E402
import siege_layout as SL  # noqa: E402

# 12/04 雅恩洛夫實測：錨點 829,183，記下的城牆格 X829–832、Y180–183
YAEN = P.Place("Yanlov", "雅恩洛夫", P.CITY, 16, 829, 183)
WALLS = [(x, y) for x in range(829, 833) for y in range(180, 184) if x in (829, 832) or y in (180, 183)]


class LayoutTest(unittest.TestCase):
    def test_from_anchor_matches_recorded_walls(self):
        lay = SL.layout_for(YAEN)
        self.assertEqual(sorted(lay.walls()), sorted(WALLS))
        self.assertEqual(lay.anchor, (829, 183))
        self.assertEqual(len(lay.inner()), 4)

    def test_twelve_slots_match_game(self):
        lay = SL.layout_for(YAEN, WALLS)
        slots = lay.slots()
        self.assertEqual(len(slots), 12)
        # 實測：827,185 使用者主城、833,183 아기상어、833,185 BobTron、827,179 空地
        for s in [(827, 185), (833, 183), (833, 185), (827, 179)]:
            self.assertIn(s, slots)
        tiles = [t for s in slots for t in lay.slot_tiles(s)]
        self.assertEqual(len(set(tiles)), 48)                     # 不重疊
        self.assertFalse(set(tiles) & set(lay.tiles()))           # 不壓到城堡

    def test_home_slot_nearest_wall_is_bottom_left_corner(self):
        lay = SL.layout_for(YAEN, WALLS)
        self.assertEqual(lay.slot_of((827, 185)), (827, 185))
        self.assertEqual(lay.slot_of((828, 184)), (827, 185))     # 主城其他格也算
        self.assertEqual(lay.nearest_walls((827, 185))[0], (829, 183))
        self.assertEqual(lay.nearest_walls((833, 185))[0], (832, 183))
        self.assertEqual(lay.nearest_walls((831, 179))[0], (831, 180))
        self.assertEqual(len(lay.nearest_walls((827, 185))), 12)

    def test_cells_round_trip(self):
        lay = SL.layout_for(YAEN, WALLS)
        self.assertEqual(lay.cell_to_xy(0, 0), (827, 178))
        self.assertEqual(lay.cell_to_xy(2, 5), (829, 183))
        for col in range(8):
            for row in range(8):
                self.assertEqual(lay.xy_to_cell(lay.cell_to_xy(col, row)), (col, row))

    def test_anchor_on_second_last_row(self):
        """錨點在倒數第二列的城：目標格在下面一列就往下挪。"""
        lay = SL.layout_for(YAEN, target=(829, 184))
        self.assertTrue(lay.is_wall((829, 184)))


if __name__ == "__main__":
    unittest.main()
