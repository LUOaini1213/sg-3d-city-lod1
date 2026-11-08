"""End to end on a small real sample cut from the committed derived inputs, plus the fail-loudly path."""

import copy
import csv
import json

import pytest
from shapely.geometry import box, mapping, shape

from conftest import ROOT
from lod1 import pipeline
from lod1.qa import QAError

DERIVED = ROOT / "data" / "derived"
# About 450 m x 450 m around Bishan Street 13 (HDB blocks, a school, shops).
CLIP = box(103.8455, 1.3475, 103.8495, 1.3515)


def _clip_elements(elements):
    out = []
    for e in elements:
        pts = e["geometry"] if e["type"] == "way" else [p for m in e["members"] for p in m["geometry"]]
        if pts and all(CLIP.contains(shape({"type": "Point", "coordinates": p})) for p in pts):
            out.append(e)
    return out


def make_sample(tmp_path, cfg, corrupt=0):
    slug = "sample"
    cfg["area"]["slug"] = slug
    d = tmp_path / "derived"
    d.mkdir()
    (d / f"{slug}_boundary.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"PLN_AREA_N": "SAMPLE"}, "geometry": mapping(CLIP)}]}))
    for k in ("current", "previous"):
        src = json.loads((DERIVED / f"bishan_osm_{k}.json").read_text(encoding="utf-8"))
        els = _clip_elements(src["elements"])
        for e in els[:corrupt] if k == "current" else []:
            g = e["geometry"] if e["type"] == "way" else e["members"][0]["geometry"]
            g[1], g[2] = g[2], g[1]  # swap two vertices: the ring now crosses itself
        (d / f"{slug}_osm_{k}.json").write_text(json.dumps({**src, "elements": els}))
    (d / f"hdb_property_{slug}.csv").write_text((DERIVED / "hdb_property_bishan.csv").read_text(encoding="utf-8"),
                                                encoding="utf-8")
    off = json.loads((DERIVED / "hdb_footprints_bishan.geojson").read_text(encoding="utf-8"))
    (d / f"hdb_footprints_{slug}.geojson").write_text(json.dumps(off))
    return d


def test_sample_runs_end_to_end(tmp_path, cfg):
    d = make_sample(tmp_path, cfg)
    out = tmp_path / "out"
    r = pipeline.run(cfg, d, out)
    assert r["status"] == "OK"
    assert r["buildings"] > 50
    assert r["output_invariants"]["failures"] == 0
    assert r["schema_validation"]["schema_valid"]
    cj = json.loads((out / "sample_lod1.city.json").read_text(encoding="utf-8"))
    bld = [co for co in cj["CityObjects"].values() if co["type"] == "Building"]
    assert len(bld) == r["buildings"]
    counts = {s: sum(1 for co in bld if co["attributes"]["height_source"] == s) for s in r["height_source"]}
    assert counts == {s: v["count"] for s, v in r["height_source"].items()}
    assert r["height_source"]["hdb_levels"]["count"] > 0
    gj = json.loads((out / "sample_footprints_wgs84.geojson").read_text(encoding="utf-8"))
    assert len(gj["features"]) == r["buildings"]
    lon, lat = gj["features"][0]["geometry"]["coordinates"][0][0]
    assert 103.8 < lon < 103.9 and 1.3 < lat < 1.4, "GeoJSON must keep WGS84 lon/lat"
    with open(out / "hdb_join_unmatched.csv", encoding="utf-8") as f:
        assert len(list(csv.DictReader(f))) == r["join"]["unmatched"]
    assert (out / "qa_report.md").read_text(encoding="utf-8").startswith("# QA report")
    # Same inputs, same outputs.
    out2 = tmp_path / "out2"
    pipeline.run(copy.deepcopy(cfg), d, out2)
    for name in ("results.json", "sample_lod1.city.json", "sample_lod1.glb", "qa_report.json"):
        assert (out / name).read_bytes() == (out2 / name).read_bytes(), name


def test_too_many_broken_footprints_abort_the_run(tmp_path, cfg):
    d = make_sample(tmp_path, cfg, corrupt=15)
    out = tmp_path / "out"
    with pytest.raises(QAError, match="quarantined"):
        pipeline.run(cfg, d, out)
    assert "Status: **FAILED**" in (out / "qa_report.md").read_text(encoding="utf-8")
    assert not (out / "results.json").exists()


def test_cli_exit_code_on_failure(tmp_path, cfg, monkeypatch):
    d = make_sample(tmp_path, cfg, corrupt=15)
    monkeypatch.setattr(pipeline, "load", lambda *a, **k: cfg)
    assert pipeline.main(["--derived", str(d), "--out", str(tmp_path / "o")]) == 2
