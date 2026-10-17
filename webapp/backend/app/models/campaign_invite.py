"""ORM models for campaign invites, their redemptions, and join requests (#643).

Replaces ``campaigns.invite_code``: one code per campaign that anyone could use
any number of times, for ever. An invite is now a row a GM issues, and it can
expire, run out, or be revoked. Every way in — the dashboard Join box, a
``/join/<code>`` link, and signing up through one — goes through
``invite_service.redeem_invite``, so the rules below are enforced in one place.

**Pending members are not members.** A person waiting for a GM's approval is a
``CampaignJoinRequest``, never a ``campaign_members`` row with a status.
Membership is checked in dozens of places (every authorisation dependency, the
export, the bot's speaker legend, …), and a pending row there would grant access
anywhere a status filter was forgotten. Nothing authorises anything by reading
this table, so it fails closed.

TEXT + CHECK rather than a PG enum for ``InviteRedemption.outcome``, per the
house rule — see :mod:`app.models.content_pack`.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.content_pack import _in_list

#: What a redemption did. ``joined`` added a player; ``requested`` queued a
#: join request because the campaign needs approval. Must match the CHECK in
#: migration ``d3e4f5a6b7c8`` — a test compares them.
REDEMPTION_OUTCOMES = ("joined", "requested")

#: The role an invite's holder is given on joining. ``player`` for every invite
#: a GM makes from the invites page; ``gm`` only on the invitations "Start a new
#: campaign from this one" makes for the source's GMs (#125, Q190), so they keep
#: the role they had. Must match the CHECK in migration ``a125c0b1e5e1``.
INVITED_ROLES = ("player", "gm")


class CampaignInvite(Base):
    """One invite link a GM issued for a campaign."""

    __tablename__ = "campaign_invites"
    __table_args__ = (
        # Named as the migration names it, so a create_all schema (the test
        # suite's) and a migrated one agree.
        UniqueConstraint("code", name="uq_campaign_invites_code"),
        CheckConstraint(
            "max_uses IS NULL OR max_uses > 0", name="ck_campaign_invites_max_uses"
        ),
        CheckConstraint("use_count >= 0", name="ck_campaign_invites_use_count"),
        CheckConstraint(
            _in_list("invited_role", INVITED_ROLES),
            name="ck_campaign_invites_invited_role",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Plaintext, deliberately (#643): a GM needs to copy a live link again, and
    # a database leak already exposes everything an invite would open. Expiry
    # is what bounds a leaked link, not hashing.
    code: Mapped[str] = mapped_column(Text, nullable=False)
    # Optional note for the GM's own list, e.g. "for Sam". Never shown to the
    # person holding the link.
    label: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # NULL means no expiry. The UI never offers that; the migration's backfill
    # never writes it either. It exists so the column says what it means.
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # NULL means unlimited.
    max_uses: Mapped[int | None] = mapped_column(Integer, nullable=True)
    use_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # What the holder becomes on joining (#125). Only the clone sets ``gm``.
    invited_role: Mapped[str] = mapped_column(
        Text, nullable=False, default="player", server_default="player"
    )


class InviteRedemption(Base):
    """The audit trail: which invite each person arrived through, and what it did."""

    __tablename__ = "invite_redemptions"
    __table_args__ = (
        CheckConstraint(
            _in_list("outcome", REDEMPTION_OUTCOMES),
            name="ck_invite_redemptions_outcome",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    invite_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_invites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    redeemed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    outcome: Mapped[str] = mapped_column(Text, nullable=False)


class CampaignJoinRequest(Base):
    """Someone waiting for a GM to let them into an approval-required campaign.

    Approving creates the ``campaign_members`` row and deletes this one;
    declining just deletes it. There is no "declined" state to filter on —
    see the module docstring for why this table stays out of membership.
    """

    __tablename__ = "campaign_join_requests"
    __table_args__ = (
        UniqueConstraint(
            "campaign_id",
            "user_id",
            name="uq_campaign_join_requests_campaign_user",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Which link they came through, so the GM can tell "for Sam" from a link
    # that went to the wrong chat. SET NULL: the request outlives nothing, but
    # it should not vanish because an invite row did.
    invite_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaign_invites.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
