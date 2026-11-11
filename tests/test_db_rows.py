"""The PostGIS layer without a database: outputs -> rows, the DDL against config and data dictionary, and the committed
database reports against the rows they were produced from."""

import json
import re
import tomllib
from decimal import Decimal

import numpy as np
import pytest
import shapely

from conftest import ROOT
from lod1 import cityjson, db
from lod1.changes import diff
from lod1.extrude import ROOF, shell_is_closed, shell_volume
from lod1.fetch import sha256_file

SCHEMA_SQL = (ROOT / "sql" / "schema.sql").read_text(encoding="utf-8")
PREFIX = "SRID=3414;POLYHEDRALSURFACE Z ("


@pytest.fixture(scope="module")
def model():
    return json.loads((ROOT / "outputs" / "bishan_lod1.city.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def results():
    return json.loads((ROOT / "outputs" / "results.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def rows():
    return db.output_rows()


def parse_psurface(ewkt):
    """POLYHEDRALSURFACE Z EWKT -> (vertices, shell of rings of vertex indices); rings must be closed."""
    assert ewkt.startswith(PREFIX) and ewkt.endswith(")")
    verts, index, shell = [], {}, []
    for face in re.findall(r"\(((?:\([^()]*\)(?:, )?)+)\)", ewkt[len(PREFIX):-1]):
        rings = []
        for ring in re.findall(r"\(([^()]*)\)", face):
            pts = [tuple(Decimal(c) for c in p.split()) for p in ring.split(", ")]
            assert pts[0] == pts[-1], "ring not closed"
            idx = []
            for p in pts[:-1]:
                if p not in index:
                    index[p] = len(verts)
                    verts.append(p)
                idx.append(index[p])
            rings.append(idx)
        shell.append(rings)
    return np.array(verts, dtype=float), shell


def test_coordinates_are_written_exactly():
    fmt = db.coord_formatter({"scale": [0.001, 0.001, 0.001], "translate": [27000.0, 35000.0, 0.0]})
    assert fmt(123456, 0) == "27123.456"
    assert fmt(7, 1) == "35000.007"
    assert fmt(-5, 2) == "-0.005"
    assert fmt(0, 2) == "0.000"


def test_every_solid_survives_the_conversion_closed_and_with_its_volume(model, rows):
    by_id = {r[0]: r for r in rows["building"]}
    vol, area = {}, {}
    for bid, _part, ewkt in rows["building_solid"]:
        verts, shell = parse_psurface(ewkt)
        assert shell_is_closed(shell), bid
        vol[bid] = vol.get(bid, 0.0) + shell_volume(verts, shell)
    for bid, r in by_id.items():
        fp = shapely.from_wkt(r[-1].split(";", 1)[1])
        assert fp.is_valid, bid
        area[bid] = fp.area
        assert fp.area == pytest.approx(float(r[9]), abs=0.005), bid
        assert vol[bid] == pytest.approx(fp.area * float(r[6]), rel=1e-9), bid


def test_footprint_is_the_roof_outline_including_holes(model):
    holed = [k for k, v in model["CityObjects"].items() if v["type"] == "Building"
             and any(len(shell[values.index(ROOF)]) > 1 for shell, values in cityjson.building_solids(model, k))]
    assert holed, "the model has courtyard buildings; the test needs one"
    for coid in holed:
        fp = shapely.from_wkt(db.footprint_ewkt(model, coid).split(";", 1)[1])
        assert sum(len(p.interiors) for p in fp.geoms) >= 1, coid
        assert fp.area == pytest.approx(model["CityObjects"][coid]["attributes"]["footprint_area_m2"], abs=0.005)


def test_row_counts_follow_the_model(model, results, rows):
    blds = [v for v in model["CityObjects"].values() if v["type"] == "Building"]
    assert len(rows["building"]) == results["buildings"]
    assert len(rows["building_solid"]) == sum(1 for v in model["CityObjects"].values() if "geometry" in v)
    assert len(rows["building_hdb_join"]) == results["join"]["osm_buildings_joined"]
    assert len(rows["building_qa_flag"]) == sum(len(v["attributes"].get("qa_flags", [])) for v in blds)
    assert len(rows["hdb_block_unmatched"]) == results["join"]["unmatched"]
    assert {r[3] for r in rows["building_hdb_join"]} == {"address", "spatial"}
    assert all(r[8] is None for r in rows["building"] if r[7] in ("default", "osm_height"))
    assert [r[0] for r in rows["height_source"]] == ["osm_height", "hdb_levels", "osm_levels", "default"]


def test_primary_keys_are_unique_and_rows_fit_their_tables(rows):
    for table, (cols, pk) in db.TABLES.items():
        assert all(len(r) == len(cols) for r in rows[table]), table
        keys = [tuple(r[cols.index(c)] for c in pk) for r in rows[table]]
        assert len(keys) == len(set(keys)), table


def test_hdb_flags_must_be_yes_or_no():
    good = {"blk_no": "1", "street": "X ST", "max_floor_lvl": "12", "year_completed": "", "bldg_contract_town": "BH",
            "total_dwelling_units": "0", "residential": "Y", "commercial": "N"}
    assert db.hdb_rows([good])[0][3] is None and db.hdb_rows([good])[0][6:] == (True, False)
    with pytest.raises(ValueError):
        db.hdb_rows([{**good, "commercial": "y"}])


def test_change_rows_cover_change_detection(rows):
    ch = json.loads((ROOT / "outputs" / "changes.json").read_text(encoding="utf-8"))
    assert len(rows["change_record"]) == sum(len(v) for v in ch["ids"].values())
    assert {r[3] for r in rows["change_record"]} == {k for k, v in ch["ids"].items() if v}
    assert all(r[0] < r[1] for r in rows["change_record"])


def test_release_is_tied_to_the_model_file(rows):
    rel = rows["dataset_release"][0]
    assert rel[6] == sha256_file(ROOT / rel[5])
    assert rel[0] == "bishan-" + rel[2][:10]


def test_schema_constraints_follow_config_and_code(cfg):
    assert re.search(r"height_m <= (\d+)", SCHEMA_SQL).group(1) == f"{cfg['heights']['max_height_m']:g}"
    assert re.search(r"footprint_area_m2 >= (\d+)", SCHEMA_SQL).group(1) == f"{cfg['qa']['min_footprint_area_m2']:g}"
    kinds = set(diff([], [])["ids"])
    block = SCHEMA_SQL[SCHEMA_SQL.index("change_type   text"):]
    assert set(re.findall(r"'([a-z_]+)'", block[:block.index("PRIMARY KEY")])) == kinds


def _schema_columns():
    cols = set()
    for table, body in re.findall(r"CREATE TABLE IF NOT EXISTS (\w+) \((.*?)\n\);", SCHEMA_SQL, re.S):
        for line in body.splitlines():
            m = re.match(r"\s{4}([a-z_0-9]+)\s+(text|smallint|integer|bigint|numeric|boolean|timestamptz|jsonb|"
                         r"geometry)\b", line)
            if m:
                cols.add(f"{table}.{m.group(1)}")
    return cols


def test_every_column_is_in_the_data_dictionary():
    d = tomllib.loads((ROOT / "config" / "data_dictionary.toml").read_text(encoding="utf-8"))
    documented = {c for e in d["entry"] for c in e.get("columns", [])}
    schema_cols = _schema_columns()
    assert len(schema_cols) > 60
    assert schema_cols == documented, (sorted(schema_cols - documented), sorted(documented - schema_cols))
    assert set(db.column_comments()) == documented


def test_queries_declare_title_and_expected_index():
    qs = db.queries()
    assert [q[0] for q in qs] == ["q1_buildings_per_subzone", "q2_buildings_near_station", "q3_height_statistics",
                                  "q4_tall_solids_3d_box"]
    for qid, title, expect, _ in qs:
        assert title and not title.startswith("-")
        if expect:
            assert f"INDEX IF NOT EXISTS {expect} " in SCHEMA_SQL, qid


def test_committed_database_reports_match_the_rows(rows):
    rep = json.loads((ROOT / "outputs" / "postgis" / "load_report.json").read_text(encoding="utf-8"))
    for table in db.TABLES:
        assert rep["tables"][table] == len(rows[table]), table
        assert rep["first_load"][table] == {"inserted": len(rows[table]), "updated": 0, "deleted": 0}, table
        assert rep["second_load"][table] == {"inserted": 0, "updated": 0, "deleted": 0}, table
    assert rep["second_load_changed_rows"] == 0 and rep["tables"]["load_audit"] == 2
    assert rep["checks_pass"] is True and db.checks_pass(rep["checks"])
    assert set(rep["checks"]) == set(db.CHECKS) and set(rep["observations"]) == set(db.OBSERVATIONS)
    q = json.loads((ROOT / "outputs" / "postgis" / "query_report.json").read_text(encoding="utf-8"))
    assert [x["id"] for x in q["queries"]] == [x[0] for x in db.queries()]
    for x in q["queries"]:
        assert x["expected_index_used"] in (True, None), x["id"]
        assert x["indexes_disabled"]["indexes"] == [], x["id"]
        assert (ROOT / "outputs" / "postgis" / "plans" / f"{x['id']}.txt").exists()
    per_subzone = next(x for x in q["queries"] if x["id"] == "q1_buildings_per_subzone")["rows"]
    assert sum(r[2] for r in per_subzone) == len(rows["building"])


def test_check_gate_rejects_a_failed_check():
    ok = {k: 0 for k in db.CHECKS}
    assert db.checks_pass(ok)
    assert not db.checks_pass({**ok, "solids_failing_directed_edge_check": 1})
    assert not db.checks_pass({**ok, "max_postgis_vs_pyproj_subzone_m": 0.002})
    assert db.checks_pass({**ok, "max_postgis_vs_pyproj_subzone_m": 0.0009})
