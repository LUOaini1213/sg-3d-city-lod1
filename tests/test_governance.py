"""Metadata, lineage, licences and the data dictionary: regenerated from committed files they must equal what is
committed, every hash must be current, and every Building must conform to the dictionary."""

import copy
import json
import tomllib

import pytest

from conftest import ROOT
from lod1 import governance as gov
from lod1.fetch import sha256_file

META = ROOT / "outputs" / "metadata"
ENTRIES = tomllib.loads((ROOT / "config" / "data_dictionary.toml").read_text(encoding="utf-8"))["entry"]


@pytest.fixture(scope="module")
def lineage():
    return json.loads((META / "lineage.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def model():
    return json.loads((ROOT / "outputs" / "bishan_lod1.city.json").read_text(encoding="utf-8"))


def _one_building(model):
    b = next(v for v in model["CityObjects"].values() if v["type"] == "Building")
    return {"CityObjects": {"x": copy.deepcopy(b)}}


def test_committed_lineage_metadata_and_dictionary_are_current(lineage):
    assert lineage == json.loads(json.dumps(gov.lineage()))
    assert json.loads((META / "bishan_lod1.metadata.json").read_text(encoding="utf-8")) == gov.metadata(lineage)
    assert gov.DICTIONARY_MD.read_text(encoding="utf-8") == gov.dictionary_md()


def test_every_hash_in_the_lineage_is_the_file_on_disk(lineage):
    files = {**lineage["outputs"], **lineage["code_and_config"]}
    assert len(files) > 20
    for path, f in files.items():
        assert sha256_file(ROOT / path) == f["sha256"], path


def test_lineage_is_connected_and_covers_every_output(lineage):
    known = {s["id"] for s in lineage["sources"]}
    for step in lineage["steps"]:
        for i in step["inputs"]:
            assert i in known or i.startswith(("config/", "sql/")), (step["id"], i)
        known |= set(step["outputs"])
    committed = {p.relative_to(ROOT).as_posix() for d in ("outputs", "outputs/bim", "outputs/postgis")
                 for p in (ROOT / d).glob("*.json")} - {"outputs/mutation_report.json"}
    assert committed <= set(lineage["outputs"]), committed - set(lineage["outputs"])


def test_licences_propagate(lineage):
    out = lineage["outputs"]
    assert out["outputs/bishan_lod1.city.json"]["licence"] == "ODbL-1.0"
    assert out["outputs/bishan_lod1.city.json"]["upstream_licences"] == ["ODbL-1.0", "SODL-1.0"]
    assert out["data/derived/hdb_property_bishan.csv"]["licence"] == "SODL-1.0"
    assert out["outputs/bim/facade_bim.city.json"]["licence"] == "MIT"
    assert gov.governing_licence({"SODL-1.0", "ODbL-1.0"}) == "ODbL-1.0"
    assert gov.governing_licence({"SODL-1.0"}) == "SODL-1.0"
    with pytest.raises(ValueError):
        gov.governing_licence({"SODL-1.0", "MIT"})
    with pytest.raises(ValueError):
        gov.licence_id("CC-BY-NC")


def test_metadata_has_the_core_elements(lineage):
    md = gov.metadata(lineage)
    idn = md["identificationInfo"]
    for v in (md["metadataStandardName"], md["metadataDate"], idn["citation"]["title"], idn["abstract"],
              idn["topicCategory"], idn["resourceConstraints"]["licence"], md["referenceSystemInfo"]["code"]):
        assert v
    bb = idn["extent"]["geographicBoundingBox"]
    assert 103.8 < bb["westBoundLongitude"] < bb["eastBoundLongitude"] < 103.9
    assert 1.3 < bb["southBoundLatitude"] < bb["northBoundLatitude"] < 1.4


def test_every_building_conforms_to_the_dictionary(model):
    assert gov.validate_attributes(model, ENTRIES) == []


@pytest.mark.parametrize("attr,value,expect", [
    ("height_source", "guessed", "not allowed"),
    ("height_m", 0, "out of range"),
    ("height_m", 251.0, "out of range"),
    ("osm_id", "node/1", "does not match"),
    ("osm_version", "3", "expected integer"),
    ("qa_flags", ["typo_flag"], "not allowed"),
    ("surprise", 1, "undocumented"),
])
def test_dictionary_check_catches_planted_defects(model, attr, value, expect):
    doc = _one_building(model)
    doc["CityObjects"]["x"]["attributes"][attr] = value
    problems = gov.validate_attributes(doc, ENTRIES)
    assert len(problems) == 1 and expect in problems[0], problems


def test_missing_required_attribute_is_caught(model):
    doc = _one_building(model)
    del doc["CityObjects"]["x"]["attributes"]["height_m"]
    assert gov.validate_attributes(doc, ENTRIES) == ["x: missing height_m"]


def test_derived_osm_files_carry_no_personal_data():
    for snap in ("current", "previous"):
        d = json.loads((ROOT / "data" / "derived" / f"bishan_osm_{snap}.json").read_text(encoding="utf-8"))
        assert not {"user", "uid", "changeset"} & {k for e in d["elements"] for k in e}
