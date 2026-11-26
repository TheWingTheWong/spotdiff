"""`spotdiff check <url>`: compare one page in Chrome and Ladybird and write an HTML report."""
from __future__ import annotations

import html
import json
import shutil
from pathlib import Path

from .census import classify_roots
from .engines import ChromeEngine, LadybirdEngine
from .geometry import compare
from .pipeline import capture, fidelity
from .replay import ReplayServer
from .repro import reduce_site_root

REPORT_CSS = """
body { font: 14px/1.45 system-ui, sans-serif; margin: 24px; color: #1d1d1f; background: #fafafa; }
h1 { font-size: 20px; margin: 0 0 4px; } .sub { color: #666; margin-bottom: 16px; }
.pair { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.shot { position: relative; border: 1px solid #ccc; background: #fff; }
.shot img { width: 100%; display: block; }
.shot .label { position: absolute; top: 6px; left: 6px; background: #000c; color: #fff;
  padding: 2px 8px; border-radius: 4px; font-size: 12px; }
.box { position: absolute; border: 2px solid #e5484d; background: #e5484d22; box-sizing: border-box; }
.box.ua { border-color: #8e8e93; background: #8e8e9322; }
table { border-collapse: collapse; margin-top: 18px; width: 100%; background: #fff; }
td, th { border: 1px solid #ddd; padding: 4px 8px; text-align: left; font-variant-numeric: tabular-nums; }
.ok { color: #1a7f37; font-weight: 600; } .bad { color: #cf222e; font-weight: 600; }
"""


def _boxes(roots: list[dict], which: str, vw: int, vh: int) -> str:
    out = []
    for r in roots:
        x, y, w, h = r[which]
        if y > vh or w <= 0 and h <= 0:
            continue
        cls = "box ua" if r["ua"] else "box"
        out.append(
            f'<div class="{cls}" title="{html.escape(r["tag"])} {r["kind"]} {r["delta"]}" '
            f'style="left:{100 * x / vw:.3f}%;top:{100 * y / vh:.3f}%;'
            f'width:{max(0.3, 100 * w / vw):.3f}%;height:{max(0.3, 100 * h / vh):.3f}%"></div>')
    return "".join(out)


def _origin(r: dict) -> str:
    from .cluster import visible

    o = r["ua"] or "author"
    return o if visible(r) else o + " (draws nothing)"


def write_report(out: Path, v: dict, vw: int = 1280, vh: int = 800) -> Path:
    roots = v.get("roots", [])
    verdict = v["bucket"]
    cls = "ok" if verdict == "layout-match" else "bad"
    rows = "".join(
        f"<tr><td>{r['index']}</td><td>&lt;{html.escape(r['tag'])}&gt;</td><td>{r['kind']}</td>"
        f"<td>{', '.join(f'{x:+g}' for x in r['delta'])}</td><td>{r['chrome']}</td>"
        f"<td>{r['ladybird']}</td><td>{_origin(r)}</td></tr>" for r in roots)
    repros = "".join(
        f'<li><a href="{html.escape(p)}">{html.escape(p)}</a></li>' for p in v.get("repros", []))
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>spotdiff: {html.escape(v['site'])}</title>
<style>{REPORT_CSS}</style></head><body>
<h1>{html.escape(v.get('final_url') or v['site'])}</h1>
<div class="sub">verdict: <span class="{cls}">{verdict}</span> &middot; snapshot fidelity {v.get('fidelity', '-')}
&middot; matching area {v.get('match_share', '-')} &middot; {v.get('elements', '-')} elements
&middot; {v.get('author_roots', 0)} author-CSS root differences, {len(roots) - v.get('author_roots', 0)} UA/widget
&middot; fonts normalised to SpotdiffBlock</div>
<div class="pair">
<div class="shot"><img src="chrome.png"><span class="label">Chrome</span>{_boxes(roots, 'chrome', vw, vh)}</div>
<div class="shot"><img src="ladybird.png"><span class="label">Ladybird</span>{_boxes(roots, 'ladybird', vw, vh)}</div>
</div>
<table><tr><th>#</th><th>element</th><th>axis</th><th>&Delta;x, &Delta;y, &Delta;w, &Delta;h (px)</th>
<th>Chrome box</th><th>Ladybird box</th><th>origin</th></tr>{rows}</table>
{'<h2>Reduced repros</h2><ul>' + repros + '</ul>' if repros else ''}
</body></html>"""
    p = out / "report.html"
    p.write_text(page)
    return p


def check(target: str, out: Path, reduce: int = 0, seconds: float = 600, log=print) -> dict:
    from . import census

    out.mkdir(parents=True, exist_ok=True)
    site = target.split("://", 1)[-1].split("/", 1)[0] or "page"
    site_dir = out / "site"
    if site_dir.exists():
        shutil.rmtree(site_dir)
    site_dir.mkdir()
    ce, le, server = ChromeEngine(), LadybirdEngine(), ReplayServer()
    try:
        ua_path = Path(__file__).parent / "assets" / "ua-baseline.json"
        ua = json.loads(ua_path.read_text()) if ua_path.exists() else {}
        ua_differs = {k for k, r in ua.items() if r.get("differs")}
        v = census.process_site(target, site_dir, ce, le, server, ua_differs)
        v["site"] = site
        for f in ("chrome.png", "ladybird.png"):
            if (site_dir / f).exists():
                shutil.copy(site_dir / f, out / f)
        repros = []
        if reduce and v.get("roots"):
            author = [r for r in v["roots"] if not r["ua"]][:reduce]
            for r in author:
                d = out / f"repro-{r['index']}"
                log(f"reducing <{r['tag']}> {r['kind']} difference (element {r['index']})...")
                info = reduce_site_root(site_dir, r["index"], d, ce, le, server, seconds=seconds)
                log(f"  {info.get('status')}: {info.get('initial_bytes', '-')} -> "
                    f"{info.get('final_bytes', '-')} bytes, verified={info.get('verified')}")
                if (d / "repro.html").exists():
                    repros.append(f"{d.name}/repro.html")
        v["repros"] = repros
        (out / "verdict.json").write_text(json.dumps(v, indent=1))
        write_report(out, v)
        return v
    finally:
        for x in (ce, le, server):
            try:
                x.close()
            except Exception:
                pass


__all__ = ["check", "write_report", "fidelity", "compare", "classify_roots"]
