"""Handouts: attachments, reveals with audience, and "who may download this
file right now" (lane 8 PR 5, #734, §3.8, W7, W8).

A handout is a ``document`` :class:`~app.models.lore_entry.LoreEntry` with one
or more :class:`~app.models.lore_entry.LoreAttachment` rows. **A handout's own
audience is the union of its live (unrevoked) reveals** (§3.8): the page's own
``audience_kind`` (usually ``gm``, since a handout starts as GM prep) says who
may *manage* it; a :class:`~app.models.shelf_reveal.ShelfReveal` naming the
page says who has actually been shown it, and that reveal's own audience —
not the page's — is what :func:`may_download` checks for anyone but a GM.

Taking a reveal back down (:func:`revoke_reveal`) narrows who can download the
file on the very next request — nothing is cached against the old audience —
but "anything he wrote about it stays his" (§2.10): this module never touches
anything a player wrote elsewhere.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.lore_entry import LoreAttachment, LoreEntry
from app.models.shelf_reveal import (
    REVEAL_KIND_HANDOUT,
    REVEAL_KIND_STAT_BLOCK,
    ShelfReveal,
    ShelfRevealAudiencePerson,
)
from app.services import files_service, image_service, wiki_audience
from app.services.audience_service import Audience, PeopleTable, Viewer, audience_of

logger = logging.getLogger(__name__)

#: For a future list-query reader (a "who has this been shown to" board that
#: wants one query rather than N): ``sql_can_see(..., people=_REVEAL_PEOPLE)``.
_REVEAL_PEOPLE = PeopleTable(model=ShelfRevealAudiencePerson, owner="reveal_id")


class HandoutError(ValueError):
    """A handout action that cannot be done as asked (422)."""


#: The words a stat block's live showing is listed with (lane 11 PR 12,
#: D206) — display only; what it *is* is ``kind``.
STAT_BLOCK_PIECE = "Stat block"


def _opens_the_page():
    """The reveals that open their page to their audience: all but a stat
    block's showing (``kind == 'stat_block'``), which is its block's party
    lines, frozen in ``player_text``, and opens **nothing else** — not the
    page, not its files, not the "shown to me" list — so a GM-only NPC's page
    stays the GMs'."""
    return ShelfReveal.kind != REVEAL_KIND_STAT_BLOCK


async def add_attachment(
    db: AsyncSession,
    entry: LoreEntry,
    data: bytes,
    *,
    created_by: uuid.UUID | None,
    source_url: str | None = None,
    fetched_at: datetime | None = None,
) -> LoreAttachment:
    """Validate and store *data* as a new attachment on *entry*. *source_url*
    and *fetched_at* are set when it was brought in from a web address (#1181)."""
    # Off the event loop: an image attachment is decoded, which blocks (#1078).
    kind, path, size, pages = await image_service.run_off_loop(
        files_service.save_attachment, data, entry.campaign_id
    )
    attachment = LoreAttachment(
        lore_entry_id=entry.id,
        kind=kind,
        path=path,
        bytes=size,
        pages=pages,
        created_by=created_by,
        source_url=source_url,
        fetched_at=fetched_at,
    )
    db.add(attachment)
    await db.flush()
    return attachment


async def list_attachments(
    db: AsyncSession, entry_id: uuid.UUID
) -> list[LoreAttachment]:
    rows = await db.execute(
        select(LoreAttachment)
        .where(LoreAttachment.lore_entry_id == entry_id)
        .order_by(LoreAttachment.created_at)
    )
    return list(rows.scalars().all())


async def _live_reveals(db: AsyncSession, entry_id: uuid.UUID) -> list[ShelfReveal]:
    rows = await db.execute(
        select(ShelfReveal)
        .options(selectinload(ShelfReveal.audience_people))
        .where(
            ShelfReveal.lore_entry_id == entry_id,
            ShelfReveal.revoked_at.is_(None),
            _opens_the_page(),
        )
    )
    return list(rows.scalars().all())


def _reveal_audience(reveal: ShelfReveal) -> Audience:
    return audience_of(
        reveal.audience_kind,
        reveal.audience_user_id,
        reveal.audience_people,
        party_id=reveal.audience_party_id,
    )


def reveal_visible_to(reveal: ShelfReveal, viewer: Viewer) -> bool:
    """Whether *viewer* may know this reveal happened — its title, that it
    was shown. A GM always may (D97). A handout reveal (``lore_entry_id``
    set) is then its own audience's alone, the same rule :func:`may_download`
    applies to the file. A shelf card's reveal has no audience of its own:
    it was always shown to the whole table (#245)."""
    if viewer.is_gm or reveal.lore_entry_id is None:
        return True
    return viewer.can_see(_reveal_audience(reveal))


async def may_download(
    db: AsyncSession,
    entry: LoreEntry,
    viewer: Viewer,
) -> bool:
    """Whether *viewer* may download a file on *entry* right now (W7).

    A GM always may (D97: nothing is hidden from the GMs). Anyone else needs
    either to be inside the page's own audience (a page narrower than the
    table that names them directly, e.g. ``mine``/``chosen``) or inside a
    **live** reveal naming this page — the file's real gate, since a handout
    usually starts life at ``gm`` and only a reveal opens it (§3.8).
    """
    if viewer.is_gm:
        return True
    if viewer.can_see(wiki_audience.page_audience(entry)):
        return True
    for reveal in await _live_reveals(db, entry.id):
        if reveal_visible_to(reveal, viewer):
            return True
    return False


async def create_reveal(
    db: AsyncSession,
    entry: LoreEntry,
    audience: Audience,
    *,
    revealed_by: uuid.UUID,
    session_id: uuid.UUID | None = None,
    piece_label: str | None = None,
    kind: str = REVEAL_KIND_HANDOUT,
) -> ShelfReveal:
    """Show *entry* (or one piece of it, IS-098) to *audience* (W8).

    *session_id* is optional (W8: a handout may be shown between sessions).
    Discord and the bell are the caller's job — see
    ``app.routers.campaigns`` and ``_dispatch_handout_discord`` — because
    this function has no request context to decide "and post it to
    Discord?" from.
    """
    reveal = ShelfReveal(
        session_id=session_id,
        lore_entry_id=entry.id,
        piece_label=piece_label,
        kind=kind,
        # What the people it is shown to call it: the row is read by the
        # table and posted to Discord, so an unidentified item goes by the
        # party's name (IS-122, #877).
        title=wiki_audience.table_title(entry),
        player_text="",
        targets=[],
        audience_kind=audience.kind,
        audience_user_id=audience.user_id,
        audience_party_id=audience.party_id,
        revealed_by=revealed_by,
    )
    # Always touched, even for an empty ``chosen``-less audience: an
    # untouched relationship on a freshly created row is not "loaded" the
    # way one just queried back would be, and reading it in async code
    # without awaiting a query raises MissingGreenlet.
    reveal.audience_people = []
    if audience.kind == "chosen":
        # Appended to the relationship, not a separate db.add: this keeps
        # reveal.audience_people correct in memory without a re-fetch, which
        # matters immediately below (Discord/DM dispatch reads it).
        for uid in audience.user_ids:
            reveal.audience_people.append(ShelfRevealAudiencePerson(user_id=uid))
        for cid in audience.character_ids:
            reveal.audience_people.append(ShelfRevealAudiencePerson(character_id=cid))
    db.add(reveal)
    await db.flush()
    return reveal


async def revoke_reveal(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    reveal_id: uuid.UUID,
    *,
    revoked_by: uuid.UUID | None = None,
) -> ShelfReveal | None:
    """Take a handout reveal back down (the Undo, §2.10; D157/D238, #896).

    Only *finding* the reveal is a handout's own — it has no session to check
    against, so it is checked against its page's campaign instead. What
    happens next is :func:`shelf_service.take_back`, the same path as a shelf
    card's take-back (O10): the campaign's other GMs are told (D238), the
    change is committed, and the bot deletes its channel post or every DM it
    sent (D157). Idempotent. Nothing a player wrote elsewhere about the
    handout is touched. ``None`` for a reveal that isn't a handout's, or
    isn't this campaign's.
    """
    reveal = (
        await db.execute(
            select(ShelfReveal)
            .options(selectinload(ShelfReveal.audience_people))
            .where(ShelfReveal.id == reveal_id)
        )
    ).scalar_one_or_none()
    if reveal is None or reveal.lore_entry_id is None:
        return None
    entry = await db.get(LoreEntry, reveal.lore_entry_id)
    if entry is None or entry.campaign_id != campaign_id:
        return None
    from app.services.shelf_service import take_back

    await take_back(
        db,
        campaign_id,
        reveal,
        subject_type="lore_entry",
        subject_id=entry.id,
        revoked_by=revoked_by,
    )
    return reveal


class NotSent(Exception):
    """Discord could not be told about a handout, so it was taken back."""

    def __init__(self) -> None:
        super().__init__(
            "Quest Board couldn't send this to Discord, so nothing was shown. "
            "Try again."
        )


async def check_can_show(
    db: AsyncSession,
    campaign,
    entry: LoreEntry,
    audience: Audience,
    *,
    discord: bool,
    attachment_id: uuid.UUID | None,
) -> None:
    """Everything that can refuse a handout, asked before any of it is saved: a
    refusal then always means nobody was shown anything (#1700).

    Raises :class:`HandoutError` when the file named isn't one of *entry*'s own
    (#1699), and when Discord was asked for and the campaign has no channel to
    post in. A chosen audience is sent direct messages, so it needs no channel.
    """
    if attachment_id is not None:
        attachment = await db.get(LoreAttachment, attachment_id)
        if attachment is None or attachment.lore_entry_id != entry.id:
            raise HandoutError("That file isn't one of this page's.")
    if discord and audience.kind in ("table", "party"):
        if not campaign.guild_id or not campaign.notification_channel_id:
            raise HandoutError(
                "This campaign has no Discord channel configured, so it "
                "cannot be posted there."
            )


async def dispatch_discord(
    db: AsyncSession,
    campaign,
    entry: LoreEntry,
    reveal: ShelfReveal,
    roster,
    *,
    attachment_id: uuid.UUID | None,
) -> None:
    """ "Post it in the campaign's Discord channel" (checked by default,
    §2.10) — or, for a reveal to named people, DM each of them the file
    instead of posting it to the channel ("a handout for one player is
    posted to them, not the channel", 6d:644).

    This is the explicit, one-time act the GM's checkbox triggers — separate
    from (and in addition to) the ordinary bell/notification-settings
    delivery every ``handout_shown`` row also gets through
    ``notification_service.notify_campaign``, which is gated by each
    person's own settings the way every other kind is. This is not: the GM
    asked for it once, for everyone the reveal names.

    :func:`check_can_show` has already found a channel for a table or a party.
    A chosen audience with nobody linked is silently a no-op: W8's bell
    reaches them.

    When the bot can't be told, the reveal is taken back and :class:`NotSent`
    raised. Taken back rather than deleted: if the event did get through, the
    bot reports its post against this reveal and is told to delete it.
    """
    try:
        await _tell_the_bot(db, campaign, entry, reveal, roster, attachment_id)
    except Exception as exc:
        logger.warning("A handout could not be sent to Discord", exc_info=True)
        reveal.revoked_at = datetime.now(timezone.utc)
        await db.commit()
        raise NotSent() from exc


async def _tell_the_bot(
    db: AsyncSession,
    campaign,
    entry: LoreEntry,
    reveal: ShelfReveal,
    roster,
    attachment_id: uuid.UUID | None,
) -> None:
    """One event: a post in the channel, or a message to each person chosen
    who has linked Discord.
    """
    from app.services.bot_pubsub import app_url_for, publish_bot_event_async

    url = app_url_for(f"/wiki/{entry.id}")
    extra = {
        # A channel post or a player's DM (a GM is never a recipient): the
        # name the table reads, never an unidentified item's own (#877).
        "title": wiki_audience.table_title(entry),
        "file_id": str(attachment_id) if attachment_id else None,
        # ``reveal.id`` exists before the INSERT (:func:`create_reveal`
        # flushes it), so it travels with the very first post. The bot
        # echoes it back on ``POST /api/bot/reveals/{id}/message`` for a
        # channel post, or ``.../dm-message`` once per DM, which is how
        # "take back" (D157, #896) later knows what to delete.
        "reveal_id": str(reveal.id),
    }
    if url:
        extra["url"] = url

    if reveal.audience_kind in ("table", "party"):
        await publish_bot_event_async(
            {
                "event_type": "handout_shown",
                "campaign_id": str(campaign.id),
                "guild_id": campaign.guild_id,
                "channel_id": campaign.notification_channel_id,
                "extra": {**extra, "to": "channel"},
            }
        )
        return

    from app.models.platform_link import PlatformLink, PlatformType

    audience = _reveal_audience(reveal)
    member_ids = roster.members_of(audience) - roster.gm_ids
    if not member_ids:
        return
    links = await db.execute(
        select(PlatformLink.platform_user_id).where(
            PlatformLink.user_id.in_(member_ids),
            PlatformLink.platform == PlatformType.discord,
            PlatformLink.verified_at.is_not(None),
        )
    )
    discord_ids = [row[0] for row in links.all()]
    if not discord_ids:
        return  # Nobody chosen is linked; the bell still reaches them (W8).
    await publish_bot_event_async(
        {
            "event_type": "handout_shown",
            "campaign_id": str(campaign.id),
            "guild_id": campaign.guild_id or "",
            "channel_id": "",
            "extra": {**extra, "to": discord_ids},
        }
    )


async def list_handout_reveals(
    db: AsyncSession, entry_id: uuid.UUID
) -> list[ShelfReveal]:
    """Every live reveal of this page, newest first — the GM's own "who has
    this been shown to" list."""
    rows = await db.execute(
        select(ShelfReveal)
        .options(selectinload(ShelfReveal.audience_people))
        .where(
            ShelfReveal.lore_entry_id == entry_id,
            ShelfReveal.revoked_at.is_(None),
        )
        .order_by(ShelfReveal.revealed_at.desc())
    )
    return list(rows.scalars().all())


# ── What a reveal opens to a player (#916) ─────────────────────────────────
#
# A live reveal whose audience covers the viewer lets her **read** that
# handout's page and list its files — and nothing else. It does not put the
# page in search, the wiki's lists, backlinks, Recent changes or History, and
# it never lets her write to it: those keep asking the page's own audience.
# The page is still rendered for her (``wiki_text.render_for``), so a GM
# block inside it is never sent. Taking the reveal back closes it again on
# the very next request, as it does the file.


async def revealed_to(db: AsyncSession, entry: LoreEntry, viewer: Viewer) -> bool:
    """Whether a live reveal of *entry* covers *viewer* (a player). A pending
    proposal is never opened this way; it is a GM's only."""
    if not viewer.is_member or entry.proposed_by_bot:
        return False
    return any(reveal_visible_to(r, viewer) for r in await _live_reveals(db, entry.id))


async def list_revealed_to(
    db: AsyncSession, campaign_id: uuid.UUID, viewer: Viewer
) -> list[tuple[ShelfReveal, LoreEntry]]:
    """Every live handout reveal in this campaign that covers *viewer*, with
    its page, newest first — "the handouts shown to me" (§3.8). A GM gets
    every one (D97)."""
    rows = await db.execute(
        select(ShelfReveal, LoreEntry)
        .join(LoreEntry, LoreEntry.id == ShelfReveal.lore_entry_id)
        .options(selectinload(ShelfReveal.audience_people))
        .where(
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.deleted_at.is_(None),
            LoreEntry.proposed_by_bot.is_(False),
            ShelfReveal.revoked_at.is_(None),
            _opens_the_page(),
        )
        .order_by(ShelfReveal.revealed_at.desc())
    )
    return [(r, e) for r, e in rows.all() if reveal_visible_to(r, viewer)]


async def attachments_by_entry(
    db: AsyncSession, entry_ids: set[uuid.UUID]
) -> dict[uuid.UUID, list[LoreAttachment]]:
    """Each page's attachments, in one query."""
    out: dict[uuid.UUID, list[LoreAttachment]] = {i: [] for i in entry_ids}
    if not entry_ids:
        return out
    rows = await db.execute(
        select(LoreAttachment)
        .where(LoreAttachment.lore_entry_id.in_(entry_ids))
        .order_by(LoreAttachment.created_at)
    )
    for a in rows.scalars().all():
        out[a.lore_entry_id].append(a)
    return out
