"""Run the two-engine comparison over a list of sites. Resumable: one directory per site.

runs/<run>/sites/<site>/
    verdict.json        bucket, scores, top root differences with their cluster keys
    live.json, chrome.json, ladybird.json   geometry (gzip'd JSON)
    chrome.png, ladybird.png                first-viewport screenshots of the replayed page
    snapshot.mhtml.gz                       the frozen page (never published)
"""
from __future__ import annotations

import gzip
import json
import time
import traceback
from pathlib import Path

from .baseline import ALWAYS_UA, ua_key
from .engines import ChromeEngine, LadybirdEngine, start_engines
from .geometry import Geometry, box_delta, compare, diff_kind
from .ladybird import LadybirdCrash, LadybirdError, LadybirdTimeout
from .pipeline import CrawlFailed, capture, fidelity
from .replay import ReplayServer

FIDELITY_MIN = 0.90     # Chrome-live vs Chrome-replay below this: the snapshot is not the page
MATCH_SHARE_MIN = 0.99  # area share for the "layout match" verdict on the sensitivity table
TOL = 2.0

BUCKETS = ["crawl-failed", "render-unstable", "snapshot-unfaithful", "ladybird-crash", "ladybird-timeout",
           "dom-differs", "layout-match", "layout-differs"]


def save_geom(path: Path, g: Geometry) -> None:
    with gzip.open(path, "wt") as f:
        json.dump(g.to_json(), f, separators=(",", ":"))


def load_geom(path: Path) -> Geometry:
    with gzip.open(path, "rt") as f:
        return Geometry.from_json(json.load(f))


def classify_roots(engine, a: Geometry, b: Geometry, roots: list[int], ua_differs: set[str],
                   limit: int = 12) -> list[dict]:
    """Describe the biggest root differences: kind, delta, cluster key, UA status."""
    out = []
    for i in roots[:limit]:
        kind = diff_kind(a.boxes[i], b.boxes[i], TOL)
        d = box_delta(a.boxes[i], b.boxes[i])
        try:
            sk = engine.style_key(i) or []
        except Exception:
            sk = []
        tag = a.tags[i].split(" ", 1)[1]
        key = ua_key(tag, sk[5] if len(sk) > 5 else None, sk[6] if len(sk) > 6 else None,
                     bool(sk[7]) if len(sk) > 7 else False)
        ua = "widget" if tag in ALWAYS_UA else ("ua-default" if key in ua_differs else "")
        out.append({
            "index": i, "tag": tag, "kind": kind,
            "delta": [round(x, 2) for x in d],
            "chrome": a.boxes[i][:4], "ladybird": b.boxes[i][:4],
            "key": [tag, *(sk[1:5] if len(sk) >= 5 else []), kind] + (["svg"] if len(sk) > 8 and sk[8] else []),
            "ua": ua,
        })
    return out


def process_site(site: str, out: Path, ce: ChromeEngine, le: LadybirdEngine, server: ReplayServer,
                 ua_differs: set[str], control: bool = False) -> dict:
    t0 = time.monotonic()
    v: dict = {"site": site, "bucket": None}
    try:
        cap = capture(ce, site)
    except CrawlFailed as e:
        v.update(bucket="crawl-failed", error=str(e)[:300])
        return v
    v["url"], v["final_url"] = cap.url, cap.final_url
    if cap.snap.main.content_type not in ("text/html", "application/xhtml+xml"):
        v.update(bucket="not-html", error=f"main document is {cap.snap.main.content_type}")
        return v
    with gzip.open(out / "snapshot.mhtml.gz", "wt", encoding="utf-8", errors="surrogateescape") as f:
        f.write(cap.mhtml)
    server.snapshots.clear()
    server._cache.clear()
    page_url = server.add_snapshot(site, cap.snap)
    v["parts"] = len(cap.snap.parts)
    v["mhtml_bytes"] = cap.mhtml_bytes
    save_geom(out / "live.json.gz", cap.live)

    ce.load(page_url, settle=0.3)
    a = ce.geometry()
    ce.screenshot(out / "chrome.png")
    save_geom(out / "chrome.json.gz", a)
    v["elements"] = len(a.tags)
    v["fidelity"] = round(fidelity(cap.live, a, TOL), 4)
    v["misses"] = len(server.misses)
    server.misses.clear()

    try:
        le.load(page_url, settle=0.3)
        b = le.geometry()
        le.screenshot(out / "ladybird.png")
    except LadybirdTimeout as e:
        v.update(bucket="ladybird-timeout", error=str(e)[:300])
        le.restart()
        return v
    except (LadybirdCrash, LadybirdError) as e:
        v.update(bucket="ladybird-crash", error=str(e)[:300])
        le.restart()
        return v
    save_geom(out / "ladybird.json.gz", b)
    v["fonts"] = [a.fonts, b.fonts]
    v["stable"] = [a.stable, b.stable]

    if control:
        # Noise floor: the same engine twice on the same bytes.
        ce.load(page_url, settle=0.3)
        a2 = ce.geometry()
        le.load(page_url, settle=0.3)
        b2 = le.geometry()
        ca, cb = compare(a, a2, TOL), compare(b, b2, TOL)
        v["control"] = {
            "chrome_vs_chrome": {"comparable": ca.comparable, "roots": len(ca.roots),
                                 "match_share": round(ca.match_share, 5)},
            "ladybird_vs_ladybird": {"comparable": cb.comparable, "roots": len(cb.roots),
                                     "match_share": round(cb.match_share, 5)},
        }

    if not (a.stable and b.stable):
        v["bucket"] = "render-unstable"  # the page kept changing in one engine; not comparable
    elif v["fidelity"] < FIDELITY_MIN:
        v["bucket"] = "snapshot-unfaithful"
    d = compare(a, b, TOL)
    if not d.comparable:
        v.update(bucket=v["bucket"] or "dom-differs", dom=d.reason)
        v["seconds"] = round(time.monotonic() - t0, 1)
        return v
    v["match_share"] = round(d.match_share, 5)
    v["size_diff"], v["pos_diff"], v["leaves"] = len(d.size_diff), len(d.pos_diff), len(d.leaves)
    v["roots_total"] = len(d.roots)
    v["roots"] = classify_roots(ce, a, b, d.roots, ua_differs)
    v["author_roots"] = sum(1 for r in v["roots"] if not r["ua"])
    # Sensitivity: verdict under other tolerances
    sens = {}
    for tol in (1.0, 2.0, 5.0):
        dd = compare(a, b, tol)
        sens[str(tol)] = {"roots": len(dd.roots), "match_share": round(dd.match_share, 5)}
    for depth_vh in (1, 3):
        dd = compare(a, b, TOL, depth=depth_vh * (a.vh or 800))
        sens[f"depth{depth_vh}"] = round(dd.match_share, 5)
    v["sensitivity"] = sens
    if v["bucket"] is None:
        v["bucket"] = "layout-differs" if v["author_roots"] or d.match_share < MATCH_SHARE_MIN else "layout-match"
    v["seconds"] = round(time.monotonic() - t0, 1)
    return v


def run(sites: list[str], run_dir: Path, control_first: int = 0, limit: int | None = None,
        log=print, shard: tuple[int, int] = (0, 1)) -> None:
    sites_dir = run_dir / "sites"
    sites_dir.mkdir(parents=True, exist_ok=True)
    meta_path = run_dir / "meta.json"
    ua_path = run_dir / "ua-baseline.json"
    (ce, le), server = start_engines(), ReplayServer()
    try:
        if not ua_path.exists():
            from . import baseline
            ua_path.write_text(json.dumps(baseline.run(ce, le, server, TOL), indent=1))
        ua = json.loads(ua_path.read_text())
        ua_differs = {k for k, r in ua.items() if r["differs"]}
        if not meta_path.exists():
            from .ladybird import DEFAULT_APP, ladybird_version
            meta_path.write_text(json.dumps({
                "started": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "ladybird": ladybird_version(DEFAULT_APP),
                "chrome": ce.c.call("Browser.getVersion", session=False).get("product"),
                "viewport": [1280, 800], "tolerance_px": TOL, "fidelity_min": FIDELITY_MIN,
                "match_share_min": MATCH_SHARE_MIN,
            }, indent=1))
        done = 0
        for n, site in enumerate(sites):
            if limit is not None and done >= limit:
                break
            if n % shard[1] != shard[0]:
                continue
            d = sites_dir / site
            if (d / "verdict.json").exists():
                continue
            d.mkdir(exist_ok=True)
            v = None
            for attempt in (1, 2):
                try:
                    v = process_site(site, d, ce, le, server, ua_differs, control=n < control_first)
                    break
                except Exception as e:  # noqa: BLE001 - a browser died or hung: restart, retry once
                    v = {"site": site, "bucket": "crawl-failed", "error": "internal: " + repr(e)[:300],
                         "trace": traceback.format_exc()[-800:]}
                    for eng in (ce, le):
                        try:
                            eng.close()
                        except Exception:
                            pass
                    ce, le = start_engines()
            v["rank"] = n + 1
            (d / "verdict.json").write_text(json.dumps(v, indent=1))
            done += 1
            log(f"{n + 1:5d} {site:32s} {v['bucket']:20s} fid={v.get('fidelity', '-')} "
                f"share={v.get('match_share', '-')} roots={v.get('author_roots', '-')} "
                f"{v.get('seconds', '-')}s")
    finally:
        for x in (ce, le, server):
            try:
                x.close()
            except Exception:
                pass


def extra_control(run_dir: Path, n: int, log=print) -> list[dict]:
    """Noise floor on more sites: render each stored snapshot twice per engine and compare.
    Picks compared sites (by rank) that had no control in the census. Appends to control.json."""
    import gzip as _gzip

    from .snapshot import parse_mhtml

    path = run_dir / "control.json"
    done = json.loads(path.read_text()) if path.exists() else []
    have = {c["site"] for c in done}
    cands = []
    for vf in sorted((run_dir / "sites").glob("*/verdict.json")):
        v = json.loads(vf.read_text())
        if v.get("bucket") in ("layout-match", "layout-differs") and "control" not in v \
                and v["site"] not in have and v.get("rank", 10**9) <= 1000:
            cands.append(v)
    cands.sort(key=lambda v: v["rank"])
    (ce, le), server = start_engines(), ReplayServer()
    try:
        for v in cands[:n]:
            d = run_dir / "sites" / v["site"]
            with _gzip.open(d / "snapshot.mhtml.gz", "rt", encoding="utf-8", errors="surrogateescape") as f:
                snap = parse_mhtml(f.read())
            server.snapshots.clear()
            server._cache.clear()
            url = server.add_snapshot(v["site"], snap)
            gs = {}
            for name, eng in (("chrome", ce), ("ladybird", le)):
                eng.load(url, settle=0.3)
                g1 = eng.geometry()
                eng.load(url, settle=0.3)
                g2 = eng.geometry()
                c = compare(g1, g2, TOL)
                gs[f"{name}_vs_{name}"] = {"comparable": c.comparable, "roots": len(c.roots),
                                           "match_share": round(c.match_share, 5)}
            done.append({"site": v["site"], "rank": v["rank"], **gs})
            path.write_text(json.dumps(done, indent=1))
            log(f"{v['rank']:5d} {v['site']:30s} {gs}")
    finally:
        for x in (ce, le, server):
            try:
                x.close()
            except Exception:
                pass
    return done
