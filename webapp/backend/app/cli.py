"""Management CLI for Wayside Table.

Usage (from the project root):
    docker compose exec backend python -m app.cli set_admin --email user@example.com
    docker compose exec backend python -m app.cli set_admin --oidc-sub <sub> --oidc-issuer <issuer>
    docker compose exec backend python -m app.cli set_admin --sign-in-email user@example.com
    docker compose exec backend python -m app.cli set_owner --email user@example.com
    docker compose exec backend python -m app.cli sign_in_code --email user@example.com
    docker compose exec backend python -m app.cli db_preflight
    docker compose exec backend python -m app.cli backup_now
    docker compose run --rm worker python -m app.cli delete_again --since 20261231T020000Z
    docker compose exec backend python -m app.cli refill_facets [--system pf2e]

Or via make:
    make set-admin EMAIL=user@example.com
"""

import argparse
import asyncio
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
            (
                await db.execute(
                    text("select version_num from alembic_version order by version_num")
                )
            ).fetchall()
            if "alembic_version" in public_table_names
            else []
        )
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
        print(
            "ERROR: No public tables found in database. On a new install, start the "
            "stack with `docker compose up -d`: it creates them. Otherwise check "
            "that DATABASE_URL names the right database.",
            file=sys.stderr,
        )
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


async def _sign_in_code(email: str) -> None:
    """Print a code for someone who can't get email (#1148): the way in when a
    server's email breaks. It works once, for 10 minutes, after they ask for a
    code on the sign-in page."""
    from sqlalchemy import select

    from app.auth import codes
    from app.database import AsyncSessionLocal
    from app.models.user import User

    address = codes.clean_address(email)
    async with AsyncSessionLocal() as db:
        found = address and await db.scalar(
            select(User.id).where(User.sign_in_email == address)
        )
    if not found:
        print(f"ERROR: No account signs in with {email}.", file=sys.stderr)
        sys.exit(1)
    code = await codes.leave_waiting(address)
    print(
        f"Code for {address}: {codes.spaced(code)}\n"
        "On the sign-in page, enter that address, choose Email me a code, and "
        "enter this code within 10 minutes. Wayside Table won't email one."
    )


async def _backup_now(destination_subpath: str = "") -> None:
    from app.database import AsyncSessionLocal
    from app.services.backup_client_service import BackupClientMismatchError
    from app.services.backup_dump_service import (
        BackupDumpError,
        check_dump_client,
        write_database_dump,
    )
    from app.services.backup_path_service import resolve_backup_destination

    dest_dir = resolve_backup_destination(destination_subpath)
    dest_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest_path = dest_dir / f"questboard_manual_{timestamp}.dump"

    # The version check matters most here: this is what docs/OPERATIONS.md tells
    # an operator to run before a risky upgrade, so an unrestorable file is
    # produced at the exact moment someone is relying on it.
    try:
        async with AsyncSessionLocal() as db:
            await check_dump_client(db)
        size = write_database_dump(dest_path)
    except (BackupClientMismatchError, BackupDumpError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
    print(f"Backup written to {dest_path} ({size} bytes).")


async def _delete_again(stamp: str) -> None:
    """After a restore: delete again what people deleted since the backup (#1866)."""
    from app.database import AsyncSessionLocal
    from app.services import deletion_record

    try:
        moment = datetime.strptime(stamp, deletion_record.STAMP)
    except ValueError:
        print(
            "ERROR: --since is the time in the backup's name, like 20261231T020000Z.",
            file=sys.stderr,
        )
        sys.exit(1)
    folder = deletion_record.folder()
    if not folder.is_dir():
        print(
            f"ERROR: there is no {folder}. Copy the deleted_*.json files from your "
            "off-site backups into it, then run this again. If nobody has deleted "
            "anything since this server had this release, there are none.",
            file=sys.stderr,
        )
        sys.exit(1)
    try:
        async with AsyncSessionLocal() as db:
            done, left = await deletion_record.delete_again(
                db, moment.replace(tzinfo=timezone.utc)
            )
    except ValueError as exc:
        print(f"ERROR: {exc}. Nothing was deleted.", file=sys.stderr)
        sys.exit(1)
    print(f"Deleted again, or already gone: {done}.")
    for problem in left:
        print(f"NOT DELETED: {problem}", file=sys.stderr)
    if left:
        sys.exit(1)


async def _audit_grant(db, user) -> None:
    from app.services import audit_service

    await audit_service.log_event(
        db,
        event="admin.role.granted",
        description=(
            f"Admin granted from the command line for user "
            f"{user.effective_display_name} ({user.id})"
        ),
        context={"target_user_id": str(user.id), "is_admin": True},
    )


def _picks_out(user) -> str:
    """The options that name this account and no other, one to a line."""
    lines = []
    if user.oidc_sub:
        lines += [
            f"    --oidc-sub    {user.oidc_sub}",
            f"    --oidc-issuer {user.oidc_issuer}",
        ]
    elif user.sign_in_email:
        lines.append(f"    --sign-in-email {user.sign_in_email}")
    return "\n".join(lines)


_PICK_ONE = "Re-run with the options under one of them to pick it."


async def _set_admin_by_email(email: str) -> None:
    """Grant admin to the user with this email, if exactly one has it (#436).

    `users` is unique on **(oidc_sub, oidc_issuer)** and on the sign-in
    email (#1148), not on `email`, so one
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
    from sqlalchemy import func, select
    from app.database import AsyncSessionLocal
    from app.models.user import User

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            # Ordered so the listing below is stable between runs — an operator
            # comparing two invocations should not see the rows swap places.
            select(User)
            .where(func.lower(User.email) == email.lower())
            .order_by(User.oidc_issuer, User.id)
        )
        users = list(result.scalars().all())

        if not users:
            print(f"ERROR: No user found with email '{email}'", file=sys.stderr)
            sys.exit(1)

        if len(users) > 1:
            print(
                f"ERROR: {len(users)} users share the email '{email}'. "
                "That email does not identify one account.",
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
                    f"{_picks_out(candidate)}",
                    file=sys.stderr,
                )
            print("", file=sys.stderr)
            print(
                f"{_PICK_ONE} No user was modified.",
                file=sys.stderr,
            )
            sys.exit(1)

        user = users[0]
        user.is_admin = True
        await _audit_grant(db, user)
        await db.commit()
        print(f"✅ {user.effective_display_name} ({email}) is now an admin.")


async def _set_admin(
    *,
    oidc_sub: str | None = None,
    oidc_issuer: str | None = None,
    sign_in_email: str | None = None,
) -> None:
    """Grant admin to the one account these options name."""
    from app.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        user = await _the_user(
            db,
            oidc_sub=oidc_sub,
            oidc_issuer=oidc_issuer,
            sign_in_email=sign_in_email,
        )
        user.is_admin = True
        await _audit_grant(db, user)
        await db.commit()
        print(f"✅ {user.effective_display_name} is now an admin.")


async def _the_user(
    db,
    *,
    oidc_sub: str | None,
    oidc_issuer: str | None,
    sign_in_email: str | None,
):
    """The account with this sign-in address, or this provider identity."""
    from sqlalchemy import select
    from app.models.user import User

    if sign_in_email:
        # Stored in lower case (a CHECK on `users` keeps it so).
        address = sign_in_email.strip().lower()
        which = User.sign_in_email == address
        said = f"sign-in email '{address}'"
    else:
        which = (User.oidc_sub == oidc_sub) & (User.oidc_issuer == oidc_issuer)
        said = f"oidc_sub='{oidc_sub}' oidc_issuer='{oidc_issuer}'"
    user = await db.scalar(select(User).where(which))
    if user is None:
        print(f"ERROR: No user found with {said}", file=sys.stderr)
        sys.exit(1)
    return user


async def _find_user_for_owner(
    db,
    *,
    email: str | None,
    oidc_sub: str | None,
    oidc_issuer: str | None,
    sign_in_email: str | None,
):
    """Same ambiguity handling as ``_set_admin_by_email`` — see its docstring
    for why a shared email cannot be resolved by guessing."""
    from sqlalchemy import func, select
    from app.models.user import User

    if email:
        result = await db.execute(
            select(User)
            .where(func.lower(User.email) == email.lower())
            .order_by(User.oidc_issuer, User.id)
        )
        users = list(result.scalars().all())
        if not users:
            print(f"ERROR: No user found with email '{email}'", file=sys.stderr)
            sys.exit(1)
        if len(users) > 1:
            print(
                f"ERROR: {len(users)} users share the email '{email}'. " f"{_PICK_ONE}",
                file=sys.stderr,
            )
            for candidate in users:
                print(
                    f"  {candidate.effective_display_name}\n"
                    f"{_picks_out(candidate)}",
                    file=sys.stderr,
                )
            sys.exit(1)
        return users[0]

    return await _the_user(
        db, oidc_sub=oidc_sub, oidc_issuer=oidc_issuer, sign_in_email=sign_in_email
    )


async def _set_owner(
    *,
    email: str | None = None,
    oidc_sub: str | None = None,
    oidc_issuer: str | None = None,
    sign_in_email: str | None = None,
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
            db,
            email=email,
            oidc_sub=oidc_sub,
            oidc_issuer=oidc_issuer,
            sign_in_email=sign_in_email,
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
        from app.services import audit_service

        await audit_service.log_event(
            db,
            event="admin.server_owner.transferred",
            description=(
                f"Server ownership moved from the command line to "
                f"{user.effective_display_name} ({user.id})"
            ),
            context={"target_user_id": str(user.id)},
        )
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
    set_admin_parser.add_argument(
        "--sign-in-email", help="The address the user's sign-in codes go to"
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
    set_owner_parser.add_argument(
        "--sign-in-email", help="The address the user's sign-in codes go to"
    )

    code_parser = subparsers.add_parser(
        "sign_in_code",
        help="Print a sign-in code for an account, when email isn't working",
    )
    code_parser.add_argument("--email", required=True, help="Their sign-in address")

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

    again_parser = subparsers.add_parser(
        "delete_again",
        help="After a restore: delete again what people deleted since the backup",
    )
    again_parser.add_argument(
        "--since", required=True, help="The time in the backup's name"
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

    if args.command in ("set_admin", "set_owner"):
        if args.email:
            who = {"email": args.email}
        elif args.sign_in_email:
            who = {"sign_in_email": args.sign_in_email}
        elif args.oidc_sub and args.oidc_issuer:
            who = {"oidc_sub": args.oidc_sub, "oidc_issuer": args.oidc_issuer}
        else:
            print(
                "ERROR: Provide --email, --sign-in-email, or both --oidc-sub "
                "and --oidc-issuer",
                file=sys.stderr,
            )
            sys.exit(1)
        if args.command == "set_owner":
            asyncio.run(_set_owner(**who))
        elif args.email:
            asyncio.run(_set_admin_by_email(args.email))
        else:
            asyncio.run(_set_admin(**who))
    elif args.command == "sign_in_code":
        asyncio.run(_sign_in_code(args.email))
    elif args.command == "db_preflight":
        asyncio.run(_db_preflight())
    elif args.command == "refill_facets":
        asyncio.run(_refill_facets(args.system))
    elif args.command == "backup_now":
        asyncio.run(_backup_now(args.destination_subpath))
    elif args.command == "delete_again":
        asyncio.run(_delete_again(args.since))


if __name__ == "__main__":
    main()
