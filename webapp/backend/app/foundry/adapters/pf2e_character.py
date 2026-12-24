"""The pf2e character map: a Foundry actor ⇄ a Quest Board sheet (#1249).

Contract: ``docs/design/foundry-sheets.md``. Everything here is **pure**: dicts
in, dicts out. The module sends an actor in the shape a Foundry document has
(paths picked from it, nothing else: the stripped fixtures under
``tests/fixtures/foundry_pf2e`` have the same shape), the server reads it into
a *build projection*, and builds the documents it sends back.

Three kinds of data (the owner's [S1]):

* **build** — what :func:`project_build` reads and :func:`character_payload`
  writes: versioned on the sheet, offered not pulled;
* **play state** — what :func:`play_ops` reads: hot, never versioned;
* the party's ledgers — gold and coins are not read or sent here.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping
from typing import Any

from app.foundry.adapters.ledger_items import is_ledger_item

SYSTEM_KEY = "pf2e"

ABILITIES = ("str", "dex", "con", "int", "wis", "cha")
SKILLS = (
    "acrobatics",
    "arcana",
    "athletics",
    "crafting",
    "deception",
    "diplomacy",
    "intimidation",
    "medicine",
    "nature",
    "occultism",
    "performance",
    "religion",
    "society",
    "stealth",
    "survival",
    "thievery",
)
SAVES = ("fortitude", "reflex", "will")
DEFENSES = ("unarmored", "light", "medium", "heavy")
ATTACKS = ("unarmed", "simple", "martial", "advanced")

#: The paths the module reads from the actor and from each embedded item. The
#: server sends them (the module reads only what it is sent, after a shape
#: check); ``deep`` ones may be an object or an array of primitives.
ACTOR_PATHS: list[dict[str, Any]] = (
    [
        {"path": "name"},
        {"path": "system.details.level.value"},
        {"path": "system.details.keyability.value"},
        {"path": "system.build.attributes.manual"},
        {"path": "system.perception.rank"},
        {"path": "system.traits.size.value"},
        {"path": "system.resources.focus.max"},
        {"path": "system.proficiencies.classDCs", "deep": True},
        {"path": "system.details.languages.value", "deep": True},
        {"path": "system.traits.value", "deep": True},
    ]
    + [{"path": f"system.abilities.{k}.mod"} for k in ABILITIES]
    + [{"path": f"system.skills.{k}.rank"} for k in SKILLS]
    + [{"path": f"system.saves.{k}.rank"} for k in SAVES]
    + [{"path": f"system.proficiencies.defenses.{k}.rank"} for k in DEFENSES]
    + [{"path": f"system.proficiencies.attacks.{k}.rank"} for k in ATTACKS]
)

ITEM_PATHS: list[dict[str, Any]] = [
    {"path": "_id"},
    {"path": "name"},
    {"path": "type"},
    {"path": "_stats.compendiumSource"},
    {"path": "flags.pf2e.grantedBy.id"},
    {"path": "flags.quest-board.row"},
    {"path": "flags.quest-board.loot"},
    {"path": "system.slug"},
    {"path": "system.level.value"},
    {"path": "system.category"},
    {"path": "system.location", "deep": True},
    {"path": "system.quantity"},
    {"path": "system.equipped", "deep": True},
    {"path": "system.containerId"},
    {"path": "system.traits.value", "deep": True},
    {"path": "system.slots", "deep": True},
    {"path": "system.prepared", "deep": True},
    {"path": "system.tradition.value"},
    {"path": "system.ability.value"},
    {"path": "system.proficiency.value"},
    {"path": "system.proficient.value"},
    {"path": "system.uses", "deep": True},
    {"path": "system.hp", "deep": True},
    {"path": "system.speed"},
    {"path": "system.keyAbility.selected"},
]

ITEM_TYPES = [
    "ancestry",
    "heritage",
    "background",
    "class",
    "deity",
    "feat",
    "lore",
    "spell",
    "spellcastingEntry",
    "weapon",
    "armor",
    "shield",
    "equipment",
    "backpack",
    "treasure",
    "consumable",
    "ammo",
]

#: Item types that are play state after the first send (expended items).
PLAY_ITEM_TYPES = ("consumable", "ammo")
GEAR_TYPES = ("weapon", "armor", "shield", "equipment", "backpack", "treasure")

#: A Foundry feat category → the sheet's feat slot.
FEAT_SLOTS = {
    "ancestry": "ancestry",
    "class": "class",
    "skill": "skill",
    "general": "general",
    "archetype": "archetype",
    "bonus": "bonus",
}
FEATURE_CATEGORIES = ("classfeature", "ancestryfeature")
_LOCATION = re.compile(r"^(ancestry|class|skill|general|archetype|bonus)-(\d{1,2})$")

SIZES = {
    "tiny": "Tiny",
    "sm": "Small",
    "med": "Medium",
    "lg": "Large",
    "huge": "Huge",
    "grg": "Gargantuan",
}
SIZE_CODES = {v: k for k, v in SIZES.items()}

#: How much of a projection travels (the module's frame cap is 64 KiB).
MAX_PROJECTION_BYTES = 48 * 1024
NAME_MAX = 200


# ── Small readers ────────────────────────────────────────────────────────────


def _get(obj: Any, path: str) -> Any:
    for key in path.split("."):
        if not isinstance(obj, Mapping):
            return None
        obj = obj.get(key)
    return obj


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return int(value) if float(value).is_integer() else None


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _text(value: Any, limit: int = NAME_MAX) -> str | None:
    if not isinstance(value, str):
        return None
    out = " ".join(value.split())
    return out[:limit] if out else None


def norm_name(name: str) -> str:
    out = name.replace("’", "'").replace("‘", "'")
    return " ".join(out.casefold().split())


def source_id(item: Mapping[str, Any]) -> str | None:
    """The compendium document id an item came from, or None."""
    src = _get(item, "_stats.compendiumSource") or _get(item, "flags.core.sourceId")
    if not isinstance(src, str) or ".Item." not in src:
        return None
    tail = src.rsplit(".Item.", 1)[1]
    return tail if re.fullmatch(r"[A-Za-z0-9]{1,64}", tail) else None


def source_pack(item: Mapping[str, Any]) -> str | None:
    """``pf2e.feats-srd`` from ``Compendium.pf2e.feats-srd.Item.<id>``."""
    src = _get(item, "_stats.compendiumSource") or _get(item, "flags.core.sourceId")
    if not isinstance(src, str) or not src.startswith("Compendium."):
        return None
    pack = src[len("Compendium.") :].split(".Item.", 1)[0]
    return pack if re.fullmatch(r"[a-z0-9_-]+\.[a-z0-9_-]+", pack, re.I) else None


def row_key(kind: str, item: Mapping[str, Any]) -> str:
    """What a row is, across a send and a read: its compendium id, else its
    slug, else its normalised name."""
    sid = source_id(item)
    if sid:
        return f"{kind}:c:{sid}"
    slug = _get(item, "system.slug")
    if isinstance(slug, str) and slug:
        return f"{kind}:s:{slug}"
    return f"{kind}:n:{norm_name(str(item.get('name') or ''))}"


def _titled(slug: str) -> str:
    return " ".join(w.capitalize() for w in slug.replace("_", "-").split("-") if w)


# ── Reading an actor: the build projection ───────────────────────────────────


def _one(items: list[dict], kind: str) -> dict | None:
    # A deity is granted by the class's own feature (Seelah's is), and is still
    # the character's: the other single items are never granted.
    for item in items:
        if item.get("type") == kind and (
            kind == "deity" or not _get(item, "flags.pf2e.grantedBy")
        ):
            return item
    return None


def _entry_total(entry: Mapping[str, Any]) -> int:
    slots = _get(entry, "system.slots")
    total = 0
    if isinstance(slots, Mapping):
        for slot in slots.values():
            if isinstance(slot, Mapping):
                total += _int(slot.get("max")) or 0
    return total


def _is_cantrip(spell: Mapping[str, Any]) -> bool:
    traits = _get(spell, "system.traits.value")
    return isinstance(traits, list) and "cantrip" in traits


def project_build(actor: Mapping[str, Any]) -> dict[str, Any]:
    """The build projection of an actor (see the design, section 1a).

    ``{"scalars", "lists", "lores", "extras", "notes", "manual"}``. Only
    ``scalars``, ``lists`` and ``lores`` are hashed: ``extras`` holds the
    consumables (play state once sent) and ``notes`` the report lines.
    Tolerant: a value of the wrong type is left out, never an error.
    """
    raw_items = actor.get("items")
    items = (
        # An item put there for the party ledger is the ledger's, not the
        # build's (#1464): Update from Foundry never reads it into the sheet.
        [i for i in raw_items if isinstance(i, dict) and not is_ledger_item(i)]
        if isinstance(raw_items, list)
        else []
    )
    items.sort(key=lambda i: (str(i.get("_id") or ""), str(i.get("name") or "")))
    scalars: dict[str, Any] = {}
    notes: list[str] = []

    def put(path: str, value: Any) -> None:
        if value is not None:
            scalars[path] = value

    put("name", _text(actor.get("name")))
    put("level", _int(_get(actor, "system.details.level.value")))
    manual = _get(actor, "system.build.attributes.manual") is True

    cls = _one(items, "class")
    if cls:
        put("class", _text(cls.get("name")))
        put("class.hp", _int(_get(cls, "system.hp")))
    key = _get(actor, "system.details.keyability.value")
    if not isinstance(key, str) and cls:
        key = _get(cls, "system.keyAbility.selected")
    if isinstance(key, str) and key in ABILITIES:
        put("class.key_attribute", key)
    anc = _one(items, "ancestry")
    if anc:
        put("ancestry", _text(anc.get("name")))
        put("ancestry.hp", _int(_get(anc, "system.hp")))
        put("speed.base", _int(_get(anc, "system.speed")))
    for kind, path in (
        ("heritage", "heritage"),
        ("background", "background"),
        ("deity", "deity"),
    ):
        item = _one(items, kind)
        if item:
            put(path, _text(item.get("name")))

    abilities = _get(actor, "system.abilities")
    if isinstance(abilities, Mapping):
        for k in ABILITIES:
            mod = _num(_get(abilities, f"{k}.mod"))
            if mod is None:
                continue
            put(f"abilities.{k}.mod", math.floor(mod))
            if mod != math.floor(mod):
                put(f"abilities.{k}.partial", True)
    else:
        notes.append("Foundry reported no ability modifiers.")
    for k in SKILLS:
        put(f"skills.{k}.rank", _int(_get(actor, f"system.skills.{k}.rank")))
    put("perception.rank", _int(_get(actor, "system.perception.rank")))
    fmax = _int(_get(actor, "system.resources.focus.max"))
    if fmax is not None and 0 <= fmax <= 10:
        put("focus.max_points", fmax)
    for k in SAVES:
        put(f"saves.{k}.rank", _int(_get(actor, f"system.saves.{k}.rank")))
    for k in DEFENSES:
        put(
            f"proficiency.{k}.rank",
            _int(_get(actor, f"system.proficiencies.defenses.{k}.rank")),
        )
    for k in ATTACKS:
        put(
            f"proficiency.{k}.rank",
            _int(_get(actor, f"system.proficiencies.attacks.{k}.rank")),
        )
    dcs = _get(actor, "system.proficiencies.classDCs")
    if isinstance(dcs, Mapping):
        dc_list = [d for d in dcs.values() if isinstance(d, Mapping)]
        dc = next(
            (d for d in dc_list if d.get("primary")), dc_list[0] if dc_list else None
        )
        if dc:
            put("class_dc.rank", _int(dc.get("rank")))
    size = _get(actor, "system.traits.size.value")
    if isinstance(size, str) and size in SIZES:
        put("size", SIZES[size])
    langs = _get(actor, "system.details.languages.value")
    if isinstance(langs, list):
        names = [_titled(x) for x in langs if isinstance(x, str) and x][:50]
        if names:
            put("languages", names)
    traits = _get(actor, "system.traits.value")
    if isinstance(traits, list):
        names = [_titled(x) for x in traits if isinstance(x, str) and x][:20]
        if names:
            put("traits", names)

    lists: dict[str, list[dict]] = {
        "feats": [],
        "class_features": [],
        "inventory": [],
        "spells": [],
        "cantrips": [],
        "focus_spells": [],
    }
    extras: dict[str, list[dict]] = {"consumables": []}
    lores: list[dict] = []
    counts: dict[str, int] = {}

    def add(bucket: list[dict], kind: str, item: dict, fields: dict) -> None:
        key = row_key(kind, item)
        counts[key] = counts.get(key, 0) + 1
        if counts[key] > 1:
            key = f"{key}#{counts[key]}"
        bucket.append(
            {
                "key": key,
                "kind": kind,
                "name": _text(item.get("name")) or "Unnamed",
                "slug": _get(item, "system.slug")
                if isinstance(_get(item, "system.slug"), str)
                else None,
                "source": source_id(item),
                "fields": fields,
            }
        )

    for item in items:
        kind = item.get("type")
        if kind == "deity":
            continue  # read above, granted or not
        if _get(item, "flags.pf2e.grantedBy"):
            continue  # derived: pf2e puts it back with the item that granted it
        if kind == "lore":
            name = _text(item.get("name"))
            rank = _int(_get(item, "system.proficient.value"))
            if name:
                lores.append({"name": name, "rank": rank if rank is not None else 1})
        elif kind == "feat":
            category = _get(item, "system.category")
            loc = _get(item, "system.location")
            level = _int(_get(item, "system.level.value"))
            m = _LOCATION.match(loc) if isinstance(loc, str) else None
            if m:
                fields = {"slot": FEAT_SLOTS[m.group(1)], "level": int(m.group(2))}
                add(lists["feats"], "feat", item, fields)
            elif category in FEAT_SLOTS:
                fields = {"slot": FEAT_SLOTS[category]}
                if level and 1 <= level <= 20:
                    fields["level"] = level
                add(lists["feats"], "feat", item, fields)
            elif category in FEATURE_CATEGORIES:
                fields = {"slot": "feature"}
                if level and 1 <= level <= 20:
                    fields["level"] = level
                add(lists["class_features"], "feat", item, fields)
            else:
                notes.append(
                    f"{item.get('name')}: a {category or 'feat'} the sheet has no place for."
                )
        elif kind in GEAR_TYPES:
            if kind == "treasure" and _get(item, "system.category") == "coin":
                continue  # the party's ledger, not the sheet's (S1, S7)
            add(lists["inventory"], "item", item, _gear_fields(item))
        elif kind in PLAY_ITEM_TYPES:
            add(extras["consumables"], "item", item, _gear_fields(item))

    _spells(items, lists, scalars, notes, add)
    for k in lists:
        lists[k].sort(key=lambda r: r["key"])
    lores.sort(key=lambda r: r["name"])
    return {
        "v": 1,
        "manual": manual,
        "scalars": dict(sorted(scalars.items())),
        "lists": lists,
        "lores": lores,
        "extras": extras,
        "notes": notes[:40],
    }


def _gear_fields(item: Mapping[str, Any]) -> dict[str, Any]:
    equipped = _get(item, "system.equipped")
    equipped = equipped if isinstance(equipped, Mapping) else {}
    carry = equipped.get("carryType")
    container = _get(item, "system.containerId")
    if isinstance(container, str) and container:
        where = "stowed"
    elif carry in ("worn", "attached"):
        where = "worn"
    elif carry in ("held", "stowed", "dropped"):
        where = carry
    else:
        where = "worn"
    qty = _int(_get(item, "system.quantity"))
    fields: dict[str, Any] = {
        "qty": qty if qty is not None and qty >= 0 else 1,
        "where": where,
    }
    if equipped.get("invested") is True:
        fields["invested"] = True
    return fields


def _spells(items, lists, scalars, notes, add) -> None:
    entries = [i for i in items if i.get("type") == "spellcastingEntry"]
    spells = [i for i in items if i.get("type") == "spell"]
    if not entries:
        return
    focus = [e for e in entries if _get(e, "system.prepared.value") == "focus"]
    others = [e for e in entries if e not in focus]
    main = max(others, key=_entry_total) if others else None
    for e in others:
        if e is not main:
            notes.append(
                f"{e.get('name')}: a second or an item's spellcasting entry, not on the sheet."
            )
    if main is not None:
        kind = _get(main, "system.prepared.value")
        scalars["spellcasting.type"] = (
            "prepared" if kind == "prepared" else "spontaneous"
        )
        tradition = _get(main, "system.tradition.value")
        if tradition in ("arcane", "divine", "occult", "primal"):
            scalars["spellcasting.tradition"] = tradition
        ability = _get(main, "system.ability.value")
        if ability in ABILITIES:
            scalars["spellcasting.attribute"] = ability
        rank = _int(_get(main, "system.proficiency.value"))
        if rank:
            scalars["spellcasting.rank"] = rank
        slots = _get(main, "system.slots")
        prepared_rank: dict[str, int] = {}
        if isinstance(slots, Mapping):
            for name, slot in slots.items():
                m = re.fullmatch(r"slot(\d{1,2})", str(name))
                if not m or not isinstance(slot, Mapping):
                    continue
                n = int(m.group(1))
                mx = _int(slot.get("max"))
                if n >= 1 and mx:
                    scalars[f"slots.{n}.count"] = mx
                for ref in slot.get("prepared") or []:
                    if isinstance(ref, Mapping) and isinstance(ref.get("id"), str):
                        prepared_rank[ref["id"]] = n
        for sp in spells:
            if _get(sp, "system.location.value") != main.get("_id"):
                continue
            lvl = _int(_get(sp, "system.location.heightenedLevel")) or _int(
                _get(sp, "system.level.value")
            )
            if _is_cantrip(sp):
                add(lists["cantrips"], "spell", sp, {})
                continue
            fields: dict[str, Any] = {}
            sid = sp.get("_id")
            if sid in prepared_rank:
                fields["rank"] = prepared_rank[sid]
                fields["prepared"] = True
            elif lvl and 1 <= lvl <= 10:
                fields["rank"] = lvl
            add(lists["spells"], "spell", sp, fields)
    fids = {e.get("_id") for e in focus}
    for sp in spells:
        if _get(sp, "system.location.value") in fids:
            add(lists["focus_spells"], "spell", sp, {})


def build_hash(projection: Mapping[str, Any]) -> str:
    """sha256 of the part of a projection that counts as the build."""
    core = {k: projection.get(k) for k in ("scalars", "lists", "lores")}
    text = json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def validate_projection(value: Any) -> dict[str, Any] | None:
    """The projection as stored, or None when it is not one (the server checks
    what the module reported before it keeps it)."""
    if not isinstance(value, dict):
        return None
    for key in ("scalars", "lists", "lores"):
        if key not in value:
            return None
    if not isinstance(value["scalars"], dict) or not isinstance(value["lists"], dict):
        return None
    if not isinstance(value["lores"], list):
        return None
    if len(json.dumps(value, separators=(",", ":")).encode()) > MAX_PROJECTION_BYTES:
        return None
    return value


# ── Differences between two projections ──────────────────────────────────────


def consumable_keys(projection: Mapping[str, Any] | None) -> dict[str, str]:
    """``{row key: name}`` of a projection's consumables and ammunition.

    Which consumables a character carries is build data (D374, the rc1 live
    check: a potion deleted in Foundry was put back by the next automatic
    send); how many is play state. Kept out of :func:`build_hash` so the hash
    of every actor already linked stays what it was."""
    rows = ((projection or {}).get("extras") or {}).get("consumables") or []
    out: dict[str, str] = {}
    for r in rows:
        if isinstance(r, Mapping) and isinstance(r.get("name"), str):
            key = r.get("key") if isinstance(r.get("key"), str) else None
            out[key or f"item:n:{norm_name(r['name'])}"] = r["name"]
    return out


def consumables_differ(
    old: Mapping[str, Any] | None, new: Mapping[str, Any] | None
) -> bool:
    """Whether a consumable was added or removed between two of Foundry's
    builds; a change of count alone is not one, and a build stored without
    ``extras`` never reads as changed."""
    if not (
        isinstance((old or {}).get("extras"), dict)
        and isinstance((new or {}).get("extras"), dict)
    ):
        return False
    return consumable_keys(old).keys() != consumable_keys(new).keys()


def diff_lines(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[dict[str, Any]]:
    """What changed from *old* to *new*, for "See what's different": scalars
    (``{label key, from, to}``) and the rows added or removed per list."""
    out: list[dict[str, Any]] = []
    a, b = old.get("scalars") or {}, new.get("scalars") or {}
    for path in sorted(set(a) | set(b)):
        if a.get(path) != b.get(path):
            out.append(
                {"kind": "value", "path": path, "from": a.get(path), "to": b.get(path)}
            )
    for field in sorted(set(old.get("lists") or {}) | set(new.get("lists") or {})):
        before = {r["key"]: r for r in (old.get("lists") or {}).get(field, [])}
        after = {r["key"]: r for r in (new.get("lists") or {}).get(field, [])}
        for key in sorted(after.keys() - before.keys()):
            out.append({"kind": "added", "field": field, "name": after[key]["name"]})
        for key in sorted(before.keys() - after.keys()):
            out.append({"kind": "removed", "field": field, "name": before[key]["name"]})
        for key in sorted(after.keys() & before.keys()):
            if after[key]["fields"] != before[key]["fields"]:
                out.append(
                    {"kind": "changed", "field": field, "name": after[key]["name"]}
                )
    # A consumable's presence is build (D374); its count is play state. Only
    # between two of Foundry's builds: a sheet's projection carries no extras.
    both = isinstance(old.get("extras"), dict) and isinstance(new.get("extras"), dict)
    before_c = consumable_keys(old) if both else {}
    after_c = consumable_keys(new) if both else {}
    for key in sorted(after_c.keys() - before_c.keys()):
        out.append({"kind": "added", "field": "inventory", "name": after_c[key]})
    for key in sorted(before_c.keys() - after_c.keys()):
        out.append({"kind": "removed", "field": "inventory", "name": before_c[key]})
    la = {r["name"]: r["rank"] for r in old.get("lores") or []}
    lb = {r["name"]: r["rank"] for r in new.get("lores") or []}
    for name in sorted(set(la) | set(lb)):
        if la.get(name) != lb.get(name):
            out.append(
                {"kind": "lore", "name": name, "from": la.get(name), "to": lb.get(name)}
            )
    return out


# ── Play state: Foundry → the sheet's hot half ───────────────────────────────

PLAY_ACTOR_PATHS: list[dict[str, Any]] = [
    {"path": "system.attributes.hp.value"},
    {"path": "system.attributes.hp.temp"},
    {"path": "system.attributes.hp.max"},
    {"path": "system.resources.heroPoints.value"},
    {"path": "system.resources.focus.value"},
]
PLAY_ITEM_PATHS: list[dict[str, Any]] = [
    {"path": "_id"},
    {"path": "type"},
    {"path": "name"},
    {"path": "system.slug"},
    {"path": "system.value.value"},
    {"path": "system.quantity"},
    {"path": "system.prepared.value"},
    {"path": "system.slots", "deep": True},
]
#: Spells are here for their names alone: a slot says which spell is spent by
#: its id (#1771). Every path above is paid for once per spell, inside a frame
#: of 16 KiB, so only what ``play_state`` reads is asked for.
PLAY_ITEM_TYPES_WATCHED = [
    "condition",
    "spellcastingEntry",
    "consumable",
    "ammo",
    "spell",
]
_SLUG = re.compile(r"^[a-z0-9-]{1,60}$")
TRACKS = {"dying": 4, "wounded": 3}


def play_state(actor: Mapping[str, Any]) -> dict[str, Any]:
    """The play state in a module report, bounded and typed. ``hp`` is
    ``{current, temp, max}``; ``conditions`` ``{slug: value}``; ``tracks``
    ``{dying|wounded: n}``; ``slots`` ``{rank: left}`` (spontaneous);
    ``expended`` ``{normalised name: {rank: [spent, prepared]}}`` of prepared
    spells, left out when a slot names a spell the report doesn't hold: the
    sheet's own marks then stand; ``qty`` ``{normalised name: [quantity, …]}``,
    one for each stack of consumables and ammunition."""
    raw_items = actor.get("items")
    items = (
        [i for i in raw_items if isinstance(i, dict)]
        if isinstance(raw_items, list)
        else []
    )
    out: dict[str, Any] = {}
    hp: dict[str, int] = {}
    for key, path in (("current", "value"), ("temp", "temp"), ("max", "max")):
        n = _int(_get(actor, f"system.attributes.hp.{path}"))
        if n is not None and 0 <= n <= 100000:
            hp[key] = n
    if hp:
        out["hp"] = hp
    hero = _int(_get(actor, "system.resources.heroPoints.value"))
    if hero is not None and 0 <= hero <= 10:
        out["hero"] = hero
    focus = _int(_get(actor, "system.resources.focus.value"))
    if focus is not None and 0 <= focus <= 20:
        out["focus"] = focus
    conditions: dict[str, int] = {}
    tracks: dict[str, int] = {}
    slots: dict[str, int] = {}
    expended: dict[str, dict[int, list[int]]] = {}
    unnamed = False
    qty: dict[str, list[int]] = {}
    names = {
        str(i.get("_id")): norm_name(str(i.get("name") or ""))
        for i in items
        if i.get("type") == "spell" and i.get("_id")
    }
    for item in items:
        kind = item.get("type")
        if kind == "condition":
            slug = _get(item, "system.slug")
            if not isinstance(slug, str) or not _SLUG.match(slug):
                continue
            value = _int(_get(item, "system.value.value"))
            value = 1 if value is None else value
            if not 0 <= value <= 99:
                continue
            if slug in TRACKS:
                tracks[slug] = min(value, TRACKS[slug])
            else:
                conditions[slug] = value
        elif kind == "spellcastingEntry":
            sl = _get(item, "system.slots")
            if not isinstance(sl, Mapping):
                continue
            prepared = _get(item, "system.prepared.value") == "prepared"
            for name, slot in sl.items():
                m = re.fullmatch(r"slot(\d{1,2})", str(name))
                if not m or not isinstance(slot, Mapping) or int(m.group(1)) < 1:
                    continue
                if prepared:
                    refs = slot.get("prepared")
                    for ref in refs if isinstance(refs, list) else []:
                        if not isinstance(ref, Mapping) or not isinstance(
                            ref.get("id"), str
                        ):
                            continue  # an empty slot
                        spell = names.get(ref["id"])
                        if not spell:
                            unnamed = True
                            continue
                        ranks = expended.setdefault(spell, {})
                        n = ranks.setdefault(int(m.group(1)), [0, 0])
                        n[0] += ref.get("expended") is True
                        n[1] += 1
                else:
                    left = _int(slot.get("value"))
                    if left is not None and 0 <= left <= 99:
                        slots[m.group(1)] = max(slots.get(m.group(1), 0), left)
        elif kind in PLAY_ITEM_TYPES:
            n = _int(_get(item, "system.quantity"))
            name = norm_name(str(item.get("name") or ""))
            if n is not None and 0 <= n <= 100000 and name:
                qty.setdefault(name, []).append(n)
    out["conditions"] = dict(sorted(conditions.items()))
    out["tracks"] = tracks
    if slots:
        out["slots"] = slots
    if expended and not unnamed:
        out["expended"] = dict(sorted(expended.items())[:200])
    if qty:
        out["qty"] = dict(sorted(qty.items())[:200])
    return out


# ── The documents Quest Board sends ──────────────────────────────────────────

#: The paths an ``update_character`` document may carry; the module enforces
#: the same list and refuses anything else.
UPDATE_PATHS = (
    "name",
    "system.details.level.value",
    "system.details.keyability.value",
    "system.details.languages.value",
    "system.traits.size.value",
    "system.build.attributes.manual",
)
UPDATE_PREFIXES = ("system.abilities.", "system.skills.")


def _set(doc: dict, path: str, value: Any) -> None:
    keys = path.split(".")
    for k in keys[:-1]:
        doc = doc.setdefault(k, {})
    doc[keys[-1]] = value


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _carry(fields: Mapping[str, Any]) -> dict[str, Any]:
    where = fields.get("where")
    carry = {"held": "held", "stowed": "stowed", "dropped": "dropped"}.get(
        where, "worn"
    )
    equipped: dict[str, Any] = {"carryType": carry}
    if carry == "held":
        equipped["handsHeld"] = 1
    if carry == "worn":
        equipped["inSlot"] = True
    if fields.get("invested") is True:
        equipped["invested"] = True
    return equipped


RUNE_GRADES = {"": 1, "greater": 2, "major": 3}
_RUNE_NAME = re.compile(
    r"^\+(?P<potency>[1-4])\s+(?:(?P<grade>greater|major)\s+)?(?P<kind>striking|resilient)?\b",
    re.IGNORECASE,
)


def runes_of(stored: Any, name: str) -> dict[str, int]:
    """A weapon's or armour's fundamental runes: the row's own (its
    ``overrides.runes``), else read from a name like "+1 striking rapier"
    (#1447: the base item was found and the runes were lost). Only potency
    (1-4), striking and resilient (1-3) are ever sent."""
    out: dict[str, int] = {}
    if isinstance(stored, Mapping):
        for key, top in (("potency", 4), ("striking", 3), ("resilient", 3)):
            n = _int(stored.get(key))
            if n is not None and 0 < n <= top:
                out[key] = n
        return out
    m = _RUNE_NAME.match(str(name or "").strip())
    if not m:
        return out
    out["potency"] = int(m.group("potency"))
    if m.group("kind"):
        out[m.group("kind").lower()] = RUNE_GRADES[(m.group("grade") or "").lower()]
    return out


#: A sheet list → the Foundry item type a row of it is, when no rules record
#: says (its name is then looked up in the system's own compendium).
LOOKUP_TYPES = {
    "feats": "feat",
    "inventory": "equipment",
    "spells": "spell",
    "cantrips": "spell",
    "focus_spells": "spell",
}


def character_payload(
    *,
    link: str,
    data: Mapping[str, Any],
    rows: list[Mapping[str, Any]],
    singles: Mapping[str, Mapping[str, str] | None],
    create: bool,
    manual: bool,
    observed_manual: bool | None = None,
) -> dict[str, Any]:
    """The ``create_character`` / ``update_character`` payload for a sheet.

    *data* the sheet's source values (already filtered to what its player may
    read); *rows* its entries as ``{id, field, kind, name, slug, fields,
    compendium}``; *singles* the compendium reference of each of class,
    ancestry, heritage, background and deity by field name (None: not found).
    Play state is not in an update: HP, resources, conditions, expended
    spells, consumable counts and coins have no path here by construction.
    """
    name = _text(data.get("name")) or "Unnamed"
    system: dict[str, Any] = {}
    level = _int(data.get("level"))
    if level is not None:
        _set(system, "details.level.value", level)
    key = data.get("class.key_attribute")
    if key in ABILITIES:
        _set(system, "details.keyability.value", key)
    for k in SKILLS:
        rank = _int(data.get(f"skills.{k}.rank"))
        if rank is not None and 0 <= rank <= 4:
            _set(system, f"skills.{k}.rank", rank)
    size = SIZE_CODES.get(str(data.get("size") or ""))
    if size:
        _set(system, "traits.size.value", size)
    langs = data.get("languages")
    if isinstance(langs, list):
        _set(
            system,
            "details.languages.value",
            [s for s in (_slug(str(x)) for x in langs[:50]) if s],
        )
    # Abilities are typed modifiers: only an actor in manual mode takes them.
    if create or manual:
        _set(system, "build.attributes.manual", True)
        for k in ABILITIES:
            mod = _num(data.get(f"abilities.{k}.mod"))
            if mod is not None:
                half = 0.5 if data.get(f"abilities.{k}.partial") is True else 0
                _set(system, f"abilities.{k}.mod", mod + half)
    document: dict[str, Any] = {
        "name": name,
        "system": system,
        "flags": {"quest-board": {"link": link}},
    }
    if create:
        document["type"] = "character"

    items: list[dict[str, Any]] = []
    for field in ("ancestry", "heritage", "background", "class", "deity"):
        ref = singles.get(field)
        single = _text(data.get(field), 200)
        if ref or single:
            spec: dict[str, Any] = {
                "row": f"single:{field}",
                "type": field,
                "name": single or "",
                # Not among the campaign's rules: the module looks for it by
                # name in the system's own compendium (#1440).
                "compendium": dict(ref) if ref else None,
                **({} if ref else {"lookup": True}),
            }
            ancestry = _text(data.get("ancestry"), 100)
            if field == "heritage" and single and ancestry:
                # pf2e names some heritages with their ancestry ("Versatile
                # Human" for a sheet's "Versatile"): a second name to try.
                spec["also"] = [f"{single} {ancestry}"[:200]]
            subclass = _text(data.get("class.subclass"), 100)
            if field == "class" and subclass:
                # The class's own choice (a rogue's racket) is the sheet's
                # subclass: the module answers Foundry's question with it
                # (D370), and Foundry asks the GM only what the sheet can't say.
                spec["subclass"] = subclass
            items.append(spec)
    for lore in data.get("lores") or []:
        if isinstance(lore, Mapping) and _text(lore.get("name"), 100):
            rank = _int(lore.get("rank"))
            items.append(
                {
                    "row": f"lore:{norm_name(str(lore['name']))}",
                    "type": "lore",
                    "name": _text(lore["name"], 100),
                    "compendium": None,
                    "system": {
                        "proficient": {"value": rank if rank is not None else 1}
                    },
                }
            )
    skipped: list[str] = []
    for row in rows:
        field = row.get("field")
        comp = row.get("compendium")
        fields = row.get("fields") or {}
        if field == "class_features":
            continue  # the class item grants them
        name = _text(row.get("name"), 200)
        if not name:
            continue
        ftype = row.get("foundry_type") or LOOKUP_TYPES.get(str(field))
        if not comp and not ftype:
            skipped.append(name)
            continue
        item: dict[str, Any] = {
            "row": str(row["id"]),
            "type": ftype or "equipment",
            "name": name,
            "compendium": dict(comp) if comp else None,
        }
        if not comp:
            # No rules record behind the row: the module looks for it by name
            # in the system's own compendium, and reports what it can't find.
            item["lookup"] = True
        overlay: dict[str, Any] = {}
        if field == "feats":
            slot, lv = fields.get("slot"), _int(fields.get("level"))
            if slot in FEAT_SLOTS.values() and lv:
                overlay["location"] = f"{slot}-{lv}"
        elif field == "inventory":
            qty = _int(fields.get("qty"))
            overlay["quantity"] = qty if qty is not None and qty >= 0 else 1
            overlay["equipped"] = _carry(fields)
            runes = runes_of(row.get("runes"), name)
            if runes:
                overlay["runes"] = runes
        elif field in ("spells", "cantrips", "focus_spells"):
            item["entry"] = "focus" if field == "focus_spells" else "main"
            item["rank"] = _int(fields.get("rank"))
            item["prepared"] = fields.get("prepared") is True
        if overlay:
            item["system"] = overlay
        items.append(item)

    payload: dict[str, Any] = {
        "document": document,
        "items": items,
        "keep": sorted({i["row"] for i in items}),
        "skipped": skipped[:50],
        # What the sheet chose, by name: the subclass and every feat and class
        # feature. When pf2e stops to ask (a rogue's racket, Natural Ambition's
        # feat), the module picks the option of one of these names, and asks
        # the GM only when none matches (D370).
        "answers": _answers(data, rows),
    }
    tradition = data.get("spellcasting.tradition")
    if tradition:
        slots = {}
        for n in range(1, 11):
            c = _int(data.get(f"slots.{n}.count"))
            if c:
                slots[f"slot{n}"] = {"max": c}
        payload["spellcasting"] = {
            "name": f"{str(tradition).capitalize()} Spells",
            "tradition": tradition,
            "prepared": data.get("spellcasting.type") or "prepared",
            "ability": data.get("spellcasting.attribute") or "int",
            "proficiency": _int(data.get("spellcasting.rank")) or 1,
            "slots": slots,
        }
    if create:
        payload["play_init"] = {
            "hero": 1,
            "focus": _int(data.get("focus.max_points")) or 0,
            "full_hp": True,
        }
    return payload


ANSWERS_MAX = 100


def _answers(data: Mapping[str, Any], rows: list[Mapping[str, Any]]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    sub = _text(data.get("class.subclass"), 100)
    names = [sub] if sub else []
    names += [
        str(r.get("name") or "")
        for r in rows
        if r.get("field") in ("feats", "class_features")
    ]
    for name in names:
        name = " ".join(name.split())[:100]
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            out.append(name)
    return out[:ANSWERS_MAX]


def payload_hash(payload: Mapping[str, Any]) -> str:
    text = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(text.encode()).hexdigest()


_PACK_DIR = re.compile(r"^[a-z0-9][a-z0-9-]*$")
#: The sheet list → the rules record's kind.
LIST_KINDS = {
    "feats": "feat",
    "class_features": "feat",
    "inventory": "item",
    "spells": "spell",
    "cantrips": "spell",
    "focus_spells": "spell",
}
SCALAR_PREFIXES = (
    "name",
    "level",
    "class",
    "ancestry",
    "heritage",
    "background",
    "deity",
    "abilities.",
    "skills.",
    "perception.",
    "saves.",
    "proficiency.",
    "class_dc.",
    "size",
    "speed.",
    "languages",
    "traits",
    "spellcasting.",
    "slots.",
    "focus.max_points",
)


def compendium_for_item(source_ref: Mapping[str, Any] | None) -> dict[str, str] | None:
    """``{"pack": "pf2e.feats-srd", "id": "<id>"}`` for a rules record
    imported from Foundry (its ``source_ref`` is ``{format, id, path}``), or
    None. The NPC push's rule, without its "npc only"."""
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
    if rest and rest[0] == "pf2e":
        rest = rest[1:]
    if len(rest) < 2 or not _PACK_DIR.match(rest[0]):
        return None
    return {"pack": f"pf2e.{rest[0]}", "id": doc_id}


def sheet_projection(
    data: Mapping[str, Any], entries: list[Mapping[str, Any]]
) -> dict[str, Any]:
    """The sheet in the projection's shape, for "Foundry will change" (rows
    are keyed by kind and name: that is all a sheet row and an actor's item
    share)."""
    scalars = {
        k: v
        for k, v in data.items()
        if isinstance(k, str)
        and k != "lores"
        and k.startswith(SCALAR_PREFIXES)
        and v is not None
    }
    lists: dict[str, list[dict]] = {k: [] for k in LIST_KINDS}
    for row in entries:
        field = row.get("field")
        if field not in lists:
            continue
        kind = LIST_KINDS[field]
        lists[field].append(
            {
                "key": f"{kind}:n:{norm_name(str(row.get('name') or ''))}",
                "kind": kind,
                "name": str(row.get("name") or ""),
                "fields": dict(row.get("fields") or {}),
            }
        )
    for rows in lists.values():
        rows.sort(key=lambda r: r["key"])
    raw = data.get("lores")
    lores = [
        {"name": r["name"], "rank": r.get("rank", 1)}
        for r in (raw if isinstance(raw, list) else [])
        if isinstance(r, Mapping) and r.get("name")
    ]
    return {
        "scalars": dict(sorted(scalars.items())),
        "lists": lists,
        "lores": sorted(lores, key=lambda r: r["name"]),
    }


# ── Hero points at the start of a session (D209, [S6]) ───────────────────────

HERO_PATH = "system.resources.heroPoints.value"


def hero_reset_command(document_id: str, value: int, session_id: str) -> dict[str, Any]:
    """The ``set_play`` payload for a session-start hero point reset."""
    return {
        "document_id": document_id,
        "session_id": session_id,
        "values": [{"path": HERO_PATH, "value": int(value)}],
    }


def build_request() -> dict[str, Any]:
    return {"paths": ACTOR_PATHS, "item_paths": ITEM_PATHS, "item_types": ITEM_TYPES}


def watch_request() -> dict[str, Any]:
    return {
        "paths": PLAY_ACTOR_PATHS,
        "item_paths": PLAY_ITEM_PATHS,
        "item_types": PLAY_ITEM_TYPES_WATCHED,
    }


class Pf2eCharacter:
    """The adapter-facing facade: ``base.FoundryAdapter`` looks for these."""

    system_key = SYSTEM_KEY
    project_build = staticmethod(project_build)
    build_hash = staticmethod(build_hash)
    diff_lines = staticmethod(diff_lines)
    play_state = staticmethod(play_state)
    character_payload = staticmethod(character_payload)
    hero_reset_command = staticmethod(hero_reset_command)
    sheet_projection = staticmethod(sheet_projection)
    compendium_for_item = staticmethod(compendium_for_item)

    @staticmethod
    def build_request() -> dict[str, Any]:
        return {
            "paths": ACTOR_PATHS,
            "item_paths": ITEM_PATHS,
            "item_types": ITEM_TYPES,
        }

    @staticmethod
    def watch_request() -> dict[str, Any]:
        return {
            "paths": PLAY_ACTOR_PATHS,
            "item_paths": PLAY_ITEM_PATHS,
            "item_types": PLAY_ITEM_TYPES_WATCHED,
        }
