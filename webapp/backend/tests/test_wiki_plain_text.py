"""``wiki_links.plain_text`` (#1135): the shared cases the frontend runs too."""

import json
from pathlib import Path

import pytest

from app.services.wiki_links import plain_text

CASES = json.loads(
    (
        Path(__file__).resolve().parents[1]
        / "app/sheets/conformance/wiki_plain/cases.json"
    ).read_text(encoding="utf-8")
)["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_shared_cases(case):
    assert plain_text(case["text"]) == case["expect"]


def test_none_is_empty():
    assert plain_text(None) == ""


def test_strip_then_cut_never_leaves_half_a_link():
    out = plain_text("The stair under [[The sea wall|the sea wall]] ended")
    assert "[[" not in out
    assert out[:28] == "The stair under the sea wall"
