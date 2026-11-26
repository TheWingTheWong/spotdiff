"""The per-site pipeline: capture live, replay in both engines, compare, prepare reductions."""
from __future__ import annotations

import difflib
import re
import time
from dataclasses import dataclass
from urllib.parse import urljoin

from . import css as cssm
from . import htmltree as ht
from .chrome import CDPError
from .engines import LIVE_NORMALISE_JS
from .geometry import Geometry, compare
from .reduce import CSS_ID, TARGET_ATTR
from .snapshot import STYLE_TAG, Snapshot, decode_text, parse_mhtml, rewrite_urls

SCROLL_JS = """(async function(){
  const h = () => document.documentElement.scrollHeight;
  for (let y = 0; y < Math.min(h(), 12000); y += innerHeight) {
    window.scrollTo(0, y); await new Promise(r => setTimeout(r, 120)); }
  window.scrollTo(0, 0); await new Promise(r => setTimeout(r, 300)); return h(); })()"""


class CrawlFailed(RuntimeError):
    """The site did not serve a page (DNS, TLS, HTTP errors, navigation timeout)."""


@dataclass
class Capture:
    url: str            # the URL that loaded
    final_url: str      # after redirects
    snap: Snapshot
    live: Geometry
    mhtml_bytes: int
    mhtml: str = ""


def capture(chrome_engine, site: str, settle: float = 2.0) -> Capture:
    """Load a site in Chrome with scripts on, scroll it, normalise fonts, measure, snapshot."""
    c = chrome_engine.c
    c.call("Page.setBypassCSP", enabled=True)
    last = None
    urls = [site] if "://" in site else [f"https://{site}/", f"https://www.{site}/"]
    loaded = False
    for url in urls:
        c.events.clear()
        try:
            r = c.call("Page.navigate", url=url, timeout=40)
        except CDPError as e:
            if "timeout" not in str(e):
                raise  # the browser itself is gone: let the caller restart it
            last = str(e)
            continue
        if r.get("errorText"):
            last = r["errorText"]
            continue
        c.wait_event("Page.loadEventFired", timeout=30)
        time.sleep(settle)
        loaded = True
        break
    if not loaded:
        raise CrawlFailed(f"crawl failed: {last}")
    try:
        chrome_engine.eval(SCROLL_JS)
    except Exception:
        pass
    final_url = chrome_engine.eval("location.href")
    chrome_engine.eval(LIVE_NORMALISE_JS)
    live = chrome_engine.geometry()
    data = c.mhtml()
    snap = parse_mhtml(data)
    return Capture(url, final_url, snap, live, len(data), data)


def fidelity(live: Geometry, replay: Geometry, tol: float = 2.0) -> float:
    """How faithful the frozen page is: Chrome-live vs Chrome-replay, elements aligned by tag.

    Live pages keep mutating (ads, carousels), so element lists are aligned with a sequence
    matcher on the depth-annotated tags; the score is the area-weighted match share computed
    on the aligned elements only, times the share of elements that aligned.
    """
    sm = difflib.SequenceMatcher(a=live.tags, b=replay.tags, autojunk=False)
    ia, ib = [], []
    for blk in sm.get_matching_blocks():
        ia += range(blk.a, blk.a + blk.size)
        ib += range(blk.b, blk.b + blk.size)
    if not ia:
        return 0.0
    a = Geometry([live.tags[i] for i in ia], [live.boxes[i] for i in ia], live.vw, live.vh)
    b = Geometry([replay.tags[i] for i in ib], [replay.boxes[i] for i in ib], replay.vw, replay.vh)
    # tags of the aligned subsequence are equal by construction; depths may not form a tree,
    # which compare() tolerates (parents are reconstructed from depth).
    d = compare(a, b, tol)
    aligned = len(ia) / max(len(live.tags), len(replay.tags))
    return d.match_share * aligned


# -- preparing a reduction -------------------------------------------------------------------

MARK_JS = r"""(function (index) {
  const SKIP = new Set(['head', 'script', 'style', 'link', 'meta', 'template', 'noscript', 'base', 'title', 'defs', 'clipPath', 'clippath', 'mask', 'pattern', 'symbol', 'marker', 'linearGradient', 'lineargradient', 'radialGradient', 'radialgradient', 'filter', 'metadata', 'desc']);
  const els = [];
  const walk = (el) => { if (SKIP.has(el.localName)) return; els.push(el);
    for (let c = el.firstElementChild; c; c = c.nextElementSibling) walk(c); };
  walk(document.documentElement);
  const t = els[index]; if (!t) return null;
  t.setAttribute('data-spotdiff-target', '');
  // Make every resource reference absolute-path so the document can be served from anywhere.
  const abs = (v) => { try { const u = new URL(v, document.baseURI);
      return u.origin === location.origin ? u.pathname + u.search : u.href; } catch (e) { return v; } };
  for (const el of document.querySelectorAll('[src],[href],[poster],[data]')) {
    for (const a of ['src', 'href', 'poster']) {
      const v = el.getAttribute(a); if (v && !v.startsWith('data:') && !v.startsWith('#')) el.setAttribute(a, abs(v)); } }
  for (const el of document.querySelectorAll('[srcset]')) {
    el.setAttribute('srcset', el.getAttribute('srcset').split(',').map(s => {
      const p = s.trim().split(/\s+/); if (p[0]) p[0] = abs(p[0]); return p.join(' '); }).join(', ')); }
  const sheets = [];
  for (const el of document.querySelectorAll('style, link[rel~="stylesheet"]')) {
    if (el.id === 'spotdiff-normalise') continue;
    sheets.push(el.localName === 'style' ? {text: el.textContent, media: el.media || ''}
                                         : {href: el.href, media: el.media || ''});
    el.setAttribute('data-spotdiff-sheet', String(sheets.length - 1));
  }
  const dt = document.doctype ? '<!DOCTYPE ' + document.doctype.name + '>' : '';
  return {html: dt + document.documentElement.outerHTML, sheets, base: document.baseURI};
})"""


def _sheet_text(server, href: str, depth: int = 0) -> str:
    """Fetch a stylesheet from the replay server and inline its @imports (relative URLs fixed)."""
    path = re.sub(r"^https?://127\.0\.0\.1:\d+", "", href)
    status, _, body = server.lookup(path)
    if status != 200:
        return ""
    text = cssm.absolutize_urls(decode_text(body), path)
    if depth > 3:
        return text

    def imp(m: re.Match) -> str:
        ref, media = m.group(1), m.group(2).strip()
        inner = _sheet_text(server, urljoin(path, ref), depth + 1)
        return f"@media {media} {{\n{inner}\n}}" if media else inner

    return re.sub(r"""@import\s+(?:url\(\s*)?["']?([^"')\s;]+)["']?\s*\)?\s*([^;]*);""", imp, text)


def prepare_reduction(chrome_engine, server, page_url: str, target_index: int) -> str | None:
    """Turn a replayed page into the reducer's starting document (target marked, CSS inlined)."""
    chrome_engine.load(page_url, settle=0.2)
    r = chrome_engine.eval(f"{MARK_JS}({int(target_index)})")
    if not r:
        return None
    css_parts = []
    for s in r["sheets"]:
        if "text" in s:
            t = cssm.absolutize_urls(s["text"], re.sub(r"^https?://127\.0\.0\.1:\d+", "", r["base"]))
        else:
            t = _sheet_text(server, s["href"])
        if s.get("media") and s["media"] not in ("all", ""):
            t = f"@media {s['media']} {{\n{t}\n}}"
        css_parts.append(t)
    root = ht.parse(r["html"])
    for n in list(root.elements()):
        if n.get("data-spotdiff-sheet") is not None or n.get("id") in ("spotdiff-normalise", "spotdiff-define"):
            if n.parent is not None:
                n.parent.children.remove(n)
    # Rewrite remaining absolute http(s) URLs (inline styles etc.) to local paths.
    markup = ht.serialize(root)
    markup = rewrite_urls(markup, "https://x/")
    root = ht.parse(markup)
    head = next((n for n in root.elements() if n.tag == "head"), None)
    style = ht.Node("style", [["id", CSS_ID]])
    style.append(ht.Node(None, text="\n" + "\n".join(css_parts) + "\n"))
    prelude = ht.parse(STYLE_TAG).children  # normalise style + custom-element definer
    if head is None:
        html_el = next(n for n in root.elements() if n.tag == "html")
        head = ht.Node("head")
        html_el.children.insert(0, head)
        head.parent = html_el
    head.children[0:0] = [*prelude, style]
    for n in (*prelude, style):
        n.parent = head
    if ht.find_attr(root, TARGET_ATTR) is None:
        return None
    return ht.serialize(root)


__all__ = ["capture", "fidelity", "prepare_reduction", "Capture", "compare"]
