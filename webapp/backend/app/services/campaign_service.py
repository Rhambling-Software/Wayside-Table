"""Campaign business logic.

All functions take an AsyncSession and return plain Python / SQLAlchemy objects.
HTTP concerns (status codes, HTTPException) are handled in the router layer.
"""

import secrets
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.user import User
from app.schemas.campaign import (
    CampaignCreate,
    CampaignResponse,
    CampaignSummary,
    CampaignUpdate,
    MemberResponse,
    MemberUpdate,
)
from app.services import game_system_service


def to_campaign_response(campaign: Campaign) -> CampaignResponse:
    """Build a CampaignResponse, resolving the effective game-system display name.

    Requires `campaign.game_system_ref` to already be loaded (see
    `get_campaign` / `_reload_with_game_system`) — a lazy load here would
    fail in async context.
    """
    return CampaignResponse(
        id=campaign.id,
        name=campaign.name,
        game_system=game_system_service.resolve_effective_system_name(campaign),
        game_system_ref=game_system_service.build_game_system_ref(campaign),
        description=campaign.description,
        discord_webhook_url=campaign.discord_webhook_url,
        guild_id=campaign.guild_id,
        notification_channel_id=campaign.notification_channel_id,
        invite_code=campaign.invite_code,
        timezone=campaign.timezone,
        reminder_offsets_minutes=campaign.reminder_offsets_minutes,
        vote_notification_mode=campaign.vote_notification_mode,
        vote_auto_close_hours=campaign.vote_auto_close_hours,
        quorum_min_players=campaign.quorum_min_players,
        recap_email_enabled=campaign.recap_email_enabled,
        journal_entry_enabled=campaign.journal_entry_enabled,
        players_can_add_loot=campaign.players_can_add_loot,
        highlights_max_quotes=campaign.highlights_max_quotes,
        highlights_in_discord=campaign.highlights_in_discord,
        attendance_autofill=campaign.attendance_autofill,
        narrative_style=campaign.narrative_style,
        recap_in_reminder=campaign.recap_in_reminder,
        audio_retention_mode=campaign.audio_retention_mode,
        audio_retention_days=campaign.audio_retention_days,
        transcript_retention_mode=campaign.transcript_retention_mode,
        transcript_retention_months=campaign.transcript_retention_months,
        analytics_share_token=campaign.analytics_share_token,
        is_archived=campaign.is_archived,
        archived_at=campaign.archived_at,
        created_at=campaign.created_at,
    )


async def _reload_with_game_system(db: AsyncSession, campaign: Campaign) -> Campaign:
    """Re-fetch *campaign* with `game_system_ref` eagerly loaded.

    `db.commit()` + `db.refresh()` expires relationship attributes, and a
    subsequent lazy load would fail in async context — call this at the end
    of any mutating service function right before returning.
    """
    result = await db.execute(
        select(Campaign)
        .options(selectinload(Campaign.game_system_ref))
        .where(Campaign.id == campaign.id)
    )
    return result.scalar_one()


async def create_campaign(
    db: AsyncSession,
    creator: User,
    data: CampaignCreate,
) -> Campaign:
    """Create a campaign and add the creator as its first GM.

    Raises ValueError if `data.game_system_id` is set but does not resolve to
    a known, active game system.
    """
    await game_system_service.validate_game_system_id(db, data.game_system_id)
    campaign = Campaign(
        name=data.name,
        game_system=data.game_system,
        game_system_id=data.game_system_id,
        description=data.description,
        discord_webhook_url=data.discord_webhook_url,
        timezone=data.timezone,
        reminder_offsets_minutes=data.reminder_offsets_minutes,
        invite_code=secrets.token_urlsafe(8),
    )
    db.add(campaign)
    await db.flush()  # populate campaign.id before creating the member row

    db.add(
        CampaignMember(
            campaign_id=campaign.id,
            user_id=creator.id,
            role=MemberRole.gm,
        )
    )
    await db.commit()
    await db.refresh(campaign)
    return await _reload_with_game_system(db, campaign)


async def get_campaign(
    db: AsyncSession,
    campaign_id: uuid.UUID,
) -> Campaign | None:
    """Return a Campaign by its primary key, or None if not found.

    Eager-loads `game_system_ref` so callers can safely resolve the effective
    game-system display name without triggering a lazy load in async context.
    """
    result = await db.execute(
        select(Campaign)
        .options(selectinload(Campaign.game_system_ref))
        .where(Campaign.id == campaign_id)
    )
    return result.scalar_one_or_none()


async def list_user_campaigns(
    db: AsyncSession,
    user_id: uuid.UUID,
) -> list[CampaignSummary]:
    """Return all campaigns the user belongs to, with their role in each."""
    result = await db.execute(
        select(Campaign, CampaignMember.role)
        .options(selectinload(Campaign.game_system_ref))
        .join(CampaignMember, Campaign.id == CampaignMember.campaign_id)
        .where(CampaignMember.user_id == user_id)
        .order_by(Campaign.created_at.desc())
    )
    return [
        CampaignSummary(
            id=campaign.id,
            name=campaign.name,
            game_system=game_system_service.resolve_effective_system_name(campaign),
            game_system_ref=game_system_service.build_game_system_ref(campaign),
            description=campaign.description,
            is_archived=campaign.is_archived,
            archived_at=campaign.archived_at,
            created_at=campaign.created_at,
            my_role=role,
        )
        for campaign, role in result.all()
    ]


async def update_campaign(
    db: AsyncSession,
    campaign: Campaign,
    data: CampaignUpdate,
) -> Campaign:
    """Apply only the fields present in the PATCH body (partial update).

    Raises ValueError if `game_system_id` is present in the patch body but
    does not resolve to a known, active system. Setting it to null unlinks
    the campaign (the free-text `game_system` column is left untouched).
    """
    fields = data.model_dump(exclude_unset=True)

    if "game_system_id" in fields:
        new_game_system_id = fields.pop("game_system_id")
        await game_system_service.validate_game_system_id(db, new_game_system_id)
        campaign.game_system_id = new_game_system_id

    for field, value in fields.items():
        setattr(campaign, field, value)
    await db.commit()
    await db.refresh(campaign)
    return await _reload_with_game_system(db, campaign)


async def delete_campaign(db: AsyncSession, campaign: Campaign) -> None:
    """Delete a campaign and all its children (sessions, members) via CASCADE."""
    await db.delete(campaign)
    await db.commit()


async def archive_campaign(
    db: AsyncSession,
    campaign: Campaign,
) -> Campaign:
    """Soft-archive a campaign so it drops out of default active views."""
    if campaign.is_archived:
        raise ValueError("Campaign is already archived")
    campaign.is_archived = True
    campaign.archived_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(campaign)
    return await _reload_with_game_system(db, campaign)


async def restore_campaign(
    db: AsyncSession,
    campaign: Campaign,
) -> Campaign:
    """Restore an archived campaign back to the active lifecycle."""
    if not campaign.is_archived:
        raise ValueError("Campaign is not archived")
    campaign.is_archived = False
    campaign.archived_at = None
    await db.commit()
    await db.refresh(campaign)
    return await _reload_with_game_system(db, campaign)


async def join_campaign(
    db: AsyncSession,
    user: User,
    invite_code: str,
) -> Campaign:
    """Add user to a campaign as a player.  Raises ValueError for invalid states."""
    result = await db.execute(
        select(Campaign).where(Campaign.invite_code == invite_code)
    )
    campaign = result.scalar_one_or_none()
    if campaign is None:
        raise ValueError("Invalid invite code")
    if campaign.is_archived:
        raise ValueError("This campaign is archived and cannot accept new members")

    existing = await db.execute(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign.id,
            CampaignMember.user_id == user.id,
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise ValueError("You are already a member of this campaign")

    db.add(
        CampaignMember(
            campaign_id=campaign.id,
            user_id=user.id,
            role=MemberRole.player,
        )
    )
    await db.commit()
    await db.refresh(campaign)
    return await _reload_with_game_system(db, campaign)


async def regenerate_invite_code(
    db: AsyncSession,
    campaign: Campaign,
) -> Campaign:
    """Replace the existing invite code with a fresh one, invalidating the old one."""
    campaign.invite_code = secrets.token_urlsafe(8)
    await db.commit()
    await db.refresh(campaign)
    return await _reload_with_game_system(db, campaign)


async def add_member(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
) -> None:
    """Add a user to a campaign as a player (GM-initiated).  Raises ValueError for invalid states."""
    existing = await db.execute(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user_id,
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise ValueError("User is already a member of this campaign")

    db.add(
        CampaignMember(
            campaign_id=campaign_id,
            user_id=user_id,
            role=MemberRole.player,
        )
    )
    await db.commit()


async def search_non_members(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    query: str,
    limit: int = 10,
) -> list[User]:
    """Return users whose display name matches *query* and who are NOT already in the campaign."""
    from sqlalchemy import not_, or_

    pattern = f"%{query}%"
    result = await db.execute(
        select(User)
        .where(
            or_(
                User.display_name_override.ilike(pattern),
                User.display_name.ilike(pattern),
            ),
            # Never surface the reserved "Deleted user" tombstone (#117).
            User.is_system.is_(False),
            not_(
                User.id.in_(
                    select(CampaignMember.user_id).where(
                        CampaignMember.campaign_id == campaign_id
                    )
                )
            ),
        )
        .order_by(User.display_name)
        .limit(limit)
    )
    return list(result.scalars().all())


async def list_members(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    limit: int | None = None,
    offset: int = 0,
) -> list[MemberResponse]:
    """Return members of a campaign ordered by join date (oldest first).

    When *limit* is given the query is paginated; ``user_id`` is a stable
    tiebreaker so pages never overlap or shuffle.
    """
    query = (
        select(CampaignMember, User)
        .join(User, CampaignMember.user_id == User.id)
        .where(CampaignMember.campaign_id == campaign_id)
        .order_by(CampaignMember.joined_at, CampaignMember.user_id)
    )
    if limit is not None:
        query = query.limit(limit).offset(offset)
    result = await db.execute(query)
    return [
        MemberResponse(
            user_id=row.CampaignMember.user_id,
            display_name=row.User.effective_display_name,
            email=row.User.email,
            avatar_url=row.User.avatar_url,
            role=row.CampaignMember.role,
            character_name=row.CampaignMember.character_name,
            character_pronouns=row.CampaignMember.character_pronouns,
            character_lore_entry_id=row.CampaignMember.character_lore_entry_id,
            character_sheet_url=row.CampaignMember.character_sheet_url,
            character_sheet_notes=row.CampaignMember.character_sheet_notes,
            joined_at=row.CampaignMember.joined_at,
        )
        for row in result.all()
    ]


async def count_members(db: AsyncSession, campaign_id: uuid.UUID) -> int:
    """Return the total number of members in a campaign."""
    return int(
        await db.scalar(
            select(func.count())
            .select_from(CampaignMember)
            .where(CampaignMember.campaign_id == campaign_id)
        )
        or 0
    )


async def list_unlinked_members(
    db: AsyncSession,
    campaign_id: uuid.UUID,
):
    """Return imported member stubs for a campaign, with preserved lore ownership links."""
    from sqlalchemy.orm import selectinload
    from app.models.unlinked_member import UnlinkedMember
    from app.models.unlinked_lore_entry_owner import UnlinkedLoreEntryOwner

    result = await db.execute(
        select(UnlinkedMember)
        .options(
            selectinload(UnlinkedMember.lore_entry_owners).selectinload(
                UnlinkedLoreEntryOwner.lore_entry
            )
        )
        .where(UnlinkedMember.campaign_id == campaign_id)
        .order_by(UnlinkedMember.created_at, UnlinkedMember.display_name)
    )
    return list(result.scalars().all())


async def assign_unlinked_member(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    unlinked_member_id: uuid.UUID,
    user_id: uuid.UUID,
) -> CampaignMember:
    """Assign an imported member stub to a real user account."""
    from sqlalchemy.orm import selectinload
    from app.models.lore_entry import LoreEntryOwner, LoreType
    from app.models.unlinked_member import UnlinkedMember
    from app.models.unlinked_lore_entry_owner import UnlinkedLoreEntryOwner

    existing = await db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user_id,
        )
    )
    if existing is not None:
        raise ValueError("That user is already a member of this campaign")

    stub = await db.scalar(
        select(UnlinkedMember)
        .options(
            selectinload(UnlinkedMember.lore_entry_owners).selectinload(
                UnlinkedLoreEntryOwner.lore_entry
            )
        )
        .where(
            UnlinkedMember.id == unlinked_member_id,
            UnlinkedMember.campaign_id == campaign_id,
        )
    )
    if stub is None:
        raise ValueError("Imported member stub not found")

    character_lore_entry_id = stub.character_lore_entry_id
    if character_lore_entry_id is None and stub.character_name:
        normalized_character_name = stub.character_name.strip().casefold()
        for assignment in stub.lore_entry_owners:
            entry = assignment.lore_entry
            if (
                entry is not None
                and entry.entry_type == LoreType.player_character
                and entry.title.strip().casefold() == normalized_character_name
            ):
                character_lore_entry_id = entry.id
                break

    member = CampaignMember(
        campaign_id=campaign_id,
        user_id=user_id,
        role=stub.role,
        character_name=stub.character_name,
        character_pronouns=stub.character_pronouns,
        character_lore_entry_id=character_lore_entry_id,
        character_sheet_url=stub.character_sheet_url,
        character_sheet_notes=stub.character_sheet_notes,
        joined_at=stub.original_joined_at or datetime.now(timezone.utc),
    )
    db.add(member)
    await db.flush()

    for assignment in stub.lore_entry_owners:
        existing_owner = await db.scalar(
            select(LoreEntryOwner).where(
                LoreEntryOwner.lore_entry_id == assignment.lore_entry_id,
                LoreEntryOwner.user_id == user_id,
            )
        )
        if existing_owner is None:
            db.add(
                LoreEntryOwner(
                    lore_entry_id=assignment.lore_entry_id,
                    user_id=user_id,
                    owner_role=assignment.owner_role,
                )
            )
        elif existing_owner.owner_role != assignment.owner_role:
            if assignment.owner_role.value == "primary":
                existing_owner.owner_role = assignment.owner_role

    await db.delete(stub)
    await db.commit()
    await db.refresh(member)
    return member


async def _ensure_character_lore_link(
    db: AsyncSession,
    member: CampaignMember,
    actor_id: uuid.UUID | None,
) -> None:
    """Link or create a player-character lore entry for the member's current character."""
    from app.models.lore_entry import (
        LoreEntry,
        LoreEntryOwner,
        LoreEntryOwnerRole,
        LoreType,
    )

    character_name = (member.character_name or "").strip()
    if not character_name:
        return

    entry: LoreEntry | None = None
    if member.character_lore_entry_id is not None:
        entry = await db.get(LoreEntry, member.character_lore_entry_id)
        if entry is None:
            raise ValueError("Linked character wiki page was not found.")
        if entry.campaign_id != member.campaign_id:
            raise ValueError("Linked character wiki page must belong to this campaign.")
        if entry.entry_type != LoreType.player_character:
            raise ValueError(
                "Linked character wiki page must be a player-character entry."
            )

    if entry is None:
        existing = await db.scalar(
            select(LoreEntry).where(
                LoreEntry.campaign_id == member.campaign_id,
                LoreEntry.entry_type == LoreType.player_character,
                func.lower(LoreEntry.title) == character_name.lower(),
            )
        )
        entry = existing
        if entry is None:
            entry = LoreEntry(
                campaign_id=member.campaign_id,
                created_by=actor_id or member.user_id,
                entry_type=LoreType.player_character,
                title=character_name,
                pronouns=member.character_pronouns,
                body=f"{character_name} is a player character in the campaign.",
            )
            db.add(entry)
            await db.flush()
        elif not entry.pronouns and member.character_pronouns:
            entry.pronouns = member.character_pronouns

    member.character_lore_entry_id = entry.id

    owner = await db.scalar(
        select(LoreEntryOwner).where(
            LoreEntryOwner.lore_entry_id == entry.id,
            LoreEntryOwner.user_id == member.user_id,
        )
    )
    if owner is None:
        db.add(
            LoreEntryOwner(
                lore_entry_id=entry.id,
                user_id=member.user_id,
                owner_role=LoreEntryOwnerRole.primary,
            )
        )
    elif owner.owner_role != LoreEntryOwnerRole.primary:
        owner.owner_role = LoreEntryOwnerRole.primary


async def update_member(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    data: MemberUpdate,
    actor_id: uuid.UUID | None = None,
) -> CampaignMember | None:
    """Update a member's character name.  Returns None if the member doesn't exist."""
    result = await db.execute(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user_id,
        )
    )
    member = result.scalar_one_or_none()
    if member is None:
        return None
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(member, field, value)
    await _ensure_character_lore_link(db, member, actor_id=actor_id)
    await db.commit()
    await db.refresh(member)
    return member


async def leave_campaign(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
) -> None:
    """Allow a user to leave a campaign voluntarily.

    Raises ValueError if the user is not a member, or if they are the last GM
    (they must transfer the GM role or delete the campaign instead).
    """
    result = await db.execute(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user_id,
        )
    )
    member = result.scalar_one_or_none()
    if member is None:
        raise ValueError("You are not a member of this campaign")

    if member.role == MemberRole.gm:
        gm_count = await db.scalar(
            select(func.count()).where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.role == MemberRole.gm,
            )
        )
        if (gm_count or 0) <= 1:
            raise ValueError(
                "You are the last GM and cannot leave. "
                "Transfer the GM role to another member or delete the campaign."
            )

    await db.delete(member)
    await db.commit()


async def remove_member(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id_to_remove: uuid.UUID,
    requesting_user_id: uuid.UUID,
) -> None:
    """Remove a member from a campaign.  Raises ValueError for invalid operations."""
    if user_id_to_remove == requesting_user_id:
        raise ValueError("You cannot remove yourself from a campaign")

    # Prevent removing the last GM
    gm_count = await db.scalar(
        select(func.count()).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.role == MemberRole.gm,
        )
    )
    target = await db.execute(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user_id_to_remove,
        )
    )
    member = target.scalar_one_or_none()
    if member is None:
        raise ValueError("User is not a member of this campaign")

    if member.role == MemberRole.gm and (gm_count or 0) <= 1:
        raise ValueError("Cannot remove the last GM from a campaign")

    await db.delete(member)
    await db.commit()
