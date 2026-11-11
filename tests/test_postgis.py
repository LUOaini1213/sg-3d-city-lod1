"""The PostGIS layer against a real PostgreSQL + PostGIS server.

Needs LOD1_PG_DSN pointing at a local server (localhost / 127.0.0.1 only: tests never touch a remote database).
Without it the module is skipped - unless LOD1_REQUIRE_DB=1 (set in CI), in which case a missing database is an
error, so a CI job cannot pass by silently skipping. Each test works in its own throw-away schema.
"""

import copy
import json
import os
import uuid

import pytest

from conftest import ROOT
from lod1 import db

DSN = os.environ.get(db.DSN_ENV)
if os.environ.get("LOD1_REQUIRE_DB") == "1" and not DSN:
    raise RuntimeError(f"LOD1_REQUIRE_DB=1 but {db.DSN_ENV} is not set")
pytestmark = pytest.mark.skipif(not DSN, reason=f"{db.DSN_ENV} not set: no PostGIS server for this run")

psycopg = pytest.importorskip("psycopg")
from psycopg import errors, sql  # noqa: E402


@pytest.fixture(scope="module")
def conn():
    from psycopg.conninfo import conninfo_to_dict

    host = conninfo_to_dict(DSN).get("host", "localhost")
    if host not in ("localhost", "127.0.0.1", "::1"):
        pytest.skip(f"refusing to run tests against non-local host {host!r}")
    with db.connect(DSN) as c:
        c.execute("CREATE EXTENSION IF NOT EXISTS postgis")
        yield c


@pytest.fixture(scope="module")
def rows():
    return db.output_rows()


@pytest.fixture
def schema(conn):
    name = f"lod1_test_{uuid.uuid4().hex[:10]}"
    yield name
    conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(name)))


def q(conn, schema, text, params=None):
    with conn.transaction():
        conn.execute(sql.SQL("SET LOCAL search_path TO {}, public").format(sql.Identifier(schema)))
        return conn.execute(text, params).fetchall()


def fingerprint(conn, schema):
    """md5 of every table's rows in key order: equal fingerprints = identical contents."""
    out = {}
    for table, (cols, pk) in db.TABLES.items():
        order = ", ".join(pk)
        out[table] = q(conn, schema, f"SELECT md5(string_agg(t::text, '|' ORDER BY {order})) FROM {table} t")[0][0]
    return out


def test_load_puts_every_row_in_and_the_checks_pass(conn, schema, rows):
    counts = db.load(conn, rows, schema)
    tables = db.table_counts(conn, schema)
    for table in db.TABLES:
        assert counts[table] == {"inserted": len(rows[table]), "updated": 0, "deleted": 0}, table
        assert tables[table] == len(rows[table]), table
    checks = db.run_checks(conn, schema)
    assert db.checks_pass(checks), checks
    obs = db.run_checks(conn, schema, db.OBSERVATIONS)
    assert obs["solids_open_by_st_isclosed"] == obs["solids_with_inner_ring_faces"]


def test_second_load_changes_nothing(conn, schema, rows):
    db.load(conn, rows, schema)
    before = fingerprint(conn, schema)
    counts = db.load(conn, rows, schema)
    assert all(v == {"inserted": 0, "updated": 0, "deleted": 0} for v in counts.values()), counts
    assert fingerprint(conn, schema) == before
    audit = q(conn, schema, "SELECT changes FROM load_audit ORDER BY load_id")
    assert len(audit) == 2 and audit[1][0] == counts


def test_merge_touches_only_what_changed(conn, schema, rows):
    db.load(conn, rows, schema)
    new = copy.deepcopy(rows)
    b = new["building"]
    changed = list(b[0])
    changed[12] = "Renamed in the new release"
    b[0] = tuple(changed)
    gone = b.pop(1)[0]
    for t in ("building_solid", "building_hdb_join", "building_qa_flag"):
        new[t] = [r for r in new[t] if r[0] != gone]
    counts = db.load(conn, new, schema)
    assert counts["building"] == {"inserted": 0, "updated": 1, "deleted": 1}
    removed_solids = sum(1 for r in rows["building_solid"] if r[0] == gone)
    assert counts["building_solid"] == {"inserted": 0, "updated": 0, "deleted": removed_solids}
    assert all(counts[t] == {"inserted": 0, "updated": 0, "deleted": 0}
               for t in ("hdb_block", "change_record", "qa_finding", "planning_subzone"))
    assert q(conn, schema, "SELECT name FROM building WHERE building_id = %s", (changed[0],))[0][0] == changed[12]
    assert q(conn, schema, "SELECT count(*) FROM building WHERE building_id = %s", (gone,))[0][0] == 0


def _bad(rows, field, value, index=0):
    new = copy.deepcopy(rows)
    r = list(new["building"][index])
    r[db.TABLES["building"][0].index(field)] = value
    new["building"][index] = tuple(r)
    return new


BOWTIE = "SRID=3414;MULTIPOLYGON(((28000 36000, 28010 36010, 28010 36000, 28000 36010, 28000 36000)))"
WGS84_SQUARE = "SRID=4326;MULTIPOLYGON(((103.84 1.35, 103.841 1.35, 103.841 1.351, 103.84 1.351, 103.84 1.35)))"


@pytest.mark.parametrize("field,value,sqlstate", [
    ("height_m", 0, "23514"),                       # check_violation: height must be > 0
    ("height_m", 251, "23514"),                     # above the configured ceiling
    ("footprint_area_m2", 1.5, "23514"),            # below the sliver threshold
    ("height_source", "guessed", "23503"),          # foreign_key_violation: not a known height rule
    ("footprint", BOWTIE, "23514"),                 # self-intersecting footprint: ST_IsValid constraint
    ("footprint", WGS84_SQUARE, "22023"),           # wrong SRID for the column
    ("osm_type", "node", "23514"),                  # only ways and relations are buildings
])
def test_constraints_reject_bad_rows(conn, schema, rows, field, value, sqlstate):
    with pytest.raises(psycopg.Error) as e:
        db.load(conn, _bad(rows, field, value), schema)
    assert e.value.sqlstate == sqlstate, e.value


def test_join_to_an_unknown_hdb_block_is_rejected(conn, schema, rows):
    new = copy.deepcopy(rows)
    r = new["building_hdb_join"][0]
    new["building_hdb_join"][0] = (r[0], "99999Z", r[2], r[3])
    with pytest.raises(errors.ForeignKeyViolation):
        db.load(conn, new, schema)


def test_failed_load_leaves_the_previous_release_untouched(conn, schema, rows):
    db.load(conn, rows, schema)
    before = fingerprint(conn, schema)
    with pytest.raises(psycopg.Error):
        db.load(conn, _bad(rows, "height_m", 0, index=5), schema)
    assert fingerprint(conn, schema) == before


def test_reader_role_can_read_but_not_write(conn, schema, rows):
    db.load(conn, rows, schema)
    with conn.transaction():
        conn.execute(sql.SQL("SET LOCAL search_path TO {}, public").format(sql.Identifier(schema)))
        conn.execute("SET LOCAL ROLE lod1_reader")
        assert conn.execute("SELECT count(*) FROM building").fetchone()[0] == len(rows["building"])
        with pytest.raises(errors.InsufficientPrivilege):
            with conn.transaction():
                conn.execute("UPDATE building SET height_m = 1")


def test_column_comments_carry_the_data_dictionary(conn, schema, rows):
    db.load(conn, rows, schema)
    got = dict(q(conn, schema, """
        SELECT c.table_name || '.' || c.column_name, col_description(format('%%I.%%I', c.table_schema,
                                                                            c.table_name)::regclass, c.ordinal_position)
        FROM information_schema.columns c WHERE c.table_schema = %s""", (schema,)))
    assert got == db.column_comments()


def test_st_isclosed_ignores_inner_rings_but_the_edge_check_does_not(conn, schema):
    """A closed 3 x 3 x 1 block with a 1 x 1 courtyard: PostGIS ST_IsClosed calls it open; the directed-edge check
    (used as the gate) calls it closed, and it does catch the same block with one courtyard wall missing."""
    faces = ["((0 0 0,0 3 0,3 3 0,3 0 0,0 0 0),(1 1 0,2 1 0,2 2 0,1 2 0,1 1 0))",
             "((0 0 1,3 0 1,3 3 1,0 3 1,0 0 1),(1 1 1,1 2 1,2 2 1,2 1 1,1 1 1))",
             "((0 0 0,3 0 0,3 0 1,0 0 1,0 0 0))", "((3 0 0,3 3 0,3 3 1,3 0 1,3 0 0))",
             "((3 3 0,0 3 0,0 3 1,3 3 1,3 3 0))", "((0 3 0,0 0 0,0 0 1,0 3 1,0 3 0))",
             "((1 1 0,1 2 0,1 2 1,1 1 1,1 1 0))", "((1 2 0,2 2 0,2 2 1,1 2 1,1 2 0))",
             "((2 2 0,2 1 0,2 1 1,2 2 1,2 2 0))", "((2 1 0,1 1 0,1 1 1,2 1 1,2 1 0))"]
    tube = "SRID=3414;POLYHEDRALSURFACE Z (" + ",".join(faces) + ")"
    broken = "SRID=3414;POLYHEDRALSURFACE Z (" + ",".join(faces[:-1]) + ")"
    with conn.transaction():
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        conn.execute(sql.SQL("SET LOCAL search_path TO {}, public").format(sql.Identifier(schema)))
        conn.execute("CREATE TABLE building_solid (building_id text, part_no int, solid geometry)")
        conn.execute("INSERT INTO building_solid VALUES ('tube', 1, %s), ('broken', 1, %s)", (tube, broken))
    assert q(conn, schema, "SELECT ST_IsClosed(solid) FROM building_solid WHERE building_id = 'tube'")[0][0] is False
    failing = q(conn, schema, db.EDGE_CHECK.replace("SELECT count(DISTINCT (d.building_id, d.part_no))",
                                                    "SELECT DISTINCT d.building_id"))
    assert failing == [("broken",)]


def test_queries_return_the_committed_rows_and_use_their_indexes(conn, schema, rows):
    db.load(conn, rows, schema)
    with conn.transaction():
        for t in db.TABLES:
            conn.execute(sql.SQL("ANALYZE {}.{}").format(sql.Identifier(schema), sql.Identifier(t)))
    committed = {x["id"]: x for x in json.loads(
        (ROOT / "outputs" / "postgis" / "query_report.json").read_text(encoding="utf-8"))["queries"]}
    for qid, _title, expect, text in db.queries():
        got = [[db._jsonable(v) for v in r] for r in q(conn, schema, text)]
        assert got == committed[qid]["rows"], qid
        plan = db.explain(conn, schema, text, runs=1)
        if expect:
            assert expect in plan["indexes"], (qid, plan)
        assert db.explain(conn, schema, text, runs=1, use_indexes=False)["indexes"] == [], qid


def test_report_reproduces_the_committed_load_report(conn, tmp_path):
    # Own connection: on the Windows PostGIS 3.6.2 / PROJ 8.2.1 build used locally, ST_Transform raised PROJ error
    # 4096 in a long-lived connection after an earlier test's transform; not root-caused, not seen on a fresh one.
    with db.connect(DSN) as fresh:
        rep = db.report(fresh, tmp_path, schema=f"lod1_test_report_{uuid.uuid4().hex[:8]}", runs=1)["load"]
    committed = json.loads((ROOT / "outputs" / "postgis" / "load_report.json").read_text(encoding="utf-8"))
    for k in ("tables", "first_load", "second_load", "second_load_changed_rows", "checks_pass", "observations"):
        assert rep[k] == committed[k], k
    for k, v in committed["checks"].items():
        assert rep["checks"][k] == pytest.approx(v, abs=db.CHECK_TOLERANCE.get(k, 0)), k
