"""The recipes (#1328): the committed export matches the source, and the data
is sound (``checkData`` and ``checkFacts`` of ``fill_engine_check.js``)."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

from app.fill import data as D
from app.services import wiki_facts
from tests.fill.support import check_data

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = ROOT / "scripts" / "port_fill_data.py"
SOURCE = ROOT / "tools" / "feedback-site" / "static" / "fill-data.js"

needs_source = pytest.mark.skipif(
    not SCRIPT.exists() or not SOURCE.exists(),
    reason="the repository's scripts/ and tools/ are not mounted",
)


def _script():
    spec = importlib.util.spec_from_file_location("port_fill_data", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["port_fill_data"] = mod
    spec.loader.exec_module(mod)
    return mod


@needs_source
def test_the_committed_json_was_exported_from_the_current_source():
    """Without node: the hash of ``fill-data.js`` the JSON was exported from
    is the file's hash now. Edit the JS and this fails until the export is
    run again (``python scripts/port_fill_data.py``)."""
    assert D.SOURCE_SHA256 == _script().source_hash()


@needs_source
@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_committed_json_equals_what_node_exports():
    mod = _script()
    exported = mod.export_data()
    on_disk = json.loads(mod.TARGET.read_text(encoding="utf-8"))
    on_disk.pop(mod.HASH_KEY)
    assert on_disk == exported
    # And byte for byte, so a stale file can't hide behind equal data.
    assert mod.TARGET.read_text(encoding="utf-8") == mod.render(
        exported, mod.source_hash()
    )


def test_the_data_is_sound():
    assert check_data() == []


def test_there_are_23_trades_and_one_is_magic():
    assert len(D.TRADES) == 23
    assert [t["id"] for t in D.TRADES if t.get("magic")] == ["magic"]


def test_no_company_name_pattern_is_a_gendered_family_name():
    """D346: neutral family names until names have gender (#1376)."""
    for t in D.TRADES:
        for n in t["namePatterns"]:
            assert not re.search(r"& (Sons|Daughters?)\b", n["p"]), (t["id"], n["p"])
    # And the neutral ones are there, so the rule is not met by deleting them.
    patterns = " ".join(n["p"] for t in D.TRADES for n in t["namePatterns"])
    assert re.search(r"& (Kin|Family|Children)\b", patterns)


def test_only_the_in_law_relation_is_marked_in_law():
    """Blood kin share the owner's surname; an in-law married in and keeps
    their own, as do the relationships beyond blood (#1376)."""
    flagged = [r["label"] for r in D.RELATIONS if r.get("inLaw")]
    assert flagged == [
        "the owner's in-law",
        "the owner's spouse",
        "the owner's partner",
        "the owner's ward",
        "the owner's found family",
        "the owner's old guardian",
    ]
    assert len(D.RELATIONS) > 1


def test_every_trades_does_lines_are_never_nearly_the_same():
    assert [f for f in check_data() if "nearly the same" in f] == []


# ── The fact tables against suggested_facts.json ────────────────────────────


def test_every_suggested_fact_is_exactly_one_of_a_table_a_link_or_free():
    sf = wiki_facts.load()
    fv, nt = D.FACT_VALUES, D.FACT_NOT_TABLES
    suggested: set[str] = set()
    problems: list[str] = []
    for system, types in sf.items():
        if system not in D.SYSTEMS:
            problems.append(f"the tables do not know the system {system}")
        for entry_type, facts in types.items():
            for f in facts:
                if f.get("known"):
                    continue
                label = f["label"]
                suggested.add(f"{entry_type}.{label}")
                spec = fv.get(entry_type, {}).get(label)
                is_link = label in nt["link"]
                is_free = f"{entry_type}.{label}" in nt["free"]
                kinds = bool(spec) + is_link + is_free
                if kinds != 1:
                    problems.append(
                        f"{system} {entry_type}.{label}: must be exactly one of a "
                        f"table, a page link, or free text (is {kinds})"
                    )
                    continue
                if spec and spec.get("dependsOn"):
                    base = fv[entry_type][spec["dependsOn"]]
                    values = base.get(system) or base["generic"]
                    for v in values:
                        if not spec["by"].get(v):
                            problems.append(
                                f"{entry_type}.{label} has no values for "
                                f"{spec['dependsOn']} {v}"
                            )
                elif spec and not (spec.get(system) or spec["generic"]):
                    problems.append(f"{system} {entry_type}.{label} has no values")
    for entry_type, tables in fv.items():
        for label, spec in tables.items():
            if f"{entry_type}.{label}" not in suggested:
                problems.append(
                    f"table {entry_type}.{label} is for a fact nobody suggests"
                )
            for system in spec:
                if system not in ("dependsOn", "by") and system not in D.SYSTEMS:
                    problems.append(
                        f"{entry_type}.{label} has a list for unknown system {system}"
                    )
            lists = (
                list(spec["by"].values())
                if spec.get("by")
                else [spec[s] for s in D.SYSTEMS if spec.get(s)]
            )
            for lst in lists:
                texts = [
                    e
                    if isinstance(e, str)
                    else e.get("v")
                    or (
                        "jobs"
                        if e.get("fromJobs")
                        else "trades"
                        if e.get("fromTrades")
                        else ""
                    )
                    for e in lst
                ]
                if any(not t for t in texts):
                    problems.append(f"{entry_type}.{label} has an empty value")
                if len(set(texts)) != len(texts):
                    problems.append(f"{entry_type}.{label} repeats a value")
                for e in lst:
                    if isinstance(e, dict) and "w" in e and not e["w"] > 0:
                        problems.append(f"{entry_type}.{label} has a bad weight")
    for link in nt["link"]:
        if not any(x.endswith("." + link) for x in suggested):
            problems.append(f"page link {link} is not a suggested fact")
    assert problems == []


def test_every_link_fact_knows_what_page_it_offers():
    """The engine's ``LINK_TARGETS`` covers every link the data lists."""
    from app.fill.engine import LINK_TARGETS

    assert set(LINK_TARGETS) == set(D.FACT_NOT_TABLES["link"])
