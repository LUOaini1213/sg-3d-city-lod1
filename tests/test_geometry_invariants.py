"""Geometry invariants of the LOD1 extrusion, CRS handling and GLB export, on hand-built shapes."""

import numpy as np
import pytest
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.geometry.polygon import orient

from lod1.crs import lonlat_to_svy21, roundtrip_error_m, to_svy21, to_wgs84
from lod1.extrude import (GROUND, ROOF, WALL, VertexPool, extrude_polygon, newell, shell_is_closed, shell_volume,
                          surface_normal)

SCALE = 0.001
L_WITH_HOLE = orient(Polygon(
    [(0, 0), (30, 0), (30, 10), (10, 10), (10, 25), (0, 25)],
    [[(2, 2), (2, 6), (6, 6), (6, 2)]],
), sign=1.0)


def _extrude(poly, h, translate=(0.0, 0.0)):
    pool = VertexPool()
    shell, values = extrude_polygon(poly, h, pool, SCALE, translate)
    return np.asarray(pool.vertices, dtype=float) * SCALE, shell, values, pool


@pytest.mark.parametrize("h", [3.0, 12.5, 117.0])
def test_volume_equals_footprint_area_times_height(h):
    verts, shell, _, _ = _extrude(L_WITH_HOLE, h)
    assert shell_volume(verts, shell) == pytest.approx(L_WITH_HOLE.area * h, rel=1e-9)


def test_volume_is_translation_invariant():
    v1, s1, _, _ = _extrude(L_WITH_HOLE, 9.0)
    far = Polygon([(x + 30000, y + 38000) for x, y in L_WITH_HOLE.exterior.coords],
                  [[(x + 30000, y + 38000) for x, y in L_WITH_HOLE.interiors[0].coords]])
    v2, s2, _, _ = _extrude(far, 9.0, translate=(29000.0, 37000.0))
    assert shell_volume(v2, s2) == pytest.approx(shell_volume(v1, s1), rel=1e-9)


def test_solid_is_closed_and_shares_vertices():
    verts, shell, values, pool = _extrude(L_WITH_HOLE, 10.0)
    assert shell_is_closed(shell)
    n_ring_vertices = 6 + 4
    assert len(pool.vertices) == 2 * n_ring_vertices  # every vertex shared between roof/ground and walls
    assert values.count(GROUND) == 1 and values.count(ROOF) == 1 and values.count(WALL) == n_ring_vertices
    assert len(shell) == 2 + n_ring_vertices


def test_removing_one_wall_opens_the_shell():
    _, shell, _, _ = _extrude(L_WITH_HOLE, 10.0)
    assert not shell_is_closed(shell[:-1])


def test_flipping_one_face_breaks_consistent_orientation():
    _, shell, _, _ = _extrude(L_WITH_HOLE, 10.0)
    bad = [list(s) for s in shell]
    bad[3] = [r[::-1] for r in bad[3]]
    assert not shell_is_closed(bad)


def test_ground_down_roof_up_walls_horizontal_and_outward():
    verts, shell, values, _ = _extrude(L_WITH_HOLE, 10.0)
    for surface, sem in zip(shell, values):
        n = surface_normal(verts, surface)
        if sem == GROUND:
            assert n[2] == pytest.approx(-1.0)
        elif sem == ROOF:
            assert n[2] == pytest.approx(1.0)
        else:
            assert abs(n[2]) < 1e-12
            ring = verts[surface[0]]
            mid = ring[:2, :2].mean(axis=0)  # midpoint of the bottom edge
            probe = Point(mid + 0.05 * n[:2] / np.linalg.norm(n[:2]))
            assert not L_WITH_HOLE.contains(probe), "wall normal points into the building"
            inward = Point(mid - 0.05 * n[:2] / np.linalg.norm(n[:2]))
            assert L_WITH_HOLE.contains(inward)


def test_hole_area_is_subtracted_in_surface_vector_area():
    verts, shell, values, _ = _extrude(L_WITH_HOLE, 10.0)
    roof = shell[values.index(ROOF)]
    from lod1.extrude import surface_vector_area

    assert surface_vector_area(verts, roof)[2] == pytest.approx(L_WITH_HOLE.area)


def test_clockwise_footprint_gives_negative_volume():
    cw = orient(L_WITH_HOLE, sign=-1.0)
    verts, shell, _, _ = _extrude(cw, 10.0)
    assert shell_volume(verts, shell) < 0


def test_newell_unit_square():
    sq = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
    assert newell(sq) == pytest.approx([0, 0, 1])
    assert newell(sq[::-1]) == pytest.approx([0, 0, -1])


def test_svy21_false_origin():
    # EPSG:3414 (Transverse Mercator, k=1): the natural origin 1d22'N 103d50'E maps to the false easting/northing.
    lat = 1 + 22 / 60
    lon = 103 + 50 / 60
    e, n = lonlat_to_svy21(lon, lat)
    assert e == pytest.approx(28001.642, abs=0.001)
    assert n == pytest.approx(38744.572, abs=0.001)


def test_crs_round_trip_is_sub_millimetre_and_scale_is_metric():
    ring = [(103.845, 1.351), (103.846, 1.351), (103.846, 1.352), (103.845, 1.352)]
    g = to_svy21(Polygon(ring))
    assert roundtrip_error_m(g) < 1e-6
    back = to_wgs84(g)
    assert np.max(np.abs(np.asarray(back.exterior.coords) - np.asarray(Polygon(ring).exterior.coords))) < 1e-9
    # 0.001 degree of longitude at 1.35 N is about 111.3 m in a conformal projection near the origin.
    edge = to_svy21(LineString(ring[:2])).length
    assert edge == pytest.approx(111.3, abs=0.3)


def test_parts_sharing_a_pool_stay_separate_closed_solids():
    a = orient(Polygon([(0, 0), (5, 0), (5, 5), (0, 5)]), 1.0)
    b = orient(Polygon([(10, 0), (15, 0), (15, 5), (10, 5)]), 1.0)
    pool = VertexPool()
    solids = [extrude_polygon(p, 6.0, pool, SCALE, (0, 0)) for p in MultiPolygon([a, b]).geoms]
    verts = np.asarray(pool.vertices, dtype=float) * SCALE
    assert len(pool.vertices) == 16
    vol = 0.0
    for shell, _ in solids:
        assert shell_is_closed(shell)
        vol += shell_volume(verts, shell)
    assert vol == pytest.approx(50 * 6.0)


def test_touching_parts_share_vertices_but_each_shell_is_still_closed():
    a = orient(Polygon([(0, 0), (5, 0), (5, 5), (0, 5)]), 1.0)
    b = orient(Polygon([(5, 0), (10, 0), (10, 5), (5, 5)]), 1.0)  # shares an edge with a
    pool = VertexPool()
    solids = [extrude_polygon(p, 3.0, pool, SCALE, (0, 0)) for p in (a, b)]
    assert len(pool.vertices) == 12  # the shared edge's 4 vertices are pooled
    assert all(shell_is_closed(s) for s, _ in solids)
