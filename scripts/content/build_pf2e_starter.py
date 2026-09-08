#!/usr/bin/env python3
"""Build the Pathfinder 2e starter pack from the Foundry pf2e packs (#553).

    python scripts/content/build_pf2e_starter.py \
        --source ~/src/foundryvtt-pf2e --pin v7.4.1 \
        --out dist/pf2e-orc.qbpack

Reads only the six packs listed in :data:`PACKS`, keeps only records whose
`system.publication.license` is `"ORC"`, and **drops creature flavour text**
(`system.details.publicNotes` and `privateNotes`) before mapping. That last
rule is not cosmetic: the ORC License covers mechanics but excludes Reserved
Material — proper nouns, deities, nations, plots — and on a Pathfinder stat
block that material lives almost entirely in the flavour paragraphs. Mechanics
in, prose about Golarion out.

Mapping note (#553, lane 4): the creature mapping below is deliberately small
and duplicates what lane 2's `app/reference/adapters/foundry.py` will do
properly. It exists because the two lanes were built in parallel. **At merge,
reconcile the two and have this script call the adapter.** The script warns on
stderr when the adapter has landed.

Running it for real is a release step; nothing it produces is committed.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

# `_qbpack` puts webapp/backend on sys.path as a side effect of import, so it
# must be imported before anything under `app.`.
from _qbpack import (
    add_common_args,
    build_manifest,
    extract_zip,
    md_table,
    provenance_line,
    render_sources_md,
    report,
    resolve_created_at,
    resolve_source,
    sort_records,
    sources_path,
    write_qbpack,
    write_sources_md,
)
from _foundry_text import html_to_markdown
from app.reference.adapters.base import Licence, NormalizedRecord

GENERATOR = "scripts/content/build_pf2e_starter.py"

#: The Foundry pf2e packs we take. Remaster bestiaries plus the rules glossary
#: packs; everything else in that repo is either pre-remaster (OGL) or a
#: mixture, and the per-record licence filter is the real gate anyway.
PACKS = (
    "pathfinder-monster-core",
    "howl-of-the-wild-bestiary",
    "conditions",
    "actions",
    "bestiary-ability-glossary-srd",
    "spells",
)

REQUIRED_LICENSE = "ORC"

#: The ORC Notice, reproduced verbatim as the licence requires.
ORC_NOTICE = (
    "This product is licensed under the ORC License located at the Library of "
    "Congress at TX 9-307-067 and available online at various locations."
)

ORC_URL = "https://paizo.com/orclicense"

UPSTREAM = "https://github.com/foundryvtt/pf2e"

DEFAULT_KEY = "pf2e-orc"
DEFAULT_NAME = "Pathfinder 2e core reference (ORC)"
PUBLISHER = "Paizo Inc."

#: The flavour fields dropped from every creature before mapping.
FLAVOUR_FIELDS = ("publicNotes", "privateNotes")

_SIZES = {
    "tiny": "Tiny",
    "sm": "Small",
    "med": "Medium",
    "lg": "Large",
    "huge": "Huge",
    "grg": "Gargantuan",
}

_ABILITIES = {
    "str": "strength",
    "dex": "dexterity",
    "con": "constitution",
    "int": "intelligence",
    "wis": "wisdom",
    "cha": "charisma",
}

_ACTOR_KINDS = {
    "npc": "creature",
    "familiar": "creature",
    "character": "creature",
    "hazard": "hazard",
    "vehicle": "other",
    "army": "other",
}

_ITEM_KINDS = {
    "condition": "condition",
    "action": "action",
    "spell": "spell",
    "feat": "feat",
    "effect": "other",
    "background": "background",
    "class": "class",
    "ancestry": "other",
    "heritage": "other",
    "lore": "other",
    "campaignFeature": "other",
    "equipment": "item",
    "weapon": "item",
    "armor": "item",
    "shield": "item",
    "consumable": "item",
    "treasure": "item",
    "backpack": "item",
    "kit": "item",
}


def orc_attribution(products: list[str]) -> str:
    """The ORC attribution line, naming the licensor and the products used."""
    listed = "; ".join(products) if products else "Pathfinder Second Edition"
    return (
        "Attribution: This work includes material from the following products, "
        f"published by Paizo Inc. and licensed under the ORC License: {listed}. "
        "Paizo Inc. is the Licensor of that material and has not reviewed or "
        "endorsed this work."
    )


def orc_licence(products: list[str]) -> Licence:
    return Licence(
        id="orc",
        name="ORC License",
        url=ORC_URL,
        notice=f"{ORC_NOTICE}\n\n{orc_attribution(products)}",
        redistributable=True,
    )


# ── Reading the Foundry pack tree ─────────────────────────────────────────────


def find_packs_dir(root: Path) -> Path:
    """Locate the directory that holds the named packs.

    Accepts a repo checkout, the `packs/` directory itself, or an extracted
    zip with one wrapper directory (`pf2e-main/packs`).
    """
    candidates = [root, root / "packs"]
    candidates += [child for child in sorted(root.iterdir()) if child.is_dir()]
    candidates += [
        child / "packs" for child in sorted(root.iterdir()) if child.is_dir()
    ]
    for candidate in candidates:
        if candidate.is_dir() and any((candidate / pack).is_dir() for pack in PACKS):
            return candidate
    raise SystemExit(
        f"error: none of the expected packs ({', '.join(PACKS)}) were found "
        f"under {root}. Point --source at a foundryvtt/pf2e checkout, its "
        "packs/ directory, or a zip of either."
    )


def iter_documents(packs_dir: Path):
    """Yield `(pack, relative_path, document)` for every JSON document."""
    for pack in PACKS:
        pack_dir = packs_dir / pack
        if not pack_dir.is_dir():
            report(f"warning: pack {pack} is missing from {packs_dir}")
            continue
        for path in sorted(pack_dir.rglob("*.json")):
            if not path.is_file():
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8-sig"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise SystemExit(f"error: {path} is not valid JSON: {exc}") from exc
            documents = payload if isinstance(payload, list) else [payload]
            relative = f"packs/{pack}/{path.relative_to(pack_dir).as_posix()}"
            for document in documents:
                if isinstance(document, dict):
                    yield pack, relative, document


# ── Mapping (see the "reconcile at merge" note in the module docstring) ───────


def _dig(source: Any, *path: str) -> Any:
    for key in path:
        if not isinstance(source, dict):
            return None
        source = source.get(key)
    return source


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
    return None


def _publication(document: dict) -> dict:
    """The record's publication block, wherever this pf2e version keeps it.

    Items carry `system.publication`; actors carry `system.details.publication`.
    The spec names the former, but filtering on it alone would silently drop
    every creature — the one thing this pack exists to ship — so both are
    consulted, `system.publication` first.
    """
    system = document.get("system") or {}
    for candidate in (
        system.get("publication"),
        _dig(system, "details", "publication"),
    ):
        if isinstance(candidate, dict) and candidate:
            return candidate
    return {}


def _first_int(*values: Any) -> int | None:
    for value in values:
        number = _as_int(value)
        if number is not None:
            return number
    return None


def summarise(text: str, limit: int = 200) -> str:
    flat = " ".join(re.sub(r"[#*_`>\[\]]", "", text or "").split())
    if not flat:
        return ""
    match = re.search(r"(?<=[.!?])\s", flat)
    if match and match.start() < limit:
        flat = flat[: match.start()]
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def render_speed(speed: Any) -> str | None:
    if isinstance(speed, str):
        return speed.strip() or None
    if not isinstance(speed, dict):
        return None
    parts: list[str] = []
    base = _as_int(speed.get("value"))
    if base is not None:
        parts.append(f"{base} feet")
    for other in speed.get("otherSpeeds") or []:
        if not isinstance(other, dict):
            continue
        movement = str(other.get("type") or "").strip()
        distance = _as_int(other.get("value"))
        if movement and distance is not None:
            parts.append(f"{movement} {distance} feet")
    return ", ".join(parts) or None


def creature_stats(system: dict) -> dict | None:
    """The pf2e stat envelope: AC, HP, level, perception, speed, mods, size."""
    values: dict[str, Any] = {}
    armor_class = _first_int(_dig(system, "attributes", "ac", "value"))
    if armor_class is not None:
        values["armor_class"] = armor_class
    hit_points = _first_int(
        _dig(system, "attributes", "hp", "max"),
        _dig(system, "attributes", "hp", "value"),
    )
    if hit_points is not None:
        values["hit_points"] = hit_points
    level = _first_int(_dig(system, "details", "level", "value"))
    if level is not None:
        values["creature_level"] = level
    perception = _first_int(
        _dig(system, "perception", "mod"),
        _dig(system, "attributes", "perception", "value"),
    )
    if perception is not None:
        values["perception"] = perception
    speed = render_speed(_dig(system, "attributes", "speed"))
    if speed:
        values["speed"] = speed
    abilities = _dig(system, "abilities") or {}
    for short, long in _ABILITIES.items():
        modifier = _first_int(_dig(abilities, short, "mod"))
        if modifier is not None:
            values[long] = modifier
    size = _SIZES.get(str(_dig(system, "traits", "size", "value") or "").lower())
    if size:
        values["size"] = size
    if not values:
        return None
    return {"system": "pf2e", "schema_version": 1, "values": values}


def _bonus_list(entries: Any, key: str = "base") -> str | None:
    if not isinstance(entries, dict):
        return None
    parts = []
    for name in sorted(entries):
        entry = entries[name]
        bonus = _first_int(
            _dig(entry, key),
            _dig(entry, "value"),
            None if isinstance(entry, dict) else entry,
        )
        if bonus is not None:
            parts.append(f"{name.replace('-', ' ').title()} {bonus:+d}")
    return ", ".join(parts) or None


def _iva_list(entries: Any) -> str | None:
    """Immunities / weaknesses / resistances, which share a shape."""
    if not isinstance(entries, list):
        return None
    parts = []
    for entry in entries:
        if isinstance(entry, str):
            parts.append(entry)
            continue
        if not isinstance(entry, dict):
            continue
        label = str(entry.get("type") or "").strip()
        amount = _as_int(entry.get("value"))
        if label:
            parts.append(f"{label} {amount}" if amount is not None else label)
    return ", ".join(parts) or None


def _senses(system: dict) -> str | None:
    senses = _dig(system, "perception", "senses") or _dig(system, "traits", "senses")
    if isinstance(senses, str):
        return senses.strip() or None
    if not isinstance(senses, list):
        return None
    parts = []
    for sense in senses:
        if isinstance(sense, str):
            parts.append(sense)
        elif isinstance(sense, dict):
            label = str(sense.get("type") or "").strip()
            distance = _as_int(_dig(sense, "range"))
            if label:
                parts.append(f"{label} {distance} feet" if distance else label)
    return ", ".join(parts) or None


def _strike_line(item: dict) -> str:
    system = item.get("system") or {}
    bonus = _as_int(_dig(system, "bonus", "value"))
    pieces = []
    if bonus is not None:
        pieces.append(f"{bonus:+d}")
    damage = []
    rolls = _dig(system, "damageRolls") or {}
    if isinstance(rolls, dict):
        for key in sorted(rolls):
            roll = rolls[key]
            if not isinstance(roll, dict):
                continue
            formula = str(roll.get("damage") or "").strip()
            kind = str(roll.get("damageType") or "").strip()
            if formula:
                damage.append(f"{formula} {kind}".strip())
    if damage:
        pieces.append("Damage " + ", ".join(damage))
    return "; ".join(pieces)


def creature_body(system: dict, items: list) -> str:
    blocks: list[str] = []
    languages = _dig(system, "details", "languages", "value")
    if isinstance(languages, list) and languages:
        blocks.append("**Languages** " + ", ".join(str(x) for x in languages))
    senses = _senses(system)
    if senses:
        blocks.append(f"**Senses** {senses}")
    skills = _bonus_list(_dig(system, "skills"))
    if skills:
        blocks.append(f"**Skills** {skills}")
    saves = _bonus_list(_dig(system, "saves"), key="value")
    if saves:
        blocks.append(f"**Saves** {saves}")
    for label, field in (
        ("Immunities", "immunities"),
        ("Weaknesses", "weaknesses"),
        ("Resistances", "resistances"),
    ):
        line = _iva_list(_dig(system, "attributes", field))
        if line:
            blocks.append(f"**{label}** {line}")

    strikes = [item for item in items if item.get("type") == "melee"]
    actions = [item for item in items if item.get("type") == "action"]
    spells = [item for item in items if item.get("type") == "spell"]

    if actions:
        blocks.append("## Abilities")
        for item in sorted(actions, key=lambda i: str(i.get("name") or "")):
            blocks.append(f"### {item.get('name') or 'Ability'}")
            body = html_to_markdown(_dig(item, "system", "description", "value"))
            if body:
                blocks.append(body)
    if strikes:
        blocks.append("## Strikes")
        for item in sorted(strikes, key=lambda i: str(i.get("name") or "")):
            blocks.append(f"### {item.get('name') or 'Strike'}")
            line = _strike_line(item)
            if line:
                blocks.append(line)
    if spells:
        blocks.append("## Spells")
        names = sorted({str(item.get("name") or "").strip() for item in spells} - {""})
        blocks.append("\n".join(f"- {name}" for name in names))
    return "\n\n".join(block for block in blocks if block).strip()


def creature_traits(system: dict) -> list[str]:
    traits = [
        str(trait).strip().lower()
        for trait in (_dig(system, "traits", "value") or [])
        if str(trait).strip()
    ]
    rarity = str(_dig(system, "traits", "rarity") or "").strip().lower()
    if rarity and rarity != "common":
        traits.insert(0, rarity)
    size = _SIZES.get(str(_dig(system, "traits", "size", "value") or "").lower())
    if size:
        traits.append(size.lower())
    seen: set[str] = set()
    return [t for t in traits if not (t in seen or seen.add(t))]


def document_slug(document: dict, relative: str) -> str:
    for candidate in (
        _dig(document, "system", "slug"),
        Path(relative).stem,
        document.get("name"),
    ):
        if isinstance(candidate, str) and candidate.strip():
            slug = re.sub(r"[^a-z0-9]+", "-", candidate.strip().lower()).strip("-")
            if slug:
                return slug
    return ""


def map_document(
    document: dict, relative: str, licence: Licence
) -> tuple[NormalizedRecord | None, bool]:
    """Map one Foundry document. Returns `(record, dropped_flavour)`."""
    name = document.get("name")
    slug = document_slug(document, relative)
    if not isinstance(name, str) or not name.strip() or not slug:
        return None, False

    system = dict(document.get("system") or {})
    doc_type = str(document.get("type") or "")
    items = [item for item in (document.get("items") or []) if isinstance(item, dict)]
    is_actor = doc_type in _ACTOR_KINDS and "items" in document

    dropped_flavour = False
    if is_actor:
        details = dict(system.get("details") or {})
        for field in FLAVOUR_FIELDS:
            if str(details.get(field) or "").strip():
                dropped_flavour = True
            details.pop(field, None)
        system["details"] = details

    if is_actor:
        kind = _ACTOR_KINDS[doc_type]
        stats = creature_stats(system)
        body = creature_body(system, items)
        traits = creature_traits(system)
        level = _first_int(_dig(system, "details", "level", "value"))
        summary = f"Level {level} {kind}" if level is not None else kind.title()
        if traits:
            summary += " (" + ", ".join(traits[:4]) + ")"
    else:
        kind = _ITEM_KINDS.get(doc_type, "other")
        stats = None
        body = html_to_markdown(_dig(system, "description", "value"))
        traits = creature_traits(system)
        level = _first_int(_dig(system, "level", "value"))
        summary = summarise(body)

    return (
        NormalizedRecord(
            kind=kind,
            slug=slug,
            name=name.strip(),
            level=float(level) if level is not None else None,
            traits=traits,
            summary=summarise(summary),
            body_md=body,
            stats=stats,
            extra={
                "foundry_type": doc_type,
                "publication": _publication(document),
            },
            visibility="members",
            source_ref={
                "format": "foundry",
                "id": document.get("_id"),
                "path": relative,
            },
            licence=licence,
        ),
        dropped_flavour,
    )


# ── CLI ───────────────────────────────────────────────────────────────────────


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog=GENERATOR,
        description="Build the Pathfinder 2e ORC starter .qbpack from the "
        "Foundry pf2e packs.",
    )
    add_common_args(parser)
    return parser.parse_args(argv)


def _warn_if_foundry_adapter_landed() -> None:
    try:
        import app.reference.adapters.foundry  # noqa: F401
    except ImportError:
        return
    report(
        "warning: app.reference.adapters.foundry exists. This script still "
        "uses its own creature mapping (see the module docstring) — reconcile "
        "the two before the next release build."
    )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    _warn_if_foundry_adapter_landed()
    workdir = Path(tempfile.mkdtemp(prefix="qb-pf2e-starter-"))
    try:
        source = resolve_source(args.source, workdir)
        if source.is_file():
            source = extract_zip(source, workdir)
        packs_dir = find_packs_dir(source)

        products: set[str] = set()
        by_pack: dict[str, int] = {pack: 0 for pack in PACKS}
        non_orc = 0
        flavour_dropped = 0
        pending: list[tuple[str, dict, str]] = []

        for pack, relative, document in iter_documents(packs_dir):
            publication = _publication(document)
            if publication.get("license") != REQUIRED_LICENSE:
                non_orc += 1
                continue
            title = str(publication.get("title") or "").strip()
            if title:
                products.add(title)
            pending.append((pack, document, relative))

        licence = orc_licence(sorted(products))

        records = []
        for pack, document, relative in pending:
            record, dropped = map_document(document, relative, licence)
            if record is None:
                continue
            if dropped:
                flavour_dropped += 1
            by_pack[pack] += 1
            records.append(record)

        records = sort_records(records)
        if args.limit is not None:
            records = records[: args.limit]

        if not records:
            report(
                f"error: no ORC-licensed records were found under {packs_dir}. "
                "Nothing to build."
            )
            return 1

        withheld = []
        if non_orc:
            withheld.append(
                {
                    "reason": (
                        'system.publication.license is not "ORC"; only ORC '
                        "material may be redistributed"
                    ),
                    "count": non_orc,
                }
            )
        if flavour_dropped:
            withheld.append(
                {
                    "reason": (
                        "reserved material: creature flavour text "
                        "(system.details.publicNotes, privateNotes) removed; "
                        "mechanics kept"
                    ),
                    "count": flavour_dropped,
                }
            )

        created_at = resolve_created_at(args.created_at)
        manifest = build_manifest(
            key=args.key or DEFAULT_KEY,
            name=args.name or DEFAULT_NAME,
            version=args.pin,
            system_key="pf2e",
            publisher=PUBLISHER,
            description=(
                "Creatures, conditions, actions and spells from the Pathfinder "
                "Second Edition remaster, taken from the Foundry VTT pf2e "
                "system under the ORC License. Creature flavour text is "
                "excluded as Reserved Material. " + provenance_line(UPSTREAM, args.pin)
            ),
            licence=licence,
            created_at=created_at,
            generator=GENERATOR,
            records=records,
            withheld=withheld,
            source={
                "upstream": UPSTREAM,
                "input": str(args.source),
                "pin": args.pin,
                "packs": list(PACKS),
            },
        )

        counts = manifest["counts"]
        summary = (
            f"{counts['records']} records "
            f"({', '.join(f'{k} {v}' for k, v in counts['by_kind'].items())}); "
            f"{non_orc} non-ORC withheld, {flavour_dropped} flavour "
            + ("block" if flavour_dropped == 1 else "blocks")
            + " dropped"
        )
        if args.dry_run:
            print(f"[dry-run] would write {args.out}: {summary}")
            print(f"[dry-run] would write {sources_path(args)}")
            return 0

        write_qbpack(args.out, manifest, records)
        write_sources_md(
            sources_path(args),
            render_sources_md(
                title="Pathfinder 2e ORC starter pack — sources",
                generator=GENERATOR,
                source=str(args.source),
                pin=args.pin,
                created_at=created_at,
                pack_key=manifest["key"],
                licence=licence,
                sections=[
                    (
                        "Packs read",
                        md_table(
                            ["pack", "records kept"],
                            [[f"`{pack}`", by_pack[pack]] for pack in PACKS],
                        ),
                    ),
                    (
                        "Products",
                        "\n".join(f"- {title}" for title in sorted(products))
                        or "_(none named in system.publication.title)_",
                    ),
                    (
                        "Records by kind",
                        md_table(
                            ["kind", "records"], sorted(counts["by_kind"].items())
                        ),
                    ),
                    (
                        "Withheld",
                        md_table(
                            ["reason", "records"],
                            [[item["reason"], item["count"]] for item in withheld],
                        )
                        if withheld
                        else "Nothing was withheld.",
                    ),
                ],
            ),
        )
        print(f"wrote {args.out}: {summary}")
        return 0
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
