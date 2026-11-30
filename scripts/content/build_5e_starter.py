#!/usr/bin/env python3
"""Build a D&D 5e SRD starter pack from Open5e data (#553, D203, D371).

    python scripts/content/build_5e_starter.py \
        --source ~/saved/open5e-v2 --pin 2026-09-30 \
        --out dist/open5e-srd.qbpack

    python scripts/content/build_5e_starter.py --edition 2014 \
        --source ~/saved/open5e-v2 --pin 2026-09-30 \
        --out dist/open5e-srd-2014.qbpack

    python scripts/content/build_5e_starter.py \
        --source https://api.open5e.com/v2/ --pin 2026-09-30 \
        --out dist/open5e-srd.qbpack

Takes saved Open5e v2 API pages — a directory, a zip, or one file; anything
`Open5eAdapter` reads — or the API itself (a ``https://…/v2/`` base URL, which
is crawled for the resources in :data:`RESOURCES`), and keeps **only one**
SRD document: by default the SRD 5.2.1, ``srd-2024`` (the 2024 rules), or with
``--edition 2014`` the SRD 5.1, ``srd-2014`` (the 2014 rules). Both are
released under CC-BY-4.0. A GM chooses per campaign which rules the game uses
(D371), so each edition is its own starter and neither is ever mixed with the
other. Every other Open5e document (the other edition, or third-party OGL
content) is dropped and counted rather than imported.

Two things the API does that the pack should not inherit, handled on the raw
records before the adapter sees them (:func:`srd_2024_view`):

* **Conditions** live under Open5e's own ``core`` document with one
  description per ruleset. The chosen SRD's description becomes a record of
  that document; a condition with none is dropped.
* **Keys carry the document** (``srd-2024_longsword``). With one document in
  the pack that prefix says nothing, so the record slugs lose it
  (:func:`strip_document_prefix`) and read ``longsword`` — the slug a sheet row
  resolves by.

The mapping itself is the adapter's (``app/reference/adapters/open5e.py``),
including the structured ``fields`` the sheet definitions read.

Running it for real is a release step (publish the `.qbpack` as a release asset
and point the starters list at the tagged URL); nothing it produces is
committed. See docs/OPERATIONS.md, "Building the starter packs".
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterable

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
from app.reference.adapters.base import Licence, NormalizedRecord
from app.reference.adapters.open5e import (
    SRD_2014_NOTICE,
    SRD_2024_NOTICE,
    Open5eAdapter,
    _document_key,
    _load_json,
    _records_from_payload,
    document_display_name,
)

GENERATOR = "scripts/content/build_5e_starter.py"

#: The 2024 starter's Open5e document (D203: SRD 5.2.1 only, never mixed).
SRD_DOCUMENT = "srd-2024"
SRD_DOCUMENTS = (SRD_DOCUMENT,)

#: Each edition's starter (D371): its one document, key, name, notice and the
#: SRD's own name. The 2024 key and file name are the ones every release has
#: shipped, so they are kept.
EDITIONS: dict[str, dict[str, str]] = {
    "2024": {
        "document": "srd-2024",
        "key": "open5e-srd",
        "name": "D&D 5e SRD 5.2.1 (2024)",
        "srd": "System Reference Document 5.2.1",
        "short": "SRD 5.2.1",
        "notice": SRD_2024_NOTICE,
    },
    "2014": {
        "document": "srd-2014",
        "key": "open5e-srd-2014",
        "name": "D&D 5e SRD 5.1 (2014)",
        "srd": "System Reference Document 5.1",
        "short": "SRD 5.1",
        "notice": SRD_2014_NOTICE,
    },
}

CC_BY_URL = "https://creativecommons.org/licenses/by/4.0/legalcode"

UPSTREAM = "https://github.com/open5e/open5e-api"

#: The v2 API resources crawled when ``--source`` is the API. Items carry
#: their weapon and armour inline, so ``weapons`` and ``armor`` are not
#: fetched separately (they would duplicate every weapon and armour).
RESOURCES = (
    "creatures",
    "spells",
    "conditions",
    "rules",
    "items",
    "classes",
    "species",
    "backgrounds",
    "feats",
)

DEFAULT_KEY = EDITIONS["2024"]["key"]
DEFAULT_NAME = EDITIONS["2024"]["name"]
PUBLISHER = "Wizards of the Coast LLC"


def srd_licence(edition: str = "2024") -> Licence:
    return Licence(
        id="cc-by-4.0",
        name="Creative Commons Attribution 4.0 International",
        url=CC_BY_URL,
        notice=EDITIONS[edition]["notice"],
        redistributable=True,
    )


# ── The raw-record rules (pure) ───────────────────────────────────────────────


def srd_view(record: dict, document: str = SRD_DOCUMENT) -> dict | None:
    """The record as *document* has it, or None when it is not that SRD's.

    A record of *document* is kept as it is. A condition filed under Open5e's
    ``core`` document with a description for *document* becomes a record of
    that document with that description. Anything else is None.
    """
    if _document_key(record) == document:
        return record
    descriptions = record.get("descriptions")
    if not isinstance(descriptions, list):
        return None
    for item in descriptions:
        if not isinstance(item, dict) or item.get("document") != document:
            continue
        text = item.get("desc")
        if not isinstance(text, str) or not text.strip():
            continue
        key = str(record.get("key") or record.get("name") or "").strip()
        return {
            "key": f"{document}_{key}",
            "name": record.get("name"),
            "desc": text,
            "document__key": document,
        }
    return None


def srd_2024_view(record: dict) -> dict | None:
    """The record as the SRD 5.2.1 has it (:func:`srd_view` for ``srd-2024``)."""
    return srd_view(record, SRD_DOCUMENT)


def strip_document_prefix(
    record: NormalizedRecord, document: str = SRD_DOCUMENT
) -> NormalizedRecord:
    """``srd-2024-longsword`` → ``longsword``, in place."""
    prefix = f"{document}-"
    if record.slug.startswith(prefix) and len(record.slug) > len(prefix):
        record.slug = record.slug[len(prefix) :]
    return record


def select_srd(
    records: Iterable[dict], document: str = SRD_DOCUMENT
) -> tuple[list[dict], dict[str, int]]:
    """``(kept raw records, dropped count by document)``."""
    kept: list[dict] = []
    dropped: dict[str, int] = {}
    for record in records:
        view = srd_view(record, document)
        if view is None:
            label = _document_key(record) or "(no document)"
            dropped[label] = dropped.get(label, 0) + 1
            continue
        kept.append(view)
    return kept, dropped


# ── Reading ───────────────────────────────────────────────────────────────────


def is_api_base(source: str) -> bool:
    """Is ``--source`` the Open5e API itself rather than a file to download?"""
    lowered = source.lower().rstrip("/")
    return lowered.startswith(("http://", "https://")) and lowered.endswith("/v2")


def fetch_api(  # pragma: no cover - network
    base: str, workdir: Path, document: str = SRD_DOCUMENT
) -> Path:
    """Save every page of :data:`RESOURCES` for *document* under *workdir*.

    Conditions are fetched unfiltered: the API files them under its own
    ``core`` document (see :func:`srd_view`).
    """
    import httpx

    target = workdir / "open5e-api"
    target.mkdir(parents=True, exist_ok=True)
    root = base.rstrip("/")
    with httpx.Client(timeout=60.0, follow_redirects=True) as client:
        for resource in RESOURCES:
            params: dict[str, Any] = {"format": "json", "limit": 200}
            if resource != "conditions":
                params["document__key"] = document
            url: str | None = f"{root}/{resource}/"
            page = 0
            while url:
                response = client.get(url, params=params if page == 0 else None)
                response.raise_for_status()
                payload = response.json()
                page += 1
                (target / f"{resource}-{page:03d}.json").write_text(
                    json.dumps(payload, ensure_ascii=False), encoding="utf-8"
                )
                url = payload.get("next") if isinstance(payload, dict) else None
    return target


def stage_srd(
    source: Path, staging: Path, document: str = SRD_DOCUMENT
) -> dict[str, int]:
    """Write *document*'s view of every record under *source* to *staging*.

    Returns the dropped counts by document.
    """
    adapter = Open5eAdapter()
    raw: list[dict] = []
    for where, blob in adapter._read_sources(source):
        if blob.strip():
            raw.extend(_records_from_payload(_load_json(blob, where)))
    kept, dropped = select_srd(raw, document)
    staging.mkdir(parents=True, exist_ok=True)
    (staging / f"{document}.json").write_text(
        json.dumps(kept, ensure_ascii=False), encoding="utf-8", newline="\n"
    )
    return dropped


# ── CLI ───────────────────────────────────────────────────────────────────────


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog=GENERATOR,
        description="Build a D&D 5e SRD starter .qbpack from Open5e data.",
    )
    add_common_args(parser)
    parser.add_argument(
        "--edition",
        choices=sorted(EDITIONS),
        default="2024",
        help="Which rules: 2024 (SRD 5.2.1, the default) or 2014 (SRD 5.1).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    edition = EDITIONS[args.edition]
    document = edition["document"]
    workdir = Path(tempfile.mkdtemp(prefix="qb-5e-starter-"))
    try:
        if is_api_base(args.source):
            source = fetch_api(args.source, workdir, document)
        else:
            source = resolve_source(args.source, workdir)
        staging = workdir / "srd-only"
        dropped_documents = stage_srd(source, staging, document)
        dropped = sum(dropped_documents.values())

        meta, stream = Open5eAdapter().read(staging, system_hint="dnd5e")
        kept = sort_records(
            strip_document_prefix(record, document) for record in stream
        )
        if args.limit is not None:
            kept = kept[: args.limit]

        # Drained above, so the adapter has finished with this list.
        adapter_warnings = list(meta.extra.get("warnings") or [])
        for message in adapter_warnings:
            report(f"warning: {message}")

        if not kept:
            report(
                f"error: no {document} records were found in "
                f"{args.source}. Nothing to build."
            )
            return 1

        licence = srd_licence(args.edition)
        withheld = []
        if dropped:
            withheld.append(
                {
                    "reason": (
                        f"document is not the {edition['short']}; only "
                        f"{document} is shipped (CC-BY-4.0, D203, D371)"
                    ),
                    "count": dropped,
                    "documents": dict(sorted(dropped_documents.items())),
                }
            )

        created_at = resolve_created_at(args.created_at)
        manifest = build_manifest(
            key=args.key or edition["key"],
            name=args.name or edition["name"],
            version=args.pin,
            system_key="dnd5e",
            publisher=PUBLISHER,
            description=(
                "Creatures, spells, conditions and rules, and the classes, "
                "species, backgrounds, feats and equipment, from the D&D 5e "
                f"{edition['srd']}, via Open5e. Redistributed "
                "under CC-BY-4.0. " + provenance_line(UPSTREAM, args.pin)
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
                "documents": [document],
            },
        )

        counts = manifest["counts"]
        summary = (
            f"{counts['records']} records "
            f"({', '.join(f'{k} {v}' for k, v in counts['by_kind'].items())}) "
            f"from {document}; {dropped} withheld"
        )
        if args.dry_run:
            print(f"[dry-run] would write {args.out}: {summary}")
            print(f"[dry-run] would write {sources_path(args)}")
            return 0

        write_qbpack(args.out, manifest, kept)
        write_sources_md(
            sources_path(args),
            render_sources_md(
                title=f"D&D 5e {edition['short']} starter pack — sources",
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
                                    f"`{document}`",
                                    document_display_name(document),
                                    "cc-by-4.0",
                                    counts["records"],
                                ]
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
                        "Adapter notes",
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
