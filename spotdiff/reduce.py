"""Reduce a frozen page to a minimal HTML file that still shows the same engine difference.

The reducer works on one HTML document with all CSS inlined into a single <style> element. The
oracle renders a candidate in both engines and asks one question: does the element marked
`data-spotdiff-target` still differ between Chrome and Ladybird along the same axis, in the same
direction, by more than the tolerance? Passes (each a ddmin):

  1. CSS pre-prune: drop rules whose selectors match nothing (cheap Chrome-only check, confirmed
     by the two-engine oracle; if the batch fails, rules go through plain ddmin instead).
  2. DOM, hierarchical (Misherghi & Su's HDD): ddmin over the nodes of each tree level.
  3. CSS rules, then declarations (including style="" attributes).
  4. Attributes and class tokens.
  5. Unwrap: replace an element by its children.
  6. Text: shorten text nodes.

Passes repeat until a full round changes nothing or the budget runs out.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import time
from dataclasses import dataclass, field

from . import css as cssm
from . import htmltree as ht
from .ddmin import Budget, ddmin
from .snapshot import NORMALISE_CSS

TARGET_ATTR = "data-spotdiff-target"
CSS_ID = "spotdiff-css"

# Measures the target and hashes the rendered element sequence (so a DOM mismatch is caught).
TARGET_JS = r"""(function () {
  const SKIP = new Set(['head', 'script', 'style', 'link', 'meta', 'template', 'noscript', 'base', 'title', 'defs', 'clipPath', 'clippath', 'mask', 'pattern', 'symbol', 'marker', 'linearGradient', 'lineargradient', 'radialGradient', 'radialgradient', 'filter', 'metadata', 'desc']);
  let h = 0, n = 0;
  const walk = (el, d) => { if (SKIP.has(el.localName)) return; n++;
    const s = d + el.localName; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
    for (let c = el.firstElementChild; c; c = c.nextElementSibling) walk(c, d + 1); };
  walk(document.documentElement, 0);
  const t = document.querySelector('[data-spotdiff-target]');
  const f = [...(document.fonts || [])].filter(x => x.family.replace(/"/g, '') === 'SpotdiffBlock');
  f.forEach(x => { try { x.load() } catch (e) {} });
  const fontsOk = (f.length === 0 || f.every(x => x.status === 'loaded'))
    && [...document.images].every(i => i.complete || i.loading === 'lazy');
  if (!t) return {h, n, fontsOk, t: null};
  const r = t.getBoundingClientRect();
  const tag = (t.namespaceURI === 'http://www.w3.org/2000/svg' ? 'svg:' : 'html:') + t.localName;
  return {h, n, fontsOk, tag, t: [r.left + scrollX, r.top + scrollY, r.width, r.height]};
})()"""

AXES = {"x": 0, "y": 1, "width": 2, "height": 3}


@dataclass
class Symptom:
    axis: str       # x, y, width or height
    sign: int       # +1 if Ladybird's value is larger than Chrome's
    delta: float    # Ladybird minus Chrome, at the start
    tag: str = ""   # namespace-qualified tag of the target ("svg:path", "html:span")
    drawn: bool = False  # the target had a non-empty box in Chrome at the start: keep it that way

    def holds(self, c: list[float], l: list[float], tol: float) -> bool:
        """Same axis, same direction, and a magnitude within 3x of the original either way, so
        the reduction cannot drift to a different, bigger or smaller, difference."""
        i = AXES[self.axis]
        d = l[i] - c[i]
        if abs(d) <= tol or (d > 0) != (self.sign > 0):
            return False
        if self.drawn and (c[2] <= 0 or c[3] <= 0):
            return False  # drifted to an empty element (e.g. an SVG path with no d)
        if self.delta:
            lo, hi = max(tol, abs(self.delta) / 3), 3 * abs(self.delta) + tol
            if not lo <= abs(d) <= hi:
                return False
        return True


@dataclass
class OracleStats:
    calls: int = 0
    cache_hits: int = 0
    lb_failures: int = 0
    seconds: float = 0.0


class Oracle:
    def __init__(self, chrome, ladybird, server, symptom: Symptom, tol: float = 2.0):
        self.chrome, self.ladybird, self.server = chrome, ladybird, server
        self.symptom, self.tol = symptom, tol
        self.cache: dict[str, bool] = {}
        self.stats = OracleStats()
        self._n = 0

    def measure(self, engine, url: str, wait: float = 3.0):
        engine.load(url, settle=0.0)
        deadline = time.monotonic() + wait
        r = engine.eval(TARGET_JS)
        while not (r and r.get("fontsOk")) and time.monotonic() < deadline:
            time.sleep(0.05)
            r = engine.eval(TARGET_JS)
        return r

    def __call__(self, markup: str) -> bool:
        key = hashlib.sha1(markup.encode()).hexdigest()
        if key in self.cache:
            self.stats.cache_hits += 1
            return self.cache[key]
        t0 = time.monotonic()
        self.stats.calls += 1
        self._n += 1
        url = self.server.add_html(f"cand{self._n % 4}", markup)
        ok = False
        try:
            c = self.measure(self.chrome, url)
            if c and c["t"] is not None:
                try:
                    lb = self.measure(self.ladybird, url)
                except Exception:
                    self.stats.lb_failures += 1
                    try:
                        self.ladybird.restart()
                    except Exception:
                        pass
                    lb = None
                ok = bool(lb and lb["t"] is not None and lb["h"] == c["h"]
                          and (not self.symptom.tag or c.get("tag") == self.symptom.tag)
                          and self.symptom.holds(c["t"], lb["t"], self.tol))
        except Exception:
            ok = False
        self.stats.seconds += time.monotonic() - t0
        self.cache[key] = ok
        return ok


@dataclass
class Doc:
    """The reduction state: a tree plus parsed CSS for the single inlined <style>."""
    root: ht.Node
    rules: list[cssm.Rule]

    def style_node(self) -> ht.Node | None:
        for n in self.root.elements():
            if n.tag == "style" and n.get("id") == CSS_ID:
                return n
        return None

    def render(self) -> str:
        s = self.style_node()
        if s is not None:
            s.children = []
            s.append(ht.Node(None, text="\n" + cssm.serialize(self.rules) + "\n"))
        return ht.serialize(self.root)

    @property
    def target(self) -> ht.Node:
        t = ht.find_attr(self.root, TARGET_ATTR)
        assert t is not None
        return t


def build_doc(markup: str) -> Doc:
    """Parse a prepared page (normalise style + one inlined <style id=spotdiff-css>)."""
    root = ht.parse(markup)
    rules: list[cssm.Rule] = []
    for n in root.elements():
        if n.tag == "style" and n.get("id") == CSS_ID:
            rules = cssm.parse(ht.text_content(n))
            break
    return Doc(root, rules)


@dataclass
class Result:
    markup: str
    initial_bytes: int
    final_bytes: int
    oracle_calls: int
    seconds: float
    complete: bool               # False if the budget ran out first
    passes: list[dict] = field(default_factory=list)


def _protected(doc: Doc) -> set[int]:
    """Nodes that may not be removed: the target, its ancestors, and our own style elements."""
    t = doc.target
    keep = {id(t)} | {id(a) for a in t.ancestors()}
    for n in doc.root.elements():
        if n.tag in ("html", "head", "body") or n.get("id") in (CSS_ID, "spotdiff-normalise", "spotdiff-define"):
            keep.add(id(n))
            keep |= {id(a) for a in n.ancestors()}
            if n.tag in ("style", "script"):
                keep |= {id(c) for c in n.children}
    return keep


def _remove_nodes_test(doc: Doc, nodes: list[ht.Node], oracle) -> callable:
    """keeps(subset) for ddmin: nodes outside `subset` are detached while testing."""

    def keeps(subset: list[ht.Node]) -> bool:
        keep_ids = {id(n) for n in subset}
        removed = []
        for n in nodes:
            if id(n) not in keep_ids and n.parent is not None:
                p = n.parent
                i = p.children.index(n)
                removed.append((p, i, n))
        for p, i, n in sorted(removed, key=lambda r: -r[1]):
            del p.children[i]
        ok = oracle(doc.render())
        for p, i, n in sorted(removed, key=lambda r: r[1]):
            p.children.insert(i, n)
        return ok

    return keeps


def pass_skeleton(doc: Doc, oracle, budget: Budget) -> int:
    """Cheap probes before delta debugging: most differences are local, so first try keeping only
    the target's ancestors and subtree, then dropping everything after it, then everything before
    it. One oracle call each; on real pages the first probe often removes 99% of the DOM."""
    removed = 0
    t = doc.target
    chain = {id(t)} | {id(a) for a in t.ancestors()}
    prot = _protected(doc)
    in_target = {id(n) for n in t.walk()}

    def order_of(n):
        return n.path()

    tpath = order_of(t)
    every = [n for n in doc.root.walk() if n.parent is not None and id(n) not in prot
             and id(n) not in in_target and n.tag != "#doctype" and id(n.parent) in chain]
    # Smallest ancestor whose subtree alone (with the ancestor chain) still shows the
    # difference, by binary search over the chain (assumes containment is monotone; the oracle
    # confirms every step, so a wrong assumption only costs a missed shortcut).
    chain_list = [t] + [a for a in t.ancestors() if a.parent is not None]
    lo, hi, best = 0, len(chain_list) - 1, None
    while lo <= hi and budget.spend():
        mid = (lo + hi) // 2
        keep_ids = {id(n) for n in chain_list[mid].walk()}
        outside = [n for n in every if id(n) not in keep_ids]
        if not outside:
            best = mid
            hi = mid - 1
            continue
        if _remove_nodes_test(doc, outside, oracle)([]):
            best, hi = mid, mid - 1
        else:
            lo = mid + 1
    if best is not None:
        keep_ids = {id(n) for n in chain_list[best].walk()}
        for n in every:
            if id(n) not in keep_ids and n.parent is not None:
                n.parent.children.remove(n)
                n.parent = None
                removed += 1
        every = [n for n in every if n.parent is not None]
    probes = [
        [n for n in every if order_of(n) > tpath],
        [n for n in every if order_of(n) < tpath],
    ]
    for group in probes:
        group = [n for n in group if n.parent is not None]
        if not group or not budget.spend():
            continue
        keeps = _remove_nodes_test(doc, group, oracle)
        if keeps([]):
            for n in group:
                if n.parent is not None:
                    n.parent.children.remove(n)
                    n.parent = None
                    removed += 1
    return removed


def pass_dom(doc: Doc, oracle, budget: Budget) -> int:
    """HDD: for each depth, ddmin over that level's removable nodes."""
    removed_total = 0
    depth = 1
    while True:
        prot = _protected(doc)
        level = [n for n in doc.root.walk() if n.parent is not None and n.depth() == depth]
        if not level:
            break
        cands = [n for n in level if id(n) not in prot and n.tag != "#doctype"]
        if cands:
            keeps = _remove_nodes_test(doc, cands, oracle)
            kept = ddmin(cands, keeps, budget)
            kept_ids = {id(n) for n in kept}
            for n in cands:
                if id(n) not in kept_ids:
                    n.parent.children.remove(n)
                    n.parent = None
                    removed_total += 1
        depth += 1
        if budget.exhausted:
            break
    return removed_total


def _leaf_rules(rules: list[cssm.Rule]) -> list[cssm.Rule]:
    return [r for r in cssm.iter_rules(rules) if r.children is None]


def pass_css_rules(doc: Doc, oracle, budget: Budget, initial: list[cssm.Rule] | None = None) -> int:
    rules = [r for r in (initial or _leaf_rules(doc.rules)) if r.keep]
    if not rules:
        return 0

    def keeps(subset):
        ids = {id(r) for r in subset}
        for r in rules:
            r.keep = id(r) in ids
        ok = oracle(doc.render())
        for r in rules:
            r.keep = True
        return ok

    kept = {id(r) for r in ddmin(rules, keeps, budget)}
    n = 0
    for r in rules:
        if id(r) not in kept:
            r.keep = False
            n += 1
    _drop_dead(doc.rules)
    return n


def _drop_dead(rules: list[cssm.Rule]) -> None:
    rules[:] = [r for r in rules if r.keep]
    for r in rules:
        if r.children is not None:
            _drop_dead(r.children)


def pass_declarations(doc: Doc, oracle, budget: Budget) -> int:
    items = []
    for r in _leaf_rules(doc.rules):
        if r.decls:
            items += [("rule", r, i) for i in range(len(r.decls))]
    for n in doc.root.elements():
        st = n.get("style")
        if st:
            parts = cssm.split_top(st, ";")
            if parts:
                n.set("style", "; ".join(parts))
                items += [("attr", n, i) for i in range(len(parts))]
    if not items:
        return 0
    originals = {}
    for kind, obj, _ in items:
        if id(obj) not in originals:
            originals[id(obj)] = (list(obj.decls) if kind == "rule"
                                  else cssm.split_top(obj.get("style"), ";"))

    def apply(subset):
        keep = {(id(o), i) for _, o, i in subset}
        for kind, obj, _ in items:
            orig = originals[id(obj)]
            kept = [d for i, d in enumerate(orig) if (id(obj), i) in keep]
            if kind == "rule":
                obj.decls = kept
            else:
                obj.set("style", "; ".join(kept))

    def restore():
        for kind, obj, _ in items:
            if kind == "rule":
                obj.decls = list(originals[id(obj)])
            else:
                obj.set("style", "; ".join(originals[id(obj)]))

    def keeps(subset):
        apply(subset)
        ok = oracle(doc.render())
        restore()
        return ok

    kept = ddmin(items, keeps, budget)
    apply(kept)
    for n in doc.root.elements():
        if n.get("style") == "":
            n.remove_attr("style")
    return len(items) - len(kept)


def pass_attributes(doc: Doc, oracle, budget: Budget) -> int:
    items = []
    for n in doc.root.elements():
        if n.get("id") in (CSS_ID, "spotdiff-normalise", "spotdiff-define"):
            continue
        for k, v in n.attrs:
            if k in (TARGET_ATTR, "style"):
                continue
            if k == "class" and len(v.split()) > 1:
                items += [("cls", n, tok) for tok in v.split()]
            else:
                items.append(("attr", n, k))
    if not items:
        return 0
    snapshot = {id(n): [list(a) for a in n.attrs] for n in doc.root.elements()}

    def apply(subset):
        keep = {(id(n), x) for _, n, x in subset}
        for kind, n, x in items:
            if kind == "attr" and (id(n), x) not in keep:
                n.remove_attr(x)
        for n in {id(n): n for _, n, _ in items}.values():
            cls = [t for k, nn, t in items if k == "cls" and nn is n]
            if cls:
                kept = [t for t in cls if (id(n), t) in keep]
                if kept:
                    n.set("class", " ".join(kept))
                else:
                    n.remove_attr("class")

    def restore():
        for n in doc.root.elements():
            if id(n) in snapshot:
                n.attrs = [list(a) for a in snapshot[id(n)]]

    def keeps(subset):
        apply(subset)
        ok = oracle(doc.render())
        restore()
        return ok

    kept = ddmin(items, keeps, budget)
    apply(kept)
    return len(items) - len(kept)


def pass_unwrap(doc: Doc, oracle, budget: Budget) -> int:
    n_done = 0
    prot_tags = {"html", "head", "body", "style"}
    for n in list(doc.root.elements()):
        if budget.exhausted:
            break
        if n.tag in prot_tags or n.parent is None or n is doc.target:
            continue
        if n.tag == "script" or n.get("id") in (CSS_ID, "spotdiff-normalise", "spotdiff-define"):
            continue  # our own prelude: unwrapping it would turn source code into page text
        if n.get(TARGET_ATTR) is not None:
            continue
        p = n.parent
        if n not in p.children:
            continue
        i = p.children.index(n)
        kids = n.children
        p.children[i:i + 1] = kids
        for k in kids:
            k.parent = p
        if not budget.spend():
            p.children[i:i + len(kids)] = [n]
            for k in kids:
                k.parent = n
            break
        if oracle(doc.render()):
            n_done += 1
        else:
            p.children[i:i + len(kids)] = [n]
            for k in kids:
                k.parent = n
    return n_done


def pass_text(doc: Doc, oracle, budget: Budget) -> int:
    n_done = 0
    for n in list(doc.root.walk()):
        if not n.is_text or budget.exhausted:
            continue
        if n.parent is not None and n.parent.tag in ("style", "script"):
            continue
        orig = n.text
        if not orig.strip():
            continue
        for cand in _text_candidates(orig):
            if not budget.spend():
                break
            n.text = cand
            if oracle(doc.render()):
                n_done += 1
                break
            n.text = orig
    return n_done


def _text_candidates(t: str) -> list[str]:
    words = t.split()
    out = []
    if len(words) > 1:
        out.append(" ".join("x" * min(len(w), 8) for w in words[: max(1, len(words) // 2)]))
        out.append(" ".join("x" * min(len(w), 8) for w in words))
    if len(t) > 1:
        out.append("x")
    return [c for c in out if c != t]


def reduce(doc: Doc, oracle, seconds: float = 1200, log=None, prune_hint=None) -> Result:
    """Run all passes to a fixed point (or until `seconds` elapse)."""
    budget = Budget(seconds)
    t0 = time.monotonic()
    initial = doc.render()
    if not oracle(initial):
        raise ValueError("the starting document does not show the difference")
    passes = []

    def run(name, fn, *a):
        before_markup = doc.render()
        c0 = oracle.stats.calls
        changed = fn(doc, oracle, budget, *a)
        after_markup = doc.render()
        after = len(after_markup)
        rec = {"pass": name, "changed": changed, "bytes": after, "calls": oracle.stats.calls - c0,
               "t": round(time.monotonic() - t0, 1)}
        passes.append(rec)
        if log:
            log(rec)
        return after_markup != before_markup

    if prune_hint is not None:
        dead = prune_hint(doc)
        if dead:
            for r in dead:
                r.keep = False
            if oracle(doc.render()):
                _drop_dead(doc.rules)
                passes.append({"pass": "css-prune", "changed": len(dead), "bytes": len(doc.render())})
            else:
                for r in dead:
                    r.keep = True
    changed = True
    rounds = 0
    while changed and not budget.exhausted:
        rounds += 1
        changed = False
        if rounds == 1:
            run("skeleton", pass_skeleton)
        changed |= run("css-rules", pass_css_rules)
        changed |= run("dom", pass_dom)
        changed |= run("declarations", pass_declarations)
        changed |= run("attributes", pass_attributes)
        changed |= run("unwrap", pass_unwrap)
        changed |= run("text", pass_text)
        if rounds >= 6:
            break
    final = doc.render()
    return Result(final, len(initial), len(final), oracle.stats.calls,
                  round(time.monotonic() - t0, 1), not budget.exhausted, passes)


def standalone(markup: str, font_bytes: bytes) -> str:
    """Inline the block font so the repro needs nothing but a browser."""
    b64 = base64.b64encode(font_bytes).decode()
    return markup.replace("url(/__spotdiff/SpotdiffBlock.ttf)", f"url(data:font/ttf;base64,{b64})")


def pretty(markup: str) -> str:
    """Light formatting for publication: one element per line where it is safe (no text)."""
    return re.sub(r">\s*<(?!/)", ">\n<", markup)


__all__ = ["Oracle", "Symptom", "Doc", "build_doc", "reduce", "Result", "TARGET_ATTR",
           "CSS_ID", "standalone", "pretty", "NORMALISE_CSS", "json"]
