"""Re-run the pipeline from data/derived/ into a temporary folder and compare with the committed outputs.

Numbers must match to 1e-9 (relative), every CityJSON vertex to the 1 mm grid, the GeoJSON exactly and the GLB geometry
to 1.5 mm. Two fields may legitimately
differ across machines and are reported but not compared: the cjval verdict where cjvalpy is not installed
(Linux), and file sizes that follow from it. Exit status 1 on any other difference.

Run:  python scripts/check_reproducible.py
"""

import json
import math
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from lod1 import gltf, pipeline  # noqa: E402
from lod1.config import load  # noqa: E402

ENV_DEPENDENT = {"schema_validation.cjval", "schema_validation.cjval_checks"}


def compare(a, b, path="", diffs=None):
    diffs = [] if diffs is None else diffs
    if path in ENV_DEPENDENT:
        return diffs
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            p = f"{path}.{k}" if path else k
            if p in ENV_DEPENDENT:
                continue
            if k not in a or k not in b:
                diffs.append(f"{p}: only in {'committed' if k in a else 're-run'}")
            else:
                compare(a[k], b[k], p, diffs)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            diffs.append(f"{path}: length {len(a)} vs {len(b)}")
        for i, (x, y) in enumerate(zip(a, b)):
            compare(x, y, f"{path}.{i}", diffs)
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        if not math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12):
            diffs.append(f"{path}: {a} vs {b}")
    elif a != b:
        diffs.append(f"{path}: {a!r} vs {b!r}")
    return diffs


def main():
    cfg = load()
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        pipeline.run(cfg, ROOT / "data" / "derived", out)
        diffs = []
        for name in ("results.json", "changes.json", "qa_report.json"):
            a = json.loads((ROOT / "outputs" / name).read_text(encoding="utf-8"))
            b = json.loads((out / name).read_text(encoding="utf-8"))
            diffs += [f"{name}: {d}" for d in compare(a, b)]
        cj = f"{cfg['area']['slug']}_lod1.city.json"
        a = json.loads((ROOT / "outputs" / cj).read_text(encoding="utf-8"))
        b = json.loads((out / cj).read_text(encoding="utf-8"))
        if a["CityObjects"] != b["CityObjects"]:
            diffs.append(f"{cj}: CityObjects differ")
        if len(a["vertices"]) != len(b["vertices"]):
            diffs.append(f"{cj}: {len(a['vertices'])} vs {len(b['vertices'])} vertices")
        else:
            worst = max((abs(p - q) for u, v in zip(a["vertices"], b["vertices"]) for p, q in zip(u, v)), default=0)
            if worst > 1:
                diffs.append(f"{cj}: a vertex moved by {worst} grid units")
        gj = f"{cfg['area']['slug']}_footprints_wgs84.geojson"
        if json.loads((ROOT / "outputs" / gj).read_text(encoding="utf-8")) != json.loads(
                (out / gj).read_text(encoding="utf-8")):
            diffs.append(f"{gj}: differs")
        glb = f"{cfg['area']['slug']}_lod1.glb"
        (_, p, t), (_, q, u) = gltf.read_glb(ROOT / "outputs" / glb), gltf.read_glb(out / glb)
        if p.shape != q.shape or not np.array_equal(t, u) or np.abs(p - q).max() > 0.0015:
            diffs.append(f"{glb}: geometry differs")
        for name in ("hdb_join_unmatched.csv", "hdb_join_mismatches.csv", "height_estimate_check.csv"):
            if (ROOT / "outputs" / name).read_text(encoding="utf-8") != (out / name).read_text(encoding="utf-8"):
                diffs.append(f"{name}: differs")
    if diffs:
        print("NOT reproducible:")
        for d in diffs[:50]:
            print("  ", d)
        return 1
    print("reproducible: re-run matches the committed outputs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
