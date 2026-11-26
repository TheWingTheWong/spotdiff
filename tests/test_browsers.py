"""End-to-end tests that drive real browsers. Each engine's tests skip when it is not installed:
CI runs the Chrome half; the Ladybird half runs locally against the pinned macOS alpha build."""
import json
import unittest
from pathlib import Path

from spotdiff.chrome import find_chrome
from spotdiff.geometry import compare
from spotdiff.ladybird import DEFAULT_APP, webdriver_binary
from spotdiff.replay import ReplayServer
from spotdiff.snapshot import clean_html


def have_chrome():
    try:
        find_chrome()
        return True
    except FileNotFoundError:
        return False


def have_ladybird():
    try:
        webdriver_binary(DEFAULT_APP)
        return True
    except FileNotFoundError:
        return False


PAGE = """<!DOCTYPE html><html><head><style>
.grid { display: grid; grid-template-columns: 1fr 2fr; gap: 10px }
.grid > div { height: 40px; background: #ccc }
</style></head><body>
<h1>Title text</h1><p>Mixed scripts: Latin, العربية, 中文, Кириллица, emoji 😀.</p>
<div class="grid"><div>a</div><div>b</div></div>
<script>document.body.append(Object.assign(document.createElement('p'), {textContent: 'js'}))</script>
</body></html>"""


@unittest.skipUnless(have_chrome(), "Chrome not installed")
class ChromeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from spotdiff.engines import ChromeEngine
        cls.server = ReplayServer()
        cls.chrome = ChromeEngine()

    @classmethod
    def tearDownClass(cls):
        cls.chrome.close()
        cls.server.close()

    def test_scripts_stripped_and_font_loaded(self):
        url = self.server.add_html("p", clean_html(PAGE, "https://example.test/"))
        self.chrome.load(url)
        g = self.chrome.geometry()
        self.assertEqual(g.fonts, "loaded")
        self.assertNotIn("js", self.chrome.eval("document.body.textContent"))
        # block font: every glyph is 1em wide, so the heading's text width is predictable
        w = self.chrome.eval("(() => { const r = document.createRange(); "
                             "r.selectNodeContents(document.querySelector('h1')); "
                             "return r.getBoundingClientRect().width })()")
        fs = self.chrome.eval("parseFloat(getComputedStyle(document.querySelector('h1')).fontSize)")
        self.assertAlmostEqual(w, len("Title text") * fs, delta=0.5)

    def test_noise_floor_same_engine_twice(self):
        url = self.server.add_html("p2", clean_html(PAGE, "https://example.test/"))
        self.chrome.load(url)
        a = self.chrome.geometry()
        self.chrome.load(url)
        b = self.chrome.geometry()
        self.assertTrue(compare(a, b).matches)

    def test_mhtml_capture_round_trip(self):
        from spotdiff.snapshot import parse_mhtml
        url = self.server.add_html("p3", PAGE)
        self.chrome.load(url)
        snap = parse_mhtml(self.chrome.c.mhtml())
        self.assertIn("Mixed scripts", snap.main.body.decode("utf-8", "replace"))


@unittest.skipUnless(have_chrome() and have_ladybird(), "needs Chrome and Ladybird")
class TwoEngineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from spotdiff.engines import ChromeEngine, LadybirdEngine
        cls.server = ReplayServer()
        cls.chrome = ChromeEngine()
        cls.ladybird = LadybirdEngine()

    @classmethod
    def tearDownClass(cls):
        cls.chrome.close()
        cls.ladybird.close()
        cls.server.close()

    def test_text_layout_identical_across_engines(self):
        url = self.server.add_html("t", clean_html(PAGE, "https://example.test/"))
        self.chrome.load(url)
        a = self.chrome.geometry()
        self.ladybird.load(url)
        b = self.ladybird.geometry()
        self.assertEqual(b.fonts, "loaded")
        self.assertTrue(compare(a, b).matches, compare(a, b).summary())

    def test_committed_repros_still_reproduce(self):
        from spotdiff.reduce import Symptom
        from spotdiff.repro import verify
        root = Path(__file__).resolve().parent.parent / "results" / "repros"
        cases = sorted(root.glob("*/repro.json"))
        if not cases:
            self.skipTest("no committed repros")
        failures = []
        for meta in cases:
            info = json.loads(meta.read_text())
            sym = Symptom(**info["symptom"])
            res = verify(self.chrome, self.ladybird, self.server,
                         (meta.parent / "repro.html").read_text(), sym)
            if not res["verified"]:
                failures.append(meta.parent.name)
        self.assertEqual(failures, [])


if __name__ == "__main__":
    unittest.main()
