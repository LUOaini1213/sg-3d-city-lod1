"""Render README.md and docs/sources.md from templates plus the committed results and source manifest.

No result number is typed into README.md by hand: every one is a {{ placeholder }} in docs/README.template.md,
filled from outputs/results.json (r.*), outputs/changes.json (c.*) or data/sources.json (s.<key>.*).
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
            "m": json.loads(mutation.read_text(encoding="utf-8")) if mutation.exists() else {}}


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
        "Raw files are not committed (see `.gitignore`); `python -m lod1.fetch` downloads them again and",
        "`data/sources.json` pins the SHA-256 of what this repository was built from.",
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
    return "\n".join(lines)


def main():
    ctx = context()
    README.write_text(render(TEMPLATE.read_text(encoding="utf-8"), ctx), encoding="utf-8", newline="\n")
    SOURCES_MD.write_text(render_sources(ctx), encoding="utf-8", newline="\n")
    print("wrote", README.relative_to(ROOT), "and", SOURCES_MD.relative_to(ROOT))


if __name__ == "__main__":
    main()
