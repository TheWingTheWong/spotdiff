import unittest

from spotdiff.cluster import choose_representative, fingerprint, group_fingerprints, jaccard

A = ('<html><head><style id="spotdiff-css">.a { display: flex; gap: 3px }\n'
     '@media (min-width: 1px) { .b { width: 10px } }</style></head>'
     '<body><div class="a"><span data-spotdiff-target style="margin-left: 2px">x</span></div></body></html>')
B = A.replace("gap: 3px", "gap: 9px")
C = A.replace("display: flex", "display: grid")


class ClusterTest(unittest.TestCase):
    def test_fingerprint(self):
        fp = fingerprint(A, "width")
        for f in ["axis:width", "display:flex", "gap", "width", "margin-left", "tag:div", "at:@media"]:
            self.assertIn(f, fp)
        self.assertNotIn("tag:span", fp)  # the target's own tag is not a feature

    def test_values_matter_only_for_keywords(self):
        self.assertEqual(fingerprint(A, "x"), fingerprint(B, "x"))
        self.assertNotEqual(fingerprint(A, "x"), fingerprint(C, "x"))

    def test_grouping(self):
        items = [("a", fingerprint(A, "x")), ("b", fingerprint(B, "x")), ("c", fingerprint(C, "x")),
                 ("d", fingerprint(A, "y"))]
        groups = group_fingerprints(items, 0.8)
        self.assertIn(["a", "b"], groups)
        self.assertIn(["d"], groups)  # different axis never merges
        self.assertLess(jaccard(fingerprint(A, "x"), fingerprint(C, "x")), 1.0)

    def test_representative(self):
        ms = [{"elements": 50, "kind": "width", "delta": [0, 0, 1, 0]},
              {"elements": 900, "kind": "width", "delta": [0, 0, 20, 0]},
              {"elements": 300, "kind": "width", "delta": [0, 0, 5, 0]}]
        self.assertEqual(choose_representative(ms)["elements"], 300)



class VoteTest(unittest.TestCase):
    def test_votes(self):
        from spotdiff.report import vote
        sym = {"axis": "height"}
        self.assertEqual(vote({"symptom": sym, "chrome": [0, 0, 0, 0], "ladybird": [0, 0, 0, 16],
                               "firefox": [0, 0, 0, 0], "webkit": [0, 0, 0, 1]}), "ladybird-only")
        self.assertEqual(vote({"symptom": sym, "chrome": [0, 0, 0, 0], "ladybird": [0, 0, 0, 16],
                               "firefox": [0, 0, 0, 17], "webkit": [0, 0, 0, 16]}), "chrome-only")
        self.assertEqual(vote({"symptom": sym, "chrome": [0, 0, 0, 0], "ladybird": [0, 0, 0, 16],
                               "firefox": [0, 0, 0, 8], "webkit": [0, 0, 0, 0]}), "split")
        self.assertEqual(vote({"symptom": sym, "chrome": None, "ladybird": [0, 0, 0, 1],
                               "firefox": [0, 0, 0, 8], "webkit": [0, 0, 0, 0]}), "unknown")


if __name__ == "__main__":
    unittest.main()
