"""Rebuild stat-block projections (lane 11 PR 7, #737; D205).

Usage (from the project root)::

    docker compose exec backend python -m app.sheets.rebuild_projections
    docker compose exec backend python -m app.sheets.rebuild_projections --campaign <id>
    docker compose exec backend python -m app.sheets.rebuild_projections --dry-run

Converts every creature page still holding an old stat envelope and no sheet
(one that arrived after the upgrade, from a campaign import), then rebuilds
every page's ``stats`` that isn't its sheet's projection — the converted
blocks the upgrade left holding their old envelope, until first read.
All of it is loaded and written in one transaction. Idempotent: a second run
finds nothing. The worker runs the same pass once at
start-up (``app.tasks.sheet_tasks``).

This is the one module under ``app/sheets`` that touches the database, and it
only imports it inside :func:`run`: the sheet language stays importable
without one.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
import uuid
from typing import Any


async def run(
    *,
    campaign_id: uuid.UUID | None = None,
    dry_run: bool = False,
    session_factory=None,
) -> dict[str, Any]:
    """One pass in its own session, committed unless *dry_run*; returns the
    counts and how long it took (``ms``)."""
    from app.services import sheet_service

    if session_factory is None:
        # The worker runs this at start, so it takes a task session, not the
        # pooled factory (#129, #814).
        from app.database import task_session as session_factory
    started = time.perf_counter()
    async with session_factory() as db:
        found = await sheet_service.rebuild_projections(
            db, campaign_id=campaign_id, dry_run=dry_run
        )
        if not dry_run:  # a dry run wrote nothing; closing the session ends it
            await db.commit()
    found["ms"] = round((time.perf_counter() - started) * 1000, 1)
    found["dry_run"] = dry_run
    return found


def _report(found: dict[str, Any]) -> str:
    if found["dry_run"]:
        return (
            f"Would convert {found['to_convert']} stat block(s) and rebuild "
            f"{found['to_rebuild']} projection(s)."
        )
    return (
        f"Converted {found['converted']} stat block(s) and rebuilt "
        f"{found['rebuilt']} projection(s) in {found['ms']} ms."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.sheets.rebuild_projections",
        description="Convert old stat blocks and rebuild their projections.",
    )
    parser.add_argument("--campaign", type=uuid.UUID, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    found = asyncio.run(run(campaign_id=args.campaign, dry_run=args.dry_run))
    print(_report(found))
    for page in found["pages"][:50]:
        print(f"  {page}")
    if len(found["pages"]) > 50:
        print(f"  … and {len(found['pages']) - 50} more")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
