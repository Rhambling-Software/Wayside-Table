#!/usr/bin/env python3
"""Build the D&D 5e SRD starter pack from Open5e data (#553).

    python scripts/content/build_5e_starter.py \
        --source ~/src/open5e-api/data --pin v2.4.0 \
        --out dist/open5e-srd.qbpack

Takes an Open5e data export (the project's `data/` layout, per-document JSON)
or saved v2 API pages — anything `Open5eAdapter` reads — and keeps **only** the
`srd-2014` and `srd-2024` documents, which are the two under CC-BY-4.0. Every
other Open5e document is third-party OGL content that Quest Board has no
business redistributing as a starter, so it is dropped and counted rather than
imported.

Running it for real is a release step (publish the `.qbpack` as a release asset
and point the starters list at the tagged URL); nothing it produces is
committed.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

# `_qbpack` puts webapp/backend on sys.path as a side effect of import, so it
# must be imported before anything under `app.`.
from _qbpack import (
    add_common_args,
    build_manifest,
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
from app.reference.adapters.base import Licence
from app.reference.adapters.open5e import (
    SRD_2014_NOTICE,
    SRD_2024_NOTICE,
    Open5eAdapter,
    document_display_name,
)

GENERATOR = "scripts/content/build_5e_starter.py"

#: The only Open5e documents whose licence permits us to ship them.
SRD_DOCUMENTS = ("srd-2014", "srd-2024")

CC_BY_URL = "https://creativecommons.org/licenses/by/4.0/legalcode"

#: The attribution when the pack contains both SRD releases. Single-document
#: builds use that document's own notice from the adapter instead.
SRD_COMBINED_NOTICE = (
    "This work includes material taken from the System Reference Document 5.1 "
    "and the System Reference Document 5.2.1 by Wizards of the Coast LLC, "
    "available at https://www.dndbeyond.com/srd, licensed under the Creative "
    "Commons Attribution 4.0 International License, available at "
    f"{CC_BY_URL}."
)

_NOTICES = {"srd-2014": SRD_2014_NOTICE, "srd-2024": SRD_2024_NOTICE}

UPSTREAM = "https://github.com/open5e/open5e-api"

DEFAULT_KEY = "open5e-srd"
DEFAULT_NAME = "D&D 5e SRD (Open5e)"
PUBLISHER = "Wizards of the Coast LLC"


def srd_notice(documents: list[str]) -> str:
    """The CC-BY attribution covering exactly the documents in the pack."""
    present = [key for key in SRD_DOCUMENTS if key in documents]
    if len(present) == 2:
        return SRD_COMBINED_NOTICE
    if len(present) == 1:
        return _NOTICES[present[0]]
    return SRD_COMBINED_NOTICE


def srd_licence(documents: list[str]) -> Licence:
    return Licence(
        id="cc-by-4.0",
        name="Creative Commons Attribution 4.0 International",
        url=CC_BY_URL,
        notice=srd_notice(documents),
        redistributable=True,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog=GENERATOR,
        description="Build the D&D 5e SRD starter .qbpack from Open5e data.",
    )
    add_common_args(parser)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    workdir = Path(tempfile.mkdtemp(prefix="qb-5e-starter-"))
    try:
        source = resolve_source(args.source, workdir)
        meta, stream = Open5eAdapter().read(source, system_hint="dnd5e")

        kept = []
        dropped = 0
        dropped_documents: dict[str, int] = {}
        by_document: dict[str, int] = {}
        for record in stream:
            document = record.extra.get("document_key")
            if document not in SRD_DOCUMENTS:
                dropped += 1
                label = document or "(no document)"
                dropped_documents[label] = dropped_documents.get(label, 0) + 1
                continue
            by_document[document] = by_document.get(document, 0) + 1
            kept.append(record)

        kept = sort_records(kept)
        if args.limit is not None:
            kept = kept[: args.limit]
            by_document = {}
            for record in kept:
                key = record.extra["document_key"]
                by_document[key] = by_document.get(key, 0) + 1

        documents = sorted(by_document)
        # Drained above, so the adapter has finished with this list.
        adapter_warnings = list(meta.extra.get("warnings") or [])
        for message in adapter_warnings:
            report(f"warning: {message}")

        if not kept:
            report(
                "error: no srd-2014 or srd-2024 records were found in "
                f"{args.source}. Nothing to build."
            )
            return 1

        licence = srd_licence(documents)
        withheld = []
        if dropped:
            withheld.append(
                {
                    "reason": (
                        "document is not an SRD release; only srd-2014 and "
                        "srd-2024 are CC-BY-4.0"
                    ),
                    "count": dropped,
                    "documents": dict(sorted(dropped_documents.items())),
                }
            )

        created_at = resolve_created_at(args.created_at)
        manifest = build_manifest(
            key=args.key or DEFAULT_KEY,
            name=args.name or DEFAULT_NAME,
            version=args.pin,
            system_key="dnd5e",
            publisher=PUBLISHER,
            description=(
                "Creatures, spells, conditions and rules from the D&D 5e "
                "System Reference Document, via Open5e. Redistributed under "
                "CC-BY-4.0. " + provenance_line(UPSTREAM, args.pin)
            ),
            licence=licence,
            created_at=created_at,
            generator=GENERATOR,
            records=kept,
            withheld=withheld,
            warnings=adapter_warnings,
            source={
                "upstream": UPSTREAM,
                "input": str(args.source),
                "pin": args.pin,
                "documents": documents,
            },
        )

        counts = manifest["counts"]
        summary = (
            f"{counts['records']} records "
            f"({', '.join(f'{k} {v}' for k, v in counts['by_kind'].items())}) "
            f"from {', '.join(documents)}; {dropped} withheld"
        )
        if args.dry_run:
            print(f"[dry-run] would write {args.out}: {summary}")
            print(f"[dry-run] would write {sources_path(args)}")
            return 0

        write_qbpack(args.out, manifest, kept)
        write_sources_md(
            sources_path(args),
            render_sources_md(
                title="D&D 5e SRD starter pack — sources",
                generator=GENERATOR,
                source=str(args.source),
                pin=args.pin,
                created_at=created_at,
                pack_key=manifest["key"],
                licence=licence,
                sections=[
                    (
                        "Documents",
                        md_table(
                            ["document", "name", "licence", "records"],
                            [
                                [
                                    f"`{doc}`",
                                    document_display_name(doc),
                                    "cc-by-4.0",
                                    by_document[doc],
                                ]
                                for doc in documents
                            ],
                        ),
                    ),
                    (
                        "Records by kind",
                        md_table(
                            ["kind", "records"],
                            sorted(counts["by_kind"].items()),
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
                        # The adapter reads the whole export, so these are
                        # about the *source*, including documents this build
                        # then dropped. The pack's own licence is declared
                        # above and is not one of them.
                        "Adapter notes (about the source, before filtering)",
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
