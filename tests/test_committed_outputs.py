"""The committed outputs must agree with each other and with the committed inputs."""

import csv
import json
import os
from collections import Counter

import numpy as np
import pytest

import mutate
from conftest import ROOT
from lod1 import cityjson, gltf
from lod1.extrude import GROUND, shell_is_closed, shell_volume, surface_vector_area
from lod1.fetch import sha256_file

OUT = ROOT / "outputs"


@pytest.fixture(scope="module")
def results():
    return json.loads((OUT / "results.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def model(results):
    return json.loads((OUT / results["outputs"]["cityjson"]["file"]).read_text(encoding="utf-8"))


def _buildings(doc):
    return {k: v for k, v in doc["CityObjects"].items() if v["type"] == "Building"}


def test_results_recount_from_the_model(results, model):
    b = _buildings(model)
    assert len(b) == results["buildings"] == results["output_invariants"]["buildings_checked"]
    assert len(model["CityObjects"]) == results["outputs"]["cityjson"]["city_objects"]
    assert len(model["vertices"]) == results["outputs"]["cityjson"]["vertices"]
    src = Counter(co["attributes"]["height_source"] for co in b.values())
    assert {k: v["count"] for k, v in results["height_source"].items()} == {k: src.get(k, 0) for k in
                                                                              results["height_source"]}
    joins = Counter(co["attributes"].get("hdb_join") for co in b.values())
    assert joins["address"] + joins["spatial"] == results["join"]["osm_buildings_joined"]
    assert round(sum(co["attributes"]["footprint_area_m2"] for co in b.values()) / 1e4, 1) == pytest.approx(
        results["footprint_area_ha"], abs=0.1)
    assert sum(results["height_source"][k]["count"] for k in results["height_source"]) == results["buildings"]
    assert results["inputs"]["candidates"] - results["qa"]["hard_quarantined"] == results["buildings"]


def test_every_solid_in_the_committed_model_is_closed_and_has_the_right_volume(model):
    scale = model["transform"]["scale"][0]
    verts = np.asarray(model["vertices"], dtype=float) * scale
    for coid, co in _buildings(model).items():
        vol, area = 0.0, 0.0
        for shell, values in cityjson.building_solids(model, coid):
            assert shell_is_closed(shell), coid
            vol += shell_volume(verts, shell)
            area += -surface_vector_area(verts, shell[values.index(GROUND)])[2]
        h = co["attributes"]["height_m"]
        assert vol == pytest.approx(area * h, rel=1e-6), coid
        assert area == pytest.approx(co["attributes"]["footprint_area_m2"], abs=0.01), coid


def test_extent_and_crs(model):
    md = model["metadata"]
    assert md["referenceSystem"].endswith("/EPSG/0/3414")
    v = np.asarray(model["vertices"], dtype=float) * model["transform"]["scale"][0] + model["transform"]["translate"]
    assert md["geographicalExtent"] == pytest.approx([*v.min(axis=0), *v.max(axis=0)], abs=0.001)
    # Bishan in SVY21: roughly 27-32 km east, 35-39 km north.
    assert 26000 < v[:, 0].min() < v[:, 0].max() < 33000
    assert 34000 < v[:, 1].min() < v[:, 1].max() < 40000


def test_glb_matches_results(results):
    gl, pos, tri = gltf.read_glb(OUT / results["outputs"]["glb"]["file"])
    assert len(tri) == results["outputs"]["glb"]["triangles"]
    assert len(pos) == results["outputs"]["glb"]["vertices"]


def test_geojson_keeps_wgs84_originals(results):
    gj = json.loads((OUT / "bishan_footprints_wgs84.geojson").read_text(encoding="utf-8"))
    assert len(gj["features"]) == results["buildings"]
    xs = [c[0] for f in gj["features"][:200] for c in f["geometry"]["coordinates"][0]
          if f["geometry"]["type"] == "Polygon"]
    assert all(103.80 < x < 103.88 for x in xs)


def test_derived_inputs_match_manifest():
    manifest = json.loads((ROOT / "data" / "sources.json").read_text(encoding="utf-8"))
    assert manifest["derived"], "no derived files recorded"
    for d in manifest["derived"]:
        assert sha256_file(ROOT / d["file"]) == d["sha256"], d["file"]
    for s in manifest["sources"]:
        for k in ("url", "retrieved_utc", "sha256", "licence", "licence_url", "title", "publisher"):
            assert s.get(k), (s["key"], k)


def test_unmatched_csv_matches_results(results):
    with open(OUT / "hdb_join_unmatched.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == results["join"]["unmatched"]
    assert dict(Counter(r["reason"] for r in rows)) == results["join"]["unmatched_by_reason"]


@pytest.mark.skipif(os.environ.get("MUTATION_RUN") == "1", reason="written by tests/mutate.py itself")
def test_mutation_report_all_killed():
    rep = json.loads((OUT / "mutation_report.json").read_text(encoding="utf-8"))
    assert rep["killed"] == rep["mutants"] and rep["survived"] == [] and rep["invalid"] == []
    # The report covers exactly the mutants defined now, none of them skipped.
    assert rep["skipped"] == []
    assert [(r["id"], r["file"], r["bug"]) for r in rep["results"]] == [
        (m[0], m[1], m[4]) for m in mutate.MUTANTS + mutate.NEW_MUTANTS]
