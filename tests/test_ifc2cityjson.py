"""IFC -> CityJSON without the IFC (it is fetched, not committed): the transform maths and property mapping on
hand-built cases, and the committed conversion output against its own report and the CityJSON schema."""

import json
import math

import numpy as np
import pytest

from conftest import ROOT
from lod1 import cityjson
from lod1 import ifc2cityjson as ic

OUT = ROOT / "outputs" / "bim"
MC = {"eastings": 35000.0, "northings": 25000.0, "orthogonal_height": 2.0, "x_axis_abscissa": 1.0,
      "x_axis_ordinate": 0.0, "scale": 1.0}


@pytest.fixture(scope="module")
def doc():
    return json.loads((OUT / "facade_bim.city.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def report():
    return json.loads((OUT / "ifc_to_cityjson_report.json").read_text(encoding="utf-8"))


def test_map_conversion_translates_and_rotates():
    assert ic.transform(ic.georef_matrix(MC), [[0, 0, 0]])[0].tolist() == [35000.0, 25000.0, 2.0]
    rot = {**MC, "x_axis_abscissa": 0.0, "x_axis_ordinate": 1.0}  # local x axis points north
    assert ic.transform(ic.georef_matrix(rot), [[1, 0, 0]])[0] == pytest.approx([35000.0, 25001.0, 2.0])
    assert ic.transform(ic.georef_matrix(rot), [[0, 1, 0]])[0] == pytest.approx([34999.0, 25000.0, 2.0])
    half = {**MC, "scale": 0.5}
    assert ic.transform(ic.georef_matrix(half), [[2, 4, 6]])[0] == pytest.approx([35001.0, 25002.0, 5.0])


def test_instance_expansion_equals_direct_transform():
    a = math.radians(90)
    place = np.eye(4)
    place[:3, :3] = [[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]]  # about x
    place[:3, 3] = [10.0, 5.0, 3.0]
    g = ic.georef_matrix({**MC, "x_axis_abscissa": math.cos(0.3), "x_axis_ordinate": math.sin(0.3)})
    local = np.array([[0.0, 0.0, 0.0], [1.58, 0.0, 0.0], [0.0, 0.18, 4.48]])
    m16 = ic.instance_matrix(g, place)
    assert m16[3] == m16[7] == m16[11] == 0.0 and m16[15] == 1.0
    ref = ic.transform(g, [place[:3, 3]])[0]
    direct = ic.transform(g @ place, local)
    assert np.abs(ic.expand_instance(ref, m16, local) - direct).max() < 1e-9


def test_property_mapping_converts_units_and_catches_unlisted_properties():
    mapping = {"Q.Width": ("depth_m", "length"), "P.IsExternal": ("is_external", "bool"), "P.Col": ("column", "int")}
    psets = {"Q": {"Width": 180.0, "id": 7}, "P": {"IsExternal": True, "Col": "3", "Note": "x"}, "D": {"Dup": 1}}
    attrs, unknown, seen = ic.map_properties(psets, mapping, {"duplicate": ["D.Dup"]}, 0.001)
    assert sorted(seen) == ["D.Dup", "P.Col", "P.IsExternal", "P.Note", "Q.Width"]
    assert attrs == {"depth_m": 0.18, "is_external": True, "column": 3}
    assert unknown == ["P.Note"]


def test_config_mapping_and_drop_lists_are_disjoint():
    cfg = ic.load_config()
    dropped = [p for v in cfg["dropped"].values() for p in v]
    assert len(dropped) == len(set(dropped)) and not set(dropped) & set(cfg["mapping"])


def test_output_is_valid_cityjson(doc):
    assert cityjson.schema_errors(doc) == []
    assert doc["metadata"]["referenceSystem"].endswith("/EPSG/0/3414")
    assert "FICTIONAL" in doc["metadata"]["title"]


def test_output_matches_its_report(doc, report):
    types = {}
    for co in doc["CityObjects"].values():
        types[co["type"]] = types.get(co["type"], 0) + 1
    assert types == report["objects_out"]
    assert report["objects_out"]["BuildingConstructiveElement"] == sum(
        report["objects_in"][c] for c in ic.load_config()["elements"]["classes"])
    g = report["geometry"]
    inst = [x for co in doc["CityObjects"].values() for x in co.get("geometry", []) if x["type"] == "GeometryInstance"]
    assert len(inst) == g["instances"] and len(doc["geometry-templates"]["templates"]) == g["templates"]
    assert g["max_instance_deviation_m"] < 0.001 and g["envelope_closed"]
    assert report["attributes"]["read_back"]["values_differing"] == 0
    assert report["attributes"]["read_back"]["values_compared"] > 0
    a = report["attributes"]
    assert a["properties_on_converted_elements"] == a["mapped_properties"] + sum(a["dropped_properties"].values())
    assert report["validation"]["schema_valid"] and report["validation"].get("cjval") in ("valid", "not installed")
    assert report["output"]["bytes"] == (OUT / "facade_bim.city.json").stat().st_size
    # Converting again without the planning-area download must not drop the recorded distance to land ...
    again = {k: report[k] for k in ("source", "georeferencing")}
    ic.placement_checks(doc, again, report)
    assert again["placement_check"] == report["placement_check"]
    # ... but a recorded distance for another placement is not reused.
    if not (ROOT / "data" / "raw" / "mp2019_planning_area.geojson").exists():
        moved = {"source": report["source"], "georeferencing": {**report["georeferencing"], "eastings": 0.0}}
        ic.placement_checks(doc, moved, report)
        assert "distance_to_nearest_planning_area_m" not in moved["placement_check"]


def test_hierarchy_and_fictional_flag(doc):
    b = [k for k, v in doc["CityObjects"].items() if v["type"] == "Building"]
    assert len(b) == 1
    building = doc["CityObjects"][b[0]]
    assert building["attributes"]["fictional"] is True
    kids = {k for k, v in doc["CityObjects"].items() if v.get("parents") == b}
    assert set(building["children"]) == kids == set(doc["CityObjects"]) - set(b)


def test_instances_expand_inside_the_extent_and_far_from_bishan(doc, report):
    t = doc["transform"]
    verts = np.asarray(doc["vertices"], dtype=float) * t["scale"][0] + t["translate"]
    tv = np.asarray(doc["geometry-templates"]["vertices-templates"], dtype=float)
    lo = np.array(doc["metadata"]["geographicalExtent"][:3]) - 0.01
    hi = np.array(doc["metadata"]["geographicalExtent"][3:]) + 0.01
    n = 0
    for co in doc["CityObjects"].values():
        for g in co.get("geometry", []):
            if g["type"] == "GeometryInstance":
                used = sorted({i for s in doc["geometry-templates"]["templates"][g["template"]]["boundaries"]
                               for i in s[0]})
                w = ic.expand_instance(verts[g["boundaries"][0]], g["transformationMatrix"], tv[used])
                assert (w.min(axis=0) >= lo).all() and (w.max(axis=0) <= hi).all()
                n += 1
    assert n == report["geometry"]["instances"]
    assert report["placement_check"]["distance_to_bishan_boundary_m"] > 5000
    assert report["placement_check"]["distance_to_nearest_planning_area_m"] > 1000
