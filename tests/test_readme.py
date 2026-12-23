"""README.md and docs/sources.md must be exactly what the templates render from the committed result files,
and the template must not contain hand-typed numbers."""

import json
import os
import re

import pytest

from conftest import ROOT
from lod1 import readme

pytestmark = pytest.mark.skipif(os.environ.get("MUTATION_RUN") == "1",
                                reason="compares committed files only; skipped inside tests/mutate.py")

# Numbers allowed as literal text in the template: standard and version identifiers, not results.
ALLOWED_LITERALS = {
    "2.0",  # CityJSON 2.0, glTF 2.0
    "1.0",  # ODbL 1.0, Singapore Open Data Licence version 1.0
    "2.0.2",  # CityJSON schema release
    "3414",  # EPSG:3414 (SVY21)
    "3.11",  # Python version
    "256",  # SHA-256
    "2019",  # dataset name: URA Master Plan 2019
}
NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*(?![\w])")


def _strip(template: str) -> str:
    text = re.sub(r"```.*?```", "", template, flags=re.S)  # shell commands and the layout tree
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = readme.PLACEHOLDER.sub("", text)
    return re.sub(r"\]\([^)]*\)", "]", text)  # link targets


def test_readme_matches_results():
    ctx = readme.context()
    expected = readme.render(readme.TEMPLATE.read_text(encoding="utf-8"), ctx)
    actual = readme.README.read_text(encoding="utf-8")
    assert actual == expected, "README.md is stale: run `python -m lod1.readme`"


def test_sources_md_matches_manifest():
    assert readme.SOURCES_MD.read_text(encoding="utf-8") == readme.render_sources(readme.context())


def test_template_has_no_hand_typed_numbers():
    found = set(NUMBER.findall(_strip(readme.TEMPLATE.read_text(encoding="utf-8"))))
    assert found <= ALLOWED_LITERALS, f"hand-typed numbers in the README template: {sorted(found - ALLOWED_LITERALS)}"


def test_the_number_check_would_catch_a_typed_result():
    planted = readme.TEMPLATE.read_text(encoding="utf-8") + "\nThe model has 3683 buildings and 97.3% joined.\n"
    found = set(NUMBER.findall(_strip(planted))) - ALLOWED_LITERALS
    assert found == {"3683", "97.3"}


def test_every_placeholder_resolves():
    ctx = readme.context()
    for m in readme.PLACEHOLDER.finditer(readme.TEMPLATE.read_text(encoding="utf-8")):
        readme.lookup(ctx, m.group(1))


def test_multi_block_outlines_are_described_as_they_are_modelled():
    """The README says these outlines stand at the default height and quotes HDB's storey range for their blocks."""
    ctx = readme.context()
    r = ctx["r"]
    rows = [u for u in ctx["u"] if u["reason"] == "one_osm_outline_covers_several_blocks"]
    outlines = {u["detail"].split(" ")[0] for u in rows}
    assert len(outlines) == r["qa"]["counts"]["osm_footprint_spans_several_blocks"] == 2  # the README says "both"
    model = json.loads((ROOT / "outputs" / r["outputs"]["cityjson"]["file"]).read_text(encoding="utf-8"))
    for o in outlines:
        a = model["CityObjects"]["osm-" + o.replace("/", "-")]["attributes"]
        assert a["height_source"] == "default" and a["height_m"] == r["config"]["default_height_m"], o
    storeys = [int(u["max_floor_lvl"]) for u in rows]
    assert (int(ctx["u"][4]["max_floor_lvl"]), int(ctx["u"][2]["max_floor_lvl"])) == (min(storeys), max(storeys))


def test_main_limit_is_on_the_first_screen():
    pct = readme.context()["r"]["height_source"]["default"]["pct"]
    assert f"{pct}%" in "\n".join(readme.README.read_text(encoding="utf-8").splitlines()[:16])


def test_key_numbers_appear_in_readme():
    ctx = readme.context()
    r = ctx["r"]
    text = readme.README.read_text(encoding="utf-8")
    for v in (f"{r['buildings']:,}", f"{r['join']['total_rate_pct']}%", f"{r['height_source']['default']['pct']}%",
              str(r["qa"]["hard_found"]), f"{ctx['m']['killed']} of"):
        assert v in text, v
    assert ROOT.joinpath("README.md").read_text(encoding="utf-8").startswith("<!-- README.md is generated")
