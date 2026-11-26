"""Per-element layout geometry, collected identically in both engines, and the diff between them.

Both engines run the same script on the same replayed bytes. It walks every element in document
order and reports its border box in document coordinates. Because the input bytes are identical
the element lists should line up one to one; if the parsers built different trees (different tag
sequence) the comparison is refused and the page lands in the "DOM differs" bucket.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

# Returns {vw, vh, docW, docH, fonts, tags: ["depth TAG", ...], boxes: [[x, y, w, h, vis], ...]}.
GEOMETRY_JS = r"""(function () {
  const out = {vw: innerWidth, vh: innerHeight, tags: [], boxes: [],
               fonts: document.fonts ? document.fonts.status : 'n/a'};
  const root = document.documentElement;
  if (!root) return out;
  const sx = scrollX, sy = scrollY;
  const SKIP = new Set(['head', 'script', 'style', 'link', 'meta', 'template', 'noscript', 'base', 'title', 'defs', 'clipPath', 'clippath', 'mask', 'pattern', 'symbol', 'marker', 'linearGradient', 'lineargradient', 'radialGradient', 'radialgradient', 'filter', 'metadata', 'desc']);
  const walk = (el, depth) => {
    const name = el.localName;
    // Never rendered as boxes: document metadata, and SVG resources (<clipPath>, <mask>,
    // <defs>, gradients...) whose children are referenced, not laid out. Engines disagree on what
    // getBoundingClientRect() reports for those, which is an API quirk, not layout.
    if (SKIP.has(name)) return;
    out.tags.push(depth + ' ' + name);
    const r = el.getBoundingClientRect();
    let vis = 0;
    if (r.width > 0 || r.height > 0) {
      const cs = getComputedStyle(el);
      vis = (cs.visibility === 'visible' && cs.display !== 'contents') ? 1 : 0;
    }
    out.boxes.push([Math.round((r.left + sx) * 100) / 100, Math.round((r.top + sy) * 100) / 100,
                    Math.round(r.width * 100) / 100, Math.round(r.height * 100) / 100, vis]);
    for (let c = el.firstElementChild; c; c = c.nextElementSibling) walk(c, depth + 1);
  };
  walk(root, 0);
  out.docW = root.scrollWidth; out.docH = root.scrollHeight;
  return out;
})()"""

# Style facts used as the cheap pre-cluster key of a difference.
STYLE_KEY_JS = r"""(function (i) {
  const els = [];
  const SKIP = new Set(['head', 'script', 'style', 'link', 'meta', 'template', 'noscript', 'base', 'title', 'defs', 'clipPath', 'clippath', 'mask', 'pattern', 'symbol', 'marker', 'linearGradient', 'lineargradient', 'radialGradient', 'radialgradient', 'filter', 'metadata', 'desc']);
  const walk = (el) => { if (SKIP.has(el.localName)) return; els.push(el);
    for (let c = el.firstElementChild; c; c = c.nextElementSibling) walk(c); };
  walk(document.documentElement);
  const el = els[i]; if (!el) return null;
  const cs = getComputedStyle(el), p = el.parentElement ? getComputedStyle(el.parentElement) : null;
  return [el.localName, cs.display, cs.position, cs.cssFloat, p ? p.display : '',
          el.getAttribute('type') || '', el.getAttribute('alt') || '', el.hasAttribute('multiple'),
          el.namespaceURI === 'http://www.w3.org/2000/svg' ? 'svg' : ''];
})"""


@dataclass
class Geometry:
    tags: list[str]
    boxes: list[list[float]]
    vw: int = 0
    vh: int = 0
    doc_w: float = 0
    doc_h: float = 0
    fonts: str = ""
    stable: bool = True

    @classmethod
    def from_json(cls, d: dict) -> "Geometry":
        return cls(d["tags"], d["boxes"], d.get("vw", 0), d.get("vh", 0), d.get("docW", 0),
                   d.get("docH", 0), d.get("fonts", ""))

    def to_json(self) -> dict:
        return {"tags": self.tags, "boxes": self.boxes, "vw": self.vw, "vh": self.vh,
                "docW": self.doc_w, "docH": self.doc_h, "fonts": self.fonts}

    def tree_hash(self) -> str:
        return hashlib.sha256("\n".join(self.tags).encode()).hexdigest()[:16]

    def parents(self) -> list[int]:
        """Parent index of each element, reconstructed from the depth-annotated preorder."""
        stack: list[int] = []
        par = []
        for i, t in enumerate(self.tags):
            d = int(t.split(" ", 1)[0])
            del stack[d:]
            par.append(stack[-1] if stack else -1)
            stack.append(i)
        return par


@dataclass
class Diff:
    comparable: bool
    reason: str = ""
    n: int = 0
    size_diff: list[int] = field(default_factory=list)   # own width/height differs
    pos_diff: list[int] = field(default_factory=list)    # same size, moved
    leaves: list[int] = field(default_factory=list)      # differing, no differing descendant
    roots: list[int] = field(default_factory=list)       # likely causes (see root_causes)
    match_share: float = 1.0                             # area-weighted, first `depth` px
    mismatch_cells: int = 0
    covered_cells: int = 0

    @property
    def matches(self) -> bool:
        return self.comparable and not self.leaves

    def summary(self) -> dict:
        return {"comparable": self.comparable, "reason": self.reason, "elements": self.n,
                "size_diff": len(self.size_diff), "pos_diff": len(self.pos_diff),
                "leaves": len(self.leaves), "roots": self.roots[:50],
                "match_share": round(self.match_share, 5)}


def box_delta(a: list[float], b: list[float]) -> tuple[float, float, float, float]:
    return (b[0] - a[0], b[1] - a[1], b[2] - a[2], b[3] - a[3])


def compare(a: Geometry, b: Geometry, tol: float = 2.0, depth: float | None = None,
            cell: int = 8) -> Diff:
    """Compare engine A (reference, Chrome) with engine B. Boxes differ if any edge moves > tol.

    match_share is the share of 8x8 px cells covered by visible boxes (in either engine, within
    the top `depth` px, default 3 viewport heights) that are not covered by a differing leaf box.
    """
    if a.tags != b.tags:
        first = next((i for i, (x, y) in enumerate(zip(a.tags, b.tags)) if x != y),
                     min(len(a.tags), len(b.tags)))
        return Diff(False, f"DOM differs at element {first} ({len(a.tags)} vs {len(b.tags)})",
                    n=len(a.tags))
    n = len(a.tags)
    par = a.parents()
    size_diff, pos_diff, differs = [], [], [False] * n
    for i in range(n):
        ba, bb = a.boxes[i], b.boxes[i]
        if not (ba[4] or bb[4]):
            continue  # invisible in both engines
        dx, dy, dw, dh = box_delta(ba, bb)
        if abs(dw) > tol or abs(dh) > tol:
            size_diff.append(i)
            differs[i] = True
        elif abs(dx) > tol or abs(dy) > tol:
            pos_diff.append(i)
            differs[i] = True
    has_diff_desc = [False] * n
    for i in range(n - 1, -1, -1):
        p = par[i]
        if p >= 0 and (differs[i] or has_diff_desc[i]):
            has_diff_desc[p] = True
    leaves = [i for i in range(n) if differs[i] and not has_diff_desc[i]]
    roots = root_causes(a, b, par, differs, has_diff_desc, size_diff, tol)

    depth = depth if depth is not None else 3 * (a.vh or 800)
    width = a.vw or 1280
    gw, gh = int(width // cell) + 1, int(depth // cell) + 1
    covered = bytearray(gw * gh)
    bad = bytearray(gw * gh)

    def paint(buf: bytearray, box: list[float]) -> None:
        x0, y0 = max(0, int(box[0] // cell)), max(0, int(box[1] // cell))
        x1 = min(gw, int((box[0] + box[2]) // cell) + 1)
        y1 = min(gh, int((box[1] + box[3]) // cell) + 1)
        if x0 >= x1 or y0 >= y1:
            return
        for y in range(y0, y1):
            buf[y * gw + x0: y * gw + x1] = b"\x01" * (x1 - x0)

    for i in range(n):
        for box in (a.boxes[i], b.boxes[i]):
            if box[4] and box[2] > 0 and box[3] > 0:
                if has_diff_desc[i]:
                    continue  # ancestors of a difference are not counted as covered area
                paint(covered, box)
    big = 0.25 * width * (a.vh or 800)
    for i in leaves:
        ba, bb = a.boxes[i], b.boxes[i]
        if ba[2] * ba[3] > big and bb[2] * bb[3] > big:
            # A page-sized leaf (a background rect, an overlay) that changed size because the
            # page did: only the area covered by exactly one of its two boxes is wrong.
            ca, cb = bytearray(gw * gh), bytearray(gw * gh)
            paint(ca, ba)
            paint(cb, bb)
            for k in range(gw * gh):
                if ca[k] != cb[k]:
                    bad[k] = 1
                if ca[k] or cb[k]:
                    covered[k] = 1
            continue
        for box in (ba, bb):
            if box[4] and box[2] > 0 and box[3] > 0:
                paint(bad, box)
                paint(covered, box)
    cov = sum(covered)
    badc = sum(1 for c, x in zip(covered, bad) if c and x)
    share = 1.0 if cov == 0 else 1.0 - badc / cov
    return Diff(True, "", n, size_diff, pos_diff, leaves, roots, share, badc, cov)


def root_causes(a: Geometry, b: Geometry, par: list[int], differs: list[bool],
                has_diff_desc: list[bool], size_diff: list[int], tol: float) -> list[int]:
    """Elements that look like the origin of a difference, biggest effect first.

    A size difference is a root if no descendant's size differs (descendants that merely moved
    are consequences). A pure move is a root only if its parent's box matches and no earlier
    sibling differs; otherwise the move is explained by something before it.
    """
    n = len(differs)
    size_set = set(size_diff)
    has_size_desc = [False] * n
    for i in range(n - 1, -1, -1):
        p = par[i]
        if p >= 0 and (i in size_set or has_size_desc[i]):
            has_size_desc[p] = True
    sib_differs: dict[int, bool] = {}
    roots = []
    for i in range(n):
        p = par[i]
        if differs[i]:
            if i in size_set:
                if not has_size_desc[i]:
                    roots.append(i)
            elif p >= 0 and not differs[p] and not sib_differs.get(p):
                roots.append(i)
        if p >= 0 and (differs[i] or has_diff_desc[i]):
            sib_differs[p] = True

    def weight(i: int) -> float:
        dx, dy, dw, dh = box_delta(a.boxes[i], b.boxes[i])
        ba = a.boxes[i]
        return (abs(dw) + abs(dh) + abs(dx) + abs(dy)) * max(1.0, (ba[2] * ba[3]) ** 0.5) / (1 + ba[1] / 2000)

    roots.sort(key=weight, reverse=True)
    return roots


def diff_kind(a: list[float], b: list[float], tol: float = 2.0) -> str:
    dx, dy, dw, dh = box_delta(a, b)
    if abs(dw) > tol:
        return "width"
    if abs(dh) > tol:
        return "height"
    if abs(dx) > tol:
        return "x"
    if abs(dy) > tol:
        return "y"
    return "none"
