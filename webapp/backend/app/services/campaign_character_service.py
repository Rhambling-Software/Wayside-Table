"""Managing the characters a player runs in a campaign (#330).

The only place `campaign_characters` rows are written. `CampaignMember`'s
`character_name` / `character_pronouns` / `character_lore_entry_id` /
`character_sheet_url` / `character_sheet_notes` are read-only properties over the
active character, so a caller that wants to *change* one comes here.

Two invariants live here rather than in the callers:

* **At most one active character per member.** The partial unique index is the
  real enforcement; `set_active` exists so callers never have to know they must
  clear the old flag first, in the right order, or hit a constraint violation.
* **A named character has a wiki page.** `_ensure_lore_link` carries over the
  behaviour `campaign_service` had for the single inline character — creating or
  linking a `player_character` lore entry — now keyed per character rather than
  per member, so a player's second character gets its own page instead of
  overwriting the first one's.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import CampaignMember
from app.models.campaign_character import CampaignCharacter, SessionCharacterOverride


async def list_characters(
    db: AsyncSession, campaign_id: uuid.UUID, user_id: uuid.UUID
) -> list[CampaignCharacter]:
    """Every character for one membership, active first then by position."""
    rows = (
        (
            await db.execute(
                select(CampaignCharacter)
                .where(
                    CampaignCharacter.campaign_id == campaign_id,
                    CampaignCharacter.user_id == user_id,
                )
                .order_by(
                    CampaignCharacter.is_active.desc(),
                    CampaignCharacter.position,
                    CampaignCharacter.created_at,
                )
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


async def get_character(
    db: AsyncSession, character_id: uuid.UUID
) -> CampaignCharacter | None:
    return await db.get(CampaignCharacter, character_id)


async def create_character(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    name: str,
    pronouns: str | None = None,
    sheet_url: str | None = None,
    sheet_notes: str | None = None,
    lore_entry_id: uuid.UUID | None = None,
    make_active: bool | None = None,
    actor_id: uuid.UUID | None = None,
    link_lore: bool = True,
) -> CampaignCharacter:
    """Add a character to a membership.

    *make_active* defaults to "yes if this is their first character, otherwise
    no" — adding a sidekick should not silently reassign who the player is
    currently playing, but a member's first character must be active or every
    read path would see them as having none.

    *link_lore* creates or links the character's wiki page and makes this member
    its primary owner. Pass ``False`` when the caller is *restoring* recorded
    state rather than creating something new — claiming an import stub carries
    both the entry id and the exact ownership role the export recorded, and
    deriving them again would overwrite a recorded `secondary` with `primary`.
    """
    cleaned = (name or "").strip()
    if not cleaned:
        raise ValueError("A character needs a name.")

    existing = await list_characters(db, campaign_id, user_id)
    if any(c.name.strip().casefold() == cleaned.casefold() for c in existing):
        raise ValueError(f"This player already has a character called {cleaned}.")

    if make_active is None:
        make_active = not existing

    next_position = (
        max((c.position for c in existing), default=-1) + 1 if existing else 0
    )

    character = CampaignCharacter(
        campaign_id=campaign_id,
        user_id=user_id,
        name=cleaned,
        pronouns=pronouns,
        sheet_url=sheet_url,
        sheet_notes=sheet_notes,
        lore_entry_id=lore_entry_id,
        position=next_position,
        # Never insert a second active row — set_active below clears the old one
        # first, in the order the unique index requires.
        is_active=False,
    )
    db.add(character)
    await db.flush()

    if link_lore:
        await _ensure_lore_link(db, character, actor_id=actor_id)

    if make_active:
        await set_active(db, campaign_id, user_id, character.id)
    return character


async def update_character(
    db: AsyncSession,
    character: CampaignCharacter,
    *,
    fields: dict,
    actor_id: uuid.UUID | None = None,
) -> CampaignCharacter:
    """Apply a partial update. Only keys present in *fields* are touched."""
    if "name" in fields:
        cleaned = (fields["name"] or "").strip()
        if not cleaned:
            raise ValueError("A character needs a name.")
        siblings = await list_characters(db, character.campaign_id, character.user_id)
        if any(
            c.id != character.id and c.name.strip().casefold() == cleaned.casefold()
            for c in siblings
        ):
            raise ValueError(f"This player already has a character called {cleaned}.")
        character.name = cleaned

    for key in ("pronouns", "sheet_url", "sheet_notes", "lore_entry_id"):
        if key in fields:
            setattr(character, key, fields[key])

    await db.flush()
    await _ensure_lore_link(db, character, actor_id=actor_id)
    return character


async def delete_character(db: AsyncSession, character: CampaignCharacter) -> None:
    """Remove a character, promoting another to active if this one was.

    Leaving a membership with characters but none active would make
    `active_character` fall back to an arbitrary one, so the promotion is
    explicit here instead.
    """
    campaign_id, user_id = character.campaign_id, character.user_id
    was_active = character.is_active

    await db.delete(character)
    await db.flush()

    if was_active:
        remaining = await list_characters(db, campaign_id, user_id)
        if remaining:
            await set_active(db, campaign_id, user_id, remaining[0].id)


async def set_active(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    character_id: uuid.UUID,
) -> CampaignCharacter:
    """Make one character the active one, clearing whichever held it.

    The two steps are flushed separately and in this order on purpose: the
    partial unique index rejects two active rows, and Postgres checks it per
    statement, not at commit.
    """
    characters = await list_characters(db, campaign_id, user_id)
    target = next((c for c in characters if c.id == character_id), None)
    if target is None:
        raise ValueError("That character does not belong to this player.")

    for character in characters:
        if character.is_active and character.id != character_id:
            character.is_active = False
    await db.flush()

    target.is_active = True
    await db.flush()
    return target


async def apply_member_character_update(
    db: AsyncSession,
    member: CampaignMember,
    fields: dict,
    *,
    actor_id: uuid.UUID | None = None,
) -> None:
    """Route a legacy single-character `MemberUpdate` onto the active character.

    The `PATCH /campaigns/{id}/members/{user_id}` contract predates #330 and
    still speaks in `character_name` and friends. It keeps working: the fields
    land on the member's active character, creating one if they have none, and
    clearing the name deletes it. A GM who never opens the character list sees
    exactly the behaviour they had before.
    """
    mapping = {
        "character_name": "name",
        "character_pronouns": "pronouns",
        "character_sheet_url": "sheet_url",
        "character_sheet_notes": "sheet_notes",
        "character_lore_entry_id": "lore_entry_id",
    }
    incoming = {mapping[k]: v for k, v in fields.items() if k in mapping}
    if not incoming:
        return

    active = member.active_character

    if active is None:
        name = (incoming.get("name") or "").strip()
        if not name:
            # Nothing to hang the other fields on. Setting a sheet URL for a
            # character that does not exist is a no-op rather than an error,
            # which is what the inline columns did.
            return
        await create_character(
            db,
            member.campaign_id,
            member.user_id,
            name=name,
            pronouns=incoming.get("pronouns"),
            sheet_url=incoming.get("sheet_url"),
            sheet_notes=incoming.get("sheet_notes"),
            lore_entry_id=incoming.get("lore_entry_id"),
            make_active=True,
            actor_id=actor_id,
        )
    elif "name" in incoming and not (incoming["name"] or "").strip():
        # Clearing the name removed the character under the old columns; keep
        # that, rather than leaving a nameless row the legend would have to skip.
        await delete_character(db, active)
    else:
        await update_character(db, active, fields=incoming, actor_id=actor_id)

    await db.refresh(member, ["characters"])


# ── Per-session overrides ─────────────────────────────────────────────────────


async def set_session_override(
    db: AsyncSession,
    session_id: uuid.UUID,
    user_id: uuid.UUID,
    character_id: uuid.UUID | None,
    *,
    campaign_id: uuid.UUID | None = None,
) -> None:
    """Pin (or unpin) which character a member was running for one session.

    Passing ``None`` deletes the override, returning that session to whatever
    the member's active character is.
    """
    existing = await db.get(SessionCharacterOverride, (session_id, user_id))
    if character_id is None:
        if existing is not None:
            await db.delete(existing)
            await db.flush()
        return

    character = await db.get(CampaignCharacter, character_id)
    if (
        character is None
        or character.user_id != user_id
        or (campaign_id is not None and character.campaign_id != campaign_id)
    ):
        # Campaign-checked as well as owner-checked: a session belongs to one
        # campaign, and pinning a character from a different campaign the same
        # player happens to be in would attribute their lines to a party they
        # were not at that table with.
        raise ValueError("That character does not belong to this player.")

    if existing is None:
        db.add(
            SessionCharacterOverride(
                session_id=session_id, user_id=user_id, character_id=character_id
            )
        )
    else:
        existing.character_id = character_id
    await db.flush()


async def session_overrides(
    db: AsyncSession, session_id: uuid.UUID
) -> dict[uuid.UUID, CampaignCharacter]:
    """user_id → the character pinned for this session, for members that have one."""
    rows = (
        (
            await db.execute(
                select(SessionCharacterOverride, CampaignCharacter)
                .join(
                    CampaignCharacter,
                    CampaignCharacter.id == SessionCharacterOverride.character_id,
                )
                .where(SessionCharacterOverride.session_id == session_id)
            )
        )
        .tuples()
        .all()
    )
    return {override.user_id: character for override, character in rows}


# ── Wiki linkage ──────────────────────────────────────────────────────────────


async def _ensure_lore_link(
    db: AsyncSession,
    character: CampaignCharacter,
    actor_id: uuid.UUID | None,
) -> None:
    """Link or create the player-character wiki entry for this character.

    Carried over from `campaign_service._ensure_character_lore_link`, which did
    this for the one inline character. Keyed per character now, so a player's
    second character gets its own page rather than retitling the first's.
    """
    from app.models.lore_entry import (
        LoreEntry,
        LoreEntryOwner,
        LoreEntryOwnerRole,
        LoreType,
    )

    name = (character.name or "").strip()
    if not name:
        return

    entry: LoreEntry | None = None
    if character.lore_entry_id is not None:
        entry = await db.get(LoreEntry, character.lore_entry_id)
        if entry is None:
            raise ValueError("Linked character wiki page was not found.")
        if entry.campaign_id != character.campaign_id:
            raise ValueError("Linked character wiki page must belong to this campaign.")
        if entry.entry_type != LoreType.player_character:
            raise ValueError(
                "Linked character wiki page must be a player-character entry."
            )

    if entry is None:
        entry = await db.scalar(
            select(LoreEntry).where(
                LoreEntry.campaign_id == character.campaign_id,
                LoreEntry.entry_type == LoreType.player_character,
                func.lower(LoreEntry.title) == name.lower(),
                # Matching a trashed page would re-link and resurrect it (#408).
                LoreEntry.deleted_at.is_(None),
            )
        )
        if entry is None:
            entry = LoreEntry(
                campaign_id=character.campaign_id,
                created_by=actor_id or character.user_id,
                entry_type=LoreType.player_character,
                title=name,
                pronouns=character.pronouns,
                body=f"{name} is a player character in the campaign.",
            )
            db.add(entry)
            await db.flush()
        elif not entry.pronouns and character.pronouns:
            entry.pronouns = character.pronouns

    character.lore_entry_id = entry.id

    owner = await db.scalar(
        select(LoreEntryOwner).where(
            LoreEntryOwner.lore_entry_id == entry.id,
            LoreEntryOwner.user_id == character.user_id,
        )
    )
    if owner is None:
        db.add(
            LoreEntryOwner(
                lore_entry_id=entry.id,
                user_id=character.user_id,
                owner_role=LoreEntryOwnerRole.primary,
            )
        )
    elif owner.owner_role != LoreEntryOwnerRole.primary:
        owner.owner_role = LoreEntryOwnerRole.primary
    await db.flush()
