"""Render README.md and docs/sources.md from templates plus the committed results and source manifest.

No result number is typed into README.md by hand: every one is a {{ placeholder }} in docs/README.template.md,
filled from the committed files that context() reads (outputs/results.json is r.*).
tests/test_readme.py re-renders both files and fails if they differ from what is committed.

Run:  python -m lod1.readme
"""

import csv
import json
import re

from . import ROOT

TEMPLATE = ROOT / "docs" / "README.template.md"
README = ROOT / "README.md"
SOURCES_MD = ROOT / "docs" / "sources.md"
PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z0-9_.:\-]+?)\s*(?:\|\s*([^}]*?)\s*)?\}\}")


def _csv(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def context() -> dict:
    out = ROOT / "outputs"
    results = json.loads((out / "results.json").read_text(encoding="utf-8"))
    changes = json.loads((out / "changes.json").read_text(encoding="utf-8"))
    manifest = json.loads((ROOT / "data" / "sources.json").read_text(encoding="utf-8"))
    mutation = out / "mutation_report.json"
    return {"r": results, "c": changes, "s": {s["key"]: s for s in manifest["sources"]},
            "d": {d["file"]: d for d in manifest.get("derived", [])},
            "h": _csv(out / "height_estimate_check.csv"), "u": _csv(out / "hdb_join_unmatched.csv"),
            "m": json.loads(mutation.read_text(encoding="utf-8")) if mutation.exists() else {},
            "pg": json.loads((out / "postgis" / "load_report.json").read_text(encoding="utf-8")),
            "pq": {q["id"]: q for q in json.loads(
                (out / "postgis" / "query_report.json").read_text(encoding="utf-8"))["queries"]},
            "bim": json.loads((out / "bim" / "ifc_to_cityjson_report.json").read_text(encoding="utf-8")),
            "lin": json.loads((out / "metadata" / "lineage.json").read_text(encoding="utf-8")),
            "md": json.loads((out / "metadata" / "bishan_lod1.metadata.json").read_text(encoding="utf-8"))}


def _md_table(rows, cols):
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for r in rows:
        lines.append("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |")
    return "\n".join(lines)


def lookup(ctx, path: str):
    cur = ctx
    for part in path.split("."):
        if isinstance(cur, list):
            cur = cur[int(part)]
        else:
            cur = cur[part]
    return cur


def render(template: str, ctx: dict) -> str:
    def sub(m):
        value = lookup(ctx, m.group(1))
        spec = m.group(2) or ""
        if not spec:
            return str(value)
        if spec == "date":
            return str(value)[:10]
        if spec == "len":
            return str(len(value))
        if spec == "title":
            return str(value).title()
        if spec == "pct":
            return f"{value * 100:g}%"
        if spec == "validity":
            return "valid" if value else "INVALID"
        if spec == "codes":
            return ", ".join(f"`{v}`" for v in value)
        if spec.startswith("table:"):
            return _md_table(value, spec[len("table:"):].split(","))
        if spec.startswith("kv:"):
            k, v = spec[len("kv:"):].split(",")
            return _md_table([{k: a, v: b} for a, b in value.items()], [k, v])
        if spec:
            return format(value, spec)
        return str(value)

    return PLACEHOLDER.sub(sub, template)


def render_sources(ctx) -> str:
    lines = [
        "# Sources",
        "",
        "Generated from `data/sources.json` by `python -m lod1.readme`; retrieval times are UTC.",
        "Raw files are not committed (see `.gitignore`); `data/sources.json` records the SHA-256 of what this repository",
        "was built from. `python -m lod1.fetch` downloads the data as published on that day, which can differ.",
        "",
    ]
    for key, s in sorted(ctx["s"].items()):
        heading = s["title"] + (f", {key.split('_', 1)[1]} snapshot" if key.startswith("osm_") else "")
        lines += [f"## {heading}", ""]
        lines.append(f"- Publisher: {s['publisher']}")
        if s.get("dataset_id"):
            lines.append(f"- Dataset id: `{s['dataset_id']}` (last updated by the publisher: "
                         f"{s.get('dataset_last_updated', 'n/a')})")
        lines.append(f"- URL: <{s['url']}>")
        if s.get("snapshot_date"):
            lines.append(f"- OSM snapshot: {s['snapshot_date']}")
        lines.append(f"- Retrieved: {s['retrieved_utc']}")
        lines.append(f"- Raw file: `{s['file']}` ({s['bytes']:,} bytes, SHA-256 `{s['sha256']}`)")
        lines.append(f"- Licence: [{s['licence']}]({s['licence_url']}). {s.get('licence_note', '')}".rstrip())
        if s.get("query"):
            lines += ["- Overpass query:", "", "```", s["query"].rstrip(), "```"]
        derived = [d for d in ctx["d"].values() if d["from"] == key]
        for d in derived:
            lines.append(f"- Committed derivative: `{d['file']}` ({d['bytes']:,} bytes, SHA-256 `{d['sha256']}`)")
        lines.append("")
    lines += [
        "## CityJSON schema",
        "",
        f"- `schemas/cityjson-2.0.2/cityjson.min.schema.json`, from <{ctx['r']['schema_validation']['schema_source']}>"
        " (tag 2.0.2 of github.com/cityjson/specs, CC0-1.0).",
        "",
    ]
    bim = ctx["bim"]["source"]
    lines += [
        "## Fictional building for the BIM to GIS test (IFC4)",
        "",
        f"- `{bim['path']}` of <{bim['repository']}> at commit `{bim['commit']}` (the author's own repository, "
        f"{bim['licence']}, {bim['copyright']}).",
        f"- Fetched by `python -m lod1.ifc2cityjson fetch` into `{bim['local_file']}` (git-ignored), SHA-256 "
        f"`{bim['sha256']}`. Not committed; only the converted CityJSON is.",
        "",
        "## Reference documents",
        "",
        "- CityJSON 2.0.1 specification, <https://www.cityjson.org/specs/2.0.1/>: section *Building* (a "
        "`BuildingConstructiveElement` or `BuildingStorey` must have a `parents` member, and its parent can be a "
        "`Building`, `BuildingPart` or `BuildingRoom`) and section *Geometry templates* (`templates`, "
        "`vertices-templates`, one reference vertex, a 4x4 `transformationMatrix` in row order).",
        "- <https://www.cityjson.org/dev/geom-templates/>: the formula for world coordinates is only an image there. The "
        "converter puts the translation in the reference point and only rotation in the matrix, so the two common "
        "readings (with or without the matrix translation) give the same coordinates.",
        "- Station building for query q2: Overpass API, 2026-11-09, `nwr[railway=station]` in the area's bounding box; "
        "result recorded in the header of `sql/queries/q2_buildings_near_station.sql`.",
        "- ISO 19115-1:2014 (metadata), ISO 19157-1 (data quality) and W3C PROV-DM: element names only, as used in "
        "`outputs/metadata/`. The ISO texts themselves were not consulted (they are not freely available).",
        "",
    ]
    return "\n".join(lines)


def main():
    ctx = context()
    README.write_text(render(TEMPLATE.read_text(encoding="utf-8"), ctx), encoding="utf-8", newline="\n")
    SOURCES_MD.write_text(render_sources(ctx), encoding="utf-8", newline="\n")
    print("wrote", README.relative_to(ROOT), "and", SOURCES_MD.relative_to(ROOT))


if __name__ == "__main__":
    main()
