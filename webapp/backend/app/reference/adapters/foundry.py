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

**Descriptions are sanitised here as well as in the pipeline.** HTML goes
through ``app.reference.sanitize`` on the way out of this module, after a
Foundry-specific pass that turns ``@UUID[...]{Label}`` enrichers back into
readable text. The import pipeline sanitises again before writing the row —
that is its job, not a reason for an adapter to hand it unsafe text.
"""

from __future__ import annotations

import io
import json
import logging
import re
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterator

from app.reference.adapters.base import (
    AdapterError,
    Licence,
    NormalizedRecord,
    PackMeta,
    check_archive,
)
from app.reference.adapters.foundry_maps import dnd5e as dnd5e_map
from app.reference.adapters.foundry_maps import generic as generic_map
from app.reference.adapters.foundry_maps import pf2e as pf2e_map
from app.reference.adapters.foundry_maps.common import as_text, dig
from app.reference.sanitize import (
    cap_raw,
    sanitize_markdown,
    sanitize_summary,
    too_deep,
)
from app.reference.slugs import slugify

logger = logging.getLogger(__name__)

# The stat-envelope version this adapter writes. The built-in schemas are v1
# (app/game_systems/*/schema_v1.json); the import pipeline is free to re-stamp
# it from the active schema row, which is the only place that truly knows.
SCHEMA_VERSION = 1

# Per-entry decompression ceiling. The pipeline caps the *upload* at 50 MiB;
# without this a small zip could still expand to gigabytes.
_MAX_ENTRY_BYTES = 32 * 1024 * 1024

#: Adapter-side warnings kept in ``PackMeta.extra["warnings"]``. Deliberately
#: well under the pipeline's own cap (``import_service.MAX_WARNINGS``, 200):
#: these are one class of problem, and a pack that produces fifty of them has
#: said everything it has to say.
MAX_WARNINGS = 50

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

# Foundry text enrichers — @UUID[…]{Label}, @Check[fortitude|dc:26|basic:true],
# @Damage[(4d6)[fire]], @Template[emanation|distance:30] — and inline rolls,
# [[/r 1d20+17]]{+17}. Brackets nest, so the spans are read by counting rather
# than matched by a regex; these only find where one starts.
_ENRICHER_HEAD = re.compile(r"@([A-Za-z]+)\[")
_INLINE_ROLL = re.compile(r"\[\[(.{0,500}?)\]\](?!\])(?:\{(.{0,500}?)\})?", re.S)
# Cheap test for "worth parsing": see ``_is_gm_only``.
_GM_ONLY_MARK = re.compile(r"(?i)\bsecret\b|data-visibility")
_TAG = re.compile(r"<[^<>]*>")
_DAMAGE_TYPE = re.compile(r"\[([^\[\]]*)\]")
_ROLL_COMMAND = re.compile(r"^/(?:[a-z]+)\s+")
_ROLL_COMMENT = re.compile(r"#.*$")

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


# ── Text ────────────────────────────────────────────────────────────────────


def _closers(text: str, opener: str, closer: str) -> dict[int, int]:
    """Where each *opener* in *text* is closed; an unclosed one is not there.

    Counting is not optional here: Foundry nests brackets, and
    ``@Damage[(4d6)[fire]]`` defeats any non-greedy regex. Counted once for the
    whole text, so a run of brackets nobody closes costs one pass and not one
    pass each (#1738).
    """
    open_at: list[int] = []
    closed: dict[int, int] = {}
    for match in re.finditer(f"[{re.escape(opener + closer)}]", text):
        if match.group() == opener:
            open_at.append(match.start())
        elif open_at:
            closed[open_at.pop()] = match.start()
    return closed


def _clean_formula(inner: str) -> str:
    """``(2d6)[fire]`` → ``2d6 fire``; ``1d20+17`` → ``1d20+17``."""
    text = _DAMAGE_TYPE.sub(lambda match: f" {match.group(1)}", inner)
    return " ".join(text.replace("(", "").replace(")", "").split())


def _enricher_text(name: str, inner: str) -> str:
    """What an *unlabelled* enricher should read as in prose.

    Most PF2e ability text is made of these, so rendering them as their
    arguments — "fortitude, dc:26, basic:true" — turns every stat block into
    something that reads like a config file. Each form has a phrasing the book
    itself uses; anything unrecognised falls back to its first argument, which
    is the part a reader would have wanted.
    """
    parts = [part.strip() for part in inner.split("|") if part.strip()]
    if not parts:
        return ""
    if name == "UUID":
        # Compendium.pf2e.conditionitems.Item.Frightened → Frightened
        return parts[0].rsplit(".", 1)[-1].replace("-", " ").strip()
    if name == "Check":
        options = {
            key.strip().lower(): value.strip()
            for key, _, value in (part.partition(":") for part in parts[1:])
            if value
        }
        statistic = parts[0]
        # Pre-remaster packs write the statistic as `type:will`.
        if ":" in statistic:
            key, _, value = statistic.partition(":")
            if key.strip().lower() == "type":
                statistic = value.strip()
        dc = options.get("dc")
        if statistic.lower() == "flat":
            return f"DC {dc} flat check" if dc else "flat check"
        label = statistic.replace("-", " ").title()
        basic = "basic " if options.get("basic", "").lower() == "true" else ""
        return f"DC {dc} {basic}{label}" if dc else f"{basic}{label}"
    if name in ("Damage", "Healing"):
        return _clean_formula(parts[0])
    if name == "Template":
        distance = next(
            (
                part.partition(":")[2]
                for part in parts[1:]
                if part.lower().startswith("distance:")
            ),
            "",
        )
        return f"{distance}-foot {parts[0]}" if distance else parts[0]
    return _clean_formula(parts[0])


def _strip_enrichers(html: str) -> str:
    """Replace Foundry enrichers and inline rolls with their plain reading.

    Runs *before* the shared sanitiser, on the raw HTML, for two reasons: the
    enrichers are plain text carrying no markup of their own, and markdownify
    escapes ``[`` — so after conversion the brackets this reads are no longer
    there to read.

    An explicit label always wins: ``@UUID[…]{Dazzled}`` is what the author
    chose to call it, and no amount of inference beats that.
    """
    out: list[str] = []
    index = 0
    if _ENRICHER_HEAD.search(html):
        brackets = _closers(html, "[", "]")
        braces = _closers(html, "{", "}")
    while index < len(html):
        match = _ENRICHER_HEAD.search(html, index)
        if match is None:
            out.append(html[index:])
            break
        out.append(html[index : match.start()])
        end = brackets.get(match.end() - 1)
        if end is None:
            # An unterminated `@Word[` — leave it as written rather than
            # swallowing the rest of the description.
            out.append(html[match.start() : match.end()])
            index = match.end()
            continue
        inner, after = html[match.end() : end], end + 1
        label = None
        if after in braces:
            label = html[after + 1 : braces[after]]
            after = braces[after] + 1
        out.append(
            label if label is not None else _enricher_text(match.group(1), inner)
        )
        index = after

    def _roll(match: re.Match[str]) -> str:
        label = match.group(2)
        if label:
            return label
        formula = _ROLL_COMMENT.sub("", match.group(1))
        return _clean_formula(_ROLL_COMMAND.sub("", formula.strip()))

    return _INLINE_ROLL.sub(_roll, "".join(out))


def _is_gm_only(tag: Any) -> bool:
    """Foundry's own two marks: a secret block that has not been revealed, and
    the pf2e system's ``data-visibility``."""
    classes = tag.get("class") or []
    if "secret" in classes and "revealed" not in classes:
        return True
    visibility = tag.get("data-visibility")
    return visibility is not None and visibility.strip().lower() not in ("", "all")


def _remove_gm_only(html: str, hidden: list[int]) -> str:
    """*html* without what Foundry shows only to a GM (#1737).

    A record is one text for everyone who may read it, and the sanitiser drops
    the attributes that carried the mark, so this is the last point at which the
    difference can be seen. *hidden* gets one entry per block left out.
    """
    if not _GM_ONLY_MARK.search(html):
        return html
    if too_deep(html):
        hidden.append(1)
        return ""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    found = soup.find_all(_is_gm_only)
    if not found:
        return html
    for tag in found:
        tag.extract()
    hidden.append(len(found))
    return str(soup)


def _drop_gm_notes(node: dict, hidden: list[int]) -> None:
    """Take a system's own GM fields out of *node*: PF2e's ``privateNotes``, and
    the ``gm`` half of a ``{"value", "gm"}`` description."""
    names = ["privateNotes"]
    if "value" in node:
        names.append("gm")
    for name in names:
        if isinstance(node.get(name), str) and _TAG.sub("", node.pop(name)).strip():
            hidden.append(1)


def _without_gm_text(doc: dict, hidden: list[int]) -> None:
    """Clean every string of *doc* in place, before a system map reads it.

    A map copies most of ``system`` into the record as it stands, so cleaning
    only the text that becomes the body would leave the rest beside it.
    """
    waiting: list[Any] = [doc]
    while waiting:
        node = waiting.pop()
        if isinstance(node, dict):
            _drop_gm_notes(node, hidden)
            places = list(node.items())
        else:
            places = list(enumerate(node))
        for place, value in places:
            if isinstance(value, (dict, list)):
                waiting.append(value)
            elif isinstance(value, str) and _GM_ONLY_MARK.search(value):
                node[place] = _remove_gm_only(cap_raw(value)[0], hidden)


def _to_markdown(html: str, hidden: list[int]) -> str:
    """GM-only blocks and Foundry enrichers out, then ``app.reference.sanitize``.

    ``sanitize.sanitize_markdown`` — not ``sanitize.to_markdown``, which is
    markdownify alone without the nh3 allowlist in front of it. Descriptions
    are third-party HTML and this is the point at which a ``<script>`` in one
    stops existing; the import pipeline sanitises again on the way to the row,
    but an adapter should not be the reason that second pass matters.
    """
    if not isinstance(html, str) or not html.strip():
        return ""
    html, _ = cap_raw(html)
    return _collapse(sanitize_markdown(_strip_enrichers(_remove_gm_only(html, hidden))))


def _collapse(markdown: str) -> str:
    """Layout only: trailing spaces off, never more than one blank line."""
    lines = [line.rstrip() for line in markdown.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _summarise(markdown: str) -> str:
    """One line from the *first paragraph*, capped by the shared sanitiser.

    Deliberately not ``sanitize_summary`` over the whole body: that flattens
    everything into one line and would fill a creature's summary with the
    first two hundred characters of its strikes table. The opening paragraph
    is the description someone wrote.
    """
    paragraph = next((part for part in markdown.split("\n\n") if part.strip()), "")
    return sanitize_summary(paragraph)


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
        # #781: zipfile's own message is the library's, not the importer's.
        logger.warning("foundry: %r is not a readable zip: %s", path.name, exc)
        raise AdapterError(
            f"'{path.name}' is not a readable zip archive. Check the export "
            "finished and try uploading it again."
        ) from exc
    with archive:
        check_archive(archive, path.name)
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
                # #781: as above, the caught exception's text is the
                # library's — log it, keep the sentence about the file.
                logger.warning(
                    "foundry: %r could not be read from %r: %s",
                    info.filename,
                    path.name,
                    exc,
                )
                raise AdapterError(
                    f"'{info.filename}' could not be read from the archive. "
                    "The zip may be truncated or corrupted — try re-exporting it."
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
            and not any(
                part.startswith(".") for part in candidate.relative_to(path).parts
            )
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


def _render_row(row: dict, hidden: list[int]) -> str:
    name = as_text(row.get("name"))
    line = f"**{name}**" if name else ""
    meta = as_text(row.get("meta"))
    if meta:
        line = f"{line} {meta}".strip()
    detail = as_text(row.get("detail"))
    if detail:
        line = f"{line}, {detail}" if line else detail
    body = _to_markdown(row.get("html") or "", hidden)
    if body:
        return f"{line}\n\n{body}" if line else body
    return line


def _render_body(
    intro: str, sections: list[tuple[str, list[dict]]], hidden: list[int]
) -> str:
    parts = [intro] if intro else []
    for heading, rows in sections:
        rendered = [_render_row(row, hidden) for row in rows]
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
            if not name or "." not in name:
                # A URL with no extension; judge it on shape, as the native
                # adapter does, rather than refusing everything fetched by URL.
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

        hint = _normalise_system_hint(system_hint)
        system_key = hint
        if system_key is None and systems:
            system_key = systems.most_common(1)[0][0]

        # One list, shared with the record generator: `read` fills in what the
        # scan learned, the iterator appends what each document costs, and the
        # pipeline reads it after draining. Appending through `meta.extra` is
        # why the list is built here rather than returned separately — PackMeta
        # is frozen, but the dict it holds is not.
        warnings: list[str] = []
        _pack_warnings(warnings, hint=hint, systems=systems, documents=documents)

        meta = PackMeta(
            key=slugify(stem, fallback="foundry-pack"),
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
                "system_hint": hint,
                "warnings": warnings,
            },
        )
        return meta, self._iter_records(path, system_key, warnings)

    # ── records ─────────────────────────────────────────────────────────────

    def _iter_records(
        self, path: Path, system_key: str | None, warnings: list[str]
    ) -> Iterator[NormalizedRecord]:
        mapping = _map_for(system_key)
        # How many GM-only blocks each document gave up.
        hidden: list[int] = []
        for label, doc in _iter_documents(path):
            yield from _records_for_document(doc, label, mapping, warnings, hidden)
        if hidden:
            count = sum(hidden)
            _warn(
                warnings,
                f"{count} {'block' if count == 1 else 'blocks'} of text that "
                "Foundry shows only to the GM "
                f"{'was' if count == 1 else 'were'} left out, because everyone "
                "who can read an entry sees all of it.",
            )


def _pack_warnings(
    warnings: list[str], *, hint: str | None, systems: Counter[str], documents: int
) -> None:
    """Say what the whole-pack scan found that a person would want to know."""
    if hint is None and not systems:
        _warn(
            warnings,
            f"No Foundry game system could be identified, so all {documents} "
            "documents import as text with no stats. Choose the system "
            "explicitly if you know it.",
        )
    elif len(systems) > 1:
        seen = ", ".join(f"{key}: {count}" for key, count in systems.most_common())
        _warn(
            warnings,
            f"This pack mixes game systems ({seen}); all of it was read with "
            f"the {hint or systems.most_common(1)[0][0]} map.",
        )
    elif hint is not None and systems and hint not in systems:
        _warn(
            warnings,
            f"Imported as {hint} because that is what was asked for, but the "
            f"documents look like {systems.most_common(1)[0][0]}.",
        )


def _warn(warnings: list[str], message: str) -> None:
    """Append *message*, keeping the list to a length a person can read."""
    if len(warnings) < MAX_WARNINGS:
        warnings.append(message)
    elif len(warnings) == MAX_WARNINGS:
        warnings.append(f"More than {MAX_WARNINGS} warnings; the rest were not listed.")


def _licence_block(doc: dict, system_key: str | None) -> dict | None:
    return _map_for(system_key).licence_block(doc)


def _records_for_document(
    doc: dict, label: str, mapping: Any, warnings: list[str], hidden: list[int]
) -> Iterator[NormalizedRecord]:
    pages = doc.get("pages")
    if isinstance(pages, list) and pages:
        yield from _journal_records(doc, pages, label, warnings, hidden)
        return
    yield _document_record(doc, label, mapping, warnings, hidden)


def _document_record(
    doc: dict, label: str, mapping: Any, warnings: list[str], hidden: list[int]
) -> NormalizedRecord:
    _without_gm_text(doc, hidden)
    kind = mapping.kind_for(doc)
    name = as_text(doc.get("name"))
    doc_id = as_text(doc.get("_id"))
    if name is None:
        name = "Untitled"
        _warn(warnings, f"'{label}' has no name; imported as 'Untitled'.")
    slug = slugify(name, fallback=slugify(doc_id, fallback="entry"))

    intro = _to_markdown(mapping.description_html(doc, kind), hidden)
    body_md = _render_body(intro, mapping.body_sections(doc, kind), hidden)

    values = mapping.stats_values(doc, kind)
    stats = None
    if values and mapping.SYSTEM_KEY:
        stats = {
            "system": mapping.SYSTEM_KEY,
            "schema_version": SCHEMA_VERSION,
            "values": values,
        }

    # Lane 11 (contract §3.3): a map that knows its system's shapes fills the
    # structured fields the sheet definitions read; the others leave them
    # empty and the record imports exactly as before.
    fields_for = getattr(mapping, "fields", None)
    fields = fields_for(doc, kind, description=intro) if fields_for else {}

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
        fields=fields,
    )


def _journal_records(
    doc: dict, pages: list, label: str, warnings: list[str], hidden: list[int]
) -> Iterator[NormalizedRecord]:
    """One ``rule`` record per journal page.

    A JournalEntry has no ``type`` and no ``system`` block — the text lives on
    its pages — so it never reaches a system map. Splitting per page is what
    makes a rules journal searchable at all: the pages are the rules, the entry
    is only their binder.
    """
    journal_name = as_text(doc.get("name")) or "Journal"
    journal_slug = slugify(journal_name, fallback="journal")
    journal_id = as_text(doc.get("_id"))

    for index, page in enumerate(pages):
        if not isinstance(page, dict):
            _warn(
                warnings,
                f"'{label}' page {index + 1} is not an object; it was skipped.",
            )
            continue
        page_name = as_text(page.get("name")) or f"{journal_name} page {index + 1}"
        page_slug = slugify(page_name, fallback=f"page-{index + 1}")
        slug = (
            page_slug
            if page_slug.startswith(journal_slug)
            else slugify(f"{journal_slug}-{page_slug}")
        )
        body_md = _to_markdown(as_text(dig(page, "text", "content")) or "", hidden)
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


adapter = FoundryAdapter()
