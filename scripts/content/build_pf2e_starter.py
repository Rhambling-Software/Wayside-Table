#!/usr/bin/env python3
"""Build the Pathfinder 2e starter pack from the Foundry pf2e packs (#553).

    python scripts/content/build_pf2e_starter.py \
        --source ~/src/foundryvtt-pf2e --pin v7.4.1 \
        --out dist/pf2e-orc.qbpack

Reads only the packs listed in :data:`PACKS`, keeps only records whose
publication licence is `"ORC"`, and **drops creature flavour text**
(`system.details.publicNotes` and `privateNotes`) before mapping. That last
rule is not cosmetic: the ORC License covers mechanics but excludes Reserved
Material — proper nouns, deities, nations, plots — and on a Pathfinder stat
block that material lives almost entirely in the flavour paragraphs. Mechanics
in, prose about Golarion out.

**Character content (D203, lane 11).** The character packs in
:data:`CHARACTER_PACKS` — classes, ancestries, heritages, backgrounds, feats,
equipment — are read too, but only the records from the Player Core books
(:data:`CHARACTER_PRODUCTS`). Their setting prose is stripped the same way:
an ancestry's, heritage's, background's or class's description is about the
setting by nature, so it is dropped whole; any other record's description is
dropped when it names a term in :data:`RESERVED_TERMS`. What is left is the
mechanics, which the Foundry adapter maps into each record's structured
``fields`` (contract §3.3) — the part the sheet definitions read.

**The mapping is not this script's.** Foundry document → `NormalizedRecord` is
`app.reference.adapters.foundry`, the same reader an admin's own Foundry export
goes through; a starter pack that mapped its own way would drift from what the
app does with the same file. What this script owns is the release policy: which
packs, which licence, what counts as Reserved Material, and the ORC Notice and
attribution the pack has to carry.

Because the flavour rule has to apply *before* the adapter sees a document —
the adapter reads `details.publicNotes` as a creature's description, and keeps
the whole `system` block in `extra` — the filtering is done by staging cleaned
copies of the kept documents in a temporary tree and pointing the adapter at
that. The staging tree mirrors `packs/<pack>/<file>.json` so each record's
`source_ref["path"]` still names where it came from upstream.

Running it for real is a release step; nothing it produces is committed.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Iterator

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
from app.reference.adapters.base import Licence, NormalizedRecord
from app.reference.adapters.foundry import FoundryAdapter
from app.reference.adapters.foundry_maps import pf2e as pf2e_map

GENERATOR = "scripts/content/build_pf2e_starter.py"

UPSTREAM = "https://github.com/foundryvtt/pf2e"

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
    # D203: character content, filtered to CHARACTER_PRODUCTS below.
    "classes",
    "ancestries",
    "heritages",
    "backgrounds",
    "feats",
    "equipment",
)

#: The packs whose records are character options. From these only the Player
#: Core books are kept: the packs hold every book Paizo has published, and a
#: starter is the core, not the catalogue.
CHARACTER_PACKS = frozenset(
    {"classes", "ancestries", "heritages", "backgrounds", "feats", "equipment"}
)

#: The publication titles a character record must carry to be kept.
CHARACTER_PRODUCTS = frozenset({"Pathfinder Player Core", "Pathfinder Player Core 2"})

#: Document types whose description is about the setting by nature (a
#: people's history, a class's place in the world). Dropped whole; the
#: mechanics are in ``system`` and reach the record's ``fields``.
SETTING_PROSE_TYPES = frozenset({"ancestry", "heritage", "background", "class"})

#: Reserved Material a remaining description may not name. Not exhaustive —
#: the Player Core is written to keep these out — but the ones most likely to
#: slip into a feat or an item: the world, its gods, its places.
RESERVED_TERMS = (
    "Golarion",
    "Absalom",
    "Inner Sea",
    "Avistan",
    "Garund",
    "Tian Xia",
    "Varisia",
    "Cheliax",
    "Taldor",
    "Andoran",
    "Osirion",
    "Qadira",
    "Katapesh",
    "Ustalav",
    "Irrisen",
    "Numeria",
    "Mwangi",
    "Starstone",
    "Aroden",
    "Iomedae",
    "Sarenrae",
    "Desna",
    "Pharasma",
    "Gorum",
    "Abadar",
    "Cayden Cailean",
    "Erastil",
    "Gozreh",
    "Irori",
    "Nethys",
    "Norgorber",
    "Rovagug",
    "Shelyn",
    "Torag",
    "Calistria",
    "Lamashtu",
    "Asmodeus",
    "Urgathoa",
    "Zon-Kuthon",
    "Pathfinder Society",
    "Lost Omens",
)

REQUIRED_LICENSE = "ORC"

#: The ORC Notice, reproduced verbatim as the licence requires.
ORC_NOTICE = (
    "This product is licensed under the ORC License located at the Library of "
    "Congress at TX 9-307-067 and available online at various locations."
)

ORC_URL = "https://paizo.com/orclicense"

DEFAULT_KEY = "pf2e-orc"
DEFAULT_NAME = "Pathfinder 2e core reference (ORC)"
PUBLISHER = "Paizo Inc."

#: The flavour fields dropped from every actor before the adapter sees it.
#: `privateNotes` is not read by the adapter either, but it *is* kept in
#: `extra["system"]`, so removing it here is what actually keeps it out of the
#: pack.
FLAVOUR_FIELDS = ("publicNotes", "privateNotes")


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
    """The pack's licence, and every record's.

    The adapter gives each record a licence built from its own publication
    block, whose "notice" is the product title — right for an admin importing
    their own export, wrong for a pack we publish, which has to carry the ORC
    Notice and the attribution. So the records are re-stamped with this one.
    """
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
    # The repository keeps its compendia at `packs/pf2e/<pack>` now; older
    # checkouts have `packs/<pack>`.
    children = [child for child in sorted(root.iterdir()) if child.is_dir()]
    candidates = [root, root / "packs", root / "packs" / "pf2e"]
    candidates += children
    candidates += [child / "packs" for child in children]
    candidates += [child / "packs" / "pf2e" for child in children]
    for candidate in candidates:
        if candidate.is_dir() and any((candidate / pack).is_dir() for pack in PACKS):
            return candidate
    raise SystemExit(
        f"error: none of the expected packs ({', '.join(PACKS)}) were found "
        f"under {root}. Point --source at a foundryvtt/pf2e checkout, its "
        "packs/ directory, or a zip of either."
    )


def iter_pack_files(packs_dir: Path) -> Iterator[tuple[str, str, list[dict]]]:
    """Yield ``(pack, relative path, documents)`` for every JSON file we read.

    Per *file*, not per document, because the staging tree writes one file back
    for one file read — a pack directory that holds arrays would otherwise have
    several documents competing for one path.
    """
    for pack in PACKS:
        pack_dir = packs_dir / pack
        if not pack_dir.is_dir():
            report(f"warning: pack {pack} is missing from {packs_dir}")
            continue
        for path in sorted(pack_dir.rglob("*.json")):
            # `_folders.json` is the compendium's folder tree, not documents.
            if not path.is_file() or path.name.startswith("_"):
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8-sig"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise SystemExit(f"error: {path} is not valid JSON: {exc}") from exc
            documents = payload if isinstance(payload, list) else [payload]
            relative = f"packs/{pack}/{path.relative_to(pack_dir).as_posix()}"
            yield pack, relative, [d for d in documents if isinstance(d, dict)]


def is_orc(document: dict) -> tuple[bool, str | None]:
    """Is this record ORC-licensed, and which product is it from?

    The publication block is read with the adapter's own
    :func:`foundry_maps.pf2e.licence_block`, which knows all four places the
    pf2e system has kept it (items at ``system.publication``, actors at
    ``system.details.publication``, and the pre-remaster ``source`` name for
    both). Reading only one of them silently drops every creature.
    """
    block = pf2e_map.licence_block(document) or {}
    declared = str(block.get("license") or block.get("licence") or "").strip()
    title = str(block.get("title") or block.get("book") or "").strip() or None
    return declared.upper() == REQUIRED_LICENSE, title


def is_character_product(pack: str, title: str | None) -> bool:
    """Keep a record from a character pack only when it is Player Core's."""
    return pack not in CHARACTER_PACKS or (title or "") in CHARACTER_PRODUCTS


def names_reserved_material(text: str) -> str | None:
    """The first :data:`RESERVED_TERMS` term *text* names, or None."""
    lowered = (text or "").lower()
    for term in RESERVED_TERMS:
        if term.lower() in lowered:
            return term
    return None


def strip_setting_prose(document: dict) -> bool:
    """Remove a character record's setting prose in place. True when it did.

    An ancestry's, heritage's, background's or class's description goes
    whole; any other's goes when it names reserved material. The mechanics
    stay in ``system`` either way.
    """
    system = document.get("system")
    if not isinstance(system, dict):
        return False
    description = system.get("description")
    text = description.get("value") if isinstance(description, dict) else None
    if not isinstance(text, str) or not text.strip():
        return False
    kind = str(document.get("type") or "").lower()
    if kind in SETTING_PROSE_TYPES or names_reserved_material(text):
        description["value"] = ""
        return True
    return False


def strip_flavour(document: dict) -> bool:
    """Remove an actor's flavour prose in place. True when there was any."""
    details = (document.get("system") or {}).get("details")
    if not isinstance(details, dict):
        return False
    found = False
    for field in FLAVOUR_FIELDS:
        if str(details.get(field) or "").strip():
            found = True
        details.pop(field, None)
    return found


class Staged:
    """What the staging pass learned, alongside the tree it wrote."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.by_pack: dict[str, int] = {pack: 0 for pack in PACKS}
        self.products: set[str] = set()
        self.non_orc = 0
        self.not_core = 0
        self.flavour_dropped = 0
        self.prose_dropped = 0
        self.files = 0


def stage_orc_documents(packs_dir: Path, staging: Path) -> Staged:
    """Write ORC-only, flavour-free copies of the packs into *staging*."""
    staged = Staged(staging)
    for pack, relative, documents in iter_pack_files(packs_dir):
        kept: list[dict] = []
        for document in documents:
            orc, title = is_orc(document)
            if not orc:
                staged.non_orc += 1
                continue
            if not is_character_product(pack, title):
                staged.not_core += 1
                continue
            if title:
                staged.products.add(title)
            if strip_flavour(document):
                staged.flavour_dropped += 1
            if pack in CHARACTER_PACKS and strip_setting_prose(document):
                staged.prose_dropped += 1
            kept.append(document)
        if not kept:
            continue
        target = staging / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(kept[0] if len(kept) == 1 else kept, ensure_ascii=False),
            encoding="utf-8",
            newline="\n",
        )
        staged.by_pack[pack] += len(kept)
        staged.files += 1
    return staged


# ── Post-processing the adapter's records ─────────────────────────────────────


def headline(record: NormalizedRecord) -> str:
    """A one-line summary for a creature whose description we removed.

    The adapter summarises from the opening paragraph of the description, which
    for a Pathfinder actor is exactly the flavour paragraph this script deletes
    — so without this a creature's summary would be `## Statistics`, the first
    heading of the rendered stat block. Still true after the adapter grew its
    Statistics and Defences sections: the first paragraph is a heading either
    way. The gap is caused by our rule, not by the adapter, so it is filled
    here.
    """
    level = "" if record.level is None else f"Level {int(record.level)} "
    traits = ", ".join(record.traits[:4])
    text = f"{level}{record.kind}"
    return f"{text} ({traits})" if traits else text


def character_headline(record: NormalizedRecord) -> str | None:
    """A one-line summary from a character record's fields, for the records
    whose description the setting-prose rule removed."""
    fields = record.fields or {}
    if record.kind == "class":
        parts = []
        if fields.get("hp") is not None:
            parts.append(f"{fields['hp']} HP per level")
        key = "/".join(a.capitalize() for a in fields.get("key_attribute") or [])
        if key:
            parts.append(f"key attribute {key}")
        return "Class: " + ", ".join(parts) if parts else "Class"
    if record.kind == "ancestry":
        parts = [
            f"{fields['hp']} HP" if fields.get("hp") is not None else None,
            fields.get("size"),
            f"Speed {fields['speed']} feet" if fields.get("speed") else None,
        ]
        listed = ", ".join(p for p in parts if p)
        return f"Ancestry: {listed}" if listed else "Ancestry"
    if record.kind == "heritage":
        ancestry = fields.get("ancestry")
        return f"Heritage ({ancestry})" if ancestry else "Versatile heritage"
    if record.kind == "background":
        skills = [s.capitalize() for s in fields.get("skills") or []]
        trained = ", ".join(skills + list(fields.get("lore") or []))
        return f"Background: trained in {trained}" if trained else "Background"
    return None


def finalise(records: list[NormalizedRecord], licence: Licence) -> None:
    """Re-stamp the licence and repair summaries, in place."""
    for record in records:
        record.licence = licence
        summary = (record.summary or "").strip()
        if record.kind == "creature" and (not summary or summary.startswith("#")):
            record.summary = headline(record)
        elif not summary:
            record.summary = character_headline(record) or headline(record)


# ── CLI ───────────────────────────────────────────────────────────────────────


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog=GENERATOR,
        description="Build the Pathfinder 2e ORC starter .qbpack from the "
        "Foundry pf2e packs.",
    )
    add_common_args(parser)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    workdir = Path(tempfile.mkdtemp(prefix="qb-pf2e-starter-"))
    try:
        source = resolve_source(args.source, workdir)
        if source.is_file():
            source = extract_zip(source, workdir)
        packs_dir = find_packs_dir(source)

        staging = workdir / "orc-only"
        staging.mkdir(parents=True, exist_ok=True)
        staged = stage_orc_documents(packs_dir, staging)

        if not staged.files:
            report(
                f"error: no ORC-licensed records were found under {packs_dir}. "
                "Nothing to build."
            )
            return 1

        licence = orc_licence(sorted(staged.products))
        meta, stream = FoundryAdapter().read(staging, system_hint="pf2e")
        records = sort_records(stream)
        finalise(records, licence)
        if args.limit is not None:
            records = records[: args.limit]

        # Drained above, so the adapter has finished appending to this list.
        adapter_warnings = list(meta.extra.get("warnings") or [])
        for message in adapter_warnings:
            report(f"warning: {message}")

        withheld = []
        if staged.non_orc:
            withheld.append(
                {
                    "reason": (
                        'the publication licence is not "ORC"; only ORC '
                        "material may be redistributed"
                    ),
                    "count": staged.non_orc,
                }
            )
        if staged.not_core:
            withheld.append(
                {
                    "reason": (
                        "character content from a book other than the Player "
                        "Core; the starter carries the core only (D203)"
                    ),
                    "count": staged.not_core,
                }
            )
        if staged.prose_dropped:
            withheld.append(
                {
                    "reason": (
                        "reserved material: setting prose removed from "
                        "character content (ancestries, heritages, "
                        "backgrounds and classes always, other records when "
                        "they name the setting); mechanics kept"
                    ),
                    "count": staged.prose_dropped,
                }
            )
        if staged.flavour_dropped:
            withheld.append(
                {
                    "reason": (
                        "reserved material: creature flavour text "
                        "(system.details.publicNotes, privateNotes) removed; "
                        "mechanics kept"
                    ),
                    "count": staged.flavour_dropped,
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
                "Second Edition remaster, and the Player Core's classes, "
                "ancestries, heritages, backgrounds, feats and equipment, "
                "taken from the Foundry VTT pf2e system under the ORC License. "
                "Creature flavour text and setting prose are excluded as "
                "Reserved Material. " + provenance_line(UPSTREAM, args.pin)
            ),
            licence=licence,
            created_at=created_at,
            generator=GENERATOR,
            records=records,
            withheld=withheld,
            warnings=adapter_warnings,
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
            f"{staged.non_orc} non-ORC withheld, {staged.not_core} outside the "
            f"Player Core, {staged.flavour_dropped} flavour "
            + ("block" if staged.flavour_dropped == 1 else "blocks")
            + f" and {staged.prose_dropped} setting prose dropped"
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
                            [[f"`{pack}`", staged.by_pack[pack]] for pack in PACKS],
                        ),
                    ),
                    (
                        "Products",
                        "\n".join(f"- {title}" for title in sorted(staged.products))
                        or "_(none named in the publication block)_",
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
                    (
                        "Adapter warnings",
                        "\n".join(f"- {message}" for message in adapter_warnings)
                        or "None.",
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
