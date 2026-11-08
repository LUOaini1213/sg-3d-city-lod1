"""LOD1 extrusion of footprints into closed, outward-oriented solids, plus the mesh checks used as invariants.

Coordinates are integers on the CityJSON grid: x_int = round((x - translate_x) / scale). A footprint polygon must
already be oriented (exterior counter-clockwise, holes clockwise, seen from above).

Surface layout of one extruded polygon (semantic index in brackets):
  ground  [0]  exterior reversed (normal points down), holes reversed
  roof    [1]  exterior as is (normal points up), holes as is
  walls   [2]  one quad per footprint edge (a, b): a0, b0, b1, a1  -> normal points out of the footprint
"""

import numpy as np

GROUND, ROOF, WALL = 0, 1, 2
SEMANTIC_SURFACES = [{"type": "GroundSurface"}, {"type": "RoofSurface"}, {"type": "WallSurface"}]


class VertexPool:
    """Shared, de-duplicated integer vertex list (CityJSON 'vertices')."""

    def __init__(self):
        self.index = {}
        self.vertices = []

    def get(self, xyz) -> int:
        i = self.index.get(xyz)
        if i is None:
            i = len(self.vertices)
            self.index[xyz] = i
            self.vertices.append(list(xyz))
        return i


def ring_ints(ring, scale, translate):
    """Shapely ring -> list of (x, y) integers, closing vertex dropped, consecutive duplicates removed."""
    out = []
    for x, y in list(ring.coords)[:-1]:
        p = (int(round((x - translate[0]) / scale)), int(round((y - translate[1]) / scale)))
        if not out or out[-1] != p:
            out.append(p)
    if len(out) > 1 and out[0] == out[-1]:
        out.pop()
    return out


def extrude_polygon(poly, height_m, pool: VertexPool, scale, translate):
    """Return (shell, semantic values) for one polygon. Shell = list of surfaces; surface = list of rings."""
    z0 = 0
    z1 = int(round(height_m / scale))
    rings = [ring_ints(poly.exterior, scale, translate)] + [ring_ints(r, scale, translate) for r in poly.interiors]
    shell, values = [], []
    shell.append([[pool.get((x, y, z0)) for x, y in reversed(r)] for r in rings])
    values.append(GROUND)
    shell.append([[pool.get((x, y, z1)) for x, y in r] for r in rings])
    values.append(ROOF)
    for r in rings:
        n = len(r)
        for i in range(n):
            (ax, ay), (bx, by) = r[i], r[(i + 1) % n]
            shell.append([[pool.get((ax, ay, z0)), pool.get((bx, by, z0)), pool.get((bx, by, z1)),
                           pool.get((ax, ay, z1))]])
            values.append(WALL)
    return shell, values


# ---------------------------------------------------------------------------------------------------------------
# Mesh checks. `vertices` is an (n, 3) float array in metres (already scaled); shells hold vertex indices.


def newell(points) -> np.ndarray:
    """Vector area of a planar ring (length = area, direction = right-hand normal)."""
    p = np.asarray(points, dtype=float)
    q = np.roll(p, -1, axis=0)
    return 0.5 * np.array([
        np.sum((p[:, 1] - q[:, 1]) * (p[:, 2] + q[:, 2])),
        np.sum((p[:, 2] - q[:, 2]) * (p[:, 0] + q[:, 0])),
        np.sum((p[:, 0] - q[:, 0]) * (p[:, 1] + q[:, 1])),
    ])


def surface_vector_area(vertices, surface) -> np.ndarray:
    """Net vector area of a surface with holes (holes are oppositely oriented, so they subtract)."""
    return sum((newell(vertices[r]) for r in surface), np.zeros(3))


def shell_volume(vertices, shell) -> float:
    """Signed volume by the divergence theorem; positive when all normals point outwards."""
    v = 0.0
    for surface in shell:
        a = surface_vector_area(vertices, surface)
        p = vertices[surface[0][0]]
        v += float(np.dot(p, a))
    return v / 3.0


def shell_is_closed(shell) -> bool:
    """2-manifold and consistently oriented: every directed edge occurs once and its reverse occurs once."""
    edges = {}
    for surface in shell:
        for ring in surface:
            n = len(ring)
            for i in range(n):
                e = (ring[i], ring[(i + 1) % n])
                if e[0] == e[1]:
                    return False
                edges[e] = edges.get(e, 0) + 1
    return all(c == 1 and edges.get((b, a)) == 1 for (a, b), c in edges.items())


def surface_normal(vertices, surface) -> np.ndarray:
    a = surface_vector_area(vertices, surface)
    n = np.linalg.norm(a)
    return a / n if n > 0 else a
