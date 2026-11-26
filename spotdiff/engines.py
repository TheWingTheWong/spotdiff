"""A common face for the two engines: load a URL, wait for fonts, measure, screenshot."""
from __future__ import annotations

import base64
import json
import time
from pathlib import Path

from .chrome import Chrome
from .geometry import GEOMETRY_JS, STYLE_KEY_JS, Geometry
from .ladybird import Ladybird
from .snapshot import NORMALISE_CSS

AHEM_B64 = base64.b64encode((Path(__file__).parent / "assets/SpotdiffBlock.ttf").read_bytes()).decode()

# Injected into a live page (scripts still running) so live and replay are normalised alike.
LIVE_NORMALISE_JS = (
    "(function(){const s=document.createElement('style');s.id='spotdiff-normalise';"
    "s.textContent=" + json.dumps(NORMALISE_CSS.replace(
        "url(/__spotdiff/SpotdiffBlock.ttf)", f"url(data:font/ttf;base64,{AHEM_B64})")) + ";"
    "(document.head||document.documentElement).prepend(s);return 1})()"
)

FONTS_READY_JS = (
    "(function(){if(!document.fonts)return 'n/a';"
    "const f=[...document.fonts].filter(x=>x.family.replace(/\"/g,'')==='SpotdiffBlock');"
    "f.forEach(x=>{try{x.load()}catch(e){}});"
    "return f.length&&f.every(x=>x.status==='loaded')?'loaded':document.fonts.status})()"
)


IMAGES_READY_JS = "[...document.images].every(i => i.complete)"


def stable_geometry(measure, evaluate, tries: int = 4, pause: float = 0.25) -> Geometry:
    """Measure until two consecutive measurements agree (images decoding, late reflows).
    Sets .stable = False if they never do."""
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not evaluate(IMAGES_READY_JS):
        time.sleep(0.1)
    prev = measure()
    for _ in range(tries):
        time.sleep(pause)
        cur = measure()
        if cur.tags == prev.tags and cur.boxes == prev.boxes:
            cur.stable = True
            return cur
        prev = cur
    prev.stable = False
    return prev


def wait_fonts(evaluate, timeout: float = 5.0) -> str:
    deadline = time.monotonic() + timeout
    status = ""
    while time.monotonic() < deadline:
        status = evaluate(FONTS_READY_JS)
        if status in ("loaded", "n/a"):
            return status
        time.sleep(0.05)
    return status or "timeout"


class ChromeEngine:
    name = "chrome"

    def __init__(self, width: int = 1280, height: int = 800):
        self.width, self.height = width, height
        self.c = Chrome(width, height)

    def load(self, url: str, settle: float = 0.1) -> None:
        self.c.navigate(url, timeout=30, settle=settle)

    def eval(self, expr: str):
        return self.c.evaluate(expr)

    def geometry(self) -> Geometry:
        fonts = wait_fonts(self.eval)
        g = stable_geometry(lambda: Geometry.from_json(self.c.evaluate(GEOMETRY_JS)), self.eval)
        g.fonts = fonts
        return g

    def style_key(self, index: int):
        return self.c.evaluate(f"{STYLE_KEY_JS}({int(index)})")

    def screenshot(self, path) -> None:
        self.c.screenshot(path)

    def close(self) -> None:
        self.c.close()


class LadybirdEngine:
    name = "ladybird"

    def __init__(self, width: int = 1280, height: int = 800):
        self.width, self.height = width, height
        self.lb = Ladybird(width, height)

    def load(self, url: str, settle: float = 0.1) -> None:
        self.lb.navigate(url, settle=settle)

    def eval(self, expr: str):
        return self.lb.evaluate("return " + expr)

    def geometry(self) -> Geometry:
        fonts = wait_fonts(self.eval)
        g = stable_geometry(lambda: Geometry.from_json(self.lb.evaluate("return " + GEOMETRY_JS)),
                            self.eval)
        g.fonts = fonts
        return g

    def style_key(self, index: int):
        return self.lb.evaluate(f"return {STYLE_KEY_JS}({int(index)})")

    def screenshot(self, path) -> None:
        self.lb.screenshot(path)

    def restart(self) -> None:
        self.lb.restart()

    def close(self) -> None:
        self.lb.close()


def start_engines(tries: int = 8):
    """A fresh (ChromeEngine, LadybirdEngine) pair, retrying: under load either can be slow to
    come up, and a long unattended run should not die on one slow start."""
    last = None
    for k in range(tries):
        ce = le = None
        try:
            ce = ChromeEngine()
            le = LadybirdEngine()
            return ce, le
        except Exception as e:  # noqa: BLE001
            last = e
            for x in (ce, le):
                if x is not None:
                    try:
                        x.close()
                    except Exception:
                        pass
            time.sleep(5 * (k + 1))
    raise RuntimeError(f"could not start the browsers: {last}")
