"""Mutation test of the test suite: plant one deliberate bug at a time and check that some test fails.

Steps:
  1. copy src/, tests/, config/, schemas/ and data/derived/ into .mutation/work (the repository is never edited);
  2. run the unmodified suite there - it must pass;
  3. for each mutant: apply exactly one text replacement (the target text must occur exactly once), byte-compile
     the file, run the suite with -x, record killed / survived, restore the file;
  4. write outputs/mutation_report.json and exit non-zero if any mutant survived.

Run:  python tests/mutate.py            (about 20 pytest runs)
      python tests/mutate.py --list     (show the mutants only)
"""

import argparse
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".mutation" / "work"
REPORT = ROOT / "outputs" / "mutation_report.json"

# (id, file, original text, mutated text, what the bug means)
MUTANTS = [
    ("M01", "src/lod1/extrude.py", "for x, y in reversed(r)] for r in rings])",
     "for x, y in r] for r in rings])", "ground surface not reversed (normal points up)"),
    ("M02", "src/lod1/extrude.py", "pool.get((bx, by, z1)),\n                           pool.get((ax, ay, z1))]])",
     "pool.get((ax, ay, z1)),\n                           pool.get((bx, by, z1))]])", "wall quad vertex order broken"),
    ("M03", "src/lod1/extrude.py", "z1 = int(round(height_m / scale))", "z1 = int(round(height_m / scale)) - 1",
     "roof 1 mm too low"),
    ("M04", "src/lod1/extrude.py", "return all(c == 1 and edges.get((b, a)) == 1 for (a, b), c in edges.items())",
     "return all(c >= 1 for (a, b), c in edges.items())", "closedness check ignores reverse edges"),
    ("M05", "src/lod1/extrude.py", "return v / 3.0", "return v / 6.0", "volume formula off by a factor"),
    ("M06", "src/lod1/buildings.py", "if g.area < min_area:", "if g.area < min_area / 10:",
     "sliver threshold ten times too small"),
    ("M07", "src/lod1/buildings.py", "key = shapely.normalize(b.geom).wkb", "key = b.geom.wkb",
     "duplicate-geometry check not normalised"),
    ("M08", "src/lod1/buildings.py", "return orient(geom, sign=1.0)", "return orient(geom, sign=-1.0)",
     "footprints oriented clockwise"),
    ("M09", "src/lod1/buildings.py", 'check = "near_duplicate" if frac >= 0.95 else "overlap"',
     'check = "near_duplicate" if frac >= 0.5 else "overlap"', "near-duplicate threshold too loose"),
    ("M10", "src/lod1/heights.py", "    elif hdb_lv:\n        h, src, levels = hdb_lv * storey",
     "    elif hdb_lv and not osm_lv:\n        h, src, levels = hdb_lv * storey", "OSM levels beat HDB levels"),
    ("M11", "src/lod1/heights.py", "elif explicit <= 0:", "elif explicit < 0:", "height of zero accepted"),
    ("M12", "src/lod1/heights.py", "if osm_lv and hdb_lv and abs(osm_lv - hdb_lv) > 1:",
     "if osm_lv and hdb_lv and abs(osm_lv - hdb_lv) > 3:", "levels disagreement threshold too loose"),
    ("M13", "src/lod1/address.py", 'if t == "ST" and i == 0 and len(tokens) > 1:', "if False:",
     "leading ST no longer means SAINT"),
    ("M14", "src/lod1/address.py", 'm = re.fullmatch(r"0*(\\d+)([A-Z]?)", s)', 'm = re.fullmatch(r"(\\d+)([A-Z]?)", s)',
     "leading zeros of block numbers kept"),
    ("M15", "src/lod1/join.py", "SPATIAL_MIN_IOU = 0.5", "SPATIAL_MIN_IOU = 0.02",
     "spatial fallback accepts tiny overlaps"),
    ("M16", "src/lod1/join.py", "            if r >= OVERLAP_MIN:\n                checks[\"confirmed\"] += 1",
     "            if r >= 0.0:\n                checks[\"confirmed\"] += 1", "address-join check never reports a mismatch"),
    ("M17", "src/lod1/crs.py", "_INV = Transformer.from_crs(SVY21, WGS84, always_xy=True)",
     "_INV = Transformer.from_crs(SVY21, WGS84)", "inverse transform swaps lat/lon"),
    ("M18", "src/lod1/changes.py", "COVER_MIN = 0.5", "COVER_MIN = 0.0", "every added building counted as remapped"),
    ("M19", "src/lod1/cityjson.py", "        if rel > tol:", "        if rel > tol * 1000:",
     "volume invariant tolerance 1000x too loose"),
    ("M20", "src/lod1/qa.py", "    if frac > max_fraction:", "    if frac > max_fraction * 10:",
     "quarantine gate 10x too permissive"),
]


def copy_tree():
    if WORK.exists():
        shutil.rmtree(WORK)
    shutil.copytree(ROOT, WORK, ignore=shutil.ignore_patterns(
        ".git", ".venv", ".mutation", "raw", "__pycache__", "*.pyc", ".pytest_cache", "figures"))


def run_pytest(extra=()):
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *extra, "tests"]
    # MUTATION_RUN skips the README / mutation-report checks: they only compare committed files with each other.
    env = {**os.environ, "MUTATION_RUN": "1"}
    p = subprocess.run(cmd, cwd=WORK, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    tail = p.stdout.strip().splitlines()[-1] if p.stdout.strip() else p.stderr.strip()[-200:]
    return p.returncode, tail


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args(argv)
    if args.list:
        for m in MUTANTS:
            print(m[0], m[1], "-", m[4])
        return 0
    copy_tree()
    code, tail = run_pytest()
    print("baseline:", tail, flush=True)
    if code != 0:
        print("unmodified suite does not pass; mutation results would be meaningless")
        return 2
    baseline = int(re.search(r"(\d+) passed", tail).group(1))
    rows = []
    for mid, rel, old, new, what in MUTANTS:
        path = WORK / rel
        text = path.read_text(encoding="utf-8")
        n = text.count(old)
        if n != 1:
            rows.append({"id": mid, "file": rel, "bug": what, "status": f"target found {n} times"})
            print(mid, "TARGET NOT UNIQUE", n)
            continue
        path.write_text(text.replace(old, new), encoding="utf-8")
        try:
            py_compile.compile(str(path), doraise=True)
        except py_compile.PyCompileError as e:
            rows.append({"id": mid, "file": rel, "bug": what, "status": "does not compile"})
            print(mid, "COMPILE ERROR", e)
            path.write_text(text, encoding="utf-8")
            continue
        code, tail = run_pytest(["-x"])
        path.write_text(text, encoding="utf-8")
        status = "killed" if code != 0 else "survived"
        rows.append({"id": mid, "file": rel, "bug": what, "status": status, "pytest": tail})
        print(mid, status.upper(), "-", what, "|", tail, flush=True)
    killed = sum(r["status"] == "killed" for r in rows)
    report = {"baseline_tests": baseline, "mutants": len(MUTANTS), "killed": killed,
              "survived": [r["id"] for r in rows if r["status"] == "survived"],
              "invalid": [r["id"] for r in rows if r["status"] not in ("killed", "survived")],
              "results": rows}
    REPORT.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"killed {killed}/{len(MUTANTS)}")
    shutil.rmtree(WORK.parent, ignore_errors=True)
    return 0 if killed == len(MUTANTS) else 1


if __name__ == "__main__":
    sys.exit(main())
