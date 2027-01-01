"""Campaign ownership: roles, transfer offers, and admin recovery (#644).

**Ownership is a property of the campaign, not a role.** ``campaigns.owner_id``
names the one account accountable for it. The owner is always a member, as a
player or a GM, and owning grants no content access.

**Transfer needs acceptance.** The owner offers; the recipient accepts or
declines; the owner can cancel; an offer left alone expires. Until someone
accepts, nothing about the campaign changes. There is one code path for
self-hosted and hosted instances — hosted only adds a check at acceptance
(see ``accept_offer``).

**Expiry is lazy for writes, and in memory for reads.** An offer past
``expires_at`` is resolved as ``expired`` whenever it is acted on, by
``_expire_if_due``. Every function here that reads an open offer goes through
``get_open_offer`` so none can skip that step. A *read* (a GET, #1178) passes
``expire=False``: a stale offer is treated as gone, in memory, and nothing is
written. The resolution itself, and the owner's notification, happen in
``expire_due_offers``, which a Beat task runs every few minutes.

Nothing here commits. Each route commits once, after its audit entry, so a
change and its record land together or not at all.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.addons import policy
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_ownership_offer import CampaignOwnershipOffer
from app.models.server_ownership_offer import ServerOwnershipOffer
from app.models.user import TOMBSTONE_USER_ID, User
from app.services import audit_service

#: How long a recipient has to answer. Long enough to span a week between
#: sessions, which is when the question usually gets asked.
OFFER_TTL = timedelta(days=7)


class OwnershipError(ValueError):
    """A refusal the caller turns into a 4xx. ``status_code`` says which."""

    status_code = 400

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class OfferExpired(OwnershipError):
    """The offer ran out before it was answered. It has just been resolved as
    ``expired``, so the caller must still commit before refusing."""

    status_code = 409

    def __init__(self) -> None:
        super().__init__("This ownership offer has expired")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ── Reading an offer ──────────────────────────────────────────────────────────


async def _resolve(
    db: AsyncSession, offer: CampaignOwnershipOffer, outcome: str
) -> None:
    offer.resolved_at = _utcnow()
    offer.outcome = outcome
    await db.flush()

    # Every ending of an offer reaches here — accepted, declined, cancelled and
    # the lazy expiry — so this is the one place the owner has to be told
    # (#655). The recipient is ``from_user_id``, the person who made the offer,
    # not ``campaign.owner_id``: by the time an *accepted* offer resolves, the
    # campaign already belongs to somebody else, and it is the previous owner
    # who is waiting to hear.
    #
    # The actor is derived from the outcome rather than threaded through three
    # call sites: accepting and declining are the recipient's doing, and
    # cancelling is the owner's, which is what keeps an owner from being told
    # about the withdrawal they just made. An expiry has no actor, which is
    # exactly right — nobody did it.
    from app.models.notification import NotificationKind
    from app.services import notification_service

    actor_id = None
    if outcome in ("accepted", "declined"):
        actor_id = offer.to_user_id
    elif outcome == "cancelled":
        actor_id = offer.from_user_id

    await notification_service.notify(
        db,
        kind=NotificationKind.ownership_answered,
        subject_type="ownership_offer",
        subject_id=offer.id,
        recipients=[offer.from_user_id],
        campaign_id=offer.campaign_id,
        actor_id=actor_id,
    )


async def _expire_if_due(db: AsyncSession, offer: CampaignOwnershipOffer) -> bool:
    """Resolve *offer* as expired if its time is up. Returns whether it did."""
    if offer.resolved_at is None and offer.expires_at <= _utcnow():
        await _resolve(db, offer, "expired")
        return True
    return False


async def get_open_offer(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    lock: bool = False,
    expire: bool = True,
) -> CampaignOwnershipOffer | None:
    """The campaign's open offer, or None — treating a stale one as expired.

    With ``lock=True`` the row is taken ``FOR UPDATE`` and re-read, so a caller
    about to act on it (accept, decline, cancel) sees any resolution another
    transaction committed while it waited for the lock. Without
    ``populate_existing`` the session could hand back a copy it loaded earlier
    with ``resolved_at`` still NULL, and the lock would guard a stale read.

    An offer found past its expiry is resolved as ``expired`` here and None is
    returned; the caller must commit for that resolution to stick. With
    ``expire=False`` (a read-only caller) the stale offer is not resolved:
    None is returned and nothing is written.
    """
    stmt = select(CampaignOwnershipOffer).where(
        CampaignOwnershipOffer.campaign_id == campaign_id,
        CampaignOwnershipOffer.resolved_at.is_(None),
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    offer = await db.scalar(stmt)
    if offer is None:
        return None
    if not expire:
        return None if offer.expires_at <= _utcnow() else offer
    if await _expire_if_due(db, offer):
        return None
    return offer


async def _is_member(
    db: AsyncSession, campaign_id: uuid.UUID, user_id: uuid.UUID
) -> bool:
    return (
        await db.scalar(
            select(CampaignMember.user_id).where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.user_id == user_id,
            )
        )
    ) is not None


# ── The owner's side ──────────────────────────────────────────────────────────


async def create_offer(
    db: AsyncSession,
    campaign: Campaign,
    owner: User,
    to_user_id: uuid.UUID,
) -> CampaignOwnershipOffer:
    """Offer ownership of *campaign* to the member *to_user_id*.

    Refused if the recipient is not a member (400), is the owner already (400),
    or if an offer is already open (409) — the owner cancels that one first, so
    two people are never both holding a live offer to the same campaign.

    The "no open offer" read below is for the friendly message. The partial
    unique index is what actually holds the line when two requests race past
    that read; its violation is turned into the same 409.
    """
    if to_user_id == campaign.owner_id:
        raise OwnershipError("You already own this campaign")
    if not await _is_member(db, campaign.id, to_user_id):
        raise OwnershipError(
            "Ownership can only be offered to a member of this campaign"
        )
    if await get_open_offer(db, campaign.id) is not None:
        raise OwnershipError(
            "An ownership offer is already pending. Cancel it before making another.",
            status_code=409,
        )

    now = _utcnow()
    offer = CampaignOwnershipOffer(
        campaign_id=campaign.id,
        from_user_id=owner.id,
        to_user_id=to_user_id,
        # Python-side, so the response can carry both without a refresh.
        created_at=now,
        expires_at=now + OFFER_TTL,
    )
    try:
        async with db.begin_nested():
            db.add(offer)
            await db.flush()
    except IntegrityError:
        raise OwnershipError(
            "An ownership offer is already pending. Cancel it before making another.",
            status_code=409,
        )

    # Addressed to one person, so it does not go through the campaign's
    # audience: being offered a campaign is not news for the rest of the table
    # until somebody accepts (#655).
    from app.models.notification import NotificationKind
    from app.services import notification_service

    await notification_service.notify(
        db,
        kind=NotificationKind.ownership_offer,
        subject_type="ownership_offer",
        subject_id=offer.id,
        recipients=[to_user_id],
        campaign_id=campaign.id,
        actor_id=owner.id,
    )
    return offer


async def cancel_offer(db: AsyncSession, campaign: Campaign) -> CampaignOwnershipOffer:
    """The owner withdraws the open offer. 404 if there is none."""
    offer = await get_open_offer(db, campaign.id, lock=True)
    if offer is None:
        raise OwnershipError("There is no pending ownership offer", status_code=404)
    await _resolve(db, offer, "cancelled")
    return offer


async def cancel_offers_involving(
    db: AsyncSession, campaign_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    """Cancel an open offer to *user_id* when they stop being a member.

    Called when a member leaves or is removed. Accepting re-checks membership
    anyway, so this is not what keeps a departed member from taking ownership;
    it is what stops the owner's page saying an offer to them is still pending.
    """
    await db.execute(
        update(CampaignOwnershipOffer)
        .where(
            CampaignOwnershipOffer.campaign_id == campaign_id,
            CampaignOwnershipOffer.to_user_id == user_id,
            CampaignOwnershipOffer.resolved_at.is_(None),
        )
        .values(resolved_at=_utcnow(), outcome="cancelled")
        .execution_options(synchronize_session=False)
    )


# ── The recipient's side ──────────────────────────────────────────────────────


async def _recipients_open_offer(
    db: AsyncSession, campaign: Campaign, user: User
) -> CampaignOwnershipOffer:
    """The open offer, locked, if it is addressed to *user*; otherwise refuse.

    Checks expiry *before* treating a missing offer as "nothing to answer", so
    a recipient who clicks Accept a day late is told it expired rather than
    that it never existed.
    """
    stmt = (
        select(CampaignOwnershipOffer)
        .where(
            CampaignOwnershipOffer.campaign_id == campaign.id,
            CampaignOwnershipOffer.resolved_at.is_(None),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    offer = await db.scalar(stmt)
    if offer is None or offer.to_user_id != user.id:
        raise OwnershipError(
            "There is no pending ownership offer for you", status_code=404
        )
    if await _expire_if_due(db, offer):
        raise OfferExpired()
    return offer


async def accept_offer(
    db: AsyncSession, campaign: Campaign, user: User
) -> CampaignOwnershipOffer:
    """The recipient accepts: ``owner_id`` moves in this same transaction.

    The offer row is locked (``SELECT … FOR UPDATE``) and re-read, so of two
    accepts racing — a double click, two tabs — the second waits for the first
    to commit and then finds the offer already resolved. Without the lock both
    read it open and both "accept", writing two audit entries for one transfer.

    Refused, and the offer cancelled, if it is stale in a way expiry does not
    cover: the recipient is no longer a member, or the campaign's owner is no
    longer the person who made the offer (an admin reassigned it meanwhile).
    """
    offer = await _recipients_open_offer(db, campaign, user)

    if not await _is_member(db, campaign.id, user.id):
        await _resolve(db, offer, "cancelled")
        raise OwnershipError(
            "You are no longer a member of this campaign", status_code=409
        )
    if offer.from_user_id != campaign.owner_id:
        await _resolve(db, offer, "cancelled")
        raise OwnershipError(
            "This offer was made by someone who no longer owns the campaign",
            status_code=409,
        )

    if not campaign.is_archived:
        await policy.require(
            policy.Question(
                "campaign.activate",
                campaign_id=campaign.id,
                owner_id=user.id,
                actor_id=user.id,
            ),
            db,
        )

    campaign.owner_id = user.id
    await _resolve(db, offer, "accepted")
    return offer


async def decline_offer(
    db: AsyncSession, campaign: Campaign, user: User
) -> CampaignOwnershipOffer:
    """The recipient declines. The owner is unchanged."""
    offer = await _recipients_open_offer(db, campaign, user)
    await _resolve(db, offer, "declined")
    return offer


# ── Roles ─────────────────────────────────────────────────────────────────────


async def set_member_role(
    db: AsyncSession,
    campaign: Campaign,
    user_id: uuid.UUID,
    role: MemberRole,
    *,
    actor: User,
) -> tuple[CampaignMember, MemberRole]:
    """Make a member a GM or a player. Owner-only, enforced by the route.

    The owner may make themselves GM, or make anyone else a GM or a player —
    including demoting the last other GM, which leaves the campaign with no
    GM. **#644 deliberately allows that**: the owner *may* remove the last GM,
    a campaign with no GM is a legitimate state, and none of that is touched
    here.

    **One narrower case is guarded (D57, #729, `IS-383`):** the owner stepping
    *themselves* down from GM when no other member holds the role. Demoting
    someone else, leaving (even as the last GM, via
    `campaign_service.leave_campaign`), and the owner removing the last GM
    (via `campaign_service.remove_member`) are none of them this path and are
    unaffected — see `test_campaign_ownership.py` for a test of each. The
    guard exists so the owner can step back from running the table without
    ever leaving it with nobody running it at all; with another GM already in
    place, stepping down is unguarded, same as any other role change.

    Returns the member and their previous role; an unchanged role writes no
    audit entry, so the log records changes rather than button presses.
    """
    member = await db.get(CampaignMember, (campaign.id, user_id))
    if member is None:
        raise OwnershipError("User is not a member of this campaign", status_code=404)
    previous = member.role
    if (
        previous == MemberRole.gm
        and role != MemberRole.gm
        and user_id == actor.id
        and not await _other_member_is_gm(db, campaign.id, exclude_user_id=user_id)
    ):
        raise OwnershipError(
            "Make another member GM before you step down — a campaign needs "
            "someone else running it first."
        )
    if previous != role:
        member.role = role
        await db.flush()
        await audit_service.log_event(
            db,
            event="campaign.member.role_changed",
            description=(
                f"Member {user_id} changed from {previous.value} to {role.value} "
                f"in campaign {campaign.id}"
            ),
            actor_id=actor.id,
            campaign_id=campaign.id,
            target_type="member",
            target_id=str(user_id),
            context={"from": previous.value, "to": role.value},
        )
    return member, previous


async def campaign_has_gm(db: AsyncSession, campaign_id: uuid.UUID) -> bool:
    """Whether anyone holds the GM role (#644 allows nobody to)."""
    return (
        await db.scalar(
            select(CampaignMember.user_id)
            .where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.role == MemberRole.gm,
            )
            .limit(1)
        )
    ) is not None


async def _other_member_is_gm(
    db: AsyncSession, campaign_id: uuid.UUID, *, exclude_user_id: uuid.UUID
) -> bool:
    """Whether anyone *other than* `exclude_user_id` holds the GM role.

    Used only by the D57 step-down guard above — everywhere else, "does this
    campaign have a GM" is the unrestricted `campaign_has_gm`.
    """
    return (
        await db.scalar(
            select(CampaignMember.user_id)
            .where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.role == MemberRole.gm,
                CampaignMember.user_id != exclude_user_id,
            )
            .limit(1)
        )
    ) is not None


# ── Admin recovery ────────────────────────────────────────────────────────────


async def reassign_owner(
    db: AsyncSession,
    campaign: Campaign,
    new_owner_id: uuid.UUID,
    *,
    admin: User,
) -> uuid.UUID:
    """An instance admin hands ownership to a member, without an offer (#644).

    For an owner who has disappeared and so can neither transfer nor accept.
    The target must already be a member, so recovery can never make a stranger
    accountable for a group they are not in. Any open offer is cancelled: it
    was made by the previous owner, and letting it be accepted afterwards would
    undo the admin's decision. Returns the previous owner's id.
    """
    if not await _is_member(db, campaign.id, new_owner_id):
        raise OwnershipError("The new owner must be a member of this campaign")
    previous = campaign.owner_id
    await db.execute(
        update(CampaignOwnershipOffer)
        .where(
            CampaignOwnershipOffer.campaign_id == campaign.id,
            CampaignOwnershipOffer.resolved_at.is_(None),
        )
        .values(resolved_at=_utcnow(), outcome="cancelled")
        .execution_options(synchronize_session=False)
    )
    campaign.owner_id = new_owner_id
    await db.flush()
    await audit_service.log_event(
        db,
        event="campaign.owner.reassigned",
        description=(
            f"Admin reassigned ownership of campaign {campaign.id} "
            f"from {previous} to {new_owner_id}"
        ),
        actor_id=admin.id,
        campaign_id=campaign.id,
        target_type="campaign",
        target_id=str(campaign.id),
        context={"from_user_id": str(previous), "to_user_id": str(new_owner_id)},
    )

    # API-015: "Both are told" — the previous owner had no say in this (there
    # was no offer), and the new owner may not have asked for it either, so
    # both hear about it rather than only the one who benefits.
    from app.models.notification import NotificationKind
    from app.services import notification_service

    await notification_service.notify(
        db,
        kind=NotificationKind.campaign_handed_on,
        subject_type="campaign",
        subject_id=campaign.id,
        # A campaign deleted with its owner's account (#1872) had nobody to tell.
        recipients=[
            who for who in (previous, new_owner_id) if who != TOMBSTONE_USER_ID
        ],
        campaign_id=campaign.id,
        actor_id=admin.id,
    )
    return previous


async def get_owned_campaigns(
    db: AsyncSession, user_id: uuid.UUID
) -> list[tuple[uuid.UUID, str]]:
    """``(id, name)`` of every campaign *user_id* owns, trashed ones included.

    Trashed campaigns count: the row still exists, ``owner_id`` is ON DELETE
    RESTRICT, and leaving them out would turn a friendly 409 into an
    IntegrityError halfway through an account deletion.
    """
    rows = await db.execute(
        select(Campaign.id, Campaign.name)
        .where(Campaign.owner_id == user_id)
        .order_by(Campaign.name, Campaign.id)
    )
    return [(cid, name) for cid, name in rows.all()]


# ── The server's own owner (D68, IS-397, lane 9 A) ──────────────────────────
#
# Exactly one account (or none) may hold ``users.is_server_owner``, enforced
# by ``uq_users_one_server_owner``. Transfer works the same way a campaign's
# does — the owner offers, the recipient accepts or declines, the owner may
# withdraw, and an unanswered offer expires — except there is one offer for
# the whole server rather than one per campaign, so nothing here takes a
# campaign argument. ``ServerOwnershipOffer`` reuses ``OwnershipError`` and
# ``OfferExpired`` above; only the storage differs.


async def get_server_owner(db: AsyncSession) -> User | None:
    """The server's owner, or None if nobody holds it (e.g. no administrator
    has ever finished setup and the CLI has not run ``set_owner``)."""
    return await db.scalar(select(User).where(User.is_server_owner.is_(True)))


async def _resolve_server(
    db: AsyncSession, offer: ServerOwnershipOffer, outcome: str
) -> None:
    offer.resolved_at = _utcnow()
    offer.outcome = outcome
    await db.flush()

    from app.models.notification import NotificationKind
    from app.services import notification_service

    actor_id = None
    if outcome in ("accepted", "declined"):
        actor_id = offer.to_user_id
    elif outcome == "cancelled":
        actor_id = offer.from_user_id

    # Reuses the generic ``ownership_answered`` kind — ``subject_type`` is
    # what tells a server offer's resolution apart from a campaign's.
    await notification_service.notify(
        db,
        kind=NotificationKind.ownership_answered,
        subject_type="server_ownership_offer",
        subject_id=offer.id,
        recipients=[offer.from_user_id],
        actor_id=actor_id,
    )


async def _expire_server_offer_if_due(
    db: AsyncSession, offer: ServerOwnershipOffer
) -> bool:
    if offer.resolved_at is None and offer.expires_at <= _utcnow():
        await _resolve_server(db, offer, "expired")
        return True
    return False


async def get_open_server_offer(
    db: AsyncSession, *, lock: bool = False, expire: bool = True
) -> ServerOwnershipOffer | None:
    """The one open offer to hand on the server, or None — treating a stale
    one as expired. See ``get_open_offer`` above for the ``lock`` semantics;
    the caller must commit for a lazy expiry resolved here to stick. With
    ``expire=False`` a stale offer is treated as gone without being resolved."""
    stmt = select(ServerOwnershipOffer).where(
        ServerOwnershipOffer.resolved_at.is_(None)
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    offer = await db.scalar(stmt)
    if offer is None:
        return None
    if not expire:
        return None if offer.expires_at <= _utcnow() else offer
    if await _expire_server_offer_if_due(db, offer):
        return None
    return offer


async def expire_due_offers(db: AsyncSession) -> int:
    """Resolve every open campaign and server offer past its expiry (#1178).

    What a GET used to do on read. Idempotent: a resolved offer is no longer
    open. Commits once at the end; returns how many it resolved. An offer for a
    campaign in the trash waits, so nobody is told about a deleted campaign; the
    first run after a restore resolves it.
    """
    now = _utcnow()
    n = 0
    campaign_offers = await db.scalars(
        select(CampaignOwnershipOffer)
        .join(Campaign, Campaign.id == CampaignOwnershipOffer.campaign_id)
        .where(
            CampaignOwnershipOffer.resolved_at.is_(None),
            CampaignOwnershipOffer.expires_at <= now,
            Campaign.deleted_at.is_(None),
        )
    )
    for offer in list(campaign_offers):
        if await _expire_if_due(db, offer):
            n += 1
    server_offers = await db.scalars(
        select(ServerOwnershipOffer).where(
            ServerOwnershipOffer.resolved_at.is_(None),
            ServerOwnershipOffer.expires_at <= now,
        )
    )
    for offer in list(server_offers):
        if await _expire_server_offer_if_due(db, offer):
            n += 1
    if n:
        await db.commit()
    return n


async def create_server_offer(
    db: AsyncSession, owner: User, to_user_id: uuid.UUID
) -> ServerOwnershipOffer:
    """The server's owner offers it to another administrator.

    Refused if the recipient is not an administrator (400), is the owner
    already (400), or an offer is already open (409) — the owner cancels that
    one first.
    """
    if to_user_id == owner.id:
        raise OwnershipError("You already own this server")
    target = await db.get(User, to_user_id)
    if target is None or not target.is_admin:
        raise OwnershipError("The server can only be offered to an administrator")
    if await get_open_server_offer(db) is not None:
        raise OwnershipError(
            "A server ownership offer is already pending. Cancel it before "
            "making another.",
            status_code=409,
        )

    now = _utcnow()
    offer = ServerOwnershipOffer(
        from_user_id=owner.id,
        to_user_id=to_user_id,
        created_at=now,
        expires_at=now + OFFER_TTL,
    )
    try:
        async with db.begin_nested():
            db.add(offer)
            await db.flush()
    except IntegrityError:
        raise OwnershipError(
            "A server ownership offer is already pending. Cancel it before "
            "making another.",
            status_code=409,
        )

    from app.models.notification import NotificationKind
    from app.services import notification_service

    await notification_service.notify(
        db,
        kind=NotificationKind.server_ownership_offer,
        subject_type="server_ownership_offer",
        subject_id=offer.id,
        recipients=[to_user_id],
        actor_id=owner.id,
    )
    return offer


async def cancel_server_offer(db: AsyncSession, owner: User) -> ServerOwnershipOffer:
    """The owner withdraws the open offer. 404 if there is none, or if the
    open offer is not this owner's own (stale after a CLI ``set_owner``)."""
    offer = await get_open_server_offer(db, lock=True)
    if offer is None or offer.from_user_id != owner.id:
        raise OwnershipError(
            "There is no pending server ownership offer", status_code=404
        )
    await _resolve_server(db, offer, "cancelled")
    return offer


async def _recipients_open_server_offer(
    db: AsyncSession, user: User
) -> ServerOwnershipOffer:
    stmt = (
        select(ServerOwnershipOffer)
        .where(ServerOwnershipOffer.resolved_at.is_(None))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    offer = await db.scalar(stmt)
    if offer is None or offer.to_user_id != user.id:
        raise OwnershipError(
            "There is no pending server ownership offer for you",
            status_code=404,
        )
    if await _expire_server_offer_if_due(db, offer):
        raise OfferExpired()
    return offer


async def accept_server_offer(db: AsyncSession, user: User) -> ServerOwnershipOffer:
    """The recipient accepts: ``is_server_owner`` moves in this transaction.

    Refused, and the offer cancelled, if the recipient is no longer an
    administrator, or the offer was made by someone who is no longer the
    owner (the CLI's ``set_owner`` moved it meanwhile).
    """
    offer = await _recipients_open_server_offer(db, user)

    if not user.is_admin:
        await _resolve_server(db, offer, "cancelled")
        raise OwnershipError(
            "Only an administrator can own this server", status_code=409
        )
    current_owner = await get_server_owner(db)
    if current_owner is not None and current_owner.id != offer.from_user_id:
        await _resolve_server(db, offer, "cancelled")
        raise OwnershipError(
            "This offer was made by someone who no longer owns the server",
            status_code=409,
        )

    if current_owner is not None and current_owner.id != user.id:
        # Cleared and flushed on its own first: `uq_users_one_server_owner` is
        # a partial unique index, which Postgres checks row by row and cannot
        # defer, and a single flush writes both rows in primary-key order —
        # so whenever the new owner's id sorts first, the table would briefly
        # hold two owners and the handover would fail on the index.
        current_owner.is_server_owner = False
        await db.flush()
    user.is_server_owner = True
    await _resolve_server(db, offer, "accepted")
    return offer


async def decline_server_offer(db: AsyncSession, user: User) -> ServerOwnershipOffer:
    """The recipient declines. The owner is unchanged."""
    offer = await _recipients_open_server_offer(db, user)
    await _resolve_server(db, offer, "declined")
    return offer
