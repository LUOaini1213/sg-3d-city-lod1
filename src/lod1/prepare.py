"""Turn data/raw/ downloads into the small inputs committed under data/derived/ (offline).

What is kept:
  * the planning-area boundary polygon (URA, SODL);
  * every OSM building way / multipolygon relation whose bounding box touches the boundary, for both snapshots,
    in a compact JSON form (ODbL);
  * HDB Property Information rows for the area's HDB town plus any row whose street appears in the area's OSM
    addresses (SODL);
  * HDB Existing Building footprints touching the boundary (SODL);
  * the URA subzones of the planning area (SODL), for the PostGIS layer.

The SHA-256 of every derived file is recorded under "derived" in data/sources.json, next to the raw file it came from.

Run:  python -m lod1.prepare
"""

import csv
import io
import json
import re

from shapely.geometry import box, shape
from shapely.prepared import prep

from . import ROOT
from .address import normalise_street
from .config import load

RAW = ROOT / "data" / "raw"
DERIVED = ROOT / "data" / "derived"
MANIFEST = ROOT / "data" / "sources.json"
COORD_DECIMALS = 7  # OSM stores coordinates to 1e-7 degrees


def planning_area_name(feature) -> str | None:
    props = feature.get("properties") or {}
    if "PLN_AREA_N" in props:
        return props["PLN_AREA_N"]
    m = re.search(r"<th>PLN_AREA_N</th>\s*<td>([^<]*)</td>", props.get("Description", ""))
    return m.group(1).strip() if m else None


def _pt(p):
    return [round(p["lon"], COORD_DECIMALS), round(p["lat"], COORD_DECIMALS)]


def compact_element(e) -> dict | None:
    """Overpass `out meta geom` element -> compact dict, or None if it has no usable geometry."""
    base = {
        "type": e["type"],
        "id": e["id"],
        "version": e.get("version"),
        "timestamp": e.get("timestamp"),
        "tags": dict(sorted(e.get("tags", {}).items())),
    }
    if e["type"] == "way":
        if not e.get("geometry") or any(p is None for p in e["geometry"]):
            return None
        base["geometry"] = [_pt(p) for p in e["geometry"]]
        return base
    members = []
    for m in e.get("members", []):
        if m.get("type") != "way" or not m.get("geometry"):
            continue
        if any(p is None for p in m["geometry"]):
            continue
        members.append({"role": m.get("role", ""), "ref": m["ref"], "geometry": [_pt(p) for p in m["geometry"]]})
    base["members"] = members
    return base


def element_bbox(c):
    pts = c["geometry"] if c["type"] == "way" else [p for m in c["members"] for p in m["geometry"]]
    if not pts:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return box(min(xs), min(ys), max(xs), max(ys))


def clip_osm(raw_doc, boundary) -> list[dict]:
    pb = prep(boundary)
    out = []
    for e in raw_doc["elements"]:
        c = compact_element(e)
        if c is None:
            continue
        bb = element_bbox(c)
        if bb is not None and pb.intersects(bb):
            out.append(c)
    out.sort(key=lambda c: (c["type"], c["id"]))
    return out


def dump_json(path, obj, indent=None):
    text = json.dumps(obj, ensure_ascii=False, indent=indent, separators=None if indent else (",", ":"))
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


def main():
    cfg = load()
    slug = cfg["area"]["slug"]
    DERIVED.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    src = {s["key"]: s for s in manifest["sources"]}
    derived = []

    # 1. boundary
    pa = json.loads((RAW / "mp2019_planning_area.geojson").read_text(encoding="utf-8"))
    feats = [f for f in pa["features"] if planning_area_name(f) == cfg["area"]["planning_area"]]
    assert len(feats) == 1, f"boundary for {cfg['area']['planning_area']}: {len(feats)} features"
    keep = ("PLN_AREA_N", "PLN_AREA_C", "REGION_N", "FMEL_UPD_D")
    bfeat = {"type": "Feature", "properties": {k: feats[0]["properties"].get(k) for k in keep},
             "geometry": feats[0]["geometry"]}
    boundary = shape(bfeat["geometry"])
    p = DERIVED / f"{slug}_boundary.geojson"
    dump_json(p, {"type": "FeatureCollection", "features": [bfeat]})
    derived.append((p, "planning_area_boundary"))

    # 2. OSM snapshots
    streets = set()
    for key in ("osm_current", "osm_previous"):
        raw = json.loads((ROOT / src[key]["file"]).read_text(encoding="utf-8"))
        elements = clip_osm(raw, boundary)
        for c in elements:
            s = normalise_street(c["tags"].get("addr:street"))
            if s:
                streets.add(s)
        doc = {
            "snapshot_date": src[key]["snapshot_date"],
            "attribution": "(c) OpenStreetMap contributors, ODbL 1.0",
            "elements": elements,
        }
        p = DERIVED / f"{slug}_{key}.json"
        dump_json(p, doc)
        derived.append((p, key))

    # 3. HDB property subset
    text = (RAW / "hdb_property_information.csv").read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    town = cfg["area"]["hdb_town_code"]
    subset = [r for r in rows if r["bldg_contract_town"] == town or normalise_street(r["street"]) in streets]
    p = DERIVED / f"hdb_property_{slug}.csv"
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(subset)
    derived.append((p, "hdb_property"))

    # 4. HDB official footprints
    hb = json.loads((RAW / "hdb_existing_building.geojson").read_text(encoding="utf-8"))
    pb = prep(boundary)
    keepf = ("OBJECTID", "BLK_NO", "ST_COD", "POSTAL_COD")
    fps = [{"type": "Feature", "properties": {k: f["properties"].get(k) for k in keepf}, "geometry": f["geometry"]}
           for f in hb["features"] if pb.intersects(shape(f["geometry"]))]
    fps.sort(key=lambda f: f["properties"]["OBJECTID"])
    p = DERIVED / f"hdb_footprints_{slug}.geojson"
    dump_json(p, {"type": "FeatureCollection", "features": fps})
    derived.append((p, "hdb_existing_building"))

    # 5. URA subzones of the planning area (used by the PostGIS layer, not by the LOD1 pipeline)
    sz = RAW / "mp2019_subzone.geojson"
    if sz.exists():
        keeps = ("SUBZONE_N", "SUBZONE_C", "PLN_AREA_N", "PLN_AREA_C", "REGION_N", "FMEL_UPD_D")
        subs = [{"type": "Feature", "properties": {k: f["properties"].get(k) for k in keeps}, "geometry": f["geometry"]}
                for f in json.loads(sz.read_text(encoding="utf-8"))["features"]
                if planning_area_name(f) == cfg["area"]["planning_area"]]
        subs.sort(key=lambda f: f["properties"]["SUBZONE_C"])
        p = DERIVED / f"{slug}_subzones.geojson"
        dump_json(p, {"type": "FeatureCollection", "features": subs})
        derived.append((p, "planning_subzone_boundary"))

    from .fetch import sha256_file

    manifest["derived"] = [
        {"file": p.relative_to(ROOT).as_posix(), "from": key, "bytes": p.stat().st_size, "sha256": sha256_file(p)}
        for p, key in derived
    ]
    MANIFEST.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    for p, key in derived:
        print(f"{p.relative_to(ROOT).as_posix()}  {p.stat().st_size:,} bytes  (from {key})")


if __name__ == "__main__":
    main()
