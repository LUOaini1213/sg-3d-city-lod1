"""From compact OSM elements to QA-checked building footprints in SVY21.

Steps per element: type filter -> footprint assembly -> area test (representative point inside the planning-area
boundary) -> reprojection -> quantisation -> validity, size and orientation checks. Then, over the whole set:
duplicate IDs, duplicate geometries and overlaps.
"""

from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely.geometry import MultiPolygon, Point, Polygon
from shapely.geometry.polygon import orient
from shapely.prepared import prep
from shapely.strtree import STRtree

from .crs import to_svy21
from .osm import KNOWN_BUILDING_VALUES, assemble
from .qa import QALog


@dataclass
class Building:
    id: str
    osm_type: str
    osm_id: int
    version: int | None
    timestamp: str | None
    tags: dict
    geom_wgs84: object
    geom: object  # SVY21, oriented (exterior CCW, holes CW), quantised
    area_m2: float
    hdb: dict | None = None
    hdb_join: str | None = None
    height: dict = field(default_factory=dict)
    flags: list = field(default_factory=list)


def object_id(element) -> str:
    return f"{element['type']}/{element['id']}"


def _raw_centre(element):
    pts = element["geometry"] if element["type"] == "way" else [p for m in element["members"] for p in m["geometry"]]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return Point((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2) if pts else None


def quantise(geom, scale):
    """Snap coordinates to the CityJSON grid so QA sees exactly the geometry that will be written."""
    return shapely.transform(geom, lambda xy: np.round(xy / scale) * scale)


def orient_all(geom):
    """Exterior rings counter-clockwise, holes clockwise (seen from above)."""
    if isinstance(geom, Polygon):
        return orient(geom, sign=1.0)
    return MultiPolygon([orient(p, sign=1.0) for p in geom.geoms])


def _exterior_is_cw(geom) -> bool:
    polys = [geom] if isinstance(geom, Polygon) else list(geom.geoms)
    return any(not p.exterior.is_ccw for p in polys) or any(r.is_ccw for p in polys for r in p.interiors)


def _validity_code(reason: str) -> str:
    r = reason.lower()
    if "self-intersection" in r:
        return "self_intersection"
    return "invalid_" + "_".join(r.split("[")[0].strip().split())


def build(elements, boundary_wgs84, cfg, log: QALog):
    """Return (buildings sorted by id, stats dict). Quarantined elements are logged, not returned."""
    excl = set(cfg["osm"]["exclude_building_values"])
    scale = cfg["qa"]["cityjson_scale_m"]
    min_area = cfg["qa"]["min_footprint_area_m2"]
    pb = prep(boundary_wgs84)
    stats = {"elements": len(elements), "excluded_by_type": {}, "outside_area": 0, "candidates": 0}
    kept = []
    seen = {}
    for el in elements:
        oid = object_id(el)
        bval = el["tags"].get("building")
        geom, issues = assemble(el)
        anchor = geom.representative_point() if geom is not None else _raw_centre(el)
        if anchor is None or not pb.contains(anchor):
            stats["outside_area"] += 1
            continue
        if bval in excl:
            stats["excluded_by_type"][bval] = stats["excluded_by_type"].get(bval, 0) + 1
            continue
        stats["candidates"] += 1
        if oid in seen:
            log.add("duplicate_id", "hard", "quarantined", oid, "same OSM id appears twice in the input")
            continue
        seen[oid] = True
        if geom is None or issues:
            for code in issues or ["no_geometry"]:
                log.add(code, "hard", "quarantined", oid)
            continue
        g = quantise(to_svy21(geom), scale)
        n_before = shapely.get_num_coordinates(g)
        g = shapely.remove_repeated_points(g, tolerance=0.0)
        if shapely.get_num_coordinates(g) != n_before:
            log.add("repeated_vertex", "note", "normalised", oid,
                    f"{n_before - shapely.get_num_coordinates(g)} repeated vertex(es) removed")
        reason = shapely.is_valid_reason(g)
        if reason != "Valid Geometry":
            log.add(_validity_code(reason), "hard", "quarantined", oid, reason)
            continue
        if g.area < min_area:
            log.add("sliver", "hard", "quarantined", oid, f"area {g.area:.2f} m2 < {min_area} m2")
            continue
        if _exterior_is_cw(g):
            log.add("ring_orientation", "note", "normalised", oid, "re-oriented to exterior CCW / holes CW")
            g = orient_all(g)
        b = Building(
            id=oid, osm_type=el["type"], osm_id=el["id"], version=el.get("version"), timestamp=el.get("timestamp"),
            tags=el["tags"], geom_wgs84=orient_all(geom), geom=g, area_m2=float(g.area),
        )
        if bval not in KNOWN_BUILDING_VALUES:
            log.add("unrecognised_building_value", "warning", "flagged", oid, f"building={bval!r}")
            b.flags.append("unrecognised_building_value")
        kept.append(b)

    # Exact duplicate footprints: keep the lowest id, quarantine the rest.
    kept.sort(key=lambda b: (b.osm_type, b.osm_id))
    by_wkb = {}
    unique = []
    for b in kept:
        key = shapely.normalize(b.geom).wkb
        if key in by_wkb:
            log.add("duplicate_geometry", "hard", "quarantined", b.id, f"identical footprint to {by_wkb[key]}")
            continue
        by_wkb[key] = b.id
        unique.append(b)

    find_overlaps(unique, cfg, log)
    stats["quarantined"] = len(log.quarantined_ids())
    stats["buildings"] = len(unique)
    return unique, stats


def find_overlaps(buildings, cfg, log: QALog):
    """Flag pairs of footprints whose shared area exceeds both configured thresholds."""
    min_a = cfg["qa"]["overlap_min_area_m2"]
    min_f = cfg["qa"]["overlap_min_fraction"]
    geoms = [b.geom for b in buildings]
    if not geoms:
        return []
    tree = STRtree(geoms)
    left, right = tree.query(geoms, predicate="intersects")
    pairs = []
    for i, j in zip(left.tolist(), right.tolist()):
        if i >= j:
            continue
        inter = geoms[i].intersection(geoms[j]).area
        frac = inter / min(geoms[i].area, geoms[j].area)
        if inter >= min_a and frac >= min_f:
            a, b = buildings[i], buildings[j]
            check = "near_duplicate" if frac >= 0.95 else "overlap"
            log.add(check, "warning", "flagged", a.id, f"{b.id}: {inter:.1f} m2 shared ({frac:.0%} of the smaller)")
            for x in (a, b):
                if check not in x.flags:
                    x.flags.append(check)
            pairs.append((a.id, b.id, round(inter, 2), round(frac, 4)))
    return pairs
