"""What an add-on can read about accounts and campaigns, and the two things it
can do to them (docs/design/add-on-seam.md, section 5).

It reads the app through these and never through its tables. Nothing here is
content: a campaign's name is, and it is given because an owner has to
recognise their own. Every function takes a session from
``app.addons.api.session``.
"""

from __future__ import annotations

import asyncio
import html
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.addons.policy import Action, is_path
from app.config import settings
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import Session, SessionStatus
from app.models.user import User


@dataclass(frozen=True)
class AccountFacts:
    id: uuid.UUID
    name: str
    #: Where to write to them: the address they sign in with, or else the one
    #: they or their provider gave. None if there is neither.
    email: str | None
    timezone: str | None
    created_at: datetime


@dataclass(frozen=True)
class CampaignFacts:
    id: uuid.UUID
    owner_id: uuid.UUID
    name: str
    created_at: datetime
    is_archived: bool
    is_trashed: bool
    read_only_since: datetime | None
    #: When its last session was played. None if none has been.
    last_played_at: datetime | None
    #: Its GMs' names, the owner's among them if they are one.
    gms: tuple[str, ...]
    owner_is_gm: bool
    gm_ids: frozenset[uuid.UUID] = frozenset()


def _account(user: User) -> AccountFacts:
    return AccountFacts(
        id=user.id,
        name=user.effective_display_name,
        email=user.sign_in_email or user.email,
        timezone=user.timezone,
        created_at=user.created_at,
    )


async def accounts(
    db: AsyncSession, ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, AccountFacts]:
    """The accounts with these ids. One that has been deleted is left out."""
    if not ids:
        return {}
    rows = await db.scalars(
        select(User).where(User.id.in_(ids), User.is_system.is_(False))
    )
    return {user.id: _account(user) for user in rows}


async def campaign_owners(db: AsyncSession) -> list[uuid.UUID]:
    """Everyone who owns a campaign that isn't in the trash."""
    rows = await db.scalars(
        select(Campaign.owner_id)
        .join(User, User.id == Campaign.owner_id)
        .where(Campaign.deleted_at.is_(None), User.is_system.is_(False))
        .distinct()
        .order_by(Campaign.owner_id)
    )
    return list(rows)


async def find_accounts(
    db: AsyncSession, text: str, limit: int = 20
) -> list[AccountFacts]:
    """Accounts whose name or address has *text* in it. For an administrator's
    page: the caller checks who is asking."""
    text = text.strip()
    if not text:
        return []
    rows = await db.scalars(
        select(User)
        .where(
            User.is_system.is_(False),
            or_(
                *(
                    column.icontains(text, autoescape=True)
                    for column in (
                        User.display_name,
                        User.display_name_override,
                        User.sign_in_email,
                        User.email,
                    )
                )
            ),
        )
        .order_by(func.coalesce(User.display_name_override, User.display_name), User.id)
        .limit(limit)
    )
    return [_account(user) for user in rows]


async def campaigns(
    db: AsyncSession,
    *,
    owner_ids: Collection[uuid.UUID] | None = None,
    ids: Collection[uuid.UUID] | None = None,
) -> list[CampaignFacts]:
    """The campaigns of these owners, or with these ids, oldest first. Those in
    the trash and those archived are among them."""
    if (owner_ids is None) == (ids is None):
        raise TypeError("Give owner_ids or ids, and not both.")
    wanted = (
        Campaign.owner_id.in_(owner_ids)
        if owner_ids is not None
        else Campaign.id.in_(ids)
    )
    found = list(
        await db.scalars(
            select(Campaign).where(wanted).order_by(Campaign.created_at, Campaign.id)
        )
    )
    if not found:
        return []

    found_ids = [campaign.id for campaign in found]
    played: dict[uuid.UUID, datetime] = dict(
        (
            await db.execute(
                select(Session.campaign_id, func.max(Session.confirmed_time))
                .where(
                    Session.campaign_id.in_(found_ids),
                    Session.status == SessionStatus.completed,
                )
                .group_by(Session.campaign_id)
            )
        ).all()
    )
    gms: dict[uuid.UUID, list[User]] = {}
    rows = await db.execute(
        select(CampaignMember.campaign_id, User)
        .join(User, User.id == CampaignMember.user_id)
        .where(
            CampaignMember.campaign_id.in_(found_ids),
            CampaignMember.role == MemberRole.gm,
        )
        .order_by(CampaignMember.joined_at, User.id)
    )
    for campaign_id, user in rows:
        gms.setdefault(campaign_id, []).append(user)
    return [
        CampaignFacts(
            id=campaign.id,
            owner_id=campaign.owner_id,
            name=campaign.name,
            created_at=campaign.created_at,
            is_archived=campaign.is_archived,
            is_trashed=campaign.deleted_at is not None,
            read_only_since=campaign.read_only_since,
            last_played_at=played.get(campaign.id),
            gms=tuple(u.effective_display_name for u in gms.get(campaign.id, ())),
            owner_is_gm=any(
                u.id == campaign.owner_id for u in gms.get(campaign.id, ())
            ),
            gm_ids=frozenset(u.id for u in gms.get(campaign.id, ())),
        )
        for campaign in found
    ]


async def being_recorded(db: AsyncSession, owner_id: uuid.UUID) -> set[uuid.UUID]:
    """The sessions being recorded now in this owner's campaigns, in Discord or in
    the room. One that has only just started in Discord can be missing."""
    from app.services import ai_switch

    return await ai_switch.being_recorded_for(db, owner_id)


async def stored_bytes(db: AsyncSession, campaign_id: uuid.UUID) -> int:
    """What a campaign's files take up, as its Files page counts them. Recorded
    audio isn't among them."""
    from app.services import stored_files

    return await stored_files.campaign_used_bytes(db, campaign_id)


async def trash_campaign(db: AsyncSession, campaign_id: uuid.UUID) -> None:
    """Move a campaign to the trash, where its owner can restore it until the
    trash is emptied. Commits. Nothing happens if it is there, or is gone."""
    from app.services import campaign_service

    campaign = await db.get(Campaign, campaign_id)
    if campaign is not None:
        await campaign_service.delete_campaign(db, campaign)


def address(path: str) -> str:
    """*path* on this server in full, for another site to send people back to."""
    return settings.app_url.rstrip("/") + path


async def send_email(
    db: AsyncSession,
    account_id: uuid.UUID,
    *,
    subject: str,
    paragraphs: Sequence[str],
    why: str,
    button: Action | None = None,
) -> bool:
    """Email one person, in Wayside Table's own template. Plain text only: it is
    escaped here. *why* is the footer: why they get this. The button leads to a
    page of this server.

    False if they have no address or this server sends no email. Raises if the
    mail server doesn't take it, so a job can try again.
    """
    from app.notifications.email import EmailNotificationBackend
    from app.notifications.templates import EmailButton, render
    from app.services import settings_service

    if button is not None and not is_path(button.href):
        raise ValueError("A button leads to a path of this server.")
    person = (await accounts(db, [account_id])).get(account_id)
    smtp = await settings_service.get_smtp_config(db)
    if person is None or person.email is None or smtp is None:
        return False
    html_body, text_body = render(
        heading=None,
        body_html="".join(f"<p>{html.escape(text)}</p>" for text in paragraphs),
        button=(
            EmailButton(
                html.escape(button.label),
                html.escape(address(button.href)),
            )
            if button
            else None
        ),
        footer_html=html.escape(why),
    )
    # A line break in the subject would start another header.
    subject = " ".join(subject.split())
    await asyncio.to_thread(
        EmailNotificationBackend().send_addon_email,
        smtp,
        person.email,
        (subject, html_body, text_body),
    )
    return True
