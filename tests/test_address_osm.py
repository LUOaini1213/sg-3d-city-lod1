import pytest

from lod1.address import hdb_key, normalise_block, normalise_street, osm_address_keys
from lod1.osm import assemble, parse_height, parse_levels


@pytest.mark.parametrize("hdb, osm", [
    ("BISHAN ST 13", "Bishan Street 13"),
    ("SIN MING AVE", "Sin Ming Avenue"),
    ("BRIGHT HILL DR", "Bright Hill Drive"),
    ("SHUNFU RD", "Shunfu Road"),
    ("UPP THOMSON RD", "Upper Thomson Road"),
    ("JLN BT MERAH", "Jalan Bukit Merah"),
    ("C'WEALTH CRES", "Commonwealth Crescent"),
    ("LOR 1 TOA PAYOH", "Lorong 1 Toa Payoh"),
    ("ST. GEORGE'S RD", "Saint George's Road"),
])
def test_street_names_from_both_sources_normalise_equal(hdb, osm):
    assert normalise_street(hdb) == normalise_street(osm)


def test_street_normalisation_keeps_distinct_streets_distinct():
    assert normalise_street("BISHAN ST 13") != normalise_street("Bishan Street 12")
    assert normalise_street("SIN MING AVE") != normalise_street("Sin Ming Road")
    assert normalise_street("ST GEORGE'S RD") == "SAINT GEORGES ROAD"
    assert normalise_street("BISHAN ST 13") == "BISHAN STREET 13"
    assert normalise_street("") is None and normalise_street(None) is None


@pytest.mark.parametrize("raw, norm", [("08a", "8A"), ("Blk 150", "150"), ("150 A", "150A"), ("275B", "275B"),
                                       ("BLOCK 3", "3"), (None, None)])
def test_block_normalisation(raw, norm):
    assert normalise_block(raw) == norm


def test_osm_address_keys_split_multiple_numbers():
    keys = osm_address_keys({"addr:housenumber": "1;3", "addr:street": "Bishan Street 15"})
    assert keys == [("1", "BISHAN STREET 15"), ("3", "BISHAN STREET 15")]
    assert osm_address_keys({"addr:housenumber": "1"}) == []
    assert hdb_key({"blk_no": "150A", "street": "BISHAN ST 11"}) == ("150A", "BISHAN STREET 11")


@pytest.mark.parametrize("value, expected", [
    ("12", (12.0, None)), ("12.5 m", (12.5, None)), ("12m", (12.0, None)), ("0", (0.0, None)),
    ("40'", (40 * 0.3048, None)), ("40 ft", (40 * 0.3048, None)), (None, (None, "missing")),
    ("tall", (None, "unparseable")), ("10;12", (None, "multiple_values")),
])
def test_parse_height(value, expected):
    h, why = parse_height(value)
    assert why == expected[1]
    if expected[0] is None:
        assert h is None
    else:
        assert h == pytest.approx(expected[0])


@pytest.mark.parametrize("value, expected", [("2", 2.0), ("2.5", 2.5), ("0", None), ("-1", None), ("2;3", None),
                                             ("x", None), (None, None)])
def test_parse_levels(value, expected):
    assert parse_levels(value)[0] == expected


def test_assemble_way_and_open_way():
    ring = [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]
    g, issues = assemble({"type": "way", "geometry": ring})
    assert issues == [] and g.area == pytest.approx(1.0)
    g, issues = assemble({"type": "way", "geometry": ring[:-1]})
    assert g is None and issues == ["open_ring"]
    g, issues = assemble({"type": "way", "geometry": [[0, 0], [1, 0], [0, 0]]})
    assert g is None and issues == ["too_few_points"]


def test_assemble_relation_joins_split_outer_ring_and_places_hole():
    rel = {"type": "relation", "members": [
        {"role": "outer", "geometry": [[0, 0], [10, 0], [10, 10]]},
        {"role": "outer", "geometry": [[0, 0], [0, 10], [10, 10]]},  # reversed segment, must be flipped
        {"role": "inner", "geometry": [[4, 4], [6, 4], [6, 6], [4, 6], [4, 4]]},
    ]}
    g, issues = assemble(rel)
    assert issues == []
    assert g.geom_type == "Polygon" and len(g.interiors) == 1
    assert g.area == pytest.approx(100 - 4)


def test_assemble_relation_with_gap_is_reported():
    rel = {"type": "relation", "members": [
        {"role": "outer", "geometry": [[0, 0], [10, 0], [10, 10]]},
        {"role": "outer", "geometry": [[0, 10], [0, 1]]},
    ]}
    g, issues = assemble(rel)
    assert g is None and issues == ["unclosed_relation_ring"]


def test_assemble_relation_two_outers_is_multipolygon():
    rel = {"type": "relation", "members": [
        {"role": "outer", "geometry": [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]},
        {"role": "outer", "geometry": [[5, 5], [6, 5], [6, 6], [5, 6], [5, 5]]},
    ]}
    g, issues = assemble(rel)
    assert issues == [] and g.geom_type == "MultiPolygon" and len(g.geoms) == 2
