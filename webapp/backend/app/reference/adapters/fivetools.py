"""5etools homebrew JSON → normalised content-pack records (#553).

A 5etools homebrew file is one JSON object: a ``_meta`` block naming the source,
and alongside it one array per content type (``monster``, ``spell``, ``item``,
``condition``, …). There is no schema version to branch on and homebrew authors
routinely emit fields the published schema does not describe, so this adapter is
written to *never* fail on the shape of an individual entity — only on a file
that is not JSON, or is JSON that is not an object. Anything it cannot map is
kept verbatim in the record's ``extra`` so an export can round-trip it.

Two pieces do the real work:

``render_tags``
    5etools embeds its own inline markup in otherwise-plain strings —
    ``{@hit 5}``, ``{@damage 1d6+3}``, ``{@condition frightened}``. Left alone it
    would land in the search index and in a GM's face. It is rendered to plain
    text here rather than dropped, because the numbers inside those tags are
    usually the only place the number appears.

``entries_to_markdown``
    5etools' recursive ``entries`` structure (strings, ``{type: "entries"}``
    nests, lists, tables, insets) flattened to Markdown.
"""

from __future__ import annotations

import json
import logging
import re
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


def _markdown(value: object) -> str:
    """Source text → safe Markdown, through the pipeline's own sanitiser.

    ``sanitize_markdown`` and not ``sanitize.to_markdown``: the latter is only
    the markdownify half, so on its own it would run a converter over
    unsanitised HTML — the exact hole ``nh3.clean`` is there to close — and
    would mangle the plain prose that most of a 5etools entry actually is.

    Applied to each fragment a body is assembled from rather than to the
    finished body, so what ``entries_to_markdown`` joins together is already
    markup-free. The pipeline sanitises the assembled body again on the way to
    the database; that second pass is then a no-op, instead of an HTML
    converter running over Markdown this module wrote.
    """
    if value is None:
        return ""
    return sanitize.sanitize_markdown(value if isinstance(value, str) else str(value))


def _plain(value: object) -> str:
    """*value* as one line of safe plain text — names, codes, short scalars.

    Note the 200-character cap that comes with ``sanitize_summary``: a field
    that runs longer than that arrives elided. That is the right trade for a
    facet; anything that has to be complete belongs in ``body_md`` or ``extra``.
    """
    if value is None:
        return ""
    return sanitize.sanitize_summary(value if isinstance(value, str) else str(value))


def _notice(value: object) -> str | None:
    """A licence notice, complete and as written: it is only of use whole."""
    text = value.replace("\x00", "").strip() if isinstance(value, str) else ""
    return text or None


def _summary(value: object) -> str:
    """A record summary: one line of plain text, at most 200 characters."""
    return _plain(value)


# ── The arrays we know about ─────────────────────────────────────────────────
#
# Anything not listed imports as `other` with the raw object kept, which is the
# whole point: a homebrew file with a `psionic` or `deck` array is still worth
# importing as searchable text.

_KIND_BY_ARRAY: dict[str, str] = {
    "monster": "creature",
    "spell": "spell",
    "item": "item",
    "baseitem": "item",
    "condition": "condition",
    "disease": "condition",
    "status": "condition",
    "action": "action",
    "feat": "feat",
    "trap": "hazard",
    "hazard": "hazard",
    "variantrule": "rule",
    "class": "class",
    "subclass": "class",
    "background": "background",
    "race": "other",
    "subrace": "other",
    "optionalfeature": "other",
    "object": "other",
}

# `_meta` aside, these bookkeeping arrays carry no content of their own.
_IGNORED_ARRAYS = frozenset(
    {
        "_meta",
        "monsterFluff",
        "spellFluff",
        "itemFluff",
        "raceFluff",
        "backgroundFluff",
        "conditionFluff",
        "objectFluff",
        "trapFluff",
        "featFluff",
        "itemEntry",
        "itemProperty",
        "itemType",
        "makebrewCreatureTrait",
    }
)

_UNKNOWN_LICENCE = Licence(
    id=None, name=None, url=None, notice=None, redistributable=None
)

_SIZES = {
    "T": "Tiny",
    "S": "Small",
    "M": "Medium",
    "L": "Large",
    "H": "Huge",
    "G": "Gargantuan",
}

_SCHOOLS = {
    "A": "abjuration",
    "C": "conjuration",
    "D": "divination",
    "E": "enchantment",
    "V": "evocation",
    "I": "illusion",
    "N": "necromancy",
    "T": "transmutation",
    "P": "psionic",
}

_ALIGNMENTS = {
    "L": "lawful",
    "N": "neutral",
    "C": "chaotic",
    "G": "good",
    "E": "evil",
    "U": "unaligned",
    "A": "any alignment",
    "NX": "neutral",
    "NY": "neutral",
}

_ATTACK_KINDS = {
    "m": "Melee Attack",
    "r": "Ranged Attack",
    "mw": "Melee Weapon Attack",
    "rw": "Ranged Weapon Attack",
    "ms": "Melee Spell Attack",
    "rs": "Ranged Spell Attack",
    "mp": "Melee Power Attack",
    "rp": "Ranged Power Attack",
    "ma": "Melee Attack",
    "ra": "Ranged Attack",
}

_ITEM_TYPES = {
    "$": "treasure",
    "A": "ammunition",
    "AF": "ammunition",
    "AT": "artisan's tools",
    "EM": "eldritch machine",
    "EXP": "explosive",
    "FD": "food and drink",
    "G": "adventuring gear",
    "GS": "gaming set",
    "HA": "heavy armor",
    "INS": "instrument",
    "LA": "light armor",
    "M": "melee weapon",
    "MA": "medium armor",
    "MNT": "mount",
    "MR": "master rune",
    "OTH": "other",
    "P": "potion",
    "R": "ranged weapon",
    "RD": "rod",
    "RG": "ring",
    "S": "shield",
    "SC": "scroll",
    "SCF": "spellcasting focus",
    "SHP": "vehicle (water)",
    "T": "tools",
    "TAH": "tack and harness",
    "TG": "trade good",
    "VEH": "vehicle (land)",
    "WD": "wand",
}

_TRAP_TYPES = {
    "MECH": "mechanical trap",
    "MAG": "magical trap",
    "SMPL": "simple trap",
    "CMPX": "complex trap",
    "HAZ": "hazard",
    "WTH": "weather hazard",
    "ENV": "environmental hazard",
    "WLD": "wilderness hazard",
    "GEN": "generic trap",
    "EST": "eldritch storm",
}

_RULE_TYPES = {
    "C": "core rule",
    "O": "optional rule",
    "V": "variant rule",
    "VO": "variant optional rule",
    "VV": "variant variant rule",
    "U": "unofficial rule",
}

# The monster arrays rendered into `body_md`, in the order a stat block uses.
_MONSTER_SECTIONS: tuple[tuple[str, str], ...] = (
    ("trait", "Traits"),
    ("spellcasting", "Spellcasting"),
    ("action", "Actions"),
    ("bonus", "Bonus Actions"),
    ("reaction", "Reactions"),
    ("legendary", "Legendary Actions"),
    ("mythic", "Mythic Actions"),
)

_MAX_ENTRY_DEPTH = 12


# ── Inline tag rendering ─────────────────────────────────────────────────────

# Deliberately excludes `{` and `}` from the body so that `sub` matches the
# *innermost* tag first; nesting is resolved by iterating.
_TAG_RE = re.compile(r"\{@(?P<tag>[A-Za-z0-9]+)(?:[ \t]+(?P<body>[^{}]*))?\}")

# Tags whose third pipe-part, when present, is the author's display text
# (`{@spell fireball|XPHB|a ball of fire}`); otherwise the first part is the name.
_LINK_TAGS = frozenset(
    {
        "action",
        "adventure",
        "background",
        "book",
        "boon",
        "charoption",
        "class",
        "classFeature",
        "condition",
        "creature",
        "cult",
        "deity",
        "deck",
        "disease",
        "feat",
        "filter",
        "hazard",
        "item",
        "itemProperty",
        "itemType",
        "language",
        "object",
        "optfeature",
        "psionic",
        "race",
        "reward",
        "sense",
        "skill",
        "spell",
        "status",
        "subclassFeature",
        "table",
        "trap",
        "variantrule",
        "vehicle",
        "vehupgrade",
    }
)

# Tags whose *second* part, when present, is a display override.
_DISPLAY_SECOND = frozenset(
    {"damage", "dice", "d20", "hitYourSpellAttack", "chance", "coinflip"}
)


def _tag_parts(body: str | None) -> list[str]:
    if not body:
        return [""]
    return [part.strip() for part in body.split("|")]


def _render_one_tag(tag: str, body: str | None) -> str:
    parts = _tag_parts(body)
    first = parts[0]

    if tag == "hit":
        try:
            return f"{int(first):+d} to hit"
        except (TypeError, ValueError):
            return f"{first} to hit" if first else ""
    if tag == "dc":
        return f"DC {first}" if first else "DC"
    if tag == "atk":
        codes = [code.strip().lower() for code in first.split(",") if code.strip()]
        names = [_ATTACK_KINDS.get(code) for code in codes]
        if names and all(names):
            # "mw,rw" reads as "Melee or Ranged Weapon Attack", not two attacks.
            if len(names) == 2 and names[0].split()[1:] == names[1].split()[1:]:
                tail = " ".join(names[0].split()[1:])
                return f"{names[0].split()[0]} or {names[1].split()[0]} {tail}"
            return " or ".join(n for n in names if n)
        return first or "Attack"
    if tag == "h":
        return "Hit: "
    if tag == "m":
        return "Miss: "
    if tag == "recharge":
        return f"(Recharge {first}–6)" if first else "(Recharge 6)"
    if tag == "chance":
        return f"{first} percent" if first else ""
    if tag == "hitYourSpellAttack":
        return "your spell attack modifier"
    if tag in ("scaledice", "scaledamage"):
        return parts[2] if len(parts) > 2 and parts[2] else first
    if tag in _DISPLAY_SECOND:
        return parts[1] if len(parts) > 1 and parts[1] else first
    if tag in _LINK_TAGS:
        return parts[2] if len(parts) > 2 and parts[2] else first
    # Unknown tag: keep its text argument rather than guessing or dropping it.
    return first


# `{@hit 7}` is "+7 to hit" read on its own, but 5etools' own text writes
# "{@hit 7} to hit" — the tag *and* the phrase. Rendering the tag in full and
# then collapsing the repeat gets both readings right; choosing one would be
# wrong on the other half of the corpus.
_DOUBLED_TO_HIT = re.compile(r"to hit\s+to hit\b", re.IGNORECASE)


def render_tags(text: str) -> str:
    """Replace 5etools inline ``{@tag …}`` markup in *text* with plain text.

    Iterates because tags nest (``{@damage {@dice 1d6}}``); the pattern matches
    only tags with no brace inside, so each pass resolves the innermost layer.
    """
    if not text or "{@" not in text:
        return text
    for _ in range(6):
        new = _TAG_RE.sub(
            lambda m: _render_one_tag(m.group("tag"), m.group("body")), text
        )
        if new == text:
            break
        text = new
    return _DOUBLED_TO_HIT.sub("to hit", text)


def _clean(value: object) -> str:
    """Source text → plain Markdown-safe text: HTML stripped, 5etools tags rendered."""
    return render_tags(_markdown(value))


# ── `entries` → Markdown ─────────────────────────────────────────────────────


def _inline(entry: Any, depth: int) -> str:
    """*entry* collapsed to a single line — for list items and table cells."""
    blocks = _render_entry(entry, depth)
    return " ".join(block.replace("\n", " ") for block in blocks).strip()


def _render_table(entry: dict, depth: int) -> list[str]:
    labels = [_inline(label, depth + 1) for label in entry.get("colLabels") or []]
    rows = entry.get("rows")
    rows = rows if isinstance(rows, list) else []
    width = max([len(labels)] + [len(r) for r in rows if isinstance(r, list)] or [0])
    if width == 0:
        return []
    if not labels:
        labels = [""] * width
    labels += [""] * (width - len(labels))
    lines = ["| " + " | ".join(labels) + " |", "|" + "|".join([" --- "] * width) + "|"]
    for row in rows:
        cells = row if isinstance(row, list) else [row]
        rendered = [_inline(cell, depth + 1) for cell in cells]
        rendered += [""] * (width - len(rendered))
        lines.append("| " + " | ".join(rendered[:width]) + " |")
    caption = entry.get("caption")
    block = "\n".join(lines)
    return [f"**{_clean(caption)}**\n{block}"] if caption else [block]


def _render_spellcasting(entry: dict, depth: int) -> list[str]:
    blocks: list[str] = []
    blocks += _render_entries(entry.get("headerEntries"), depth + 1)
    for key in ("will", "daily", "weekly", "monthly", "yearly", "rest", "spells"):
        group = entry.get(key)
        if isinstance(group, dict):
            for slot, value in group.items():
                spells = value.get("spells") if isinstance(value, dict) else value
                names = [_inline(s, depth + 1) for s in spells or []]
                if names:
                    blocks.append(f"- *{key} ({slot})*: " + ", ".join(names))
        elif isinstance(group, list):
            names = [_inline(s, depth + 1) for s in group]
            if names:
                blocks.append(f"- *{key}*: " + ", ".join(names))
    blocks += _render_entries(entry.get("footerEntries"), depth + 1)
    return [b for b in blocks if b]


def _render_entry(entry: Any, depth: int = 0) -> list[str]:
    """One 5etools entry → a list of Markdown blocks. Never raises."""
    if depth > _MAX_ENTRY_DEPTH:
        return []
    if entry is None:
        return []
    if isinstance(entry, str):
        text = _clean(entry)
        return [text] if text else []
    if isinstance(entry, (int, float, bool)):
        return [str(entry)]
    if isinstance(entry, list):
        return _render_entries(entry, depth)
    if not isinstance(entry, dict):
        return []

    etype = entry.get("type") or "entries"
    name = entry.get("name")

    if etype == "table":
        return _render_table(entry, depth)

    if etype == "spellcasting":
        blocks = _render_spellcasting(entry, depth)
        return _prefix_name(name, blocks)

    if etype == "list":
        items = entry.get("items")
        items = items if isinstance(items, list) else []
        lines = []
        for item in items:
            rendered = _inline(item, depth + 1)
            if rendered:
                lines.append(f"- {rendered}")
        blocks = ["\n".join(lines)] if lines else []
        return _prefix_name(name, blocks)

    if etype in ("item", "itemSub", "itemSpell"):
        body = _render_entries(entry.get("entries"), depth + 1)
        if entry.get("entry") is not None:
            body = _render_entry(entry["entry"], depth + 1) + body
        text = " ".join(b.replace("\n", " ") for b in body).strip()
        if name and text:
            return [f"**{_clean(name)}** {text}"]
        if name:
            return [f"**{_clean(name)}**"]
        return [text] if text else []

    children = entry.get("entries")
    if children is None and entry.get("entry") is not None:
        children = [entry["entry"]]
    blocks = _render_entries(children, depth + 1)

    if etype in ("inset", "insetReadaloud", "quote"):
        quoted = [
            "\n".join(f"> {line}" for line in block.split("\n")) for block in blocks
        ]
        return _prefix_name(name, quoted, heading=True)

    if etype == "section":
        return _prefix_name(name, blocks, heading=depth == 0)

    return _prefix_name(name, blocks)


def _prefix_name(
    name: object, blocks: list[str], *, heading: bool = False
) -> list[str]:
    """Attach *name* to *blocks* as a heading, or as a bold run-in lead."""
    if not name:
        return blocks
    label = _clean(name)
    if not label:
        return blocks
    if heading:
        return [f"### {label}", *blocks]
    if not blocks:
        return [f"**{label}.**"]
    first = blocks[0]
    if first.startswith(("#", ">", "|", "-")):
        return [f"**{label}.**", *blocks]
    return [f"**{label}.** {first}", *blocks[1:]]


def _render_entries(entries: Any, depth: int = 0) -> list[str]:
    if entries is None:
        return []
    if not isinstance(entries, list):
        return _render_entry(entries, depth)
    blocks: list[str] = []
    for entry in entries:
        blocks.extend(_render_entry(entry, depth))
    return blocks


def entries_to_markdown(entries: Any) -> str:
    """A 5etools ``entries`` value rendered as Markdown."""
    return "\n\n".join(block for block in _render_entries(entries) if block).strip()


# ── Scalar coercions ─────────────────────────────────────────────────────────


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        match = re.search(r"-?\d+", value)
        if match:
            try:
                return int(match.group(0))
            except ValueError:
                return None
    return None


def _as_float(value: Any) -> float | None:
    """A number, or a fraction like ``1/4``. ``None`` when it is neither."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        match = re.fullmatch(r"(-?\d+)\s*/\s*(\d+)", text)
        if match:
            denominator = int(match.group(2))
            return int(match.group(1)) / denominator if denominator else None
        try:
            return float(text)
        except ValueError:
            return None
    return None


def _first_ac(ac: Any) -> int | None:
    """5etools ``ac`` is a list mixing ints and ``{"ac": n, "from": [...]}``."""
    candidates = ac if isinstance(ac, list) else [ac]
    for item in candidates:
        if isinstance(item, dict):
            value = _as_int(item.get("ac"))
        else:
            value = _as_int(item)
        if value is not None:
            return value
    return None


def _hit_points(hp: Any) -> tuple[int | None, str | None]:
    """``(average, special)`` — a monster may declare either, or neither.

    ``hp.formula`` is deliberately not turned into a number: the schema's
    ``hit_points`` is an int, and rolling dice at import time would invent a
    figure the source never stated. It survives in ``extra``.
    """
    if isinstance(hp, dict):
        special = _plain(hp.get("special")) or None
        return _as_int(hp.get("average")), special
    return _as_int(hp), None


_SPEED_ORDER = ("walk", "burrow", "climb", "fly", "swim")


def _speed_string(speed: Any) -> str | None:
    if speed is None:
        return None
    if isinstance(speed, str):
        return _plain(speed) or None
    if isinstance(speed, (int, float)) and not isinstance(speed, bool):
        return f"{int(speed)} ft."
    if not isinstance(speed, dict):
        return None
    hover = bool(speed.get("canHover"))
    keys = [k for k in _SPEED_ORDER if k in speed]
    keys += [
        k
        for k in speed
        if k not in _SPEED_ORDER and k not in ("canHover", "alternate", "choose")
    ]
    parts: list[str] = []
    for key in keys:
        value = speed[key]
        condition = ""
        if isinstance(value, dict):
            condition = _plain(value.get("condition") or "")
            value = value.get("number")
        amount = _as_int(value)
        if amount is None:
            if isinstance(speed[key], bool) and speed[key]:
                parts.append(str(key))
            continue
        label = "" if key == "walk" else f"{key} "
        piece = f"{label}{amount} ft."
        if key == "fly" and hover:
            piece += " (hover)"
        if condition:
            piece += f" {condition}" if condition.startswith("(") else f" ({condition})"
        parts.append(piece)
    return ", ".join(parts) or None


def _challenge_rating(cr: Any) -> tuple[str | None, float | None]:
    if isinstance(cr, dict):
        cr = cr.get("cr")
    if cr is None:
        return None, None
    if isinstance(cr, bool):
        return None, None
    if isinstance(cr, (int, float)):
        text = str(int(cr)) if float(cr).is_integer() else str(cr)
        return text, float(cr)
    text = _plain(cr)
    return (text or None), _as_float(text)


def _size_label(size: Any) -> str | None:
    values = size if isinstance(size, list) else [size]
    for value in values:
        if not isinstance(value, str):
            continue
        code = value.strip()
        if code.upper() in _SIZES:
            return _SIZES[code.upper()]
        if code.title() in _SIZES.values():
            return code.title()
    return None


def _creature_type(type_: Any) -> tuple[str | None, list[str]]:
    """``(base type, tags)`` from a string or ``{"type": …, "tags": [...]}``."""
    if isinstance(type_, str):
        return _plain(type_) or None, []
    if not isinstance(type_, dict):
        return None, []
    base = type_.get("type")
    if isinstance(base, dict):
        choices = base.get("choose")
        base = choices[0] if isinstance(choices, list) and choices else None
    base_text = _plain(base) or None if base is not None else None
    tags: list[str] = []
    for tag in type_.get("tags") or []:
        if isinstance(tag, dict):
            text = " ".join(_plain(tag.get(k)) for k in ("prefix", "tag") if tag.get(k))
        else:
            text = _plain(tag)
        if text:
            tags.append(text.strip())
    return base_text, tags


def _alignment_string(alignment: Any) -> str | None:
    if alignment is None:
        return None
    if isinstance(alignment, str):
        return _ALIGNMENTS.get(alignment.upper(), _plain(alignment)) or None
    if not isinstance(alignment, list):
        return None
    words: list[str] = []
    for item in alignment:
        if isinstance(item, dict):
            if item.get("special"):
                words.append(_plain(item["special"]))
                continue
            nested = _alignment_string(item.get("alignment"))
            if nested:
                words.append(nested)
            continue
        if isinstance(item, str):
            words.append(_ALIGNMENTS.get(item.upper(), item))
    # ["L","N","C","G","N","E"] is 5etools for "any alignment".
    if len({w for w in words if w}) > 3:
        return "any alignment"
    return " ".join(w for w in words if w) or None


def _pipe_head(value: Any) -> str | None:
    """``"M|PHB"`` → ``"M"``: 5etools appends the defining source after a pipe."""
    text = _plain(value)
    return text.split("|")[0].strip() or None if text else None


# ── Per-kind mapping ─────────────────────────────────────────────────────────


def _stats_envelope(values: dict[str, Any]) -> dict | None:
    kept = {k: v for k, v in values.items() if v is not None}
    if not kept:
        return None
    return {"system": "dnd5e", "schema_version": 1, "values": kept}


def _monster_body(obj: dict) -> str:
    blocks: list[str] = []
    for key, heading in _MONSTER_SECTIONS:
        items = obj.get(key)
        if not items:
            continue
        rendered = _render_entries(items if isinstance(items, list) else [items])
        rendered = [b for b in rendered if b]
        if not rendered:
            continue
        blocks.append(f"## {heading}")
        if key == "legendary" and obj.get("legendaryHeader"):
            blocks.extend(b for b in _render_entries(obj["legendaryHeader"]) if b)
        blocks.extend(rendered)
    return "\n\n".join(blocks).strip()


_MONSTER_CONSUMED = frozenset(
    {
        "name",
        "source",
        "ac",
        "hp",
        "speed",
        "cr",
        "str",
        "dex",
        "con",
        "int",
        "wis",
        "cha",
        "size",
        "type",
        "alignment",
        "environment",
        "legendaryHeader",
        *(key for key, _ in _MONSTER_SECTIONS),
    }
)


def _map_monster(obj: dict) -> dict:
    creature_type, type_tags = _creature_type(obj.get("type"))
    alignment = _alignment_string(obj.get("alignment"))
    size = _size_label(obj.get("size"))
    cr_text, cr_value = _challenge_rating(obj.get("cr"))
    hp_average, hp_special = _hit_points(obj.get("hp"))

    traits = [t for t in ([creature_type] + type_tags + [alignment]) if t]
    for environment in obj.get("environment") or []:
        text = _plain(environment)
        if text:
            traits.append(text)

    values = {
        "armor_class": _first_ac(obj.get("ac")),
        "hit_points": hp_average,
        "speed": _speed_string(obj.get("speed")),
        "challenge_rating": cr_text,
        "strength": _as_int(obj.get("str")),
        "dexterity": _as_int(obj.get("dex")),
        "constitution": _as_int(obj.get("con")),
        "intelligence": _as_int(obj.get("int")),
        "wisdom": _as_int(obj.get("wis")),
        "charisma": _as_int(obj.get("cha")),
        "size": size,
        "creature_type": creature_type,
    }

    descriptor = ", ".join(
        part
        for part in (" ".join(p for p in (size, creature_type) if p), alignment)
        if part
    )
    summary_bits = [descriptor] if descriptor else []
    if cr_text:
        summary_bits.append(f"CR {cr_text}")
    if hp_special:
        summary_bits.append(f"HP {hp_special}")

    extra: dict[str, Any] = {}
    if hp_special:
        extra["hp_special"] = hp_special

    return {
        "level": cr_value,
        "traits": _dedupe(traits),
        "summary": _summary(" · ".join(summary_bits)),
        "body_md": _monster_body(obj),
        "stats": _stats_envelope(values),
        "consumed": _MONSTER_CONSUMED,
        "extra": extra,
    }


def _spell_time(time: Any) -> str | None:
    items = time if isinstance(time, list) else [time]
    parts = []
    for item in items:
        if isinstance(item, dict):
            number = _as_int(item.get("number"))
            unit = _plain(item.get("unit"))
            piece = " ".join(str(p) for p in (number, unit) if p)
            condition = _plain(item.get("condition"))
            if condition:
                piece = f"{piece}, {condition}"
            if piece:
                parts.append(piece)
        elif item is not None:
            text = _plain(item)
            if text:
                parts.append(text)
    return ", ".join(parts) or None


def _spell_distance(distance: Any) -> str | None:
    if isinstance(distance, dict):
        amount = _as_int(distance.get("amount"))
        unit = _plain(distance.get("type")) or ""
        if amount is not None:
            return f"{amount} {unit}".strip()
        return unit.capitalize() or None
    return _plain(distance) or None


def _spell_range(rng: Any) -> str | None:
    if not isinstance(rng, dict):
        return _plain(rng) or None
    rtype = _plain(rng.get("type"))
    distance = _spell_distance(rng.get("distance"))
    if rtype in ("point", ""):
        return distance
    if distance:
        return f"Self ({distance} {rtype})" if rtype != "special" else distance
    return rtype.capitalize() or None


def _spell_duration(duration: Any) -> str | None:
    items = duration if isinstance(duration, list) else [duration]
    parts: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            text = _plain(item)
            if text:
                parts.append(text)
            continue
        dtype = _plain(item.get("type"))
        if dtype == "instant":
            parts.append("Instantaneous")
            continue
        if dtype == "permanent":
            ends = ", ".join(_plain(e) for e in item.get("ends") or [])
            parts.append(f"Until {ends}" if ends else "Permanent")
            continue
        inner = item.get("duration")
        amount = _as_int(inner.get("amount")) if isinstance(inner, dict) else None
        unit = _plain(inner.get("type")) if isinstance(inner, dict) else ""
        text = f"{amount} {unit}".strip() if amount is not None else (unit or dtype)
        if item.get("concentration"):
            text = f"Concentration, up to {text}"
        if text:
            parts.append(text)
    return ", ".join(p for p in parts if p) or None


_SPELL_CONSUMED = frozenset(
    {
        "name",
        "source",
        "level",
        "school",
        "time",
        "range",
        "duration",
        "entries",
        "entriesHigherLevel",
        "meta",
    }
)


def _map_spell(obj: dict) -> dict:
    level = _as_int(obj.get("level"))
    school = _SCHOOLS.get(
        (obj.get("school") or "").upper() if isinstance(obj.get("school"), str) else "",
        _plain(obj.get("school")) or None,
    )
    traits = [
        value
        for value in (
            school,
            _spell_time(obj.get("time")),
            _spell_range(obj.get("range")),
            _spell_duration(obj.get("duration")),
        )
        if value
    ]
    meta = obj.get("meta") if isinstance(obj.get("meta"), dict) else {}
    if meta.get("ritual"):
        traits.append("ritual")

    blocks = [entries_to_markdown(obj.get("entries"))]
    higher = entries_to_markdown(obj.get("entriesHigherLevel"))
    if higher:
        blocks.append("## At Higher Levels")
        blocks.append(higher)

    if level == 0:
        descriptor = f"{school.capitalize()} cantrip" if school else "Cantrip"
    elif level is not None:
        descriptor = f"level {level} {school}" if school else f"level {level} spell"
    else:
        descriptor = school or ""

    return {
        "level": float(level) if level is not None else None,
        "traits": _dedupe(traits),
        "summary": _summary(descriptor),
        "body_md": "\n\n".join(b for b in blocks if b).strip(),
        "stats": None,
        "consumed": _SPELL_CONSUMED,
        "extra": {},
    }


_ITEM_CONSUMED = frozenset(
    {"name", "source", "type", "rarity", "entries", "reqAttune", "wondrous"}
)


def _map_item(obj: dict) -> dict:
    code = _pipe_head(obj.get("type"))
    type_name = _ITEM_TYPES.get(code.upper(), code) if code else None
    if obj.get("wondrous") and not type_name:
        type_name = "wondrous item"
    rarity = _plain(obj.get("rarity")) or None
    attune = obj.get("reqAttune")
    traits = [t for t in (type_name, rarity) if t and t != "none"]
    if attune:
        traits.append("attunement")

    descriptor = ", ".join(t for t in (type_name, rarity) if t)
    if attune:
        note = _plain(attune) if isinstance(attune, str) else ""
        descriptor += (
            f" (requires attunement{'' if note in ('', 'true') else ' ' + note})"
        )

    return {
        "level": None,
        "traits": _dedupe(traits),
        "summary": _summary(descriptor),
        "body_md": entries_to_markdown(obj.get("entries")),
        "stats": None,
        "consumed": _ITEM_CONSUMED,
        "extra": {},
    }


_GENERIC_CONSUMED = frozenset({"name", "source", "entries"})


def _map_generic(obj: dict, array_key: str) -> dict:
    traits: list[str] = []
    if array_key in ("trap", "hazard"):
        code = _pipe_head(obj.get("trapHazType"))
        if code:
            traits.append(_TRAP_TYPES.get(code.upper(), code))
    elif array_key == "variantrule":
        code = _pipe_head(obj.get("ruleType"))
        if code:
            traits.append(_RULE_TYPES.get(code.upper(), code))
    elif array_key == "action":
        time = _spell_time(obj.get("time"))
        if time:
            traits.append(time)
    elif array_key == "object":
        size = _size_label(obj.get("size"))
        if size:
            traits.append(size)

    body = entries_to_markdown(obj.get("entries"))
    return {
        "level": None,
        "traits": _dedupe(traits),
        "summary": _summary(body or ", ".join(traits)),
        "body_md": body,
        "stats": None,
        "consumed": _GENERIC_CONSUMED,
        "extra": {},
    }


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        text = value.strip()
        if text and text.lower() not in seen:
            seen.add(text.lower())
            out.append(text)
    return out


def _jsonable(value: Any) -> Any:
    """Anything from ``json.load`` already is; kept as the one place to change."""
    return value


# ── The adapter ──────────────────────────────────────────────────────────────


class FiveToolsAdapter:
    """Reads a 5etools homebrew JSON file."""

    format_id = "fivetools"
    display_name = "5etools homebrew (JSON)"
    extensions = (".json",)

    def sniff(self, filename: str, head: bytes) -> bool:
        name = (filename or "").lower()
        # Formats that are unambiguously somebody else's, whatever the bytes say.
        if name.endswith((".orcbrew", ".edn", ".qbpack", ".zip", ".csv")):
            return False
        try:
            text = head.decode("utf-8", "replace")
        except Exception:  # pragma: no cover - decode with "replace" cannot raise
            return False
        stripped = text.lstrip("﻿ \t\r\n")
        if not stripped.startswith("{"):
            return False
        if '"_meta"' not in text:
            return False
        return '"sources"' in text or any(f'"{key}"' in text for key in _KIND_BY_ARRAY)

    def read(
        self, path: Path, *, system_hint: str | None = None
    ) -> tuple[PackMeta, Iterator[NormalizedRecord]]:
        """Parse a 5etools homebrew JSON file.

        Warnings are collected in ``meta.extra["warnings"]``, which is the same
        list object the record iterator appends to. It is therefore only
        complete once the iterator has been drained — read it after the walk,
        not before. (``self.warnings`` is the same list, for convenience in a
        single-threaded caller.)
        """
        try:
            raw = Path(path).read_bytes()
        except OSError as exc:
            # #781: OSError's own text is filesystem/library shaped and not
            # for the importer — log it, say the file.
            logger.warning("fivetools: %r could not be read: %s", Path(path).name, exc)
            raise AdapterError(
                f"'{Path(path).name}' could not be read. Check the file "
                "uploaded completely and try again."
            ) from exc
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except UnicodeDecodeError as exc:
            raise AdapterError(
                "This file is not UTF-8 text, so it cannot be a 5etools homebrew JSON file."
            ) from exc
        except json.JSONDecodeError as exc:
            raise AdapterError(
                f"This file is not valid JSON (line {exc.lineno}, column {exc.colno}: {exc.msg})."
            ) from exc

        if not isinstance(data, dict):
            raise AdapterError(
                "A 5etools homebrew file must be a JSON object with a '_meta' block "
                "and one array per content type."
            )

        meta_block = data.get("_meta")
        if not isinstance(meta_block, dict):
            raise AdapterError(
                "This JSON file has no '_meta' block, so it is not a 5etools homebrew file."
            )

        warnings: list[str] = []
        meta = self._pack_meta(Path(path), meta_block, system_hint, warnings)
        self.warnings = warnings
        return meta, self._records(data, meta, warnings)

    # -- meta ----------------------------------------------------------------

    def _pack_meta(
        self,
        path: Path,
        meta_block: dict,
        system_hint: str | None,
        warnings: list[str],
    ) -> PackMeta:
        sources = meta_block.get("sources")
        source = sources[0] if isinstance(sources, list) and sources else {}
        if not isinstance(source, dict):
            warnings.append("_meta.sources[0] is not an object; pack details ignored.")
            source = {}

        source_key = _plain(source.get("json")) or None
        name = _plain(source.get("full")) or source_key or path.stem
        authors = source.get("authors")
        if isinstance(authors, list):
            publisher = ", ".join(_plain(a) for a in authors if _plain(a))
        else:
            publisher = _plain(authors) or None

        extra = {
            "warnings": warnings,
            "abbreviation": _plain(source.get("abbreviation")) or None,
            "url": _plain(source.get("url")) or None,
            "edition": _plain(meta_block.get("edition")) or None,
            "date_added": meta_block.get("dateAdded"),
            "source_key": source_key,
        }

        return PackMeta(
            key=slugify(source_key or name or path.stem, fallback="fivetools-pack"),
            name=name or "5etools homebrew",
            version=_plain(source.get("version")) or None,
            system_key=system_hint or "dnd5e",
            publisher=publisher or None,
            description=_plain(meta_block.get("description")) or None,
            language="en",
            licence=self._licence(meta_block, source),
            source_format=self.format_id,
            extra={k: v for k, v in extra.items() if v is not None},
        )

    @staticmethod
    def _licence(meta_block: dict, source: dict) -> Licence:
        """A licence only when ``_meta`` states one — never an assumed default."""
        for block in (source, meta_block):
            for key in ("license", "licence"):
                value = block.get(key)
                if isinstance(value, dict):
                    return Licence(
                        id=_plain(value.get("id")) or None,
                        name=_plain(value.get("name")) or None,
                        url=_plain(value.get("url")) or None,
                        notice=_notice(value.get("notice") or value.get("text")),
                        redistributable=None,
                    )
                text = _plain(value)
                if text:
                    url = _plain(block.get("licenseUrl") or block.get("licenceUrl"))
                    return Licence(
                        id=None,
                        name=text,
                        url=url or None,
                        notice=_notice(value) or text,
                        redistributable=None,
                    )
        return _UNKNOWN_LICENCE

    # -- records -------------------------------------------------------------

    def _records(
        self, data: dict, meta: PackMeta, warnings: list[str]
    ) -> Iterator[NormalizedRecord]:
        pack_source = meta.extra.get("source_key") or meta.key
        for array_key, value in data.items():
            if array_key in _IGNORED_ARRAYS or array_key.startswith("_"):
                continue
            if not isinstance(value, list):
                warnings.append(
                    f"'{array_key}' is not an array of entries; it was skipped."
                )
                continue
            kind = _KIND_BY_ARRAY.get(array_key, "other")
            known = array_key in _KIND_BY_ARRAY
            if not known and value:
                # Once per array, not once per entry: the importer needs to know
                # that this content came in as untyped text with no stat mapping,
                # but a 400-entry array should not produce 400 warnings.
                warnings.append(
                    f"'{array_key}' is not a content type this importer knows; "
                    f"it was imported as 'other' ({len(value)} records)."
                )
            for index, obj in enumerate(value):
                if not isinstance(obj, dict):
                    warnings.append(
                        f"{array_key}[{index}] is not an object; it was skipped."
                    )
                    continue
                try:
                    yield self._record(
                        obj, array_key, kind, known, index, pack_source, warnings
                    )
                except Exception as exc:  # noqa: BLE001 - one bad entity is not a bad file
                    warnings.append(
                        f"{array_key}[{index}] "
                        f"({_plain(obj.get('name')) or 'unnamed'}) could not be "
                        f"mapped and was skipped: {exc}"
                    )

    def _record(
        self,
        obj: dict,
        array_key: str,
        kind: str,
        known: bool,
        index: int,
        pack_source: str,
        warnings: list[str],
    ) -> NormalizedRecord:
        name = _plain(obj.get("name")) or f"{array_key} {index + 1}"
        source = _plain(obj.get("source")) or pack_source

        if not known:
            mapped = {
                "level": None,
                "traits": [],
                "summary": _summary(entries_to_markdown(obj.get("entries"))),
                "body_md": entries_to_markdown(obj.get("entries")),
                "stats": None,
                "consumed": frozenset(),
                "extra": {"source_array": array_key, "raw": _jsonable(obj)},
            }
        elif array_key == "monster":
            mapped = _map_monster(obj)
        elif array_key == "spell":
            mapped = _map_spell(obj)
        elif array_key in ("item", "baseitem"):
            mapped = _map_item(obj)
        else:
            mapped = _map_generic(obj, array_key)

        consumed = mapped["consumed"]
        extra = dict(mapped["extra"])
        extra["source_array"] = array_key
        if consumed:
            leftover = {k: v for k, v in obj.items() if k not in consumed}
            if leftover:
                extra["fivetools"] = _jsonable(leftover)

        summary = mapped["summary"] or _summary(mapped["body_md"])
        return NormalizedRecord(
            kind=kind,
            slug=slugify(name, fallback=f"{array_key}-{index + 1}"),
            name=name,
            level=mapped["level"],
            traits=mapped["traits"],
            summary=summary,
            body_md=mapped["body_md"],
            stats=mapped["stats"],
            extra=extra,
            visibility="members",
            source_ref={
                "format": self.format_id,
                "id": f"{source}|{name}",
                "path": f"{array_key}[{index}]",
            },
            licence=None,
        )


adapter = FiveToolsAdapter()
