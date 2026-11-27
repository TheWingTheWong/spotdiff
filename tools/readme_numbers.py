"""Every number the README quotes, computed from results/, plus consistency checks.

    python3 tools/readme_numbers.py          # prints the numbers and fails if the audit is incomplete
"""
from __future__ import annotations

import csv
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

R = Path(__file__).resolve().parent.parent / "results"

# README themes -> the repros that show them (from the audit)
THEMES = {
    "curve-bbox (cluster members; README uses tools/svg_bbox_sites.py)": ["k461149e48b", "kc70847f5e3", "ke05fd5b240", "kc2133abbee", "ke5cbceca7f"],
    "ellipsis": ["k110151de6c", "kc49bfe3f7e", "kad9d2bd253"],
}


def main() -> int:
    s = json.loads((R / "summary.json").read_text())
    items = json.loads((R / "clusters.json").read_text())
    audit = list(csv.DictReader((R / "audit.csv").open()))
    sites = list(csv.DictReader((R / "sites.csv").open()))
    compared = {r["domain"] for r in sites if r["bucket"] in ("layout-match", "layout-differs")}
    real = {r["domain"] for r in sites if r["domain"] in compared and r["page_kind"] == "real"}

    def brand(d: str) -> str:
        """google.co.uk, google.com.br and google.com count once."""
        p = d.split(".")
        if len(p) >= 3 and len(p[-1]) == 2 and len(p[-2]) <= 3:
            return p[-3]
        return p[-2] if len(p) >= 2 else d

    groups: dict[str, list[dict]] = {}
    for e in items:
        groups.setdefault(e["group"], []).append(e)
    gvote = {g: Counter(e.get("vote") for e in m).most_common(1)[0][0] for g, m in groups.items()}
    gsites = {g: sorted({brand(x) for e in m for x in e["sites"] if x in real}) for g, m in groups.items()}

    print(f"compared {s['comparable']}  match {s['layout_match']} ({100 * s['layout_match_share']:.1f}%)")
    for t, r in s["sensitivity"].items():
        if t[0].isdigit():
            print(f"  tol {t}: {r['match']}/{r['sites']} = {100 * r['share']:.1f}%")
    fs = [r["share"] for r in s["fidelity_sensitivity"].values() if r["share"] is not None]
    print(f"  fidelity range {100 * min(fs):.1f}%..{100 * max(fs):.1f}%")
    a = s["sensitivity"]["area_share_thresholds"]["0.99"]
    print(f"  >=99% area: {a['at_least']}/{a['sites']} = {100 * a['share']:.1f}%")
    print(f"  median area of differing {100 * s['median_match_share_of_differing']:.1f}%")
    print(f"  control {s['control']}")
    print(f"  buckets {s['buckets']}  population {s['population']}  crawl-failed {s['crawl_failed']}")
    print(f"repros {len(items)}  groups {len(groups)}  votes(repros) {dict(Counter(e.get('vote') for e in items))}")
    print(f"  votes(groups) {dict(Counter(gvote.values()))}")
    print(f"  status {dict(Counter(e['status'] for e in items))}")
    print(f"  median bytes {statistics.median(e['final_bytes'] for e in items):.0f} "
          f"(from {statistics.median(e['initial_bytes'] for e in items) / 1000:.0f} KB)")
    print(f"  pixel-visible {dict(Counter((e.get('page_pixels') or {}).get('visible') for e in items))}")
    rp = s["real_pages"]
    print(f"real pages {rp['match']}/{rp['sites']} = {100 * rp['share']:.1f}%  (excluded error/stub {rp['excluded_error_or_stub']})"
          f"  >=50: {rp['min_elements_50']}  >=100: {rp['min_elements_100']}")
    print("largest groups (real compared pages, mirror domains merged):")
    for g in sorted(groups, key=lambda g: -len(gsites[g]))[:12]:
        e = groups[g][0]
        print(f"  {g} {len(gsites[g]):4d} sites  {gvote[g]:14s} <{e['tag']}> {e['symptom']['axis']} "
              f"{[x['id'] for x in groups[g]]}")
    ids = {e["id"] for e in items}
    by_id = {e["id"]: e for e in items}
    lb_bug = {by_id[r["repro"]]["group"] for r in audit if r["repro"] in ids and r["label"] == "ladybird-bug"}
    lb_only = {e["group"] for e in items if e["group"] in lb_bug and e.get("vote") == "ladybird-only"}
    for name, ks in THEMES.items():
        print(f"  theme {name}: {len({brand(x) for k in ks if k in by_id for x in by_id[k]['sites'] if x in real})} real sites")
    bugs = {r["bug"] for r in audit if r["repro"] in ids and r["label"] == "ladybird-bug"}
    print(f"distinct Ladybird bugs (audit bug column) {len(bugs)}: {sorted(bugs)}")
    print(f"distinct groups that look like Ladybird bugs {len(lb_bug)}; of those with a Ladybird-only vote {len(lb_only)}")
    votes = json.loads((R / "votes.json").read_text())
    dirs = {p.name for p in (R / "repros").iterdir() if p.is_dir()}
    extra = sorted((dirs | set(votes)) - ids)
    print(f"  extra repro dirs / votes not in clusters.json: {extra}")
    labels = Counter(r["label"] for r in audit if r["repro"] in ids)
    print(f"audit rows {len(audit)} (on published repros: {sum(r['repro'] in ids for r in audit)}) {dict(labels)}")
    stale = [r["repro"] for r in audit if r["repro"] not in ids and r["label"] != "harness-artifact"]
    lb = [e["id"] for e in items if e.get("vote") == "ladybird-only"]
    unaudited = [x for x in lb if x not in {r["repro"] for r in audit}]
    print(f"  stale rows {stale}\n  unaudited ladybird-only {unaudited}")
    return 1 if stale or unaudited or extra else 0


if __name__ == "__main__":
    sys.exit(main())
