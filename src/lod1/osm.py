"""Parse OpenStreetMap building elements: tag values and footprint assembly.

Input elements are the compact form written by `lod1.prepare` (one dict per OSM way or multipolygon relation, with
WGS84 coordinates). Nothing here repairs geometry; problems are returned as issue codes so the QA layer can decide.
"""

import re

from shapely.geometry import MultiPolygon, Polygon

FEET_TO_M = 0.3048
_NUM = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"

# building=* values in the tables of the OSM wiki page Key:building (checked 2026-11-06), plus the lifecycle values
# no / proposed / demolished. Anything else is kept but flagged: a typo ("schol") or an undocumented value.
KNOWN_BUILDING_VALUES = frozenset("""
yes no apartments barracks bungalow cabin coach_house clock_tower detached annexe dormitory farm ger hotel house
houseboat residential
semidetached_house static_caravan stilt_house terrace tree_house trullo commercial industrial kiosk office retail
supermarket warehouse cathedral chapel church kingdom_hall monastery mosque presbytery religious shrine synagogue
temple bakehouse bridge civic college fire_station government gatehouse hospital kindergarten museum public school
toilets train_station transportation university barn conservatory cowshed farm_auxiliary greenhouse slurry_tank
stable sty livestock grandstand pavilion riding_hall sports_hall sports_centre stadium allotment_house boathouse
hangar hut shed carport garage garages parking digester service tech_cab transformer_tower water_tower
storage_tank silo beach_hut bunker castle construction container guardhouse military outbuilding pagoda
quonset_hut roof ruins ship tent tower triumphal_arch windmill proposed demolished
""".split())


def parse_height(value):
    """Parse an OSM `height` value into metres.

    Returns (metres, None) or (None, reason). Accepts "12", "12.5", "12 m", "12m", "12 metres" and feet
    ("40'", "40 ft"). The value 0 parses to 0.0; whether 0 is plausible is a QA decision, not a parsing one.
    """
    if value is None:
        return None, "missing"
    s = str(value).strip().lower()
    if ";" in s:
        return None, "multiple_values"
    m = re.fullmatch(rf"({_NUM})\s*(m|metre|metres|meter|meters)?", s)
    if m:
        return float(m.group(1)), None
    m = re.fullmatch(rf"({_NUM})\s*('|ft|feet)", s)
    if m:
        return float(m.group(1)) * FEET_TO_M, None
    return None, "unparseable"


def parse_levels(value):
    """Parse `building:levels` into a positive number of storeys, or None (with a reason)."""
    if value is None:
        return None, "missing"
    s = str(value).strip()
    if not re.fullmatch(_NUM, s):
        return None, "unparseable"
    v = float(s)
    if v <= 0:
        return None, "not_positive"
    return v, None


def _merge_segments(segments):
    """Join open way segments end-to-end into closed rings. Returns (rings, n_unclosed_segments_left)."""
    rings = []
    pending = [list(seg) for seg in segments if len(seg) >= 2]
    while pending:
        cur = pending.pop(0)
        changed = True
        while cur[0] != cur[-1] and changed:
            changed = False
            for i, seg in enumerate(pending):
                if seg[0] == cur[-1]:
                    cur = cur + seg[1:]
                elif seg[-1] == cur[-1]:
                    cur = cur + seg[::-1][1:]
                elif seg[-1] == cur[0]:
                    cur = seg + cur[1:]
                elif seg[0] == cur[0]:
                    cur = seg[::-1] + cur[1:]
                else:
                    continue
                pending.pop(i)
                changed = True
                break
        if cur[0] != cur[-1]:
            return rings, 1 + len(pending)
        rings.append(cur)
    return rings, 0


def assemble(element):
    """Build a shapely footprint (WGS84 lon/lat) from a compact element.

    Returns (geometry or None, list of issue codes). Issue codes: "open_ring", "unclosed_relation_ring",
    "too_few_points", "no_outer_ring", "inner_outside_outer".
    """
    issues = []
    if element["type"] == "way":
        coords = [tuple(p) for p in element["geometry"]]
        if len(coords) < 2 or coords[0] != coords[-1]:
            return None, ["open_ring"]
        if len(set(coords[:-1])) < 3:
            return None, ["too_few_points"]
        return Polygon(coords), issues

    outers, inners = [], []
    for m in element["members"]:
        (inners if m["role"] == "inner" else outers).append([tuple(p) for p in m["geometry"]])
    outer_rings, left_o = _merge_segments(outers)
    inner_rings, left_i = _merge_segments(inners)
    if left_o or left_i:
        return None, ["unclosed_relation_ring"]
    if not outer_rings:
        return None, ["no_outer_ring"]
    polys = []
    for ring in outer_rings:
        if len(set(ring[:-1])) < 3:
            return None, ["too_few_points"]
        polys.append([ring, []])
    for ring in inner_rings:
        if len(set(ring[:-1])) < 3:
            return None, ["too_few_points"]
        host = [p for p in polys if Polygon(p[0]).contains(Polygon(ring).representative_point())]
        if not host:
            issues.append("inner_outside_outer")
            continue
        host[0][1].append(ring)
    parts = [Polygon(shell, holes) for shell, holes in polys]
    geom = parts[0] if len(parts) == 1 else MultiPolygon(parts)
    return geom, issues
