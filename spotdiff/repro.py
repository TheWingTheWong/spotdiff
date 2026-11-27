"""Reduce one root difference of a censused site to a standalone, verified repro."""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import re
import time
from pathlib import Path

from . import css as cssm
from . import fontgen
from .geometry import box_delta, compare, diff_kind
from .pipeline import prepare_reduction
from .reduce import AXES, Doc, Oracle, Symptom, build_doc, reduce, standalone
from .snapshot import parse_mhtml

PRUNE_JS = r"""(function (sels) {
  return sels.map(s => { try { return !!document.querySelector(s); } catch (e) { return true; } });
})"""


LOCAL_REF = re.compile(r"/o/(?:https?|cid)/[^\s\"'()<>,]+")


def inline_resources(markup: str, snap) -> str:
    """Replace references to replay-server paths with data: URLs from the snapshot, so a repro
    renders the same when opened as a plain file. Unknown references become empty data URLs."""
    from urllib.parse import urlsplit

    from .snapshot import from_local, resolve

    def sub(m: re.Match) -> str:
        u = urlsplit(m.group(0).replace("&amp;", "&"))
        url = from_local(u.path, u.query)
        part = resolve(snap, url) if url else None
        if part is None:
            return "data:,"
        return f"data:{part.content_type};base64,{base64.b64encode(part.body).decode()}"

    return LOCAL_REF.sub(sub, markup)


def chrome_prune_hint(chrome, server):
    """Rules none of whose selectors could match the current document (state pseudo-classes
    stripped), plus @font-face and @keyframes (the normalisation disables both)."""

    def hint(doc: Doc):
        url = server.add_html("prune", doc.render())
        chrome.load(url)
        rules = [r for r in cssm.iter_rules(doc.rules) if r.children is None and r.raw is None]
        dead, ask, owners = [], [], []
        for r in rules:
            pre = r.prelude.strip()
            low = pre.lower()
            if low.startswith(("@font-face", "@keyframes", "@-webkit-keyframes", "@page",
                               "@counter-style", "@property", "@font-feature-values")):
                dead.append(r)
                continue
            if low.startswith("@"):
                continue
            sels = [cssm.matchable(s) for s in cssm.selectors(pre)]
            owners.append((r, len(ask), len(sels)))
            ask += sels
        if ask:
            res = chrome.eval(f"{PRUNE_JS}({json.dumps(ask)})")
            for r, start, n in owners:
                if not any(res[start:start + n]):
                    dead.append(r)
        return dead

    return hint


def measure_pair(chrome, ladybird, url):
    chrome.load(url, settle=0.3)
    a = chrome.geometry()
    ladybird.load(url, settle=0.3)
    b = ladybird.geometry()
    return a, b


def symptom_for(a, b, index: int) -> Symptom | None:
    kind = diff_kind(a.boxes[index], b.boxes[index])
    if kind == "none":
        return None
    d = box_delta(a.boxes[index], b.boxes[index])[AXES[kind]]
    return Symptom(kind, 1 if d > 0 else -1, round(d, 2))


def verify(chrome, ladybird, server, markup: str, symptom: Symptom, tol: float = 2.0) -> dict:
    """Fresh render of a final repro in both engines: does the symptom still hold?"""
    o = Oracle(chrome, ladybird, server, symptom, tol)
    url = server.add_html("verify", markup)
    c = o.measure(chrome, url)
    lb = o.measure(ladybird, url)
    ok = bool(c and lb and c["t"] and lb["t"] and c["h"] == lb["h"]
              and (not symptom.tag or c.get("tag") == symptom.tag)
              and symptom.holds(c["t"], lb["t"], tol))
    return {"verified": ok, "chrome": c and c["t"], "ladybird": lb and lb["t"]}


SCROLL_TO_JS = "(function(y){window.scrollTo(0, Math.max(0, y - 300)); return scrollY})"


def site_shots(chrome, ladybird, url: str, a, b, index: int, out_dir: Path) -> dict:
    """Screenshots of the replayed page in both engines, both scrolled to the same offset (300 px
    above the element's top in Chrome), so the two images can be compared pixel for pixel."""
    shots = {}
    y_target = float(a.boxes[index][1])
    for name, eng, g in (("chrome", chrome, a), ("ladybird", ladybird, b)):
        try:
            eng.load(url, settle=0.3)
            eng.geometry()  # waits for the block font
            y = eng.eval(f"{SCROLL_TO_JS}({y_target})")
            eng.screenshot(out_dir / f"site-{name}.png")
            shots[name] = {"scroll_y": y, "box": g.boxes[index][:4]}
        except Exception as e:  # noqa: BLE001 - a missing screenshot is not fatal
            shots[name] = {"error": str(e)[:200]}
    return shots


def reduce_site_root(site_dir: Path, root_index: int, out_dir: Path, chrome, ladybird, server,
                     seconds: float = 1200, log=None) -> dict:
    """Reduce difference `root_index` (element index) of a censused site. Writes repro files."""
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    with gzip.open(site_dir / "snapshot.mhtml.gz", "rt", encoding="utf-8", errors="surrogateescape") as f:
        snap = parse_mhtml(f.read())
    server.snapshots.clear()
    server._cache.clear()
    url = server.add_snapshot(site_dir.name, snap)
    a, b = measure_pair(chrome, ladybird, url)
    info: dict = {"site": site_dir.name, "root": root_index}
    d = compare(a, b)
    if not d.comparable or root_index >= len(a.tags):
        info["status"] = "not-comparable"
        return info
    sym = symptom_for(a, b, root_index)
    if sym is None:
        info["status"] = "difference-gone"
        return info
    info["symptom"] = sym.__dict__
    info["tag"] = a.tags[root_index].split(" ", 1)[1]
    info["site_shots"] = site_shots(chrome, ladybird, url, a, b, root_index, out_dir)
    markup = prepare_reduction(chrome, server, url, root_index)
    if markup is None:
        info["status"] = "prepare-failed"
        return info
    # pin the target's namespace and tag: an SVG <path> must not drift into an HTML <path>
    chrome.load(server.add_html("tagcheck", markup))
    sym.tag = (chrome.eval("(() => { const t = document.querySelector('[data-spotdiff-target]'); "
                           "return t ? (t.namespaceURI === 'http://www.w3.org/2000/svg' ? 'svg:' : 'html:')"
                           " + t.localName : '' })()") or "")
    sym.drawn = a.boxes[root_index][2] > 0 and a.boxes[root_index][3] > 0
    info["symptom"] = sym.__dict__
    oracle = Oracle(chrome, ladybird, server, sym)
    doc = build_doc(markup)
    start = doc.render()
    if not oracle(start):
        info["status"] = "start-not-interesting"
        return info
    oracle.cache.clear()
    if not oracle(start):  # a difference that comes and goes would mislead every later step
        info["status"] = "flaky"
        return info
    try:
        res = reduce(doc, oracle, seconds=seconds, log=log,
                     prune_hint=chrome_prune_hint(chrome, server))
    except ValueError:
        info["status"] = "start-not-interesting"
        return info
    final = inline_resources(standalone(res.markup, fontgen.PATH.read_bytes()), snap)
    v = verify(chrome, ladybird, server, final, sym)
    if not v["verified"]:
        v = verify(chrome, ladybird, server, final, sym)  # one retry: a cold image cache can lag
    (out_dir / "repro.html").write_text(final)
    (out_dir / "reduced.html").write_text(res.markup)  # same, font by local path (smaller)
    chrome.load(server.add_html("shot", final))
    chrome.screenshot(out_dir / "chrome.png")
    ladybird.load(server.add_html("shot", final))
    ladybird.screenshot(out_dir / "ladybird.png")
    info.update(
        status="reduced" if res.complete else "partial",
        initial_bytes=res.initial_bytes, final_bytes=res.final_bytes,
        oracle_calls=res.oracle_calls, seconds=round(time.monotonic() - t0, 1),
        lb_failures=oracle.stats.lb_failures, passes=res.passes, **v,
    )
    (out_dir / "repro.json").write_text(json.dumps(info, indent=1))
    return info


def reduce_all(run: Path, out: Path, seconds: float = 1200, max_clusters: int | None = None,
               min_sites: int = 1, log=print, shard: tuple[int, int] = (0, 1),
               only: set[str] | None = None) -> None:
    """Reduce one representative per pre-cluster, biggest clusters first. Resumable."""
    from .cluster import choose_representative, collect
    from .engines import ChromeEngine, LadybirdEngine, start_engines
    from .replay import ReplayServer

    groups = collect(run)
    # visible differences first, then by how many sites show them
    order = sorted(groups.items(), key=lambda kv: (kv[0].endswith("|invisible"), -len(kv[1]), kv[0]))
    out.mkdir(parents=True, exist_ok=True)
    (out / "preclusters.json").write_text(json.dumps(
        [{"key": k, "sites": [m["site"] for m in ms]} for k, ms in order], indent=1))
    (ce, le), server = start_engines(), ReplayServer()
    try:
        done = 0
        for ci, (key, members) in enumerate(order):
            if max_clusters is not None and done >= max_clusters:
                break
            if len(members) < min_sites:
                break
            if ci % shard[1] != shard[0]:
                continue
            d = out / ("k" + hashlib.sha1(key.encode()).hexdigest()[:10])
            if only is not None and d.name not in only:
                continue
            if (d / "result.json").exists():
                # already reduced: refresh the member list (the census may have grown since)
                prev = json.loads((d / "result.json").read_text())
                prev.update(sites=len(members), members=[m["site"] for m in members])
                (d / "result.json").write_text(json.dumps(prev, indent=1))
                continue
            tried = []
            # try up to 3 members: a difference can vanish when the page is replayed again
            for m in sorted(members, key=lambda m: m is not choose_representative(members))[:2]:
                try:
                    info = reduce_site_root(run / "sites" / m["site"], m["index"], d, ce, le, server,
                                            seconds=seconds)
                except Exception as e:  # noqa: BLE001
                    info = {"site": m["site"], "root": m["index"], "status": "error: " + repr(e)[:200]}
                    for eng in (ce, le):
                        try:
                            eng.close()
                        except Exception:
                            pass
                    ce, le = start_engines()
                tried.append({k: v for k, v in info.items() if k != "passes"})
                if info.get("status") in ("reduced", "partial"):
                    break
            res = {"cluster": d.name, "key": key, "sites": len(members), "members": [m["site"] for m in members],
                   "attempts": tried, "result": tried[-1] if tried else None}
            d.mkdir(parents=True, exist_ok=True)
            (d / "result.json").write_text(json.dumps(res, indent=1))
            done += 1
            r = res["result"] or {}
            log(f"{d.name} {len(members):4d} sites  {key[:60]:60s} {r.get('status')} "
                f"{r.get('initial_bytes', '-')}->{r.get('final_bytes', '-')}B {r.get('seconds', '-')}s "
                f"verified={r.get('verified')}")
    finally:
        for x in (ce, le, server):
            try:
                x.close()
            except Exception:
                pass
