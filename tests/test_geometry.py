import random
import unittest

from spotdiff.geometry import Geometry, compare, diff_kind


def geo(tags, boxes):
    return Geometry(list(tags), [list(b) + [1] for b in boxes], 1280, 800)


TAGS = ["0 html", "1 body", "2 div", "3 p", "3 p", "2 footer"]
BOXES = [(0, 0, 1280, 300), (8, 8, 1264, 284), (8, 8, 1264, 200), (8, 8, 1264, 100),
         (8, 108, 1264, 100), (8, 208, 1264, 80)]


class GeometryTest(unittest.TestCase):
    def test_identical(self):
        d = compare(geo(TAGS, BOXES), geo(TAGS, BOXES))
        self.assertTrue(d.matches)
        self.assertEqual(d.match_share, 1.0)
        self.assertEqual(d.roots, [])

    def test_dom_mismatch_is_not_comparable(self):
        d = compare(geo(TAGS, BOXES), geo(TAGS[:-1], BOXES[:-1]))
        self.assertFalse(d.comparable)

    def test_root_is_the_first_grown_paragraph(self):
        b = [list(x) for x in BOXES]
        b[3][3] += 20          # first p taller
        b[4][1] += 20          # second p pushed down
        b[2][3] += 20          # div grows
        b[5][1] += 20          # footer pushed down
        b[1][3] += 20
        b[0][3] += 20
        d = compare(geo(TAGS, BOXES), geo(TAGS, b))
        self.assertEqual(d.roots, [3])
        self.assertEqual(diff_kind(BOXES[3], b[3]), "height")
        self.assertLess(d.match_share, 1.0)

    def test_moved_child_of_matching_parent_is_root(self):
        b = [list(x) for x in BOXES]
        b[5][0] += 30  # footer moved right only
        d = compare(geo(TAGS, BOXES), geo(TAGS, b))
        self.assertEqual(d.roots, [5])

    def test_tolerance(self):
        b = [list(x) for x in BOXES]
        b[3][3] += 1.5
        self.assertTrue(compare(geo(TAGS, BOXES), geo(TAGS, b), tol=2).matches)
        self.assertFalse(compare(geo(TAGS, BOXES), geo(TAGS, b), tol=1).matches)

    def test_invisible_elements_ignored(self):
        a = geo(TAGS, BOXES)
        b = geo(TAGS, BOXES)
        a.boxes[4][4] = b.boxes[4][4] = 0
        b.boxes[4][2] += 50
        self.assertTrue(compare(a, b).matches)

    def test_parents_from_depths(self):
        self.assertEqual(geo(TAGS, BOXES).parents(), [-1, 0, 1, 2, 2, 1])

    def test_random_shift_roots_are_minimal(self):
        rng = random.Random(5)
        for _ in range(50):
            b = [list(x) for x in BOXES]
            i = rng.randrange(2, 6)
            b[i][2] += 10
            d = compare(geo(TAGS, BOXES), geo(TAGS, b))
            self.assertEqual(d.roots, [i])




class BigLeafTest(unittest.TestCase):
    def test_page_sized_leaf_counts_only_the_changed_strip(self):
        tags = ["0 html", "1 body", "2 svg", "3 rect", "2 p"]
        a = [(0, 0, 1280, 3000), (0, 0, 1280, 3000), (0, 0, 1280, 3000), (0, 0, 1280, 3000), (0, 10, 100, 20)]
        b = [list(x) for x in a]
        b[3][3] -= 16  # background rect 16px shorter at the bottom, far below the measured depth
        d = compare(geo(tags, a), geo(tags, b), depth=2400)
        self.assertEqual(d.match_share, 1.0)
        b[3][3] = a[3][3]
        b[3][1] += 16  # moved down: two thin strips differ
        d = compare(geo(tags, a), geo(tags, b), depth=2400)
        self.assertGreater(d.match_share, 0.98)
        self.assertLess(d.match_share, 1.0)


if __name__ == "__main__":
    unittest.main()
