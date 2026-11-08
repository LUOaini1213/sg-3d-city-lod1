"""README figure: every building in the model, coloured by where its height came from.

Run after the pipeline:  python -m lod1.figures
Not part of the reproducibility check (PNG bytes depend on the matplotlib build).
"""

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.collections import PolyCollection  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from shapely.geometry import shape  # noqa: E402

from . import ROOT  # noqa: E402
from .config import load  # noqa: E402
from .crs import to_svy21  # noqa: E402

# Validated categorical slots 1-3 (all-pairs CVD separation passes); "default" is neutral grey: no information.
COLOURS = {"osm_height": "#2a78d6", "hdb_levels": "#eb6834", "osm_levels": "#1baf7a", "default": "#c9c8c3"}
LABELS = {"osm_height": "OSM height tag", "hdb_levels": "HDB storeys x storey height",
          "osm_levels": "OSM building:levels x storey height", "default": "default height (flagged)"}


def main():
    cfg = load()
    slug = cfg["area"]["slug"]
    out = ROOT / "outputs"
    results = json.loads((out / "results.json").read_text(encoding="utf-8"))
    gj = json.loads((out / f"{slug}_footprints_wgs84.geojson").read_text(encoding="utf-8"))
    boundary = json.loads((ROOT / "data" / "derived" / f"{slug}_boundary.geojson").read_text(encoding="utf-8"))
    polys = {k: [] for k in COLOURS}
    for f in gj["features"]:
        g = to_svy21(shape(f["geometry"]))
        for p in ([g] if g.geom_type == "Polygon" else list(g.geoms)):
            polys[f["properties"]["height_source"]].append(list(p.exterior.coords))
    fig, ax = plt.subplots(figsize=(9, 6.2), dpi=150)
    fig.patch.set_facecolor("#fcfcfb")
    ax.set_facecolor("#fcfcfb")
    for k in ("default", "osm_levels", "hdb_levels", "osm_height"):  # draw informative classes on top
        ax.add_collection(PolyCollection(polys[k], facecolors=COLOURS[k], edgecolors="#fcfcfb", linewidths=0.2))
    b = to_svy21(shape(boundary["features"][0]["geometry"]))
    for ring in [b] if b.geom_type == "Polygon" else list(b.geoms):
        x, y = ring.exterior.xy
        ax.plot(x, y, color="#52514e", linewidth=0.8)
    ax.set_aspect("equal")
    ax.autoscale_view()
    ax.set_axis_off()
    hs = results["height_source"]
    handles = [Patch(facecolor=COLOURS[k], edgecolor="none",
                     label=f"{LABELS[k]}: {hs[k]['count']:,} buildings ({hs[k]['pct']}%)") for k in COLOURS]
    ax.legend(handles=handles, loc="lower left", frameon=False, fontsize=8, labelcolor="#0b0b0b")
    ax.set_title(f"Height source per building, {cfg['area']['planning_area'].title()} planning area "
                 f"(OSM snapshot {results['snapshots']['current'][:10]})", fontsize=10, color="#0b0b0b",
                 loc="left")
    fig.text(0.01, 0.01, "Footprints (c) OpenStreetMap contributors (ODbL); boundary: URA MP2019 (SODL); "
             "levels: HDB Property Information (SODL). Coordinates SVY21 (EPSG:3414).",
             fontsize=6, color="#52514e")
    (out / "figures").mkdir(exist_ok=True)
    path = out / "figures" / "height_source_map.png"
    fig.savefig(path, facecolor=fig.get_facecolor(), bbox_inches="tight", metadata={"Software": None})
    print("wrote", path.relative_to(ROOT))


if __name__ == "__main__":
    main()
