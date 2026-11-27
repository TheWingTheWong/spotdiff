"""Static gallery of reduced repros: one card per distinct difference, plus an index page."""
from __future__ import annotations

import html
import json
import re
import shutil
from pathlib import Path

from . import htmltree as ht
from .reduce import CSS_ID, TARGET_ATTR

CARD_CSS = """
:root { --ink: #0b0b0b; --ink2: #52514e; --line: #e4e3df; --bg: #fcfcfb; --chrome: #2a78d6; --lb: #eb6834; }
* { box-sizing: border-box; }
body { margin: 0; font: 14px/1.5 -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; color: var(--ink); background: var(--bg); }
main { max-width: 1180px; margin: 0 auto; padding: 28px 20px 60px; }
h1 { font-size: 26px; margin: 0 0 6px; } h2 { font-size: 17px; margin: 0 0 4px; }
.lede { color: var(--ink2); max-width: 820px; margin: 0 0 22px; }
.stats { display: flex; gap: 28px; flex-wrap: wrap; margin: 0 0 26px; }
.stat b { display: block; font-size: 28px; line-height: 1.1; } .stat span { color: var(--ink2); font-size: 12.5px; }
.card { border: 1px solid var(--line); border-radius: 10px; background: #fff; padding: 16px 18px; margin: 0 0 18px; }
.meta { color: var(--ink2); font-size: 12.5px; margin-bottom: 10px; }
.grid { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr); gap: 16px; align-items: start; }
pre { margin: 0; background: #f6f6f4; border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px;
  font: 12px/1.45 ui-monospace, SFMono-Regular, Menlo, monospace; white-space: pre-wrap; word-break: break-all; max-height: 360px; overflow: auto; }
.shots { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.shot { border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }
.shot .crop { position: relative; height: 200px; background-repeat: no-repeat; background-color: #fff; }
.shot .tag { font-size: 12px; padding: 4px 8px; border-top: 1px solid var(--line); color: var(--ink2); }
.shot .tag b { color: var(--ink); }
.box { position: absolute; border: 2px solid; pointer-events: none; }
.box.c { border-color: var(--chrome); } .box.l { border-color: var(--lb); border-style: dashed; }
.pill { display: inline-block; padding: 0 7px; border-radius: 9px; font-size: 11.5px; border: 1px solid var(--line); margin-right: 6px; }
a { color: var(--chrome); }
"""


def repro_source(markup: str) -> str:
    """The interesting part of a repro: its CSS and its <body>, without our prelude."""
    root = ht.parse(markup)
    css = ""
    for n in root.elements():
        if n.tag == "style" and n.get("id") == CSS_ID:
            css = ht.text_content(n).strip()
    body = next((n for n in root.elements() if n.tag == "body"), None)
    inner = "".join(ht.serialize(c) for c in body.children) if body else ""
    inner = re.sub(r">\s*<", ">\n<", inner).strip()
    inner = inner.replace(f" {TARGET_ATTR}", f" {TARGET_ATTR}")
    out = []
    if css:
        out.append("<style>\n" + css + "\n</style>")
    out.append(inner)
    return "\n".join(out)


def _crop(img: str, box_c, box_l, label: str, cls: str, vw: int = 1280) -> str:
    x0 = min(box_c[0], box_l[0])
    y0 = min(box_c[1], box_l[1])
    x1 = max(box_c[0] + box_c[2], box_l[0] + box_l[2])
    y1 = max(box_c[1] + box_c[3], box_l[1] + box_l[3])
    # show a 520x200 window (in page px) centred on the union of both boxes, scaled to fit 100%
    win_w, win_h = max(260, (x1 - x0) + 120), 200
    scale = 1.0
    if win_w > 560:
        scale = 560 / win_w
    ox = max(0, (x0 + x1) / 2 - win_w / 2)
    oy = max(0, (y0 + y1) / 2 - win_h / scale / 2)
    mine = box_c if cls == "c" else box_l

    def pos(b, k):
        return (f'<div class="box {k}" style="left:{(b[0] - ox) * scale:.1f}px;top:{(b[1] - oy) * scale:.1f}px;'
                f'width:{max(2, b[2] * scale):.1f}px;height:{max(2, b[3] * scale):.1f}px"></div>')

    return (f'<div class="shot"><div class="crop" style="background-image:url({img});'
            f'background-size:{vw * scale:.0f}px auto;background-position:-{ox * scale:.1f}px -{oy * scale:.1f}px">'
            f'{pos(mine, cls)}</div><div class="tag"><b>{label}</b> &middot; target box '
            f'{", ".join(f"{round(v, 1):g}" for v in mine)}</div></div>')


def headline(info: dict) -> str:
    c, l = info.get("chrome"), info.get("ladybird")
    sym = info.get("symptom", {})
    axis = sym.get("axis", "?")
    i = {"x": 0, "y": 1, "width": 2, "height": 3}.get(axis, 0)
    tag = info.get("tag", "?")
    if c and l:
        return f"&lt;{html.escape(tag)}&gt; {axis}: Chrome {round(c[i], 1):g}px, Ladybird {round(l[i], 1):g}px"
    return f"&lt;{html.escape(tag)}&gt; {axis} differs by {sym.get('delta')}px"


def card(cid: str, info: dict, sites: list[str], src: str, rel: str, label: str = "") -> str:
    c, l = info.get("chrome") or [0, 0, 0, 0], info.get("ladybird") or [0, 0, 0, 0]
    shots = (_crop(f"{rel}/chrome.png", c, l, "Chrome, repro", "c")
             + _crop(f"{rel}/ladybird.png", c, l, "Ladybird, repro", "l"))
    ss = info.get("site_shots") or {}
    if all("box" in ss.get(k, {}) for k in ("chrome", "ladybird")):
        sc = list(ss["chrome"]["box"])
        sl = list(ss["ladybird"]["box"])
        sc[1] -= ss["chrome"]["scroll_y"]
        sl[1] -= ss["ladybird"]["scroll_y"]
        shots += (_crop(f"{rel}/site-chrome.png", sc, sl, f"Chrome, {info.get('site', '')}", "c")
                  + _crop(f"{rel}/site-ladybird.png", sc, sl, f"Ladybird, {info.get('site', '')}", "l"))
    site_list = ", ".join(html.escape(s) for s in sites[:8]) + (f" and {len(sites) - 8} more" if len(sites) > 8 else "")
    lab = f'<span class="pill">{html.escape(label)}</span>' if label else ""
    return f"""<section class="card" id="{cid}">
<h2>{headline(info)}</h2>
<div class="meta">{lab}{cid} &middot; seen on {len(sites)} site{'s' if len(sites) != 1 else ''} ({site_list}) &middot;
reduced from {info.get('initial_bytes', 0):,} to {info.get('final_bytes', 0):,} bytes in {info.get('seconds', 0):g}s,
{info.get('oracle_calls', 0)} two-engine renders &middot; <a href="{rel}/repro.html">repro.html</a></div>
<div class="grid"><pre>{html.escape(src)}</pre><div class="shots">{shots}</div></div>
</section>"""


def build(clusters: list[dict], out: Path, title: str, lede: str, stats: list[tuple[str, str]]) -> Path:
    """clusters: [{id, dir, info, sites, label}] already ordered. Copies repro files into out/."""
    out.mkdir(parents=True, exist_ok=True)
    cards = []
    for c in clusters:
        dst = out / "repros" / c["id"]
        dst.mkdir(parents=True, exist_ok=True)
        for f in ("repro.html", "chrome.png", "ladybird.png", "repro.json", "site-chrome.png",
                  "site-ladybird.png"):
            if (Path(c["dir"]) / f).exists():
                shutil.copy(Path(c["dir"]) / f, dst / f)
        src = repro_source((Path(c["dir"]) / "reduced.html").read_text())
        cards.append(card(c["id"], c["info"], c["sites"], src, f"repros/{c['id']}", c.get("label", "")))
    stat_html = "".join(f'<div class="stat"><b>{html.escape(v)}</b><span>{html.escape(k)}</span></div>'
                        for k, v in stats)
    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>
<style>{CARD_CSS}</style></head><body><main>
<h1>{html.escape(title)}</h1><p class="lede">{lede}</p>
<div class="stats">{stat_html}</div>
{''.join(cards)}
</main></body></html>"""
    p = out / "index.html"
    p.write_text(page)
    return p


def load_cluster_dirs(repro_root: Path) -> list[dict]:
    out = []
    for rf in sorted(repro_root.glob("k*/result.json")):
        r = json.loads(rf.read_text())
        res = r.get("result") or {}
        if res.get("status") not in ("reduced", "partial") or not res.get("verified"):
            continue
        info = json.loads((rf.parent / "repro.json").read_text())
        out.append({"id": rf.parent.name, "dir": str(rf.parent), "info": info, "sites": r["members"],
                    "key": r["key"]})
    return out


VOTE_LABEL = {
    "ladybird-only": "Ladybird is the odd one out (Chrome, Firefox and WebKit agree)",
    "chrome-only": "Chrome is the odd one out (Ladybird, Firefox and WebKit agree)",
    "split": "engines disagree among themselves",
    "unknown": "not voted",
}


def _site_crop(rel: str, eng: str, crop: dict, label: str) -> str:
    x, y, w, h = crop["box"]
    cls = "c" if eng == "chrome" else "l"
    return (f'<div class="shot"><div class="crop" style="height:auto;aspect-ratio:1280/420;'
            f'background-image:url({rel}/site-{eng}.jpg);background-size:100% auto;">'
            f'<div class="box {cls}" style="left:{100 * x / 1280:.2f}%;top:{100 * y / 420:.2f}%;'
            f'width:{max(0.4, 100 * w / 1280):.2f}%;height:{max(0.6, 100 * h / 420):.2f}%"></div></div>'
            f'<div class="tag"><b>{html.escape(label)}</b></div></div>')


def entry_card(e: dict, repro_dir: Path, rel: str) -> str:
    src = repro_source((repro_dir / "repro.html").read_text())
    src = re.sub(r"url\(data:font/ttf;base64,[^)]*\)", "url(SpotdiffBlock.ttf)", src)
    src = re.sub(r"(data:[a-z+/.-]+;base64,)[A-Za-z0-9+/=]{60,}", r"\1…", src)
    info = {"chrome": e["chrome"], "ladybird": e["ladybird"], "symptom": e["symptom"], "tag": e["tag"]}
    c, l = e["chrome"] or [0, 0, 0, 0], e["ladybird"] or [0, 0, 0, 0]
    shots = (_crop(f"{rel}/chrome.png", c, l, "Chrome, repro", "c")
             + _crop(f"{rel}/ladybird.png", c, l, "Ladybird, repro", "l"))
    crops = e.get("crops") or {}
    if "chrome" in crops and "ladybird" in crops:
        shots += (_site_crop(rel, "chrome", crops["chrome"], f"Chrome on {e['site']} (frozen, block font)")
                  + _site_crop(rel, "ladybird", crops["ladybird"], f"Ladybird on {e['site']}"))
    sites = e["sites"]
    site_list = ", ".join(html.escape(x) for x in sites[:6]) + (f" +{len(sites) - 6}" if len(sites) > 6 else "")
    pills = f'<span class="pill">{html.escape(VOTE_LABEL.get(e.get("vote", "unknown"), ""))}</span>'
    if e.get("status") == "partial":
        pills += '<span class="pill">partial reduction (time cap reached)</span>'
    if e.get("quirks"):
        pills += '<span class="pill">quirks mode (the site has no doctype)</span>'
    px = e.get("page_pixels")
    if px is not None:
        pills += ('<span class="pill">on the site, this area looks different</span>' if px["visible"]
                  else '<span class="pill">on the site, this area looks the same</span>')
    also = ""
    if e.get("also"):
        links = ", ".join(f'<a href="repros/{x}/repro.html">{x}</a>' for x in e["also"])
        also = f" &middot; same difference, other repros: {links}"
    return f"""<section class="card" id="{e['id']}">
<h2>{headline(info)}</h2>
<div class="meta">{pills}<br>seen on {len(sites)} site{'s' if len(sites) != 1 else ''} ({site_list}) &middot;
reduced from {e.get('initial_bytes') or 0:,} to {e.get('final_bytes') or 0:,} bytes in {e.get('seconds') or 0:g} s with
{e.get('oracle_calls') or 0} two-engine renders &middot; <a href="{rel}/repro.html">repro.html</a>{also}</div>
<div class="grid"><pre>{html.escape(src)}</pre><div class="shots">{shots}</div></div>
</section>"""


def build_site(results: Path, site: Path, title: str, lede: str, stats: list[tuple[str, str]],
               order: list[dict]) -> Path:
    site.mkdir(parents=True, exist_ok=True)
    cards = "".join(entry_card(e, results / "repros" / e["id"], f"repros/{e['id']}") for e in order)
    stat_html = "".join(f'<div class="stat"><b>{html.escape(v)}</b><span>{html.escape(k)}</span></div>'
                        for k, v in stats)
    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>
<style>{CARD_CSS}</style></head><body><main>
<h1>{html.escape(title)}</h1><p class="lede">{lede}</p>
<div class="stats">{stat_html}</div>
{cards}
</main></body></html>"""
    p = site / "index.html"
    p.write_text(page)
    return p
