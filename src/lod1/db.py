"""PostGIS layer: load the pipeline outputs into a relational model, check them in the database, measure the queries.

The loader is a merge, not a reload: every table is staged with COPY and merged with
INSERT ... ON CONFLICT DO UPDATE ... WHERE <row differs>, then rows that are no longer in the outputs are deleted.
So a second load of the same outputs inserts, updates and deletes nothing, and a load of a new release touches only
the rows that changed. Each load runs in one transaction and appends one row to load_audit.

Run (the connection string comes from LOD1_PG_DSN, e.g. postgresql://postgres@127.0.0.1:5432/lod1):
  python -m lod1.db load   [--schema lod1]         # merge outputs/ into the schema
  python -m lod1.db report [--out outputs/postgis] # scratch schema: load twice, in-database checks, EXPLAIN ANALYZE
"""

import argparse
import csv
import json
import os
import re
import statistics
import sys
import tomllib
from decimal import Decimal
from pathlib import Path

import shapely
from shapely.geometry import MultiPolygon, shape

from . import ROOT
from .cityjson import building_solids
from .config import load as load_config
from .crs import to_svy21
from .extrude import ROOF
from .fetch import sha256_file

SQL_DIR = ROOT / "sql"
OUT = ROOT / "outputs" / "postgis"
DICTIONARY = ROOT / "config" / "data_dictionary.toml"
DSN_ENV = "LOD1_PG_DSN"
LOADER = "lod1.db 1.0"
REPORT_SCHEMA = "lod1_report"

HEIGHT_SOURCES = [
    ("osm_height", 1, "OSM height tag, when above zero and below the configured ceiling"),
    ("hdb_levels", 2, "HDB max_floor_lvl times the configured storey height"),
    ("osm_levels", 3, "OSM building:levels times the configured storey height"),
    ("default", 4, "No height information: the configured default height, flagged"),
]

# Table -> (columns in COPY order, primary key). Parents before children: upserts run in this order, deletes in the
# reverse order, so foreign keys hold at every step.
TABLES = {
    "dataset_release": (["release_id", "planning_area", "osm_snapshot", "previous_snapshot", "hdb_last_updated",
                         "model_file", "model_sha256"], ["release_id"]),
    "height_source": (["code", "priority", "description"], ["code"]),
    "planning_subzone": (["subzone_code", "subzone_name", "planning_area", "geom", "geom_wgs84"], ["subzone_code"]),
    "hdb_block": (["blk_no", "street", "max_floor_lvl", "year_completed", "bldg_contract_town", "total_dwelling_units",
                   "residential", "commercial"], ["blk_no", "street"]),
    "building": (["building_id", "cityobject_id", "osm_type", "osm_id", "osm_version", "osm_building", "height_m",
                  "height_source", "storeys_above_ground", "footprint_area_m2", "addr_housenumber", "addr_street",
                  "name", "osm_building_levels", "osm_height", "year_of_construction", "footprint"], ["building_id"]),
    "building_solid": (["building_id", "part_no", "solid"], ["building_id", "part_no"]),
    "building_hdb_join": (["building_id", "blk_no", "street", "join_method"], ["building_id"]),
    "hdb_block_unmatched": (["blk_no", "street", "reason"], ["blk_no", "street"]),
    "building_qa_flag": (["building_id", "flag"], ["building_id", "flag"]),
    "qa_finding": (["check_code", "severity", "action", "object_id", "detail"], ["check_code", "object_id", "detail"]),
    "change_record": (["from_snapshot", "to_snapshot", "object_id", "change_type"],
                      ["from_snapshot", "to_snapshot", "object_id", "change_type"]),
}


# --------------------------------------------------------------------------------------------------------------------
# Pure part: outputs -> rows. No database needed; tested offline.
# --------------------------------------------------------------------------------------------------------------------

def coord_formatter(transform):
    """Integer CityJSON vertex coordinate -> exact decimal string in metres (no binary floating point on the way)."""
    scale = [Decimal(str(s)) for s in transform["scale"]]
    translate = [Decimal(repr(float(t))) for t in transform["translate"]]

    def fmt(v, axis):
        return format(translate[axis] + scale[axis] * v, "f")

    return fmt


def _ring_text(ring, verts, fmt, dims):
    pts = [verts[i] for i in ring] + [verts[ring[0]]]
    return "(" + ", ".join(" ".join(fmt(p[a], a) for a in range(dims)) for p in pts) + ")"


def footprint_ewkt(doc, coid) -> str:
    """MultiPolygon of the roof surfaces of a Building's solids, in plan: exactly the extruded footprint."""
    fmt = coord_formatter(doc["transform"])
    verts = doc["vertices"]
    polys = []
    for shell, values in building_solids(doc, coid):
        roof = shell[values.index(ROOF)]
        polys.append("(" + ", ".join(_ring_text(r, verts, fmt, 2) for r in roof) + ")")
    return "SRID=3414;MULTIPOLYGON(" + ", ".join(polys) + ")"


def solid_ewkt(doc, shell) -> str:
    """One CityJSON Solid shell -> POLYHEDRALSURFACE Z; surface orientation is kept (outward normals)."""
    fmt = coord_formatter(doc["transform"])
    verts = doc["vertices"]
    faces = ["(" + ", ".join(_ring_text(r, verts, fmt, 3) for r in surface) + ")" for surface in shell]
    return "SRID=3414;POLYHEDRALSURFACE Z (" + ", ".join(faces) + ")"


def _num(v):
    return None if v is None else Decimal(repr(v)) if isinstance(v, float) else v


def building_rows(doc):
    """Rows for building, building_solid, building_hdb_join and building_qa_flag from the CityJSON model."""
    out = {"building": [], "building_solid": [], "building_hdb_join": [], "building_qa_flag": []}
    for coid in sorted(k for k, v in doc["CityObjects"].items() if v["type"] == "Building"):
        a = doc["CityObjects"][coid]["attributes"]
        bid = a["osm_id"]
        osm_type, osm_id = bid.split("/")
        out["building"].append((
            bid, coid, osm_type, int(osm_id), a.get("osm_version"), a["osm_building"], _num(a["height_m"]),
            a["height_source"], _num(a.get("storeysAboveGround")), _num(a["footprint_area_m2"]),
            a.get("osm_addr_housenumber"), a.get("osm_addr_street"), a.get("osm_name"), a.get("osm_building_levels"),
            a.get("osm_height"), a.get("yearOfConstruction"), footprint_ewkt(doc, coid)))
        for part_no, (shell, _) in enumerate(building_solids(doc, coid), start=1):
            out["building_solid"].append((bid, part_no, solid_ewkt(doc, shell)))
        if "hdb_join" in a:
            out["building_hdb_join"].append((bid, a["hdb_blk_no"], a["hdb_street"], a["hdb_join"]))
        for flag in a.get("qa_flags", []):
            out["building_qa_flag"].append((bid, flag))
    return out


def hdb_rows(rows):
    def yn(v):
        if v not in ("Y", "N"):
            raise ValueError(f"expected Y/N, got {v!r}")
        return v == "Y"

    return [(r["blk_no"], r["street"], int(r["max_floor_lvl"]), int(r["year_completed"]) if r["year_completed"] else None,
             r["bldg_contract_town"], int(r["total_dwelling_units"]), yn(r["residential"]), yn(r["commercial"]))
            for r in rows]


def subzone_rows(fc):
    out = []
    for f in fc["features"]:
        g = shape(f["geometry"])
        g = g if isinstance(g, MultiPolygon) else MultiPolygon([g])
        p = f["properties"]
        out.append((p["SUBZONE_C"], p["SUBZONE_N"], p["PLN_AREA_N"],
                    "SRID=3414;" + shapely.to_wkt(to_svy21(g), rounding_precision=-1),
                    "SRID=4326;" + shapely.to_wkt(g, rounding_precision=-1)))
    return out


def change_rows(changes, from_snapshot, to_snapshot):
    return [(from_snapshot, to_snapshot, oid, kind) for kind, ids in sorted(changes["ids"].items()) for oid in ids]


def release_row(cfg, results, sources, model_path):
    hdb = next(s for s in sources["sources"] if s["key"] == "hdb_property")
    snap = results["snapshots"]
    return (f"{cfg['area']['slug']}-{snap['current'][:10]}", cfg["area"]["planning_area"], snap["current"],
            snap["previous"], hdb["dataset_last_updated"], model_path.relative_to(ROOT).as_posix(),
            sha256_file(model_path))


def output_rows(root=ROOT):
    """Every table's rows, from the committed outputs and derived inputs."""
    cfg = load_config()
    slug = cfg["area"]["slug"]
    out_dir = root / "outputs"
    results = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
    model_path = out_dir / results["outputs"]["cityjson"]["file"]
    doc = json.loads(model_path.read_text(encoding="utf-8"))
    changes = json.loads((out_dir / "changes.json").read_text(encoding="utf-8"))
    qa = json.loads((out_dir / "qa_report.json").read_text(encoding="utf-8"))
    sources = json.loads((root / "data" / "sources.json").read_text(encoding="utf-8"))
    with open(root / "data" / "derived" / f"hdb_property_{slug}.csv", encoding="utf-8", newline="") as f:
        hdb = list(csv.DictReader(f))
    with open(out_dir / "hdb_join_unmatched.csv", encoding="utf-8", newline="") as f:
        unmatched = list(csv.DictReader(f))
    subzones = json.loads((root / "data" / "derived" / f"{slug}_subzones.geojson").read_text(encoding="utf-8"))

    rows = {
        "dataset_release": [release_row(cfg, results, sources, model_path)],
        "height_source": list(HEIGHT_SOURCES),
        "planning_subzone": subzone_rows(subzones),
        "hdb_block": hdb_rows(hdb),
        **building_rows(doc),
        "hdb_block_unmatched": [(u["blk_no"], u["street"], u["reason"]) for u in unmatched],
        "qa_finding": [(f["check"], f["severity"], f["action"], f["object_id"], f["detail"]) for f in qa["findings"]],
        "change_record": change_rows(changes, results["snapshots"]["previous"], results["snapshots"]["current"]),
    }
    assert set(rows) == set(TABLES), set(rows) ^ set(TABLES)
    return rows


def column_comments(path=DICTIONARY) -> dict:
    """'table.column' -> description, from the data dictionary."""
    d = tomllib.loads(path.read_text(encoding="utf-8"))
    out = {}
    for e in d["entry"]:
        for c in e.get("columns", []):
            unit = f" [{e['unit']}]" if e.get("unit") else ""
            out[c] = f"{e['description']}{unit}. Source: {e['source']}."
    return out


# --------------------------------------------------------------------------------------------------------------------
# Database part (psycopg 3).
# --------------------------------------------------------------------------------------------------------------------

def connect(dsn=None):
    import psycopg

    dsn = dsn or os.environ.get(DSN_ENV)
    if not dsn:
        raise SystemExit(f"set {DSN_ENV} to a PostgreSQL/PostGIS connection string")
    return psycopg.connect(dsn, autocommit=True)


def _ident(name):
    from psycopg import sql

    return sql.Identifier(name)


def apply_schema(conn, schema):
    from psycopg import sql

    conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(_ident(schema)))
    conn.execute(sql.SQL("SET LOCAL search_path TO {}, public").format(_ident(schema)))
    conn.execute((SQL_DIR / "schema.sql").read_text(encoding="utf-8"))
    for col, text in sorted(column_comments().items()):
        table, column = col.split(".")
        conn.execute(sql.SQL("COMMENT ON COLUMN {}.{} IS {}").format(_ident(table), _ident(column),
                                                                     sql.Literal(text)))


def _merge(conn, table, rows):
    """Stage rows with COPY and merge them into `table`. Returns (inserted, updated)."""
    from psycopg import sql

    cols, pk = TABLES[table]
    stage = f"stage_{table}"
    conn.execute(sql.SQL("CREATE TEMP TABLE {} (LIKE {} INCLUDING DEFAULTS) ON COMMIT DROP").format(
        _ident(stage), _ident(table)))
    col_list = sql.SQL(", ").join(map(_ident, cols))
    with conn.cursor().copy(sql.SQL("COPY {} ({}) FROM STDIN").format(_ident(stage), col_list)) as cp:
        for r in rows:
            cp.write_row(r)
    non_pk = [c for c in cols if c not in pk]
    target = sql.SQL("{}.{}").format
    if non_pk:
        action = sql.SQL("DO UPDATE SET {} WHERE ({}) IS DISTINCT FROM ({})").format(
            sql.SQL(", ").join(sql.SQL("{} = EXCLUDED.{}").format(_ident(c), _ident(c)) for c in non_pk),
            sql.SQL(", ").join(target(_ident(table), _ident(c)) for c in non_pk),
            sql.SQL(", ").join(sql.SQL("EXCLUDED.{}").format(_ident(c)) for c in non_pk))
    else:
        action = sql.SQL("DO NOTHING")
    q = sql.SQL("INSERT INTO {t} ({c}) SELECT {c} FROM {s} ON CONFLICT ({pk}) {action} "
                "RETURNING (xmax = 0) AS inserted").format(
        t=_ident(table), c=col_list, s=_ident(stage), pk=sql.SQL(", ").join(map(_ident, pk)), action=action)
    flags = [r[0] for r in conn.execute(q).fetchall()]
    return sum(flags), len(flags) - sum(flags)


def _delete_missing(conn, table):
    from psycopg import sql

    _, pk = TABLES[table]
    cond = sql.SQL(" AND ").join(sql.SQL("s.{c} = t.{c}").format(c=_ident(c)) for c in pk)
    q = sql.SQL("DELETE FROM {t} t WHERE NOT EXISTS (SELECT 1 FROM {s} s WHERE {cond})").format(
        t=_ident(table), s=_ident(f"stage_{table}"), cond=cond)
    return conn.execute(q).rowcount


def load(conn, rows, schema="lod1") -> dict:
    """Merge `rows` into `schema` in one transaction. Returns {table: {inserted, updated, deleted}}."""
    counts = {}
    with conn.transaction():
        apply_schema(conn, schema)
        for table in TABLES:
            ins, upd = _merge(conn, table, rows[table])
            counts[table] = {"inserted": ins, "updated": upd, "deleted": 0}
        for table in reversed(list(TABLES)):
            counts[table]["deleted"] = _delete_missing(conn, table)
        conn.execute("INSERT INTO load_audit (release_id, loader, changes) VALUES (%s, %s, %s)",
                     (rows["dataset_release"][0][0], LOADER, json.dumps(counts)))
    return counts


def table_counts(conn, schema) -> dict:
    from psycopg import sql

    out = {}
    for table in [*TABLES, "load_audit"]:
        out[table] = conn.execute(sql.SQL("SELECT count(*) FROM {}.{}").format(_ident(schema), _ident(table))
                                  ).fetchone()[0]
    return out


# Directed-edge test of closedness and orientation, written in SQL: every directed edge of a solid (inner rings
# included) must occur exactly once and its reverse exactly once - the same invariant lod1.extrude checks in Python.
EDGE_CHECK = """
WITH seg AS (
    SELECT s.building_id, s.part_no, ST_AsBinary(ST_StartPoint(d.geom)) AS a, ST_AsBinary(ST_EndPoint(d.geom)) AS b
    FROM building_solid s CROSS JOIN LATERAL ST_DumpSegments(s.solid) d),
dir AS (SELECT building_id, part_no, a, b, count(*) AS n FROM seg GROUP BY 1, 2, 3, 4)
SELECT count(DISTINCT (d.building_id, d.part_no))
FROM dir d LEFT JOIN dir r ON r.building_id = d.building_id AND r.part_no = d.part_no AND r.a = d.b AND r.b = d.a
WHERE d.n <> 1 OR r.n IS DISTINCT FROM 1
"""
HAS_INNER_RING_FACE = "(SELECT max(ST_NRings(f.geom)) FROM ST_Dump(s.solid) f) > 1"

CHECKS = {
    # name -> SQL returning one number; every count must be 0, the distances below CHECK_TOLERANCE.
    "solids_failing_directed_edge_check": EDGE_CHECK,
    "solids_open_by_st_isclosed_without_inner_rings": "SELECT count(*) FROM building_solid s "
                                                      f"WHERE NOT ST_IsClosed(s.solid) AND NOT {HAS_INNER_RING_FACE}",
    "solid_top_not_at_height": "SELECT count(*) FROM building_solid s JOIN building b USING (building_id) "
                               "WHERE abs(ST_ZMax(s.solid) - b.height_m) > 0.0005",
    "solid_bottom_not_on_ground": "SELECT count(*) FROM building_solid WHERE ST_ZMin(solid) <> 0",
    "footprint_area_differs_from_attribute": "SELECT count(*) FROM building "
                                             "WHERE abs(ST_Area(footprint) - footprint_area_m2) > 0.005",
    "buildings_without_solid": "SELECT count(*) FROM building b WHERE NOT EXISTS "
                               "(SELECT 1 FROM building_solid s WHERE s.building_id = b.building_id)",
    "anchors_outside_every_subzone": "SELECT count(*) FROM building b WHERE NOT EXISTS "
                                     "(SELECT 1 FROM planning_subzone z WHERE ST_Contains(z.geom, b.anchor))",
    "changes_pointing_at_missing_buildings": "SELECT count(*) FROM change_record c "
                                             "WHERE c.change_type NOT IN ('removed_gone', 'removed_remapped') "
                                             "AND NOT EXISTS (SELECT 1 FROM building b WHERE b.building_id = c.object_id)",
    "removed_buildings_still_present": "SELECT count(*) FROM change_record c "
                                       "WHERE c.change_type IN ('removed_gone', 'removed_remapped') "
                                       "AND EXISTS (SELECT 1 FROM building b WHERE b.building_id = c.object_id)",
    "quarantined_objects_in_model": "SELECT count(*) FROM qa_finding q WHERE q.action = 'quarantined' "
                                    "AND EXISTS (SELECT 1 FROM building b WHERE b.building_id = q.object_id)",
    "max_footprint_area_difference_m2": "SELECT round(max(abs(ST_Area(footprint) - footprint_area_m2))::numeric, 6) "
                                        "FROM building",
    "max_postgis_vs_pyproj_subzone_m": "SELECT max(ST_HausdorffDistance(ST_Transform(geom_wgs84, 3414), geom)) "
                                       "FROM planning_subzone",
}
CHECK_TOLERANCE = {"max_footprint_area_difference_m2": 0.005, "max_postgis_vs_pyproj_subzone_m": 0.001}

# Recorded, not gated: PostGIS ST_IsClosed calls a correct courtyard solid open (it does not count the edges of inner
# rings); tests/test_postgis.py reproduces this on a hand-built closed tube.
OBSERVATIONS = {
    "solids_with_inner_ring_faces": f"SELECT count(*) FROM building_solid s WHERE {HAS_INNER_RING_FACE}",
    "solids_open_by_st_isclosed": "SELECT count(*) FROM building_solid WHERE NOT ST_IsClosed(solid)",
}


def run_checks(conn, schema, checks=None) -> dict:
    from psycopg import sql

    out = {}
    with conn.transaction():
        conn.execute(sql.SQL("SET LOCAL search_path TO {}, public").format(_ident(schema)))
        for name, q in (checks or CHECKS).items():
            v = conn.execute(q).fetchone()[0]
            out[name] = float(v) if isinstance(v, (Decimal, float)) else int(v)
    return out


def checks_pass(checks) -> bool:
    return all((v <= CHECK_TOLERANCE[k]) if k in CHECK_TOLERANCE else v == 0 for k, v in checks.items())


def queries():
    """[(id, title, expected index or None, sql)] from sql/queries/*.sql (title = first comment line)."""
    out = []
    for p in sorted((SQL_DIR / "queries").glob("q*.sql")):
        text = p.read_text(encoding="utf-8")
        title = text.splitlines()[0].lstrip("- ").strip()
        m = re.search(r"^-- expect-index: (\S+)$", text, re.M)
        expect = None if not m or m.group(1) == "none" else m.group(1)
        out.append((p.stem, title, expect, text))
    return out


def plan_summary(plan) -> dict:
    """Node types and index names of a JSON plan tree."""
    nodes, indexes = [], []

    def walk(n):
        nodes.append(n["Node Type"])
        if "Index Name" in n:
            indexes.append(n["Index Name"])
        for c in n.get("Plans", []):
            walk(c)

    walk(plan["Plan"])
    return {"nodes": nodes, "indexes": sorted(set(indexes))}


def _jsonable(v):
    if isinstance(v, Decimal):
        return float(v)
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


def explain(conn, schema, sql_text, runs=7, use_indexes=True) -> dict:
    from psycopg import sql

    exec_ms, plan_ms, summary = [], [], None
    for _ in range(runs):
        with conn.transaction():
            conn.execute(sql.SQL("SET LOCAL search_path TO {}, public").format(_ident(schema)))
            if not use_indexes:
                for s in ("enable_indexscan", "enable_bitmapscan", "enable_indexonlyscan"):
                    conn.execute(f"SET LOCAL {s} = off")
            plan = conn.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql_text).fetchone()[0][0]
        exec_ms.append(plan["Execution Time"])
        plan_ms.append(plan["Planning Time"])
        summary = plan_summary(plan)
    return {**summary, "runs": runs, "median_execution_ms": round(statistics.median(exec_ms), 3),
            "median_planning_ms": round(statistics.median(plan_ms), 3)}


def run_queries(conn, schema, plans_dir=None, runs=7) -> list:
    from psycopg import sql

    out = []
    for qid, title, expect, text in queries():
        with conn.transaction():
            conn.execute(sql.SQL("SET LOCAL search_path TO {}, public").format(_ident(schema)))
            cur = conn.execute(text)
            names = [d.name for d in cur.description]
            result = [[_jsonable(v) for v in r] for r in cur.fetchall()]
            if plans_dir:
                txt = conn.execute("EXPLAIN (ANALYZE, BUFFERS) " + text).fetchall()
                (plans_dir / f"{qid}.txt").write_text("\n".join(r[0] for r in txt) + "\n", encoding="utf-8",
                                                     newline="\n")
        with_idx = explain(conn, schema, text, runs, True)
        without = explain(conn, schema, text, runs, False)
        out.append({"id": qid, "title": title, "file": f"sql/queries/{qid}.sql", "expected_index": expect,
                    "columns": names, "rows": result, "with_indexes": with_idx, "indexes_disabled": without,
                    "expected_index_used": (expect in with_idx["indexes"]) if expect else None,
                    "slowdown_without_indexes": round(without["median_execution_ms"] / with_idx["median_execution_ms"],
                                                      1)})
    return out


def versions(conn) -> dict:
    v = conn.execute("SELECT current_setting('server_version'), postgis_lib_version(), postgis_geos_version(), "
                     "postgis_proj_version()").fetchone()
    # keep only the PROJ version: the rest of the string names local directories
    return {"postgresql": v[0], "postgis": v[1], "geos": v[2], "proj": str(v[3]).split()[0]}


def report(conn, out_dir=OUT, schema=REPORT_SCHEMA, keep=False, runs=7) -> dict:
    """Fresh scratch schema: load, load again, ANALYZE, in-database checks, queries. Writes JSON reports."""
    from psycopg import sql

    out_dir.mkdir(parents=True, exist_ok=True)
    plans = out_dir / "plans"
    plans.mkdir(exist_ok=True)
    try:
        rows = output_rows()
        with conn.transaction():
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(_ident(schema)))
        first = load(conn, rows, schema)
        second = load(conn, rows, schema)
        with conn.transaction():
            for t in [*TABLES, "load_audit"]:
                conn.execute(sql.SQL("ANALYZE {}.{}").format(_ident(schema), _ident(t)))
        load_rep = {
            "environment": versions(conn),
            "tables": table_counts(conn, schema),
            "first_load": first,
            "second_load": second,
            "second_load_changed_rows": sum(v for t in second.values() for v in t.values()),
            "checks": run_checks(conn, schema),
            "observations": run_checks(conn, schema, OBSERVATIONS),
        }
        load_rep["checks_pass"] = checks_pass(load_rep["checks"])
        qrep = {"environment": load_rep["environment"], "runs_per_measurement": runs,
                "queries": run_queries(conn, schema, plans, runs)}
        (out_dir / "load_report.json").write_text(json.dumps(load_rep, indent=1) + "\n", encoding="utf-8", newline="\n")
        (out_dir / "query_report.json").write_text(json.dumps(qrep, indent=1) + "\n", encoding="utf-8", newline="\n")
    finally:
        if not keep:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(_ident(schema)))
    return {"load": load_rep, "queries": qrep}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_load = sub.add_parser("load", help="merge the committed outputs into a schema")
    p_load.add_argument("--schema", default="lod1")
    p_rep = sub.add_parser("report", help="write outputs/postgis/*.json from a scratch schema")
    p_rep.add_argument("--out", default=str(OUT))
    p_rep.add_argument("--keep", action="store_true", help="keep the scratch schema")
    p_rep.add_argument("--runs", type=int, default=7)
    args = ap.parse_args(argv)
    with connect() as conn:
        if args.cmd == "load":
            counts = load(conn, output_rows(), args.schema)
            print(json.dumps(counts, indent=1))
            return 0
        r = report(conn, Path(args.out), keep=args.keep, runs=args.runs)
    ok = r["load"]["checks_pass"] and r["load"]["second_load_changed_rows"] == 0
    print(json.dumps({"tables": r["load"]["tables"], "checks_pass": r["load"]["checks_pass"],
                      "second_load_changed_rows": r["load"]["second_load_changed_rows"]}, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
