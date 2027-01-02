"""The D&D 5e adapter: an NPC actor for dnd5e 6.x on Foundry 14 (#1399, D357).

Design: ``docs/design/foundry-dnd5e.md``. Writes exactly the paths
``app/reference/adapters/foundry_maps/dnd5e.py`` reads, so a creature imported
from Foundry and sent back lands where it came from. Values the system derives
(``ac.value``, each ability's ``mod``, ``init.total``, ``spell.dc``,
``details.level``, the proficiency bonus, ``hp.bloodied``) are never written.

Nothing is dropped. A field with no actor path goes into the biography as
readable text, under the visibility it was given: ``biography.public`` for what
the table may read, ``biography.value`` (GM-facing in the sheet) for the GM's.
"""

from __future__ import annotations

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
from app.foundry.adapters.pf2e import (
    NAME_MAX,
    _as_int,
    _clean_system,
    _label,
    _plain,
    _row,
    _set,
    _whole,
    safe_img,
    only_a_number,
)
from app.reference.sanitize import clean_html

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

ABILITY_NAMES: dict[str, str] = {
    "str": "Strength",
    "dex": "Dexterity",
    "con": "Constitution",
    "int": "Intelligence",
    "wis": "Wisdom",
    "cha": "Charisma",
}

SKILL_NAMES: dict[str, str] = {
    "acr": "Acrobatics",
    "ani": "Animal Handling",
    "arc": "Arcana",
    "ath": "Athletics",
    "dec": "Deception",
    "his": "History",
    "ins": "Insight",
    "itm": "Intimidation",
    "inv": "Investigation",
    "med": "Medicine",
    "nat": "Nature",
    "prc": "Perception",
    "prf": "Performance",
    "per": "Persuasion",
    "rel": "Religion",
    "slt": "Sleight of Hand",
    "ste": "Stealth",
    "sur": "Survival",
}

INT_BOUNDS: dict[str, tuple[int, int]] = {
    "armor_class": (0, 40),
    "hit_points": (0, 2000),
    **{key: (1, 30) for key in ABILITY_CODES},
}

#: What a sidebar row's label may say (lower case, letters and digits only) to
#: name a schema field.
LABEL_ALIASES: dict[str, str] = {
    "ac": "armor_class",
    "armorclass": "armor_class",
    "armourclass": "armor_class",
    "hp": "hit_points",
    "hitpoints": "hit_points",
    "speed": "speed",
    "size": "size",
    "cr": "challenge_rating",
    "challenge": "challenge_rating",
    "challengerating": "challenge_rating",
    "type": "creature_type",
    "creaturetype": "creature_type",
    "senses": "senses",
    "languages": "languages",
    "alignment": "alignment",
    **{key: key for key in ABILITY_CODES},
    **{code: key for key, code in ABILITY_CODES.items()},
}

#: The label a value that found no path is noted under.
VALUE_LABELS: dict[str, str] = {
    "speed": "Speed",
    "size": "Size",
    "challenge_rating": "Challenge Rating",
    "creature_type": "Creature Type",
    "armor_class": "Armor Class",
    "hit_points": "Hit Points",
    **{key: key.capitalize() for key in ABILITY_CODES},
}

CREATURE_TYPES = frozenset(
    {
        "aberration",
        "beast",
        "celestial",
        "construct",
        "dragon",
        "elemental",
        "fey",
        "fiend",
        "giant",
        "humanoid",
        "monstrosity",
        "ooze",
        "plant",
        "undead",
    }
)


#: The languages dnd5e 6.x keys (its standard and exotic lists). Anything else
#: goes to the free-text field.
LANGUAGES = frozenset(
    {
        "common",
        "dwarvish",
        "elvish",
        "giant",
        "gnomish",
        "goblin",
        "halfling",
        "orc",
        "abyssal",
        "celestial",
        "deep",
        "draconic",
        "infernal",
        "primordial",
        "sylvan",
        "undercommon",
        "druidic",
    }
)

LANGUAGE_ALIASES = {"deep speech": "deep", "dwarf": "dwarvish", "elf": "elvish"}

#: Movement modes, in the order they are written.
SPEED_MODES = ("walk", "fly", "swim", "climb", "burrow")

#: The imported ``system`` keys carried across (cleaned). The rest of an
#: imported document is a source-shaped copy whose older paths 6.x only loads
#: with a warning, so it is not copied wholesale.
CARRIED = (
    ("traits", "di"),
    ("traits", "dr"),
    ("traits", "dv"),
    ("traits", "ci"),
    ("skills",),
)

LACKS_ATTACKS_NOTE = (
    "Imported from Wayside Table's rules library without its attacks, "
    "actions or spells."
)

#: The packs a Foundry-imported creature may be fetched from (2014, 2024).
PACKS = frozenset({"monsters", "actors24"})
_PACK_DIR = re.compile(r"^[a-z0-9][a-z0-9-]*$")

_ALNUM = re.compile(r"[^a-z0-9]")
_FEET = r"(?:feet|foot|ft\.?|')"
_SPEED_TOKEN = re.compile(
    rf"^(?:(?P<mode>walk|fly|swim|climb|burrow)\s+)?(?P<n>\d+)\s*{_FEET}?"
    r"\s*(?:\((?P<paren>[^)]*)\))?\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
_SENSE_TOKEN = re.compile(
    rf"^(?P<key>darkvision|blindsight|tremorsense|truesight)\s+(?P<n>\d+)\s*{_FEET}?\s*(?P<rest>.*)$",
    re.IGNORECASE,
)


def _label_key(label: Any) -> str | None:
    if not isinstance(label, str):
        return None
    return LABEL_ALIASES.get(_ALNUM.sub("", label.lower()))


def _size_of(value: Any) -> str | None:
    if isinstance(value, str):
        return SIZE_CODES.get(value.strip().lower())
    return None


def parse_cr(value: Any) -> float | int | None:
    """ "1/4" is 0.25, "5" is 5, "1/2" is 0.5; anything else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number: float = float(value)
    elif isinstance(value, str):
        text = value.strip()
        match = re.match(r"^(\d+)\s*/\s*(\d+)(?:\s|$)", text)
        if match:
            denominator = int(match.group(2))
            if denominator == 0:
                return None
            number = int(match.group(1)) / denominator
        else:
            match = re.match(r"^\d+(?:\.\d+)?(?=\s|$|\()", text)
            if not match:
                return None
            number = float(match.group())
    else:
        return None
    if not 0 <= number <= 30:
        return None
    return int(number) if number.is_integer() else number


def parse_speed(text: str) -> tuple[dict[str, int], bool, list[str]]:
    """Movement by mode from "30 ft., fly 60 ft. (hover)", whether it hovers,
    and what did not parse (a unit that is not feet, a word that is not a mode,
    a second figure for a mode)."""
    speeds: dict[str, int] = {}
    hover = False
    left: list[str] = []
    for piece in re.split(r"[,;]", text):
        part = piece.strip()
        if not part:
            continue
        if part.lower().strip(".") == "hover":
            hover = True
            continue
        match = _SPEED_TOKEN.match(part)
        if not match or match.group("rest").strip(" ."):
            left.append(part)
            continue
        mode = (match.group("mode") or "walk").lower()
        paren = (match.group("paren") or "").strip()
        if mode in speeds or (paren and paren.lower() != "hover"):
            left.append(part)
            continue
        speeds[mode] = int(match.group("n"))
        hover = hover or paren.lower() == "hover"
    return speeds, hover, left


def parse_senses(text: str) -> tuple[dict[str, int], str]:
    """Ranges for the four senses, and everything else as free text."""
    ranges: dict[str, int] = {}
    special: list[str] = []
    for piece in re.split(r"[,;]", text):
        part = piece.strip().rstrip(".").strip()
        if not part:
            continue
        match = _SENSE_TOKEN.match(part)
        if (
            match
            and not match.group("rest")
            and match.group("key").lower() not in ranges
        ):
            ranges[match.group("key").lower()] = int(match.group("n"))
        else:
            special.append(part)
    return ranges, "; ".join(special)


def parse_languages(text: str) -> tuple[list[str], str]:
    slugs: list[str] = []
    custom: list[str] = []
    for piece in re.split(r"[,;]", text):
        part = piece.strip().rstrip(".").strip()
        if not part:
            continue
        key = part.lower()
        key = LANGUAGE_ALIASES.get(key, key)
        if key in LANGUAGES:
            if key not in slugs:
                slugs.append(key)
        else:
            custom.append(part)
    return slugs, "; ".join(custom)


def parse_creature_type(text: str) -> tuple[str, str, str]:
    """``(value, subtype, custom)`` from "humanoid (goblinoid)". A type the
    system does not have goes to ``custom``."""
    match = re.match(r"^\s*([^()]*?)\s*(?:\(([^)]*)\))?\s*$", text)
    base = (match.group(1) if match else text).strip()
    subtype = (match.group(2) or "").strip() if match else ""
    key = base.lower()
    if key in CREATURE_TYPES:
        return key, subtype, ""
    return "", subtype, text.strip()


def _says_no_more(key: str, text: str) -> bool:
    """Whether the field holds all of a row whose value it took. What is left
    of a speed or a creature type is kept where those are read."""
    if key in ("speed", "size", "creature_type"):
        return True
    if key == "challenge_rating":
        return re.fullmatch(r"\s*\d+(\s*/\s*\d+|\.\d+)?\s*", text) is not None
    return only_a_number(text)


def _sidebar_value(key: str, text: str) -> Any | None:
    """A sidebar row's value as the field *key* holds it, or None."""
    if key in ("speed", "size", "challenge_rating", "creature_type"):
        if key == "size":
            return text.strip().capitalize() if _size_of(text) else None
        if key == "challenge_rating":
            return text if parse_cr(text) is not None else None
        return text
    if key in ABILITY_CODES and not re.fullmatch(r"\s*[-+]?\d+\s*", text):
        return None
    number = _as_int(text)
    if number is None:
        return None
    low, high = INT_BOUNDS.get(key, (-(10**6), 10**6))
    return number if low <= number <= high else None


# -- members (docs/design/foundry-dnd5e.md, section 2) -----------------------

#: How many class and subclass items are read. ``itemTypes`` is the Actor's own
#: list of its items by type; the module's path reader follows "0", "1" into it,
#: so no module change is needed. CHECK against a live 5e world.
CLASS_SLOTS = 3
SUBCLASS_SLOTS = 2


def _member_fields() -> tuple[MemberField, ...]:
    fields = [
        MemberField("level", "system.details.level"),
        MemberField("species", "itemTypes.race.0.name"),
        MemberField("hp", "system.attributes.hp.value"),
        MemberField("hp_max", "system.attributes.hp.max"),
        MemberField("ac", "system.attributes.ac.value"),
    ]
    for i in range(CLASS_SLOTS):
        base = f"itemTypes.class.{i}"
        fields += [
            MemberField(f"class{i}", f"{base}.name"),
            MemberField(f"class{i}_levels", f"{base}.system.levels"),
            MemberField(f"class{i}_id", f"{base}.system.identifier"),
        ]
    for i in range(SUBCLASS_SLOTS):
        base = f"itemTypes.subclass.{i}"
        fields += [
            MemberField(f"sub{i}", f"{base}.name"),
            MemberField(f"sub{i}_of", f"{base}.system.classIdentifier"),
        ]
    return tuple(fields)


MEMBER_FIELDS: tuple[MemberField, ...] = _member_fields()


# -- the play record (docs/design/foundry-dnd5e.md, section 3) -----------------

#: CHECK against a live dnd5e 6.x world: the typed-message paths are the
#: design's; the target's token UUID is read at ``system.targets.0.uuid`` and
#: an absent path is simply left out of the event.
PLAY_FIELDS: tuple[PlayField, ...] = (
    PlayField("type", "type"),
    PlayField("ability", "system.ability"),
    PlayField("save_type", "system.type"),
    PlayField("outcome", "system.outcome"),
    PlayField("skill", "system.skill"),
    PlayField("tool", "system.tool"),
    PlayField("target", "system.targets.0.uuid"),
    PlayField("target_ac", "system.targets.0.ac"),
    PlayField("damage_type", "rolls.0.options.type"),
    PlayField("damage_type_1", "rolls.0.options.types.0"),
    PlayField("damage_type_2", "rolls.1.options.type"),
    PlayField("critical", "rolls.0.options.isCritical"),
    PlayField("crit_on", "rolls.0.options.criticalSuccess"),
)

#: ``message.type`` to our event kind.
PLAY_KINDS: dict[str, str] = {
    "attack": "attack",
    "damage": "damage",
    "save": "save",
    "check": "skill",
}

#: Messages the game system writes itself (item cards, rests, turns, ...).
SYSTEM_TYPES = frozenset(
    {
        "usage",
        "rest",
        "turn",
        "request",
        "prompt",
        "timePassed",
        "hitPoints",
        "bastionTurn",
        "bastion",
    }
)

_CHECK_WORDS = {
    "success": "a success",
    "failure": "a failure",
    "criticalSuccess": "a critical success",
    "criticalFailure": "a critical failure",
}
_ATTACK_WORDS = {
    "success": "a hit",
    "failure": "a miss",
    "criticalSuccess": "a critical hit",
    "criticalFailure": "a fumble",
}
_OUTCOME_ALIASES = {
    "success": "success",
    "pass": "success",
    "passed": "success",
    "failure": "failure",
    "fail": "failure",
    "failed": "failure",
    "criticalsuccess": "criticalSuccess",
    "criticalfailure": "criticalFailure",
}


def _is_system(values: dict[str, Any]) -> bool:
    kind = values.get("type")
    return isinstance(kind, str) and (
        kind in SYSTEM_TYPES or kind.startswith("bastion")
    )


def _flavor_label(raw: dict[str, Any]) -> str | None:
    """The thing rolled, from a flavor like "Longsword - Attack Roll"."""
    flavor = _plain(raw.get("flavor"))
    if not flavor:
        return None
    return flavor.split(" - ", 1)[0].strip()[:80] or None


class Dnd5eAdapter:
    system_key = "dnd5e"
    #: A 5e campaign whose Foundry world does not run dnd5e keeps the generic
    #: behaviour instead of a system mismatch (``foundry_push.readiness``).
    generic_fallback = True

    # -- members ---------------------------------------------------------------

    def member_fields(self) -> list[MemberField]:
        return list(MEMBER_FIELDS)

    def actor_to_member(self, values: dict[str, Any]) -> MemberSummary | None:
        if not isinstance(values, dict):
            return None
        classes: list[tuple[str, int | None, str | None]] = []
        for i in range(CLASS_SLOTS):
            name = _label(values.get(f"class{i}"))
            if name is None:
                continue
            levels = _whole(values.get(f"class{i}_levels"))
            ident = _label(values.get(f"class{i}_id"))
            classes.append((name, levels, ident.lower() if ident else None))
        subclasses: dict[str, str] = {}
        loose: list[str] = []
        for i in range(SUBCLASS_SLOTS):
            sub = _label(values.get(f"sub{i}"))
            if sub is None:
                continue
            of = _label(values.get(f"sub{i}_of"))
            if of and of.lower() not in subclasses:
                subclasses[of.lower()] = sub
            else:
                loose.append(sub)

        parts: list[str] = []
        for name, levels, ident in classes:
            text = name
            sub = subclasses.pop(ident, None) if ident else None
            if sub is None and len(classes) == 1 and loose:
                sub = loose.pop(0)
            if sub:
                text += f" ({sub})"
            if levels is not None:
                text += f" {levels}"
            parts.append(text)

        level = sum(lv for _, lv, _ in classes if lv is not None) or None
        derived = _whole(values.get("level"))
        # The prepared total also counts a class past the ones read.
        if derived is not None and (level is None or derived > level):
            level = derived

        hp, hp_max = _whole(values.get("hp")), _whole(values.get("hp_max"))
        summary = MemberSummary(
            level=level,
            class_name=" / ".join(parts)[:NAME_MAX] or None,
            ancestry=_label(values.get("species")),
            hp=(hp, hp_max) if hp is not None and hp_max is not None else None,
            ac=_whole(values.get("ac")),
        )
        if all(getattr(summary, f) is None for f in summary.__dataclass_fields__):
            return None
        return summary

    # -- the play record -------------------------------------------------------

    def play_fields(self) -> list[PlayField]:
        return list(PLAY_FIELDS)

    def is_system_message(self, raw: dict[str, Any]) -> bool:
        """Usage cards, rests, turns and the like carry a ``message.type`` of
        their own; a person's line is ``base``."""
        values = raw.get("values") if isinstance(raw, dict) else None
        return isinstance(values, dict) and _is_system(values)

    def play_event(self, raw: dict[str, Any]) -> PlayEvent | None:
        if not isinstance(raw, dict):
            return None
        values = raw.get("values")
        if not isinstance(values, dict):
            return None
        mtype = values.get("type")
        kind = PLAY_KINDS.get(mtype) if isinstance(mtype, str) else None
        if kind is None:
            return generic_play_event(raw)

        facts = roll_facts(raw)
        data: dict[str, Any] = dict(facts)
        d20 = facts.get("d20") or []
        total = facts.get("total")
        target = _plain(values.get("target"))
        label = _flavor_label(raw)

        outcome: str | None = None
        if kind == "attack":
            crit_on = _whole(values.get("crit_on")) or 20
            if d20 and max(d20) >= crit_on:
                outcome = "criticalSuccess"
            elif d20 and min(d20) == 1:
                outcome = "criticalFailure"
            else:
                ac = _whole(values.get("target_ac"))
                if ac is not None and isinstance(total, (int, float)):
                    outcome = "success" if total >= ac else "failure"
        elif kind in ("save", "skill"):
            given = values.get("outcome")
            if isinstance(given, str):
                outcome = _OUTCOME_ALIASES.get(given.replace("_", "").lower())

        damage_types: list[str] = []
        if kind == "damage":
            total = self._damage_total(raw, total)
            for key in ("damage_type", "damage_type_1", "damage_type_2"):
                t = _plain(values.get(key))
                if t and t not in damage_types:
                    damage_types.append(t)
            if total is not None:
                data["total"] = total
            if damage_types:
                data["damage_type"] = " and ".join(damage_types)
            if values.get("critical") is True:
                data["critical"] = True
        if outcome:
            data["outcome"] = outcome
        if target:
            data["target"] = target

        who = str(raw.get("actor") or raw.get("user") or "").strip() or "Someone"
        against = f" against {target}" if target else ""
        total_text = fmt_num(total) if total is not None else None

        if kind == "attack":
            what = label or "attack"
            line = f"{who}'s {what}{against}"
            words = _ATTACK_WORDS.get(outcome or "")
            if total_text is not None:
                line += f": {total_text}"
                if words:
                    line += f", {words}"
            elif words:
                line += f": {words}"
        elif kind == "damage":
            what = label or "damage"
            line = f"{who}'s {what}{against}"
            if total_text is not None:
                kind_text = data.get("damage_type")
                crit = " (critical)" if data.get("critical") else ""
                line += (
                    f": {total_text} {kind_text} damage{crit}"
                    if kind_text
                    else (f": {total_text} damage{crit}")
                )
        else:
            what = self._check_name(kind, values, label)
            line = f"{who}'s {what}{against}"
            words = _CHECK_WORDS.get(outcome or "")
            if total_text is not None:
                line += f": {total_text}"
                if words:
                    line += f", {words}"
            elif words:
                line += f": {words}"
        return PlayEvent(kind, line, data)

    @staticmethod
    def _damage_total(raw: dict[str, Any], first: Any) -> Any:
        """The sum of every roll in a damage message (a hit's weapon and rider
        are separate rolls)."""
        rolls = raw.get("rolls")
        totals = (
            [
                r["total"]
                for r in rolls
                if isinstance(r, dict)
                and isinstance(r.get("total"), (int, float))
                and not isinstance(r.get("total"), bool)
            ]
            if isinstance(rolls, list)
            else []
        )
        return sum(totals) if totals else first

    @staticmethod
    def _check_name(kind: str, values: dict[str, Any], label: str | None) -> str:
        ability = values.get("ability")
        ability_name = (
            ABILITY_NAMES.get(ability.lower()) if isinstance(ability, str) else None
        )
        if kind == "save":
            stype = values.get("save_type")
            if stype == "concentration":
                return "concentration save"
            if stype == "death":
                return "death save"
            return (
                f"{ability_name} saving throw"
                if ability_name
                else (label or "saving throw")
            )
        skill = values.get("skill")
        skill_name = (
            SKILL_NAMES.get(skill.lower(), _plain(skill))
            if isinstance(skill, str)
            else None
        )
        tool = _plain(values.get("tool"))
        if skill_name:
            return f"{skill_name} check"
        if tool:
            return f"{tool} check"
        return f"{ability_name} check" if ability_name else (label or "check")

    # -- the actor ---------------------------------------------------------------

    def npc_actor(self, source: NpcSource) -> ActorDoc | None:
        name = (source.name or "").strip()[:NAME_MAX] or "Unnamed"

        values: dict[str, Any] = {
            k: v for k, v in (source.values or {}).items() if v is not None
        }
        public_rows: list[str] = []
        private_rows: list[str] = []
        senses_text: list[str] = []
        languages_text: list[str] = []
        alignment_text = ""
        # Values a GM-only row supplied: any leftover text from them goes to
        # the GM biography, never the public one.
        gm_keys: set[str] = set()
        for row in source.sidebar or []:
            label = str(row.get("label") or "").strip()
            raw = row.get("value")
            text = "" if raw is None else str(raw).strip()
            if not label or not text:
                continue
            # A GM-only row may still fill the actor's stats and traits:
            # Foundry needs them (an NPC's AC decides hits), and the sheet is
            # GM-only unless the GM shares it, since Wayside Table never sets
            # ownership. What it must never reach is the public biography,
            # which players with Limited access read (#1458).
            gm_row = row.get("visibility") == "gm"
            key = _label_key(label)
            if key == "senses":
                senses_text.append(text)
                continue
            if key == "languages":
                languages_text.append(text)
                continue
            if key == "alignment" and not alignment_text:
                alignment_text = text
                continue
            if key is not None and key not in values:
                parsed = _sidebar_value(key, text)
                if parsed is not None:
                    values[key] = parsed
                    if gm_row:
                        gm_keys.add(key)
                    # The field takes the value. A row that says more goes to
                    # the notes as well, whole (#1776).
                    if _says_no_more(key, text):
                        continue
            (private_rows if gm_row else public_rows).append(_row(label, text))

        system: dict[str, Any] = {}
        if isinstance(source.foundry_system, dict):
            imported = _clean_system(source.foundry_system)
            for path in CARRIED:
                node: Any = imported
                for step in path:
                    node = node.get(step) if isinstance(node, dict) else None
                if node is not None:
                    _set(system, path, node)

        left: list[tuple[str, str, str]] = []  # (label, text, key) with no path

        for key, short in ABILITY_CODES.items():
            number = _as_int(values.get(key))
            low, high = INT_BOUNDS[key]
            if number is not None and low <= number <= high:
                _set(system, ("abilities", short, "value"), number)
            elif values.get(key) is not None:
                left.append((VALUE_LABELS[key], str(values[key]), key))

        ac = _as_int(values.get("armor_class"))
        if ac is not None:
            _set(system, ("attributes", "ac", "flat"), ac)
            _set(system, ("attributes", "ac", "calc"), "flat")
        hp = _as_int(values.get("hit_points"))
        if hp is not None:
            _set(system, ("attributes", "hp", "value"), hp)
            _set(system, ("attributes", "hp", "max"), hp)

        cr_raw = values.get("challenge_rating")
        if cr_raw is not None:
            cr = parse_cr(cr_raw)
            if cr is not None:
                _set(system, ("details", "cr"), cr)
            else:
                left.append(
                    (VALUE_LABELS["challenge_rating"], str(cr_raw), "challenge_rating")
                )

        size_raw = values.get("size")
        if size_raw is not None:
            size = _size_of(size_raw)
            if size is not None:
                _set(system, ("traits", "size"), size)
            else:
                left.append((VALUE_LABELS["size"], str(size_raw), "size"))

        type_raw = values.get("creature_type")
        if isinstance(type_raw, str) and type_raw.strip():
            value, subtype, custom = parse_creature_type(type_raw)
            if value:
                _set(system, ("details", "type", "value"), value)
            if subtype:
                _set(system, ("details", "type", "subtype"), subtype)
            if custom:
                _set(system, ("details", "type", "custom"), custom)

        speed_raw = values.get("speed")
        if speed_raw not in (None, ""):
            speeds, hover, rest = parse_speed(str(speed_raw))
            for mode in SPEED_MODES:
                if mode in speeds:
                    _set(
                        system, ("attributes", "movement", "speeds", mode), speeds[mode]
                    )
            if hover and speeds:
                _set(system, ("attributes", "movement", "hover"), True)
            if rest:
                left.append((VALUE_LABELS["speed"], ", ".join(rest), "speed"))

        if senses_text:
            ranges, special = parse_senses("; ".join(senses_text))
            for sense, distance in ranges.items():
                _set(system, ("attributes", "senses", "ranges", sense), distance)
            if special:
                _set(system, ("attributes", "senses", "special"), special[:500])
        if languages_text:
            slugs, custom = parse_languages("; ".join(languages_text))
            if slugs:
                _set(system, ("traits", "languages", "value"), slugs)
            if custom:
                _set(system, ("traits", "languages", "custom"), custom[:500])
        if alignment_text:
            _set(system, ("details", "alignment"), alignment_text[:100])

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
        gm_left: list[str] = []
        for label, text, key in left:
            # What a GM-only row supplied stays with the GM (#1458).
            (gm_left if key in gm_keys else public).append(_row(label, text))
        public.extend(public_rows)
        if source.lacks_attacks:
            public.append(f"*{LACKS_ATTACKS_NOTE}*")

        private: list[str] = []
        if source.secret:
            private.append(_row("Secret", source.secret))
        if source.gm_notes_md:
            private.append(source.gm_notes_md)
        private.extend(gm_left)
        private.extend(private_rows)

        public_html = cap_bytes(
            markdown_to_html("\n\n".join(public), source.public_links)
        )
        private_html = cap_bytes(
            markdown_to_html("\n\n".join(private), source.gm_links)
        )
        if public_html:
            _set(system, ("details", "biography", "public"), clean_html(public_html))
        if private_html:
            _set(system, ("details", "biography", "value"), clean_html(private_html))

        doc: ActorDoc = {"name": name, "type": "npc", "system": system}
        img = source.img if source.own_img else safe_img(source.img)
        if img:
            doc["img"] = img
            doc["prototypeToken"] = {"texture": {"src": img}}
        return doc

    # -- the world's own compendium ---------------------------------------------

    def compendium_ref(self, source_ref: dict, extra: dict) -> dict[str, str] | None:
        """``dnd5e.<pack>`` from a Foundry-imported creature's file path, for
        the 2014 ``monsters`` and the 2024 ``actors24`` packs only."""
        if not isinstance(source_ref, dict) or source_ref.get("format") != "foundry":
            return None
        foundry_type = (extra or {}).get("foundry_type")
        if foundry_type is not None and foundry_type != "npc":
            return None
        doc_id = source_ref.get("id")
        path = source_ref.get("path")
        if not isinstance(doc_id, str) or not doc_id or not isinstance(path, str):
            return None
        parts = [p for p in path.replace("\\", "/").split("/") if p]
        if "packs" not in parts:
            return None
        rest = parts[parts.index("packs") + 1 :]
        if rest and rest[0] == "dnd5e":
            rest = rest[1:]
        if rest and rest[0] == "_source":
            rest = rest[1:]
        if len(rest) < 2 or not _PACK_DIR.match(rest[0]) or rest[0] not in PACKS:
            return None
        return {"pack": f"dnd5e.{rest[0]}", "id": doc_id}
