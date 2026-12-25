"""Open5e adapter for content packs (#553).

Reads the Open5e v2 shape in any of the forms people actually have on disk:

* a saved API page — ``{"count", "next", "previous", "results": [...]}``;
* a bare JSON array of records;
* a single record object;
* the project's data-export layout, ``{"creatures": [...], "spells": [...]}``;
* a zip or a directory of any of the above, conventionally one file per
  resource.

Open5e has no per-record licence field: a record's licence is its
*document's* licence, and the document is identified only by a key or an API
URL. :data:`DOCUMENT_LICENCES` is therefore the whole of the licensing story
for this format. A document we do not recognise gets ``None`` rather than a
guess — the importer then shows the pack as unlicensed and the exporter
withholds it, which is the safe direction to be wrong in.

Everything Open5e publishes is D&D 5e, so ``system_key`` is always ``dnd5e``
and the caller's ``system_hint`` is ignored.
"""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path
from typing import Any, Iterator

from app.reference import sanitize
from app.reference.adapters.base import (
    AdapterError,
    Licence,
    NormalizedRecord,
    PackMeta,
    check_archive,
    read_member,
)
from app.reference.slugs import slugify

FORMAT_ID = "open5e"

# ── Licences ──────────────────────────────────────────────────────────────────

_CC_BY_URL = "https://creativecommons.org/licenses/by/4.0/legalcode"
_OGL_URL = "https://opengamingfoundation.org/ogl.html"

#: The attribution the SRD itself prescribes, in the substance of its wording.
#: The starter build script (``scripts/content/build_5e_starter.py``) joins the
#: two into one pack-level notice.
SRD_2014_NOTICE = (
    "This work includes material taken from the System Reference Document 5.1 "
    "by Wizards of the Coast LLC, available at https://www.dndbeyond.com/srd, "
    "licensed under the Creative Commons Attribution 4.0 International "
    f"License, available at {_CC_BY_URL}."
)

SRD_2024_NOTICE = (
    "This work includes material taken from the System Reference Document "
    "5.2.1 by Wizards of the Coast LLC, available at "
    "https://www.dndbeyond.com/srd, licensed under the Creative Commons "
    f"Attribution 4.0 International License, available at {_CC_BY_URL}."
)

BLACK_FLAG_NOTICE = (
    "This work includes material taken from the Black Flag Roleplaying "
    "Reference Document by Kobold Press, licensed under the Creative Commons "
    f"Attribution 4.0 International License, available at {_CC_BY_URL}."
)


def _cc_by(notice: str) -> Licence:
    return Licence(
        id="cc-by-4.0",
        name="Creative Commons Attribution 4.0 International",
        url=_CC_BY_URL,
        notice=notice,
        redistributable=True,
    )


def _ogl(publisher: str | None) -> Licence:
    # The OGL 1.0a obliges a redistributor to reproduce the licence text and
    # the full Section 15 copyright chain of everything they build on. Neither
    # travels with an Open5e record, so the notice says where to get them
    # rather than pretending we have them. Wayside Table never redistributes
    # these on its own initiative — the flag only permits an operator's export
    # of a pack they loaded themselves.
    who = f" published by {publisher}" if publisher else ""
    return Licence(
        id="ogl-1.0a",
        name="Open Game License 1.0a",
        url=_OGL_URL,
        notice=(
            f"This work includes Open Game Content{who}, used under the Open "
            "Game License version 1.0a. Redistribution requires the full text "
            "of that license and the Section 15 copyright notices of the "
            f"original work, available from {_OGL_URL} and from the publisher."
        ),
        redistributable=True,
    )


_KOBOLD = "Kobold Press"

#: Open5e document key → (display name, publisher, licence). The keys are the
#: ``document__key`` values the v2 API filters on.
DOCUMENT_LICENCES: dict[str, tuple[str, str | None, Licence]] = {
    "srd-2014": (
        "System Reference Document 5.1",
        "Wizards of the Coast LLC",
        _cc_by(SRD_2014_NOTICE),
    ),
    "srd-2024": (
        "System Reference Document 5.2.1",
        "Wizards of the Coast LLC",
        _cc_by(SRD_2024_NOTICE),
    ),
    "bfrd": (
        "Black Flag Roleplaying Reference Document",
        _KOBOLD,
        _cc_by(BLACK_FLAG_NOTICE),
    ),
    "tob": ("Tome of Beasts", _KOBOLD, _ogl(_KOBOLD)),
    "tob2": ("Tome of Beasts 2", _KOBOLD, _ogl(_KOBOLD)),
    "tob3": ("Tome of Beasts 3", _KOBOLD, _ogl(_KOBOLD)),
    "ccdx": ("Creature Codex", _KOBOLD, _ogl(_KOBOLD)),
    "kp": ("Kobold Press open content", _KOBOLD, _ogl(_KOBOLD)),
    "deepm": ("Deep Magic", _KOBOLD, _ogl(_KOBOLD)),
    "vom": ("Vault of Magic", _KOBOLD, _ogl(_KOBOLD)),
    "toh": ("Tome of Heroes", _KOBOLD, _ogl(_KOBOLD)),
    # Publisher deliberately unnamed for the three below: the key is known to
    # be OGL, but naming the wrong publisher in a notice is worse than naming
    # none and these were not verified against the upstream document list.
    "wz": ("Warlock", None, _ogl(None)),
    "tdcs": ("Tal'Dorei Campaign Setting", None, _ogl(None)),
    "a5e-mm": ("Level Up: Monstrous Menagerie", None, _ogl(None)),
}

#: A pack whose records do not share one licence, or whose document is not in
#: the table, carries this: every field unknown, redistribution not asserted.
UNKNOWN_LICENCE = Licence(
    id=None, name=None, url=None, notice=None, redistributable=None
)


def licence_for_document(key: str | None) -> Licence | None:
    """The :class:`Licence` for an Open5e document key, or None if unknown."""
    if not key:
        return None
    entry = DOCUMENT_LICENCES.get(key.strip().lower())
    return entry[2] if entry else None


def document_display_name(key: str) -> str:
    """The human name for a document key, falling back to the key itself."""
    entry = DOCUMENT_LICENCES.get(key.strip().lower())
    return entry[0] if entry else key


def document_publisher(key: str) -> str | None:
    """The publisher for a document key, or None when unknown."""
    entry = DOCUMENT_LICENCES.get(key.strip().lower())
    return entry[1] if entry else None


# ── Small helpers ─────────────────────────────────────────────────────────────

_ABILITIES = (
    "strength",
    "dexterity",
    "constitution",
    "intelligence",
    "wisdom",
    "charisma",
)
_ABILITY_ALIASES = {name[:3]: name for name in _ABILITIES}
_ABBREV = {name: name[:3].upper() for name in _ABILITIES}

_SIZES = ("Tiny", "Small", "Medium", "Large", "Huge", "Gargantuan")
_SIZE_LOOKUP = {size.lower(): size for size in _SIZES}

_SPEED_ORDER = ("walk", "burrow", "climb", "fly", "swim")
_SPEED_IGNORE = {"unit", "units"}


def _key_from_url(url: str) -> str | None:
    parts = [part for part in url.split("?")[0].split("/") if part]
    return parts[-1] if parts else None


def _text_of(value: Any) -> str | None:
    """Coerce an Open5e reference (string, URL or nested object) to a name."""
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.startswith(("http://", "https://")):
            return _key_from_url(text)
        return text
    if isinstance(value, dict):
        for field in ("name", "key", "value", "slug"):
            candidate = value.get(field)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
        url = value.get("url")
        if isinstance(url, str):
            return _key_from_url(url)
    return None


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value == int(value) else None
    if isinstance(value, str):
        match = re.match(r"^\s*(-?\d+)", value)
        if match:
            return int(match.group(1))
    if isinstance(value, dict):
        for field in ("value", "max", "total"):
            if field in value:
                return _as_int(value[field])
    return None


def _num(value: float) -> str:
    return str(int(value)) if float(value) == int(value) else str(value)


def _signed(value: Any) -> str | None:
    number = _as_int(value)
    return None if number is None else f"{number:+d}"


def cr_to_float(value: Any) -> float | None:
    """Open5e challenge rating (``"1/8"``, ``"10"``, ``10.0``) as a number."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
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
    return None


def _challenge_rating(record: dict) -> str | None:
    """The CR as the string the dnd5e schema wants ("1/4", "10")."""
    for field in ("challenge_rating", "challenge_rating_text", "cr"):
        value = record.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return _num(value)
    number = cr_to_float(record.get("challenge_rating_decimal"))
    return None if number is None else _num(number)


def _render_speed(value: Any) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    if not isinstance(value, dict):
        return None
    ordered = [key for key in _SPEED_ORDER if key in value]
    ordered += sorted(
        key
        for key in value
        if key not in _SPEED_ORDER and key.lower() not in _SPEED_IGNORE
    )
    parts: list[str] = []
    for key in ordered:
        entry = value[key]
        label = key.replace("_", " ")
        if entry is True:
            parts.append(label)
        elif isinstance(entry, bool) or entry in (None, 0, ""):
            continue
        elif isinstance(entry, (int, float)):
            parts.append(f"{label} {_num(entry)} ft.")
        elif isinstance(entry, str):
            parts.append(f"{label} {entry.strip()}")
    return ", ".join(parts) or None


def _size_choice(value: Any) -> str | None:
    """An Open5e size mapped onto the dnd5e schema's enum, or None."""
    text = _text_of(value)
    return _SIZE_LOOKUP.get(text.strip().lower()) if text else None


def _markdown(value: Any) -> str:
    """Source prose as safe Markdown.

    Open5e usually ships Markdown or plain text, but some documents carry
    HTML in `desc`, and `sanitize.sanitize_markdown` is the one code path
    that tells the two apart — it cleans and runs `sanitize.to_markdown`
    over anything tag-shaped and leaves tag-free Markdown alone, which is
    what a rule's `desc` needs. The pipeline sanitises again on the way in;
    doing it here as well means the pack a script builds is already clean.
    """
    return sanitize.sanitize_markdown(value if isinstance(value, str) else None)


def _first_sentence(text: str, limit: int = 200) -> str:
    flat = " ".join(re.sub(r"[#*_`>\[\]]", "", text or "").split())
    if not flat:
        return ""
    match = re.search(r"(?<=[.!?])\s", flat)
    if match and match.start() < limit:
        flat = flat[: match.start()]
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


# ── Resource detection ────────────────────────────────────────────────────────

#: Open5e resource name → normalised record kind.
RESOURCE_KINDS = {
    "creatures": "creature",
    "spells": "spell",
    "conditions": "condition",
    "rules": "rule",
    "items": "item",
    "weapons": "item",
    "armor": "item",
    "feats": "feat",
    # Lane 11 (contract §3.3): a 5e species is an ``ancestry``.
    "species": "ancestry",
    "races": "ancestry",
    "classes": "class",
    "backgrounds": "background",
}


def _has_cr(record: dict) -> bool:
    return any(
        field in record
        for field in (
            "challenge_rating",
            "challenge_rating_text",
            "challenge_rating_decimal",
        )
    )


def detect_resource(record: dict) -> str | None:
    """Name the Open5e resource a record came from, from its shape alone.

    Ordered most-specific first. ``conditions`` is only "prose with no level",
    which every character option would also match, so the options are ruled
    out above it.
    """
    if (
        _has_cr(record)
        and "ability_scores" in record
        and "armor_class" in record
        and "hit_points" in record
    ):
        return "creatures"
    if "level" in record and "school" in record:
        return "spells"
    if "ruleset" in record and (
        "initialHeaderLevel" in record or "initial_header_level" in record
    ):
        return "rules"
    if "hit_dice" in record and any(
        field in record
        for field in ("caster_type", "subclass_of", "hit_points_at_1st_level")
    ):
        return "classes"
    if any(
        field in record
        for field in ("is_subrace", "subrace_of", "is_subspecies", "subspecies_of")
    ):
        return "species"
    if "prerequisite" in record:
        return "feats"
    if "benefits" in record:
        return "backgrounds"
    if "category" in record or "damage" in record or "damage_dice" in record:
        return "items"
    if ("desc" in record or "descriptions" in record) and "level" not in record:
        return "conditions"
    return None


# ── Record mapping ────────────────────────────────────────────────────────────

_CREATURE_CONSUMED = {
    "url",
    "key",
    "slug",
    "name",
    "document",
    "document__key",
    "document_key",
    "size",
    "type",
    "subcategory",
    "alignment",
    "environments",
    "armor_class",
    "hit_points",
    "speed",
    "speed_all",
    "ability_scores",
    "challenge_rating",
    "challenge_rating_text",
    "challenge_rating_decimal",
    "saving_throws",
    "saving_throws_all",
    "skill_bonuses",
    "skill_bonuses_all",
    "senses",
    "passive_perception",
    "blindsight_range",
    "darkvision_range",
    "tremorsense_range",
    "truesight_range",
    "languages",
    "languages_desc",
    "actions",
    "traits",
    "bonus_actions",
    "reactions",
    "legendary_actions",
    "mythic_actions",
    "lair_actions",
    "special_abilities",
    "regional_effects",
}

_BODY_SECTIONS = (
    ("traits", "Traits"),
    ("special_abilities", "Special Abilities"),
    ("actions", "Actions"),
    ("bonus_actions", "Bonus Actions"),
    ("reactions", "Reactions"),
    ("legendary_actions", "Legendary Actions"),
    ("mythic_actions", "Mythic Actions"),
    ("lair_actions", "Lair Actions"),
    ("regional_effects", "Regional Effects"),
)

_SENSE_RANGES = (
    ("blindsight_range", "blindsight"),
    ("darkvision_range", "darkvision"),
    ("tremorsense_range", "tremorsense"),
    ("truesight_range", "truesight"),
)


def _document_key(record: dict) -> str | None:
    """The document *key*, never its title.

    Not `_text_of`: an expanded ``document`` object carries both ``key`` and
    ``name``, and `_text_of` prefers the name — which would make the licence
    lookup miss for every expanded record.
    """
    for field in ("document__key", "document_key"):
        value = record.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    value = record.get("document")
    if isinstance(value, dict):
        for field in ("key", "slug"):
            candidate = value.get(field)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
        url = value.get("url")
        return _key_from_url(url) if isinstance(url, str) else None
    return _text_of(value)


def _record_slug(record: dict) -> str:
    for field in ("key", "slug", "name"):
        value = record.get(field)
        if isinstance(value, str) and value.strip():
            slug = slugify(value, fallback="")
            if slug:
                return slug
    return ""


#: Open5e v2 lists every kind of action together under ``actions`` and says
#: which kind each one is; v1 kept a list per kind. Both end up under the same
#: headings.
_ACTION_SECTIONS = {
    "BONUS_ACTION": "bonus_actions",
    "REACTION": "reactions",
    "LEGENDARY_ACTION": "legendary_actions",
    "MYTHIC_ACTION": "mythic_actions",
    "LAIR_ACTION": "lair_actions",
}


def _action_limits(item: dict) -> str:
    """What a stat block prints after an action's name, such as "Recharge 5–6"."""
    # Some records carry the limit in the name as well.
    name = str(item.get("name") or "").lower()
    notes: list[str] = []
    form = item.get("limited_to_form")
    if isinstance(form, str) and form.strip() and form.strip().lower() not in name:
        notes.append(form.strip())
    limits = item.get("usage_limits")
    if isinstance(limits, dict) and "recharge" not in name and "/day" not in name:
        kind, number = limits.get("type"), _as_int(limits.get("param"))
        if kind == "PER_DAY" and number:
            notes.append(f"{number}/Day")
        elif kind in ("RECHARGE", "RECHARGE_ON_ROLL") and number:
            notes.append("Recharge 6" if number >= 6 else f"Recharge {number}–6")
    cost = _as_int(item.get("legendary_action_cost"))
    if cost and cost > 1 and "cost" not in name:
        notes.append(f"Costs {cost} Actions")
    return f" ({'; '.join(notes)})" if notes else ""


def _body_sections(record: dict) -> dict[str, list]:
    """The lists of a creature's record by section, each action in its own kind's."""
    sections = {
        field: list(record[field])
        for field, _ in _BODY_SECTIONS
        if isinstance(record.get(field), list)
    }
    actions = sections.pop("actions", [])
    if all(isinstance(i, dict) and "order_in_statblock" in i for i in actions):
        actions.sort(key=lambda i: _as_int(i["order_in_statblock"]) or 0)
    for item in actions:
        kind = item.get("action_type") if isinstance(item, dict) else None
        sections.setdefault(_ACTION_SECTIONS.get(kind, "actions"), []).append(item)
    return sections


def _named_entries(value: Any) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    if not isinstance(value, list):
        return entries
    for item in value:
        if isinstance(item, str):
            text = _markdown(item)
            if text:
                entries.append(("", text))
            continue
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        desc = _markdown(item.get("desc") or item.get("description"))
        if name:
            name += _action_limits(item)
        if name or desc:
            entries.append((name, desc))
    return entries


def _bonus_line(value: Any, label_map: dict[str, str] | None = None) -> str | None:
    if not isinstance(value, dict):
        return None
    parts: list[str] = []
    for key in sorted(value):
        bonus = _signed(value[key])
        if bonus is None:
            continue
        canonical = _ABILITY_ALIASES.get(key.lower(), key.lower())
        if label_map and canonical in label_map:
            label = label_map[canonical]
        else:
            label = key.replace("_", " ").title()
        parts.append(f"{label} {bonus}")
    return ", ".join(parts) or None


def _senses_line(record: dict) -> str | None:
    senses = record.get("senses")
    if isinstance(senses, str) and senses.strip():
        return senses.strip()
    parts: list[str] = []
    if isinstance(senses, list):
        parts += [str(item).strip() for item in senses if str(item).strip()]
    for field, label in _SENSE_RANGES:
        distance = _as_int(record.get(field))
        if distance:
            parts.append(f"{label} {distance} ft.")
    passive = _as_int(record.get("passive_perception"))
    if passive is not None:
        parts.append(f"passive Perception {passive}")
    return ", ".join(parts) or None


def _languages_line(record: dict) -> str | None:
    value = record.get("languages")
    if isinstance(value, str) and value.strip():
        return value.strip()
    names: list[str] = []
    if isinstance(value, dict):
        # v2: the line as printed, beside the languages it names. The line says
        # more ("understands Common but can't speak"), so it wins.
        line = value.get("as_string")
        if isinstance(line, str) and line.strip():
            return line.strip()
        value = value.get("data")
    if isinstance(value, list):
        for item in value:
            name = _text_of(item)
            if name:
                names.append(name)
    extra = record.get("languages_desc")
    if isinstance(extra, str) and extra.strip():
        names.append(extra.strip())
    return ", ".join(names) or None


def _creature_body(record: dict) -> str:
    blocks: list[str] = []
    saves = _bonus_line(
        record.get("saving_throws_all") or record.get("saving_throws"), _ABBREV
    )
    if saves:
        blocks.append(f"**Saving Throws** {saves}")
    skills = _bonus_line(record.get("skill_bonuses_all") or record.get("skill_bonuses"))
    if skills:
        blocks.append(f"**Skills** {skills}")
    senses = _senses_line(record)
    if senses:
        blocks.append(f"**Senses** {senses}")
    languages = _languages_line(record)
    if languages:
        blocks.append(f"**Languages** {languages}")

    sections = _body_sections(record)
    for field, heading in _BODY_SECTIONS:
        entries = _named_entries(sections.get(field))
        if not entries:
            continue
        blocks.append(f"## {heading}")
        for name, desc in entries:
            if name:
                blocks.append(f"### {name}")
            if desc:
                blocks.append(desc)
    return "\n\n".join(blocks).strip()


def _creature_traits(record: dict) -> list[str]:
    values: list[str] = []
    for field in ("type", "subcategory", "alignment"):
        text = _text_of(record.get(field))
        if text:
            values.append(text)
    environments = record.get("environments")
    if isinstance(environments, list):
        for item in environments:
            text = _text_of(item)
            if text:
                values.append(text)
    elif isinstance(environments, str) and environments.strip():
        values.append(environments.strip())

    seen: set[str] = set()
    traits: list[str] = []
    for value in values:
        lowered = value.lower()
        if lowered not in seen:
            seen.add(lowered)
            traits.append(lowered)
    return traits


def _creature_stats(record: dict) -> tuple[dict | None, dict]:
    """The dnd5e stat envelope, plus the fields that would not coerce."""
    values: dict[str, Any] = {}
    rejected: dict[str, Any] = {}

    for field in ("armor_class", "hit_points"):
        number = _as_int(record.get(field))
        if number is None:
            if record.get(field) is not None:
                rejected[field] = record[field]
        else:
            values[field] = number

    speed = _render_speed(record.get("speed_all") or record.get("speed"))
    if speed:
        values["speed"] = speed

    challenge = _challenge_rating(record)
    if challenge is not None:
        values["challenge_rating"] = challenge

    scores = record.get("ability_scores")
    if isinstance(scores, dict):
        for key, raw in scores.items():
            ability = _ABILITY_ALIASES.get(key.lower(), key.lower())
            if ability not in _ABILITIES:
                continue
            number = _as_int(raw)
            if number is None:
                rejected.setdefault("ability_scores", {})[key] = raw
            else:
                values[ability] = number

    size = _size_choice(record.get("size"))
    if size:
        values["size"] = size
    elif record.get("size") is not None:
        rejected["size"] = record["size"]

    creature_type = _text_of(record.get("type"))
    if creature_type:
        values["creature_type"] = creature_type

    if not values:
        return None, rejected
    return {"system": "dnd5e", "schema_version": 1, "values": values}, rejected


def _leftovers(record: dict, consumed: set[str]) -> dict:
    return {
        key: value
        for key, value in record.items()
        if key not in consumed and value not in (None, "", [], {})
    }


_Mapped = tuple[str, float | None, str, str, dict | None, dict]


def _map_creature(record: dict) -> _Mapped:
    stats, rejected = _creature_stats(record)
    decimal = record.get("challenge_rating_decimal")
    level = cr_to_float(decimal if decimal is not None else _challenge_rating(record))

    size = _text_of(record.get("size")) or ""
    creature_type = _text_of(record.get("type")) or ""
    alignment = _text_of(record.get("alignment")) or ""
    headline = " ".join(part for part in (size, creature_type) if part)
    if alignment:
        headline = f"{headline}, {alignment}" if headline else alignment
    challenge = _challenge_rating(record)
    if challenge is not None:
        headline = f"{headline} (CR {challenge})" if headline else f"CR {challenge}"

    extra = _leftovers(record, _CREATURE_CONSUMED)
    if rejected:
        extra["unmapped_stats"] = rejected
    return (
        "creature",
        level,
        _first_sentence(headline),
        _creature_body(record),
        stats,
        extra,
    )


_PROSE_CONSUMED = {
    "url",
    "key",
    "slug",
    "name",
    "document",
    "document__key",
    "document_key",
    "desc",
    "description",
    "ruleset",
    "initialHeaderLevel",
    "initial_header_level",
    "descriptions",
}


#: Which of a v2 condition's per-document descriptions to show, best first.
#: The API files the SRD conditions under its own "core" document with one
#: description per ruleset.
_PREFERRED_DESCRIPTIONS = ("srd-2024", "srd-2014")


def _versioned_description(value: Any) -> str:
    if not isinstance(value, list):
        return ""
    options = [item for item in value if isinstance(item, dict) and item.get("desc")]
    for document in _PREFERRED_DESCRIPTIONS:
        for item in options:
            if item.get("document") == document:
                return _markdown(item["desc"])
    return _markdown(options[0]["desc"]) if options else ""


def _description(record: dict) -> str:
    versioned = _versioned_description(record.get("descriptions"))
    if versioned:
        return versioned
    for field in ("desc", "description", "benefits"):
        value = record.get(field)
        if isinstance(value, str):
            text = _markdown(value)
            if text:
                return text
        entries = _named_entries(value)
        if entries:
            return "\n\n".join(
                f"**{name}** {desc}".strip() if name else desc for name, desc in entries
            ).strip()
    return ""


def _map_prose(record: dict, resource: str | None) -> _Mapped:
    kind = RESOURCE_KINDS.get(resource or "", "other")
    body = _description(record)
    level: float | None = None
    consumed = set(_PROSE_CONSUMED)
    if resource == "spells":
        raw_level = record.get("level")
        if isinstance(raw_level, (int, float)) and not isinstance(raw_level, bool):
            level = float(raw_level)
        consumed |= {"level", "school", "higher_level"}
    summary = _first_sentence(body)
    higher = _markdown(record.get("higher_level")) if resource == "spells" else ""
    if higher:
        heading = "Cantrip Upgrade" if level == 0 else "At Higher Levels"
        body = f"{body}\n\n**{heading}.** {higher}".strip()
    if resource == "backgrounds":
        consumed.add("benefits")
    return (
        kind,
        level,
        summary,
        body,
        None,
        _leftovers(record, consumed),
    )


def _prose_traits(record: dict, resource: str | None) -> list[str]:
    traits: list[str] = []
    ruleset = _text_of(record.get("ruleset"))
    if ruleset:
        traits.append(ruleset.lower())
    if resource == "spells":
        school = _text_of(record.get("school"))
        if school:
            traits.append(school.lower())
    return traits


def map_record(record: dict, *, path: str = "") -> NormalizedRecord | None:
    """One raw Open5e record → a :class:`NormalizedRecord`, or None if unusable."""
    name = record.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    slug = _record_slug(record)
    if not slug:
        return None

    resource = detect_resource(record)
    if resource == "creatures":
        kind, level, summary, body, stats, extra = _map_creature(record)
        traits = _creature_traits(record)
    else:
        kind, level, summary, body, stats, extra = _map_prose(record, resource)
        traits = _prose_traits(record, resource)

    document = _document_key(record)
    if document:
        extra = dict(extra)
        extra["document_key"] = document

    fields = record_fields(record, resource, slug) if resource != "creatures" else {}

    return NormalizedRecord(
        kind=kind,
        slug=slug,
        name=name.strip(),
        level=level,
        traits=traits,
        summary=summary,
        body_md=body,
        stats=stats,
        extra=extra,
        visibility="members",
        source_ref={
            "format": FORMAT_ID,
            "id": record.get("key") or record.get("slug") or slug,
            "path": path,
        },
        licence=licence_for_document(document),
        fields=fields,
    )


# ── Structured fields (lane 11, contract §3.3) ────────────────────────────────
#
# What the 5e sheet definition reads from a rules record
# (``app/sheets/builtin/dnd5e/README.md``), built from the Open5e v2 shapes of
# the SRD 5.2.1 document (``srd-2024``): a class's ``hit_die`` as the die's
# sides (``10``), armour's ``armor {category, base_ac, dex_cap, str_min}``, a
# weapon's ``weapon {category: "martial_melee", damage {dice, type},
# properties}`` with the properties lower-case, and ``weight_lb``.
#
# The v2 API is the same shape for every document, so a record from another
# document still gets its fields; the SRD 5.2.1 is the one the definition is
# written against, and the one the starter build keeps (D203).

_ABILITY_WORDS = {name: name[:3] for name in _ABILITIES}

_SKILLS = (
    "acrobatics",
    "animal_handling",
    "arcana",
    "athletics",
    "deception",
    "history",
    "insight",
    "intimidation",
    "investigation",
    "medicine",
    "nature",
    "perception",
    "performance",
    "persuasion",
    "religion",
    "sleight_of_hand",
    "stealth",
    "survival",
)

#: Simple and martial weapons with no Ammunition property that are
#: nevertheless *ranged* weapons in the SRD 5.2.1 weapon table. Nothing in the
#: Open5e record says so — the Thrown property is shared with melee weapons
#: like the dagger — so the one such weapon is named.
_RANGED_WITHOUT_AMMUNITION = frozenset({"dart"})

#: Open5e item category key → the ``category`` the definitions match on.
_ITEM_CATEGORIES = {
    "weapon": "weapon",
    "armor": "armor",
    "shield": "armor",
    "adventuring-gear": "gear",
    "ammunition": "gear",
    "equipment-pack": "gear",
    "tools": "tool",
    "tool": "tool",
    "mount": "mount",
    "vehicle": "vehicle",
    "trade-good": "gear",
    "potion": "consumable",
    "scroll": "consumable",
    "poison": "consumable",
    "ring": "wondrous",
    "rod": "wondrous",
    "staff": "wondrous",
    "wand": "wondrous",
    "wondrous-item": "wondrous",
}

#: A 5e feat's ``type`` as the definition's feat categories.
_FEAT_CATEGORIES = {
    "origin": "origin",
    "general": "general",
    "fighting style": "fighting_style",
    "fighting_style": "fighting_style",
    "epic boon": "epic_boon",
    "epic_boon": "epic_boon",
}


def _plain_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _whole(value: float) -> int | float:
    return int(value) if float(value).is_integer() else round(value, 3)


def _key_of(value: Any) -> str | None:
    """An Open5e reference's key (``{"name", "key"}`` or a URL) in lower case."""
    if isinstance(value, dict):
        key = value.get("key") or value.get("name")
        return key.strip().lower() if isinstance(key, str) and key.strip() else None
    text = _text_of(value)
    return text.lower() if text else None


def _name_of(value: Any) -> str | None:
    if isinstance(value, dict):
        name = value.get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()
    return _text_of(value)


def _slug_part(key: str | None) -> str | None:
    """``srd-2024_savage-attacker`` → ``savage-attacker``."""
    if not key:
        return None
    return slugify(key.split("_", 1)[-1] if "_" in key else key, fallback="") or None


def _abilities_in(text: str) -> list[str]:
    """``"Strength, Dexterity, Constitution"`` → ``["str", "dex", "con"]``."""
    found: list[tuple[int, str]] = []
    lowered = text.lower()
    for word, short in _ABILITY_WORDS.items():
        index = lowered.find(word)
        if index >= 0:
            found.append((index, short))
    return [short for _index, short in sorted(found)]


def _skills_in(text: str) -> list[str]:
    lowered = text.lower().replace("’", "'")
    found: list[tuple[int, str]] = []
    for skill in _SKILLS:
        index = lowered.find(skill.replace("_", " "))
        if index >= 0:
            found.append((index, skill))
    return [skill for _index, skill in sorted(found)]


def _cost_cp(value: Any) -> int | None:
    """Open5e ``cost`` is gold pieces as a decimal string (``"15.00"``)."""
    number = _plain_number(value)
    return None if number is None else int(round(number * 100))


def _weight_lb(record: dict) -> int | float | None:
    number = _plain_number(record.get("weight"))
    if number is None:
        return None
    unit = str(record.get("weight_unit") or "lb").strip().lower()
    if unit in ("kg", "kilogram", "kilograms"):
        number *= 2.2046
    return _whole(number)


def _properties(weapon: dict) -> tuple[list[str], str | None, str | None, str | None]:
    """``(properties, mastery, range, versatile)`` from a v2 weapon.

    Mastery properties are the SRD 5.2.1's Weapon Mastery and are kept apart
    from the weapon's properties, which is what the definition matches
    (``finesse``, ``light``…). The range is read from the property detail
    (``"Range 80/320; Arrow"``) when the record has no range numbers.
    """
    names: list[str] = []
    mastery = None
    range_text = None
    versatile = None
    for entry in weapon.get("properties") or []:
        if isinstance(entry, str):
            name, kind, detail = entry, None, None
        elif isinstance(entry, dict):
            prop = (
                entry.get("property")
                if isinstance(entry.get("property"), dict)
                else entry
            )
            name = prop.get("name")
            kind = prop.get("type")
            detail = entry.get("detail")
        else:
            continue
        if not isinstance(name, str) or not name.strip():
            continue
        label = name.strip().lower()
        if isinstance(kind, str) and kind.strip().lower() == "mastery":
            mastery = mastery or label
            continue
        if label not in names:
            names.append(label)
        if isinstance(detail, str):
            match = re.search(r"range\s+(\d+)\s*/\s*(\d+)", detail, re.IGNORECASE)
            if match and range_text is None:
                range_text = f"{match.group(1)}/{match.group(2)}"
            if label == "versatile" and re.match(r"^\s*\d+d\d+\s*$", detail):
                versatile = detail.strip()
    # The older v2 shape carried booleans instead of a list.
    for flag, label in (
        ("is_finesse", "finesse"),
        ("is_light", "light"),
        ("is_heavy", "heavy"),
        ("is_thrown", "thrown"),
        ("is_two_handed", "two-handed"),
        ("is_versatile", "versatile"),
        ("is_reach", "reach"),
        ("is_loading", "loading"),
        ("requires_ammunition", "ammunition"),
        ("requires_loading", "loading"),
    ):
        if weapon.get(flag) is True and label not in names:
            names.append(label)
    return names, mastery, range_text, versatile


def _weapon_fields(weapon: dict, *, name: str) -> dict:
    properties, mastery, range_text, versatile = _properties(weapon)
    near = _as_int(weapon.get("range"))
    far = _as_int(weapon.get("long_range"))
    if near and far:
        range_text = f"{near}/{far}"
    tier = "simple" if weapon.get("is_simple") is True else "martial"
    if weapon.get("is_martial") is True:
        tier = "martial"
    ranged = (
        "ammunition" in properties or name.strip().lower() in _RANGED_WITHOUT_AMMUNITION
    )
    damage_type = _name_of(weapon.get("damage_type"))
    dice = weapon.get("damage_dice")
    out: dict[str, Any] = {
        "category": f"{tier}_{'ranged' if ranged else 'melee'}",
        "damage": {
            "dice": dice.strip().lower()
            if isinstance(dice, str) and dice.strip()
            else None,
            "type": damage_type.capitalize() if damage_type else None,
        },
        "properties": properties,
    }
    if range_text:
        out["range"] = range_text
    if mastery:
        out["mastery"] = mastery
    if versatile:
        out["versatile"] = versatile.lower()
    return out


def _armour_fields(armour: dict, *, name: str, slug: str) -> dict:
    category = str(armour.get("category") or "").strip().lower()
    # Open5e files the SRD 5.2.1 Shield under "heavy"; it is a shield.
    if "shield" in slug or name.strip().lower() == "shield" or category == "shield":
        category = "shield"
    out: dict[str, Any] = {
        "category": category or None,
        "base_ac": _as_int(armour.get("ac_base")),
    }
    if category == "shield":
        return out
    if armour.get("ac_add_dexmod") is False:
        out["dex_cap"] = 0
    elif armour.get("ac_cap_dexmod") is not None:
        out["dex_cap"] = _as_int(armour.get("ac_cap_dexmod"))
    strength = _as_int(armour.get("strength_score_required"))
    if strength:
        out["str_min"] = strength
    if armour.get("grants_stealth_disadvantage") is True:
        out["stealth_disadvantage"] = True
    return out


def _item_fields(record: dict, slug: str) -> dict:
    name = str(record.get("name") or "")
    out: dict[str, Any] = {}
    weapon = record.get("weapon") if isinstance(record.get("weapon"), dict) else None
    armour = record.get("armor") if isinstance(record.get("armor"), dict) else None
    # The /weapons/ and /armor/ resources are the weapon or armour itself.
    if weapon is None and "damage_dice" in record:
        weapon = record
    if armour is None and "ac_base" in record:
        armour = record
    category_key = (
        _key_of(record.get("category"))
        if isinstance(record.get("category"), dict)
        else None
    )
    if weapon is not None:
        out["category"] = "weapon"
        out["weapon"] = _weapon_fields(weapon, name=name)
    elif armour is not None:
        out["category"] = "armor"
        out["armor"] = _armour_fields(armour, name=name, slug=slug)
    else:
        out["category"] = _ITEM_CATEGORIES.get(category_key or "", "gear")
    cost = _cost_cp(record.get("cost"))
    if cost is not None:
        out["cost_cp"] = cost
    weight = _weight_lb(record)
    if weight is not None:
        out["weight_lb"] = weight
    rarity = _key_of(record.get("rarity"))
    if rarity:
        out["rarity"] = rarity
    if record.get("requires_attunement") is True:
        out["attunement"] = True
    return out


def _spell_fields(record: dict) -> dict:
    components = [
        letter
        for flag, letter in (("verbal", "V"), ("somatic", "S"), ("material", "M"))
        if record.get(flag) is True
    ]
    classes: list[str] = []
    for item in record.get("classes") or []:
        name = _name_of(item)
        if name and name.lower() not in classes:
            classes.append(name.lower())
    out: dict[str, Any] = {
        "level": _as_int(record.get("level")),
        "school": _key_of(record.get("school")),
        "casting_time": _text_of(record.get("casting_time")),
        "range": _text_of(record.get("range_text")) or _text_of(record.get("range")),
        "components": components,
        "material": _text_of(record.get("material_specified")),
        "duration": _text_of(record.get("duration")),
        "concentration": record.get("concentration") is True,
        "ritual": record.get("ritual") is True,
        "classes": classes,
    }
    return {key: value for key, value in out.items() if value is not None}


def _feat_fields(record: dict) -> dict:
    kind = str(record.get("type") or "").strip().lower()
    out: dict[str, Any] = {}
    category = _FEAT_CATEGORIES.get(kind)
    if category:
        out["category"] = category
    prerequisite = record.get("prerequisite")
    out["prerequisites"] = (
        [prerequisite.strip()]
        if isinstance(prerequisite, str) and prerequisite.strip()
        else []
    )
    return out


def _core_traits(record: dict) -> dict[str, str]:
    """The class's "Core <Class> Traits" table, as ``{row label: text}``."""
    for feature in record.get("features") or []:
        if not isinstance(feature, dict):
            continue
        if str(feature.get("feature_type") or "").upper() != "CORE_TRAITS_TABLE":
            continue
        rows: dict[str, str] = {}
        for line in str(feature.get("desc") or "").splitlines():
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if len(cells) >= 2 and cells[0] and not set(cells[0]) <= {"-", ":"}:
                rows[cells[0].lower()] = cells[1]
        return rows
    return {}


def _class_fields(record: dict) -> dict:
    out: dict[str, Any] = {}
    hit_dice = str(
        record.get("hit_dice") or dig_text(record, "hit_points", "hit_dice") or ""
    )
    match = re.search(r"d\s*(\d+)", hit_dice, re.IGNORECASE)
    if match:
        out["hit_die"] = int(match.group(1))
    traits = _core_traits(record)
    primary = traits.get("primary ability")
    if primary:
        out["primary_ability"] = _abilities_in(primary)
    saves_text = traits.get("saving throw proficiencies")
    # The table is the book; the API's own `saving_throws` list has been seen
    # to disagree with it (Fighter: Dexterity and Strength), so it is only the
    # fallback.
    saves = _abilities_in(saves_text) if saves_text else []
    if not saves:
        for item in record.get("saving_throws") or []:
            short = _ABILITY_WORDS.get((_name_of(item) or "").lower())
            if short and short not in saves:
                saves.append(short)
    if saves:
        out["saves"] = saves
    skills_text = traits.get("skill proficiencies")
    if skills_text:
        choose = re.search(r"choose\s+(\d+)", skills_text, re.IGNORECASE)
        choices = _skills_in(skills_text)
        if choices:
            out["skill_choices"] = {
                "choose": int(choose.group(1)) if choose else len(choices),
                "from": choices,
            }
    weapons = (traits.get("weapon proficiencies") or "").lower()
    training = [tag for tag in ("simple", "martial") if tag in weapons]
    if "martial" not in training:
        if "finesse" in weapons:
            training.append("martial_finesse")
        if "light" in weapons:
            training.append("martial_light")
    if training:
        out["weapon_training"] = training
    armour = (traits.get("armor training") or "").lower()
    armour_tags = [tag for tag in ("light", "medium", "heavy") if tag in armour]
    if "shield" in armour:
        armour_tags.append("shields")
    if armour_tags:
        out["armor_training"] = armour_tags
    levels: dict[str, dict] = {}
    subclass_level = None
    for feature in record.get("features") or []:
        if not isinstance(feature, dict):
            continue
        if str(feature.get("feature_type") or "").upper() != "CLASS_LEVEL_FEATURE":
            continue
        name = _text_of(feature.get("name"))
        if not name:
            continue
        for gained in feature.get("gained_at") or []:
            level_number = _as_int(
                gained.get("level") if isinstance(gained, dict) else gained
            )
            if level_number is None or not 1 <= level_number <= 20:
                continue
            entry = levels.setdefault(str(level_number), {"grants": []})
            if name not in entry["grants"]:
                entry["grants"].append(name)
            if name.lower().endswith("subclass") and subclass_level is None:
                subclass_level = level_number
    if levels:
        out["levels"] = dict(sorted(levels.items(), key=lambda pair: int(pair[0])))
    if subclass_level is not None:
        out["subclass_level"] = subclass_level
    parent = record.get("subclass_of")
    if parent:
        out["subclass_of"] = _slug_part(_key_of(parent))
    return out


def dig_text(record: dict, *keys: str) -> str | None:
    current: Any = record
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current if isinstance(current, str) else None


def _species_fields(record: dict) -> dict:
    out: dict[str, Any] = {}
    grants: list[str] = []
    for trait in record.get("traits") or []:
        if not isinstance(trait, dict):
            continue
        kind = str(trait.get("type") or "").upper()
        desc = str(trait.get("desc") or "")
        if kind == "SIZE":
            # In the order the text gives them: "Medium … or Small …" is a
            # Medium species that may choose to be Small.
            found = sorted(
                (match.start(), size)
                for size in _SIZES
                if (match := re.search(rf"\b{size}\b", desc))
            )
            sizes = [size for _index, size in found]
            if sizes:
                out["size"] = sizes[0]
                if len(sizes) > 1:
                    out["size_choices"] = sizes
        elif kind == "SPEED":
            speed = _as_int(desc)
            if speed is not None:
                out["speed"] = speed
        else:
            name = _text_of(trait.get("name"))
            if name:
                grants.append(name)
    out["traits"] = grants
    parent = record.get("subspecies_of") or record.get("subrace_of")
    if parent:
        out["ancestry"] = _slug_part(_key_of(parent))
    return out


def _background_fields(record: dict) -> dict:
    out: dict[str, Any] = {}
    for benefit in record.get("benefits") or []:
        if not isinstance(benefit, dict):
            continue
        kind = str(benefit.get("type") or "").strip().lower()
        desc = str(benefit.get("desc") or "").strip()
        if kind == "ability_score":
            out["ability_scores"] = _abilities_in(desc)
        elif kind == "feat":
            name = re.split(r"\s*[\(\[]", desc, maxsplit=1)[0].strip()
            if name:
                out["feat"] = slugify(name, fallback="") or None
        elif kind == "skill_proficiency":
            out["skills"] = _skills_in(desc)
        elif kind == "tool_proficiency":
            out["tool"] = desc
        elif kind == "equipment":
            out["equipment"] = desc
    return {key: value for key, value in out.items() if value is not None}


def _condition_fields(record: dict) -> dict:
    """Exhaustion is the SRD 5.2.1's one condition with levels."""
    slug = _record_slug(record)
    return {"value": slug.endswith("exhaustion")}


def record_fields(record: dict, resource: str | None, slug: str) -> dict:
    """The ``fields`` for one Open5e record, or ``{}`` for a kind with none."""
    if resource == "items":
        return _item_fields(record, slug)
    if resource == "spells":
        return _spell_fields(record)
    if resource == "feats":
        return _feat_fields(record)
    if resource == "classes":
        return _class_fields(record)
    if resource in ("species", "races"):
        return _species_fields(record)
    if resource == "backgrounds":
        return _background_fields(record)
    if resource == "conditions":
        return _condition_fields(record)
    return {}


# ── Reading ───────────────────────────────────────────────────────────────────

_MAX_MEMBER_BYTES = 64 * 1024 * 1024

_STRONG_MARKERS = (
    "api.open5e.com",
    '"document__key"',
    '"speed_all"',
    '"saving_throws_all"',
    '"skill_bonuses_all"',
    '"challenge_rating_decimal"',
    '"initialHeaderLevel"',
)
_WEAK_MARKERS = (
    '"ability_scores"',
    '"challenge_rating"',
    '"ruleset"',
    '"armor_detail"',
    '"hit_dice"',
    '"is_subrace"',
)


def _records_from_payload(payload: Any) -> list[dict]:
    """Pull the record list out of any of the shapes Open5e is saved in."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if not isinstance(payload, dict):
        return []
    results = payload.get("results")
    if isinstance(results, list):
        return [item for item in results if isinstance(item, dict)]
    if isinstance(payload.get("name"), str) or isinstance(payload.get("key"), str):
        return [payload]
    records: list[dict] = []
    for key in sorted(payload):
        value = payload[key]
        if isinstance(value, list):
            records.extend(item for item in value if isinstance(item, dict))
    return records


def _load_json(raw: bytes, where: str) -> Any:
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise AdapterError(f"{where} is not UTF-8 text, so it cannot be JSON.") from exc
    except json.JSONDecodeError as exc:
        raise AdapterError(
            f"{where} is not valid JSON (line {exc.lineno}, column {exc.colno}): "
            f"{exc.msg}."
        ) from exc


class Open5eAdapter:
    """Adapter for Open5e v2 data (see the module docstring)."""

    format_id = FORMAT_ID
    display_name = "Open5e"
    extensions = (".json", ".zip")

    def sniff(self, filename: str, head: bytes) -> bool:
        try:
            name = (filename or "").lower()
            if name.endswith(".zip"):
                # A zip's first bytes say nothing about its contents, so the
                # only cheap evidence is the name. Open5e is last in the
                # detection order, so being conservative here costs little.
                return "open5e" in name
            if "." in name.rsplit("/", 1)[-1] and not name.endswith(".json"):
                return False
            text = head.decode("utf-8", "ignore")
            if not text.lstrip().startswith(("{", "[")):
                return False
            if any(marker in text for marker in _STRONG_MARKERS):
                return True
            return '"document"' in text and any(
                marker in text for marker in _WEAK_MARKERS
            )
        except Exception:
            # sniff must never raise: an unreadable head is simply "not mine".
            return False

    # -- reading ------------------------------------------------------------

    def _read_sources(self, path: Path) -> list[tuple[str, bytes]]:
        """(label, bytes) for every JSON document in a file, folder or zip."""
        if not path.exists():
            raise AdapterError(f"No such file or directory: {path.name}")
        if path.is_dir():
            files = sorted(p for p in path.rglob("*.json") if p.is_file())
            if not files:
                raise AdapterError(
                    f"{path.name} contains no .json files, so there is no "
                    "Open5e data to read."
                )
            return [
                (str(p.relative_to(path)).replace("\\", "/"), p.read_bytes())
                for p in files
            ]
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as archive:
                check_archive(archive, path.name)
                members = sorted(
                    (
                        info
                        for info in archive.infolist()
                        if not info.is_dir()
                        and info.filename.lower().endswith(".json")
                        and not info.filename.startswith("__MACOSX/")
                    ),
                    key=lambda info: info.filename,
                )
                if not members:
                    raise AdapterError(
                        f"{path.name} contains no .json files, so there is no "
                        "Open5e data to read."
                    )
                sources: list[tuple[str, bytes]] = []
                for info in members:
                    if info.file_size > _MAX_MEMBER_BYTES:
                        raise AdapterError(
                            f"{info.filename} is larger than 64 MiB; split the "
                            "export into smaller files."
                        )
                    sources.append((info.filename, read_member(archive, info)))
                return sources
        return [(path.name, path.read_bytes())]

    def read(
        self, path: Path, *, system_hint: str | None
    ) -> tuple[PackMeta, Iterator[NormalizedRecord]]:
        # Parsing is eager, mapping is lazy: the pack's licence is "the one
        # licence every record shares", which cannot be known without seeing
        # every document key first. The pipeline caps uploads at 50 MiB, so
        # holding the parsed records is bounded.
        raw: list[tuple[dict, str]] = []
        for where, blob in self._read_sources(Path(path)):
            if not blob.strip():
                continue
            raw.extend(
                (record, where)
                for record in _records_from_payload(_load_json(blob, where))
            )

        if not raw:
            raise AdapterError(
                "No Open5e records were found. Expected a v2 API page "
                '({"results": [...]}), a JSON array of records, or a zip or '
                "folder of those."
            )

        documents: list[str] = []
        seen: set[str] = set()
        licences: set[Licence | None] = set()
        unlicensed: dict[str, int] = {}
        unnamed = 0
        unrecognised = 0
        for record, _ in raw:
            key = _document_key(record)
            if key and key not in seen:
                seen.add(key)
                documents.append(key)
            licence = licence_for_document(key)
            licences.add(licence)
            if licence is None:
                label = key or "(no document)"
                unlicensed[label] = unlicensed.get(label, 0) + 1
            if not str(record.get("name") or "").strip() or not _record_slug(record):
                unnamed += 1
            elif detect_resource(record) is None:
                unrecognised += 1

        meta = _pack_meta(Path(path), sorted(documents), licences)
        warnings = _warnings(unlicensed, unnamed, unrecognised, licences)
        if warnings:
            meta.extra["warnings"] = warnings
        return meta, _iter_records(raw)


def _iter_records(raw: list[tuple[dict, str]]) -> Iterator[NormalizedRecord]:
    for record, where in raw:
        mapped = map_record(record, path=where)
        if mapped is not None:
            yield mapped


def _warnings(
    unlicensed: dict[str, int],
    unnamed: int,
    unrecognised: int,
    licences: set[Licence | None],
) -> list[str]:
    """Adapter-side warnings, handed to the pipeline via ``meta.extra``.

    Everything here is a thing the importer should be told but that must not
    stop an import: an unrecognised document is imported without a licence
    rather than refused, and a record whose shape we cannot place is imported
    as ``other`` rather than dropped.
    """
    messages: list[str] = []
    for key, count in sorted(unlicensed.items()):
        messages.append(
            f"{count} record(s) come from the Open5e document {key!r}, which "
            "Wayside Table has no license record for; they import without a "
            "license and are withheld from export."
        )
    if len({licence for licence in licences if licence is not None}) > 1:
        ids = sorted(
            {licence.id or "unknown" for licence in licences if licence is not None}
        )
        messages.append(
            "This pack mixes more than one license ("
            + ", ".join(ids)
            + "); the pack declares none and each record carries its own."
        )
    if unnamed:
        messages.append(
            f"{unnamed} record(s) had no usable name or key and were skipped."
        )
    if unrecognised:
        messages.append(
            f"{unrecognised} record(s) did not match a known Open5e resource "
            "and import as 'other'."
        )
    return messages


def _pack_meta(
    path: Path, documents: list[str], licences: set[Licence | None]
) -> PackMeta:
    if documents:
        key = "open5e-" + "-".join(documents) if len(documents) <= 3 else "open5e-mixed"
        names = [document_display_name(doc) for doc in documents]
        name = "Open5e: " + ", ".join(names[:3])
        if len(names) > 3:
            name += f", and {len(names) - 3} more"
        publishers = {document_publisher(doc) for doc in documents}
        publishers.discard(None)
        publisher = publishers.pop() if len(publishers) == 1 else None
    else:
        key = f"open5e-{slugify(path.stem) or 'import'}"
        name = f"Open5e: {path.stem or 'import'}"
        publisher = None

    shared = licences.pop() if len(licences) == 1 else None
    return PackMeta(
        key=key,
        name=name,
        version=None,
        system_key="dnd5e",
        publisher=publisher,
        description=(
            "Imported from Open5e ("
            + (", ".join(documents) if documents else "unknown document")
            + ")."
        ),
        language="en",
        licence=shared or UNKNOWN_LICENCE,
        source_format=FORMAT_ID,
        extra={"documents": documents},
    )


#: The registry instance (see ``app/reference/adapters/__init__.py``).
adapter = Open5eAdapter()
