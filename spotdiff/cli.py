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
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
