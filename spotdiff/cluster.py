"""Group differences: cheaply before reduction, by fingerprint after."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import css as cssm
from . import htmltree as ht
from .reduce import CSS_ID, TARGET_ATTR


def visible(root: dict) -> bool:
    """False when the element draws no area in either engine (zero width or zero height in both):
    its box differs, but nothing on screen does at that element."""
    c, l = root.get("chrome") or [0, 0, 0, 0], root.get("ladybird") or [0, 0, 0, 0]
    return not ((c[2] <= 0 and l[2] <= 0) or (c[3] <= 0 and l[3] <= 0))


def pre_key(root: dict) -> str:
    """Cheap key computed in the census: tag, display, position, float, parent display, axis,
    plus whether the element is visible at all."""
    return "|".join(str(x) for x in root.get("key", [])) + ("" if visible(root) else "|invisible")


def collect(run: Path, buckets=("layout-differs",), top: int = 1000) -> dict[str, list[dict]]:
    """Pre-clusters of author-CSS root differences across all sites of a census run."""
    groups: dict[str, list[dict]] = {}
    for vf in sorted((run / "sites").glob("*/verdict.json")):
        v = json.loads(vf.read_text())
        if v.get("bucket") not in buckets or v.get("rank", 10**9) > top:
            continue
        if not (vf.parent / "snapshot.mhtml.gz").exists():
            continue
        seen = set()
        for r in v.get("roots", []):
            if r.get("ua"):
                continue
            k = pre_key(r)
            if k in seen:
                continue  # count each site once per key
            seen.add(k)
            groups.setdefault(k, []).append({"site": v["site"], "elements": v.get("elements", 0),
                                             "rank": v.get("rank"), **r})
    return groups


def choose_representative(members: list[dict]) -> dict:
    """Prefer a clear difference (>= 3 px) on a small page: smaller pages reduce faster."""
    def axis_delta(m):
        i = {"x": 0, "y": 1, "width": 2, "height": 3}.get(m["kind"], 0)
        return abs(m["delta"][i])

    clear = [m for m in members if 3 <= axis_delta(m) <= 400] or members
    return min(clear, key=lambda m: (m["elements"], -axis_delta(m)))


KEYWORD_PROPS = {"display", "position", "float", "clear", "box-sizing", "flex-direction",
                 "flex-wrap", "align-items", "align-self", "justify-content", "white-space",
                 "overflow", "overflow-x", "overflow-y", "vertical-align", "writing-mode",
                 "direction", "table-layout", "list-style-position", "object-fit",
                 "text-align", "word-break", "overflow-wrap", "visibility", "contain",
                 "container-type", "aspect-ratio", "grid-auto-flow", "place-items",
                 "justify-items", "align-content"}

REPLACED = {"img", "svg", "video", "audio", "iframe", "input", "select", "textarea", "button",
            "canvas", "object", "embed", "picture"}

PROP_RE = re.compile(r"^\s*([-a-zA-Z]+)\s*:\s*(.*?)\s*(?:!important)?\s*$", re.S)


def fingerprint(markup: str, axis: str) -> frozenset[str]:
    """Features of a reduced repro: properties used (with values for layout keywords), element
    tags in the body, the target's tag and the axis that differs."""
    root = ht.parse(markup)
    feats = {f"axis:{axis}"}
    css_text = ""
    for n in root.elements():
        if n.tag == "style" and n.get("id") == CSS_ID:
            css_text = ht.text_content(n)
    decls = []
    for r in cssm.iter_rules(cssm.parse(css_text)):
        if r.decls:
            decls += r.decls
        if r.prelude.startswith("@"):
            feats.add("at:" + r.prelude.split()[0].lower())
    body = next((n for n in root.elements() if n.tag == "body"), None)
    for n in (body.elements() if body else []):
        # The target's own tag is left out (the same bug shows up on <a>, <span>, <div>...),
        # except for replaced elements, whose box comes from their content.
        if n.get(TARGET_ATTR) is not None:
            if n.tag in REPLACED:
                feats.add("target:" + n.tag)
        elif n.tag != "body":
            feats.add("tag:" + n.tag)
        st = n.get("style")
        if st:
            decls += cssm.split_top(st, ";")
    for d in decls:
        m = PROP_RE.match(d)
        if not m:
            continue
        prop, val = m.group(1).lower(), m.group(2).strip().lower()
        if prop.startswith("--"):
            continue
        prop = re.sub(r"^-(webkit|moz|ms)-", "", prop)
        if prop in KEYWORD_PROPS:
            feats.add(f"{prop}:{val.split()[0] if val else ''}")
        else:
            feats.add(prop)
    return frozenset(feats)


def jaccard(a: frozenset, b: frozenset) -> float:
    return len(a & b) / len(a | b) if a or b else 1.0


FRAME = ("axis:", "display:", "position:", "float:", "writing-mode:")


def _frame(fp: frozenset) -> frozenset:
    """Features that must agree exactly: the axis and the layout modes involved."""
    return frozenset(f for f in fp if f.startswith(FRAME))


def group_fingerprints(items: list[tuple[str, frozenset]], threshold: float = 0.8) -> list[list[str]]:
    """Greedy grouping: a repro joins the first group with the same frame (axis, target tag,
    layout modes) whose fingerprint is at least `threshold` similar (Jaccard)."""
    groups: list[tuple[frozenset, list[str]]] = []
    for name, fp in items:
        for g in groups:
            same_frame = _frame(g[0]) == _frame(fp)
            if same_frame and jaccard(g[0], fp) >= threshold:
                g[1].append(name)
                break
        else:
            groups.append((fp, [name]))
    return [g[1] for g in groups]
