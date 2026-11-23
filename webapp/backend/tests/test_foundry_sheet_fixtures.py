"""Guard for the stripped Foundry fixtures (docs/design/foundry-sheets.md).

The fixtures are pf2e iconic characters reduced to structure by
``scripts/foundry_strip_actor.mjs``: ids, slugs, numbers, types and names. A
fixture must never hold a description, a rules array, a publication block or any
text longer than a name.
"""

import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures" / "foundry_pf2e"
FILES = sorted(FIXTURES.glob("*.json"))
FORBIDDEN = {
    "description",
    "rules",
    "publication",
    "biography",
    "publicNotes",
    "privateNotes",
}
MAX_STRING = 80


def _walk(node, path=""):
    if isinstance(node, dict):
        for key, value in node.items():
            assert key not in FORBIDDEN, f"{path}.{key} is rules text"
            yield from _walk(value, f"{path}.{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from _walk(value, f"{path}[{i}]")
    elif isinstance(node, str):
        yield path, node


def test_the_set_is_what_the_design_names():
    assert [f.stem for f in FILES] == [
        "feiya1",
        "feiya5",
        "kyra7",
        "samo1",
        "samo5",
        "seelah1",
        "seelah5",
        "seoni5",
    ]


@pytest.mark.parametrize("file", FILES, ids=lambda f: f.stem)
def test_no_rules_text_in_a_fixture(file):
    actor = json.loads(file.read_text())
    assert actor["type"] == "character"
    for path, text in _walk(actor):
        assert len(text) <= MAX_STRING, f"{file.name}{path} is {len(text)} characters"
        assert "<p>" not in text and "@UUID" not in text


@pytest.mark.parametrize("file", FILES, ids=lambda f: f.stem)
def test_items_keep_their_source(file):
    actor = json.loads(file.read_text())
    sourced = [
        i for i in actor["items"] if (i.get("_stats") or {}).get("compendiumSource")
    ]
    # Not every item has one (Kyra's feats and spells carry none), which is
    # why matching falls back to the slug and then the name.
    assert len(sourced) > len(actor["items"]) // 5
