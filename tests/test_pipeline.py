import unittest

from spotdiff.geometry import Geometry
from spotdiff.pipeline import fidelity


def g(tags, boxes):
    return Geometry(tags, [list(b) + [1] for b in boxes], 1280, 800)


class FidelityTest(unittest.TestCase):
    def test_identical_is_one(self):
        a = g(["0 html", "1 body", "2 div"], [(0, 0, 1280, 800), (8, 8, 1264, 784), (8, 8, 100, 100)])
        self.assertEqual(fidelity(a, a), 1.0)

    def test_script_inserted_elements_are_aligned_away(self):
        live = g(["0 html", "1 body", "2 div", "2 aside", "2 p"],
                 [(0, 0, 1280, 800), (8, 8, 1264, 784), (8, 8, 100, 100), (900, 0, 10, 10), (8, 108, 100, 20)])
        rep = g(["0 html", "1 body", "2 div", "2 p"],
                [(0, 0, 1280, 800), (8, 8, 1264, 784), (8, 8, 100, 100), (8, 108, 100, 20)])
        f = fidelity(live, rep)
        self.assertAlmostEqual(f, 4 / 5, places=3)  # all aligned boxes match; one element missing

    def test_moved_content_lowers_fidelity(self):
        live = g(["0 html", "1 body", "2 div", "2 p"],
                 [(0, 0, 1280, 800), (8, 8, 1264, 784), (8, 8, 1264, 400), (8, 408, 1264, 300)])
        rep = g(["0 html", "1 body", "2 div", "2 p"],
                [(0, 0, 1280, 800), (8, 8, 1264, 784), (8, 8, 1264, 100), (8, 108, 1264, 300)])
        self.assertLess(fidelity(live, rep), 0.6)



class StableTest(unittest.TestCase):
    def test_waits_until_two_measurements_agree(self):
        from spotdiff.engines import stable_geometry
        seq = iter([10, 20, 30, 30, 30])

        def measure():
            return g(["0 html"], [(0, 0, 1280, next(seq))])

        out = stable_geometry(measure, lambda e: True, pause=0)
        self.assertTrue(out.stable)
        self.assertEqual(out.boxes[0][3], 30)

    def test_flags_never_stable(self):
        from spotdiff.engines import stable_geometry
        n = iter(range(100))
        out = stable_geometry(lambda: g(["0 html"], [(0, 0, 1280, next(n))]), lambda e: True, pause=0)
        self.assertFalse(out.stable)


if __name__ == "__main__":
    unittest.main()
