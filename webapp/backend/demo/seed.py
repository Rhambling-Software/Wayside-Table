"""``python -m demo.seed``: write the dev demo campaigns (#821).

    python -m demo.seed --member-user-id <uuid> [--reset] [--dry-run]

* ``--member-user-id`` (required): the real account to add as a player in The
  Amberwake Accord, as owner-and-GM of its GM copy (#951), as
  owner-and-player of The Tuesday Tide, and as a player (Tam Ridley) in
  Hollow & Ash. Its own row is read, never written.
* ``--reset``: delete every demo campaign and the invented people, then build
  them again. Without it, a run that finds the campaign already there says so
  and exits 0.
* ``--dry-run``: build everything inside a transaction and roll it back.

Every door out of the process is tripwired while it runs (see
``demo/tripwires.py``). See ``demo/README.md`` for the dev-server command.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def run_seed(
    db: AsyncSession,
    *,
    member_user_id: uuid.UUID,
    reset: bool = False,
    now: datetime | None = None,
    content_dir: Path | None = None,
):
    """Build the demo inside *db*'s transaction. Never commits.

    Returns the :class:`demo.engine.SeedReport`, or ``None`` when the campaign
    already exists and *reset* is false. Raises
    :class:`demo.content.ContentError` for a bad content file (before any
    write), :class:`demo.engine.SeedError` when it refuses to run, and
    :class:`demo.tripwires.TripwireTripped` if anything tried to leave.
    """
    import app.models  # noqa: F401  (registers every mapper)
    from app.models.user import User
    from demo import content as content_module
    from demo import engine, tripwires
    from demo.ids import DEMO_ISSUER

    loaded = content_module.load(content_dir or content_module.CONTENT_DIR)
    content_module._check_beat_kinds()

    with tripwires.armed() as wires:
        member = await db.scalar(select(User).where(User.id == member_user_id))
        if member is None:
            raise engine.SeedError(
                f"No user {member_user_id}: sign in once with that account first."
            )
        if member.oidc_issuer == DEMO_ISSUER or member.is_system:
            raise engine.SeedError(
                "--member-user-id must be a real account, not a demo or system one."
            )
        if await engine.demo_exists(db):
            if not reset:
                return None
            await engine.delete_demo(db)
        builder = engine.Builder(db, member, now or datetime.now(timezone.utc), loaded)
        report = await builder.build()
        report.tripwires_armed = list(wires.armed)
    report.tripwire_attempts = list(wires.attempts)
    return report


def _print_report(report, dry_run: bool) -> None:
    print(
        "Demo seed:",
        "built and rolled back (--dry-run)" if dry_run else "built and committed",
    )
    print(
        f"  wiki articles written: {report.articles_written}; still to write: {len(report.missing_articles)}"
    )
    print(
        f"  session scripts written: {report.scripts_written}; still to write: {len(report.missing_scripts)}"
    )
    if report.missing_scripts:
        print(
            "  sessions without a script:",
            ", ".join(str(n) for n in report.missing_scripts),
        )
    print(
        f"  tripwires armed: {len(report.tripwires_armed)}; attempts: {len(report.tripwire_attempts)}"
    )
    print(
        f"  files under the media root: {len(report.files)}"
        + (" (not written: --dry-run)" if dry_run else " written")
    )
    print("  rows by table:")
    for table, count in report.counts.items():
        print(f"    {table:34} {count}")


async def _main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m demo.seed", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument("--member-user-id", required=True, type=uuid.UUID)
    parser.add_argument("--reset", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from app.config import settings

    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            transaction = await conn.begin()
            db = AsyncSession(bind=conn, expire_on_commit=False, autoflush=False)
            try:
                report = await run_seed(
                    db, member_user_id=args.member_user_id, reset=args.reset
                )
                if report is None:
                    await transaction.rollback()
                    print(
                        "The demo campaign already exists. Nothing written; use --reset to rebuild it."
                    )
                    return 0
                if args.dry_run:
                    await transaction.rollback()
                else:
                    await transaction.commit()
                    # Only now: a run that rolled back leaves the disk alone.
                    from demo.engine import write_media

                    write_media(report.files)
            except BaseException:
                await transaction.rollback()
                raise
            finally:
                await db.close()
        _print_report(report, args.dry_run)
        return 0
    finally:
        await engine.dispose()


def main() -> None:
    try:
        sys.exit(asyncio.run(_main(sys.argv[1:])))
    except Exception as exc:  # noqa: BLE001 — a one-line error for the operator
        from demo.content import ContentError
        from demo.engine import SeedError

        if isinstance(exc, (ContentError, SeedError)):
            print(f"demo seed: {exc}", file=sys.stderr)
            sys.exit(2)
        raise


if __name__ == "__main__":
    main()
