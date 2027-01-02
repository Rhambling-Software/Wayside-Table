"""The Pathfinder 2e adapter: an NPC actor for pf2e 8.7 on Foundry 14 (#9, #148).

Writes exactly the paths ``app/reference/adapters/foundry_maps/pf2e.py`` reads,
so a creature imported from Foundry and sent back lands where it came from.
The table of what maps where is in ``docs/design/foundry-push.md``.

Nothing is dropped. A field with no actor path goes into the notes, as readable
text, under the visibility it was given: ``publicNotes`` for what the table may
read, ``privateNotes`` for the GM's.
"""

from __future__ import annotations

import math
import re
from typing import Any

from app.foundry.adapters.base import (
    ActorDoc,
    MemberField,
    MemberSummary,
    NpcSource,
    PlayEvent,
    PlayField,
    fmt_num,
    generic_play_event,
    roll_facts,
)
from app.foundry.adapters.markup import cap_bytes, markdown_to_html
from app.reference.sanitize import clean_html

NAME_MAX = 200

#: Wayside Table's size names, to pf2e's codes (the inverse of ``SIZE_BY_CODE``).
SIZE_CODES: dict[str, str] = {
    "tiny": "tiny",
    "small": "sm",
    "medium": "med",
    "large": "lg",
    "huge": "huge",
    "gargantuan": "grg",
}

ABILITY_CODES: dict[str, str] = {
    "strength": "str",
    "dexterity": "dex",
    "constitution": "con",
    "intelligence": "int",
    "wisdom": "wis",
    "charisma": "cha",
}

#: A schema field's key to its actor path, for the plain integer fields.
INT_PATHS: dict[str, tuple[str, ...]] = {
    "creature_level": ("details", "level", "value"),
    "armor_class": ("attributes", "ac", "value"),
    "perception": ("perception", "mod"),
}

#: Bounds from the pf2e schema, applied to a sidebar row's number so that
#: "Str 18" (a score) is not taken for a modifier.
INT_BOUNDS: dict[str, tuple[int, int]] = {
    "armor_class": (0, 60),
    "hit_points": (0, 2000),
    "creature_level": (-1, 25),
    "perception": (-10, 60),
    **{key: (-10, 10) for key in ABILITY_CODES},
}

#: What a sidebar row's label may say (lower case, letters and digits only) to
#: name a schema field.
LABEL_ALIASES: dict[str, str] = {
    "ac": "armor_class",
    "armorclass": "armor_class",
    "armourclass": "armor_class",
    "hp": "hit_points",
    "hitpoints": "hit_points",
    "level": "creature_level",
    "creaturelevel": "creature_level",
    "lvl": "creature_level",
    "perception": "perception",
    "perc": "perception",
    "speed": "speed",
    "size": "size",
    **{key: key for key in ABILITY_CODES},
    **{code: key for key, code in ABILITY_CODES.items()},
}

_FIRST_INT = re.compile(r"[-+]?\d+")
_ALNUM = re.compile(r"[^a-z0-9]")

#: A pack directory under ``packs/`` that could be a pf2e compendium's name.
_PACK_DIR = re.compile(r"^[a-z0-9][a-z0-9-]*$")

LACKS_ATTACKS_NOTE = (
    "Imported from Wayside Table's rules library without its attacks, "
    "actions or spells."
)


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        match = _FIRST_INT.search(value)
        return int(match.group()) if match else None
    return None


def only_a_number(text: str) -> bool:
    """Whether a row's value is its number and nothing else: "115" is, "115,
    regeneration 20" isn't."""
    return re.fullmatch(r"\s*[-+]?\d+\s*\.?\s*", text) is not None


def first_number(text: Any) -> int | None:
    """The first whole number in *text* ("25 feet, fly 40 feet" is 25)."""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return _as_int(text)
    if not isinstance(text, str):
        return None
    match = re.search(r"\d+", text)
    return int(match.group()) if match else None


def safe_img(value: Any) -> str | None:
    """An ``https:`` URL, or a Foundry-relative ``systems/`` or ``modules/``
    path. Not ``javascript:``, ``data:``, a relative page path, or ``..``."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > 2000 or any(c.isspace() for c in text):
        return None
    lowered = text.lower()
    if lowered.startswith("https://") and len(text) > len("https://"):
        return text
    if lowered.startswith(("systems/", "modules/")) and ".." not in text:
        return text
    return None


def _label_key(label: Any) -> str | None:
    if not isinstance(label, str):
        return None
    return LABEL_ALIASES.get(_ALNUM.sub("", label.lower()))


def _size_of(value: Any) -> str | None:
    if isinstance(value, str):
        return SIZE_CODES.get(value.strip().lower())
    return None


def _set(system: dict, path: tuple[str, ...], value: Any) -> None:
    node = system
    for key in path[:-1]:
        child = node.get(key)
        if not isinstance(child, dict):
            child = node[key] = {}
        node = child
    node[path[-1]] = value


def _clean_system(value: Any) -> Any:
    """A copy of an imported ``system`` with every markup string through the
    allowlist, so nothing executable rides along with the stats."""
    if isinstance(value, dict):
        return {str(k): _clean_system(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean_system(v) for v in value]
    if isinstance(value, str) and "<" in value:
        return clean_html(value)
    return value


_SPEED_LEAD = re.compile(r"^\s*\d+\s*(?:feet|foot|ft\.?|')?[\s,;.]*", re.IGNORECASE)


def _speed_remainder(text: str) -> str:
    """What a speed says beyond its first number and unit ("25 feet, fly 30
    feet" leaves "fly 30 feet"; "25 feet" leaves nothing). A text that does not
    start with the number is kept whole."""
    match = _SPEED_LEAD.match(text)
    if not match:
        return text
    return text[match.end() :].strip()


def _row(label: str, value: str) -> str:
    return f"**{label}:** {value}"


MEMBER_FIELDS: tuple[MemberField, ...] = (
    MemberField("level", "system.details.level.value"),
    MemberField("class", "class.name"),
    MemberField("ancestry", "ancestry.name"),
    MemberField("heritage", "heritage.name"),
    MemberField("hp", "system.attributes.hp.value"),
    MemberField("hp_max", "system.attributes.hp.max"),
    MemberField("ac", "system.attributes.ac.value"),
)


#: The chat message paths the play record reads (docs/design/foundry-play-record.md).
#: CHECK against a live pf2e 8.7 world: ``type`` and ``outcome`` are the documented
#: context flags; ``target`` is an actor UUID the module turns into a name;
#: ``label`` and ``damage_type`` are best guesses, and an absent path is simply
#: left out of the event.
PLAY_FIELDS: tuple[PlayField, ...] = (
    PlayField("type", "flags.pf2e.context.type"),
    PlayField("outcome", "flags.pf2e.context.outcome"),
    PlayField("target", "flags.pf2e.context.target.actor"),
    PlayField("label", "flags.pf2e.context.title"),
    PlayField("damage_type", "rolls.0.options.damage.damage.base.0.damageType"),
    # Markers (#1415): a path to an object, read by the module as ``true`` when
    # it is there and nothing more. They tell a system message from a line a
    # person wrote; see ``is_system_message``.
    PlayField("applied_damage", "flags.pf2e.appliedDamage"),
    PlayField("context", "flags.pf2e.context"),
)

#: pf2e's ``flags.pf2e.context.type`` to our event kind.
PLAY_KINDS: dict[str, str] = {
    "attack-roll": "attack",
    "spell-attack-roll": "attack",
    "damage-roll": "damage",
    "saving-throw": "save",
    "skill-check": "skill",
    "perception-check": "skill",
    "flat-check": "skill",
    "counteract-check": "skill",
    "spell-cast": "spell",
    "initiative": "initiative",
}

OUTCOMES = ("criticalSuccess", "success", "failure", "criticalFailure")

#: How an outcome reads, for an attack and for everything else.
_ATTACK_WORDS = {
    "criticalSuccess": "a critical hit",
    "success": "a hit",
    "failure": "a miss",
    "criticalFailure": "a critical miss",
}
_CHECK_WORDS = {
    "criticalSuccess": "a critical success",
    "success": "a success",
    "failure": "a failure",
    "criticalFailure": "a critical failure",
}
_DEFAULT_LABEL = {
    "attack": "attack",
    "damage": "damage",
    "save": "saving throw",
    "skill": "check",
    "spell": "spell",
    "initiative": "initiative",
}


def _plain(value: Any, *, after_colon: bool = False) -> str | None:
    """A short plain label: tags removed. With *after_colon*, a title like
    "Strike: Longsword" or "Skill Check: Athletics" keeps what follows it."""
    if not isinstance(value, str):
        return None
    text = re.sub(r"<[^>]*>", " ", value)
    text = " ".join(text.split())
    if after_colon and ":" in text:
        text = text.rsplit(":", 1)[1].strip() or text
    return text[:80] or None


def _whole(value: Any) -> int | None:
    """A whole number from a number or a numeric string; anything else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            return None
    if isinstance(value, (int, float)) and math.isfinite(value):
        return int(value)
    return None


def _label(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return value.strip()[:NAME_MAX] or None


class Pf2eAdapter:
    system_key = "pf2e"

    # -- members (docs/design/foundry-members.md) -----------------------------

    def member_fields(self) -> list[MemberField]:
        return list(MEMBER_FIELDS)

    def actor_to_member(self, values: dict[str, Any]) -> MemberSummary | None:
        if not isinstance(values, dict):
            return None
        hp, hp_max = _whole(values.get("hp")), _whole(values.get("hp_max"))
        summary = MemberSummary(
            level=_whole(values.get("level")),
            class_name=_label(values.get("class")),
            ancestry=_label(values.get("ancestry")),
            heritage=_label(values.get("heritage")),
            hp=(hp, hp_max) if hp is not None and hp_max is not None else None,
            ac=_whole(values.get("ac")),
        )
        if all(getattr(summary, f) is None for f in summary.__dataclass_fields__):
            return None
        return summary

    # -- the play record (docs/design/foundry-play-record.md) ------------------

    def play_fields(self) -> list[PlayField]:
        return list(PLAY_FIELDS)

    def is_system_message(self, raw: dict[str, Any]) -> bool:
        """pf2e writes "X takes 4 damage." itself (``flags.pf2e.appliedDamage``),
        and other cards that carry ``flags.pf2e.context`` yet no roll. A person's
        chat line has neither."""
        values = raw.get("values") if isinstance(raw, dict) else None
        if not isinstance(values, dict):
            return False
        if values.get("applied_damage") is True:
            return True
        return values.get("context") is True and not raw.get("rolls")

    def play_event(self, raw: dict[str, Any]) -> PlayEvent | None:
        if not isinstance(raw, dict):
            return None
        values = raw.get("values")
        if not isinstance(values, dict):
            return None
        ctype = values.get("type")
        kind = PLAY_KINDS.get(ctype) if isinstance(ctype, str) else None
        if kind is None:
            return generic_play_event(raw)
        outcome = values.get("outcome")
        if outcome not in OUTCOMES:
            outcome = None
        target = _plain(values.get("target"))
        label = _plain(values.get("label"), after_colon=True)
        damage_type = _plain(values.get("damage_type"))
        facts = roll_facts(raw)
        data: dict[str, Any] = dict(facts)
        if outcome:
            data["outcome"] = outcome
        if target:
            data["target"] = target
        if damage_type and kind == "damage":
            data["damage_type"] = damage_type

        who = str(raw.get("actor") or raw.get("user") or "").strip() or "Someone"
        words = (_ATTACK_WORDS if kind == "attack" else _CHECK_WORDS).get(outcome or "")
        total = fmt_num(facts["total"]) if "total" in facts else None
        what = label or _DEFAULT_LABEL[kind]
        against = f" against {target}" if target else ""

        if kind == "initiative":
            line = f"{who} rolled initiative"
        elif kind == "spell" and total is None:
            line = f"{who} cast {label or 'a spell'}" + (
                f" at {target}" if target else ""
            )
        elif kind == "damage":
            line = f"{who}'s {what}{against}"
            if total is not None and damage_type:
                line += f": {total} {damage_type} damage"
            elif total is not None:
                line += f": {total} damage"
        else:
            line = f"{who}'s {what}{against}"
        if kind != "damage" and total is not None:
            line += f": {total}"
            if words:
                line += f", {words}"
        elif kind != "damage" and words:
            line += f": {words}"
        return PlayEvent(kind, line, data)

    # -- the actor ------------------------------------------------------------

    def npc_actor(self, source: NpcSource) -> ActorDoc | None:
        name = (source.name or "").strip()[:NAME_MAX] or "Unnamed"

        values: dict[str, Any] = {
            k: v for k, v in (source.values or {}).items() if v is not None
        }
        public_rows: list[str] = []
        private_rows: list[str] = []
        # Values a GM-only row supplied: the text left over from one goes to
        # the GM's notes, never the public ones (#1775, as dnd5e's #1458).
        gm_keys: set[str] = set()
        for row in source.sidebar or []:
            label = str(row.get("label") or "").strip()
            raw = row.get("value")
            text = "" if raw is None else str(raw).strip()
            if not label or not text:
                continue
            key = _label_key(label)
            if key is not None and key not in values:
                parsed = self._parse_row(key, text)
                if parsed is not None:
                    values[key] = parsed
                    if row.get("visibility") == "gm":
                        gm_keys.add(key)
                    # The field takes the number. A row that says more goes to
                    # the notes as well, whole (#1776); Speed has its own rest.
                    if key in ("speed", "size") or only_a_number(text):
                        continue
            (private_rows if row.get("visibility") == "gm" else public_rows).append(
                _row(label, text)
            )

        system: dict[str, Any] = {}
        if source.foundry_system:
            system = _clean_system(source.foundry_system)
            if not isinstance(system, dict):
                system = {}
            # We write both notes fields ourselves, below.
            details = system.get("details")
            if isinstance(details, dict):
                details.pop("publicNotes", None)
                details.pop("privateNotes", None)

        for key, path in INT_PATHS.items():
            number = _as_int(values.get(key))
            if number is not None:
                _set(system, path, number)
        hp = _as_int(values.get("hit_points"))
        if hp is not None:
            _set(system, ("attributes", "hp", "value"), hp)
            _set(system, ("attributes", "hp", "max"), hp)
        for key, code in ABILITY_CODES.items():
            number = _as_int(values.get(key))
            if number is not None:
                _set(system, ("abilities", code, "mod"), number)
        size = _size_of(values.get("size"))
        if size is not None:
            _set(system, ("traits", "size", "value"), size)

        speed_raw = values.get("speed")
        speed_text = str(speed_raw).strip() if speed_raw not in (None, "") else ""
        speed_note = speed_text
        if speed_text:
            number = first_number(speed_text)
            if number is not None:
                _set(system, ("attributes", "speed", "value"), number)
                # The number is mapped: only what is left over goes to the notes.
                speed_note = _speed_remainder(speed_text)

        public: list[str] = []
        if source.occupation:
            public.append(_row("Occupation", source.occupation))
        if source.pronouns:
            public.append(_row("Pronouns", source.pronouns))
        if source.want:
            public.append(_row("Wants", source.want))
        if source.look:
            public.append(_row("Looks", source.look))
        if source.voice_cue:
            public.append(_row("Voice", source.voice_cue))
        if source.summary_md:
            public.append(source.summary_md)
        if source.body_md:
            public.append(source.body_md)
        if speed_note and "speed" not in gm_keys:
            public.append(_row("Speed", speed_note))
        public.extend(public_rows)
        if source.lacks_attacks:
            public.append(f"*{LACKS_ATTACKS_NOTE}*")

        private: list[str] = []
        if source.secret:
            private.append(_row("Secret", source.secret))
        if source.gm_notes_md:
            private.append(source.gm_notes_md)
        if speed_note and "speed" in gm_keys:
            private.append(_row("Speed", speed_note))
        private.extend(private_rows)

        public_html = cap_bytes(
            markdown_to_html("\n\n".join(public), source.public_links)
        )
        private_html = cap_bytes(
            markdown_to_html("\n\n".join(private), source.gm_links)
        )
        if public_html:
            _set(system, ("details", "publicNotes"), public_html)
        if private_html:
            _set(system, ("details", "privateNotes"), private_html)

        doc: ActorDoc = {"name": name, "type": "npc", "system": system}
        img = source.img if source.own_img else safe_img(source.img)
        if img:
            doc["img"] = img
            # The token's picture is the portrait's. The only token field the
            # module ever sets (#150).
            doc["prototypeToken"] = {"texture": {"src": img}}
        return doc

    @staticmethod
    def _parse_row(key: str, text: str) -> Any | None:
        """A sidebar row's value as the field *key* holds it, or None."""
        if key == "speed":
            return text
        if key == "size":
            return text.strip().capitalize() if _size_of(text) else None
        if key in ABILITY_CODES and not re.fullmatch(r"\s*[-+]?\d+\s*", text):
            return None
        number = _as_int(text)
        if number is None:
            return None
        low, high = INT_BOUNDS.get(key, (-(10**6), 10**6))
        return number if low <= number <= high else None

    # -- the world's own compendium (FV3) -------------------------------------

    def compendium_ref(self, source_ref: dict, extra: dict) -> dict[str, str] | None:
        """``pf2e.<pack>`` from a Foundry-imported creature's file path.

        Source files sit at ``packs/pf2e/<pack>/<file>.json`` (or
        ``packs/<pack>/<file>.json`` in older trees). Anything that does not
        look like that, or any creature not imported from Foundry as an npc,
        gets None: our copy is sent, without attacks.
        """
        if not isinstance(source_ref, dict) or source_ref.get("format") != "foundry":
            return None
        if (extra or {}).get("foundry_type") != "npc":
            return None
        doc_id = source_ref.get("id")
        path = source_ref.get("path")
        if not isinstance(doc_id, str) or not doc_id or not isinstance(path, str):
            return None
        parts = [p for p in path.replace("\\", "/").split("/") if p]
        if "packs" not in parts:
            return None
        rest = parts[parts.index("packs") + 1 :]
        if rest and rest[0] == "pf2e":
            rest = rest[1:]
        if len(rest) < 2 or not _PACK_DIR.match(rest[0]):
            return None
        return {"pack": f"pf2e.{rest[0]}", "id": doc_id}
