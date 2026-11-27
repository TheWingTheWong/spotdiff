"""Count real compared pages where an SVG shape's box is bigger in Ladybird than in Chrome.

The bugs (see examples/svg-bbox.html): Ladybird's getBoundingClientRect() on an SVG shape covers
the path's control points (Chrome, Firefox and WebKit: the curve itself), and includes the stroke
(as Firefox does; Chrome and WebKit do not).

Rule, applied to each site's stored root differences (the 12 largest per site, so every count is
a lower bound): a root counts if its tag is a basic shape or group (path, rect, circle, ellipse,
line, polyline, polygon, g) and it is wider or taller in Ladybird by more than 2 px. <use> is left
out: its size differences are a separate, two-against-two feature difference.
  - "stroke-like": growth uniform on all sides (dx = dy, dw = dh = -2 dx, within 1 px)
  - "control-point-like": any other growth
A page counts in a class if at least one of its roots is in that class.

    python3 tools/svg_bbox_sites.py [runs/census] [results/sites.csv]
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

SHAPES = {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "g"}


def main(run: str = "runs/census", sites_csv: str = "results/sites.csv") -> None:
    real = {r["domain"] for r in csv.DictReader(open(sites_csv))
            if r["bucket"] in ("layout-match", "layout-differs") and r["page_kind"] == "real"}
    any_bigger, stroke_like, control_like = set(), set(), set()
    for site in sorted(real):
        v = json.loads((Path(run) / "sites" / site / "verdict.json").read_text())
        for r in v.get("roots", []):
            if r["tag"] not in SHAPES or r.get("ua"):
                continue
            dx, dy, dw, dh = r["delta"]
            if dw > 2 or dh > 2:
                any_bigger.add(site)
                if abs(dw - dh) <= 1 and abs(dx - dy) <= 1 and abs(dw + 2 * dx) <= 1:
                    stroke_like.add(site)
                else:
                    control_like.add(site)
    print(json.dumps({
        "real_compared_pages": len(real),
        "svg_shape_bigger_in_ladybird_at_least": len(any_bigger),
        "control_point_like_at_least": len(control_like),
        "stroke_like_at_least": len(stroke_like),
        "both": len(control_like & stroke_like),
    }, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:])
