"""Invented content-pack fixtures for the #553 tests.

Every creature, spell, rule and licence notice below is written for this test
file. Nothing is copied from a published game, an SRD, or any real pack — the
fixtures policy in CLAUDE.md is about audio, but the same principle applies to
game text, and a bestiary fixture is exactly the place someone would be tempted
to paste a real stat block.

"Emberhollow" is a setting invented here for the purpose. Its numbers are made
up and chosen to exercise the code (one creature's armour class is deliberately
out of the D&D 5e schema's range, so the "keep the numbers as data and warn"
path has something to warn about).
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from app.reference.affirmation import AFFIRMATION_VERSION

#: The form fields every accepted import carries.
AFFIRMED = {
    "affirmed": "true",
    "affirmation_version": AFFIRMATION_VERSION,
}

ORC_LIKE_LICENCE = {
    "id": "custom-open",
    "name": "Emberhollow Open Terms",
    "url": "https://example.invalid/emberhollow-terms",
    "notice": "Emberhollow is shared under the Emberhollow Open Terms.",
    "redistributable": True,
}

CLOSED_LICENCE = {
    "id": "proprietary",
    "name": "Emberhollow Private Notes",
    "url": None,
    "notice": "All rights reserved by the author.",
    "redistributable": False,
}


def creature(
    *,
    slug: str = "gloomfen-warden",
    name: str = "Gloomfen Warden",
    level: float | None = 4,
    traits: list[str] | None = None,
    summary: str = "A patient fen-dweller that drowns what it catches.",
    body_md: str = "The warden waits under the reeds until the water goes still.",
    stats: dict | None = None,
    visibility: str = "members",
    licence: dict | None = None,
) -> dict:
    record = {
        "kind": "creature",
        "slug": slug,
        "name": name,
        "level": level,
        "traits": traits if traits is not None else ["aberration", "bog"],
        "summary": summary,
        "body_md": body_md,
        "visibility": visibility,
    }
    if stats is not None:
        record["stats"] = stats
    if licence is not None:
        record["licence"] = licence
    return record


def manifest(
    *,
    key: str = "emberhollow-bestiary",
    name: str = "Emberhollow Bestiary",
    system_key: str | None = "dnd5e",
    licence: dict | None = None,
    version: str = "1.0",
) -> dict:
    return {
        "format": "questboard-pack",
        "format_version": 1,
        "key": key,
        "name": name,
        "version": version,
        "system_key": system_key,
        "publisher": "The Emberhollow Table",
        "description": "Creatures and customs of the Emberhollow marshes.",
        "language": "en",
        "licence": licence if licence is not None else ORC_LIKE_LICENCE,
        "created_at": "2026-09-08T00:00:00+00:00",
        "generator": "hand-written for the test suite",
        "counts": {},
        "withheld": [],
    }


def qbpack_bytes(
    records: list[dict] | None = None,
    *,
    pack_manifest: dict | None = None,
    system_json: dict | None = None,
    assets: dict[str, bytes] | None = None,
    extra_files: dict[str, object] | None = None,
    omit_records: bool = False,
) -> bytes:
    """Build a ``.qbpack`` zip in memory."""
    records = records if records is not None else [creature()]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "manifest.json", json.dumps(pack_manifest or manifest(), indent=2)
        )
        if not omit_records:
            archive.writestr(
                "records.jsonl",
                "\n".join(json.dumps(record) for record in records),
            )
        if system_json is not None:
            archive.writestr("system.json", json.dumps(system_json))
        for path, document in (extra_files or {}).items():
            archive.writestr(path, json.dumps(document))
        for path, payload in (assets or {}).items():
            archive.writestr(f"assets/{path}", payload)
    return buffer.getvalue()


def json_array_bytes(records: list[dict] | None = None) -> bytes:
    """A bare JSON array of records, the no-manifest shape."""
    records = records if records is not None else [creature()]
    return json.dumps(records, indent=2).encode("utf-8")


def csv_bytes(rows: list[dict] | None = None) -> bytes:
    """The hand-written CSV shape: kind,name,level,traits,summary,body."""
    rows = rows or [
        {
            "kind": "creature",
            "name": "Cinder Moth",
            "level": "1/4",
            "traits": "beast;ember",
            "summary": "A palm-sized moth whose wings glow when it is frightened.",
            "body": "Swarms of cinder moths mark where the peat is still burning.",
        },
        {
            "kind": "spell",
            "name": "Lantern of Quiet Hours",
            "level": "2",
            "traits": "light;ritual",
            "summary": "A lamp that shines only for the one who lit it.",
            "body": "The light cannot be seen by anyone else, and casts no shadow.",
        },
    ]
    header = "kind,name,level,traits,summary,body\n"
    lines = [
        ",".join(
            '"' + str(row.get(column, "")).replace('"', '""') + '"'
            for column in ("kind", "name", "level", "traits", "summary", "body")
        )
        for row in rows
    ]
    return (header + "\n".join(lines) + "\n").encode("utf-8")


def upload_files(data: bytes, filename: str) -> dict:
    """The ``files=`` argument for an httpx multipart upload."""
    return {"file": (filename, data, "application/octet-stream")}


# ── The mini character packs (lane 11, #737) ──────────────────────────────────
#
# One source per system under `tests/fixtures/packs/<name>/` (`manifest.json`
# + `records.jsonl`, reviewed as code). The demo seed and the journeys' seed
# read the same files rather than keeping copies; this zips one into the
# `.qbpack` an admin would upload.

MINI_PACKS = Path(__file__).parent / "fixtures" / "packs"

#: game system key -> the pack's directory name.
MINI_PACK_FOR = {"pf2e": "pf2e-characters", "dnd5e": "dnd5e-characters"}


def mini_pack_records(system_key: str) -> list[dict]:
    folder = MINI_PACKS / MINI_PACK_FOR[system_key]
    lines = (folder / "records.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def mini_pack_bytes(system_key: str) -> tuple[bytes, str]:
    """``(zip bytes, filename)`` for the system's mini character pack."""
    folder = MINI_PACKS / MINI_PACK_FOR[system_key]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for member in ("manifest.json", "records.jsonl"):
            archive.writestr(member, (folder / member).read_bytes())
    return buffer.getvalue(), f"{folder.name}.qbpack"
