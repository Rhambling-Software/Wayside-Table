"""`set_admin --email` when an email does not identify one user (#436).

`users` is unique on **(oidc_sub, oidc_issuer)**, not on email, so one person
can legitimately own several rows. `_set_admin_by_email` used
`scalar_one_or_none()`, which raises `MultipleResultsFound` on two matches — so
the operator got a SQLAlchemy traceback instead of an answer, at exactly the
moment they were most likely to be running this command.

That moment is not hypothetical: restoring prod onto dev brings prod's user rows
across, and the operator's dev identity authenticates against a different OIDC
application, so it is a separate row that was never granted admin. The symptom
presents as *lost* admin when the flag is intact on another row.

These tests use real commits with cleanup rather than the transactional `db`
fixture, because the CLI opens its own `AsyncSessionLocal()` — a different
connection, which cannot see rows the fixture has not committed. Without that,
every "no user found" assertion would pass for the wrong reason.
"""

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete as sa_delete, select

from app.cli import _find_user_for_owner, _set_admin, _set_admin_by_email
from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.user import User

ISSUER_PROD = "https://auth.example.com/application/o/quest-board/"
ISSUER_DEV = "https://auth.example.com/application/o/quest-board-dev/"


async def _seed(email: str, *specs) -> list[uuid.UUID]:
    """Commit one User per (oidc_sub, oidc_issuer, is_admin) spec."""
    ids = []
    async with AsyncSessionLocal() as db:
        for sub, issuer, is_admin in specs:
            user = User(
                oidc_sub=sub,
                oidc_issuer=issuer,
                display_name="Ryan Brooks",
                email=email,
                is_admin=is_admin,
            )
            db.add(user)
            await db.flush()
            ids.append(user.id)
        await db.commit()
    return ids


async def _cleanup(user_ids) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(
            sa_delete(AuditLog).where(
                AuditLog.context["target_user_id"].astext.in_(map(str, user_ids))
            )
        )
        await db.execute(sa_delete(User).where(User.id.in_(user_ids)))
        await db.commit()


async def _admin_flags(user_ids) -> list[bool]:
    async with AsyncSessionLocal() as db:
        rows = (
            (await db.execute(select(User).where(User.id.in_(user_ids))))
            .scalars()
            .all()
        )
        return [u.is_admin for u in rows]


# ── The defect ────────────────────────────────────────────────────────────────


async def test_two_identities_sharing_an_email_are_listed_not_crashed(engine, capsys):
    """The prod→dev restore case: same person, same sub, two issuers.

    Ran against the unfixed `scalar_one_or_none()` this raises
    `MultipleResultsFound` rather than `SystemExit`, so the `pytest.raises`
    below is what actually pins the behaviour change.
    """
    email = f"dup-{uuid.uuid4()}@test.example"
    ids = await _seed(
        email,
        ("shared-sub", ISSUER_PROD, True),
        ("shared-sub", ISSUER_DEV, False),
    )
    try:
        with pytest.raises(SystemExit) as exc:
            await _set_admin_by_email(email)

        # Non-zero, so a script cannot mistake ambiguity for success.
        assert exc.value.code == 1

        err = capsys.readouterr().err
        # Both issuers named, so the operator can tell the rows apart.
        assert ISSUER_PROD in err
        assert ISSUER_DEV in err
        # And which one they already hold, which is usually the answer.
        assert "admin" in err and "not admin" in err
        # The flags needed to disambiguate.
        assert "--oidc-sub" in err
        assert "--oidc-issuer" in err

        # Nothing was modified — not the row that had admin, and crucially not
        # the one that did not. Granting to both would "work" and be wrong.
        assert sorted(await _admin_flags(ids)) == [False, True]
    finally:
        await _cleanup(ids)


async def test_ambiguity_does_not_grant_admin_to_anyone(engine, capsys):
    """Two rows that are both non-admin: the tempting silent-success case.

    Separate from the test above because there the correct outcome is
    indistinguishable from "granted to the row that already had it". Here any
    grant at all shows up.
    """
    email = f"dup2-{uuid.uuid4()}@test.example"
    ids = await _seed(
        email,
        ("sub-a", ISSUER_PROD, False),
        ("sub-b", ISSUER_DEV, False),
    )
    try:
        with pytest.raises(SystemExit):
            await _set_admin_by_email(email)

        assert await _admin_flags(ids) == [False, False]
    finally:
        await _cleanup(ids)


# ── The paths that must keep working ──────────────────────────────────────────


async def test_a_single_match_still_grants_admin(engine, capsys):
    email = f"solo-{uuid.uuid4()}@test.example"
    ids = await _seed(email, ("only-sub", ISSUER_PROD, False))
    try:
        await _set_admin_by_email(email)

        assert await _admin_flags(ids) == [True]
        assert "is now an admin" in capsys.readouterr().out
    finally:
        await _cleanup(ids)


async def test_no_match_still_reports_clearly(engine, capsys):
    missing = f"nobody-{uuid.uuid4()}@test.example"

    with pytest.raises(SystemExit) as exc:
        await _set_admin_by_email(missing)

    assert exc.value.code == 1
    assert "No user found" in capsys.readouterr().err


async def test_the_email_ignores_case_and_the_grant_is_audited(engine):
    email = f"Case-{uuid.uuid4()}@test.example"
    ids = await _seed(email, (f"case-{uuid.uuid4()}", ISSUER_PROD, False))
    try:
        await _set_admin_by_email(email.upper())
        assert await _admin_flags(ids) == [True]
        async with AsyncSessionLocal() as db:
            events = (
                await db.scalars(
                    select(AuditLog.event).where(
                        AuditLog.context["target_user_id"].astext == str(ids[0])
                    )
                )
            ).all()
            assert events == ["admin.role.granted"]
    finally:
        await _cleanup(ids)


async def test_an_account_that_signs_in_with_codes_can_be_picked(engine, capsys):
    """One account from the provider and one with an emailed code (#1148), both
    showing the same address: each is listed with the option that names it."""
    email = f"dup3-{uuid.uuid4()}@test.example"
    ids = await _seed(email, ("sub-a", ISSUER_PROD, False))
    async with AsyncSessionLocal() as db:
        by_code = User(
            sign_in_email=email,
            sign_in_email_confirmed_at=datetime.now(timezone.utc),
            display_name="Ryan Brooks",
            email=email,
        )
        db.add(by_code)
        await db.commit()
        ids.append(by_code.id)
    try:
        with pytest.raises(SystemExit):
            await _set_admin_by_email(email)
        err = capsys.readouterr().err
        assert "--oidc-sub    sub-a" in err
        assert f"--sign-in-email {email}" in err
        assert "None" not in err

        await _set_admin(sign_in_email=email.upper())
        async with AsyncSessionLocal() as db:
            assert not (await db.get(User, ids[0])).is_admin
            assert (await db.get(User, ids[1])).is_admin
            found = await _find_user_for_owner(
                db, email=None, oidc_sub=None, oidc_issuer=None, sign_in_email=email
            )
            assert found.id == ids[1]
    finally:
        await _cleanup(ids)
