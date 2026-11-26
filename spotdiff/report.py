"""Aggregate a census run (and its repros) into results/summary.json and markdown tables.

Everything is recomputed from the stored per-site geometry, so the metrics can be audited and
re-derived without crawling again.
"""
from __future__ import annotations

import json
import statistics
from collections import Counter
from pathlib import Path

from .baseline import ALWAYS_UA
from .census import BUCKETS, FIDELITY_MIN, MATCH_SHARE_MIN, TOL, load_geom
from .geometry import compare

# Tags whose default rendering differs in the UA baseline; used for the sensitivity rows, where
# per-element style keys are not available.
UA_TAGS = ALWAYS_UA | {"ruby", "rt", "wbr", "marquee", "object", "embed", "audio"}


def load_verdicts(run: Path) -> list[dict]:
    out = []
    for vf in sorted((run / "sites").glob("*/verdict.json")):
        v = json.loads(vf.read_text())
        v["_dir"] = str(vf.parent)
        out.append(v)
    out.sort(key=lambda v: v.get("rank", 10**9))
    return out


def sensitivity(verdicts: list[dict]) -> dict:
    """Share of comparable sites with no author root differences, per tolerance."""
    res = {}
    comparable = [v for v in verdicts if v["bucket"] in ("layout-match", "layout-differs")]
    for tol in (1.0, 2.0, 5.0):
        match = 0
        n = 0
        for v in comparable:
            d = Path(v["_dir"])
            try:
                a, b = load_geom(d / "chrome.json.gz"), load_geom(d / "ladybird.json.gz")
            except FileNotFoundError:
                continue
            diff = compare(a, b, tol)
            author = [i for i in diff.roots if a.tags[i].split(" ", 1)[1] not in UA_TAGS]
            n += 1
            match += not author
        res[str(tol)] = {"sites": n, "match": match, "share": round(match / n, 4) if n else None}
    shares = {}
    for thr in (0.95, 0.99, 0.999):
        ok = sum(1 for v in comparable if v.get("match_share", 0) >= thr)
        shares[str(thr)] = {"sites": len(comparable), "at_least": ok,
                            "share": round(ok / len(comparable), 4) if comparable else None}
    res["area_share_thresholds"] = shares
    return res


def layout_verdict(v: dict) -> str | None:
    """match/differs for any site whose engines were compared (also unfaithful snapshots)."""
    if "match_share" not in v or v.get("bucket") in ("render-unstable", "dom-differs"):
        return None
    return "layout-match" if not v.get("author_roots") and v["match_share"] >= MATCH_SHARE_MIN else "layout-differs"


def fidelity_sensitivity(pop: list[dict]) -> dict:
    out = {}
    for thr in (0.0, 0.8, 0.9, 0.95, 0.99):
        comp = [v for v in pop if layout_verdict(v) and v.get("fidelity", 0) >= thr]
        m = sum(1 for v in comp if layout_verdict(v) == "layout-match")
        out[str(thr)] = {"comparable": len(comp), "match": m,
                         "share": round(m / len(comp), 4) if comp else None}
    return out


def summarize(run: Path, first_n: int = 1000) -> dict:
    verdicts = load_verdicts(run)
    loaded = [v for v in verdicts if v["bucket"] != "crawl-failed"]
    # The census population: the first `first_n` sites (by Tranco rank) that served a page.
    pop = loaded[:first_n]
    counts = Counter(v["bucket"] for v in pop)
    comparable = [v for v in pop if v["bucket"] in ("layout-match", "layout-differs")]
    matches = [v for v in comparable if v["bucket"] == "layout-match"]
    control = [v["control"] for v in verdicts if "control" in v]
    s = {
        "meta": json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {},
        "sites_attempted": len(verdicts[: verdicts.index(pop[-1]) + 1]) if pop else 0,
        "population": len(pop),
        "buckets": {b: counts.get(b, 0) for b in BUCKETS if b != "crawl-failed"},
        "crawl_failed_before_population_filled": sum(
            1 for v in verdicts[: verdicts.index(pop[-1]) + 1] if v["bucket"] == "crawl-failed") if pop else 0,
        "comparable": len(comparable),
        "layout_match": len(matches),
        "layout_match_share": round(len(matches) / len(comparable), 4) if comparable else None,
        "fidelity_min": FIDELITY_MIN, "tolerance_px": TOL, "match_share_min": MATCH_SHARE_MIN,
        "median_match_share_of_differing": round(statistics.median(
            [v["match_share"] for v in comparable if v["bucket"] == "layout-differs"]), 4)
        if len(comparable) > len(matches) else None,
        "median_author_roots_of_differing": statistics.median(
            [v.get("roots_total", 0) for v in comparable if v["bucket"] == "layout-differs"])
        if len(comparable) > len(matches) else None,
        "control": {
            "sites": len(control),
            "chrome_vs_chrome_exact": sum(1 for c in control if c["chrome_vs_chrome"]["roots"] == 0
                                          and c["chrome_vs_chrome"]["comparable"]),
            "ladybird_vs_ladybird_exact": sum(1 for c in control if c["ladybird_vs_ladybird"]["roots"] == 0
                                              and c["ladybird_vs_ladybird"]["comparable"]),
        },
        "sensitivity": sensitivity(pop),
        "fidelity_sensitivity": fidelity_sensitivity(pop),
        "ua_baseline": json.loads((run / "ua-baseline.json").read_text())
        if (run / "ua-baseline.json").exists() else {},
    }
    from .cluster import visible
    vis_match = [v for v in comparable
                 if not any(not r.get("ua") and visible(r) for r in v.get("roots", []))
                 and v.get("match_share", 0) >= MATCH_SHARE_MIN]
    s["visually_equivalent"] = len(vis_match)
    s["visually_equivalent_share"] = round(len(vis_match) / len(comparable), 4) if comparable else None
    roots = Counter()
    for v in comparable:
        for r in v.get("roots", []):
            if not r.get("ua"):
                roots[r["tag"]] += 1
    s["author_root_tags"] = roots.most_common(20)
    return s


def write(run: Path, out: Path, first_n: int = 1000) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    s = summarize(run, first_n)
    (out / "summary.json").write_text(json.dumps(s, indent=1))
    return s


AXIS = {"x": 0, "y": 1, "width": 2, "height": 3}


def vote(entry: dict, tol: float = 2.0) -> str:
    """Who is the odd engine out on the symptom's axis, given Chrome, Ladybird, Firefox, WebKit.

    ladybird-only: Firefox and WebKit both agree with Chrome (within tol) -> likely a Ladybird bug
    chrome-only:   Firefox and WebKit both agree with Ladybird -> Chrome is the outlier
    split:         anything else (engines disagree among themselves)
    """
    i = AXIS[entry["symptom"]["axis"]]
    c, l, f, w = (entry.get(k) for k in ("chrome", "ladybird", "firefox", "webkit"))
    if not all((c, l, f, w)):
        return "unknown"

    # Firefox rounds the block font's line height up by about 1 px, which adds up over lines,
    # so "agrees" allows a quarter of the Chrome-Ladybird gap on top of the fixed tolerance.
    slack = max(tol, 0.25 * abs(l[i] - c[i]))

    def near(a, b):
        return abs(a[i] - b[i]) <= slack

    if abs(l[i] - c[i]) <= tol:
        return "split"
    if near(f, c) and near(w, c):
        return "ladybird-only"
    if near(f, l) and near(w, l):
        return "chrome-only"
    return "split"


def markdown(s: dict) -> str:
    """Tables for the README, all numbers from summary.json."""
    b = s["buckets"]
    pop = s["population"]
    lines = ["| Outcome | Sites | Share |", "|---|---:|---:|"]
    names = {"layout-match": "Every box within 2 px of Chrome", "layout-differs": "At least one box differs",
             "render-unstable": "Layout kept changing between measurements (excluded)",
             "snapshot-unfaithful": "Frozen copy did not match the live page (excluded)",
             "dom-differs": "Parsers built different DOM trees from the same bytes",
             "ladybird-crash": "Ladybird crashed", "ladybird-timeout": "Ladybird timed out"}
    for k, label in names.items():
        lines.append(f"| {label} | {b.get(k, 0)} | {100 * b.get(k, 0) / pop:.1f}% |")
    lines.append(f"| **Total** (first {pop} Tranco sites that served a page) | **{pop}** | |")
    sens = s["sensitivity"]
    lines += ["", "| Tolerance | Sites with no author-CSS difference |", "|---|---:|"]
    for tol in ("1.0", "2.0", "5.0"):
        r = sens[tol]
        lines.append(f"| {float(tol):g} px | {r['match']} of {r['sites']} ({100 * (r['share'] or 0):.1f}%) |")
    fs = s["fidelity_sensitivity"]
    lines += ["", "| Snapshot fidelity threshold | Sites compared | Layout matches |", "|---|---:|---:|"]
    for thr, r in fs.items():
        lines.append(f"| {thr} | {r['comparable']} | {r['match']} ({100 * (r['share'] or 0):.1f}%) |")
    return "\n".join(lines) + "\n"
