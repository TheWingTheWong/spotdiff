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
    census.run(sites, Path(a.run), control_first=a.control, limit=a.limit,
               log=lambda m: print(m, flush=True))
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
        origin = r["ua"] or "author"
        print(f"  <{r['tag']}> {r['kind']:6s} delta {r['delta']}  ({origin})")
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
               max_clusters=a.limit, min_sites=a.min_sites, log=lambda m: print(m, flush=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="spotdiff", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("census", help="compare Chrome and Ladybird on a list of sites")
    c.add_argument("sites", help="file with one domain per line")
    c.add_argument("--run", default="runs/census", help="run directory (resumable)")
    c.add_argument("--control", type=int, default=0, help="noise-floor control on the first N sites")
    c.add_argument("--limit", type=int, default=None, help="process at most N new sites")
    c.add_argument("--start", type=int, default=0, help="skip the first N entries")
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
    r.set_defaults(fn=cmd_reduce_all)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
