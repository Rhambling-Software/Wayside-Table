"""Management CLI for Quest Board.

Usage (from the project root):
    docker compose exec backend python -m app.cli set_admin --email user@example.com
    docker compose exec backend python -m app.cli set_admin --oidc-sub <sub> --oidc-issuer <issuer>
    docker compose exec backend python -m app.cli set_owner --email user@example.com
    docker compose exec backend python -m app.cli db_preflight
    docker compose exec backend python -m app.cli backup_now
    docker compose exec backend python -m app.cli refill_facets [--system pf2e]

Or via make:
    make set-admin EMAIL=user@example.com
"""

import argparse
import asyncio
import os
import subprocess
import sys
from datetime import datetime, timezone


async def _db_preflight() -> None:
    from sqlalchemy import text

    from app.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        public_table_names = [
            row[0]
            for row in (
                await db.execute(
                    text(
                        "select tablename from pg_tables "
                        "where schemaname = 'public' order by tablename"
                    )
                )
            ).fetchall()
        ]
        revision_rows = (
            await db.execute(
                text("select version_num from alembic_version order by version_num")
            )
        ).fetchall()
        revisions = [row[0] for row in revision_rows]
        user_count = (
            await db.scalar(text("select count(*) from users"))
            if "users" in public_table_names
            else None
        )
        campaign_count = (
            await db.scalar(text("select count(*) from campaigns"))
            if "campaigns" in public_table_names
            else None
        )

    print(f"public_tables={public_table_names}")
    print(f"alembic_revisions={revisions}")
    print(f"user_count={user_count}")
    print(f"campaign_count={campaign_count}")

    expected_core_tables = {"users", "campaigns", "campaign_members", "sessions"}
    present_core_tables = expected_core_tables.intersection(public_table_names)
    only_alembic_table = public_table_names == ["alembic_version"]

    if only_alembic_table and revisions:
        print(
            "ERROR: Database appears to be stamped but empty. "
            "Refusing to treat this as migration-safe.",
            file=sys.stderr,
        )
        sys.exit(1)
    if present_core_tables and present_core_tables != expected_core_tables:
        missing = sorted(expected_core_tables - present_core_tables)
        print(
            f"ERROR: Core application tables are missing: {missing}.",
            file=sys.stderr,
        )
        sys.exit(1)
    if not public_table_names:
        print("ERROR: No public tables found in database.", file=sys.stderr)
        sys.exit(1)

    print("Database preflight passed.")


async def _refill_facets(system_key: str | None) -> None:
    """Recompute the rules browser's filter values (#1242) for the records whose
    browse definition has changed. The worker runs the same pass at start."""
    from app.database import AsyncSessionLocal
    from app.reference import facet_service

    async with AsyncSessionLocal() as db:
        found = await facet_service.refill_facets(db, system_key)
        await db.commit()
    print(
        f"Refilled {found['refilled']} record(s) "
        f"({found['checked_systems']} game system(s) with a browse definition)."
    )


async def _backup_now(destination_subpath: str = "") -> None:
    from sqlalchemy.engine import make_url

    from app.config import settings
    from app.services.backup_path_service import resolve_backup_destination

    dest_dir = resolve_backup_destination(destination_subpath)
    dest_dir.mkdir(parents=True, exist_ok=True)

    # pg_dump needs to see every table, so it must run as the migrate role
    # (which owns the schema), not the DML-only app role used by database_url.
    db_url = make_url(settings.database_migrate_url.replace("+asyncpg", ""))
    if not db_url.username or not db_url.password or not db_url.database:
        print(
            "ERROR: Database URL is missing pg_dump connection details.",
            file=sys.stderr,
        )
        sys.exit(1)

    # Refuse to write a dump this server could not restore (#429). This path
    # matters most: it is the one docs/OPERATIONS.md tells an operator to run
    # before a risky upgrade, so a silently-unrestorable file here is produced
    # at the exact moment someone is relying on it.
    from app.services.backup_client_service import (
        BackupClientMismatchError,
        check_dump_client_compatibility,
        local_pg_dump_major,
        server_major_from_version_num,
    )

    try:
        from sqlalchemy import text as _text

        from app.database import AsyncSessionLocal

        async with AsyncSessionLocal() as _db:
            server_num = await _db.scalar(_text("SHOW server_version_num"))
        check_dump_client_compatibility(
            local_pg_dump_major(),
            server_major_from_version_num(int(server_num) if server_num else None),
        )
    except BackupClientMismatchError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest_path = dest_dir / f"questboard_manual_{timestamp}.dump"
    env = {
        **os.environ,
        "PGPASSWORD": db_url.password,
    }
    result = subprocess.run(
        [
            "pg_dump",
            "--format=custom",
            f"--file={dest_path}",
            "--host",
            db_url.host or "localhost",
            "--port",
            str(db_url.port or 5432),
            "--username",
            db_url.username,
            db_url.database,
        ],
        capture_output=True,
        env=env,
        timeout=300,
    )
    if result.returncode != 0:
        print(result.stderr.decode() or "pg_dump exited non-zero", file=sys.stderr)
        sys.exit(1)

    size = dest_path.stat().st_size
    print(f"Backup written to {dest_path} ({size} bytes).")


async def _set_admin_by_email(email: str) -> None:
    """Grant admin to the user with this email, if exactly one has it (#436).

    `users` is unique on **(oidc_sub, oidc_issuer)**, not on email, so one
    person can legitimately own several rows — most obviously after a prod→dev
    restore, where their dev identity authenticates against a different OIDC
    application and is therefore a different row.

    That is the case this used to fail on. `scalar_one_or_none()` raises
    `MultipleResultsFound` for two matches, so the operator got a SQLAlchemy
    traceback at exactly the moment they were most likely to run this: "I
    restored prod onto dev and I am not an admin any more". Worse, that reads
    as *lost* admin when the flag is intact on a different row.

    Ambiguity is now an outcome rather than an exception — the candidates are
    listed and nothing is modified. Guessing would be worse than failing: the
    rows differ precisely in which identity they are, and granting to the wrong
    one leaves the operator still locked out with no sign of why.
    """
    from sqlalchemy import select
    from app.database import AsyncSessionLocal
    from app.models.user import User

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            # Ordered so the listing below is stable between runs — an operator
            # comparing two invocations should not see the rows swap places.
            select(User).where(User.email == email).order_by(User.oidc_issuer)
        )
        users = list(result.scalars().all())

        if not users:
            print(f"ERROR: No user found with email '{email}'", file=sys.stderr)
            sys.exit(1)

        if len(users) > 1:
            print(
                f"ERROR: {len(users)} users share the email '{email}'. "
                "Email does not identify a user — the unique key is "
                "(oidc_sub, oidc_issuer).",
                file=sys.stderr,
            )
            print("", file=sys.stderr)
            for candidate in users:
                # is_admin is shown because it is frequently the answer: the
                # operator often already has admin on one of these rows and
                # needs the *other* one, not a grant they already hold.
                status = "admin" if candidate.is_admin else "not admin"
                print(
                    f"  {candidate.effective_display_name} — {status}\n"
                    f"    --oidc-sub    {candidate.oidc_sub}\n"
                    f"    --oidc-issuer {candidate.oidc_issuer}",
                    file=sys.stderr,
                )
            print("", file=sys.stderr)
            print(
                "Re-run with --oidc-sub and --oidc-issuer to pick one. "
                "No user was modified.",
                file=sys.stderr,
            )
            sys.exit(1)

        user = users[0]
        user.is_admin = True
        await db.commit()
        print(f"✅ {user.effective_display_name} ({email}) is now an admin.")


async def _set_admin_by_oidc(oidc_sub: str, oidc_issuer: str) -> None:
    from sqlalchemy import select
    from app.database import AsyncSessionLocal
    from app.models.user import User

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(User).where(
                User.oidc_sub == oidc_sub,
                User.oidc_issuer == oidc_issuer,
            )
        )
        user = result.scalar_one_or_none()
        if user is None:
            print(
                f"ERROR: No user found with oidc_sub='{oidc_sub}' oidc_issuer='{oidc_issuer}'",
                file=sys.stderr,
            )
            sys.exit(1)
        user.is_admin = True
        await db.commit()
        print(f"✅ {user.effective_display_name} is now an admin.")


async def _find_user_for_owner(
    db, *, email: str | None, oidc_sub: str | None, oidc_issuer: str | None
):
    """Same ambiguity handling as ``_set_admin_by_email`` — see its docstring
    for why a shared email cannot be resolved by guessing."""
    from sqlalchemy import select
    from app.models.user import User

    if email:
        result = await db.execute(
            select(User).where(User.email == email).order_by(User.oidc_issuer)
        )
        users = list(result.scalars().all())
        if not users:
            print(f"ERROR: No user found with email '{email}'", file=sys.stderr)
            sys.exit(1)
        if len(users) > 1:
            print(
                f"ERROR: {len(users)} users share the email '{email}'. "
                "Re-run with --oidc-sub and --oidc-issuer to pick one.",
                file=sys.stderr,
            )
            for candidate in users:
                print(
                    f"  {candidate.effective_display_name}\n"
                    f"    --oidc-sub    {candidate.oidc_sub}\n"
                    f"    --oidc-issuer {candidate.oidc_issuer}",
                    file=sys.stderr,
                )
            sys.exit(1)
        return users[0]

    result = await db.execute(
        select(User).where(
            User.oidc_sub == oidc_sub,
            User.oidc_issuer == oidc_issuer,
        )
    )
    user = result.scalar_one_or_none()
    if user is None:
        print(
            f"ERROR: No user found with oidc_sub='{oidc_sub}' oidc_issuer='{oidc_issuer}'",
            file=sys.stderr,
        )
        sys.exit(1)
    return user


async def _set_owner(
    *,
    email: str | None,
    oidc_sub: str | None,
    oidc_issuer: str | None,
) -> None:
    """Move ``users.is_server_owner`` to the named account (D68, A3).

    The only way to move ownership without an offer — for the owner who has
    vanished, documented in ``docs/OPERATIONS.md``'s admin section. Nothing in
    the app can take ownership; this command exists precisely because that is
    true.

    Refuses (rather than silently promoting) if the target is not already an
    administrator: an owner is a narrower thing than an administrator, and
    granting one without the other would leave the server in a shape the app
    itself can never produce.
    """
    from app.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        user = await _find_user_for_owner(
            db, email=email, oidc_sub=oidc_sub, oidc_issuer=oidc_issuer
        )
        if not user.is_admin:
            print(
                f"ERROR: {user.effective_display_name} is not an administrator. "
                "Run set_admin first.",
                file=sys.stderr,
            )
            sys.exit(1)
        if user.is_server_owner:
            print(f"{user.effective_display_name} already owns this server.")
            return

        from sqlalchemy import update
        from app.models.user import User

        # The partial unique index allows at most one true at a time, so
        # every other row is cleared first — `synchronize_session=False`
        # because this is a bulk statement, not an ORM-tracked mutation; the
        # in-memory `user` object is updated separately below and is what the
        # subsequent flush actually writes for that row.
        # Everyone else is cleared, never the target: had the target already
        # owned the server, clearing it too would leave the in-memory `user`
        # still True, so the flush would write nothing and the server would
        # end up with no owner at all.
        await db.execute(
            update(User)
            .where(User.id != user.id)
            .values(is_server_owner=False)
            .execution_options(synchronize_session=False)
        )
        await db.flush()
        user.is_server_owner = True
        await db.commit()
        print(f"✅ {user.effective_display_name} now owns this server.")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    subparsers = parser.add_subparsers(dest="command", required=True)

    set_admin_parser = subparsers.add_parser(
        "set_admin", help="Grant admin status to a user"
    )
    set_admin_parser.add_argument("--email", help="User's email address")
    set_admin_parser.add_argument("--oidc-sub", help="User's OIDC subject claim")
    set_admin_parser.add_argument(
        "--oidc-issuer", help="OIDC issuer URL (required with --oidc-sub)"
    )

    set_owner_parser = subparsers.add_parser(
        "set_owner",
        help=(
            "Move server ownership (D68) to an existing administrator — the "
            "recovery path for an owner who has vanished (A3)"
        ),
    )
    set_owner_parser.add_argument("--email", help="User's email address")
    set_owner_parser.add_argument("--oidc-sub", help="User's OIDC subject claim")
    set_owner_parser.add_argument(
        "--oidc-issuer", help="OIDC issuer URL (required with --oidc-sub)"
    )

    subparsers.add_parser(
        "db_preflight",
        help="Check that the database schema looks sane before a production migration",
    )

    refill_parser = subparsers.add_parser(
        "refill_facets",
        help=(
            "Recompute the rules browser's filter values for records whose "
            "browse definition has changed (the worker does this at start)"
        ),
    )
    refill_parser.add_argument(
        "--system", default=None, help="Only this game system key (e.g. pf2e)"
    )

    backup_parser = subparsers.add_parser(
        "backup_now",
        help="Write an immediate pg_dump snapshot under /app/backups",
    )
    backup_parser.add_argument(
        "--destination-subpath",
        default="",
        help="Optional relative subpath under /app/backups",
    )

    args = parser.parse_args()

    if args.command == "set_admin":
        if args.email:
            asyncio.run(_set_admin_by_email(args.email))
        elif args.oidc_sub and args.oidc_issuer:
            asyncio.run(_set_admin_by_oidc(args.oidc_sub, args.oidc_issuer))
        else:
            print(
                "ERROR: Provide either --email or both --oidc-sub and --oidc-issuer",
                file=sys.stderr,
            )
            sys.exit(1)
    elif args.command == "set_owner":
        if args.email:
            asyncio.run(_set_owner(email=args.email, oidc_sub=None, oidc_issuer=None))
        elif args.oidc_sub and args.oidc_issuer:
            asyncio.run(
                _set_owner(
                    email=None, oidc_sub=args.oidc_sub, oidc_issuer=args.oidc_issuer
                )
            )
        else:
            print(
                "ERROR: Provide either --email or both --oidc-sub and --oidc-issuer",
                file=sys.stderr,
            )
            sys.exit(1)
    elif args.command == "db_preflight":
        asyncio.run(_db_preflight())
    elif args.command == "refill_facets":
        asyncio.run(_refill_facets(args.system))
    elif args.command == "backup_now":
        asyncio.run(_backup_now(args.destination_subpath))


if __name__ == "__main__":
    main()
