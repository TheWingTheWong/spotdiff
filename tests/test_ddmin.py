import random
import unittest

from spotdiff.ddmin import Budget, ddmin, is_one_minimal


class DdminTest(unittest.TestCase):
    def test_finds_necessary_set_monotone(self):
        rng = random.Random(1)
        for trial in range(200):
            n = rng.randint(1, 60)
            items = list(range(n))
            need = set(rng.sample(items, rng.randint(0, min(5, n))))
            calls = []

            def keeps(sub):
                calls.append(1)
                return need <= set(sub)

            out = ddmin(items, keeps)
            self.assertEqual(set(out), need)
            self.assertTrue(is_one_minimal(out, keeps))

    def test_one_minimal_for_non_monotone_oracles(self):
        # "interesting" iff the subset contains an even number of marked items and at least one.
        rng = random.Random(2)
        for trial in range(200):
            items = list(range(rng.randint(2, 40)))
            marked = set(rng.sample(items, rng.randint(2, min(8, len(items)))))

            def keeps(sub):
                k = len(marked & set(sub))
                return k >= 2 and k % 2 == 0

            if not keeps(items):
                continue
            out = ddmin(items, keeps)
            self.assertTrue(keeps(out))
            self.assertTrue(is_one_minimal(out, keeps))

    def test_preserves_order(self):
        out = ddmin(list("abcdefgh"), lambda s: "c" in s and "f" in s)
        self.assertEqual(out, ["c", "f"])

    def test_budget_returns_valid_superset(self):
        items = list(range(100))
        need = {3, 50, 97}
        b = Budget(tests=5)
        out = ddmin(items, lambda s: need <= set(s), b)
        self.assertTrue(need <= set(out))
        self.assertTrue(b.exhausted)

    def test_logarithmic_tests_for_single_culprit(self):
        calls = []

        def keeps(s):
            calls.append(1)
            return 777 in s

        ddmin(list(range(1024)), keeps)
        self.assertLess(len(calls), 60)


if __name__ == "__main__":
    unittest.main()
