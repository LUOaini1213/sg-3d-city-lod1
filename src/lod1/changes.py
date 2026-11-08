"""Change detection between two OSM snapshots of the same area, after both went through the same QA and heights.

OSM ids are the join key. An id present in only one snapshot is not necessarily a change on the ground: mappers
re-draw, merge and split outlines under new ids. So added and removed buildings are split by footprint coverage:
  added_new / removed_gone          - less than half of the footprint is covered by the other snapshot's buildings;
  added_remapped / removed_remapped - at least half is covered: the same ground re-drawn under other ids.
For ids present in both:
  geometry_changed   - symmetric difference of the footprints >= GEOM_TOL_M2;
  height_changed     - model height differs by more than 1 cm or the height source changed;
  attributes_changed - a modelled tag (building type, address, name, levels, height) changed;
  version_only       - OSM version moved but nothing the model uses changed.
"""

from shapely.ops import unary_union
from shapely.strtree import STRtree

GEOM_TOL_M2 = 1.0
COVER_MIN = 0.5
MODEL_TAGS = ("building", "addr:housenumber", "addr:street", "name", "building:levels", "height")


def _covered_fraction(geom, tree, geoms) -> float:
    idx = tree.query(geom, predicate="intersects").tolist()
    if not idx:
        return 0.0
    return unary_union([geoms[i] for i in idx]).intersection(geom).area / geom.area


def _split(ids, src, other):
    geoms = [b.geom for b in other.values()]
    tree = STRtree(geoms)
    new, remapped = [], []
    for i in ids:
        (remapped if _covered_fraction(src[i].geom, tree, geoms) >= COVER_MIN else new).append(i)
    return new, remapped


def diff(previous, current) -> dict:
    prev = {b.id: b for b in previous}
    curr = {b.id: b for b in current}
    added_new, added_remapped = _split(sorted(set(curr) - set(prev)), curr, prev)
    removed_gone, removed_remapped = _split(sorted(set(prev) - set(curr)), prev, curr)

    changed = {"geometry_changed": [], "height_changed": [], "attributes_changed": [], "version_only": []}
    unchanged = 0
    for i in sorted(set(prev) & set(curr)):
        a, b = prev[i], curr[i]
        kinds = []
        if a.geom.symmetric_difference(b.geom).area >= GEOM_TOL_M2:
            kinds.append("geometry_changed")
        if (abs(a.height["height_m"] - b.height["height_m"]) > 0.01
                or a.height["height_source"] != b.height["height_source"]):
            kinds.append("height_changed")
        if any(a.tags.get(k) != b.tags.get(k) for k in MODEL_TAGS):
            kinds.append("attributes_changed")
        if not kinds and a.version != b.version:
            kinds.append("version_only")
        for k in kinds:
            changed[k].append(i)
        if not kinds:
            unchanged += 1

    def area(ids, src):
        return round(sum(src[i].area_m2 for i in ids), 1)

    return {
        "buildings_previous": len(prev),
        "buildings_current": len(curr),
        "added_new": len(added_new),
        "added_new_area_m2": area(added_new, curr),
        "added_remapped": len(added_remapped),
        "removed_gone": len(removed_gone),
        "removed_gone_area_m2": area(removed_gone, prev),
        "removed_remapped": len(removed_remapped),
        "geometry_changed": len(changed["geometry_changed"]),
        "height_changed": len(changed["height_changed"]),
        "attributes_changed": len(changed["attributes_changed"]),
        "version_only": len(changed["version_only"]),
        "unchanged": unchanged,
        "ids": {"added_new": added_new, "added_remapped": added_remapped, "removed_gone": removed_gone,
                "removed_remapped": removed_remapped, **changed},
    }
