"""The address an account signs in with (#1148,
docs/design/passwordless-sign-in.md, 5).

Every change goes through :func:`_set`, and tells whoever the account may have
been taken from. Nothing here commits. Each function returns the emails to send
once the caller has (:func:`send`), so nobody is told of a change that failed.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import BackgroundTasks
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.user import User
from app.models.user_passkey import UserPasskey
from app.notifications.email import (
    build_address_added_email,
    build_address_changed_email,
    email_backend,
)
from app.services import email_tokens
from app.services.digest_service import user_zone

#: How long the old address can take the account back.
RESTORE_DAYS = 7
#: How long an address must have been the account's to get that link. Someone who
#: had the account for a moment could otherwise go to an address of their own and
#: back, and keep a link to it that the owner never sees.
SETTLED = timedelta(hours=24)

#: An address, and the subject, HTML and text to send there.
Notice = tuple[str, tuple[str, str, str]]


class AddressTaken(Exception):
    """Another account signs in with it."""

    def __init__(self) -> None:
        super().__init__("Another account signs in with that address.")


class RestoreLinkOld(Exception):
    """The link has run out, or no longer applies."""


def can_be_restored(user: User, now: datetime) -> bool:
    """Whether changing the address now leaves its reader a link back to it."""
    since = user.sign_in_email_confirmed_at
    return since is not None and now - since >= SETTLED


def _said(user: User, at: datetime) -> str:
    """ "Sun, Dec 27, 7:30 PM CST", in the person's own zone."""
    return at.astimezone(user_zone(user)).strftime("%a, %b %-d, %-I:%M %p %Z")


async def _set(db: AsyncSession, user: User, address: str, now: datetime) -> str | None:
    """Give *user* the address. Returns the one it replaces."""
    # Two changes at once take turns, so each sees the address before it.
    await db.refresh(user, with_for_update=True)
    taken = select(User.id).where(User.sign_in_email == address, User.id != user.id)
    if await db.scalar(taken) is not None:
        raise AddressTaken()
    old = user.sign_in_email
    user.sign_in_email = address
    user.sign_in_email_confirmed_at = now
    # Notifications follow, unless they go to an address of the provider's.
    if user.email is None or user.email.lower() == old:
        user.email = address
    try:
        async with db.begin_nested():
            await db.flush()
    except IntegrityError:
        # Someone else took it a moment ago.
        raise AddressTaken() from None
    return old


def _changed(user: User, to: str, now: datetime, *, restore: bool) -> Notice:
    until = now + timedelta(days=RESTORE_DAYS)
    token = email_tokens.make_restore_token(user.id, to, now, until)
    return to, build_address_changed_email(
        address=user.sign_in_email,
        since=_said(user, now),
        # After the "#", so no server or proxy writes it in a log.
        restore_url=f"{settings.app_url}/restore-address#{token}" if restore else None,
        until=_said(user, until) if restore else None,
    )


def _end_links(user: User, after: float, now: datetime) -> None:
    """Links made later than *after*, up to now, stop working."""
    until = now.timestamp()
    # A link lasts RESTORE_DAYS, so older pairs have nothing left to end.
    oldest = until - timedelta(days=RESTORE_DAYS).total_seconds()
    kept = [pair for pair in user.restore_links_ended if pair[1] > oldest]
    user.restore_links_ended = [*kept, [after, until]]


async def _remove_passkeys(db: AsyncSession, user: User) -> None:
    """Whoever had the account can have added one, and before they changed the
    address, so none is trusted once it is taken back."""
    await db.execute(delete(UserPasskey).where(UserPasskey.user_id == user.id))


async def set_by_owner(
    db: AsyncSession, user: User, address: str, *, by_provider: bool = False
) -> list[Notice]:
    """The person's own change, after a code to the new address was right.

    ``by_provider``: they confirmed who they are with the identity provider, so
    they may not have the old address. It may be one that somebody else added.
    So this takes the account back, as the two below do: no link restores the
    old address or one before it, every device is signed out, and the passkeys
    go. The caller signs this one in again."""
    now = datetime.now(timezone.utc)
    provider_email = user.email
    # Held first, so the time is the one of the address being replaced.
    await db.refresh(user, with_for_update=True)
    restorable = can_be_restored(user, now)
    old = await _set(db, user, address, now)
    if by_provider and old and old != address:
        _end_links(user, 0, now)
        await _remove_passkeys(db, user)
        user.session_number += 1
    if old and old != address:
        return [_changed(user, old, now, restore=restorable and not by_provider)]
    if not old and provider_email and provider_email.lower() != address:
        notice = build_address_added_email(address=address, since=_said(user, now))
        return [(provider_email, notice)]
    return []


async def set_by_administrator(
    db: AsyncSession, user: User, address: str
) -> list[Notice]:
    """An administrator's change. Signs out every device, removes the passkeys
    and ends the restore links sent before: whoever has the lost mailbox must not get back in with
    one. For the same reason the old address gets no new link."""
    now = datetime.now(timezone.utc)
    provider_email = user.email
    old = await _set(db, user, address, now)
    _end_links(user, 0, now)
    await _remove_passkeys(db, user)
    user.session_number += 1
    told = old or provider_email
    if told is None or told.lower() == address:
        return []
    return [_changed(user, told, now, restore=False)]


async def read_restore_link(
    db: AsyncSession, token: str, *, to_use: bool = False
) -> tuple[User, str, datetime]:
    """The account, the address the link puts back and when the link was made,
    or RestoreLinkOld. ``to_use`` holds the account until the caller commits, so
    of two links used at once the second sees what the first ended."""
    read = email_tokens.read_restore_token(token)
    if read is None:
        raise RestoreLinkOld()
    user_id, address, made, _until = read
    user = await db.get(
        User, uuid.UUID(str(user_id)), with_for_update=to_use, populate_existing=to_use
    )
    if user is None or any(
        after < made.timestamp() <= until for after, until in user.restore_links_ended
    ):
        raise RestoreLinkOld()
    return user, address, made


async def restore(
    db: AsyncSession, user: User, address: str, made: datetime
) -> list[Notice]:
    """Put the old address back, sign out every device and remove the passkeys.

    Every link made after this one ends. Someone who took the account and moved
    it twice has a link to the address in between. The earlier link always wins,
    so theirs can't end the owner's."""
    now = datetime.now(timezone.utc)
    replaced = await _set(db, user, address, now)
    _end_links(user, made.timestamp(), now)
    await _remove_passkeys(db, user)
    user.session_number += 1
    if replaced and replaced != address:
        return [_changed(user, replaced, now, restore=False)]
    return []


def send(tell: BackgroundTasks, smtp, notices: list[Notice]) -> None:
    """After the answer, so nobody waits for the mail server."""
    if smtp is None:
        return
    for to, email in notices:
        tell.add_task(email_backend.send_account_notice, smtp, to, email)
