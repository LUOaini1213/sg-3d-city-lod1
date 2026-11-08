"""QA on input footprints: each defect class is planted in a synthetic element and must be caught."""

import pytest

from conftest import DEG_PER_M, LAT0, LON0, square_lonlat, way
from lod1.buildings import build
from lod1.qa import QAError, QALog, gate_invariants, gate_quarantine


def _run(elements, boundary, cfg):
    log = QALog()
    blds, stats = build(elements, boundary, cfg, log)
    return blds, stats, log


def test_clean_square_passes_and_is_reprojected(cfg, boundary):
    blds, stats, log = _run([way(1, square_lonlat(10, 10, 20, 30))], boundary, cfg)
    assert [b.id for b in blds] == ["way/1"]
    assert blds[0].area_m2 == pytest.approx(600, rel=0.01)  # metres, so it was reprojected
    assert blds[0].geom.exterior.is_ccw
    assert log.count(severity="hard") == 0 and stats["candidates"] == 1


def test_clockwise_ring_is_normalised_not_rejected(cfg, boundary):
    blds, _, log = _run([way(1, square_lonlat(10, 10, 20, 30, cw=True))], boundary, cfg)
    assert len(blds) == 1 and blds[0].geom.exterior.is_ccw
    assert log.count(check="ring_orientation", action="normalised") == 1
    assert log.count(severity="hard") == 0


def test_self_intersecting_bowtie_is_quarantined(cfg, boundary):
    x0, y0, d = LON0 + 0.001, LAT0 + 0.001, 20 * DEG_PER_M
    bowtie = [[x0, y0], [x0 + d, y0 + d], [x0 + d, y0], [x0, y0 + d], [x0, y0]]
    blds, _, log = _run([way(1, bowtie), way(2, square_lonlat(100, 100, 10, 10))], boundary, cfg)
    assert [b.id for b in blds] == ["way/2"]
    assert log.count(check="self_intersection", severity="hard", action="quarantined") == 1


def test_sliver_below_minimum_area_is_quarantined(cfg, boundary):
    blds, _, log = _run([way(1, square_lonlat(10, 10, 1.0, 1.0)), way(2, square_lonlat(50, 50, 2.0, 2.0))],
                        boundary, cfg)
    assert [b.id for b in blds] == ["way/2"]
    assert log.count(check="sliver", action="quarantined") == 1


def test_duplicate_id_and_duplicate_geometry_are_quarantined(cfg, boundary):
    a = way(1, square_lonlat(10, 10, 20, 20))
    dup_id = way(1, square_lonlat(200, 200, 20, 20))
    dup_geom = way(7, square_lonlat(10, 10, 20, 20, cw=True))  # same footprint, other id and winding
    blds, _, log = _run([a, dup_id, dup_geom], boundary, cfg)
    assert [b.id for b in blds] == ["way/1"]
    assert log.count(check="duplicate_id") == 1
    assert log.count(check="duplicate_geometry") == 1


def test_duplicate_geometry_found_whatever_the_start_vertex(cfg, boundary):
    ring = square_lonlat(10, 10, 20, 20)
    rotated = ring[2:-1] + ring[:3]  # same square, drawn from the opposite corner
    blds, _, log = _run([way(1, ring), way(2, rotated)], boundary, cfg)
    assert [b.id for b in blds] == ["way/1"]
    assert log.count(check="duplicate_geometry") == 1


def test_open_way_is_quarantined(cfg, boundary):
    ring = square_lonlat(10, 10, 20, 20)[:-1]
    blds, _, log = _run([way(1, ring)], boundary, cfg)
    assert blds == [] and log.count(check="open_ring", action="quarantined") == 1


def test_excluded_types_and_outside_area_are_counted_not_modelled(cfg, boundary):
    els = [way(1, square_lonlat(10, 10, 20, 20), building="roof"),
           way(2, square_lonlat(-500, -500, 20, 20)),
           way(3, square_lonlat(100, 100, 20, 20))]
    blds, stats, log = _run(els, boundary, cfg)
    assert [b.id for b in blds] == ["way/3"]
    assert stats["excluded_by_type"] == {"roof": 1} and stats["outside_area"] == 1
    assert stats["candidates"] == 1 and log.findings == []


def test_overlap_and_near_duplicate_are_flagged_but_kept(cfg, boundary):
    els = [way(1, square_lonlat(10, 10, 20, 20)), way(2, square_lonlat(16, 10, 20, 20)),  # 70 % shared
           way(3, square_lonlat(300, 300, 20, 20)), way(4, square_lonlat(300.2, 300, 20, 20)),  # 99 % shared
           way(5, square_lonlat(600, 600, 20, 20)), way(6, square_lonlat(620, 600, 20, 20)),  # only touching
           way(8, square_lonlat(800, 800, 20, 20)), way(9, square_lonlat(819.9, 800, 20, 20))]  # 2 m2, 0.5 %
    blds, _, log = _run(els, boundary, cfg)
    assert len(blds) == 8
    assert log.count(check="overlap") == 1 and log.count(check="near_duplicate") == 1
    assert "overlap" in blds[0].flags and "near_duplicate" in blds[2].flags
    assert not blds[4].flags and not blds[5].flags
    assert not blds[6].flags and not blds[7].flags  # above the area threshold but below the share threshold


def test_unrecognised_building_value_is_flagged(cfg, boundary):
    blds, _, log = _run([way(1, square_lonlat(10, 10, 20, 20), building="schol"),
                         way(2, square_lonlat(60, 10, 20, 20), building="school")], boundary, cfg)
    assert len(blds) == 2
    assert [f.object_id for f in log.findings if f.check == "unrecognised_building_value"] == ["way/1"]


def test_quarantine_gate_fails_loudly_above_threshold():
    assert gate_quarantine(2, 100, 0.02) == pytest.approx(0.02)
    with pytest.raises(QAError):
        gate_quarantine(3, 100, 0.02)
    with pytest.raises(QAError):
        gate_quarantine(0, 0, 0.02)


def test_invariant_gate_fails_on_any_failure():
    gate_invariants({"closed_shell": [], "positive_volume": []})
    with pytest.raises(QAError, match="closed_shell"):
        gate_invariants({"closed_shell": ["osm-way-1"], "positive_volume": []})
