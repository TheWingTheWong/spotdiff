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


def author_roots(v: dict, tol: float) -> int | None:
    """Root differences not attributable to UA defaults, recomputed from stored geometry.
    One definition for every number in the report (UA status by tag: UA_TAGS)."""
    d = Path(v["_dir"])
    try:
        a, b = load_geom(d / "chrome.json.gz"), load_geom(d / "ladybird.json.gz")
    except (FileNotFoundError, OSError):
        return None
    diff = compare(a, b, tol)
    if not diff.comparable:
        return None
    return sum(1 for i in diff.roots if a.tags[i].split(" ", 1)[1] not in UA_TAGS)


def final_bucket(v: dict) -> str:
    """The bucket used in the report. Precedence: crawl/harness failure, Ladybird crash/timeout,
    unstable rendering, different DOM trees, unfaithful snapshot, then the layout verdict
    (no author-CSS root difference at 2 px = match)."""
    b = v["bucket"]
    if b == "crawl-failed":
        return "harness-error" if v.get("error", "").startswith("internal:") else "crawl-failed"
    if b in ("ladybird-crash", "ladybird-timeout", "render-unstable", "not-html"):
        return b
    if v.get("dom"):
        return "dom-differs"
    if v.get("fidelity", 0) < FIDELITY_MIN:
        return "snapshot-unfaithful"
    n = v.get("_roots", {}).get("2.0")
    if n is None:
        return "dom-differs" if v.get("dom") else b
    return "layout-match" if n == 0 else "layout-differs"


def annotate(verdicts: list[dict]) -> None:
    for v in verdicts:
        if v["bucket"] in ("layout-match", "layout-differs", "snapshot-unfaithful"):
            v["_roots"] = {str(t): author_roots(v, t) for t in (1.0, 2.0, 5.0)}
        v["final"] = final_bucket(v)


def sensitivity(verdicts: list[dict]) -> dict:
    """Share of compared sites with no author root differences, per tolerance."""
    res = {}
    comparable = [v for v in verdicts if v["final"] in ("layout-match", "layout-differs")]
    for tol in ("1.0", "2.0", "5.0"):
        match = sum(1 for v in comparable if v["_roots"][tol] == 0)
        res[tol] = {"sites": len(comparable), "match": match,
                    "share": round(match / len(comparable), 4) if comparable else None}
    shares = {}
    for thr in (0.95, 0.99, 0.999):
        ok = sum(1 for v in comparable if v.get("match_share", 0) >= thr)
        shares[str(thr)] = {"sites": len(comparable), "at_least": ok,
                            "share": round(ok / len(comparable), 4) if comparable else None}
    res["area_share_thresholds"] = shares
    return res


def layout_verdict(v: dict) -> str | None:
    """match/differs for any site whose engines were compared (also unfaithful snapshots)."""
    n = (v.get("_roots") or {}).get("2.0")
    if n is None or v.get("final") in ("render-unstable", "dom-differs", "ladybird-timeout",
                                       "ladybird-crash", "harness-error", "crawl-failed"):
        return None
    return "layout-match" if n == 0 else "layout-differs"


def fidelity_sensitivity(pop: list[dict]) -> dict:
    out = {}
    for thr in (0.0, 0.8, 0.9, 0.95, 0.99):
        comp = [v for v in pop if layout_verdict(v) and v.get("fidelity", 0) >= thr]
        m = sum(1 for v in comp if layout_verdict(v) == "layout-match")
        out[str(thr)] = {"comparable": len(comp), "match": m,
                         "share": round(m / len(comp), 4) if comp else None}
    return out


def summarize(run: Path, top: int = 1000) -> dict:
    verdicts = [v for v in load_verdicts(run) if v.get("rank", 10**9) <= top]
    if not verdicts:
        raise SystemExit(f"no census data in {run}/sites: run `spotdiff census` first "
                         "(the published results/ are left untouched)")
    annotate(verdicts)
    # The census population: every domain in the Tranco top `top` that served a page.
    pop = [v for v in verdicts if v["final"] != "crawl-failed"]
    counts = Counter(v["final"] for v in pop)
    comparable = [v for v in pop if v["final"] in ("layout-match", "layout-differs")]
    matches = [v for v in comparable if v["final"] == "layout-match"]
    differing = [v for v in comparable if v["final"] == "layout-differs"]
    control = [v["control"] for v in verdicts if "control" in v]
    extra = run / "control.json"
    if extra.exists():
        control += json.loads(extra.read_text())
    s = {
        "meta": json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {},
        "domains": top,
        "sites_attempted": len(verdicts),
        "missing": top - len(verdicts),
        "crawl_failed": len(verdicts) - len(pop),
        "population": len(pop),
        "buckets": {b: counts.get(b, 0) for b in FINAL_BUCKETS},
        "comparable": len(comparable),
        "layout_match": len(matches),
        "layout_match_share": round(len(matches) / len(comparable), 4) if comparable else None,
        "definition": "layout-match = no root box difference larger than the tolerance (2 px) "
                      "outside UA-styled elements (UA_TAGS), after fonts are normalised",
        "fidelity_min": FIDELITY_MIN, "tolerance_px": TOL,
        "median_match_share_of_differing": round(statistics.median(
            [v["match_share"] for v in differing]), 4) if differing else None,
        "control": {
            "sites": len(control),
            "tolerance_px": TOL,
            "chrome_vs_chrome_no_difference": sum(1 for c in control if c["chrome_vs_chrome"]["roots"] == 0
                                                  and c["chrome_vs_chrome"]["comparable"]),
            "ladybird_vs_ladybird_no_difference": sum(1 for c in control if c["ladybird_vs_ladybird"]["roots"] == 0
                                                      and c["ladybird_vs_ladybird"]["comparable"]),
        },
        "sensitivity": sensitivity(pop),
        "fidelity_sensitivity": fidelity_sensitivity(pop),
        "ua_baseline": json.loads((run / "ua-baseline.json").read_text())
        if (run / "ua-baseline.json").exists() else {},
    }
    return s, verdicts


FINAL_BUCKETS = ["layout-match", "layout-differs", "snapshot-unfaithful", "not-html", "dom-differs",
                 "render-unstable", "ladybird-timeout", "ladybird-crash", "harness-error"]


def sites_csv(verdicts: list[dict]) -> str:
    import csv
    import io
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["rank", "domain", "bucket", "fidelity", "match_share", "author_roots_1px",
                "author_roots_2px", "author_roots_5px", "elements", "seconds", "error"])
    for v in sorted(verdicts, key=lambda v: v.get("rank", 0)):
        r = v.get("_roots") or {}
        w.writerow([v.get("rank"), v["site"], v["final"], v.get("fidelity", ""), v.get("match_share", ""),
                    r.get("1.0", ""), r.get("2.0", ""), r.get("5.0", ""), v.get("elements", ""),
                    v.get("seconds", ""), (v.get("error") or v.get("dom") or "")[:120]])
    return out.getvalue()

def write(run: Path, out: Path, top: int = 1000) -> dict:
    s, verdicts = summarize(run, top)
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(json.dumps(s, indent=1))
    (out / "sites.csv").write_text(sites_csv(verdicts))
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
    lines = [f"| Outcome | Sites | Share of the {pop} |", "|---|---:|---:|"]
    names = {"layout-match": "No root box difference over 2 px (native form widgets excluded)",
             "layout-differs": "At least one root box difference over 2 px",
             "snapshot-unfaithful": "Frozen copy did not match the live page (excluded)",
             "not-html": "The site served an XML or other non-HTML document (excluded)",
             "dom-differs": "Parsers built different DOM trees from the same bytes (excluded)",
             "render-unstable": "Layout kept changing between measurements (excluded)",
             "ladybird-timeout": "Ladybird timed out or a content process hung (excluded)",
             "ladybird-crash": "Ladybird's WebDriver process died (excluded)",
             "harness-error": "Harness error after one retry (excluded)"}
    for k, label in names.items():
        lines.append(f"| {label} | {b.get(k, 0)} | {100 * b.get(k, 0) / pop:.1f}% |")
    lines.append(f"| **Total**: the Tranco top {s['domains']:,} domains that served a page | **{pop}** | |")
    lines.append(f"| *(not in the total: domains that did not serve a page)* | *{s['crawl_failed']}* | |")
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
