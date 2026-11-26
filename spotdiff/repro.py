"""Reduce one root difference of a censused site to a standalone, verified repro."""
from __future__ import annotations

import gzip
import json
import time
from pathlib import Path

from . import css as cssm
from . import fontgen
from .geometry import box_delta, compare, diff_kind
from .pipeline import prepare_reduction
from .reduce import AXES, Doc, Oracle, Symptom, build_doc, reduce, standalone
from .snapshot import parse_mhtml

PRUNE_JS = r"""(function (sels) {
  return sels.map(s => { try { return !!document.querySelector(s); } catch (e) { return true; } });
})"""


def chrome_prune_hint(chrome, server):
    """Rules none of whose selectors could match the current document (state pseudo-classes
    stripped), plus @font-face and @keyframes (the normalisation disables both)."""

    def hint(doc: Doc):
        url = server.add_html("prune", doc.render())
        chrome.load(url)
        rules = [r for r in cssm.iter_rules(doc.rules) if r.children is None and r.raw is None]
        dead, ask, owners = [], [], []
        for r in rules:
            pre = r.prelude.strip()
            low = pre.lower()
            if low.startswith(("@font-face", "@keyframes", "@-webkit-keyframes", "@page",
                               "@counter-style", "@property", "@font-feature-values")):
                dead.append(r)
                continue
            if low.startswith("@"):
                continue
            sels = [cssm.matchable(s) for s in cssm.selectors(pre)]
            owners.append((r, len(ask), len(sels)))
            ask += sels
        if ask:
            res = chrome.eval(f"{PRUNE_JS}({json.dumps(ask)})")
            for r, start, n in owners:
                if not any(res[start:start + n]):
                    dead.append(r)
        return dead

    return hint


def measure_pair(chrome, ladybird, url):
    chrome.load(url, settle=0.3)
    a = chrome.geometry()
    ladybird.load(url, settle=0.3)
    b = ladybird.geometry()
    return a, b


def symptom_for(a, b, index: int) -> Symptom | None:
    kind = diff_kind(a.boxes[index], b.boxes[index])
    if kind == "none":
        return None
    d = box_delta(a.boxes[index], b.boxes[index])[AXES[kind]]
    return Symptom(kind, 1 if d > 0 else -1, round(d, 2))


def verify(chrome, ladybird, server, markup: str, symptom: Symptom, tol: float = 2.0) -> dict:
    """Fresh render of a final repro in both engines: does the symptom still hold?"""
    o = Oracle(chrome, ladybird, server, symptom, tol)
    url = server.add_html("verify", markup)
    c = o.measure(chrome, url)
    lb = o.measure(ladybird, url)
    ok = bool(c and lb and c["t"] and lb["t"] and c["h"] == lb["h"] and symptom.holds(c["t"], lb["t"], tol))
    return {"verified": ok, "chrome": c and c["t"], "ladybird": lb and lb["t"]}


def reduce_site_root(site_dir: Path, root_index: int, out_dir: Path, chrome, ladybird, server,
                     seconds: float = 1200, log=None) -> dict:
    """Reduce difference `root_index` (element index) of a censused site. Writes repro files."""
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    with gzip.open(site_dir / "snapshot.mhtml.gz", "rt", encoding="utf-8", errors="surrogateescape") as f:
        snap = parse_mhtml(f.read())
    server.snapshots.clear()
    server._cache.clear()
    url = server.add_snapshot(site_dir.name, snap)
    a, b = measure_pair(chrome, ladybird, url)
    info: dict = {"site": site_dir.name, "root": root_index}
    d = compare(a, b)
    if not d.comparable or root_index >= len(a.tags):
        info["status"] = "not-comparable"
        return info
    sym = symptom_for(a, b, root_index)
    if sym is None:
        info["status"] = "difference-gone"
        return info
    info["symptom"] = sym.__dict__
    info["tag"] = a.tags[root_index].split(" ", 1)[1]
    markup = prepare_reduction(chrome, server, url, root_index)
    if markup is None:
        info["status"] = "prepare-failed"
        return info
    oracle = Oracle(chrome, ladybird, server, sym)
    doc = build_doc(markup)
    if not oracle(doc.render()):
        info["status"] = "start-not-interesting"
        return info
    try:
        res = reduce(doc, oracle, seconds=seconds, log=log,
                     prune_hint=chrome_prune_hint(chrome, server))
    except ValueError:
        info["status"] = "start-not-interesting"
        return info
    final = standalone(res.markup, fontgen.PATH.read_bytes())
    v = verify(chrome, ladybird, server, final, sym)
    (out_dir / "repro.html").write_text(final)
    (out_dir / "reduced.html").write_text(res.markup)  # same, font by local path (smaller)
    chrome.load(server.add_html("shot", final))
    chrome.screenshot(out_dir / "chrome.png")
    ladybird.load(server.add_html("shot", final))
    ladybird.screenshot(out_dir / "ladybird.png")
    info.update(
        status="reduced" if res.complete else "partial",
        initial_bytes=res.initial_bytes, final_bytes=res.final_bytes,
        oracle_calls=res.oracle_calls, seconds=round(time.monotonic() - t0, 1),
        lb_failures=oracle.stats.lb_failures, passes=res.passes, **v,
    )
    (out_dir / "repro.json").write_text(json.dumps(info, indent=1))
    return info
