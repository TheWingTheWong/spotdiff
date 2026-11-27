"""spotdiff command line."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def cmd_census(a) -> int:
    from . import census

    sites = [s.strip() for s in Path(a.sites).read_text().split() if s.strip()]
    if a.start:
        sites = sites[a.start:]
    k, n = (int(x) for x in a.shard.split("/"))
    census.run(sites, Path(a.run), control_first=a.control, limit=a.limit,
               log=lambda m: print(m, flush=True), shard=(k, n))
    return 0


def cmd_check(a) -> int:
    from .check import check

    out = Path(a.out)
    v = check(a.url, out, reduce=a.reduce, seconds=a.seconds)
    print(f"{v.get('final_url') or a.url}")
    print(f"  verdict      {v['bucket']}")
    for k in ("fidelity", "match_share", "elements", "author_roots"):
        if k in v:
            print(f"  {k:12s} {v[k]}")
    for r in v.get("roots", [])[:8]:
        from .cluster import visible
        origin = (r["ua"] or "author") + ("" if visible(r) else ", draws nothing")
        dx, dy, dw, dh = r["delta"]
        print(f"  <{r['tag']}> differs in {r['kind']:6s} (Ladybird minus Chrome: x {dx:+g}, y {dy:+g}, "
              f"w {dw:+g}, h {dh:+g} px; {origin})")
    print(f"  report       {out / 'report.html'}")
    return 0 if v["bucket"] == "layout-match" else 1


def cmd_baseline(a) -> int:
    import json

    from . import baseline
    from .engines import ChromeEngine, LadybirdEngine
    from .replay import ReplayServer

    ce, le, srv = ChromeEngine(), LadybirdEngine(), ReplayServer()
    try:
        res = baseline.run(ce, le, srv)
    finally:
        ce.close(), le.close(), srv.close()
    Path(a.out).write_text(json.dumps(res, indent=1))
    for k, r in res.items():
        if r["differs"]:
            print(f"{k:18s} {r['kind']:8s} chrome={r.get('chrome')} ladybird={r.get('ladybird')}")
    return 0


def cmd_reduce_all(a) -> int:
    from .repro import reduce_all

    reduce_all(Path(a.run), Path(a.out or Path(a.run) / "repros"), seconds=a.seconds,
               max_clusters=a.limit, min_sites=a.min_sites, log=lambda m: print(m, flush=True),
               shard=tuple(int(x) for x in a.shard.split("/")),
               only=set(a.only.split(",")) if a.only else None)
    return 0


def cmd_report(a) -> int:
    import json

    from . import charts, gallery, report

    run, out = Path(a.run), Path(a.out)
    s = report.write(run, out, top=a.top)
    b = s["buckets"]
    (out / "buckets.svg").write_text(charts.hbars(
        [("Layout matches Chrome", b["layout-match"], ""),
         ("Layout differs", b["layout-differs"], ""),
         ("Snapshot not faithful", b["snapshot-unfaithful"], "excluded"),
         ("Layout never settled", b["render-unstable"], "excluded"),
         ("Not an HTML document", b["not-html"], "excluded"),
         ("Parsers built different DOMs", b["dom-differs"], "excluded"),
         ("Ladybird timed out (or a content process hung)", b["ladybird-timeout"], "excluded"),
         ("Harness error after a retry", b["harness-error"], "excluded")],
        f"{s['population']} of the Tranco top {s['domains']:,} domains serve a page; each frozen and rendered in both engines",
        f"Ladybird {s['meta'].get('ladybird', '?')} vs {s['meta'].get('chrome', '?')}; boxes compared within "
        f"{s['tolerance_px']:g} px, fonts normalised"))
    import csv
    rows = list(csv.DictReader((out / "sites.csv").open()))
    shares = [float(r["match_share"]) for r in rows if r["bucket"] in ("layout-match", "layout-differs")]
    (out / "match-share.svg").write_text(charts.histogram(
        shares, [0, 0.5, 0.8, 0.9, 0.95, 0.98, 0.99, 0.999, 1.0001],
        "How much of each page lands in the same place",
        "Share of the first three screens covered by boxes that match Chrome within 2 px, per site",
        "matching area"))
    print(json.dumps({k: s[k] for k in ("population", "buckets", "comparable", "layout_match",
                                        "layout_match_share", "control")},
                     indent=1))
    return 0


def cmd_export(a) -> int:
    import json

    from .export import export

    votes = json.loads(Path(a.votes).read_text()) if a.votes and Path(a.votes).exists() else {}
    items = export(Path(a.repros), Path(a.out), votes)
    groups = {e["group"] for e in items}
    print(f"{len(items)} verified repros in {len(groups)} groups -> {a.out}/clusters.json")
    return 0


def gallery_order(items: list[dict]) -> list[dict]:
    """Pixel-visible, Ladybird-only differences first, then by how many sites show them."""
    return sorted(items, key=lambda e: (not (e.get("page_pixels") or {}).get("visible"),
                                        e.get("vote") != "ladybird-only", -len(e["sites"]), e["id"]))


def cmd_site(a) -> int:
    import json

    from . import gallery

    results = Path(a.results)
    every = json.loads((results / "clusters.json").read_text())
    # one card per distinct difference: the repro seen on the most sites stands for its group
    by_group: dict[str, list[dict]] = {}
    for e in every:
        by_group.setdefault(e["group"], []).append(e)
    items = []
    for members in by_group.values():
        members.sort(key=lambda e: (-len(e["sites"]), e["id"]))
        head = dict(members[0])
        head["also"] = [m["id"] for m in members[1:]]
        head["sites"] = sorted({s for m in members for s in m["sites"]})
        items.append(head)
    items = gallery_order(items)
    s = json.loads((results / "summary.json").read_text())
    groups = {e["group"] for e in items}
    import csv as _csv
    rows = list(_csv.DictReader((results / "audit.csv").open()))
    vote_of = {e["id"]: e.get("vote") for e in every}
    # distinct bugs come from the audit's `bug` column (several repros can show one bug)
    lb_bug = {r["bug"] for r in rows if r["label"] == "ladybird-bug"}
    lb_only = {r["bug"] for r in rows if r["label"] == "ladybird-bug"
               and vote_of.get(r["repro"]) == "ladybird-only"}
    stats = [
        ("real top-site pages compared", str(s["real_pages"]["sites"])),
        ("with no root box difference over 2 px", f"{100 * (s['real_pages']['share'] or 0):.1f}%"),
        ("reduced, verified repros", str(len(every))),
        ("distinct Ladybird bugs (hand audit)", str(len(lb_bug))),
        ("of them with Chrome, Firefox and WebKit agreeing against Ladybird", str(len(lb_only))),
    ]
    lede = ("Each card is a difference between Chrome and the Ladybird alpha found on a real top site, "
            "reduced automatically to a small HTML file that still shows it (a few are partial reductions, marked). Text is drawn in a block "
            "font so that only layout differs. The pill says which engine is the odd one out when the "
            "same file is also rendered in Firefox and WebKit.")
    p = gallery.build_site(results, Path(a.out), "spotdiff: Ladybird vs Chrome on the top sites", lede,
                           stats, items)
    print(p)
    return 0


def cmd_control(a) -> int:
    from . import census

    census.extra_control(Path(a.run), a.sites, log=lambda m: print(m, flush=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="spotdiff", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("census", help="compare Chrome and Ladybird on a list of sites")
    c.add_argument("sites", help="file with one domain per line")
    c.add_argument("--run", default="runs/census", help="run directory (resumable)")
    c.add_argument("--control", type=int, default=0, help="noise-floor control on the first N entries of the list (sites that load)")
    c.add_argument("--limit", type=int, default=None, help="process at most N new sites")
    c.add_argument("--start", type=int, default=0, help="skip the first N entries")
    c.add_argument("--shard", default="0/1", help="k/n: process every n-th site starting at k")
    c.set_defaults(fn=cmd_census)
    k = sub.add_parser("check", help="compare one page and write report.html")
    k.add_argument("url", help="URL or domain")
    k.add_argument("--out", default="spotdiff-report", help="output directory")
    k.add_argument("--reduce", type=int, default=0, metavar="N",
                   help="also reduce the N biggest author-CSS differences to minimal repros")
    k.add_argument("--seconds", type=float, default=600, help="time cap per reduction")
    k.set_defaults(fn=cmd_check)
    b = sub.add_parser("baseline", help="render every element kind alone in both engines")
    b.add_argument("--out", default="ua-baseline.json")
    b.set_defaults(fn=cmd_baseline)
    r = sub.add_parser("reduce-all", help="reduce one representative per difference cluster")
    r.add_argument("--run", default="runs/census")
    r.add_argument("--out", default=None)
    r.add_argument("--seconds", type=float, default=1200, help="time cap per reduction")
    r.add_argument("--limit", type=int, default=None, help="reduce at most N clusters this time")
    r.add_argument("--min-sites", type=int, default=1, help="skip clusters seen on fewer sites")
    r.add_argument("--shard", default="0/1", help="k/n: reduce every n-th cluster starting at k")
    r.add_argument("--only", default="", help="comma-separated cluster ids (k...) to (re)reduce")
    r.set_defaults(fn=cmd_reduce_all)
    rp = sub.add_parser("report", help="summary.json and charts from a census run")
    rp.add_argument("--run", default="runs/census")
    rp.add_argument("--out", default="results")
    rp.add_argument("--top", type=int, default=1000, help="population: Tranco top N domains")
    rp.set_defaults(fn=cmd_report)
    ex = sub.add_parser("export", help="copy verified repros into results/ and group them")
    ex.add_argument("--repros", default="runs/census/repros")
    ex.add_argument("--out", default="results")
    ex.add_argument("--votes", default="results/votes.json")
    ex.set_defaults(fn=cmd_export)
    co = sub.add_parser("control", help="noise floor: render stored snapshots twice per engine")
    co.add_argument("--run", default="runs/census")
    co.add_argument("--sites", type=int, default=20)
    co.set_defaults(fn=cmd_control)
    st = sub.add_parser("site", help="build the gallery page from results/")
    st.add_argument("--results", default="results")
    st.add_argument("--out", default="site")
    st.set_defaults(fn=cmd_site)
    a = p.parse_args(argv)
    # Turn SIGTERM into SystemExit so `finally` blocks close Chrome and Ladybird (Ladybird's
    # WebDriver runs in its own process group and would otherwise outlive us).
    import signal
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
