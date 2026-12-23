"""BIM -> GIS: convert an IFC building model into CityJSON 2.0 with ifcopenshell (config/facade_bim.toml).

Mapping:
  IfcBuilding                          -> Building with an LOD1 Solid: convex hull of all element vertices in plan,
                                          extruded from the IFC zero level to the highest vertex (fictional = true)
  IfcBuildingStorey                    -> BuildingStorey (no geometry; name, elevation)
  IfcPlate / IfcSlab / IfcMember       -> BuildingConstructiveElement, mapped properties as attributes
  element made of mapped parts         -> GeometryInstance of a geometry template (one template per distinct set of
                                          IfcRepresentationMaps, i.e. per panel type), rotation in the 4x4 matrix
  element with its own geometry        -> explicit MultiSurface (triangles from the IfcOpenShell geometry engine)
Georeferencing: IfcMapConversion when the file has one; otherwise the explicit placement in the config.
Check: every instance is re-expanded (reference point + matrix x template) and compared with the geometry engine's
own world coordinates for that element, after the same georeferencing.

Run:  python -m lod1.ifc2cityjson fetch     # download the pinned IFC into data/raw/bim/ (online; SHA-256 checked)
      python -m lod1.ifc2cityjson           # convert (offline) -> outputs/bim/
"""

import argparse
import json
import math
import sys
import tomllib

import numpy as np
from shapely.geometry import MultiPoint
from shapely.geometry.polygon import orient

from . import ROOT
from .cityjson import dumps, validate_schema
from .crs import SVY21_URI, to_svy21
from .extrude import SEMANTIC_SURFACES, VertexPool, extrude_polygon, shell_is_closed
from .fetch import sha256_file

CONFIG = ROOT / "config" / "facade_bim.toml"
OUT = ROOT / "outputs" / "bim"
SCALE = 0.001


def load_config(path=CONFIG):
    return tomllib.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------------------------------------- pure part

def georef_matrix(mc) -> np.ndarray:
    """4x4 matrix: local engineering coordinates in metres -> map coordinates (IfcMapConversion semantics)."""
    theta = math.atan2(mc["x_axis_ordinate"], mc["x_axis_abscissa"])
    s = mc.get("scale") or 1.0
    c, n = math.cos(theta) * s, math.sin(theta) * s
    return np.array([[c, -n, 0, mc["eastings"]], [n, c, 0, mc["northings"]], [0, 0, s, mc["orthogonal_height"]],
                     [0, 0, 0, 1.0]])


def transform(m, pts):
    pts = np.asarray(pts, dtype=float)
    return pts @ m[:3, :3].T + m[:3, 3]


def instance_matrix(georef, placement):
    """Row-major 16 values for a GeometryInstance: rotation (and scale) only; translation goes in the reference point."""
    r = georef[:3, :3] @ placement[:3, :3]
    m = np.eye(4)
    m[:3, :3] = r
    return [round(float(v), 12) + 0.0 for v in m.flatten()]


def expand_instance(ref_point, matrix16, template_vertices):
    """World coordinates of a GeometryInstance: reference point + M x template vertex."""
    m = np.asarray(matrix16, dtype=float).reshape(4, 4)
    return np.asarray(ref_point, dtype=float) + transform(m, template_vertices)


def map_properties(psets, mapping, dropped, unit_scale):
    """Property sets of one element -> (attributes, unmapped 'Pset.Prop' names that the config does not account for)."""
    attrs, unknown, seen = {}, [], []
    known_dropped = {p for names in dropped.values() for p in names}
    for pset, props in psets.items():
        for prop, value in props.items():
            if prop == "id":
                continue
            key = f"{pset}.{prop}"
            seen.append(key)
            if key in mapping:
                name, kind = mapping[key]
                attrs[name] = convert_value(value, kind, unit_scale)
            elif key not in known_dropped:
                unknown.append(key)
    return attrs, unknown, seen


def convert_value(value, kind, unit_scale):
    if value is None:
        return None
    if kind == "length":
        return round(float(value) * unit_scale, 6)
    if kind == "number":
        return float(value)
    if kind == "int":
        return int(value)
    if kind == "bool":
        return bool(value)
    return str(value)


# ------------------------------------------------------------------------------------------------------ IFC handling

def fetch(cfg=None):
    import requests

    cfg = cfg or load_config()
    src = cfg["source"]
    url = f"https://raw.githubusercontent.com/{src['repository'].split('github.com/')[1]}/{src['commit']}/{src['path']}"
    out = ROOT / src["local_file"]
    out.parent.mkdir(parents=True, exist_ok=True)
    r = requests.get(url, timeout=300)
    r.raise_for_status()
    out.write_bytes(r.content)
    if sha256_file(out) != src["sha256"]:
        out.unlink()
        raise SystemExit(f"SHA-256 mismatch for {url}")
    print("fetched", out.relative_to(ROOT).as_posix(), len(r.content), "bytes")


def map_conversion(f):
    """IfcMapConversion as a dict, or None."""
    mcs = f.by_type("IfcMapConversion") if f.schema != "IFC2X3" else []
    if not mcs:
        return None
    mc = mcs[0]
    crs = mc.TargetCRS.Name if mc.TargetCRS else None
    return {"target_crs": crs, "eastings": mc.Eastings, "northings": mc.Northings,
            "orthogonal_height": mc.OrthogonalHeight, "x_axis_abscissa": mc.XAxisAbscissa or 1.0,
            "x_axis_ordinate": mc.XAxisOrdinate or 0.0, "scale": mc.Scale or 1.0}


def convert(ifc_path, cfg):
    import ifcopenshell
    import ifcopenshell.geom
    import ifcopenshell.util.element as ue
    import ifcopenshell.util.placement as up
    import ifcopenshell.util.unit as uu

    f = ifcopenshell.open(str(ifc_path))
    unit = uu.calculate_unit_scale(f)
    mc = map_conversion(f)
    georef_source = "IfcMapConversion" if mc else "explicit placement in config/facade_bim.toml"
    mc = mc or cfg["placement"]
    if mc["target_crs"] != "EPSG:3414":
        raise SystemExit(f"unsupported target CRS {mc['target_crs']}")
    G = georef_matrix(mc)
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)

    def mesh(product):
        shape = ifcopenshell.geom.create_shape(settings, product)  # keep `shape` alive while reading its buffers
        g = shape.geometry
        return np.array(g.verts, dtype=float).reshape(-1, 3), np.array(g.faces, dtype=int).reshape(-1, 3)

    def placement_m(product):
        m = np.array(up.get_local_placement(product.ObjectPlacement), dtype=float)
        m[:3, 3] *= unit
        return m

    translate = [math.floor(mc["eastings"]), math.floor(mc["northings"]), 0.0]
    pool = VertexPool()

    def q(p):
        return pool.get(tuple(int(round((p[i] - translate[i]) / SCALE)) for i in range(3)))

    building = f.by_type("IfcBuilding")[0]
    bid = f"ifc-{building.GlobalId}"
    cos, templates, tverts, keys = {}, [], [], {}
    world_points, worst_dev, n_instances, n_explicit = [], 0.0, 0, 0
    mapping = {k: tuple(v) for k, v in cfg["mapping"].items()}
    unknown, counts_in, expected_attrs, seen = set(), {}, {}, set()
    for storey in sorted(f.by_type("IfcBuildingStorey"), key=lambda s: s.Elevation or 0):
        cos[f"ifc-{storey.GlobalId}"] = {"type": "BuildingStorey", "parents": [bid], "attributes": {
            "ifc_guid": storey.GlobalId, "name": storey.Name, "elevation_m": round((storey.Elevation or 0) * unit, 6)}}
    for cls in cfg["elements"]["classes"]:
        elements = sorted(f.by_type(cls), key=lambda e: e.GlobalId)
        counts_in[cls] = len(elements)
        for e in elements:
            attrs, unk, keys_seen = map_properties(ue.get_psets(e), mapping, cfg["dropped"], unit)
            unknown.update(unk)
            seen.update(keys_seen)
            container = ue.get_container(e)
            agg = [r.RelatingObject for r in e.Decomposes]
            etype = ue.get_type(e)
            base = {"ifc_guid": e.GlobalId, "ifc_class": e.is_a(), "ifc_name": e.Name,
                    "ifc_type": etype.Name if etype else None, "storey": container.Name if container else None,
                    "curtain_wall": agg[0].Name if agg else None}
            attributes = {k: v for k, v in {**base, **attrs}.items() if v is not None}
            expected_attrs[f"ifc-{e.GlobalId}"] = {k: v for k, v in attrs.items() if v is not None}
            parts = sorted((p for r in e.IsDecomposedBy for p in r.RelatedObjects), key=lambda p: p.Name)
            P = placement_m(e)
            if not e.Representation and parts and all(
                    np.allclose(placement_m(p), P) and all(i.is_a("IfcMappedItem") for r in p.Representation.Representations
                                                           for i in r.Items) for p in parts):
                key = tuple(i.MappingSource.id() for p in parts for r in p.Representation.Representations
                            for i in r.Items)
                meshes = [mesh(p) for p in parts]
                inv = np.linalg.inv(P)
                if key not in keys:  # template from the first instance, in the element's own axes (metres)
                    local = {}
                    boundaries = []
                    for v, faces in meshes:
                        lv = transform(inv, v)
                        idx = []
                        for p in lv:
                            t = tuple(round(float(c), 6) + 0.0 for c in p)
                            if t not in local:
                                local[t] = len(tverts)
                                tverts.append(list(t))
                            idx.append(local[t])
                        boundaries += [[[idx[a], idx[b], idx[c]]] for a, b, c in faces]
                    keys[key] = len(templates)
                    templates.append({"type": "MultiSurface", "lod": "3", "boundaries": boundaries})
                ref_world = transform(G, P[:3, 3][None, :])[0]
                ref_i = q(ref_world)
                ref_q = [translate[i] + pool.vertices[ref_i][i] * SCALE for i in range(3)]
                mat = instance_matrix(G, P)
                tmpl = templates[keys[key]]
                tv = np.asarray(tverts, dtype=float)
                order = [i for s in tmpl["boundaries"] for i in s[0]]
                expected = np.vstack([transform(G, v[fc].reshape(-1, 3)) for v, fc in meshes])
                got = expand_instance(ref_q, mat, tv[order])
                worst_dev = max(worst_dev, float(np.abs(got - expected).max()))
                world_points.append(expected)
                geom = {"type": "GeometryInstance", "template": keys[key], "boundaries": [ref_i],
                        "transformationMatrix": mat}
                n_instances += 1
            else:
                v, faces = mesh(e)
                wv = transform(G, v)
                world_points.append(wv)
                idx = [q(p) for p in wv]
                surfaces = [[[idx[a], idx[b], idx[c]]] for a, b, c in faces if len({idx[a], idx[b], idx[c]}) == 3]
                geom = {"type": "MultiSurface", "lod": "3", "boundaries": surfaces}
                n_explicit += 1
            cos[f"ifc-{e.GlobalId}"] = {"type": "BuildingConstructiveElement", "parents": [bid],
                                        "attributes": attributes, "geometry": [geom]}
    if unknown:
        raise SystemExit(f"properties neither mapped nor listed as dropped: {sorted(unknown)}")

    pts = np.vstack(world_points)
    hull = orient(MultiPoint(pts[:, :2]).convex_hull, sign=1.0)
    z_max, z_min = float(pts[:, 2].max()), float(pts[:, 2].min())
    shell, values = extrude_polygon(hull, z_max, pool, SCALE, translate)
    children = sorted(k for k in cos)
    cos[bid] = {"type": "Building", "children": children, "attributes": {
        "fictional": True, "name": building.Name, "ifc_guid": building.GlobalId,
        "source": f"{cfg['source']['repository']} @ {cfg['source']['commit'][:7]} ({cfg['source']['licence']})",
        "height_m": round(z_max - mc["orthogonal_height"], 3), "height_source": "ifc_geometry",
        "footprint_area_m2": round(hull.area, 2)},
        "geometry": [{"type": "Solid", "lod": "1", "boundaries": [shell],
                      "semantics": {"surfaces": SEMANTIC_SURFACES, "values": [values]}}]}
    v = np.asarray(pool.vertices, dtype=float) * SCALE + translate
    doc = {
        "type": "CityJSON", "version": "2.0",
        "transform": {"scale": [SCALE] * 3, "translate": translate},
        "metadata": {"identifier": "facade-bim-fictional-office-block",
                     "title": "FICTIONAL office block from facade-bim (IFC4), converted to test BIM to GIS "
                              "interoperability; not a real building",
                     "referenceDate": f.header.file_name.time_stamp[:10], "referenceSystem": SVY21_URI,
                     "geographicalExtent": [round(float(x), 3) for x in (*v.min(axis=0), *v.max(axis=0))]},
        "CityObjects": dict(sorted(cos.items())),
        "vertices": pool.vertices,
        "geometry-templates": {"templates": templates, "vertices-templates": tverts},
    }
    report = {
        "source": {**cfg["source"], "ifc_schema": f.schema, "length_unit_to_m": unit},
        "georeferencing": {"method": georef_source, **mc},
        "objects_in": {**counts_in, "IfcBuilding": 1, "IfcBuildingStorey": len(f.by_type("IfcBuildingStorey"))},
        "objects_out": {t: sum(1 for c in cos.values() if c["type"] == t) for t in
                        ("Building", "BuildingStorey", "BuildingConstructiveElement")},
        "geometry": {"templates": len(templates), "template_vertices": len(tverts),
                     "template_triangles": sum(len(t["boundaries"]) for t in templates),
                     "instances": n_instances, "explicit_elements": n_explicit,
                     "max_instance_deviation_m": float(f"{worst_dev:.2e}"),
                     "envelope_closed": shell_is_closed(shell), "envelope_height_m": round(z_max, 3),
                     "lowest_vertex_m": round(z_min, 3), "envelope_footprint_m2": round(hull.area, 2)},
        "attributes": {"properties_on_converted_elements": len(seen),
                       "mapped_properties": len(seen & set(mapping)),
                       "dropped_properties": {k: len(v) for k, v in cfg["dropped"].items()}},
        "not_carried_over": {
            "IfcBuildingElementPart objects (merged into the templates; their 8-9 properties each are lost)":
                len(f.by_type("IfcBuildingElementPart")),
            "IfcMaterial (no material in the converted geometry)": len(f.by_type("IfcMaterial")),
            "IfcStyledItem (colours)": len(f.by_type("IfcStyledItem")),
            "IfcTask (4D schedule; install_date is kept per panel)": len(f.by_type("IfcTask")),
            "IfcCurtainWall objects (kept only as the curtain_wall attribute)": len(f.by_type("IfcCurtainWall")),
        },
    }
    return doc, report, expected_attrs


def read_back(path, expected_attrs) -> dict:
    """Re-read the written file and compare every mapped attribute value with the value read from the IFC."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    n = bad = 0
    for coid, attrs in expected_attrs.items():
        got = doc["CityObjects"][coid]["attributes"]
        for k, v in attrs.items():
            n += 1
            bad += got.get(k) != v
    return {"values_compared": n, "values_differing": bad}


def placement_checks(doc, report, recorded=None):
    """How far the fictional building is from land (all URA planning areas) and from the Bishan model area.

    Without the planning-area download, the land distance of the previous report (`recorded`) is kept, provided it is
    for the same IFC file and placement."""
    from shapely.geometry import box, shape
    from shapely.ops import unary_union

    e = doc["metadata"]["geographicalExtent"]
    fp = box(e[0], e[1], e[3], e[4])
    out = {}
    b = json.loads((ROOT / "data" / "derived" / "bishan_boundary.geojson").read_text(encoding="utf-8"))
    out["distance_to_bishan_boundary_m"] = round(to_svy21(shape(b["features"][0]["geometry"])).distance(fp))
    raw = ROOT / "data" / "raw" / "mp2019_planning_area.geojson"
    if raw.exists():
        pa = json.loads(raw.read_text(encoding="utf-8"))["features"]
        land = unary_union([to_svy21(shape(f["geometry"])) for f in pa])
        out["distance_to_nearest_planning_area_m"] = round(land.distance(fp))
        out["planning_areas_checked"] = len(pa)
        out["planning_area_file_sha256"] = sha256_file(raw)
    elif recorded and all(recorded.get(k) == report[k] for k in ("source", "georeferencing")):
        # Same IFC at the same place: keep the recorded distance to land instead of dropping it from the report.
        out = {**recorded["placement_check"], **out}
    report["placement_check"] = out


def run(cfg=None, out=OUT):
    cfg = cfg or load_config()
    ifc = ROOT / cfg["source"]["local_file"]
    if not ifc.exists():
        raise SystemExit(f"{ifc} missing: run `python -m lod1.ifc2cityjson fetch` first")
    if sha256_file(ifc) != cfg["source"]["sha256"]:
        raise SystemExit(f"{ifc} does not match the pinned SHA-256")
    doc, report, expected_attrs = convert(ifc, cfg)
    report["validation"] = validate_schema(doc)
    prev = out / "ifc_to_cityjson_report.json"
    placement_checks(doc, report, json.loads(prev.read_text(encoding="utf-8")) if prev.exists() else None)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "facade_bim.city.json"
    path.write_text(dumps(doc) + "\n", encoding="utf-8", newline="\n")
    report["attributes"]["read_back"] = read_back(path, expected_attrs)
    report["output"] = {"file": path.relative_to(ROOT).as_posix(), "bytes": path.stat().st_size,
                        "city_objects": len(doc["CityObjects"]), "vertices": len(doc["vertices"])}
    (out / "ifc_to_cityjson_report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n",
                                                     encoding="utf-8", newline="\n")
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", nargs="?", default="convert", choices=["convert", "fetch"])
    args = ap.parse_args(argv)
    if args.cmd == "fetch":
        fetch()
        return 0
    r = run()
    print(json.dumps({k: r[k] for k in ("objects_out", "geometry", "validation", "placement_check")}, indent=1,
                     ensure_ascii=False))
    v = r["validation"]
    return 0 if v["schema_valid"] and v.get("cjval") != "invalid" else 1


if __name__ == "__main__":
    sys.exit(main())
