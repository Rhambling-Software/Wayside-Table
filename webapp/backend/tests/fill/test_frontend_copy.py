"""The editor's copy of what can be rolled must match the engine (#1328).

`webapp/frontend/src/wiki/fillData.js` tells the editor which facts get a die,
which trades the company form offers, and which systems sell magic, because no
route says so yet. A copy can drift, so this reads that file and checks it
against the engine both ways: every die it shows can be rolled, and every fact
the engine can roll has a die. Regenerate the file when this fails.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.fill import data as D
from app.fill import engine, policy
from app.services import wiki_facts

FRONTEND_COPY = (
    Path(__file__).resolve().parents[3] / "frontend" / "src" / "wiki" / "fillData.js"
)

pytestmark = pytest.mark.skipif(
    not FRONTEND_COPY.exists(), reason="the frontend tree is not mounted"
)


def _source() -> str:
    return FRONTEND_COPY.read_text(encoding="utf-8")


def _json_after(name: str, opener: str, closer: str) -> object:
    text = _source()
    start = text.index(f"export const {name} = ") + len(f"export const {name} = ")
    assert text[start] == opener, f"{name} is not a literal"
    depth = 0
    for i in range(start, len(text)):
        if text[i] == opener:
            depth += 1
        elif text[i] == closer:
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    raise AssertionError(f"{name} never closes")


def _rollable_copy() -> dict[str, dict[str, list[str]]]:
    return json.loads(_json_after("ROLLABLE", "{", "}"))


def _engine_rollable() -> dict[str, dict[str, list[str]]]:
    out: dict[str, dict[str, list[str]]] = {}
    for system, types in wiki_facts.load().items():
        for entry_type, items in types.items():
            labels = [
                item["label"]
                for item in items
                if engine.rollable(system, entry_type, item["label"])
            ]
            if labels:
                out.setdefault(system, {})[entry_type] = labels
    return out


def test_every_die_in_the_editor_can_be_rolled():
    for system, types in _rollable_copy().items():
        for entry_type, labels in types.items():
            for label in labels:
                assert engine.rollable(system, entry_type, label), (
                    f"fillData.js gives {system}/{entry_type} '{label}' a die, "
                    "but the engine can't roll it"
                )


def test_every_rollable_fact_has_a_die_in_the_editor():
    copy = _rollable_copy()
    for system, types in _engine_rollable().items():
        for entry_type, labels in types.items():
            have = set(copy.get(system, {}).get(entry_type, []))
            missing = [label for label in labels if label not in have]
            assert not missing, (
                f"the engine can roll {missing} on {system}/{entry_type}, "
                "but fillData.js shows no die for them"
            )


def test_the_trades_match_the_data():
    text = str(_json_after("TRADES", "[", "]"))
    copy = re.findall(r'id:\s*"([^"]+)",\s*label:\s*"([^"]+)"', text)
    data = [(t["id"], t["label"]) for t in D.TRADES]
    assert copy == data


def test_the_systems_that_sell_magic_match_the_policy():
    copy = json.loads(_json_after("SYSTEMS_THAT_SELL_MAGIC", "[", "]"))
    assert set(copy) == set(policy.SYSTEMS_THAT_SELL_MAGIC)


def test_the_facts_that_roll_a_page_match_the_engine():
    """A player suggesting a change gets no die on these (#1717)."""
    copy = json.loads(_json_after("LINK_FACTS", "[", "]"))
    assert set(copy) == set(engine.LINK_TARGETS)
