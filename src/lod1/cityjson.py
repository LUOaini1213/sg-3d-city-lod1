"""Write CityJSON 2.0 (LOD1 Solids / MultiSolids with semantics) and validate it.

Validation:
  * JSON Schema: the official CityJSON v2.0.2 schema (cityjson.min.schema.json from github.com/cityjson/specs,
    tag 2.0.2, CC0-1.0), committed under schemas/ so CI runs offline;
  * cjval through its Python binding cjvalpy, when installed (schema plus extra checks such as duplicate and unused
    vertices).
"""

import json
import math

import numpy as np
from shapely.geometry import Polygon

from . import ROOT
from .crs import SVY21_URI, roundtrip_error_m
from .extrude import (GROUND, ROOF, SEMANTIC_SURFACES, VertexPool, extrude_polygon, shell_is_closed, shell_volume,
                      surface_normal)

SCHEMA_PATH = ROOT / "schemas" / "cityjson-2.0.2" / "cityjson.min.schema.json"
SCHEMA_SOURCE = "https://github.com/cityjson/specs/blob/2.0.2/schemas/cityjson.min.schema.json"


def cityobject_id(b) -> str:
    return f"osm-{b.osm_type}-{b.osm_id}"


def attributes(b) -> dict:
    h = b.height
    a = {
        "osm_id": b.id,
        "osm_version": b.version,
        "osm_building": b.tags.get("building"),
        "height_m": h["height_m"],
        "height_source": h["height_source"],
        "footprint_area_m2": round(b.area_m2, 2),
    }
    if h.get("levels_used"):
        a["storeysAboveGround"] = h["levels_used"]
    for k in ("addr:housenumber", "addr:street", "name", "building:levels", "height"):
        if k in b.tags:
            a["osm_" + k.replace(":", "_")] = b.tags[k]
    if b.hdb:
        a["hdb_blk_no"] = b.hdb["blk_no"]
        a["hdb_street"] = b.hdb["street"]
        a["hdb_max_floor_lvl"] = int(b.hdb["max_floor_lvl"])
        a["hdb_join"] = b.hdb_join
        if b.hdb.get("year_completed", "").isdigit():
            a["yearOfConstruction"] = int(b.hdb["year_completed"])
    if b.flags:
        a["qa_flags"] = sorted(set(b.flags))
    return {k: v for k, v in a.items() if v is not None}


def build_document(buildings, cfg, snapshot_date: str, title: str):
    scale = cfg["qa"]["cityjson_scale_m"]
    minx = min(b.geom.bounds[0] for b in buildings)
    miny = min(b.geom.bounds[1] for b in buildings)
    translate = [math.floor(minx), math.floor(miny), 0.0]
    pool = VertexPool()
    cos = {}
    for b in sorted(buildings, key=lambda b: cityobject_id(b)):
        coid = cityobject_id(b)
        parts = [b.geom] if isinstance(b.geom, Polygon) else list(b.geom.geoms)
        solids = []
        for p in parts:
            shell, values = extrude_polygon(p, b.height["height_m"], pool, scale, translate)
            solids.append({"type": "Solid", "lod": "1", "boundaries": [shell],
                           "semantics": {"surfaces": SEMANTIC_SURFACES, "values": [values]}})
        if len(solids) == 1:
            cos[coid] = {"type": "Building", "attributes": attributes(b), "geometry": solids}
        else:
            # A Building may not carry a MultiSolid in CityJSON; disjoint parts become BuildingParts.
            kids = [f"{coid}-part-{i + 1}" for i in range(len(solids))]
            cos[coid] = {"type": "Building", "attributes": attributes(b), "children": kids}
            for kid, solid in zip(kids, solids):
                cos[kid] = {"type": "BuildingPart", "parents": [coid], "geometry": [solid]}
    v = np.asarray(pool.vertices, dtype=float) * scale
    extent = [round(float(x), 3) for x in (
        v[:, 0].min() + translate[0], v[:, 1].min() + translate[1], v[:, 2].min(),
        v[:, 0].max() + translate[0], v[:, 1].max() + translate[1], v[:, 2].max())]
    doc = {
        "type": "CityJSON",
        "version": "2.0",
        "transform": {"scale": [scale, scale, scale], "translate": translate},
        "metadata": {
            "identifier": f"sg-3d-city-lod1-{cfg['area']['slug']}",
            "title": title,
            "referenceDate": snapshot_date[:10],
            "referenceSystem": SVY21_URI,
            "geographicalExtent": extent,
        },
        "CityObjects": cos,
        "vertices": pool.vertices,
    }
    return doc


def dumps(doc) -> str:
    return json.dumps(doc, separators=(",", ":"), ensure_ascii=False)


def building_solids(doc, coid):
    """(shell, semantic values) of every Solid that makes up a Building: its own, or its BuildingParts'."""
    co = doc["CityObjects"][coid]
    geoms = list(co.get("geometry", []))
    for kid in co.get("children", []):
        geoms.extend(doc["CityObjects"][kid].get("geometry", []))
    out = []
    for g in geoms:
        if g["type"] != "Solid" or len(g["boundaries"]) != 1:
            raise ValueError(f"{coid}: expected single-shell Solids, got {g['type']}")
        out.append((g["boundaries"][0], g["semantics"]["values"][0]))
    return out


def check_invariants(doc, buildings, cfg) -> tuple[dict, dict]:
    """Geometry and attribute invariants of the written model. Returns (failures by invariant, measurements)."""
    scale = doc["transform"]["scale"][0]
    verts = np.asarray(doc["vertices"], dtype=float) * scale
    by_coid = {cityobject_id(b): b for b in buildings}
    tol = cfg["qa"]["volume_rel_tol"]
    fail = {k: [] for k in ("unique_ids", "closed_shell", "positive_volume", "ground_faces_down",
                            "roof_faces_up", "volume_equals_area_x_height", "required_attributes",
                            "height_positive", "crs_roundtrip")}
    doc_buildings = [k for k, v in doc["CityObjects"].items() if v["type"] == "Building"]
    if len(by_coid) != len(buildings) or set(by_coid) != set(doc_buildings):
        fail["unique_ids"].append("Building CityObjects do not map one-to-one onto input buildings")
    worst_rel, worst_rt = 0.0, 0.0
    for coid in doc_buildings:
        if coid not in by_coid:
            continue
        b = by_coid[coid]
        a = doc["CityObjects"][coid].get("attributes", {})
        if not all(k in a for k in ("osm_id", "height_m", "height_source", "footprint_area_m2")):
            fail["required_attributes"].append(coid)
        if not a.get("height_m", 0) > 0:
            fail["height_positive"].append(coid)
        vol = 0.0
        for shell, values in building_solids(doc, coid):
            if not shell_is_closed(shell):
                fail["closed_shell"].append(coid)
            vol += shell_volume(verts, shell)
            for surface, sem in zip(shell, values):
                nz = surface_normal(verts, surface)[2]
                if sem == GROUND and not nz < -0.999:
                    fail["ground_faces_down"].append(coid)
                if sem == ROOF and not nz > 0.999:
                    fail["roof_faces_up"].append(coid)
        if not vol > 0:
            fail["positive_volume"].append(coid)
        expected = b.geom.area * b.height["height_m"]
        rel = abs(vol - expected) / expected
        worst_rel = max(worst_rel, rel)
        if rel > tol:
            fail["volume_equals_area_x_height"].append(coid)
        rt = roundtrip_error_m(b.geom)
        worst_rt = max(worst_rt, rt)
        if rt > cfg["qa"]["crs_roundtrip_tol_m"]:
            fail["crs_roundtrip"].append(coid)
    for k in fail:
        fail[k] = sorted(set(fail[k]))
    return fail, {"max_volume_rel_error": float(f"{worst_rel:.2e}"), "max_crs_roundtrip_m": float(f"{worst_rt:.2e}")}


def load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def cityobject_branches(schema) -> dict:
    """Map CityObject type -> its branch of the schema's CityObjects `oneOf` (None key: the extension branch)."""
    out = {}
    for br in schema["properties"]["CityObjects"]["additionalProperties"]["oneOf"]:
        t = None
        for part in br.get("allOf", [br]):
            c = part.get("properties", {}).get("type", {})
            if "const" in c:
                t = c["const"]
        out[t] = br
    return out


def schema_errors(doc, schema=None, limit=5) -> list[str]:
    """Validate against the official CityJSON schema with the `jsonschema` package.

    Validating the whole document in one call takes ~0.3 s per CityObject, because every object is tried against
    all 34 branches of the schema's CityObjects `oneOf`. The branches are keyed by mutually exclusive `type`
    constants, so validating each object against the branch for its own type (and the root with no CityObjects)
    gives the same verdict much faster.
    """
    import jsonschema

    schema = schema or load_schema()
    errors = []
    root = {**doc, "CityObjects": {}}
    for e in jsonschema.Draft7Validator(schema).iter_errors(root):
        errors.append(f"/{'/'.join(map(str, e.path))}: {e.message[:200]}")
    branches = cityobject_branches(schema)
    validators = {}
    for coid, co in doc["CityObjects"].items():
        t = co.get("type")
        if t not in branches:
            errors.append(f"/CityObjects/{coid}: unknown CityObject type {t!r}")
            continue
        v = validators.setdefault(t, jsonschema.Draft7Validator(branches[t]))
        for e in v.iter_errors(co):
            errors.append(f"/CityObjects/{coid}/{'/'.join(map(str, e.path))}: {e.message[:200]}")
        if len(errors) >= limit:
            break
    return errors[:limit]


def validate_schema(doc) -> dict:
    errors = schema_errors(doc)
    out = {
        "schema": "CityJSON v2.0.2 (official JSON Schema)",
        "schema_source": SCHEMA_SOURCE,
        "validator": "jsonschema (Draft 7), per-type branch",
        "schema_valid": not errors,
        "schema_errors": errors,
    }
    try:
        import cjvalpy
    except ImportError:
        out["cjval"] = "not installed"
        return out
    v = cjvalpy.CJValidator([dumps(doc)])
    ok = v.validate()
    report = v.get_report()
    out["cjval"] = "valid" if ok else "invalid"
    out["cjval_checks"] = _parse_cjval_report(report)
    return out


def _parse_cjval_report(report: str) -> dict:
    checks, cur = {}, None
    for line in report.splitlines():
        line = line.strip()
        if line.startswith("="):
            cur = None if "SUMMARY" in line else line.strip("= ").strip()
            if cur:
                checks[cur] = ""
        elif cur and line:
            checks[cur] = (checks[cur] + " " + line).strip()[:200]
    return {k: (v or "not run") for k, v in checks.items() if k}
