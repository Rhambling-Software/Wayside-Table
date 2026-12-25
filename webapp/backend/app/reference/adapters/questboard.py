"""The native content-pack format (#553 §7).

Three shapes, all read by this one adapter, because all three are "content
somebody wrote for Wayside Table" rather than three different products:

``.qbpack``
    A zip holding ``manifest.json`` and ``records.jsonl`` (one record per
    line), optionally ``system.json`` and an ``assets/`` directory. This is
    what :mod:`app.reference.export_service` writes, so it is also the
    round-trip format.

A bare JSON array
    ``[{...}, {...}]`` — the records with no manifest. The pack key and name
    come from the filename. This is what falls out of a script someone wrote
    in an afternoon, and refusing it would push them towards zipping it up for
    no benefit.

CSV
    ``kind,name,level,traits,summary,body``, traits separated by ``;``. For
    homebrew written by hand in a spreadsheet, which is how most homebrew is
    actually written.

Field validation that is not format-specific — is this a known kind, do these
stats pass the system's schema, is this slug taken — belongs to the import
pipeline, not here. An adapter's job is to say what the file contains.
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Iterator

from app.reference.adapters.base import (
    AdapterError,
    Licence,
    NormalizedRecord,
    PackMeta,
    check_archive,
    read_member,
)
from app.reference.slugs import slugify

FORMAT_ID = "questboard"
MANIFEST_NAME = "manifest.json"
RECORDS_NAME = "records.jsonl"
SYSTEM_NAME = "system.json"
ASSET_PREFIX = "assets/"
#: Pack format v2: ``sheets/*.json`` definitions, ``sheets/fixtures/*.json``.
SHEETS_DIR = "sheets/"
FIXTURES_DIR = "fixtures/"

#: The ``format`` value a native manifest must carry.
MANIFEST_FORMAT = "questboard-pack"
MANIFEST_FORMAT_VERSION = 1
#: Pack format v2 (lane 11): a manifest that carries ``sheet_definitions``.
#: A reader that only knows v1 refuses it rather than dropping them silently.
MANIFEST_FORMAT_VERSION_SHEETS = 2

#: Refuse a member that claims to expand to more than this. A 50 MiB upload
#: that declares a 4 GiB ``records.jsonl`` is a zip bomb, and the honest answer
#: is to say so rather than to find out by running out of memory.
MAX_MEMBER_BYTES = 256 * 1024 * 1024

#: CSV columns the format defines. Anything else on the row is kept in ``extra``.
CSV_COLUMNS = ("kind", "name", "level", "traits", "summary", "body")

_UNKNOWN_LICENCE = Licence(
    id=None, name=None, url=None, notice=None, redistributable=None
)


def _licence_from(raw: object) -> Licence:
    """Build a :class:`Licence` from a manifest's ``licence`` object."""
    if not isinstance(raw, dict):
        return _UNKNOWN_LICENCE
    redistributable = raw.get("redistributable")
    if redistributable is not None and not isinstance(redistributable, bool):
        redistributable = None
    return Licence(
        id=_opt_str(raw.get("id")),
        name=_opt_str(raw.get("name")),
        url=_opt_str(raw.get("url")),
        notice=_opt_str(raw.get("notice")),
        redistributable=redistributable,
    )


def _opt_str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _opt_float(value: object) -> float | None:
    """Parse a level. ``"1/4"`` is accepted because 5e CR is written that way."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    if "/" in text:
        numerator, _, denominator = text.partition("/")
        try:
            return float(numerator) / float(denominator)
        except (ValueError, ZeroDivisionError):
            return None
    try:
        return float(text)
    except ValueError:
        return None


def _traits_from(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(";") if part.strip()]
    if isinstance(value, (list, tuple)):
        return [str(part).strip() for part in value if str(part).strip()]
    return []


def _record_from_dict(raw: dict, *, index: int, path: str) -> NormalizedRecord:
    """Build a record from one JSON object. Raises AdapterError on nonsense."""
    if not isinstance(raw, dict):
        raise AdapterError(
            f"Record {index + 1} is a {type(raw).__name__}, not an object."
        )
    name = _opt_str(raw.get("name"))
    if not name:
        raise AdapterError(f"Record {index + 1} has no name.")

    licence = raw.get("licence")
    source_ref = raw.get("source_ref")
    return NormalizedRecord(
        kind=str(raw.get("kind") or "other").strip().lower(),
        slug=slugify(raw.get("slug") or name),
        name=name,
        level=_opt_float(raw.get("level")),
        traits=_traits_from(raw.get("traits")),
        summary=str(raw.get("summary") or ""),
        body_md=str(raw.get("body_md") or raw.get("body") or ""),
        stats=raw.get("stats") if isinstance(raw.get("stats"), dict) else None,
        extra=raw.get("extra") if isinstance(raw.get("extra"), dict) else {},
        visibility=str(raw.get("visibility") or "").strip().lower() or "members",
        source_ref=(
            source_ref
            if isinstance(source_ref, dict)
            else {"format": FORMAT_ID, "id": raw.get("slug") or name, "path": path}
        ),
        licence=_licence_from(licence) if isinstance(licence, dict) else None,
        # Lane 11 (contract §3.3): passed through as written; the pipeline
        # checks its shape per kind and demotes it to `extra` if it does not
        # fit, so a non-object is handed on for that check to name.
        fields=raw["fields"] if raw.get("fields") is not None else {},
    )


def _meta_from_manifest(manifest: dict, *, fallback_key: str) -> PackMeta:
    declared = manifest.get("format")
    if declared and declared != MANIFEST_FORMAT:
        raise AdapterError(
            f"{MANIFEST_NAME} declares format {declared!r}; this reader "
            f"understands {MANIFEST_FORMAT!r}."
        )
    version = manifest.get("format_version", MANIFEST_FORMAT_VERSION)
    try:
        version_number = int(version)
    except (TypeError, ValueError):
        version_number = MANIFEST_FORMAT_VERSION
    if version_number > MANIFEST_FORMAT_VERSION_SHEETS:
        raise AdapterError(
            f"{MANIFEST_NAME} is format_version {version_number}; this Quest "
            f"Board reads up to {MANIFEST_FORMAT_VERSION_SHEETS}. Upgrade first."
        )

    key = slugify(manifest.get("key") or fallback_key, fallback=fallback_key)
    extra = {
        field: manifest[field]
        for field in ("created_at", "generator", "counts", "withheld")
        if field in manifest
    }
    return PackMeta(
        key=key,
        name=_opt_str(manifest.get("name")) or key,
        version=_opt_str(manifest.get("version")),
        system_key=_opt_str(manifest.get("system_key")),
        publisher=_opt_str(manifest.get("publisher")),
        description=_opt_str(manifest.get("description")),
        language=_opt_str(manifest.get("language")) or "en",
        licence=_licence_from(manifest.get("licence")),
        source_format=FORMAT_ID,
        extra=extra,
    )


def _read_member(archive: zipfile.ZipFile, name: str) -> str:
    info = archive.getinfo(name)
    if info.file_size > MAX_MEMBER_BYTES:
        raise AdapterError(
            f"{name} claims to unpack to {info.file_size} bytes, which is more "
            "than this importer will read."
        )
    return read_member(archive, info).decode("utf-8", "replace")


def _sheet_member(name: object) -> str | None:
    """A manifest's path to a definition, if it is one we will read: a ``.json``
    directly under ``sheets/`` (never a path that climbs, never a fixture)."""
    if not isinstance(name, str):
        return None
    clean = name.strip().replace("\\", "/")
    parts = clean.split("/")
    if (
        len(parts) != 2
        or parts[0] != SHEETS_DIR.rstrip("/")
        or not parts[1].endswith(".json")
        or parts[1] in ("", ".", "..")
    ):
        return None
    return clean


def _read_json_member(archive: zipfile.ZipFile, name: str) -> tuple[object, str | None]:
    """``(document, None)`` or ``(None, why it could not be read)``."""
    try:
        return json.loads(_read_member(archive, name)), None
    except json.JSONDecodeError as exc:
        return None, f"{name} is not valid JSON: {exc.msg}"
    except AdapterError as exc:
        return None, str(exc)


def _read_sheet_definitions(
    archive: zipfile.ZipFile, names: set[str], listed: object
) -> dict:
    """Pack format v2 (character-sheets spec 4.5): the definitions the
    manifest lists, and every ``sheets/fixtures/*.json``.

    Returns ``{"files": [{"file", "document", "error"}], "fixtures":
    {name: document}}``. Reading never raises for a bad definition: a file
    that is missing or is not JSON becomes an ``error`` the import report
    shows, so one broken definition cannot stop the pack's content importing.
    An entry is a path (``"sheets/character.json"``) or an object with a
    ``file``.
    """
    files: list[dict] = []
    if not isinstance(listed, list):
        files.append(
            {
                "file": "manifest.json",
                "document": None,
                "error": "sheet_definitions in manifest.json must be a list of files.",
            }
        )
        listed = []
    seen: set[str] = set()
    for item in listed:
        raw = item.get("file") if isinstance(item, dict) else item
        member = _sheet_member(raw)
        if member is None:
            files.append(
                {
                    "file": str(raw),
                    "document": None,
                    "error": "A sheet definition is a .json file directly under sheets/.",
                }
            )
            continue
        if member in seen:
            continue
        seen.add(member)
        if member not in names:
            files.append(
                {
                    "file": member,
                    "document": None,
                    "error": f"manifest.json lists {member}, but the archive has no such file.",
                }
            )
            continue
        document, error = _read_json_member(archive, member)
        files.append({"file": member, "document": document, "error": error})

    fixtures: dict[str, object] = {}
    for name in sorted(names):
        if (
            name.startswith(SHEETS_DIR + FIXTURES_DIR)
            and name.endswith(".json")
            and "/" not in name[len(SHEETS_DIR + FIXTURES_DIR) :]
        ):
            document, error = _read_json_member(archive, name)
            fixtures[name] = document if error is None else {"__error__": error}
    return {"files": files, "fixtures": fixtures}


def _read_qbpack(path: Path) -> tuple[PackMeta, Iterator[NormalizedRecord]]:
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise AdapterError("This file is not a readable zip archive.") from exc

    check_archive(archive, path.name)
    names = set(archive.namelist())
    if MANIFEST_NAME not in names:
        raise AdapterError(
            f"A .qbpack must contain {MANIFEST_NAME} at the top level; this "
            "archive does not."
        )
    if RECORDS_NAME not in names:
        raise AdapterError(
            f"A .qbpack must contain {RECORDS_NAME} at the top level; this "
            "archive does not."
        )

    try:
        manifest = json.loads(_read_member(archive, MANIFEST_NAME))
    except json.JSONDecodeError as exc:
        raise AdapterError(f"{MANIFEST_NAME} is not valid JSON: {exc.msg}") from exc
    if not isinstance(manifest, dict):
        raise AdapterError(f"{MANIFEST_NAME} must be a JSON object.")

    meta = _meta_from_manifest(manifest, fallback_key=slugify(path.stem))

    assets = sorted(
        name
        for name in names
        if name.startswith(ASSET_PREFIX) and not name.endswith("/")
    )
    if assets:
        meta.extra["assets"] = assets
    if SYSTEM_NAME in names:
        try:
            system = json.loads(_read_member(archive, SYSTEM_NAME))
        except json.JSONDecodeError as exc:
            raise AdapterError(f"{SYSTEM_NAME} is not valid JSON: {exc.msg}") from exc
        if isinstance(system, dict):
            meta.extra["system"] = system

    if "sheet_definitions" in manifest:
        meta.extra["sheet_definitions"] = _read_sheet_definitions(
            archive, names, manifest["sheet_definitions"]
        )

    body = _read_member(archive, RECORDS_NAME)
    archive.close()

    def _records() -> Iterator[NormalizedRecord]:
        # Only a newline ends a record: `splitlines` also breaks at the line and
        # paragraph separators a record's own text may hold.
        for index, line in enumerate(body.split("\n")):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                raw = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise AdapterError(
                    f"{RECORDS_NAME} line {index + 1} is not valid JSON: {exc.msg}"
                ) from exc
            yield _record_from_dict(raw, index=index, path=RECORDS_NAME)

    return meta, _records()


def _meta_for_bare(path: Path, system_hint: str | None) -> PackMeta:
    key = slugify(path.stem, fallback="imported-pack")
    return PackMeta(
        key=key,
        name=path.stem or key,
        version=None,
        system_key=system_hint,
        publisher=None,
        description=None,
        language="en",
        licence=_UNKNOWN_LICENCE,
        source_format=FORMAT_ID,
        extra={},
    )


def _read_json_array(
    path: Path, system_hint: str | None
) -> tuple[PackMeta, Iterator[NormalizedRecord]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise AdapterError(
            f"This file is not valid JSON: {exc.msg} (line {exc.lineno})"
        ) from exc

    meta = _meta_for_bare(path, system_hint)
    if isinstance(payload, dict):
        # An exported manifest and its records in one file — accepted because
        # it is the obvious thing to write by hand, and rejecting it would be
        # pedantry.
        records = payload.get("records")
        if not isinstance(records, list):
            raise AdapterError(
                "A JSON content pack must be an array of records, or an object "
                'with a "records" array.'
            )
        meta = _meta_from_manifest(payload, fallback_key=meta.key)
        payload = records
    elif not isinstance(payload, list):
        raise AdapterError("A JSON content pack must be an array of records.")

    def _records() -> Iterator[NormalizedRecord]:
        for index, raw in enumerate(payload):
            yield _record_from_dict(raw, index=index, path=path.name)

    return meta, _records()


def _read_csv(
    path: Path, system_hint: str | None
) -> tuple[PackMeta, Iterator[NormalizedRecord]]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise AdapterError("This CSV has no header row.")
    headers = {(name or "").strip().lower() for name in reader.fieldnames}
    if "name" not in headers:
        raise AdapterError(
            "A CSV content pack needs a 'name' column. Expected columns: "
            + ", ".join(CSV_COLUMNS)
        )

    rows = list(reader)
    meta = _meta_for_bare(path, system_hint)

    def _records() -> Iterator[NormalizedRecord]:
        for index, row in enumerate(rows):
            normalised = {
                (key or "").strip().lower(): value for key, value in row.items()
            }
            name = _opt_str(normalised.get("name"))
            if not name:
                raise AdapterError(f"CSV row {index + 2} has no name.")
            extra = {
                key: value
                for key, value in normalised.items()
                if key and key not in CSV_COLUMNS and value not in (None, "")
            }
            yield NormalizedRecord(
                kind=(normalised.get("kind") or "other").strip().lower(),
                slug=slugify(name),
                name=name,
                level=_opt_float(normalised.get("level")),
                traits=_traits_from(normalised.get("traits")),
                summary=normalised.get("summary") or "",
                body_md=normalised.get("body") or "",
                extra=extra,
                source_ref={
                    "format": FORMAT_ID,
                    "id": f"row-{index + 2}",
                    "path": path.name,
                },
            )

    return meta, _records()


# ── Telling a native array from someone else's ──────────────────────────────
#
# `sniff` is given the first 512 bytes and nothing else, so the first element
# of a bare array is usually cut off mid-object and cannot be parsed. These
# find, in whatever text did arrive, the key that says the array is ours —
# and the one key that says it certainly is not.
_KEY_KIND = re.compile(rb'"kind"\s*:')
_KEY_ID = re.compile(rb'"_id"\s*:')


def _first_array_element(head: bytes) -> bytes | None:
    """Return the bytes of the array's first element, or None if there is none.

    Scans braces rather than parsing, because the head is usually truncated —
    the result is the complete first object when it fits and everything that
    did arrive of it when it does not, which is what the caller needs to tell
    those two cases apart.
    """
    start = head.find(b"{")
    if start < 0:
        return None
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(head)):
        char = head[index : index + 1]
        if in_string:
            if escaped:
                escaped = False
            elif char == b"\\":
                escaped = True
            elif char == b'"':
                in_string = False
            continue
        if char == b'"':
            in_string = True
        elif char == b"{":
            depth += 1
        elif char == b"}":
            depth -= 1
            if depth == 0:
                return head[start : index + 1]
    return head[start:]


def _array_starts_with_a_native_record(prefix: bytes) -> bool:
    """Does this bare JSON array hold Wayside Table records rather than someone else's?

    Three answers, because the evidence comes in three strengths:

    - **The first element arrived whole.** Decide on its keys: a native record
      has ``kind`` and ``name``; a Foundry document has ``_id`` and ``system``;
      an Open5e page has ``name`` and no ``kind``. Only the first is ours.
    - **The first element is truncated** — the common case, because ``sniff``
      is given 512 bytes and a stat block is longer than that. Then the only
      question asked is *ours or not*: is ``kind`` in the window? Nothing about
      anyone else's format is consulted.
    - **An empty array.** No element to judge, and no other format's bare
      shape is an empty array either, so it stays here and the importer is
      told it contains no records.

    **The constraint that makes the truncated case work: a native record must
    carry ``kind`` within the first 512 bytes of the array.** Everything Wayside
    Table writes does — :func:`app.reference.export_service._record_json` emits
    ``kind`` first, and the documented hand-written shape leads with it — so
    this is a promise about our own format rather than a guess about someone
    else's.

    That direction matters. Deciding by the *absence* of another format's tell
    is what shipped two silent-import bugs: a Foundry export was claimed here
    because arrays start with ``[``, and then an Open5e export was claimed
    because its records, unlike Foundry's, carry no ``_id``. Every new format
    would need another negative signal added here, and would be imported as a
    pack of empty ``other`` records until someone noticed. A positive rule
    about our own shape cannot fail that way; its worst case is a hand-written
    array that buries ``kind`` past byte 512, which is refused loudly ("could
    not tell what format") and fixed by naming ``format=questboard`` on the
    upload.
    """
    if not prefix.startswith(b"["):
        return False
    element = _first_array_element(prefix)
    if element is None:
        # `[]` (or a truncated `[`) is ours; an array of scalars is not.
        return prefix[1:].lstrip()[:1] in (b"", b"]")

    try:
        parsed = json.loads(element)
    except ValueError:
        pass  # truncated; fall through to the textual check
    else:
        if not isinstance(parsed, dict):
            return False
        if "_id" in parsed:
            return False
        return "kind" in parsed and "name" in parsed

    if _KEY_ID.search(element):
        return False
    return bool(_KEY_KIND.search(element))


class QuestboardAdapter:
    """Reads the three native shapes."""

    format_id = FORMAT_ID
    display_name = "Wayside Table pack"
    extensions = (".qbpack", ".json", ".csv")

    def sniff(self, filename: str, head: bytes) -> bool:
        """Claim ``.qbpack``, a JSON array of *native records*, and a CSV header.

        Deliberately does *not* claim a bare ``.zip``: a zip could equally be a
        Foundry export, and this adapter is asked first, so claiming them all
        would starve every later adapter of the one shape they read.

        For the same reason a bare JSON array is no longer claimed on the
        strength of its opening bracket. Foundry exports an array of documents,
        Open5e exports an array of pages, and this adapter is asked first: it
        used to swallow both and import them as empty ``other`` records, with
        no error anywhere. :func:`_array_starts_with_a_native_record` is the
        gate.
        """
        lowered = (filename or "").lower()
        if lowered.endswith(".qbpack"):
            return True
        prefix = head[:512].lstrip()
        if lowered.endswith(".json"):
            return _array_starts_with_a_native_record(prefix)
        if lowered.endswith(".csv"):
            first_line = prefix.split(b"\n", 1)[0].lower()
            return b"name" in first_line and b"," in first_line
        if not lowered or "." not in lowered:
            # No usable filename (a URL with no extension). Fall back to shape.
            return _array_starts_with_a_native_record(prefix)
        return False

    def read(
        self, path: Path, *, system_hint: str | None
    ) -> tuple[PackMeta, Iterator[NormalizedRecord]]:
        if zipfile.is_zipfile(path):
            return _read_qbpack(path)
        suffix = path.suffix.lower()
        if suffix == ".csv":
            return _read_csv(path, system_hint)
        if suffix == ".qbpack":
            raise AdapterError(
                "A .qbpack must be a zip archive containing manifest.json and "
                "records.jsonl; this file is not a zip."
            )
        head = path.read_bytes()[:512].lstrip()
        if head.startswith(b"[") or head.startswith(b"{"):
            return _read_json_array(path, system_hint)
        if b"," in head.split(b"\n", 1)[0]:
            return _read_csv(path, system_hint)
        raise AdapterError(
            "This file is not a Wayside Table pack: it is neither a .qbpack zip, "
            "a JSON array of records, nor a CSV with a header row."
        )


adapter = QuestboardAdapter()
