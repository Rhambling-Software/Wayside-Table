"""The dnd5e character map: a Foundry actor ⇄ a Quest Board sheet (#1399).

Contract: ``docs/design/foundry-dnd5e.md`` §5–§7. The counterpart of
:mod:`app.foundry.adapters.pf2e_character`, with the same public names, so
:mod:`app.services.foundry_sheets` picks one by the campaign's system.
Everything here is **pure**: dicts in, dicts out.

What differs from pf2e (measured on the "[test] 5e" world, dnd5e 6.0.6):

* A class made by ``createEmbeddedDocuments`` runs no Advancement: no prompts,
  but no features and no hit points either. The payload therefore carries the
  class's HitPoints advancement value, and the module creates the features the
  class's (and subclass's, species', background's) ItemGrant advancements name.
  It never runs the AdvancementManager.
* Build values the advancement steps would ask for (ability scores, saves,
  skills, training, languages, size) are written straight onto the actor:
  the sheet already records every such choice.
* The sheet's class, species and background are *rows*, not values.
* Lookups try the campaign's rules edition's packs first, then the other's
  (D371); the module reports what it found only in the other edition.

Coins are not read or sent here (D369 (d); the ledger sync is #1464).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from app.foundry.adapters.ledger_items import is_ledger_item
from app.foundry.adapters.pf2e_character import (
    _get,
    _int,
    _set,
    _text,
    build_hash,
    diff_lines,
    norm_name,
    payload_hash,
    source_id,
    validate_projection,
)

SYSTEM_KEY = "dnd5e"
RULES = ("2024", "2014")
DEFAULT_RULES = "2024"

ABILITIES = ("str", "dex", "con", "int", "wis", "cha")
#: The sheet's skill key → dnd5e's.
SKILLS: dict[str, str] = {
    "acrobatics": "acr",
    "animal_handling": "ani",
    "arcana": "arc",
    "athletics": "ath",
    "deception": "dec",
    "history": "his",
    "insight": "ins",
    "intimidation": "itm",
    "investigation": "inv",
    "medicine": "med",
    "nature": "nat",
    "perception": "prc",
    "performance": "prf",
    "persuasion": "per",
    "religion": "rel",
    "sleight_of_hand": "slt",
    "stealth": "ste",
    "survival": "sur",
}
SKILL_KEYS = {v: k for k, v in SKILLS.items()}
#: The sheet's proficiency rank ⇄ dnd5e's multiplier.
PROFS = {"none": 0, "proficient": 1, "expertise": 2}
PROF_NAMES = {0: "none", 1: "proficient", 2: "expertise"}

SIZES = {
    "tiny": "Tiny",
    "sm": "Small",
    "med": "Medium",
    "lg": "Large",
    "huge": "Huge",
    "grg": "Gargantuan",
}
SIZE_CODES = {v: k for k, v in SIZES.items()}
WEAPONS = {"simple": "sim", "martial": "mar"}
WEAPON_NAMES = {v: k for k, v in WEAPONS.items()}
ARMOR = {"light": "lgt", "medium": "med", "heavy": "hvy", "shields": "shl"}
ARMOR_NAMES = {v: k for k, v in ARMOR.items()}
#: dnd5e's language keys (6.x), by the name a sheet writes.
LANGUAGES: dict[str, str] = {
    "common": "common",
    "common sign language": "sign",
    "sign language": "sign",
    "draconic": "draconic",
    "dwarvish": "dwarvish",
    "elvish": "elvish",
    "giant": "giant",
    "gnomish": "gnomish",
    "goblin": "goblin",
    "halfling": "halfling",
    "orc": "orc",
    "abyssal": "abyssal",
    "celestial": "celestial",
    "deep speech": "deep",
    "infernal": "infernal",
    "primordial": "primordial",
    "sylvan": "sylvan",
    "undercommon": "undercommon",
    "druidic": "druidic",
    "thieves' cant": "cant",
}
LANGUAGE_NAMES = {
    "common": "Common",
    "sign": "Common Sign Language",
    "draconic": "Draconic",
    "dwarvish": "Dwarvish",
    "elvish": "Elvish",
    "giant": "Giant",
    "gnomish": "Gnomish",
    "goblin": "Goblin",
    "halfling": "Halfling",
    "orc": "Orc",
    "abyssal": "Abyssal",
    "celestial": "Celestial",
    "deep": "Deep Speech",
    "infernal": "Infernal",
    "primordial": "Primordial",
    "sylvan": "Sylvan",
    "undercommon": "Undercommon",
    "druidic": "Druidic",
    "cant": "Thieves' Cant",
}
#: The sheet's spell slot progressions (``third`` and ``artificer`` have no
#: place on it).
PROGRESSIONS = ("full", "half", "pact")
#: The conditions the 5e sheet keeps (its ``scales.conditions``).
CONDITIONS = (
    "blinded",
    "charmed",
    "deafened",
    "frightened",
    "grappled",
    "incapacitated",
    "invisible",
    "paralyzed",
    "petrified",
    "poisoned",
    "prone",
    "restrained",
    "stunned",
    "unconscious",
)
EXHAUSTION_MAX = 6
#: The sheet's death save tracks, and their size.
TRACKS = {"death_saves.successes": 3, "death_saves.failures": 3}

GEAR_TYPES = ("weapon", "equipment", "tool", "loot", "container")
PLAY_ITEM_TYPES = ("consumable",)
#: Feature types a sheet keeps elsewhere (its "features" rows): granted by the
#: class, species or background, never read back as feats.
FEATURE_TYPES = ("class", "race", "background", "monster", "supernaturalGift")

MAX_PROJECTION_BYTES = 48 * 1024
NAME_MAX = 200
HP_DIE_MAX = 12

# ── What the module reads ────────────────────────────────────────────────────

ACTOR_PATHS: list[dict[str, Any]] = (
    [
        {"path": "name"},
        {"path": "system.details.level"},
        {"path": "system.traits.size"},
        {"path": "system.traits.languages.value", "deep": True},
        {"path": "system.traits.languages.custom"},
        {"path": "system.traits.weaponProf.value", "deep": True},
        {"path": "system.traits.armorProf.value", "deep": True},
        {"path": "system.attributes.movement.walk"},
        {"path": "system.attributes.movement.speeds.walk"},
        {"path": "system.attributes.spellcasting"},
        # The coins the party ledger follows (#1464): never part of the build.
        {"path": "system.currency", "deep": True},
    ]
    + [{"path": f"system.abilities.{k}.value"} for k in ABILITIES]
    + [{"path": f"system.abilities.{k}.proficient"} for k in ABILITIES]
    + [{"path": f"system.skills.{k}.value"} for k in SKILLS.values()]
)

ITEM_PATHS: list[dict[str, Any]] = [
    {"path": "_id"},
    {"path": "name"},
    {"path": "type"},
    {"path": "_stats.compendiumSource"},
    {"path": "flags.quest-board.row"},
    {"path": "flags.quest-board.loot"},
    {"path": "flags.dnd5e.advancementOrigin"},
    {"path": "flags.dnd5e.cachedFor"},
    {"path": "system.identifier"},
    {"path": "system.classIdentifier"},
    {"path": "system.levels"},
    {"path": "system.level"},
    {"path": "system.type.value"},
    {"path": "system.quantity"},
    {"path": "system.equipped"},
    {"path": "system.attuned"},
    {"path": "system.method"},
    {"path": "system.prepared"},
    {"path": "system.spellcasting.progression"},
]

ITEM_TYPES = [
    "class",
    "subclass",
    "race",
    "background",
    "feat",
    "spell",
    "weapon",
    "equipment",
    "tool",
    "loot",
    "container",
    "consumable",
]

PLAY_ACTOR_PATHS: list[dict[str, Any]] = (
    [
        {"path": "system.attributes.hp.value"},
        {"path": "system.attributes.hp.temp"},
        {"path": "system.attributes.hp.max"},
        {"path": "system.attributes.death.success"},
        {"path": "system.attributes.death.failure"},
        {"path": "system.attributes.inspiration"},
        {"path": "system.attributes.exhaustion"},
        {"path": "system.spells.pact.value"},
        {"path": "system.spells.pact.max"},
        {"path": "statuses", "deep": True},
    ]
    + [{"path": f"system.spells.spell{n}.value"} for n in range(1, 10)]
    + [{"path": f"system.spells.spell{n}.max"} for n in range(1, 10)]
)
PLAY_ITEM_PATHS: list[dict[str, Any]] = [
    {"path": "_id"},
    {"path": "type"},
    {"path": "name"},
    {"path": "system.quantity"},
]
PLAY_ITEM_TYPES_WATCHED = ["consumable"]


def build_request() -> dict[str, Any]:
    return {"paths": ACTOR_PATHS, "item_paths": ITEM_PATHS, "item_types": ITEM_TYPES}


def watch_request() -> dict[str, Any]:
    return {
        "paths": PLAY_ACTOR_PATHS,
        "item_paths": PLAY_ITEM_PATHS,
        "item_types": PLAY_ITEM_TYPES_WATCHED,
    }


# ── Small readers ────────────────────────────────────────────────────────────


def _list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _ordered(values: list[str], order: tuple[str, ...]) -> list[str]:
    seen = set(values)
    return [v for v in order if v in seen]


def _row(kind: str, item: Mapping[str, Any], fields: dict[str, Any]) -> dict:
    # Keyed by kind and name, as the sheet's rows are (sheet_projection): the
    # compendium id is kept beside it as ``source``, for matching on read-in.
    sid = source_id(item)
    key = f"{kind}:n:{norm_name(str(item.get('name') or ''))}"
    return {
        "key": key,
        "kind": kind,
        "name": _text(item.get("name")) or "Unnamed",
        "slug": _get(item, "system.identifier")
        if isinstance(_get(item, "system.identifier"), str)
        else None,
        "source": sid,
        "fields": fields,
    }


def _language_names(codes: Any, custom: Any) -> list[str]:
    out = [
        LANGUAGE_NAMES.get(c, " ".join(w.capitalize() for w in c.split("-")))
        for c in _list(codes)
        if isinstance(c, str) and c
    ]
    if isinstance(custom, str):
        out += [p.strip() for p in custom.split(";") if p.strip()]
    return sorted(dict.fromkeys(n[:60] for n in out))[:50]


# ── Reading an actor: the build projection ───────────────────────────────────


def project_build(actor: Mapping[str, Any]) -> dict[str, Any]:
    """The build projection of a dnd5e actor, in pf2e's shape
    (``{"scalars", "lists", "lores", "extras", "notes", "manual"}``), so the
    service's three-way read-in, hash and diff work unchanged. Tolerant: a
    value of the wrong type is left out, never an error."""
    raw = actor.get("items")
    items = (
        # The party ledger's items (#1464) are not the build's.
        [i for i in raw if isinstance(i, dict) and not is_ledger_item(i)]
        if isinstance(raw, list)
        else []
    )
    items.sort(key=lambda i: (str(i.get("_id") or ""), str(i.get("name") or "")))
    scalars: dict[str, Any] = {}
    notes: list[str] = []

    def put(path: str, value: Any) -> None:
        if value is not None:
            scalars[path] = value

    put("name", _text(actor.get("name")))
    classes = [i for i in items if i.get("type") == "class"]
    levels = sum(_int(_get(c, "system.levels")) or 0 for c in classes)
    put("level", levels or _int(_get(actor, "system.details.level")))
    if len(classes) > 1:
        notes.append("A second class: the sheet keeps one.")

    for k in ABILITIES:
        score = _int(_get(actor, f"system.abilities.{k}.value"))
        if score is not None and 1 <= score <= 30:
            put(f"abilities.{k}.score", score)
        prof = _get(actor, f"system.abilities.{k}.proficient")
        if isinstance(prof, (int, float)) and not isinstance(prof, bool):
            put(f"abilities.{k}.save_prof", prof >= 1)
    half = False
    for sheet_key, code in SKILLS.items():
        value = _get(actor, f"system.skills.{code}.value")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if value == 0.5:
            half = True
        put(f"skills.{sheet_key}.prof", PROF_NAMES.get(int(value), "none"))
    if half:
        notes.append("Half proficiency (Jack of All Trades) is Foundry's to work out.")
    size = _get(actor, "system.traits.size")
    if isinstance(size, str) and size in SIZES:
        put("size", SIZES[size])
    walk = _int(_get(actor, "system.attributes.movement.speeds.walk"))
    if walk is None:
        walk = _int(_get(actor, "system.attributes.movement.walk"))
    if walk is not None and 0 < walk <= 1000:
        put("speed.base", walk)
    langs = _language_names(
        _get(actor, "system.traits.languages.value"),
        _get(actor, "system.traits.languages.custom"),
    )
    if langs:
        put("languages", langs)
    weapons = [
        WEAPON_NAMES[c]
        for c in _list(_get(actor, "system.traits.weaponProf.value"))
        if c in WEAPON_NAMES
    ]
    if weapons:
        put("weapon_training", _ordered(weapons, tuple(WEAPONS)))
    armor = [
        ARMOR_NAMES[c]
        for c in _list(_get(actor, "system.traits.armorProf.value"))
        if c in ARMOR_NAMES
    ]
    if armor:
        put("armor_training", _ordered(armor, tuple(ARMOR)))
    ability = _get(actor, "system.attributes.spellcasting")
    if isinstance(ability, str) and ability in ABILITIES:
        put("spellcasting.ability", ability)

    lists: dict[str, list[dict]] = {
        "class": [],
        "species": [],
        "background": [],
        "feats": [],
        "inventory": [],
        "spells": [],
        "cantrips": [],
    }
    extras: dict[str, list[dict]] = {"consumables": []}
    subclasses = [i for i in items if i.get("type") == "subclass"]
    for cls in classes:
        fields: dict[str, Any] = {}
        ident = _get(cls, "system.identifier")
        sub = next(
            (s for s in subclasses if _get(s, "system.classIdentifier") == ident),
            subclasses[0] if len(classes) == 1 and len(subclasses) == 1 else None,
        )
        if sub and _text(sub.get("name"), 100):
            fields["subclass"] = _text(sub.get("name"), 100)
        lists["class"].append(_row("class", cls, fields))
        progression = _get(cls, "system.spellcasting.progression")
        if progression in PROGRESSIONS:
            put("spellcasting.progression", progression)
        elif isinstance(progression, str) and progression not in ("", "none"):
            notes.append(
                f"{cls.get('name')}: {progression} spellcasting has no place on the sheet."
            )

    for item in items:
        kind = item.get("type")
        if kind == "race":
            lists["species"].append(_row("ancestry", item, {}))
        elif kind == "background":
            lists["background"].append(_row("background", item, {}))
        elif kind == "feat":
            ftype = _get(item, "system.type.value")
            if ftype in FEATURE_TYPES:
                continue  # granted by the class, species or background
            lists["feats"].append(_row("feat", item, {}))
        elif kind in GEAR_TYPES or kind in PLAY_ITEM_TYPES:
            qty = _int(_get(item, "system.quantity"))
            fields = {"qty": qty if qty is not None and qty >= 0 else 1}
            if _get(item, "system.equipped") is True:
                fields["equipped"] = True
            if _get(item, "system.attuned") is True:
                fields["attuned"] = True
            bucket = (
                extras["consumables"] if kind in PLAY_ITEM_TYPES else lists["inventory"]
            )
            bucket.append(_row("item", item, fields))
        elif kind == "spell":
            if _get(item, "flags.dnd5e.cachedFor"):
                continue  # cast by a feature (Favored Enemy's Hunter's Mark)
            level = _int(_get(item, "system.level"))
            if level == 0:
                lists["cantrips"].append(_row("spell", item, {}))
            else:
                prepared = _get(item, "system.prepared")
                fields = {}
                if (
                    isinstance(prepared, (int, float))
                    and not isinstance(prepared, bool)
                    and prepared >= 1
                ):
                    fields["prepared"] = True
                lists["spells"].append(_row("spell", item, fields))

    for bucket in (*lists.values(), extras["consumables"]):
        counts: dict[str, int] = {}
        for row in bucket:
            counts[row["key"]] = counts.get(row["key"], 0) + 1
            if counts[row["key"]] > 1:
                row["key"] = f"{row['key']}#{counts[row['key']]}"
        bucket.sort(key=lambda r: r["key"])
    return {
        "v": 1,
        "system": SYSTEM_KEY,
        "manual": False,
        "scalars": dict(sorted(scalars.items())),
        "lists": lists,
        "lores": [],
        "extras": extras,
        "notes": notes[:40],
    }


# ── Play state: Foundry → the sheet's hot half ───────────────────────────────


def play_state(actor: Mapping[str, Any]) -> dict[str, Any]:
    """``hp`` ``{current, temp, max}``; ``resources`` ``{sheet path: left}``
    (spell and pact slots Foundry has); ``tracks`` the death saves;
    ``conditions`` ``{slug: value}`` (exhaustion's value is its level);
    ``inspiration``; ``qty`` ``{normalised name: [quantity, …]}``, one for each
    stack of consumables."""
    out: dict[str, Any] = {}
    hp: dict[str, int] = {}
    for key, path in (("current", "value"), ("temp", "temp"), ("max", "max")):
        n = _int(_get(actor, f"system.attributes.hp.{path}"))
        if n is not None and 0 <= n <= 100000:
            hp[key] = n
    if hp:
        out["hp"] = hp
    resources: dict[str, int] = {}
    for n in range(1, 10):
        left = _int(_get(actor, f"system.spells.spell{n}.value"))
        mx = _int(_get(actor, f"system.spells.spell{n}.max"))
        if left is not None and mx and 0 <= left <= 99:
            resources[f"spell_slots.{n}"] = left
    left = _int(_get(actor, "system.spells.pact.value"))
    if (
        left is not None
        and _int(_get(actor, "system.spells.pact.max"))
        and 0 <= left <= 99
    ):
        resources["pact_slots"] = left
    if resources:
        out["resources"] = resources
    tracks: dict[str, int] = {}
    for path, key in (
        ("death_saves.successes", "success"),
        ("death_saves.failures", "failure"),
    ):
        n = _int(_get(actor, f"system.attributes.death.{key}"))
        if n is not None and n >= 0:
            tracks[path] = min(n, TRACKS[path])
    out["tracks"] = tracks
    conditions: dict[str, int] = {}
    statuses = _get(actor, "statuses")
    for slug in statuses if isinstance(statuses, list) else []:
        if isinstance(slug, str) and slug in CONDITIONS:
            conditions[slug] = 1
    exhaustion = _int(_get(actor, "system.attributes.exhaustion"))
    if exhaustion is not None and 0 < exhaustion <= EXHAUSTION_MAX:
        conditions["exhaustion"] = exhaustion
    out["conditions"] = dict(sorted(conditions.items()))
    inspiration = _get(actor, "system.attributes.inspiration")
    if isinstance(inspiration, bool):
        out["inspiration"] = inspiration
    qty: dict[str, list[int]] = {}
    raw = actor.get("items")
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or item.get("type") not in PLAY_ITEM_TYPES:
            continue
        n = _int(_get(item, "system.quantity"))
        name = norm_name(str(item.get("name") or ""))
        if n is not None and 0 <= n <= 100000 and name:
            qty.setdefault(name, []).append(n)
    if qty:
        out["qty"] = dict(sorted(qty.items())[:200])
    return out


# ── The documents Quest Board sends ──────────────────────────────────────────

#: A sheet list → the kind of lookup the module makes for a row of it.
LOOKUP_TYPES = {
    "species": "race",
    "background": "background",
    "feats": "feat",
    "inventory": "item",
    "spells": "spell",
    "cantrips": "spell",
}
SINGLE_ROWS = ("species", "background")


def rules_of(value: Any) -> str:
    return value if value in RULES else DEFAULT_RULES


def hit_points_value(level: int, rows: Any) -> tuple[dict[str, Any], list[int]]:
    """The class's HitPoints advancement value from the sheet's "Hit points by
    level", and the levels that had no row (D372: the class's average, noted).
    Level 1 is the maximum. A ``roll`` row sends its number; a ``fixed`` row is
    the class's average, which is what dnd5e's ``"avg"`` is."""
    by_level: dict[int, Mapping[str, Any]] = {}
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, Mapping):
            lv = _int(row.get("level"))
            if lv is not None and 2 <= lv <= 20:
                by_level[lv] = row
    value: dict[str, Any] = {"1": "max"}
    average: list[int] = []
    for lv in range(2, max(1, min(level, 20)) + 1):
        row = by_level.get(lv)
        rolled = _int(row.get("value")) if row else None
        if row and row.get("method") == "roll" and rolled and 1 <= rolled <= HP_DIE_MAX:
            value[str(lv)] = rolled
        else:
            value[str(lv)] = "avg"
            if not row:
                average.append(lv)
    return value, average


def _languages(names: Any) -> tuple[list[str], str]:
    codes: list[str] = []
    custom: list[str] = []
    for raw in names[:50] if isinstance(names, list) else []:
        name = " ".join(str(raw).split())[:60]
        if not name:
            continue
        code = LANGUAGES.get(norm_name(name))
        if code:
            codes.append(code)
        else:
            custom.append(name)
    return sorted(dict.fromkeys(codes)), "; ".join(dict.fromkeys(custom))


def character_payload(
    *,
    link: str,
    data: Mapping[str, Any],
    rows: list[Mapping[str, Any]],
    create: bool,
    rules: str = DEFAULT_RULES,
    **_unused: Any,
) -> dict[str, Any]:
    """The ``create_character`` / ``update_character`` payload for a 5e sheet.

    *rows* the sheet's entries as ``{id, field, name, fields, compendium,
    foundry_type}``. Play state is not in an update: HP, slots, conditions,
    consumable counts and coins have no path here by construction."""
    name = _text(data.get("name")) or "Unnamed"
    system: dict[str, Any] = {}
    for k in ABILITIES:
        score = _int(data.get(f"abilities.{k}.score"))
        if score is not None and 1 <= score <= 30:
            _set(system, f"abilities.{k}.value", score)
        _set(
            system,
            f"abilities.{k}.proficient",
            1 if data.get(f"abilities.{k}.save_prof") is True else 0,
        )
    for sheet_key, code in SKILLS.items():
        prof = PROFS.get(str(data.get(f"skills.{sheet_key}.prof") or "none"), 0)
        _set(system, f"skills.{code}.value", prof)
    size = SIZE_CODES.get(str(data.get("size") or ""))
    if size:
        _set(system, "traits.size", size)
    if isinstance(data.get("languages"), list):
        codes, custom = _languages(data.get("languages"))
        _set(system, "traits.languages.value", codes)
        _set(system, "traits.languages.custom", custom)
    if isinstance(data.get("weapon_training"), list):
        _set(
            system,
            "traits.weaponProf.value",
            [WEAPONS[w] for w in WEAPONS if w in data["weapon_training"]],
        )
    if isinstance(data.get("armor_training"), list):
        _set(
            system,
            "traits.armorProf.value",
            [ARMOR[a] for a in ARMOR if a in data["armor_training"]],
        )
    ability = data.get("spellcasting.ability")
    if ability in ABILITIES:
        _set(system, "attributes.spellcasting", ability)
    document: dict[str, Any] = {
        "name": name,
        "system": system,
        "flags": {"quest-board": {"link": link}},
    }
    if create:
        document["type"] = "character"

    level = _int(data.get("level")) or 1
    level = max(1, min(level, 20))
    hp, average = hit_points_value(level, data.get("hp_levels"))
    pact = data.get("spellcasting.progression") == "pact"

    cls: dict[str, Any] | None = None
    items: list[dict[str, Any]] = []
    skipped: list[str] = []
    singles_seen: set[str] = set()
    for row in rows:
        field = str(row.get("field") or "")
        row_name = _text(row.get("name"), NAME_MAX)
        if not row_name:
            continue
        comp = row.get("compendium")
        fields = row.get("fields") or {}
        if field == "class":
            if cls is not None:
                skipped.append(row_name)  # the sheet keeps one class
                continue
            cls = {
                "row": str(row.get("id")),
                "name": row_name,
                "compendium": dict(comp) if comp else None,
                "levels": level,
                "hp": hp,
            }
            if average:
                # The levels nobody wrote on the sheet: a roll already in
                # Foundry stays there (#1770).
                cls["hp_default"] = average
            if not comp:
                cls["lookup"] = True
            sub = _text(fields.get("subclass"), 100)
            if sub:
                cls["subclass"] = sub
            continue
        ftype = LOOKUP_TYPES.get(field)
        if ftype is None:
            continue  # features, limited uses and the rest are not sent
        if field in SINGLE_ROWS:
            if field in singles_seen:
                skipped.append(row_name)
                continue
            singles_seen.add(field)
        item: dict[str, Any] = {
            "row": str(row.get("id")),
            "type": ftype,
            "name": row_name,
            "compendium": dict(comp) if comp else None,
        }
        if not comp:
            item["lookup"] = True
        if field == "inventory":
            qty = _int(fields.get("qty"))
            item["system"] = {
                "quantity": qty if qty is not None and qty >= 0 else 1,
                "equipped": fields.get("equipped") is True,
                "attuned": fields.get("attuned") is True,
            }
        elif field in ("spells", "cantrips"):
            item["spell"] = {
                "method": "pact" if pact and field == "spells" else "spell",
                "prepared": 1
                if field == "cantrips" or fields.get("prepared") is True
                else 0,
            }
        items.append(item)

    keep = sorted({i["row"] for i in items} | ({cls["row"]} if cls else set()))
    payload: dict[str, Any] = {
        "system": SYSTEM_KEY,
        "rules": rules_of(rules),
        "document": document,
        "class": cls,
        "items": items,
        "keep": keep,
        "skipped": skipped[:50],
    }
    if average and cls is not None:
        payload["report_notes"] = [{"kind": "hp_average", "levels": average}]
    if create:
        # A new actor starts rested: full hit points and every spell slot
        # (rc1 live check: slots arrived as 0 of 3). Never on a later send, nor
        # on an adopted actor, whose slots are play Foundry already holds.
        payload["play_init"] = {
            "full_hp": True,
            "full_slots": True,
            "inspiration": data.get("heroic_inspiration") is True,
        }
    return payload


# ── The sheet in the projection's shape ──────────────────────────────────────

#: The sheet list → the rules record's kind.
LIST_KINDS = {
    "class": "class",
    "species": "ancestry",
    "background": "background",
    "feats": "feat",
    "inventory": "item",
    "spells": "spell",
    "cantrips": "spell",
}
#: The row fields Foundry can say anything about (the rest stay the sheet's).
ROW_FIELDS = {
    "class": ("subclass",),
    "species": (),
    "background": (),
    "feats": (),
    "inventory": ("qty", "equipped", "attuned"),
    "spells": ("prepared",),
    "cantrips": (),
}
ROW_DEFAULTS = {"qty": 1}
SCALAR_PREFIXES = (
    "name",
    "level",
    "abilities.",
    "skills.",
    "size",
    "speed.base",
    "languages",
    "weapon_training",
    "armor_training",
    "spellcasting.ability",
    "spellcasting.progression",
)


def sheet_projection(
    data: Mapping[str, Any], entries: list[Mapping[str, Any]]
) -> dict[str, Any]:
    """The sheet in the projection's shape, for "Foundry will change". The
    defaults a sheet leaves unsaid (a skill with no proficiency, a save
    without) are said, as Foundry always reports them."""
    scalars: dict[str, Any] = {
        k: v
        for k, v in data.items()
        if isinstance(k, str) and k.startswith(SCALAR_PREFIXES) and v is not None
    }
    scalars = {
        k: v
        for k, v in scalars.items()
        if not (k.startswith("abilities.") and not k.endswith((".score", ".save_prof")))
        and not (k.startswith("skills.") and not k.endswith(".prof"))
    }
    for k in ABILITIES:
        scalars[f"abilities.{k}.save_prof"] = (
            scalars.get(f"abilities.{k}.save_prof") is True
        )
    for sheet_key in SKILLS:
        scalars.setdefault(f"skills.{sheet_key}.prof", "none")
    for key, order in (
        ("weapon_training", tuple(WEAPONS)),
        ("armor_training", tuple(ARMOR)),
    ):
        if isinstance(scalars.get(key), list):
            scalars[key] = _ordered(scalars[key], order) or None
            if scalars[key] is None:
                scalars.pop(key)
    if isinstance(scalars.get("languages"), list):
        scalars["languages"] = sorted(
            dict.fromkeys(str(x)[:60] for x in scalars["languages"] if x)
        )
    lists: dict[str, list[dict]] = {k: [] for k in LIST_KINDS}
    for row in entries:
        field = row.get("field")
        if field not in lists:
            continue
        kind = LIST_KINDS[field]
        fields = dict(row.get("fields") or {})
        kept = {}
        for col in ROW_FIELDS[field]:
            value = fields.get(col, ROW_DEFAULTS.get(col))
            if value not in (None, False, ""):
                kept[col] = value
        lists[field].append(
            {
                "key": f"{kind}:n:{norm_name(str(row.get('name') or ''))}",
                "kind": kind,
                "name": str(row.get("name") or ""),
                "fields": kept,
            }
        )
    for rows in lists.values():
        rows.sort(key=lambda r: r["key"])
    return {"scalars": dict(sorted(scalars.items())), "lists": lists, "lores": []}


SINGLE_LISTS = ("class", "species", "background")


def what_a_send_changes(
    lines: list[dict[str, Any]], foundry_build: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[str]]:
    """The first-link preview held to what "Keep Quest Board's" really writes
    to an actor Quest Board did not make: a class, species or background
    already there is kept (one is never stacked beside another), and rows
    only Foundry has stay."""
    have = foundry_build.get("lists") or {}
    kept = {f for f in SINGLE_LISTS if have.get(f)}
    out: list[dict[str, Any]] = []
    notes: list[str] = []
    for line in lines:
        field = line.get("field")
        if line["kind"] in ("added", "changed") and field in kept:
            key = f"kept:{field}"
            if key not in notes:
                notes.append(key)
            continue
        if line["kind"] == "removed":
            if "kept_items" not in notes:
                notes.append("kept_items")
            continue
        out.append(line)
    return out, notes


def compendium_for_item(source_ref: Mapping[str, Any] | None) -> dict[str, str] | None:
    """``{"pack": "dnd5e.<pack>", "id": "<id>"}`` for a rules record imported
    from a dnd5e Foundry pack (``source_ref`` ``{format: "foundry", id,
    path}``), or None. Quest Board's own SRD starter is not from Foundry, so
    its rows have none and are looked up by name."""
    if not isinstance(source_ref, Mapping) or source_ref.get("format") != "foundry":
        return None
    doc_id, path = source_ref.get("id"), source_ref.get("path")
    if not isinstance(doc_id, str) or not re.fullmatch(r"[A-Za-z0-9]{1,64}", doc_id):
        return None
    if not isinstance(path, str):
        return None
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    if "packs" not in parts:
        return None
    rest = parts[parts.index("packs") + 1 :]
    if rest and rest[0] == "dnd5e":
        rest = rest[1:]
    if len(rest) < 2 or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", rest[0]):
        return None
    return {"pack": f"dnd5e.{rest[0]}", "id": doc_id}


__all__ = [
    "SYSTEM_KEY",
    "TRACKS",
    "build_hash",
    "build_request",
    "character_payload",
    "compendium_for_item",
    "diff_lines",
    "hit_points_value",
    "norm_name",
    "payload_hash",
    "play_state",
    "project_build",
    "rules_of",
    "sheet_projection",
    "validate_projection",
    "watch_request",
    "what_a_send_changes",
]
