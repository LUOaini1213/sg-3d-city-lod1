"""Height assignment with an explicit per-building `height_source`, and the checks that go with it.

Priority:
  1. "osm_height"  - a plausible OSM `height` tag;
  2. "hdb_levels"  - HDB max_floor_lvl x storey height, for blocks joined to HDB Property Information;
  3. "osm_levels"  - OSM `building:levels` x storey height;
  4. "default"     - the configured default height, always flagged.
An explicit height that is zero, negative, above the configured ceiling or unparseable is rejected (a hard error,
fixed by falling through to the next source).
"""

import statistics

from .osm import parse_height, parse_levels
from .qa import QALog

SOURCES = ("osm_height", "hdb_levels", "osm_levels", "default")


def hdb_levels(row) -> float | None:
    if not row:
        return None
    try:
        v = float(row["max_floor_lvl"])
    except (TypeError, ValueError, KeyError):
        return None
    return v if v > 0 else None


def assign(building, cfg, log: QALog) -> dict:
    hc = cfg["heights"]
    storey = hc["storey_height_m"]
    tags = building.tags
    explicit, why = parse_height(tags.get("height"))
    status = "ok"
    if explicit is None:
        status = why
        if why != "missing":
            log.add("height_unparseable", "hard", "fixed", building.id, f"height={tags.get('height')!r}")
    elif explicit <= 0:
        status = "not_positive"
        log.add("height_not_positive", "hard", "fixed", building.id, f"height={tags.get('height')!r}")
    elif explicit > hc["max_height_m"]:
        status = "above_max"
        log.add("height_above_max", "hard", "fixed", building.id, f"height={tags.get('height')!r}")
    osm_lv, _ = parse_levels(tags.get("building:levels"))
    hdb_lv = hdb_levels(building.hdb)

    if status == "ok":
        h, src, levels = explicit, "osm_height", (hdb_lv or osm_lv)
    elif hdb_lv:
        h, src, levels = hdb_lv * storey, "hdb_levels", hdb_lv
    elif osm_lv:
        h, src, levels = osm_lv * storey, "osm_levels", osm_lv
    else:
        h, src, levels = hc["default_height_m"], "default", None
        building.flags.append("default_height")

    # Plausibility of an explicit height against whatever level count exists.
    if status == "ok" and levels:
        ratio = explicit / levels
        if not hc["plausible_storey_min_m"] <= ratio <= hc["plausible_storey_max_m"]:
            log.add("height_levels_outlier", "warning", "flagged", building.id,
                    f"{explicit} m over {levels:g} levels = {ratio:.2f} m/storey")
            building.flags.append("height_levels_outlier")
    if osm_lv and hdb_lv and abs(osm_lv - hdb_lv) > 1:
        log.add("levels_disagree", "warning", "flagged", building.id,
                f"OSM building:levels={osm_lv:g}, HDB max_floor_lvl={hdb_lv:g}")
        building.flags.append("levels_disagree")

    building.height = {
        "height_m": round(h, 3),
        "height_source": src,
        "explicit_height_m": explicit,
        "explicit_status": status,
        "osm_levels": osm_lv,
        "hdb_levels": hdb_lv,
        "levels_used": levels if src != "osm_height" else None,
    }
    return building.height


def estimate_rows(buildings, storey):
    """Buildings with a plausible explicit height and a level count: what the levels-based estimate would have said."""
    rows = []
    for b in buildings:
        h = b.height
        if h["explicit_status"] != "ok":
            continue
        for src, lv in (("hdb_levels", h["hdb_levels"]), ("osm_levels", h["osm_levels"])):
            if lv:
                est = lv * storey
                rows.append({
                    "id": b.id, "levels_source": src, "levels": lv, "explicit_height_m": h["explicit_height_m"],
                    "estimate_m": round(est, 3), "error_m": round(est - h["explicit_height_m"], 3),
                    "explicit_equals_levels_x_storey": abs(est - h["explicit_height_m"]) < 0.01,
                })
                break
    return rows


def error_stats(rows) -> dict:
    if not rows:
        return {"n": 0}
    err = [r["error_m"] for r in rows]
    absr = sorted(abs(e) for e in err)
    ratio = [r["explicit_height_m"] / r["levels"] for r in rows]
    return {
        "n": len(rows),
        "mean_error_m": round(statistics.fmean(err), 2),
        "median_error_m": round(statistics.median(err), 2),
        "mae_m": round(statistics.fmean(absr), 2),
        "max_abs_error_m": round(absr[-1], 2),
        "n_exact_levels_x_storey": sum(r["explicit_equals_levels_x_storey"] for r in rows),
        "median_m_per_storey": round(statistics.median(ratio), 2),
    }


def levels_agreement(buildings) -> dict:
    pairs = [(b.height["osm_levels"], b.height["hdb_levels"], b.id) for b in buildings
             if b.height.get("osm_levels") and b.height.get("hdb_levels")]
    if not pairs:
        return {"n": 0}
    d = [o - h for o, h, _ in pairs]
    return {
        "n": len(pairs),
        "exact": sum(1 for x in d if x == 0),
        "within_1": sum(1 for x in d if abs(x) <= 1),
        "exact_pct": round(100 * sum(1 for x in d if x == 0) / len(d), 1),
        "within_1_pct": round(100 * sum(1 for x in d if abs(x) <= 1) / len(d), 1),
        "mean_abs_diff_levels": round(statistics.fmean(abs(x) for x in d), 2),
        "median_diff_levels": statistics.median(d),
        "max_abs_diff_levels": max(abs(x) for x in d),
    }
