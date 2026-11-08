"""WGS84 <-> SVY21 (EPSG:3414) with pyproj. Lon/lat order everywhere (always_xy=True)."""

import numpy as np
import shapely
from pyproj import Transformer

WGS84 = "EPSG:4326"
SVY21 = "EPSG:3414"
SVY21_URI = "https://www.opengis.net/def/crs/EPSG/0/3414"

_FWD = Transformer.from_crs(WGS84, SVY21, always_xy=True)
_INV = Transformer.from_crs(SVY21, WGS84, always_xy=True)


def _apply(transformer, geom):
    def f(xy):
        x, y = transformer.transform(xy[:, 0], xy[:, 1])
        return np.column_stack([x, y])

    return shapely.transform(geom, f)


def to_svy21(geom):
    return _apply(_FWD, geom)


def to_wgs84(geom):
    return _apply(_INV, geom)


def lonlat_to_svy21(lon, lat):
    return _FWD.transform(lon, lat)


def roundtrip_error_m(geom_svy21) -> float:
    """Largest horizontal error (m) after SVY21 -> WGS84 -> SVY21 over every vertex of a geometry."""
    a = shapely.get_coordinates(geom_svy21)
    b = shapely.get_coordinates(to_svy21(to_wgs84(geom_svy21)))
    if len(a) == 0:
        return 0.0
    return float(np.max(np.hypot(a[:, 0] - b[:, 0], a[:, 1] - b[:, 1])))
