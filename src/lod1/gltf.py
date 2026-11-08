"""Minimal binary glTF 2.0 (GLB) export of the LOD1 model for quick viewing.

One mesh, one triangle primitive, vertex colours by height_source. Axes: glTF is Y-up, so SVY21 (E, N, up) maps to
(x, y, z) = (E - E0, up, -(N - N0)), a proper rotation, which keeps triangle winding (counter-clockwise = front).
E0/N0 (the model centre) are stored in asset.extras so the model can be placed back in SVY21.
Roofs and grounds are triangulated with GEOS constrained Delaunay triangulation (holes respected).
"""

import json
import struct

import numpy as np
import shapely
from shapely.geometry import Polygon

COLOURS = {  # RGBA bytes per height source, same palette as the README map (#2a78d6, #eb6834, #1baf7a, grey)
    "osm_height": (0x2A, 0x78, 0xD6, 255),
    "hdb_levels": (0xEB, 0x68, 0x34, 255),
    "osm_levels": (0x1B, 0xAF, 0x7A, 255),
    "default": (0x9A, 0x99, 0x94, 255),
}


def _triangles(poly):
    """Constrained Delaunay triangles of a polygon (with holes) as a list of 3-tuples of (x, y), CCW."""
    tris = []
    for t in shapely.constrained_delaunay_triangles(poly).geoms:
        c = list(t.exterior.coords)[:3]
        a = (c[1][0] - c[0][0]) * (c[2][1] - c[0][1]) - (c[2][0] - c[0][0]) * (c[1][1] - c[0][1])
        if a == 0:
            continue
        tris.append(tuple(c) if a > 0 else (c[0], c[2], c[1]))
    return tris


def building_mesh(poly, height, origin):
    """Vertices (n, 3) in glTF axes and triangle indices (m, 3) for one extruded polygon."""
    e0, n0 = origin
    verts, index = [], {}

    def vid(x, y, z):
        key = (x, y, z)
        if key not in index:
            index[key] = len(verts)
            verts.append((x - e0, z, -(y - n0)))
        return index[key]

    tris = []
    for a, b, c in _triangles(poly):
        tris.append((vid(*a, height), vid(*b, height), vid(*c, height)))  # roof, faces up
        tris.append((vid(*a, 0.0), vid(*c, 0.0), vid(*b, 0.0)))  # ground, faces down
    for ring in [poly.exterior, *poly.interiors]:
        pts = list(ring.coords)[:-1]
        for i in range(len(pts)):
            (ax, ay), (bx, by) = pts[i], pts[(i + 1) % len(pts)]
            a0, b0, b1, a1 = vid(ax, ay, 0.0), vid(bx, by, 0.0), vid(bx, by, height), vid(ax, ay, height)
            tris.append((a0, b0, b1))
            tris.append((a0, b1, a1))
    return np.asarray(verts, dtype=np.float32), np.asarray(tris, dtype=np.uint32)


def write_glb(buildings, path, origin):
    pos, col, idx = [], [], []
    offset = 0
    for b in sorted(buildings, key=lambda b: b.id):
        parts = [b.geom] if isinstance(b.geom, Polygon) else list(b.geom.geoms)
        for p in parts:
            v, t = building_mesh(p, b.height["height_m"], origin)
            pos.append(v)
            col.append(np.tile(np.asarray(COLOURS[b.height["height_source"]], dtype=np.uint8), (len(v), 1)))
            idx.append(t + offset)
            offset += len(v)
    pos = np.concatenate(pos)
    col = np.concatenate(col)
    idx = np.concatenate(idx).reshape(-1)
    blobs = [pos.tobytes(), col.tobytes(), idx.tobytes()]
    views, cursor = [], 0
    for blob, target in zip(blobs, (34962, 34962, 34963)):
        views.append({"buffer": 0, "byteOffset": cursor, "byteLength": len(blob), "target": target})
        cursor += len(blob) + (-len(blob)) % 4
    binary = b"".join(blob + b"\x00" * ((-len(blob)) % 4) for blob in blobs)
    gl = {
        "asset": {"version": "2.0", "generator": "sg-3d-city-lod1",
                  "extras": {"origin_svy21_epsg3414": [float(origin[0]), float(origin[1])],
                             "axes": "x=east, y=up, z=-north (metres)"}},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "lod1"}],
        "materials": [{"pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 1], "metallicFactor": 0.0,
                                                "roughnessFactor": 1.0}}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "COLOR_0": 1}, "indices": 2, "material": 0}]}],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": views,
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": len(pos), "type": "VEC3",
             "min": pos.min(axis=0).tolist(), "max": pos.max(axis=0).tolist()},
            {"bufferView": 1, "componentType": 5121, "normalized": True, "count": len(col), "type": "VEC4"},
            {"bufferView": 2, "componentType": 5125, "count": len(idx), "type": "SCALAR"},
        ],
    }
    js = json.dumps(gl, separators=(",", ":")).encode("utf-8")
    js += b" " * ((-len(js)) % 4)
    total = 12 + 8 + len(js) + 8 + len(binary)
    with open(path, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, total))
        f.write(struct.pack("<I4s", len(js), b"JSON"))
        f.write(js)
        f.write(struct.pack("<I4s", len(binary), b"BIN\x00"))
        f.write(binary)
    return {"vertices": int(len(pos)), "triangles": int(len(idx) // 3), "bytes": total}


def read_glb(path):
    """Parse a GLB back into (json dict, positions array, indices array). Used by tests."""
    data = open(path, "rb").read()
    magic, version, total = struct.unpack_from("<4sII", data, 0)
    assert magic == b"glTF" and version == 2 and total == len(data)
    jlen, jtype = struct.unpack_from("<I4s", data, 12)
    assert jtype == b"JSON"
    gl = json.loads(data[20:20 + jlen])
    blen, btype = struct.unpack_from("<I4s", data, 20 + jlen)
    assert btype == b"BIN\x00"
    binary = data[28 + jlen:28 + jlen + blen]
    acc = gl["accessors"]
    views = gl["bufferViews"]

    def arr(i, dtype, width):
        v = views[acc[i]["bufferView"]]
        a = np.frombuffer(binary, dtype=dtype, count=acc[i]["count"] * width, offset=v["byteOffset"])
        return a.reshape(-1, width) if width > 1 else a

    return gl, arr(0, np.float32, 3), arr(2, np.uint32, 1).reshape(-1, 3)
