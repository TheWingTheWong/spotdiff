"""Publishable results from a run: verified repros, distinct-bug groups, votes, gallery page.

results/repros/<id>/   repro.html (standalone), repro.json, chrome.png, ladybird.png,
                       site-chrome.jpg, site-ladybird.jpg (crops of the replayed site, block font)
results/clusters.json  one entry per reduced pre-cluster, with its group and vote
site/index.html        the gallery (GitHub Pages copies results/repros next to it)
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from . import gallery
from .cluster import fingerprint, group_fingerprints, visible
from .report import vote


def _crop_jpeg(src: Path, dst: Path, center_y: float, height: int = 420) -> bool:
    """Crop a 1280x800 screenshot to a band around `center_y` and save it as JPEG (macOS sips)."""
    if not src.exists() or not shutil.which("sips"):
        return False
    top = int(max(0, min(800 - height, center_y - height / 2)))
    tmp = dst.with_suffix(".tmp.png")
    try:
        subprocess.run(["sips", "--cropOffset", str(top), "0", "-c", str(height), "1280", str(src),
                        "--out", str(tmp)], check=True, capture_output=True)
        subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "70", str(tmp),
                        "--out", str(dst)], check=True, capture_output=True)
    except subprocess.CalledProcessError:
        return False
    finally:
        tmp.unlink(missing_ok=True)
    return True


def export(repro_root: Path, out: Path, votes: dict | None = None) -> list[dict]:
    clusters = gallery.load_cluster_dirs(repro_root)
    votes = votes or {}
    dest = out / "repros"
    dest.mkdir(parents=True, exist_ok=True)
    items = []
    for c in clusters:
        d = dest / c["id"]
        d.mkdir(exist_ok=True)
        src = Path(c["dir"])
        for f in ("repro.html", "repro.json", "chrome.png", "ladybird.png"):
            shutil.copy(src / f, d / f)
        info = c["info"]
        ss = info.get("site_shots") or {}
        crops = {}
        for eng in ("chrome", "ladybird"):
            s = ss.get(eng, {})
            if "box" in s:
                cy = s["box"][1] - s["scroll_y"] + s["box"][3] / 2
                if _crop_jpeg(src / f"site-{eng}.png", d / f"site-{eng}.jpg", cy):
                    top = int(max(0, min(800 - 420, cy - 210)))
                    crops[eng] = {"top": top, "box": [s["box"][0], s["box"][1] - s["scroll_y"] - top,
                                                      s["box"][2], s["box"][3]]}
        fp = fingerprint((src / "reduced.html").read_text(), info["symptom"]["axis"])
        v = votes.get(c["id"])
        entry = {
            "id": c["id"], "key": c["key"], "sites": c["sites"], "site": info.get("site"),
            "tag": info.get("tag"), "symptom": info["symptom"], "chrome": info.get("chrome"),
            "ladybird": info.get("ladybird"), "initial_bytes": info.get("initial_bytes"),
            "final_bytes": info.get("final_bytes"), "seconds": info.get("seconds"),
            "oracle_calls": info.get("oracle_calls"), "status": info.get("status"),
            "fingerprint": sorted(fp), "crops": crops,
            "draws": visible({"chrome": info.get("chrome"), "ladybird": info.get("ladybird")}),
        }
        if v:
            entry["firefox"], entry["webkit"] = v.get("firefox"), v.get("webkit")
            entry["vote"] = vote(v | {"symptom": info["symptom"]})
        items.append(entry)
    groups = group_fingerprints([(e["id"], frozenset(e["fingerprint"])) for e in items])
    gid = {m: f"g{i:03d}" for i, g in enumerate(groups) for m in g}
    for e in items:
        e["group"] = gid[e["id"]]
    (out / "clusters.json").write_text(json.dumps(items, indent=1))
    return items
