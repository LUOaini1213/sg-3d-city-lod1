"""Height priority, plausibility checks, estimate-error statistics and the HDB join, on synthetic data."""

import pytest
from shapely.geometry import box, mapping

from conftest import DEG_PER_M, LAT0, LON0, square_lonlat, way
from lod1 import heights
from lod1.buildings import build
from lod1.join import join
from lod1.qa import QAError, QALog


def _blds(elements, boundary, cfg, log):
    blds, _ = build(elements, boundary, cfg, log)
    return blds


def _hdb(blk, street, lvl, town="BH"):
    return {"blk_no": blk, "street": street, "max_floor_lvl": str(lvl), "year_completed": "1990",
            "bldg_contract_town": town}


def _official(blk, x, y, w, h, stc="BIS01A"):
    x0, y0 = LON0 + x * DEG_PER_M, LAT0 + y * DEG_PER_M
    g = box(x0, y0, x0 + w * DEG_PER_M, y0 + h * DEG_PER_M)
    return {"type": "Feature", "properties": {"BLK_NO": blk, "ST_COD": stc, "OBJECTID": 1},
            "geometry": mapping(g)}


@pytest.mark.parametrize("tags, hdb_lvl, expect_h, expect_src", [
    ({"height": "45"}, 20, 45.0, "osm_height"),
    ({"height": "0", "building:levels": "12"}, 20, 60.0, "hdb_levels"),  # height=0 rejected, HDB beats OSM levels
    ({"height": "0", "building:levels": "12"}, None, 36.0, "osm_levels"),
    ({"building:levels": "2.5"}, None, 7.5, "osm_levels"),
    ({"height": "999"}, None, 6.0, "default"),  # above the ceiling -> rejected -> nothing else -> default
    ({}, None, 6.0, "default"),
])
def test_height_priority(cfg, tags, hdb_lvl, expect_h, expect_src):
    class B:
        id = "way/1"
        flags = []

    b = B()
    b.tags = tags
    b.flags = []
    b.hdb = {"max_floor_lvl": str(hdb_lvl)} if hdb_lvl else None
    log = QALog()
    h = heights.assign(b, cfg, log)
    assert h["height_m"] == pytest.approx(expect_h)
    assert h["height_source"] == expect_src
    if tags.get("height") in ("0", "999"):
        assert log.count(severity="hard", action="fixed") == 1
    if expect_src == "default":
        assert "default_height" in b.flags


def test_height_levels_outlier_and_levels_disagreement_are_flagged(cfg):
    class B:
        id = "way/9"

    b = B()
    b.tags = {"height": "100", "building:levels": "10"}  # 10 m per storey
    b.flags = []
    b.hdb = {"max_floor_lvl": "13"}
    log = QALog()
    heights.assign(b, cfg, log)
    assert log.count(check="height_levels_outlier") == 1
    assert log.count(check="levels_disagree") == 1
    b2 = B()
    b2.tags, b2.flags, b2.hdb = {"height": "36", "building:levels": "12"}, [], {"max_floor_lvl": "12"}
    log2 = QALog()
    heights.assign(b2, cfg, log2)
    assert log2.findings == []


def test_estimate_error_statistics(cfg):
    class B:
        pass

    rows = []
    for i, (h, lv) in enumerate([(30.0, 10), (40.0, 12), (12.0, 4)]):
        b = B()
        b.id = f"way/{i}"
        b.height = {"explicit_status": "ok", "explicit_height_m": h, "hdb_levels": None, "osm_levels": lv}
        rows.append(b)
    est = heights.estimate_rows(rows, 3.0)
    assert [r["error_m"] for r in est] == [0.0, -4.0, 0.0]
    s = heights.error_stats(est)
    assert s["n"] == 3 and s["mae_m"] == pytest.approx(4 / 3, abs=0.01)
    assert s["mean_error_m"] == pytest.approx(-4 / 3, abs=0.01)
    assert s["median_error_m"] == 0.0 and s["max_abs_error_m"] == 4.0
    assert s["n_exact_levels_x_storey"] == 2
    assert s["median_m_per_storey"] == pytest.approx(3.0)


def test_levels_agreement():
    class B:
        pass

    bs = []
    for o, h in [(12, 12), (13, 12), (10, 16)]:
        b = B()
        b.id = "x"
        b.height = {"osm_levels": o, "hdb_levels": h}
        bs.append(b)
    a = heights.levels_agreement(bs)
    assert a["n"] == 3 and a["exact"] == 1 and a["within_1"] == 2 and a["max_abs_diff_levels"] == 6


def test_address_join_spatial_fallback_and_unmatched_reasons(cfg, boundary):
    st12 = {"addr:street": "Bishan Street 12"}
    els = [
        way(1, square_lonlat(10, 10, 30, 15), **{"addr:housenumber": "101"}, **st12),
        way(2, square_lonlat(100, 10, 30, 15)),  # no address, sits on official footprint of 102
        way(3, square_lonlat(200, 10, 30, 15), **{"addr:housenumber": "999"}, **st12),  # wrong number, on 103
        way(4, square_lonlat(400, 400, 30, 15), **{"addr:housenumber": "105"}, **st12),  # far from 105's footprint
        way(6, square_lonlat(300, 10, 30, 15), **{"addr:housenumber": "101"}, **st12),  # sits on 106, claims 101
    ]
    rows = [_hdb(str(n), "BISHAN ST 12", 4) for n in range(101, 107)] + [_hdb("7", "OTHER RD", 3, town="XX")]
    official = [_official("101", 10, 10, 30, 15), _official("102", 100.5, 10, 30, 15),
                _official("103", 200, 10, 30, 15), _official("105", 10, 300, 30, 15),
                _official("106", 300, 10, 30, 15)]
    log = QALog()
    blds = _blds(els, boundary, cfg, log)
    stats, unmatched, mismatches = join(blds, rows, official, boundary, "BH", log)
    by = {b.id: b for b in blds}
    assert {i: (b.hdb_join, b.hdb["blk_no"] if b.hdb else None) for i, b in by.items()} == {
        "way/1": ("address", "101"), "way/2": ("spatial", "102"), "way/3": ("spatial", "103"),
        "way/4": ("address", "105"), "way/6": ("address", "101")}
    assert log.count(check="spatial_join_address_conflict") == 1
    assert stats["hdb_rows_in_town"] == 6
    assert stats["matched_address"] == 2 and stats["matched_spatial"] == 2
    assert stats["address_rate_pct"] == 33.3 and stats["total_rate_pct"] == 66.7
    assert stats["hdb_rows_with_several_osm_footprints"] == 1
    reasons = {u["blk_no"]: u["reason"] for u in unmatched}
    assert reasons == {"104": "no_official_footprint_in_area", "106": "osm_footprint_joined_to_another_block"}
    # Address joins that land away from HDB's own footprint of that block must be caught.
    assert sorted(m["id"] for m in mismatches) == ["way/4", "way/6"]
    assert stats["address_join_check"] == {"confirmed": 1, "mismatch": 2, "no_official_footprint": 0,
                                           "checkable": 3, "confirmed_pct": 33.3}
    assert stats["footprint_agreement"]["n_blocks"] == 2


def test_spatial_fallback_rejects_a_small_shed_on_a_block(cfg, boundary):
    els = [way(1, square_lonlat(12, 12, 4, 4))]  # 16 m2 shed inside a 450 m2 official footprint
    rows = [_hdb("101", "BISHAN ST 12", 12)]
    log = QALog()
    blds = _blds(els, boundary, cfg, log)
    stats, unmatched, _ = join(blds, rows, [_official("101", 10, 10, 30, 15)], boundary, "BH", log)
    assert blds[0].hdb is None
    assert unmatched[0]["reason"] == "osm_overlap_below_iou_threshold"


def test_join_fails_loudly_on_ambiguous_block_numbers(cfg, boundary):
    log = QALog()
    blds = _blds([way(1, square_lonlat(10, 10, 30, 15))], boundary, cfg, log)
    rows = [_hdb("101", "BISHAN ST 12", 12), _hdb("101", "BISHAN ST 13", 12)]
    with pytest.raises(QAError, match="not unique"):
        join(blds, rows, [], boundary, "BH", log)
    with pytest.raises(QAError, match="duplicate HDB key"):
        join(blds, [_hdb("101", "BISHAN ST 12", 12), _hdb("101", "BISHAN STREET 12", 9)], [], boundary, "BH", log)
