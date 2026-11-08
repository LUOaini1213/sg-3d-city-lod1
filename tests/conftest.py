import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from lod1.config import load  # noqa: E402

# A small synthetic area near Bishan: a 0.01 x 0.01 degree square (about 1.1 km x 1.1 km).
LON0, LAT0 = 103.840, 1.350
DEG_PER_M = 1 / 111_320.0


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Tests must run offline: any attempt to open a network connection fails the test."""
    import socket

    def guard(*args, **kwargs):
        raise RuntimeError("network access attempted during tests")

    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket, "create_connection", guard)


@pytest.fixture
def cfg():
    return copy.deepcopy(load())


def square_lonlat(x_m, y_m, w_m, h_m, cw=False):
    """A rectangle offset (x_m, y_m) metres from (LON0, LAT0), as a closed lon/lat ring."""
    x0 = LON0 + x_m * DEG_PER_M
    y0 = LAT0 + y_m * DEG_PER_M
    x1 = x0 + w_m * DEG_PER_M
    y1 = y0 + h_m * DEG_PER_M
    ring = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]
    return ring[::-1] if cw else ring


def way(osm_id, ring, **tags):
    tags.setdefault("building", "yes")
    return {"type": "way", "id": osm_id, "version": 1, "timestamp": "2026-01-01T00:00:00Z", "tags": tags,
            "geometry": ring}


@pytest.fixture
def boundary():
    from shapely.geometry import box

    return box(LON0 - 0.001, LAT0 - 0.001, LON0 + 0.01, LAT0 + 0.01)
