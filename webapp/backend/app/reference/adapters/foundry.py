"""Foundry VTT document adapter for content packs (#553).

Reads what a Foundry user actually has on disk: a folder or a zip of document
JSON files, one document per file, laid out the way the pf2e system's own
repository stores its compendia (``packs/<pack>/<slug>.json``), or a single
JSON array of the same documents. Every Foundry document shares a skeleton —
``{"_id", "name", "type", "img", "system": {...}, "items": [...]}`` — and
everything system-specific lives under ``system``, so this module owns the
container, the identity and the prose, and delegates the meaning of ``system``
to ``foundry_maps``.

Three design points worth knowing before changing it:

**Two passes, never a whole archive in memory.** ``PackMeta`` has to carry the
game system and the pack's licence, and both are answers about the *whole*
pack, while records are yielded lazily per the adapter contract. So ``read``
scans the documents once to vote on the system and count licences, discarding
each document as it goes, and returns a generator that walks them again. A zip
is read entry by entry (``ZipFile.open``), never ``read()`` in full, and an
entry whose declared size is over ``_MAX_ENTRY_BYTES`` is refused rather than
decompressed — a 50 MiB upload can otherwise expand without bound.

**Slugs come from the name, not the file.** A Foundry ``_id`` is a random
16-character handle, useless in a URL, and the file stem only exists for the
folder and zip shapes. Deriving the slug from the name is the only rule that
gives the *same* records whether a pack arrives as a folder, a zip or one JSON
array — a property the tests assert, and the one that makes re-import replace
records instead of duplicating them. The ``_id`` is kept in ``source_ref``.

**Sanitisation is local for now.** ``_html_to_md`` is a minimal nh3 + markdownify
pass so this lane does not depend on lane 1's file existing; at merge it should
be replaced by ``app.reference.sanitize``, which the import pipeline applies to
every adapter's output anyway.
"""

from __future__ import annotations

import io
import json
import re
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterator

import nh3
from markdownify import markdownify as _markdownify

from app.reference.adapters.base import (
    AdapterError,
    Licence,
    NormalizedRecord,
    PackMeta,
)
from app.reference.adapters.foundry_maps import dnd5e as dnd5e_map
from app.reference.adapters.foundry_maps import generic as generic_map
from app.reference.adapters.foundry_maps import pf2e as pf2e_map
from app.reference.adapters.foundry_maps.common import as_text, dig

# The stat-envelope version this adapter writes. The built-in schemas are v1
# (app/game_systems/*/schema_v1.json); the import pipeline is free to re-stamp
# it from the active schema row, which is the only place that truly knows.
SCHEMA_VERSION = 1

# Per-entry decompression ceiling. The pipeline caps the *upload* at 50 MiB;
# without this a small zip could still expand to gigabytes.
_MAX_ENTRY_BYTES = 32 * 1024 * 1024

_MAX_SUMMARY_CHARS = 200

_MAPS: dict[str, Any] = {"pf2e": pf2e_map, "dnd5e": dnd5e_map}

# Aliases a person or another lane might pass as `system_hint`.
_SYSTEM_ALIASES = {
    "pf2": "pf2e",
    "pf2e": "pf2e",
    "pathfinder2e": "pf2e",
    "pathfinder-2e": "pf2e",
    "dnd5e": "dnd5e",
    "5e": "dnd5e",
    "dnd-5e": "dnd5e",
    "dnd": "dnd5e",
}

_ALLOWED_TAGS = {
    "p",
    "br",
    "hr",
    "strong",
    "b",
    "em",
    "i",
    "u",
    "s",
    "ul",
    "ol",
    "li",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "blockquote",
    "code",
    "pre",
    "table",
    "thead",
    "tbody",
    "tfoot",
    "tr",
    "th",
    "td",
    "a",
    "span",
    "div",
}
_ALLOWED_ATTRIBUTES = {"a": {"href", "title"}}

# Foundry text enrichers: @UUID[...]{Label}, @Check[type:reflex|dc:22],
# @Damage[2d6[fire]]. One level of nesting is allowed inside the brackets.
_BRACKET = r"\[((?:[^\[\]]|\[[^\[\]]*\])*)\]"
_ENRICHER_LABELLED = re.compile(r"@[A-Za-z]+" + _BRACKET + r"\{([^{}]*)\}")
_ENRICHER_BARE = re.compile(r"@[A-Za-z]+" + _BRACKET)

# Licence declarations Foundry packs carry, keyed by the upper-cased token in
# `system.publication.license` (pf2e) or `system.source.license` (dnd5e).
_KNOWN_LICENCES: dict[str, tuple[str, str, str | None, bool]] = {
    "ORC": ("orc", "ORC License", "https://paizo.com/orclicense", True),
    "OGL": (
        "ogl-1.0a",
        "Open Game License 1.0a",
        "https://opengamingfoundation.org/ogl.html",
        True,
    ),
    "OGL-1.0A": (
        "ogl-1.0a",
        "Open Game License 1.0a",
        "https://opengamingfoundation.org/ogl.html",
        True,
    ),
    "CC-BY-4.0": (
        "cc-by-4.0",
        "Creative Commons Attribution 4.0",
        "https://creativecommons.org/licenses/by/4.0/",
        True,
    ),
}


# ── Text helpers (replace with app.reference.sanitize at merge) ─────────────


def _strip_enrichers(html: str) -> str:
    """Turn Foundry's ``@Xyz[...]{Label}`` enrichers into readable text."""
    text = _ENRICHER_LABELLED.sub(lambda match: match.group(2), html)
    return _ENRICHER_BARE.sub(
        lambda match: match.group(1)
        .replace("|", ", ")
        .replace("[", " ")
        .replace("]", ""),
        text,
    )


def _html_to_md(html: str) -> str:
    """Sanitise HTML to an allowlist and convert it to Markdown.

    nh3 drops the *content* of script and style outright (ammonia's default
    ``clean_content_tags``), so an injected ``<script>`` leaves nothing behind
    rather than leaking its source as text.
    """
    if not isinstance(html, str) or not html.strip():
        return ""
    cleaned = nh3.clean(
        _strip_enrichers(html),
        tags=_ALLOWED_TAGS,
        attributes=_ALLOWED_ATTRIBUTES,
    )
    markdown = _markdownify(cleaned, heading_style="ATX", bullets="-")
    return _collapse(markdown)


def _collapse(markdown: str) -> str:
    lines = [line.rstrip() for line in markdown.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _plain(markdown: str) -> str:
    text = re.sub(r"[*_`>#]|\[|\]|\(|\)", " ", markdown)
    return re.sub(r"\s+", " ", text).strip()


def _summarise(markdown: str) -> str:
    """One plain-text line, <= 200 chars, from the first paragraph."""
    paragraph = next((part for part in markdown.split("\n\n") if part.strip()), "")
    text = _plain(paragraph)
    if len(text) <= _MAX_SUMMARY_CHARS:
        return text
    cut = text[: _MAX_SUMMARY_CHARS - 1]
    if " " in cut:
        cut = cut[: cut.rindex(" ")]
    return cut.rstrip(" ,;:.") + "…"


def _slugify(value: str) -> str:
    folded = unicodedata.normalize("NFKD", value or "")
    ascii_only = folded.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", ascii_only).strip("-")


def _humanise(value: str) -> str:
    words = [word for word in re.split(r"[-_\s]+", (value or "").strip()) if word]
    if not words:
        return value or "Foundry pack"
    return " ".join(
        word if any(char.isupper() for char in word) else word.capitalize()
        for word in words
    )


# ── Licences ────────────────────────────────────────────────────────────────


def _licence_from_block(block: Any) -> Licence | None:
    """Map a ``publication``/``source`` block onto a Licence, or None."""
    if not isinstance(block, dict):
        return None
    raw = as_text(block.get("license")) or as_text(block.get("licence"))
    if raw is None:
        return None
    notice = (
        as_text(block.get("title"))
        or as_text(block.get("book"))
        or as_text(block.get("custom"))
    )
    known = _KNOWN_LICENCES.get(raw.upper().replace(" ", "-"))
    if known is not None:
        licence_id, name, url, redistributable = known
        return Licence(
            id=licence_id,
            name=name,
            url=url,
            notice=notice,
            redistributable=redistributable,
        )
    # An unrecognised declaration is kept verbatim rather than dropped: the
    # importer is entitled to see what the pack said, and "unknown whether it
    # may be shared on" is redistributable=None, not False.
    return Licence(id="custom", name=raw, url=None, notice=notice, redistributable=None)


# ── System detection ────────────────────────────────────────────────────────


def _normalise_system_hint(hint: str | None) -> str | None:
    text = as_text(hint)
    if text is None:
        return None
    key = text.strip().lower()
    return _SYSTEM_ALIASES.get(key, key)


def _detect_system(doc: dict) -> str | None:
    """Vote on the game system a single document came from.

    ``_stats.systemId`` is the honest answer when Foundry wrote the file
    (v10+), and ``flags`` is the next best. Everything after that is shape
    evidence, ordered so a signal that only one system can produce comes first.
    """
    stats_id = as_text(dig(doc, "_stats", "systemId"))
    if stats_id in _MAPS:
        return stats_id
    flags = doc.get("flags")
    if isinstance(flags, dict):
        for key in _MAPS:
            if isinstance(flags.get(key), dict) and flags[key]:
                return key

    system = doc.get("system")
    if not isinstance(system, dict):
        return None
    details = system.get("details") if isinstance(system.get("details"), dict) else {}
    traits = system.get("traits") if isinstance(system.get("traits"), dict) else {}
    abilities = (
        system.get("abilities") if isinstance(system.get("abilities"), dict) else {}
    )

    if isinstance(details.get("level"), dict) and "rarity" in traits:
        return "pf2e"
    # Items declare it at the top of `system`, actors under `details`.
    if isinstance(system.get("publication"), dict) or isinstance(
        details.get("publication"), dict
    ):
        return "pf2e"
    if "publicNotes" in details or isinstance(system.get("perception"), dict):
        return "pf2e"
    if any(isinstance(value, dict) and "mod" in value for value in abilities.values()):
        return "pf2e"

    if "cr" in details:
        return "dnd5e"
    if any(
        isinstance(value, dict) and "value" in value for value in abilities.values()
    ):
        return "dnd5e"
    if isinstance(system.get("source"), dict) and (
        "rules" in system["source"] or "book" in system["source"]
    ):
        return "dnd5e"
    return None


def _map_for(system_key: str | None) -> Any:
    return _MAPS.get(system_key or "", generic_map)


# ── Document iteration ──────────────────────────────────────────────────────


def _is_document_entry(info: zipfile.ZipInfo) -> bool:
    if info.is_dir():
        return False
    parts = info.filename.replace("\\", "/").split("/")
    if any(part.startswith(".") or part == "__MACOSX" for part in parts):
        return False
    return parts[-1].lower().endswith(".json")


def _documents_in_blob(label: str, raw: bytes) -> Iterator[tuple[str, dict]]:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AdapterError(
            f"'{label}' is not UTF-8 text ({exc.reason}). Foundry documents are "
            "UTF-8 JSON."
        ) from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AdapterError(
            f"'{label}' is not valid JSON: {exc.msg} (line {exc.lineno}, "
            f"column {exc.colno}). Export it again from Foundry, or remove it "
            "from the pack."
        ) from exc

    if isinstance(payload, dict):
        yield label, payload
        return
    if isinstance(payload, list):
        for index, item in enumerate(payload):
            if not isinstance(item, dict):
                raise AdapterError(
                    f"'{label}' entry {index} is a {type(item).__name__}, not a "
                    "Foundry document object."
                )
            yield label, item
        return
    raise AdapterError(
        f"'{label}' holds a JSON {type(payload).__name__}, not a Foundry document "
        "or an array of documents."
    )


def _iter_zip_documents(path: Path) -> Iterator[tuple[str, dict]]:
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise AdapterError(
            f"'{path.name}' is not a readable zip archive: {exc}"
        ) from exc
    with archive:
        infos = sorted(
            (info for info in archive.infolist() if _is_document_entry(info)),
            key=lambda info: info.filename,
        )
        if not infos:
            raise AdapterError(
                f"'{path.name}' contains no .json files. A Foundry pack is a zip "
                "of document JSON files, one document per file."
            )
        for info in infos:
            if info.file_size > _MAX_ENTRY_BYTES:
                raise AdapterError(
                    f"'{info.filename}' expands to {info.file_size} bytes, over "
                    f"the {_MAX_ENTRY_BYTES // (1024 * 1024)} MiB limit for a "
                    "single document file."
                )
            try:
                with archive.open(info) as handle:
                    raw = handle.read(_MAX_ENTRY_BYTES + 1)
            except (zipfile.BadZipFile, OSError, EOFError) as exc:
                raise AdapterError(
                    f"'{info.filename}' could not be read from the archive: {exc}"
                ) from exc
            if len(raw) > _MAX_ENTRY_BYTES:
                raise AdapterError(
                    f"'{info.filename}' is larger than the "
                    f"{_MAX_ENTRY_BYTES // (1024 * 1024)} MiB limit for a single "
                    "document file."
                )
            yield from _documents_in_blob(info.filename, raw)


def _iter_documents(path: Path) -> Iterator[tuple[str, dict]]:
    """Yield ``(source path, document)`` for every document under *path*."""
    if path.is_dir():
        files = sorted(
            candidate
            for candidate in path.rglob("*.json")
            if candidate.is_file()
            and not any(part.startswith(".") for part in candidate.parts)
        )
        if not files:
            raise AdapterError(
                f"No .json files were found in '{path.name}'. A Foundry pack is a "
                "folder of document JSON files, one document per file."
            )
        for candidate in files:
            yield from _documents_in_blob(
                candidate.relative_to(path).as_posix(), candidate.read_bytes()
            )
        return

    if zipfile.is_zipfile(path):
        yield from _iter_zip_documents(path)
        return

    if path.suffix.lower() == ".zip":
        raise AdapterError(
            f"'{path.name}' is named like a zip but is not a readable zip archive."
        )
    yield from _documents_in_blob(path.name, path.read_bytes())


# ── Rendering ───────────────────────────────────────────────────────────────


def _render_row(row: dict) -> str:
    name = as_text(row.get("name"))
    line = f"**{name}**" if name else ""
    meta = as_text(row.get("meta"))
    if meta:
        line = f"{line} {meta}".strip()
    detail = as_text(row.get("detail"))
    if detail:
        line = f"{line}, {detail}" if line else detail
    body = _html_to_md(row.get("html") or "")
    if body:
        return f"{line}\n\n{body}" if line else body
    return line


def _render_body(intro: str, sections: list[tuple[str, list[dict]]]) -> str:
    parts = [intro] if intro else []
    for heading, rows in sections:
        rendered = [_render_row(row) for row in rows]
        rendered = [row for row in rendered if row]
        if not rendered:
            continue
        parts.append(f"## {heading}")
        parts.extend(rendered)
    return _collapse("\n\n".join(part for part in parts if part))


# ── The adapter ─────────────────────────────────────────────────────────────


class FoundryAdapter:
    """Reads Foundry VTT document JSON (a folder, a zip, or a JSON array)."""

    format_id = "foundry"
    display_name = "Foundry VTT"
    extensions = (".json", ".zip")

    # ── sniff ───────────────────────────────────────────────────────────────

    def sniff(self, filename: str, head: bytes) -> bool:
        """Cheap: does this look like Foundry document JSON? Never raises."""
        try:
            name = (filename or "").lower()
            raw = head or b""
            if name.endswith(".zip") or raw[:4] == b"PK\x03\x04":
                return _sniff_zip(raw)
            if name.endswith(".json"):
                return _sniff_json(raw)
            return False
        except Exception:  # sniffing must never raise — the caller tries others
            return False

    # ── read ────────────────────────────────────────────────────────────────

    def read(
        self, path: Path, *, system_hint: str | None = None
    ) -> tuple[PackMeta, Iterator[NormalizedRecord]]:
        path = Path(path)
        if not path.exists():
            raise AdapterError(f"'{path.name}' does not exist.")

        if path.is_dir():
            container = "directory"
            stem = path.name
        else:
            container = "zip" if zipfile.is_zipfile(path) else "file"
            stem = path.stem

        # Pass 1: vote on the system and count licences without keeping a
        # single document alive past the loop body.
        systems: Counter[str] = Counter()
        licences: Counter[Licence] = Counter()
        documents = 0
        for _label, doc in _iter_documents(path):
            documents += 1
            vote = _detect_system(doc)
            if vote is not None:
                systems[vote] += 1
            licence = _licence_from_block(_licence_block(doc, vote))
            if licence is not None:
                licences[licence] += 1

        if documents == 0:
            raise AdapterError(
                f"'{path.name}' contains no Foundry documents. Export a compendium "
                "from Foundry and upload the folder, a zip of it, or the JSON array."
            )

        system_key = _normalise_system_hint(system_hint)
        if system_key is None and systems:
            system_key = systems.most_common(1)[0][0]

        meta = PackMeta(
            key=_slugify(stem) or "foundry-pack",
            name=_humanise(stem),
            version=None,
            system_key=system_key,
            publisher=None,
            description=None,
            language="en",
            licence=licences.most_common(1)[0][0] if licences else None,
            source_format=self.format_id,
            extra={
                "container": container,
                "documents": documents,
                "detected_systems": dict(systems),
                "system_hint": _normalise_system_hint(system_hint),
            },
        )
        return meta, self._iter_records(path, system_key)

    # ── records ─────────────────────────────────────────────────────────────

    def _iter_records(
        self, path: Path, system_key: str | None
    ) -> Iterator[NormalizedRecord]:
        mapping = _map_for(system_key)
        for label, doc in _iter_documents(path):
            yield from _records_for_document(doc, label, mapping)


def _licence_block(doc: dict, system_key: str | None) -> dict | None:
    return _map_for(system_key).licence_block(doc)


def _records_for_document(
    doc: dict, label: str, mapping: Any
) -> Iterator[NormalizedRecord]:
    pages = doc.get("pages")
    if isinstance(pages, list) and pages:
        yield from _journal_records(doc, pages, label)
        return
    yield _document_record(doc, label, mapping)


def _document_record(doc: dict, label: str, mapping: Any) -> NormalizedRecord:
    kind = mapping.kind_for(doc)
    name = as_text(doc.get("name")) or "Untitled"
    doc_id = as_text(doc.get("_id"))
    slug = _slugify(name) or _slugify(doc_id or "") or "entry"

    intro = _html_to_md(mapping.description_html(doc, kind))
    body_md = _render_body(intro, mapping.body_sections(doc, kind))

    values = mapping.stats_values(doc, kind)
    stats = None
    if values and mapping.SYSTEM_KEY:
        stats = {
            "system": mapping.SYSTEM_KEY,
            "schema_version": SCHEMA_VERSION,
            "values": values,
        }

    extra = mapping.extra(doc, kind)
    image = as_text(doc.get("img"))
    if image:
        extra["img"] = image

    return NormalizedRecord(
        kind=kind,
        slug=slug,
        name=name,
        level=mapping.level(doc, kind),
        traits=mapping.traits(doc, kind),
        summary=_summarise(intro or body_md),
        body_md=body_md,
        stats=stats,
        extra=extra,
        source_ref={"format": "foundry", "id": doc_id, "path": label},
        licence=_licence_from_block(mapping.licence_block(doc)),
    )


def _journal_records(doc: dict, pages: list, label: str) -> Iterator[NormalizedRecord]:
    """One ``rule`` record per journal page.

    A JournalEntry has no ``type`` and no ``system`` block — the text lives on
    its pages — so it never reaches a system map. Splitting per page is what
    makes a rules journal searchable at all: the pages are the rules, the entry
    is only their binder.
    """
    journal_name = as_text(doc.get("name")) or "Journal"
    journal_slug = _slugify(journal_name) or "journal"
    journal_id = as_text(doc.get("_id"))

    for index, page in enumerate(pages):
        if not isinstance(page, dict):
            continue
        page_name = as_text(page.get("name")) or f"{journal_name} page {index + 1}"
        page_slug = _slugify(page_name) or f"page-{index + 1}"
        slug = (
            page_slug
            if page_slug.startswith(journal_slug)
            else f"{journal_slug}-{page_slug}"
        )
        body_md = _html_to_md(as_text(dig(page, "text", "content")) or "")
        yield NormalizedRecord(
            kind="rule",
            slug=slug,
            name=page_name,
            level=None,
            traits=[],
            summary=_summarise(body_md),
            body_md=body_md,
            stats=None,
            extra={
                "foundry_type": "journal",
                "journal": journal_name,
                "page_type": as_text(page.get("type")),
            },
            source_ref={
                "format": "foundry",
                "id": as_text(page.get("_id")) or journal_id,
                "path": label,
                "parent_id": journal_id,
            },
            licence=None,
        )


# ── sniff helpers ───────────────────────────────────────────────────────────


def _sniff_json(head: bytes) -> bool:
    text = head.decode("utf-8", errors="replace").lstrip("﻿").lstrip()
    if not text.startswith(("{", "[")):
        return False
    return '"system"' in text and ('"_id"' in text or '"name"' in text)


def _sniff_zip(head: bytes) -> bool:
    """Answer from the head bytes alone — the whole file is rarely present."""
    try:
        with zipfile.ZipFile(io.BytesIO(head)) as archive:
            names = [info for info in archive.infolist() if _is_document_entry(info)]
            if not names:
                return False
            with archive.open(names[0]) as handle:
                return _sniff_json(handle.read(8192))
    except Exception:
        pass
    # Truncated head: the local file header of the first entry sits at byte 0
    # and carries its name in the clear, which is enough to recognise a pack.
    return _first_zip_entry_name(head, ".json") is not None


def _first_zip_entry_name(head: bytes, suffix: str) -> str | None:
    if len(head) < 30 or head[:4] != b"PK\x03\x04":
        return None
    name_length = int.from_bytes(head[26:28], "little")
    if name_length <= 0 or 30 + name_length > len(head):
        return None
    try:
        name = head[30 : 30 + name_length].decode("utf-8")
    except UnicodeDecodeError:
        return None
    return name if name.lower().endswith(suffix) else None
