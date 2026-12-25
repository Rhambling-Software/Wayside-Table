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

from app.reference.adapters import detect
from tests.content_pack_support import creature, json_array_bytes

REFERENCE_FIXTURES = Path(__file__).parent / "fixtures" / "reference"
FOUNDRY_FIXTURES = REFERENCE_FIXTURES / "foundry"
FIVETOOLS_HOMEBREW = REFERENCE_FIXTURES / "fivetools" / "hollow-fen-homebrew.json"
ORCBREW_EXPORT = REFERENCE_FIXTURES / "orcbrew" / "thornhollow-reaches.orcbrew"
OPEN5E_FIXTURES = REFERENCE_FIXTURES / "open5e"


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
    """A name and prose, no ``kind``, and nothing that names a format.

    ``document__slug`` is Open5e's *v1* field name; the Open5e adapter reads v2
    and declines this on purpose rather than claiming a file whose document key
    it would then be unable to look up. So the honest answer is still "no
    adapter", which beats a silent native import of empty records.
    """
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


def test_an_empty_array_stays_with_the_native_reader():
    """No element to judge, and no other format's bare shape is an empty array
    either — so it stays here and the importer is told it has no records."""
    assert detected(b"[]", "notes.json") == "questboard"


def test_a_truncated_first_object_is_judged_on_kind_alone():
    """`kind` inside the window is the whole test, both ways round."""
    assert detected(b'[{"kind": "creature", "name": "Truncated"', "a.json") == (
        "questboard"
    )
    assert detected(b'[{"name": "Truncated"', "a.json") is None


def test_a_truncated_foundry_document_is_still_recognised():
    """The head cuts the first document in half; there is no ``kind`` in it."""
    payload = foundry_array_bytes()
    assert len(payload) > 512  # the parse below really is of a fragment
    assert detected(payload, "invented-pack.json") == "foundry"


def test_a_long_native_record_survives_truncation():
    """`kind` is inside the head because every native writer puts it first."""
    payload = json_array_bytes([creature(body_md="Reeds. " * 400)])
    assert len(payload) > 512
    assert detected(payload, "emberhollow.json") == "questboard"


# ── the constraint that closed rule rests on ────────────────────────────────


def test_the_native_writer_puts_kind_first():
    """The guarantee `_array_starts_with_a_native_record` relies on.

    A truncated first element is judged on whether ``kind`` reached the
    512-byte sniff window. That is only safe while everything Wayside Table
    writes leads with it, so the export writer is asserted here rather than
    trusted: if a future edit reorders `_record_json`, this fails long before
    a self-hoster's re-import of their own export stops being detected.
    """
    from app.reference.export_service import _record_json

    class _Entry:
        kind = "creature"
        slug = "gloomfen-warden"
        name = "Gloomfen Warden"
        level = None
        traits: list[str] = []
        summary = ""
        body_md = ""
        stats = None
        fields: dict = {}
        extra: dict = {}
        visibility = "members"
        source_ref: dict = {}
        licence = None

    assert next(iter(_record_json(_Entry()))) == "kind"


def test_a_native_record_that_buries_kind_is_refused_rather_than_guessed():
    """The cost of the closed rule, pinned so it is a decision and not a
    surprise: a hand-written array whose first record pushes ``kind`` past the
    512-byte window is refused loudly, and `format=questboard` fixes it."""
    record = {
        "name": "Buried Kind",
        "summary": "The kind field is last, after a very long body.",
        "body_md": "Reeds. " * 200,
        "kind": "creature",
    }
    payload = json.dumps([record]).encode()
    assert payload.index(b'"kind"') > 512
    assert detected(payload, "emberhollow.json") is None


# ── other people's bare arrays ──────────────────────────────────────────────


def test_an_open5e_array_goes_to_open5e_however_long_its_first_record():
    """The bug the closed rule fixes, from the other side.

    An Open5e v2 record carries no ``_id``, so the old rule — which only
    declined on *someone else's* positive signal — kept every bare-array
    creature export and imported it as empty `other` records. Real records are
    kilobytes, so the truncated case is the only case that occurs. Now the
    native reader declines it and the Open5e adapter claims it on its own
    ``document__key`` signal, which is the whole chain working.
    """
    record = {
        "key": "invented_cairnlight-warden",
        "name": "Cairnlight Warden",
        "document__key": "invented-open",
        "size": "Medium",
        "type": "construct",
        "desc": "A watchpost that kept its post. " * 20,
    }
    payload = json.dumps([record]).encode()
    assert len(json.dumps(record)) > 512  # the head really is a fragment
    assert detected(payload, "creatures.json") == "open5e"


def test_a_short_open5e_array_goes_to_open5e_too():
    """Same answer by a different route: short enough for a real parse."""
    record = {
        "key": "invented_snarl-touched",
        "name": "Snarl-Touched",
        "document__key": "invented-open",
        "desc": "An invented condition.",
    }
    payload = json.dumps([record]).encode()
    assert len(payload) < 512  # this one is judged by a real parse
    assert detected(payload, "conditions.json") == "open5e"


def test_a_saved_v2_page_goes_to_the_open5e_adapter():
    """The shape people actually save: ``{"count", "next", "results": [...]}``.

    An object, not an array, so the native reader's bare-array gate never
    applies however long the first record runs — which is the case that
    matters, because a real creature record is kilobytes.
    """
    payload = (OPEN5E_FIXTURES / "creatures_page.json").read_bytes()
    first = json.dumps(json.loads(payload)["results"][0])
    assert len(first) > 512  # the head really does cut the first record short
    assert detected(payload, "creatures.json") == "open5e"


def test_a_zip_is_open5e_only_when_its_name_says_so():
    """A zip's first bytes say nothing, so the name is the only cheap evidence."""
    assert detected(b"PK\x03\x04", "open5e-export.zip") == "open5e"
    assert detected(b"PK\x03\x04", "some-compendium.zip") != "open5e"


# ── the other shapes are unchanged ──────────────────────────────────────────


def test_a_qbpack_is_native_whatever_is_in_it():
    assert detected(b"PK\x03\x04anything", "emberhollow.qbpack") == "questboard"


def test_a_csv_header_is_native():
    payload = b"kind,name,level,traits,summary,body\ncreature,Cinder Moth,1,,,\n"
    assert detected(payload, "homebrew.csv") == "questboard"


def test_a_url_with_no_extension_is_judged_on_shape():
    assert detected(json_array_bytes(), "") == "questboard"
    assert detected(foundry_array_bytes(), "") == "foundry"
