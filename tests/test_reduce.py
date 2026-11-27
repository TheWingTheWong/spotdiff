import random
import re
import unittest

from spotdiff import htmltree as ht
from spotdiff.reduce import CSS_ID, TARGET_ATTR, build_doc, reduce
from spotdiff.snapshot import STYLE_TAG


def page(n_noise, rng):
    noise_rules = "\n".join(f".n{i} {{ color: red; margin: {i}px }}" for i in range(n_noise))
    noise_dom = "".join(f'<div class="n{i} junk" id="d{i}"><span>noise {i}</span></div>' for i in range(n_noise))
    css = noise_rules + "\n.flex { display: flex; color: blue; gap: 3px }\n.k { width: 13px; height: 2px }"
    body = (f'{noise_dom}<section class="outer"><div class="flex wide" title="t">'
            f'<p>keep</p><b class="k extra" {TARGET_ATTR}>target text here</b></div></section>{noise_dom}')
    return (f'<!DOCTYPE html><html><head>{STYLE_TAG}<style id="{CSS_ID}">{css}</style></head>'
            f"<body>{body}</body></html>")


class FakeOracle:
    """Interesting iff the target keeps class k inside a .flex parent, both rules survive with the
    width and display declarations, and the normalise style is untouched."""

    def __init__(self):
        self.calls = 0

    class stats:
        calls = 0

    def __call__(self, markup):
        self.calls += 1
        FakeOracle.stats.calls += 1
        root = ht.parse(markup)
        t = ht.find_attr(root, TARGET_ATTR)
        if t is None or "k" not in (t.get("class") or "").split():
            return False
        p = t.parent
        if p is None or "flex" not in (p.get("class") or "").split():
            return False
        css = ""
        for n in root.elements():
            if n.tag == "style" and n.get("id") == CSS_ID:
                css = ht.text_content(n)
        if not re.search(r"\.flex \{[^}]*display: flex", css):
            return False
        if not re.search(r"\.k \{[^}]*width: 13px", css):
            return False
        return "font-family: SpotdiffBlock" in markup


class ReduceTest(unittest.TestCase):
    def test_reduces_to_essentials(self):
        rng = random.Random(1)
        doc = build_doc(page(25, rng))
        o = FakeOracle()
        r = reduce(doc, o, seconds=60)
        self.assertTrue(r.complete)
        self.assertTrue(o(r.markup))
        out = r.markup
        self.assertNotIn("noise", out)
        self.assertNotIn(".n3", out)
        self.assertNotIn("junk", out)
        self.assertNotIn("color: blue", out)
        self.assertNotIn("height: 2px", out)
        self.assertNotIn("title=", out)
        self.assertNotIn("<p>", out)
        self.assertNotIn("<section", out)  # unwrapped
        self.assertLess(r.final_bytes, r.initial_bytes / 3)

    def test_refuses_uninteresting_start(self):
        doc = build_doc("<html><head></head><body><b data-spotdiff-target>x</b></body></html>")
        with self.assertRaises(ValueError):
            reduce(doc, FakeOracle(), seconds=5)

    def test_budget_keeps_a_valid_result(self):
        doc = build_doc(page(40, random.Random(2)))
        o = FakeOracle()
        r = reduce(doc, o, seconds=0.0001)
        self.assertTrue(o(r.markup))



class PreludeTest(unittest.TestCase):
    def test_unwrap_never_touches_our_script(self):
        from spotdiff.reduce import pass_unwrap
        from spotdiff.ddmin import Budget
        doc = build_doc(page(2, random.Random(3)))
        pass_unwrap(doc, lambda m: True, Budget(60))  # an oracle that accepts anything
        out = doc.render()
        self.assertIn('<script id="spotdiff-define">', out)
        self.assertIn('<style id="spotdiff-normalise">', out)



class SymptomTest(unittest.TestCase):
    def test_holds_keeps_axis_direction_and_magnitude(self):
        from spotdiff.reduce import Symptom
        s = Symptom("width", 1, 10.0)
        c = [0, 0, 100, 20]
        self.assertTrue(s.holds(c, [0, 0, 110, 20], 2))
        self.assertTrue(s.holds(c, [0, 0, 104, 20], 2))      # 4 px: within [10/3, 32]
        self.assertFalse(s.holds(c, [0, 0, 102, 20], 2))     # within tolerance
        self.assertFalse(s.holds(c, [0, 0, 90, 20], 2))      # wrong direction
        self.assertFalse(s.holds(c, [0, 0, 150, 20], 2))     # 50 px: drifted to a bigger difference
        self.assertFalse(s.holds(c, [0, 0, 100, 40], 2))     # different axis only



class DrawnTest(unittest.TestCase):
    def test_drawn_target_may_not_become_empty(self):
        from spotdiff.reduce import Symptom
        s = Symptom("width", 1, 16.0, drawn=True)
        self.assertTrue(s.holds([0, 0, 85, 121], [0, 0, 101, 139], 2))
        self.assertFalse(s.holds([8, 8, 0, 0], [-4, -4, 24, 24], 2))


if __name__ == "__main__":
    unittest.main()
