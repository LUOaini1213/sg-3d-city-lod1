"""Metadata, lineage, licences and the data dictionary of the published dataset.

Writes (python -m lod1.governance):
  outputs/metadata/lineage.json            source -> process step -> output, every committed file with its SHA-256,
                                           and the licence each output inherits from its upstream data
  outputs/metadata/bishan_lod1.metadata.json  ISO 19115-1:2014 core metadata elements, as JSON (not ISO 19139 XML)
  docs/data_dictionary.md                  rendered from config/data_dictionary.toml
Everything is derived from committed files (results, source manifest, config), so a test can regenerate it and fail
when it is stale.
"""

import json
import tomllib

from . import ROOT
from .config import load as load_config
from .fetch import sha256_file

META = ROOT / "outputs" / "metadata"
DICTIONARY = ROOT / "config" / "data_dictionary.toml"
DICTIONARY_MD = ROOT / "docs" / "data_dictionary.md"
REPO_URL = "https://github.com/LUOaini1213/sg-3d-city-lod1"

LICENCES = {
    "ODbL-1.0": "https://opendatacommons.org/licenses/odbl/1-0/",
    "SODL-1.0": "https://data.gov.sg/open-data-licence",
    "MIT": "https://opensource.org/license/mit",
}


def licence_id(name: str) -> str:
    if "ODbL" in name or "Open Database" in name:
        return "ODbL-1.0"
    if "Singapore Open Data" in name:
        return "SODL-1.0"
    if name.strip() == "MIT":
        return "MIT"
    raise ValueError(f"unknown licence {name!r}")


def governing_licence(upstream: set) -> str:
    """Licence of a derived database: ODbL is share-alike, so any OSM-derived output is ODbL (with the other
    sources' attribution kept); without OSM, a single upstream licence carries over."""
    if not upstream:
        raise ValueError("an output without upstream data")
    if "ODbL-1.0" in upstream:
        return "ODbL-1.0"
    if len(upstream) == 1:
        return next(iter(upstream))
    raise ValueError(f"no rule for combining {sorted(upstream)}")


def _file(path):
    p = ROOT / path
    return {"path": path, "sha256": sha256_file(p), "bytes": p.stat().st_size}


def lineage() -> dict:
    manifest = json.loads((ROOT / "data" / "sources.json").read_text(encoding="utf-8"))
    bim = tomllib.loads((ROOT / "config" / "facade_bim.toml").read_text(encoding="utf-8"))["source"]
    sources = [{"id": s["key"], "url": s["url"], "retrieved_utc": s["retrieved_utc"], "raw_file": s["file"],
                "sha256": s["sha256"], "licence": licence_id(s["licence"]), "publisher": s["publisher"]}
               for s in manifest["sources"]]
    sources.append({"id": "facade_bim_ifc", "url": f"{bim['repository']}/blob/{bim['commit']}/{bim['path']}",
                    "retrieved_utc": None, "raw_file": bim["local_file"], "sha256": bim["sha256"],
                    "licence": licence_id(bim["licence"]), "publisher": bim["copyright"]})
    derived = [d["file"] for d in manifest["derived"]]
    pipeline_out = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "outputs").glob("*")
                          if p.is_file() and p.name != "mutation_report.json")
    # One prepare step per derived file, so each inherits only the licence of the raw file it was cut from.
    steps = [
        {"id": f"prepare:{d['file'].rsplit('/', 1)[1]}", "process": "python -m lod1.prepare",
         "description": f"cut {d['from']} to the area", "inputs": [d["from"]], "outputs": [d["file"]]}
        for d in manifest["derived"]
    ] + [
        {"id": "pipeline", "process": "python -m lod1.pipeline",
         "description": "QA, HDB join, heights, LOD1 extrusion, validation, change detection",
         "inputs": [d for d in derived if not d.endswith("_subzones.geojson")] + ["config/bishan.toml"],
         "outputs": pipeline_out},
        {"id": "postgis", "process": "python -m lod1.db report",
         "description": "load into PostGIS twice, in-database checks, EXPLAIN ANALYZE of the documented queries",
         "inputs": ["outputs/bishan_lod1.city.json", "outputs/changes.json", "outputs/qa_report.json",
                    "outputs/hdb_join_unmatched.csv", "outputs/results.json", "data/derived/hdb_property_bishan.csv",
                    "data/derived/bishan_subzones.geojson", "sql/schema.sql", "config/data_dictionary.toml"],
         "outputs": ["outputs/postgis/load_report.json", "outputs/postgis/query_report.json"]},
        {"id": "ifc_to_cityjson", "process": "python -m lod1.ifc2cityjson",
         "description": "IFC4 of a fictional building -> CityJSON 2.0 with geometry templates",
         "inputs": ["facade_bim_ifc", "config/facade_bim.toml"],
         "outputs": ["outputs/bim/facade_bim.city.json", "outputs/bim/ifc_to_cityjson_report.json"]},
    ]
    src_by_id = {s["id"]: s for s in sources}
    upstream = {s["id"]: {s["licence"]} for s in sources}
    files = {}
    for step in steps:
        lic = set()
        for i in step["inputs"]:
            if i in src_by_id or i in upstream:
                lic |= upstream[i]
        for o in step["outputs"]:
            upstream[o] = set(lic)
        for path in step["inputs"] + step["outputs"]:
            if path not in src_by_id and path not in files:
                files[path] = _file(path)
    outputs = {}
    for step in steps:
        for o in step["outputs"]:
            outputs[o] = {**files[o], "step": step["id"], "upstream_licences": sorted(upstream[o]),
                          "licence": governing_licence(upstream[o])}
    return {"standard": "ISO 19115-1:2014 lineage (LI_Lineage: LI_Source, LI_ProcessStep), "
                        "edges named after W3C PROV-DM (used / wasGeneratedBy)",
            "sources": sources, "steps": steps,
            "code_and_config": {p: files[p] for p in files if p.startswith(("config/", "sql/"))},
            "outputs": outputs, "licences": LICENCES}


def metadata(lin) -> dict:
    cfg = load_config()
    r = json.loads((ROOT / "outputs" / "results.json").read_text(encoding="utf-8"))
    gj = json.loads((ROOT / "outputs" / "bishan_footprints_wgs84.geojson").read_text(encoding="utf-8"))
    xs, ys = [], []

    def walk(c):
        if isinstance(c[0], (int, float)):
            xs.append(c[0])
            ys.append(c[1])
        else:
            for x in c:
                walk(x)

    for f in gj["features"]:
        walk(f["geometry"]["coordinates"])
    model = "outputs/" + r["outputs"]["cityjson"]["file"]
    sv = r["schema_validation"]
    return {
        "metadataStandardName": "ISO 19115-1:2014 (core metadata elements, JSON encoding of this repository)",
        "metadataIdentifier": f"sg-3d-city-lod1-{cfg['area']['slug']}-{r['snapshots']['current'][:10]}",
        "metadataDate": r["snapshots"]["current"][:10],
        "metadataLanguage": "eng",
        "metadataContact": {"role": "author", "organisationName": None, "onlineResource": REPO_URL,
                            "note": "personal project on public data; not produced for or endorsed by any agency"},
        "identificationInfo": {
            "citation": {"title": f"LOD1 buildings of {cfg['area']['planning_area'].title()} planning area (open data)",
                         "dates": [{"dateType": "creation", "date": r["snapshots"]["current"][:10]}]},
            "abstract": "Building footprints from OpenStreetMap extruded to LOD1 solids with heights from OSM tags "
                        "and HDB storey counts, with per-building height source and QA flags.",
            "topicCategory": ["structure", "planningCadastre"],
            "spatialRepresentationType": "vector",
            "spatialResolution": {"distance_m": cfg["qa"]["cityjson_scale_m"], "levelOfDetail": "CityJSON LOD1"},
            "extent": {"geographicBoundingBox": {"westBoundLongitude": round(min(xs), 6),
                                                 "eastBoundLongitude": round(max(xs), 6),
                                                 "southBoundLatitude": round(min(ys), 6),
                                                 "northBoundLatitude": round(max(ys), 6)},
                       "temporalExtent": {"begin": r["snapshots"]["previous"], "end": r["snapshots"]["current"]},
                       "verticalExtent": "heights above a flat ground plane; no vertical datum"},
            "resourceConstraints": {"licence": lin["outputs"][model]["licence"],
                                    "upstream": lin["outputs"][model]["upstream_licences"],
                                    "attribution": "(c) OpenStreetMap contributors; contains information from HDB "
                                                   "and URA datasets accessed from data.gov.sg under the Singapore "
                                                   "Open Data Licence version 1.0"},
        },
        "referenceSystemInfo": {"code": "EPSG:3414", "name": "SVY21 / Singapore TM"},
        "distributionInfo": {"formats": ["CityJSON 2.0", "glTF 2.0 (GLB)", "GeoJSON", "PostgreSQL/PostGIS (sql/)"],
                             "onlineResource": REPO_URL},
        "resourceLineage": {"statement": "See outputs/metadata/lineage.json: every source with URL and SHA-256, "
                                         "every process step, every output with SHA-256.",
                            "processSteps": [s["id"] for s in lin["steps"]]},
        "dataQualityInfo": {
            "standard": "element names after ISO 19157-1",
            "completenessCommission": {"quarantined": r["qa"]["hard_quarantined"]},
            "completenessOmission": {"hdb_blocks_not_joined": r["join"]["unmatched"]},
            "logicalConsistency": {"cityjson_schema_valid": sv["schema_valid"], "cjval": sv.get("cjval"),
                                   "invariant_failures": r["output_invariants"]["failures"]},
            "thematicAccuracy": {"default_height_pct": r["height_source"]["default"]["pct"]},
            "positionalAccuracy": "not assessed (no surveyed reference data)",
        },
    }


def dictionary_md() -> str:
    d = tomllib.loads(DICTIONARY.read_text(encoding="utf-8"))
    lines = ["# Data dictionary", "", "Generated from `config/data_dictionary.toml` by `python -m lod1.governance`.",
             "", "| attribute | columns | type | unit | required | allowed | source | description |",
             "|---|---|---|---|---|---|---|---|"]
    for e in d["entry"]:
        allowed = ", ".join(e["allowed"]) if "allowed" in e else e.get("pattern", "")
        if "min" in e or "max" in e:
            allowed = f"{e.get('min', '')} .. {e.get('max', '')}"
        lines.append("| " + " | ".join([
            f"`{e['attribute']}`" if "attribute" in e else "", "<br>".join(f"`{c}`" for c in e.get("columns", [])),
            e["type"], e.get("unit", ""), "yes" if e["required"] else "no", allowed.replace("|", "\\|"),
            e["source"], e["description"]]) + " |")
    return "\n".join(lines) + "\n"


def validate_attributes(doc, entries) -> list:
    """Problems of the Building attributes of a CityJSON model against the dictionary (empty list = conforms)."""
    spec = {e["attribute"]: e for e in entries if "attribute" in e}
    types = {"string": str, "integer": int, "number": (int, float), "string[]": list}
    import re

    problems = []
    for coid, co in doc["CityObjects"].items():
        if co["type"] != "Building":
            continue
        a = co.get("attributes", {})
        for name, e in spec.items():
            if e["required"] and name not in a:
                problems.append(f"{coid}: missing {name}")
        for name, v in a.items():
            e = spec.get(name)
            if e is None:
                problems.append(f"{coid}: undocumented attribute {name}")
                continue
            if isinstance(v, bool) or not isinstance(v, types[e["type"]]):
                problems.append(f"{coid}: {name} has type {type(v).__name__}, expected {e['type']}")
                continue
            vals = v if isinstance(v, list) else [v]
            for x in vals:
                if "allowed" in e and x not in e["allowed"]:
                    problems.append(f"{coid}: {name}={x!r} not allowed")
                if "min" in e and x < e["min"] or "max" in e and x > e["max"]:
                    problems.append(f"{coid}: {name}={x!r} out of range")
                if "pattern" in e and not re.fullmatch(e["pattern"], str(x)):
                    problems.append(f"{coid}: {name}={x!r} does not match {e['pattern']}")
    return problems


def write():
    META.mkdir(parents=True, exist_ok=True)
    lin = lineage()
    (META / "lineage.json").write_text(json.dumps(lin, indent=1, ensure_ascii=False) + "\n", encoding="utf-8",
                                       newline="\n")
    (META / "bishan_lod1.metadata.json").write_text(json.dumps(metadata(lin), indent=1, ensure_ascii=False) + "\n",
                                                    encoding="utf-8", newline="\n")
    DICTIONARY_MD.write_text(dictionary_md(), encoding="utf-8", newline="\n")
    print("wrote outputs/metadata/lineage.json, outputs/metadata/bishan_lod1.metadata.json, docs/data_dictionary.md")


if __name__ == "__main__":
    write()
