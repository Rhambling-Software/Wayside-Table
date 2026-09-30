#!/usr/bin/env python3
"""Build the D&D 5e SRD 5.2.1 starter pack from Open5e data (#553, D203).

    python scripts/content/build_5e_starter.py \
        --source ~/saved/open5e-v2 --pin 2026-09-30 \
        --out dist/open5e-srd.qbpack

    python scripts/content/build_5e_starter.py \
        --source https://api.open5e.com/v2/ --pin 2026-09-30 \
        --out dist/open5e-srd.qbpack

Takes saved Open5e v2 API pages — a directory, a zip, or one file; anything
`Open5eAdapter` reads — or the API itself (a ``https://…/v2/`` base URL, which
is crawled for the resources in :data:`RESOURCES`), and keeps **only** the
SRD 5.2.1 document, ``srd-2024``: the one release under CC-BY-4.0 that the 5e
sheet definition is written against (D203 dropped the SRD 5.1). Every other
Open5e document is either the older SRD or third-party OGL content, so it is
dropped and counted rather than imported.

Two things the API does that the pack should not inherit, handled on the raw
records before the adapter sees them (:func:`srd_2024_view`):

* **Conditions** live under Open5e's own ``core`` document with one
  description per ruleset. The SRD 5.2.1's description becomes a
  ``srd-2024`` record; a condition with none is dropped.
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
    SRD_2024_NOTICE,
    Open5eAdapter,
    _document_key,
    _load_json,
    _records_from_payload,
    document_display_name,
)

GENERATOR = "scripts/content/build_5e_starter.py"

#: The only Open5e document this starter ships (D203: SRD 5.2.1 only).
SRD_DOCUMENT = "srd-2024"
SRD_DOCUMENTS = (SRD_DOCUMENT,)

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

DEFAULT_KEY = "open5e-srd"
DEFAULT_NAME = "D&D 5e SRD 5.2.1 (Open5e)"
PUBLISHER = "Wizards of the Coast LLC"


def srd_licence() -> Licence:
    return Licence(
        id="cc-by-4.0",
        name="Creative Commons Attribution 4.0 International",
        url=CC_BY_URL,
        notice=SRD_2024_NOTICE,
        redistributable=True,
    )


# ── The raw-record rules (pure) ───────────────────────────────────────────────


def srd_2024_view(record: dict) -> dict | None:
    """The record as the SRD 5.2.1 has it, or None when it is not the SRD's.

    A record of the ``srd-2024`` document is kept as it is. A condition filed
    under Open5e's ``core`` document with a ``srd-2024`` description becomes a
    record of that document with that description. Anything else is None.
    """
    if _document_key(record) == SRD_DOCUMENT:
        return record
    descriptions = record.get("descriptions")
    if not isinstance(descriptions, list):
        return None
    for item in descriptions:
        if not isinstance(item, dict) or item.get("document") != SRD_DOCUMENT:
            continue
        text = item.get("desc")
        if not isinstance(text, str) or not text.strip():
            continue
        key = str(record.get("key") or record.get("name") or "").strip()
        return {
            "key": f"{SRD_DOCUMENT}_{key}",
            "name": record.get("name"),
            "desc": text,
            "document__key": SRD_DOCUMENT,
        }
    return None


def strip_document_prefix(record: NormalizedRecord) -> NormalizedRecord:
    """``srd-2024-longsword`` → ``longsword``, in place."""
    prefix = f"{SRD_DOCUMENT}-"
    if record.slug.startswith(prefix) and len(record.slug) > len(prefix):
        record.slug = record.slug[len(prefix) :]
    return record


def select_srd(
    records: Iterable[dict],
) -> tuple[list[dict], dict[str, int]]:
    """``(kept raw records, dropped count by document)``."""
    kept: list[dict] = []
    dropped: dict[str, int] = {}
    for record in records:
        view = srd_2024_view(record)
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


def fetch_api(base: str, workdir: Path) -> Path:  # pragma: no cover - network
    """Save every page of :data:`RESOURCES` for ``srd-2024`` under *workdir*.

    Conditions are fetched unfiltered: the API files them under its own
    ``core`` document (see :func:`srd_2024_view`).
    """
    import httpx

    target = workdir / "open5e-api"
    target.mkdir(parents=True, exist_ok=True)
    root = base.rstrip("/")
    with httpx.Client(timeout=60.0, follow_redirects=True) as client:
        for resource in RESOURCES:
            params: dict[str, Any] = {"format": "json", "limit": 200}
            if resource != "conditions":
                params["document__key"] = SRD_DOCUMENT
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


def stage_srd(source: Path, staging: Path) -> dict[str, int]:
    """Write the SRD 5.2.1 view of every record under *source* to *staging*.

    Returns the dropped counts by document.
    """
    adapter = Open5eAdapter()
    raw: list[dict] = []
    for where, blob in adapter._read_sources(source):
        if blob.strip():
            raw.extend(_records_from_payload(_load_json(blob, where)))
    kept, dropped = select_srd(raw)
    staging.mkdir(parents=True, exist_ok=True)
    (staging / "srd-2024.json").write_text(
        json.dumps(kept, ensure_ascii=False), encoding="utf-8", newline="\n"
    )
    return dropped


# ── CLI ───────────────────────────────────────────────────────────────────────


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog=GENERATOR,
        description="Build the D&D 5e SRD 5.2.1 starter .qbpack from Open5e data.",
    )
    add_common_args(parser)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    workdir = Path(tempfile.mkdtemp(prefix="qb-5e-starter-"))
    try:
        if is_api_base(args.source):
            source = fetch_api(args.source, workdir)
        else:
            source = resolve_source(args.source, workdir)
        staging = workdir / "srd-only"
        dropped_documents = stage_srd(source, staging)
        dropped = sum(dropped_documents.values())

        meta, stream = Open5eAdapter().read(staging, system_hint="dnd5e")
        kept = sort_records(strip_document_prefix(record) for record in stream)
        if args.limit is not None:
            kept = kept[: args.limit]

        # Drained above, so the adapter has finished with this list.
        adapter_warnings = list(meta.extra.get("warnings") or [])
        for message in adapter_warnings:
            report(f"warning: {message}")

        if not kept:
            report(
                f"error: no {SRD_DOCUMENT} records were found in "
                f"{args.source}. Nothing to build."
            )
            return 1

        licence = srd_licence()
        withheld = []
        if dropped:
            withheld.append(
                {
                    "reason": (
                        "document is not the SRD 5.2.1; only srd-2024 is "
                        "shipped (CC-BY-4.0, D203)"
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
                "Creatures, spells, conditions and rules, and the classes, "
                "species, backgrounds, feats and equipment, from the D&D 5e "
                "System Reference Document 5.2.1, via Open5e. Redistributed "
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
                "documents": list(SRD_DOCUMENTS),
            },
        )

        counts = manifest["counts"]
        summary = (
            f"{counts['records']} records "
            f"({', '.join(f'{k} {v}' for k, v in counts['by_kind'].items())}) "
            f"from {SRD_DOCUMENT}; {dropped} withheld"
        )
        if args.dry_run:
            print(f"[dry-run] would write {args.out}: {summary}")
            print(f"[dry-run] would write {sources_path(args)}")
            return 0

        write_qbpack(args.out, manifest, kept)
        write_sources_md(
            sources_path(args),
            render_sources_md(
                title="D&D 5e SRD 5.2.1 starter pack — sources",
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
                                    f"`{SRD_DOCUMENT}`",
                                    document_display_name(SRD_DOCUMENT),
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
