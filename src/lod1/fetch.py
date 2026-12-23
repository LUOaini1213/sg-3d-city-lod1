"""Download every external input into data/raw/ and record its provenance in data/sources.json.

This is the only online step. Everything downstream (`python -m lod1.prepare`, `python -m lod1.pipeline`) runs
offline. data/raw/ is git-ignored; the SHA-256 of every raw file is recorded in data/sources.json. A new fetch gets
the data as published on that day and replaces those records.

Run:  python -m lod1.fetch                 # all inputs
      python -m lod1.fetch --only osm_current
"""

import argparse
import datetime as dt
import hashlib
import json
import time

import requests
from shapely.geometry import shape

from . import ROOT
from .config import load

RAW = ROOT / "data" / "raw"
MANIFEST = ROOT / "data" / "sources.json"
UA = {"User-Agent": "sg-3d-city-lod1/0.1 (personal open-data project; https://github.com/LUOaini1213)"}
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
DATAGOV_POLL = "https://api-open.data.gov.sg/v1/public/api/datasets/{}/poll-download"
DATAGOV_META = "https://api-production.data.gov.sg/v2/public/api/datasets/{}/metadata"
DATAGOV_PAGE = "https://data.gov.sg/datasets/{}/view"
SODL = {"licence": "Singapore Open Data Licence v1.0", "licence_url": "https://data.gov.sg/open-data-licence"}
ODBL = {"licence": "Open Database License (ODbL) v1.0", "licence_url": "https://opendatacommons.org/licenses/odbl/1-0/"}

DATAGOV = {
    "planning_area_boundary": {
        "file": "mp2019_planning_area.geojson",
        "dataset_id": "d_4765db0e87b9c86336792efe8a1f7a66",
        "title": "Master Plan 2019 Planning Area Boundary (No Sea)",
        "publisher": "Urban Redevelopment Authority",
    },
    "hdb_property": {
        "file": "hdb_property_information.csv",
        "dataset_id": "d_17f5382f26140b1fdae0ba2ef6239d2f",
        "title": "HDB Property Information",
        "publisher": "Housing & Development Board",
    },
    "hdb_existing_building": {
        "file": "hdb_existing_building.geojson",
        "dataset_id": "d_16b157c52ed637edd6ba1232e026258d",
        "title": "HDB Existing Building",
        "publisher": "Housing & Development Board",
    },
    # Used by the PostGIS layer only (buildings per subzone); the LOD1 pipeline does not read it.
    "planning_subzone_boundary": {
        "file": "mp2019_subzone.geojson",
        "dataset_id": "d_8594ae9ff96d0c708bc2af633048edfb",
        "title": "Master Plan 2019 Subzone Boundary (No Sea)",
        "publisher": "Urban Redevelopment Authority",
    },
}


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _request(method, url, **kw):
    for attempt in range(5):
        try:
            r = requests.request(method, url, headers=UA, timeout=600, **kw)
            if r.status_code in (429, 502, 503, 504):
                time.sleep(20 * (attempt + 1))
                continue
            r.raise_for_status()
            return r
        except requests.RequestException:
            if attempt == 4:
                raise
            time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"giving up on {url}")


def overpass_query(bbox, date: str | None = None) -> str:
    """Overpass QL for every building way and building multipolygon relation in a (south, west, north, east) bbox.

    With `date`, the query runs against Overpass attic data, i.e. OSM as it was at that instant.
    """
    s, w, n, e = bbox
    head = f'[out:json][timeout:300][bbox:{s:.6f},{w:.6f},{n:.6f},{e:.6f}]'
    if date:
        head += f'[date:"{date}"]'
    return head + ';\n(\n  way["building"];\n  relation["building"]["type"="multipolygon"];\n);\nout meta geom;\n'


def area_bbox(boundary_path, planning_area: str, pad_deg: float = 0.002):
    gj = json.loads(boundary_path.read_text(encoding="utf-8"))
    from .prepare import planning_area_name  # local import: prepare depends on nothing online

    geoms = [shape(f["geometry"]) for f in gj["features"] if planning_area_name(f) == planning_area]
    if len(geoms) != 1:
        raise SystemExit(f"expected one boundary for {planning_area}, found {len(geoms)}")
    w, s, e, n = geoms[0].bounds
    return (s - pad_deg, w - pad_deg, n + pad_deg, e + pad_deg)


def fetch_datagov(key: str) -> dict:
    spec = DATAGOV[key]
    meta = _request("GET", DATAGOV_META.format(spec["dataset_id"])).json()["data"]
    poll = _request("GET", DATAGOV_POLL.format(spec["dataset_id"])).json()
    retrieved = now_utc()
    body = _request("GET", poll["data"]["url"]).content
    out = RAW / spec["file"]
    out.write_bytes(body)
    return {
        "key": key,
        "file": f"data/raw/{spec['file']}",
        "title": spec["title"],
        "publisher": spec["publisher"],
        "dataset_id": spec["dataset_id"],
        "url": DATAGOV_PAGE.format(spec["dataset_id"]),
        "dataset_last_updated": meta.get("lastUpdatedAt"),
        "retrieved_utc": retrieved,
        "bytes": len(body),
        "sha256": sha256_file(out),
        **SODL,
        "licence_note": "The data.gov.sg metadata API returns no per-dataset licence field; data.gov.sg datasets are "
                        "published under the Singapore Open Data Licence v1.0.",
    }


def fetch_osm(key: str, bbox, date: str | None) -> dict:
    query = overpass_query(bbox, date)
    retrieved = now_utc()
    body = _request("POST", OVERPASS_URL, data={"data": query}).content
    doc = json.loads(body)
    if "remark" in doc and "error" in doc["remark"].lower():
        raise SystemExit(f"Overpass error: {doc['remark']}")
    fname = f"osm_buildings_{key.split('_', 1)[1]}.json"
    out = RAW / fname
    out.write_bytes(body)
    return {
        "key": key,
        "file": f"data/raw/{fname}",
        "title": "OpenStreetMap building footprints (Overpass API)",
        "publisher": "OpenStreetMap contributors",
        "url": OVERPASS_URL,
        "query": query,
        "snapshot_date": date or doc["osm3s"]["timestamp_osm_base"],
        "osm_base": doc["osm3s"]["timestamp_osm_base"],
        "retrieved_utc": retrieved,
        "bytes": len(body),
        "sha256": sha256_file(out),
        "elements": len(doc["elements"]),
        **ODBL,
        "licence_note": "(c) OpenStreetMap contributors. Any database derived from it (including this repository's "
                        "CityJSON and GLB) is shared under the ODbL.",
    }


def update_manifest(entries):
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {"sources": []}
    by_key = {e["key"]: e for e in manifest["sources"]}
    for e in entries:
        by_key[e["key"]] = e
    manifest["sources"] = [by_key[k] for k in sorted(by_key)]
    MANIFEST.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    keys = list(DATAGOV) + ["osm_current", "osm_previous"]
    ap.add_argument("--only", nargs="*", choices=keys, default=keys)
    args = ap.parse_args(argv)
    cfg = load()
    RAW.mkdir(parents=True, exist_ok=True)
    entries = []
    for key in DATAGOV:
        if key in args.only:
            print("fetching", key)
            entries.append(fetch_datagov(key))
            update_manifest(entries[-1:])
    boundary = RAW / DATAGOV["planning_area_boundary"]["file"]
    bbox = area_bbox(boundary, cfg["area"]["planning_area"])
    if "osm_current" in args.only:
        print("fetching osm_current", bbox)
        update_manifest([fetch_osm("osm_current", bbox, None)])
    if "osm_previous" in args.only:
        time.sleep(30)  # be polite to the public Overpass instance
        print("fetching osm_previous", cfg["snapshots"]["previous_date"])
        update_manifest([fetch_osm("osm_previous", bbox, cfg["snapshots"]["previous_date"])])


if __name__ == "__main__":
    main()
