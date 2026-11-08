"""Join HDB Property Information rows to OSM footprints, and check the join against HDB's own footprints.

Pass 1 (address): normalised (block, street) from OSM addr:housenumber/addr:street against HDB blk_no/street.
Pass 2 (spatial fallback): for HDB rows still unmatched, find HDB's official footprint with the same block number
inside the area (HDB Existing Building layer). Not-yet-joined OSM footprints sitting on it (overlap >= half of the
smaller area, and it is the official footprint they overlap most) are joined if together they cover it with
IoU >= 0.5.
Check: every address-joined OSM footprint is compared with the official footprint of the same block. The official
layer carries a street code rather than a street name, so the check relies on block numbers being unique inside the
area; that is asserted, not assumed.
"""

import statistics
from collections import Counter, defaultdict

from shapely.geometry import shape
from shapely.ops import unary_union
from shapely.prepared import prep
from shapely.strtree import STRtree

from .address import hdb_key, normalise_block, osm_address_keys
from .crs import to_svy21
from .qa import QAError, QALog

OVERLAP_MIN = 0.5  # shared area / smaller area: "this OSM footprint sits on that official footprint"
SPATIAL_MIN_IOU = 0.5  # IoU needed before the spatial fallback accepts a block
IOU_GOOD = 0.8  # reporting threshold for "OSM outline matches the official footprint well"


def _tree(geoms):
    return STRtree(geoms) if geoms else None


def _hits(tree, geom) -> list[int]:
    return tree.query(geom, predicate="intersects").tolist() if tree is not None else []


def overlap_ratio(a, b) -> float:
    inter = a.intersection(b).area
    return inter / min(a.area, b.area) if inter > 0 else 0.0


def iou(a, b) -> float:
    inter = a.intersection(b).area
    return inter / a.union(b).area if inter > 0 else 0.0


def load_official(features, boundary_wgs84):
    """Official HDB footprints whose representative point lies in the area, in SVY21, keyed by block number."""
    pb = prep(boundary_wgs84)
    out = {}
    dup = []
    for f in features:
        g = shape(f["geometry"])
        if not pb.contains(g.representative_point()):
            continue
        blk = normalise_block(f["properties"]["BLK_NO"])
        if blk in out:
            dup.append(blk)
        out[blk] = {"geom": to_svy21(g), "props": f["properties"]}
    if dup:
        raise QAError(f"block numbers not unique among official HDB footprints in the area: {sorted(set(dup))}")
    return out


def join(buildings, hdb_rows, official_features, boundary_wgs84, town_code, log: QALog):
    rows_by_key = {}
    for r in hdb_rows:
        k = hdb_key(r)
        if k in rows_by_key:
            raise QAError(f"duplicate HDB key {k}")
        rows_by_key[k] = r
    universe = [r for r in hdb_rows if r["bldg_contract_town"] == town_code]
    blk_counts = Counter(normalise_block(r["blk_no"]) for r in universe)
    dup_blk = sorted(b for b, n in blk_counts.items() if n > 1)
    if dup_blk:
        raise QAError(f"block numbers not unique within HDB town {town_code}: {dup_blk}")
    official = load_official(official_features, boundary_wgs84)
    by_id = {b.id: b for b in buildings}

    # Pass 1: address.
    linked = defaultdict(list)  # hdb key -> [building ids]
    n_with_address = 0
    for b in buildings:
        keys = osm_address_keys(b.tags)
        if keys:
            n_with_address += 1
        hits = [k for k in keys if k in rows_by_key]
        if not hits:
            continue
        if len(set(hits)) > 1:
            log.add("multiple_hdb_addresses", "warning", "flagged", b.id, f"claims {sorted(set(hits))}; first used")
        k = hits[0]
        b.hdb, b.hdb_join = rows_by_key[k], "address"
        linked[k].append(b.id)

    # Check address links against the official footprint of the same block.
    checks = Counter()
    mismatches = []
    for k, ids in linked.items():
        off = official.get(k[0]) if rows_by_key[k]["bldg_contract_town"] == town_code else None
        for bid in ids:
            if off is None:
                checks["no_official_footprint"] += 1
                continue
            r = overlap_ratio(by_id[bid].geom, off["geom"])
            if r >= OVERLAP_MIN:
                checks["confirmed"] += 1
            else:
                checks["mismatch"] += 1
                mismatches.append({"id": bid, "blk_no": k[0], "street": k[1], "overlap_ratio": round(r, 3)})
                log.add("address_join_mismatch", "warning", "flagged", bid,
                        f"official footprint of block {k[0]} overlaps only {r:.0%}")

    # Pass 2: spatial fallback for unmatched rows of the area's town. Each not-yet-joined OSM footprint is assigned
    # to the one official footprint it overlaps most; a block is joined when the union of the OSM footprints
    # assigned to it covers the official footprint with IoU >= SPATIAL_MIN_IOU.
    off_items = sorted(official.items())
    off_tree = _tree([o["geom"] for _, o in off_items])
    free_by_blk = defaultdict(list)
    blocks_under = {}  # OSM id -> official blocks it sits on
    for b in buildings:
        hits = sorted(((overlap_ratio(b.geom, off_items[j][1]["geom"]), off_items[j][0])
                       for j in _hits(off_tree, b.geom)), reverse=True)
        hits = [h for h in hits if h[0] >= OVERLAP_MIN]
        blocks_under[b.id] = [h[1] for h in hits]
        if hits and b.hdb is None:
            free_by_blk[hits[0][1]].append(b)
            if len(hits) > 1:
                log.add("osm_footprint_spans_several_blocks", "warning", "flagged", b.id,
                        "overlaps official footprints of blocks " + ", ".join(h[1] for h in hits))
    all_tree = _tree([b.geom for b in buildings])
    unmatched = []
    for r in sorted(universe, key=lambda r: hdb_key(r)):
        k = hdb_key(r)
        if linked.get(k):
            continue
        off = official.get(k[0])
        if off is None:
            unmatched.append({**_row_brief(r), "reason": "no_official_footprint_in_area", "detail": ""})
            continue
        cand = free_by_blk.get(k[0], [])
        if cand and iou(unary_union([b.geom for b in cand]), off["geom"]) >= SPATIAL_MIN_IOU:
            for b in cand:
                b.hdb, b.hdb_join = r, "spatial"
                linked[k].append(b.id)
                claimed = osm_address_keys(b.tags)
                if claimed:
                    log.add("spatial_join_address_conflict", "warning", "flagged", b.id,
                            f"OSM address {claimed[0][0]} {claimed[0][1]} vs HDB block {r['blk_no']} {r['street']}")
            continue
        others = [buildings[i] for i in _hits(all_tree, off["geom"])
                  if overlap_ratio(buildings[i].geom, off["geom"]) >= OVERLAP_MIN]
        if any(o.hdb is not None for o in others):
            reason = "osm_footprint_joined_to_another_block"
        elif any(len(blocks_under.get(o.id, ())) > 1 for o in cand + others):
            reason = "one_osm_outline_covers_several_blocks"
        elif cand:
            reason = "osm_overlap_below_iou_threshold"
        else:
            reason = "no_osm_footprint_over_official_footprint"
        detail = ", ".join(f"{o.id} ({o.tags.get('addr:housenumber', '-')} {o.tags.get('addr:street', '-')})"
                           for o in (cand or others))
        unmatched.append({**_row_brief(r), "reason": reason, "detail": detail})

    n_universe = len(universe)
    n_addr = sum(1 for r in universe if any(by_id[i].hdb_join == "address" for i in linked.get(hdb_key(r), [])))
    n_spatial = sum(1 for r in universe if hdb_key(r) in linked and linked[hdb_key(r)]
                    and all(by_id[i].hdb_join == "spatial" for i in linked[hdb_key(r)]))
    outside_town = sorted({k for k in linked if rows_by_key[k]["bldg_contract_town"] != town_code})
    one_to_many = sum(1 for k, v in linked.items() if len(v) > 1)

    agreement = footprint_agreement(buildings, official, linked)
    return {
        "hdb_rows_in_town": n_universe,
        "matched_address": n_addr,
        "matched_spatial": n_spatial,
        "matched_total": n_addr + n_spatial,
        "address_rate_pct": round(100 * n_addr / n_universe, 1),
        "total_rate_pct": round(100 * (n_addr + n_spatial) / n_universe, 1),
        "unmatched": len(unmatched),
        "unmatched_by_reason": dict(sorted(Counter(u["reason"] for u in unmatched).items())),
        "matched_rows_outside_town": len(outside_town),
        "hdb_rows_with_several_osm_footprints": one_to_many,
        "osm_buildings_with_address": n_with_address,
        "osm_buildings_joined": sum(1 for b in buildings if b.hdb is not None),
        "address_join_check": {
            "confirmed": checks["confirmed"],
            "mismatch": checks["mismatch"],
            "no_official_footprint": checks["no_official_footprint"],
            "checkable": checks["confirmed"] + checks["mismatch"],
            "confirmed_pct": round(100 * checks["confirmed"] / max(1, checks["confirmed"] + checks["mismatch"]), 1),
        },
        "official_footprints_in_area": len(official),
        "footprint_agreement": agreement,
    }, unmatched, mismatches


def _row_brief(r):
    return {"blk_no": r["blk_no"], "street": r["street"], "max_floor_lvl": r["max_floor_lvl"],
            "year_completed": r["year_completed"]}


def footprint_agreement(buildings, official, linked):
    """How well OSM footprints match HDB's official footprints, block by block.

    Only address-joined blocks count: spatially joined blocks were selected by IoU, so including them would bias
    the agreement upwards.
    """
    by_id = {b.id: b for b in buildings}
    ious, offsets = [], []
    for k, ids in linked.items():
        ids = [i for i in ids if by_id[i].hdb_join == "address"]
        off = official.get(k[0])
        if off is None or not ids:
            continue
        g = unary_union([by_id[i].geom for i in ids])
        ious.append(iou(g, off["geom"]))
        offsets.append(g.centroid.distance(off["geom"].centroid))
    # Completeness: share of official footprints at least half covered by any OSM building.
    tree = _tree([b.geom for b in buildings])
    covered = 0
    for off in official.values():
        idx = _hits(tree, off["geom"])
        if idx:
            g = unary_union([buildings[i].geom for i in idx])
            if g.intersection(off["geom"]).area >= 0.5 * off["geom"].area:
                covered += 1
    if not ious:
        return {"n": 0}
    ious_sorted = sorted(ious)
    return {
        "n_blocks": len(ious),
        "median_iou": round(statistics.median(ious), 3),
        "p10_iou": round(ious_sorted[int(0.1 * (len(ious) - 1))], 3),
        "iou_good": IOU_GOOD,
        "iou_good_pct": round(100 * sum(1 for x in ious if x >= IOU_GOOD) / len(ious), 1),
        "median_centroid_offset_m": round(statistics.median(offsets), 2),
        "official_covered_by_osm": covered,
        "official_covered_by_osm_pct": round(100 * covered / len(official), 1),
    }
