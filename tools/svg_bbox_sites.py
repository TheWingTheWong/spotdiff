"""Count real compared sites where an SVG shape's box is bigger in Ladybird than in Chrome.

The bug (shown by examples/svg-bbox.html): Ladybird's getBoundingClientRect() on SVG shapes
returns the stroke box around the path's control points; Chrome, Firefox and WebKit return the
geometry box. This counts it from the measured root differences, not from clusters:
a site counts if at least one root difference is an SVG shape that is wider or taller in Ladybird.

    python3 tools/svg_bbox_sites.py [runs/census] [results/sites.csv]
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

SHAPES = {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "g", "use", "text"}


def main(run: str = "runs/census", sites_csv: str = "results/sites.csv") -> None:
    real = {r["domain"] for r in csv.DictReader(open(sites_csv))
            if r["bucket"] in ("layout-match", "layout-differs") and r["page_kind"] == "real"}
    hits, stroke_like = set(), set()
    for site in sorted(real):
        v = json.loads((Path(run) / "sites" / site / "verdict.json").read_text())
        for r in v.get("roots", []):
            if r["tag"] not in SHAPES or r.get("ua"):
                continue
            dx, dy, dw, dh = r["delta"]
            if dw > 2 or dh > 2:
                hits.add(site)
                # uniform growth on all sides = a stroke box; anything else = curve hull etc.
                if abs(dw - dh) <= 1 and abs(dx - dy) <= 1 and abs(dw + 2 * dx) <= 1:
                    stroke_like.add(site)
    print(json.dumps({"real_compared_sites": len(real), "svg_box_bigger_in_ladybird": len(hits),
                      "of_which_uniform_stroke_growth": len(stroke_like)}, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:])
