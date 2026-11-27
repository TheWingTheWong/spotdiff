"""Render gallery cards to PNGs for the README: one image per card id.

    python3 tools/cards.py /tmp/site/index.html assets/cards k461149e48b k844b2c12f6 ...
(the gallery directory must contain the repros/ next to index.html)
"""
from __future__ import annotations

import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from spotdiff.chrome import Chrome  # noqa: E402


def main(page: str, out: str, ids: list[str]) -> None:
    Path(out).mkdir(parents=True, exist_ok=True)
    with Chrome(1200, 900) as c:
        c.navigate(Path(page).resolve().as_uri(), settle=1.0)
        for cid in ids:
            r = c.evaluate(f"(() => {{ const e = document.getElementById({cid!r}); if (!e) return null;"
                           "const b = e.getBoundingClientRect();"
                           "return [b.left + scrollX, b.top + scrollY, b.width, b.height] }})()")
            if not r:
                print("missing", cid)
                continue
            x, y, w, h = r
            data = c.call("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                          clip={"x": x - 4, "y": y - 4, "width": w + 8, "height": h + 8, "scale": 1})["data"]
            (Path(out) / f"{cid}.png").write_bytes(base64.b64decode(data))
            print("wrote", cid)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
