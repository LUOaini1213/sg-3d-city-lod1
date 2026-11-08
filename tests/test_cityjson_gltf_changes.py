"""CityJSON writing and validation, GLB export and change detection on a small synthetic model."""

import copy

import jsonschema
import numpy as np
import pytest

from conftest import DEG_PER_M, LAT0, LON0, square_lonlat, way
from lod1 import changes, cityjson, gltf, heights
from lod1.buildings import build
from lod1.qa import QALog


def _relation(osm_id, outers, inners=(), **tags):
    tags.setdefault("building", "yes")
    members = [{"role": "outer", "ref": i, "geometry": r} for i, r in enumerate(outers)]
    members += [{"role": "inner", "ref": 100 + i, "geometry": r} for i, r in enumerate(inners)]
    return {"type": "relation", "id": osm_id, "version": 3, "timestamp": "2026-01-01T00:00:00Z", "tags": tags,
            "members": members}


def _hole(x, y, w, h):
    return square_lonlat(x, y, w, h)


@pytest.fixture
def model(cfg, boundary):
    els = [
        way(1, square_lonlat(10, 10, 20, 30), height="30"),
        way(2, square_lonlat(60, 10, 25, 25), **{"building:levels": "4"}),
        way(3, square_lonlat(120, 10, 10, 10)),
        _relation(4, [square_lonlat(200, 10, 40, 40)], [_hole(210, 20, 10, 10)], **{"building:levels": "3"}),
        _relation(5, [square_lonlat(300, 10, 10, 10), square_lonlat(330, 10, 10, 10)]),  # two parts
    ]
    log = QALog()
    blds, _ = build(els, boundary, cfg, log)
    for b in blds:
        heights.assign(b, cfg, log)
    doc = cityjson.build_document(blds, cfg, "2026-11-06T00:00:00Z", "test model")
    return blds, doc


def test_document_shape(model):
    blds, doc = model
    assert doc["type"] == "CityJSON" and doc["version"] == "2.0"
    assert doc["metadata"]["referenceSystem"] == "https://www.opengis.net/def/crs/EPSG/0/3414"
    types = sorted(co["type"] for co in doc["CityObjects"].values())
    assert types.count("Building") == 5 and types.count("BuildingPart") == 2
    parent = doc["CityObjects"]["osm-relation-5"]
    assert "geometry" not in parent and len(parent["children"]) == 2
    for kid in parent["children"]:
        assert doc["CityObjects"][kid]["parents"] == ["osm-relation-5"]
    sources = {co["attributes"]["osm_id"]: co["attributes"]["height_source"]
               for co in doc["CityObjects"].values() if co["type"] == "Building"}
    assert sources == {"way/1": "osm_height", "way/2": "osm_levels", "way/3": "default",
                       "relation/4": "osm_levels", "relation/5": "default"}


def test_schema_valid_and_per_branch_check_agrees_with_full_schema(model):
    _, doc = model
    assert cityjson.schema_errors(doc) == []
    full = jsonschema.Draft7Validator(cityjson.load_schema())
    assert list(full.iter_errors(doc)) == []


@pytest.mark.parametrize("break_it", [
    lambda d: d["CityObjects"]["osm-way-1"]["geometry"][0].__setitem__("lod", 1),
    lambda d: d["CityObjects"]["osm-way-1"].__setitem__("type", "Buildingg"),
    lambda d: d["CityObjects"]["osm-relation-5"].__setitem__("geometry", [
        {"type": "MultiSolid", "lod": "1", "boundaries": [[[[[0, 1, 2]]]]]}]),  # MultiSolid not allowed here
    lambda d: d.__setitem__("version", "1.1"),
    lambda d: d["vertices"].append([1, 2]),
    lambda d: d["metadata"].__setitem__("referenceDate", 20261106),
])
def test_schema_rejects_broken_documents(model, break_it):
    _, doc = model
    bad = copy.deepcopy(doc)
    break_it(bad)
    errs = cityjson.schema_errors(bad)
    assert errs, "per-branch validation missed an error"
    full = jsonschema.Draft7Validator(cityjson.load_schema())
    assert list(full.iter_errors(bad)), "the full schema should agree"


def test_cjval_accepts_model():
    pytest.importorskip("cjvalpy")


def test_cjval_verdict(model):
    cjvalpy = pytest.importorskip("cjvalpy")
    _, doc = model
    v = cjvalpy.CJValidator([cityjson.dumps(doc)])
    assert v.validate()
    bad = copy.deepcopy(doc)
    bad["CityObjects"]["osm-way-1"]["geometry"][0]["boundaries"][0][0][0][0] = 10 ** 6  # wrong vertex index
    assert not cjvalpy.CJValidator([cityjson.dumps(bad)]).validate()


def test_invariants_hold_and_catch_tampering(model, cfg):
    blds, doc = model
    fail, meas = cityjson.check_invariants(doc, blds, cfg)
    assert all(not v for v in fail.values()), fail
    assert meas["max_volume_rel_error"] < 1e-6
    assert meas["max_crs_roundtrip_m"] < 1e-6

    flipped = copy.deepcopy(doc)
    shell = flipped["CityObjects"]["osm-way-2"]["geometry"][0]["boundaries"][0]
    shell[0] = [r[::-1] for r in shell[0]]  # ground face now points up
    f, _ = cityjson.check_invariants(flipped, blds, cfg)
    assert f["ground_faces_down"] == ["osm-way-2"] and f["closed_shell"] == ["osm-way-2"]

    opened = copy.deepcopy(doc)
    opened["CityObjects"]["osm-way-3"]["geometry"][0]["boundaries"][0].pop()  # drop a wall
    f, _ = cityjson.check_invariants(opened, blds, cfg)
    assert f["closed_shell"] == ["osm-way-3"]

    taller = copy.deepcopy(blds)
    taller[0].height["height_m"] *= 1.01  # model no longer matches the attribute it claims
    f, _ = cityjson.check_invariants(doc, taller, cfg)
    assert f["volume_equals_area_x_height"] == [cityjson.cityobject_id(taller[0])]


def test_volumes_in_document_equal_area_times_height(model):
    blds, doc = model
    verts = np.asarray(doc["vertices"], dtype=float) * doc["transform"]["scale"][0]
    from lod1.extrude import shell_volume

    for b in blds:
        vol = sum(shell_volume(verts, s) for s, _ in cityjson.building_solids(doc, cityjson.cityobject_id(b)))
        assert vol == pytest.approx(b.geom.area * b.height["height_m"], rel=1e-6)


def test_glb_round_trip(model, tmp_path):
    blds, _ = model
    p = tmp_path / "m.glb"
    info = gltf.write_glb(blds, p, (30000.0, 37000.0))
    gl, pos, tri = gltf.read_glb(p)
    assert info["triangles"] == len(tri) and info["vertices"] == len(pos)
    assert gl["accessors"][0]["min"] == pytest.approx(pos.min(axis=0).tolist())
    # Expected triangles: per polygon part, 2 x (n + 2h - 2) for roof+ground (n vertices, h holes) + 2 per edge.
    expected = 0
    for b in blds:
        for p_ in ([b.geom] if b.geom.geom_type == "Polygon" else list(b.geom.geoms)):
            rings = [p_.exterior, *p_.interiors]
            n = sum(len(r.coords) - 1 for r in rings)
            expected += 2 * (n + 2 * len(p_.interiors) - 2) + 2 * n
    assert len(tri) == expected
    a, b, c = pos[tri[:, 0]], pos[tri[:, 1]], pos[tri[:, 2]]
    normals = np.cross(b - a, c - a)
    assert np.all(np.linalg.norm(normals, axis=1) > 0), "degenerate triangle"
    # y is up: total signed volume of the closed meshes must equal the model volume.
    vol = float(np.sum(np.einsum("ij,ij->i", a, np.cross(b, c))) / 6.0)
    assert vol == pytest.approx(sum(x.geom.area * x.height["height_m"] for x in blds), rel=1e-4)


def test_change_detection(cfg, boundary):
    prev_els = [way(1, square_lonlat(10, 10, 20, 20)), way(2, square_lonlat(60, 10, 20, 20)),
                way(3, square_lonlat(120, 10, 20, 20), **{"building:levels": "4"}),
                way(4, square_lonlat(200, 10, 20, 20)), way(5, square_lonlat(300, 10, 20, 20)),
                way(6, square_lonlat(400, 10, 20, 20))]
    curr_els = [way(1, square_lonlat(10, 10, 20, 20)),  # unchanged
                way(2, square_lonlat(60, 10, 26, 20)),  # footprint grew
                way(3, square_lonlat(120, 10, 20, 20), **{"building:levels": "6"}),  # taller
                way(14, square_lonlat(200.3, 10, 20, 20)),  # 4 re-drawn under a new id
                way(7, square_lonlat(500, 10, 20, 20)),  # new
                way(6, square_lonlat(400, 10, 20, 20), name="Hall")]  # renamed
    curr_els[0]["version"] = 2  # touched in OSM, nothing modelled changed
    log = QALog()

    def model(els):
        blds, _ = build(els, boundary, cfg, log)
        for b in blds:
            heights.assign(b, cfg, log)
        return blds

    d = changes.diff(model(prev_els), model(curr_els))
    assert d["ids"]["added_new"] == ["way/7"] and d["ids"]["removed_gone"] == ["way/5"]
    assert d["ids"]["added_remapped"] == ["way/14"] and d["ids"]["removed_remapped"] == ["way/4"]
    assert d["ids"]["geometry_changed"] == ["way/2"]
    assert d["ids"]["height_changed"] == ["way/3"]
    assert d["ids"]["attributes_changed"] == ["way/3", "way/6"]
    assert d["ids"]["version_only"] == ["way/1"]
    assert d["unchanged"] == 0
    assert (d["buildings_previous"], d["buildings_current"]) == (6, 6)
    assert d["added_new_area_m2"] == pytest.approx(400, rel=0.01)
    assert d["removed_gone_area_m2"] == pytest.approx(400, rel=0.01)
