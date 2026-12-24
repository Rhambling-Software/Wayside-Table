"""Dungeon Master's Vault / OrcPub2 ``.orcbrew`` → normalised records (#553).

An ``.orcbrew`` export is EDN (Clojure's data notation): one map whose keys are
namespaced keywords naming a content type — ``:orcpub.dnd.e5/monsters``,
``:orcpub.dnd.e5/spells``, ``:orcpub.dnd.e5/magic-items`` — each mapping an id
keyword to an entity map.

Two things shape this adapter:

*Real exports vary.* The format has no schema and no version marker; it is
whatever the site wrote on the day, plus whatever hand edits an author made
since. So the only conditions that raise ``AdapterError`` are "this is not EDN"
and "this EDN is not a map". Everything below that — an unknown content type, an
entity that is not a map, a number that is a sentence — becomes a warning and
either an ``other`` record or a missing field. A homebrew pack that imports 340
of its 341 monsters with one warning is a far better outcome for the person who
uploaded it than a rejected file.

*The pack identity lives in the entities, not in a header.* There is no ``_meta``
equivalent; each entity carries ``:option-pack``, the name of the homebrew pack
it belongs to. The pack name is therefore the modal ``:option-pack`` value, with
the filename as the fallback.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from fractions import Fraction
from pathlib import Path
from typing import Any, Iterator

from app.reference import sanitize
from app.reference.adapters.base import (
    AdapterError,
    Licence,
    NormalizedRecord,
    PackMeta,
)
from app.reference.slugs import slugify

logger = logging.getLogger(__name__)

try:  # pragma: no cover - exercised only on an install without the extra
    import edn_format
except ImportError:  # pragma: no cover
    edn_format = None


def _markdown(value: object) -> str:
    """Source text → safe Markdown, through the pipeline's own sanitiser.

    ``.orcbrew`` descriptions are plain prose in the ordinary case, but they are
    free text a homebrew author typed, so they are cleaned like anything else.

    ``sanitize_markdown`` and not ``sanitize.to_markdown``: the latter is only
    the markdownify half, so on its own it would run a converter over
    unsanitised HTML — the exact hole ``nh3.clean`` is there to close — and
    would mangle the plain prose that a description usually is.
    """
    if value is None:
        return ""
    return sanitize.sanitize_markdown(value if isinstance(value, str) else str(value))


def _plain(value: object) -> str:
    """*value* as one line of safe plain text — names, keywords, short scalars.

    Note the 200-character cap that comes with ``sanitize_summary``: a long
    ``:senses`` or ``:languages`` line arrives elided. That is the right trade
    for a facet; the complete text is still in ``extra``.
    """
    if value is None:
        return ""
    return sanitize.sanitize_summary(value if isinstance(value, str) else str(value))


def _summary(value: object) -> str:
    """A record summary: one line of plain text, at most 200 characters."""
    return _plain(value)


_KIND_BY_TYPE: dict[str, str] = {
    "monsters": "creature",
    "spells": "spell",
    "magic-items": "item",
    "magicitems": "item",
    "items": "item",
    "weapons": "item",
    "armor": "item",
    "feats": "feat",
    "classes": "class",
    "subclasses": "class",
    "backgrounds": "background",
    "races": "other",
    "subraces": "other",
    "selections": "other",
    "languages": "other",
    "invocations": "other",
    "encounters": "other",
}

_UNKNOWN_LICENCE = Licence(
    id=None, name=None, url=None, notice=None, redistributable=None
)

_SIZES = {
    "tiny": "Tiny",
    "small": "Small",
    "medium": "Medium",
    "large": "Large",
    "huge": "Huge",
    "gargantuan": "Gargantuan",
}

# `(entity key, heading)` for the Markdown sections built after the description.
_MONSTER_SECTIONS: tuple[tuple[str, str], ...] = (
    ("traits", "Traits"),
    ("actions", "Actions"),
    ("bonus-actions", "Bonus Actions"),
    ("reactions", "Reactions"),
    ("legendary-actions", "Legendary Actions"),
    ("lair-actions", "Lair Actions"),
    ("regional-effects", "Regional Effects"),
)

# Rendered as a bullet list above the sections; not part of the stat schema.
_MONSTER_DETAILS: tuple[tuple[str, str], ...] = (
    ("saving-throws", "Saving Throws"),
    ("skills", "Skills"),
    ("damage-resistances", "Damage Resistances"),
    ("damage-immunities", "Damage Immunities"),
    ("damage-vulnerabilities", "Damage Vulnerabilities"),
    ("condition-immunities", "Condition Immunities"),
    ("senses", "Senses"),
    ("languages", "Languages"),
)

_MONSTER_CONSUMED = frozenset(
    {
        "name",
        "option-pack",
        "size",
        "type",
        "subtype",
        "alignment",
        "armor-class",
        "armor-class-from",
        "hit-points",
        "speed",
        "str",
        "dex",
        "con",
        "int",
        "wis",
        "cha",
        "challenge",
        "description",
        *(key for key, _ in _MONSTER_SECTIONS),
        *(key for key, _ in _MONSTER_DETAILS),
    }
)

_SPELL_CONSUMED = frozenset(
    {
        "name",
        "option-pack",
        "level",
        "school",
        "casting-time",
        "range",
        "duration",
        "components",
        "ritual",
        "description",
    }
)

_ITEM_CONSUMED = frozenset(
    {
        "name",
        "option-pack",
        "type",
        "item-subtype",
        "rarity",
        "attunement",
        "description",
    }
)

_GENERIC_CONSUMED = frozenset({"name", "option-pack", "description"})


# ── EDN → plain Python ───────────────────────────────────────────────────────


def _edn_to_python(value: Any, depth: int = 0) -> Any:
    """Convert ``edn_format``'s immutable types to plain JSON-able Python.

    Keywords and symbols become their (namespaced) name, ratios become floats,
    sets and vectors become lists, maps become dicts with string keys. Anything
    unrecognised becomes its ``str``, because a record that keeps an odd value as
    text is more useful than one that drops it.
    """
    if depth > 32:
        return None
    if value is None or isinstance(value, (bool, int, float)):
        return value
    # `Char` subclasses `str`, so this covers it too.
    if isinstance(value, str):
        return str(value)
    if isinstance(value, Fraction):
        return float(value)
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", "replace")
    # Keyword / Symbol: `edn_format`'s own scalar types, identified by `.name`
    # rather than by import so a version bump cannot silently change behaviour.
    name = getattr(value, "name", None)
    if isinstance(name, str) and not isinstance(value, (Mapping, Sequence)):
        return name
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        for key, item in value.items():
            converted_key = _edn_to_python(key, depth + 1)
            if not isinstance(converted_key, str):
                converted_key = str(converted_key)
            out[converted_key] = _edn_to_python(item, depth + 1)
        return out
    if isinstance(value, (list, tuple, set, frozenset)) or (
        isinstance(value, Sequence) and not isinstance(value, str)
    ):
        return [_edn_to_python(item, depth + 1) for item in value]
    return str(value)


def _sources(data: dict) -> list[tuple[str | None, dict]]:
    """The file's content-type maps, each with the name of its source.

    One pack's export is a map of content types. An export of everything is a
    map of such maps, by the name each source was given. Its keys are the
    names people typed, so reading them as content types filed every spell and
    monster as one shapeless entry (#1744).
    """
    if data and all(
        isinstance(value, dict) and any(str(key).startswith("orcpub.") for key in value)
        for value in data.values()
    ):
        return list(data.items())
    return [(None, data)]


def _local_name(key: str) -> str:
    """``"orcpub.dnd.e5/magic-items"`` → ``"magic-items"``."""
    return key.rsplit("/", 1)[-1].lstrip(":").strip().lower()


# ── Coercions (strict on purpose — see `_int_field`) ─────────────────────────

_INT_RE = re.compile(r"[+-]?\d+")


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        match = _INT_RE.fullmatch(value.strip())
        if match:
            return int(match.group(0))
    return None


def _as_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        fraction = re.fullmatch(r"([+-]?\d+)\s*/\s*(\d+)", text)
        if fraction:
            denominator = int(fraction.group(2))
            return int(fraction.group(1)) / denominator if denominator else None
        try:
            return float(text)
        except ValueError:
            return None
    return None


_CR_FRACTIONS = {0.0: "0", 0.125: "1/8", 0.25: "1/4", 0.5: "1/2"}


def _cr_text(value: float) -> str:
    if value in _CR_FRACTIONS:
        return _CR_FRACTIONS[value]
    if float(value).is_integer():
        return str(int(value))
    return str(value)


def _text(value: Any) -> str | None:
    """A short scalar as display text: strings, keywords, numbers, or a joined list."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "yes" if value else None
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        parts = [p for p in (_text(item) for item in value) if p]
        return ", ".join(parts) or None
    if isinstance(value, dict):
        parts = [f"{k} {v}" for k, v in ((k, _text(v)) for k, v in value.items()) if v]
        return ", ".join(parts) or None
    return _plain(value) or None


def _titled(value: Any) -> str | None:
    text = _text(value)
    if not text:
        return None
    return text.replace("-", " ").strip()


def _dedupe(values: Sequence[str | None]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        if not value:
            continue
        text = str(value).strip()
        if text and text.lower() not in seen:
            seen.add(text.lower())
            out.append(text)
    return out


# ── Markdown building ────────────────────────────────────────────────────────


def _paragraph(value: Any) -> str:
    if isinstance(value, list):
        return "\n\n".join(p for p in (_paragraph(item) for item in value) if p)
    if isinstance(value, dict):
        name = value.get("name")
        body = _paragraph(value.get("description") or value.get("text") or "")
        if name and body:
            return f"**{_plain(name)}.** {body}"
        return body or (f"**{_plain(name)}.**" if name else "")
    return _markdown(value)


def _named_entries(value: Any) -> list[str]:
    """``[{:name … :description …}, …]`` → one bold-lead paragraph each.

    Also accepts a bare string (some exports collapse a section to prose) and a
    map of name → description (some exports key by name instead of listing).
    """
    if value is None:
        return []
    if isinstance(value, str):
        text = _markdown(value)
        return [text] if text else []
    if isinstance(value, dict):
        # `{:description "…" :actions [...]}` — the legendary-actions shape.
        if "actions" in value or ("description" in value and "name" not in value):
            blocks = []
            lead = _markdown(value.get("description"))
            if lead:
                blocks.append(lead)
            blocks.extend(_named_entries(value.get("actions")))
            return blocks
        return [b for b in (_paragraph(value),) if b]
    if isinstance(value, list):
        return [b for b in (_paragraph(item) for item in value) if b]
    text = _markdown(value)
    return [text] if text else []


# ── The adapter ──────────────────────────────────────────────────────────────


class OrcbrewAdapter:
    """Reads a Dungeon Master's Vault / OrcPub2 ``.orcbrew`` (EDN) export."""

    format_id = "orcbrew"
    display_name = "Dungeon Master's Vault homebrew (.orcbrew)"
    extensions = (".orcbrew",)

    def sniff(self, filename: str, head: bytes) -> bool:
        name = (filename or "").lower()
        if name.endswith((".json", ".qbpack", ".zip", ".csv")):
            return False
        try:
            text = head.decode("utf-8", "replace")
        except Exception:  # pragma: no cover - decode with "replace" cannot raise
            return False
        stripped = text.lstrip("﻿ \t\r\n")
        if name.endswith(".orcbrew"):
            # Trust the extension, but not on something that is plainly not EDN.
            return stripped.startswith("{") or stripped.startswith(";")
        # An `.edn`/`.txt` export still identifies itself by its namespace.
        return stripped.startswith("{") and ":orcpub" in text

    def read(
        self, path: Path, *, system_hint: str | None = None
    ) -> tuple[PackMeta, Iterator[NormalizedRecord]]:
        """Parse a ``.orcbrew`` EDN export.

        ``system_hint`` is ignored: the format is D&D 5e by construction (every
        content-type key is namespaced ``orcpub.dnd.e5``), so honouring a hint
        would only let a mis-click file 5e monsters under PF2e.

        Warnings are collected in ``meta.extra["warnings"]``, which is the same
        list object the record iterator appends to. It is therefore only
        complete once the iterator has been drained — read it after the walk,
        not before. (``self.warnings`` is the same list, for convenience in a
        single-threaded caller.)
        """
        if edn_format is None:  # pragma: no cover
            raise AdapterError(
                "Reading .orcbrew files needs the 'edn_format' package, which is "
                "not installed on this server."
            )
        path = Path(path)
        try:
            raw = path.read_bytes()
        except OSError as exc:
            # #781: OSError's own text is filesystem/library shaped (a path,
            # an errno) and not for the importer — log it, say the file.
            logger.warning("orcbrew: %r could not be read: %s", str(path), exc)
            raise AdapterError(
                f"'{path.name}' could not be read. Check the file uploaded "
                "completely and try again."
            ) from exc

        # CRLF has to go before the lexer sees it. A carriage return is legal
        # whitespace in EDN, but `edn_format`'s lexer rejects it outright — so a
        # `.orcbrew` that has been opened and saved on Windows, which is most of
        # them, would otherwise fail as "not EDN" for a reason that has nothing
        # to do with its contents.
        text = (
            raw.decode("utf-8-sig", "replace").replace("\r\n", "\n").replace("\r", "\n")
        )
        if not text.strip():
            raise AdapterError("This file is empty.")

        try:
            parsed = edn_format.loads(text)
        except Exception as exc:  # noqa: BLE001 - edn_format raises several types
            # #781: edn_format can raise any of several exception types, whose
            # text is the parser's own and not written for an importer.
            logger.warning("orcbrew: %r is not readable EDN: %s", path.name, exc)
            raise AdapterError(
                "This file is not readable as EDN, so it is not a .orcbrew "
                "export. Re-export it from OrcPub2/DMV and try again."
            ) from exc

        data = _edn_to_python(parsed)
        if not isinstance(data, dict):
            raise AdapterError(
                "A .orcbrew export must be a map of content types at the top level; "
                f"this file's top level is {type(parsed).__name__}."
            )

        warnings: list[str] = []
        meta = self._pack_meta(path, data, warnings)
        self.warnings = warnings
        return meta, self._records(data, warnings)

    # -- meta ----------------------------------------------------------------

    def _pack_meta(self, path: Path, data: dict, warnings: list[str]) -> PackMeta:
        packs: Counter[str] = Counter()
        for source, types in _sources(data):
            for value in types.values():
                for entity in self._entities(value):
                    label = _plain(entity.get("option-pack")) or source
                    if label:
                        packs[label] += 1
        name = packs.most_common(1)[0][0] if packs else path.stem
        if len(packs) > 1:
            warnings.append(
                "This file contains more than one homebrew pack "
                f"({', '.join(sorted(packs))}); they were imported as one, named "
                f"'{name}'."
            )
        return PackMeta(
            key=slugify(name, fallback="orcbrew-pack"),
            name=name or "Homebrew",
            version=None,
            # `.orcbrew` is an OrcPub2/DMV format and is D&D 5e by construction —
            # every content-type key is namespaced `orcpub.dnd.e5`.
            system_key="dnd5e",
            publisher=None,
            description=None,
            language="en",
            licence=_UNKNOWN_LICENCE,
            source_format=self.format_id,
            extra={
                "warnings": warnings,
                "option_packs": dict(packs),
                "filename": path.name,
            },
        )

    @staticmethod
    def _entities(value: Any) -> Iterator[dict]:
        """The entity maps inside one content-type value, whatever shape it took."""
        if isinstance(value, dict):
            for entity in value.values():
                if isinstance(entity, dict):
                    yield entity
        elif isinstance(value, list):
            for entity in value:
                if isinstance(entity, dict):
                    yield entity

    # -- records -------------------------------------------------------------

    def _records(self, data: dict, warnings: list[str]) -> Iterator[NormalizedRecord]:
        for source, types in _sources(data):
            for record in self._records_of(types, warnings):
                if source is not None:
                    record.source_ref["source"] = source
                yield record

    def _records_of(
        self, data: dict, warnings: list[str]
    ) -> Iterator[NormalizedRecord]:
        for raw_key, value in data.items():
            if raw_key == "disabled?":
                # A switch in the app the file came from, not content.
                continue
            type_name = _local_name(str(raw_key))
            kind = _KIND_BY_TYPE.get(type_name, "other")
            known = type_name in _KIND_BY_TYPE
            if not known:
                warnings.append(
                    f"'{raw_key}' is not a content type this importer knows; its "
                    "entries were imported as 'other'."
                )
            if isinstance(value, dict):
                pairs: list[tuple[str, Any]] = list(value.items())
            elif isinstance(value, list):
                pairs = [(str(i), item) for i, item in enumerate(value)]
            else:
                warnings.append(
                    f"'{raw_key}' holds a {type(value).__name__} rather than a "
                    "collection of entries; it was skipped."
                )
                continue

            for entity_id, entity in pairs:
                context = f"{type_name}/{entity_id}"
                if not isinstance(entity, dict):
                    warnings.append(
                        f"{context} is not a map of fields; it was skipped."
                    )
                    continue
                try:
                    yield self._record(
                        entity, entity_id, type_name, kind, known, warnings
                    )
                except Exception as exc:  # noqa: BLE001 - one bad entity, not a bad file
                    warnings.append(
                        f"{context} could not be mapped and was skipped: {exc}"
                    )

    def _record(
        self,
        entity: dict,
        entity_id: str,
        type_name: str,
        kind: str,
        known: bool,
        warnings: list[str],
    ) -> NormalizedRecord:
        context = f"{type_name}/{entity_id}"
        name = _plain(entity.get("name")) or (_titled(entity_id) or entity_id).title()

        if kind == "creature":
            mapped = self._map_monster(entity, context, warnings)
        elif kind == "spell":
            mapped = self._map_spell(entity)
        elif kind == "item":
            mapped = self._map_item(entity)
        else:
            mapped = self._map_generic(entity)

        extra = dict(mapped["extra"])
        extra["orcbrew_type"] = type_name
        if known:
            leftover = {k: v for k, v in entity.items() if k not in mapped["consumed"]}
            if leftover:
                extra["orcbrew"] = leftover
        else:
            extra["raw"] = entity

        return NormalizedRecord(
            kind=kind,
            slug=slugify(entity_id or name, fallback="entry"),
            name=name,
            level=mapped["level"],
            traits=mapped["traits"],
            summary=mapped["summary"] or _summary(mapped["body_md"]),
            body_md=mapped["body_md"],
            stats=mapped["stats"],
            extra=extra,
            visibility="members",
            source_ref={
                "format": self.format_id,
                "id": f"{type_name}/{entity_id}",
                "path": f"orcpub.dnd.e5/{type_name}",
            },
            licence=None,
        )

    # -- per-kind maps -------------------------------------------------------

    @staticmethod
    def _int_field(
        entity: dict, key: str, context: str, warnings: list[str]
    ) -> int | None:
        """An int field, or ``None`` plus a warning when the source said something else.

        The warning matters: silently dropping ``:armor-class "as tough as a
        door"`` would leave a creature with no AC and no explanation.
        """
        value = entity.get(key)
        if value is None:
            return None
        number = _as_int(value)
        if number is None:
            warnings.append(
                f"{context}: ':{key}' is not a number ({value!r}); it was left unset."
            )
        return number

    def _map_monster(self, entity: dict, context: str, warnings: list[str]) -> dict:
        hit_points = self._hit_points(entity.get("hit-points"), context, warnings)
        cr_number = _as_number(entity.get("challenge"))
        if cr_number is None and entity.get("challenge") is not None:
            warnings.append(
                f"{context}: ':challenge' is not a number "
                f"({entity['challenge']!r}); it was left unset."
            )
        creature_type = _titled(entity.get("type"))
        subtype = _titled(entity.get("subtype"))
        alignment = _titled(entity.get("alignment"))
        size_raw = _text(entity.get("size"))
        size = _SIZES.get((size_raw or "").strip().lower()) if size_raw else None
        if size_raw and size is None:
            warnings.append(
                f"{context}: ':size' is not one of the six D&D sizes "
                f"({size_raw!r}); it was left unset."
            )

        values = {
            "armor_class": self._int_field(entity, "armor-class", context, warnings),
            "hit_points": hit_points,
            "speed": _text(entity.get("speed")),
            "challenge_rating": _cr_text(cr_number) if cr_number is not None else None,
            "strength": self._int_field(entity, "str", context, warnings),
            "dexterity": self._int_field(entity, "dex", context, warnings),
            "constitution": self._int_field(entity, "con", context, warnings),
            "intelligence": self._int_field(entity, "int", context, warnings),
            "wisdom": self._int_field(entity, "wis", context, warnings),
            "charisma": self._int_field(entity, "cha", context, warnings),
            "size": size,
            "creature_type": creature_type,
        }
        values = {k: v for k, v in values.items() if v is not None}

        blocks: list[str] = []
        lead = _markdown(entity.get("description"))
        if lead:
            blocks.append(lead)
        details = [
            f"- **{label}:** {_text(entity.get(key))}"
            for key, label in _MONSTER_DETAILS
            if _text(entity.get(key))
        ]
        if details:
            blocks.append("\n".join(details))
        for key, heading in _MONSTER_SECTIONS:
            rendered = _named_entries(entity.get(key))
            if rendered:
                blocks.append(f"## {heading}")
                blocks.extend(rendered)

        descriptor = " ".join(p for p in (size, creature_type) if p)
        if subtype:
            descriptor = f"{descriptor} ({subtype})".strip()
        summary_bits = [p for p in (descriptor, alignment) if p]
        if cr_number is not None:
            summary_bits.append(f"CR {_cr_text(cr_number)}")

        return {
            "level": cr_number,
            "traits": _dedupe([creature_type, subtype, alignment]),
            "summary": _summary(", ".join(summary_bits)),
            "body_md": "\n\n".join(b for b in blocks if b).strip(),
            "stats": (
                {"system": "dnd5e", "schema_version": 1, "values": values}
                if values
                else None
            ),
            "consumed": _MONSTER_CONSUMED,
            "extra": {},
        }

    @staticmethod
    def _hit_points(value: Any, context: str, warnings: list[str]) -> int | None:
        """``:hit-points`` is ``{:die-count n :die n :modifier n :mean n}`` — or an int.

        ``:mean`` wins when present. Otherwise the average of the stated dice is
        computed, which is what the site itself displays, rather than left blank.
        """
        if value is None:
            return None
        if isinstance(value, dict):
            mean = _as_int(value.get("mean"))
            if mean is not None:
                return mean
            die_count = _as_int(value.get("die-count"))
            die = _as_int(value.get("die"))
            modifier = _as_int(value.get("modifier")) or 0
            if die_count is not None and die is not None:
                return int(die_count * (die + 1) / 2) + modifier
            warnings.append(
                f"{context}: ':hit-points' has neither ':mean' nor a die "
                "expression; it was left unset."
            )
            return None
        number = _as_int(value)
        if number is None:
            warnings.append(
                f"{context}: ':hit-points' is not a number ({value!r}); it was "
                "left unset."
            )
        return number

    @staticmethod
    def _components(value: Any) -> str | None:
        if isinstance(value, str):
            return _plain(value) or None
        if not isinstance(value, dict):
            return _text(value)
        parts = []
        if value.get("verbal"):
            parts.append("V")
        if value.get("somatic"):
            parts.append("S")
        material = value.get("material")
        if material:
            note = _plain(material) if isinstance(material, str) else ""
            parts.append(f"M ({note})" if note else "M")
        return ", ".join(parts) or None

    def _map_spell(self, entity: dict) -> dict:
        level = _as_int(entity.get("level"))
        school = _titled(entity.get("school"))
        traits = _dedupe(
            [
                school,
                _text(entity.get("casting-time")),
                _text(entity.get("range")),
                _text(entity.get("duration")),
                self._components(entity.get("components")),
                "ritual" if entity.get("ritual") else None,
            ]
        )
        if level == 0:
            descriptor = f"{school} cantrip" if school else "Cantrip"
        elif level is not None:
            descriptor = f"level {level} {school}" if school else f"level {level} spell"
        else:
            descriptor = school or ""
        return {
            "level": float(level) if level is not None else None,
            "traits": traits,
            "summary": _summary(descriptor),
            "body_md": _paragraph(entity.get("description")),
            "stats": None,
            "consumed": _SPELL_CONSUMED,
            "extra": {},
        }

    @staticmethod
    def _map_item(entity: dict) -> dict:
        item_type = _titled(entity.get("type"))
        rarity = _titled(entity.get("rarity"))
        attunement = entity.get("attunement")
        traits = _dedupe([item_type, _titled(entity.get("item-subtype")), rarity])
        descriptor = ", ".join(p for p in (item_type, rarity) if p)
        if attunement:
            traits.append("attunement")
            note = _text(attunement)
            descriptor += (
                f" (requires attunement: {note})"
                if note and note != "yes"
                else " (requires attunement)"
            )
        return {
            "level": None,
            "traits": traits,
            "summary": _summary(descriptor),
            "body_md": _paragraph(entity.get("description")),
            "stats": None,
            "consumed": _ITEM_CONSUMED,
            "extra": {},
        }

    @staticmethod
    def _map_generic(entity: dict) -> dict:
        body = _paragraph(entity.get("description"))
        return {
            "level": None,
            "traits": [],
            "summary": _summary(body),
            "body_md": body,
            "stats": None,
            "consumed": _GENERIC_CONSUMED,
            "extra": {},
        }


adapter = OrcbrewAdapter()
