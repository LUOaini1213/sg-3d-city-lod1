"""Offline pipeline: data/derived/ -> outputs/ (CityJSON, GLB, WGS84 GeoJSON, QA report, results).

Run:  python -m lod1.pipeline              # writes outputs/
      python -m lod1.pipeline --out DIR    # writes somewhere else (used by the reproducibility check)

Exit status 0 on success, 2 when a QA gate fails (the QA report is still written, with status FAILED).
"""

import argparse
import csv
import io
import json
import sys
from pathlib import Path

from shapely.geometry import mapping, shape

from . import ROOT
from . import buildings as bld
from . import changes, cityjson, gltf, heights, join, report
from .config import load
from .crs import to_svy21
from .qa import QAError, QALog, gate_invariants, gate_quarantine

DERIVED = ROOT / "data" / "derived"
OUT = ROOT / "outputs"


def load_inputs(cfg, derived=DERIVED):
    slug = cfg["area"]["slug"]
    b = json.loads((derived / f"{slug}_boundary.geojson").read_text(encoding="utf-8"))
    boundary = shape(b["features"][0]["geometry"])
    snaps = {k: json.loads((derived / f"{slug}_osm_{k}.json").read_text(encoding="utf-8"))
             for k in ("current", "previous")}
    text = (derived / f"hdb_property_{slug}.csv").read_text(encoding="utf-8")
    hdb_rows = list(csv.DictReader(io.StringIO(text)))
    official = json.loads((derived / f"hdb_footprints_{slug}.geojson").read_text(encoding="utf-8"))["features"]
    return boundary, snaps, hdb_rows, official


def model_snapshot(elements, boundary, hdb_rows, official, cfg, log):
    """QA'd footprints -> HDB join -> heights. Returns (buildings, build stats, join stats, unmatched, mismatches)."""
    blds, stats = bld.build(elements, boundary, cfg, log)
    jstats, unmatched, mismatches = join.join(blds, hdb_rows, official, boundary, cfg["area"]["hdb_town_code"], log)
    for b in blds:
        heights.assign(b, cfg, log)
    return blds, stats, jstats, unmatched, mismatches


def _pct(n, d, nd=1):
    return round(100 * n / d, nd) if d else 0.0


def height_mix(blds):
    total_area = sum(b.area_m2 for b in blds)
    out = {}
    for s in heights.SOURCES:
        sel = [b for b in blds if b.height["height_source"] == s]
        out[s] = {"count": len(sel), "pct": _pct(len(sel), len(blds)),
                  "area_pct": _pct(sum(b.area_m2 for b in sel), total_area)}
    return out


def explicit_summary(blds, log):
    tagged = [b for b in blds if "height" in b.tags]
    st = {}
    for b in tagged:
        st[b.height["explicit_status"]] = st.get(b.height["explicit_status"], 0) + 1
    return {"tagged": len(tagged), "valid": st.get("ok", 0), "rejected": len(tagged) - st.get("ok", 0),
            "rejected_by_reason": {k: v for k, v in sorted(st.items()) if k != "ok"},
            "zero_on_hdb_blocks": sum(1 for b in tagged if b.height["explicit_status"] == "not_positive" and b.hdb)}


def default_by_type(blds, top=5):
    """OSM building=* values among default-height buildings, most common first (ties by name)."""
    c = {}
    for b in blds:
        if b.height["height_source"] == "default":
            c[b.tags.get("building")] = c.get(b.tags.get("building"), 0) + 1
    ranked = sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))
    out = dict(ranked[:top])
    if len(ranked) > top:
        out["(other values)"] = sum(v for _, v in ranked[top:])
    return out


def completeness(blds):
    n = len(blds)
    return {
        "address_pct": _pct(sum(1 for b in blds if b.tags.get("addr:housenumber") and b.tags.get("addr:street")), n),
        "osm_levels_pct": _pct(sum(1 for b in blds if b.height["osm_levels"]), n),
        "any_levels_pct": _pct(sum(1 for b in blds if b.height["osm_levels"] or b.height["hdb_levels"]), n),
        "name_pct": _pct(sum(1 for b in blds if b.tags.get("name")), n),
        "hdb_joined_pct": _pct(sum(1 for b in blds if b.hdb), n),
        "required_attributes_pct": 100.0,  # overwritten from the invariant check below
    }


def _round_coords(c, nd=7):
    return round(c, nd) if isinstance(c, float) else [_round_coords(x, nd) for x in c]


def footprints_geojson(blds):
    """The original WGS84 footprints (as assembled from OSM, before reprojection) with the model attributes."""
    feats = []
    for b in sorted(blds, key=lambda b: b.id):
        g = mapping(b.geom_wgs84)
        feats.append({"type": "Feature", "properties": cityjson.attributes(b),
                      "geometry": {"type": g["type"], "coordinates": _round_coords(g["coordinates"])}})
    return {"type": "FeatureCollection",
            "attribution": "(c) OpenStreetMap contributors (ODbL 1.0); HDB Property Information (SODL v1.0)",
            "features": feats}


def run(cfg, derived=DERIVED, out=OUT):
    slug = cfg["area"]["slug"]
    out.mkdir(parents=True, exist_ok=True)
    boundary, snaps, hdb_rows, official = load_inputs(cfg, derived)
    log = QALog()
    results = {"status": "FAILED"}
    try:
        blds, stats, jstats, unmatched, mismatches = model_snapshot(
            snaps["current"]["elements"], boundary, hdb_rows, official, cfg, log)
        qfrac = gate_quarantine(stats["quarantined"], stats["candidates"], cfg["qa"]["max_quarantine_fraction"])

        title = f"LOD1 buildings of {cfg['area']['planning_area'].title()} planning area (open data)"
        doc = cityjson.build_document(blds, cfg, snaps["current"]["snapshot_date"], title)
        failures, meas = cityjson.check_invariants(doc, blds, cfg)
        gate_invariants(failures)
        schema = cityjson.validate_schema(doc)
        if not schema["schema_valid"] or schema.get("cjval") == "invalid":
            raise QAError(f"CityJSON schema validation failed: {schema}")

        cj_path = out / f"{slug}_lod1.city.json"
        cj_path.write_text(cityjson.dumps(doc) + "\n", encoding="utf-8", newline="\n")
        cx = round((doc["metadata"]["geographicalExtent"][0] + doc["metadata"]["geographicalExtent"][3]) / 2)
        cy = round((doc["metadata"]["geographicalExtent"][1] + doc["metadata"]["geographicalExtent"][4]) / 2)
        glb = gltf.write_glb(blds, out / f"{slug}_lod1.glb", (cx, cy))
        gj = footprints_geojson(blds)
        (out / f"{slug}_footprints_wgs84.geojson").write_text(
            json.dumps(gj, separators=(",", ":"), ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

        # Change detection against the previous snapshot (same QA, same HDB table).
        prev_log = QALog()
        prev_blds, prev_stats, _, _, _ = model_snapshot(
            snaps["previous"]["elements"], boundary, hdb_rows, official, cfg, prev_log)
        ch = changes.diff(prev_blds, blds)

        est_rows = heights.estimate_rows(blds, cfg["heights"]["storey_height_m"])
        comp = completeness(blds)
        comp["required_attributes_pct"] = _pct(len(blds) - len(failures["required_attributes"]), len(blds))
        boundary_svy = to_svy21(boundary)
        excluded_total = sum(stats["excluded_by_type"].values())
        results = {
            "status": "OK",
            "area": {"planning_area": cfg["area"]["planning_area"],
                     "boundary_area_km2": round(boundary_svy.area / 1e6, 2)},
            "snapshots": {"current": snaps["current"]["snapshot_date"],
                          "previous": snaps["previous"]["snapshot_date"]},
            "config": {"hdb_town_code": cfg["area"]["hdb_town_code"],
                       "storey_height_m": cfg["heights"]["storey_height_m"],
                       "default_height_m": cfg["heights"]["default_height_m"],
                       "min_footprint_area_m2": cfg["qa"]["min_footprint_area_m2"],
                       "max_quarantine_pct": round(100 * cfg["qa"]["max_quarantine_fraction"], 1),
                       "plausible_storey_min_m": cfg["heights"]["plausible_storey_min_m"],
                       "plausible_storey_max_m": cfg["heights"]["plausible_storey_max_m"],
                       "max_height_m": cfg["heights"]["max_height_m"],
                       "overlap_min_area_m2": cfg["qa"]["overlap_min_area_m2"],
                       "overlap_min_pct": round(100 * cfg["qa"]["overlap_min_fraction"], 1),
                       "volume_rel_tol": cfg["qa"]["volume_rel_tol"],
                       "crs_roundtrip_tol_m": cfg["qa"]["crs_roundtrip_tol_m"],
                       "cityjson_scale_m": cfg["qa"]["cityjson_scale_m"],
                       "join_overlap_min": join.OVERLAP_MIN,
                       "join_spatial_min_iou": join.SPATIAL_MIN_IOU,
                       "change_geom_tol_m2": changes.GEOM_TOL_M2,
                       "change_cover_min": changes.COVER_MIN,
                       "excluded_building_values": cfg["osm"]["exclude_building_values"]},
            "inputs": {"osm_elements_touching_area": stats["elements"], "outside_area": stats["outside_area"],
                       "excluded_by_type": dict(sorted(stats["excluded_by_type"].items())),
                       "excluded_total": excluded_total, "candidates": stats["candidates"]},
            "buildings": len(blds),
            "footprint_area_ha": round(sum(b.area_m2 for b in blds) / 1e4, 1),
            "building_coverage_pct": _pct(sum(b.area_m2 for b in blds), boundary_svy.area),
            "height_source": height_mix(blds),
            "explicit_height": explicit_summary(blds, log),
            "height_default_by_type": default_by_type(blds),
            "height_estimate_check": heights.error_stats(est_rows),
            "levels_agreement": heights.levels_agreement(blds),
            "join": {**jstats, "address_conflict_examples": [
                f.detail for f in sorted(log.findings, key=lambda f: f.object_id)
                if f.check == "spatial_join_address_conflict"][:3]},
            "qa": {**log.summary(), "quarantine_pct": round(100 * qfrac, 2),
                   "counts": {r["check"]: r["count"] for r in log.summary()["by_check"]}},
            "attribute_completeness": comp,
            "output_invariants": {"buildings_checked": len(blds),
                                  "failures": sum(len(v) for v in failures.values()),
                                  "invariants": sorted(failures), **meas},
            "schema_validation": schema,
            "outputs": {
                "cityjson": {"file": cj_path.name, "city_objects": len(doc["CityObjects"]),
                             "vertices": len(doc["vertices"]), "bytes": cj_path.stat().st_size},
                "glb": {"file": f"{slug}_lod1.glb", **glb},
            },
            "changes": {k: v for k, v in ch.items() if k != "ids"},
            "previous_snapshot_qa": {"buildings": prev_stats["buildings"], **{
                k: v for k, v in prev_log.summary().items() if k != "by_check"}},
        }
        (out / "changes.json").write_text(json.dumps(ch, indent=1) + "\n", encoding="utf-8", newline="\n")
        report.write_csv(out / "height_estimate_check.csv", est_rows)
        report.write_csv(out / "hdb_join_unmatched.csv", unmatched,
                         ["blk_no", "street", "max_floor_lvl", "year_completed", "reason", "detail"])
        report.write_csv(out / "hdb_join_mismatches.csv", mismatches,
                         ["id", "blk_no", "street", "overlap_ratio"])
    except QAError as e:
        results = {"status": "FAILED", "error": str(e), "qa": log.summary()}
        report.write_qa(out, results, log)
        raise
    report.write_qa(out, results, log)
    (out / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n",
                                      encoding="utf-8", newline="\n")
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default=None)
    ap.add_argument("--derived", default=str(DERIVED))
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args(argv)
    cfg = load(args.config) if args.config else load()
    try:
        r = run(cfg, Path(args.derived), Path(args.out))
    except QAError as e:
        print(f"QA FAILED: {e}", file=sys.stderr)
        return 2
    print(f"OK: {r['buildings']} buildings, {r['qa']['hard_found']} hard errors found "
          f"({r['qa']['hard_fixed']} fixed, {r['qa']['hard_quarantined']} quarantined), "
          f"schema valid: {r['schema_validation']['schema_valid']}, cjval: {r['schema_validation'].get('cjval')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
