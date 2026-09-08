"""Which adapter claims which file (#553 §2).

``detect`` asks each registered adapter in ``DETECT_ORDER`` and takes the first
yes, so the adapter asked first decides what the ones after it ever see. The
native reader is asked first and every other format has a JSON shape, which
makes the bare-array question — "is this array *ours*?" — the one place where a
sloppy answer does real damage: a Foundry export claimed by the native reader
does not fail, it imports as a pack of empty records with no body, no stats and
no licence, and nothing anywhere says so.

These tests pin the boundary from both sides. Everything they upload is
invented for the test.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.reference.adapters import detect
from tests.content_pack_support import creature, json_array_bytes

REFERENCE_FIXTURES = Path(__file__).parent / "fixtures" / "reference"
FOUNDRY_FIXTURES = REFERENCE_FIXTURES / "foundry"
FIVETOOLS_HOMEBREW = REFERENCE_FIXTURES / "fivetools" / "hollow-fen-homebrew.json"
ORCBREW_EXPORT = REFERENCE_FIXTURES / "orcbrew" / "thornhollow-reaches.orcbrew"


def foundry_array_bytes() -> bytes:
    """The pf2e fixture pack as the single JSON array Foundry users share."""
    documents = [
        json.loads(source.read_text(encoding="utf-8"))
        for source in sorted((FOUNDRY_FIXTURES / "pf2e-invented-pack").glob("*.json"))
    ]
    return json.dumps(documents).encode("utf-8")


def head_of(payload: bytes) -> bytes:
    """What the import pipeline actually passes to ``detect`` (512 bytes)."""
    return payload[:512]


def detected(payload: bytes, filename: str) -> str | None:
    adapter = detect(filename, head_of(payload))
    return None if adapter is None else adapter.format_id


# ── the boundary ────────────────────────────────────────────────────────────


def test_a_foundry_array_goes_to_the_foundry_adapter():
    assert detected(foundry_array_bytes(), "invented-pack.json") == "foundry"


def test_a_5etools_homebrew_file_goes_to_the_fivetools_adapter():
    """A JSON *object* with `_meta`, not an array — but the Foundry reader is
    asked first and also claims `.json`, so the boundary is worth pinning."""
    assert detected(FIVETOOLS_HOMEBREW.read_bytes(), "hollow-fen-homebrew.json") == (
        "fivetools"
    )


def test_an_orcbrew_export_goes_to_the_orcbrew_adapter():
    assert detected(ORCBREW_EXPORT.read_bytes(), "thornhollow-reaches.orcbrew") == (
        "orcbrew"
    )


def test_a_native_array_still_goes_to_the_native_adapter():
    assert detected(json_array_bytes(), "emberhollow.json") == "questboard"


def test_a_native_array_of_several_records_is_still_native():
    payload = json_array_bytes([creature(), creature(slug="second", name="Second")])
    assert detected(payload, "emberhollow.json") == "questboard"


def test_objects_with_a_name_but_no_kind_are_nobodys():
    """The Open5e page shape: a name and prose, no ``kind``. Until that lane
    lands, the honest answer is "no adapter" — not a silent native import."""
    payload = json.dumps(
        [
            {
                "name": "Lantern of Quiet Hours",
                "desc": "A lamp that shines only for the one who lit it.",
                "document__slug": "invented-open",
            }
        ]
    ).encode()
    assert detected(payload, "open5e-page.json") is None


def test_an_unrecognisable_array_yields_no_adapter_rather_than_an_import():
    payload = json.dumps([{"tier": 3, "resolve": 9}]).encode()
    assert detected(payload, "mystery.json") is None


def test_an_array_of_scalars_is_nobodys():
    assert detected(b"[1, 2, 3]", "numbers.json") is None


# ── shapes that must keep reaching the native reader ────────────────────────


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param(b"[]", id="empty-array"),
        pytest.param(b'[{"name": "Truncated"', id="truncated-first-object"),
    ],
)
def test_shapes_with_no_evidence_either_way_stay_with_the_native_reader(payload):
    """A file that says nothing about its format is better served by the
    native reader's specific complaint than by "could not tell what format"."""
    assert detected(payload, "notes.json") == "questboard"


def test_a_truncated_foundry_document_is_still_recognised():
    """The head cuts the first document in half; ``_id`` is the tell."""
    payload = foundry_array_bytes()
    assert len(payload) > 512  # the parse below really is of a fragment
    assert detected(payload, "invented-pack.json") == "foundry"


def test_a_long_native_record_survives_truncation():
    """`kind` is inside the head, and nothing in a native record looks foreign."""
    payload = json_array_bytes([creature(body_md="Reeds. " * 400)])
    assert len(payload) > 512
    assert detected(payload, "emberhollow.json") == "questboard"


# ── the other shapes are unchanged ──────────────────────────────────────────


def test_a_qbpack_is_native_whatever_is_in_it():
    assert detected(b"PK\x03\x04anything", "emberhollow.qbpack") == "questboard"


def test_a_csv_header_is_native():
    payload = b"kind,name,level,traits,summary,body\ncreature,Cinder Moth,1,,,\n"
    assert detected(payload, "homebrew.csv") == "questboard"


def test_a_url_with_no_extension_is_judged_on_shape():
    assert detected(json_array_bytes(), "") == "questboard"
    assert detected(foundry_array_bytes(), "") == "foundry"
