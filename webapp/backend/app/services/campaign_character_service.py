"""Managing the characters a player runs in a campaign (#330).

The only place `campaign_characters` rows are written. `CampaignMember`'s
`character_name` / `character_pronouns` / `character_lore_entry_id` /
`character_sheet_url` / `character_sheet_notes` are read-only properties over the
active character, so a caller that wants to *change* one comes here.

These invariants live here rather than in the callers:

* **At most one active character per member.** The partial unique index is the
  real enforcement; `set_active` exists so callers never have to know they must
  clear the old flag first, in the right order, or hit a constraint violation.
* **A named character has a wiki page.** `_ensure_lore_link` carries over the
  behaviour `campaign_service` had for the single inline character — creating or
  linking a `player_character` lore entry — now keyed per character rather than
  per member, so a player's second character gets its own page instead of
  overwriting the first one's.
* **A misspelling is not somebody else's name.** `heard_as` (#579) is applied to
  the transcript by whole word, so an entry that collides with a real character
  name would rewrite that character's lines rather than correct anybody's —
  `normalise_heard_as` and `_reject_alias_collisions` are what stop it, and they
  are here because the campaign is what has to be consulted to know.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.campaign import CampaignMember
from app.models.campaign_character import CampaignCharacter, SessionCharacterOverride
from app.models.lore_entry import LoreEntry
from app.services import member_lock


#: Most misspellings one character may be listed under (#579).
#:
#: A cap because the list is applied to every segment of every track: it is a
#: regex alternation, so its cost is real but small, and twenty is far past the
#: point where a GM is fixing a name and well before the point where they are
#: pasting a dictionary. A campaign that needs more than twenty has a
#: transcription problem this feature is the wrong shape for.
HEARD_AS_MAX_ENTRIES = 20

#: Longest single misspelling. Names, not sentences.
HEARD_AS_MAX_LENGTH = 50


def normalise_heard_as(values) -> list[str]:
    """Clean and check one character's "heard as" list, or raise ``ValueError``.

    The single implementation of the rules, called from three places that must
    not disagree: the request schema (which turns the error into a 422), this
    module's writes, and the alias map the transcription pipeline builds out of
    the stored rows. The last one matters — an alias is matched against the
    transcript by whole word, so a stored value with a stray space or an
    inconsistent case would silently never match anything, and the GM would see
    a feature that does nothing rather than an error.

    Whitespace is collapsed as well as trimmed, so "Vic  Toria" and "Vic Toria"
    are one alias and neither can be entered as the other. Duplicates are
    rejected rather than deduplicated: a GM typing the same misspelling twice
    means the list they are looking at is not the list they think it is.

    Case is preserved, not folded. Matching ignores case (Whisper decides
    capitalisation by sentence position, not by what it heard), so the stored
    spelling only ever has to be legible to the person who typed it.
    """
    if values is None:
        return []
    if isinstance(values, str) or not isinstance(values, (list, tuple)):
        raise ValueError("Heard-as aliases must be a list of names.")

    cleaned: list[str] = []
    seen: set[str] = set()
    for value in values:
        alias = " ".join(str(value or "").split())
        if not alias:
            raise ValueError("A heard-as alias cannot be blank.")
        if len(alias) > HEARD_AS_MAX_LENGTH:
            raise ValueError(
                f"Heard-as aliases can be at most {HEARD_AS_MAX_LENGTH} "
                f"characters: {alias[:HEARD_AS_MAX_LENGTH]}…"
            )
        if alias.casefold() in seen:
            raise ValueError(f"{alias} is listed twice.")
        seen.add(alias.casefold())
        cleaned.append(alias)

    if len(cleaned) > HEARD_AS_MAX_ENTRIES:
        raise ValueError(
            f"A character can be heard as at most {HEARD_AS_MAX_ENTRIES} "
            "other names."
        )
    return cleaned


async def _reject_alias_collisions(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    name: str,
    heard_as: list[str],
    character_id: uuid.UUID | None = None,
) -> None:
    """Refuse a misspelling that is really somebody's name.

    Two collisions, both of which would make the snap do harm rather than
    nothing:

    * **The character's own name.** Snapping "Viq" to "Viq" is a no-op that
      would still be counted on the run record, so the number would stop
      meaning "how often the transcriber got this wrong".
    * **Another character's name in this campaign.** A GM listing "Wyatt" as a
      misspelling of Idani is a typo, not a rule, and honouring it would rewrite
      every line that mentions Wyatt — including the beat evidence that decides
      whether a beat about Wyatt is supported. The transcript is the record of
      the session; a feature that quietly renames one player's character to
      another's is worse than the misspelling it was fixing.

    ``campaign_characters`` **and** the character names held on unclaimed
    ``unlinked_members`` stubs (#580). The stubs matter because an import turns
    a campaign's characters into stubs, and a stub is a character that has not
    happened yet: claiming it creates the row. Without them, an imported
    campaign could accept "Wyatt" as a misspelling of Idani while a stub called
    Wyatt was waiting to be claimed, and the alias map would then rewrite every
    line that mentions Wyatt — the exact harm this function exists to prevent,
    reached by a route that did not exist before stubs carried aliases.

    A stub's *own* aliases are deliberately not consulted. They cannot produce
    a snap until the stub is claimed, and that claim goes through this check.
    """
    if not heard_as:
        return

    own = (name or "").strip().casefold()
    for alias in heard_as:
        if alias.casefold() == own:
            raise ValueError(
                f"{alias} is this character's own name, not something it is "
                "misheard as."
            )

    rows = (
        await db.execute(
            select(CampaignCharacter.id, CampaignCharacter.name).where(
                CampaignCharacter.campaign_id == campaign_id
            )
        )
    ).all()
    others = {
        (other_name or "").strip().casefold(): other_name
        for other_id, other_name in rows
        if other_id != character_id
    }

    from app.models.unlinked_member import UnlinkedMember

    pending = (
        await db.execute(
            select(UnlinkedMember.character_name).where(
                UnlinkedMember.campaign_id == campaign_id,
                UnlinkedMember.character_name.is_not(None),
            )
        )
    ).all()
    for (stub_name,) in pending:
        key = (stub_name or "").strip().casefold()
        if key:
            others.setdefault(key, stub_name)
    for alias in heard_as:
        clash = others.get(alias.casefold())
        if clash is not None:
            raise ValueError(
                f"{alias} is already {clash}'s name in this campaign, so it "
                "cannot be a misspelling of another character."
            )


async def _reject_name_alias_collision(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    name: str,
    character_id: uuid.UUID | None = None,
) -> None:
    """Refuse a character name that another character is already heard as (#634).

    The reverse of ``_reject_alias_collisions``, which only looks at a *new
    alias*. Without this a campaign could hold Idani heard as "Wyatt" and then
    accept a character called Wyatt. Nothing is rewritten when that happens:
    ``vocabulary_service.build_alias_map`` drops an alias that is somebody's
    name. But it drops it silently, so the misspelling the GM listed for Idani
    stops being corrected and nothing says why. Refusing here is how the GM
    finds out, at the moment they can still choose a different name or take
    the alias off.

    A campaign already holding the collision needs nothing done to it, for the
    same reason: the alias is inert until one of the two is changed.

    Same comparison as the other direction: whitespace collapsed, case folded.
    The character's own aliases do not count (``character_id``), and only this
    campaign's characters are consulted. A stub's aliases are not consulted, for
    the reason given on ``_reject_alias_collisions``: they cannot snap anything
    until the stub is claimed, and the claim creates a character through here.
    """
    key = " ".join((name or "").split()).casefold()
    if not key:
        return
    rows = (
        await db.execute(
            select(
                CampaignCharacter.id,
                CampaignCharacter.name,
                CampaignCharacter.heard_as,
            ).where(CampaignCharacter.campaign_id == campaign_id)
        )
    ).all()
    for other_id, other_name, aliases in rows:
        if other_id == character_id:
            continue
        for alias in aliases or []:
            if " ".join(str(alias).split()).casefold() == key:
                raise ValueError(
                    f"{name.strip()} is already listed as a misspelling of "
                    f"{other_name}'s name in this campaign, so it cannot be "
                    "another character's name."
                )


async def _reject_taken_name(
    db: AsyncSession, character: CampaignCharacter, name: str
) -> None:
    """Refuse renaming a character to another player's character's name.

    Wiki text kept for one character is addressed by name, so it would name
    both, and the next rename could hand it to the other player (#1651).
    """
    from app.services import wiki_links

    if wiki_links.key(name) == wiki_links.key(character.name):
        return
    names = await db.scalars(
        select(CampaignCharacter.name).where(
            CampaignCharacter.campaign_id == character.campaign_id,
            CampaignCharacter.id != character.id,
        )
    )
    if any(wiki_links.key(n) == wiki_links.key(name) for n in names):
        raise ValueError(
            f"Another character in this campaign is already called {name}. "
            "Add something to tell them apart."
        )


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
    heard_as: list[str] | None = None,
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

    aliases = normalise_heard_as(heard_as)
    await _reject_alias_collisions(db, campaign_id, name=cleaned, heard_as=aliases)
    await _reject_name_alias_collision(db, campaign_id, name=cleaned)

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
        heard_as=aliases,
        lore_entry_id=lore_entry_id,
        position=next_position,
        # Never insert a second active row — set_active below clears the old one
        # first, in the order the unique index requires.
        is_active=False,
    )
    db.add(character)
    await db.flush()

    if link_lore:
        await _ensure_lore_link(
            db, character, actor_id=actor_id, page_chosen=lore_entry_id is not None
        )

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
        old_name = character.name
        if old_name != cleaned:
            # Only on a change, so a campaign already in the state #634 describes
            # can still edit its other fields.
            await _reject_name_alias_collision(
                db, character.campaign_id, name=cleaned, character_id=character.id
            )
            await _reject_taken_name(db, character, cleaned)
        character.name = cleaned
        if old_name != cleaned:
            # Blocks written ":::for <old name>" follow the character (lane 8).
            from app.services import wiki_links

            await wiki_links.rename_character_in_blocks(
                db, character.campaign_id, character.id, old_name, cleaned
            )

    if fields.get("heard_as") is not None:
        # Checked against the name this character will have when the update
        # lands, not the one it had when the request was written: renaming a
        # character and listing a misspelling in the same PATCH must not be able
        # to leave an alias pointing at its own name (#579).
        #
        # A null is "not changing this", not "clear it" — the column is NOT NULL
        # and `[]` already says the list is empty, so treating null as a clear
        # would only make it possible to wipe the list by accident.
        aliases = normalise_heard_as(fields["heard_as"])
        await _reject_alias_collisions(
            db,
            character.campaign_id,
            name=character.name,
            heard_as=aliases,
            character_id=character.id,
        )
        character.heard_as = aliases

    page_before = character.lore_entry_id
    for key in ("pronouns", "sheet_url", "sheet_notes", "lore_entry_id"):
        if key in fields:
            setattr(character, key, fields[key])

    await db.flush()
    await _ensure_lore_link(
        db,
        character,
        actor_id=actor_id,
        page_chosen=character.lore_entry_id != page_before,
    )
    return character


async def delete_character(db: AsyncSession, character: CampaignCharacter) -> None:
    """Remove a character, promoting another to active if this one was.

    Leaving a membership with characters but none active would make
    `active_character` fall back to an arbitrary one, so the promotion is
    explicit here instead.
    """
    campaign_id, user_id = character.campaign_id, character.user_id
    was_active = character.is_active

    from app.services import foundry_sheets, party_service

    party_id = await party_service.party_of(db, character.id) if was_active else None
    await foundry_sheets.erase_character_links(db, [character.id])
    await db.delete(character)
    await db.flush()

    if was_active:
        remaining = await list_characters(db, campaign_id, user_id)
        if remaining:
            await set_active(
                db, campaign_id, user_id, remaining[0].id, left_party=party_id
            )


async def set_active(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    character_id: uuid.UUID,
    *,
    left_party: uuid.UUID | None = None,
) -> CampaignCharacter:
    """Make one character the active one, clearing whichever held it.

    *left_party* is the party of the active one just deleted, which the new one
    takes its place in, as after a swap (D236).

    The two steps are flushed separately and in this order on purpose: the
    partial unique index rejects two active rows, and Postgres checks it per
    statement, not at commit.
    """
    await member_lock.lock(db, campaign_id, user_id)
    # Read again now that nobody else is changing them.
    await db.execute(
        select(CampaignCharacter)
        .where(
            CampaignCharacter.campaign_id == campaign_id,
            CampaignCharacter.user_id == user_id,
        )
        .execution_options(populate_existing=True)
    )
    characters = await list_characters(db, campaign_id, user_id)
    target = next((c for c in characters if c.id == character_id), None)
    if target is None:
        raise ValueError("That character doesn't belong to this player.")

    deactivated = []
    for character in characters:
        if character.is_active and character.id != character_id:
            character.is_active = False
            deactivated.append(character)
    await db.flush()

    target.is_active = True
    await db.flush()

    # The party's record follows a swap (lane 8 PR 3): the old character
    # leaves its party, the new one joins.
    from app.services import party_service

    await party_service.on_active_changed(
        db,
        campaign_id,
        activated=target,
        deactivated=deactivated,
        left_party=left_party,
    )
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
        raise ValueError("That character doesn't belong to this player.")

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


async def session_character_pins(
    db: AsyncSession, session_id: uuid.UUID, campaign_id: uuid.UUID
) -> list[dict]:
    """Who each member played at one session, and what they could have played.

    One entry per member with at least one character in the campaign, in the
    order the campaign's members were added: ``{user_id, character_id, pinned,
    characters}``. ``character_id`` is the pin when the session has one for
    them (``session_overrides``), otherwise their active character — the same
    answer the speaker legend reaches, so the Review page says what the
    recording will be attributed to (#730, IS-236).
    """
    pins = await session_overrides(db, session_id)
    members = (
        (
            await db.execute(
                select(CampaignMember.user_id)
                .where(CampaignMember.campaign_id == campaign_id)
                .order_by(CampaignMember.joined_at)
            )
        )
        .scalars()
        .all()
    )
    characters = (
        (
            await db.execute(
                select(CampaignCharacter)
                .where(CampaignCharacter.campaign_id == campaign_id)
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
    by_member: dict[uuid.UUID, list[CampaignCharacter]] = {}
    for character in characters:
        by_member.setdefault(character.user_id, []).append(character)

    out: list[dict] = []
    for user_id in members:
        own = by_member.get(user_id)
        if not own:
            continue
        pin = pins.get(user_id)
        active = next((c for c in own if c.is_active), None)
        current = pin or active
        out.append(
            {
                "user_id": user_id,
                "character_id": current.id if current else None,
                "pinned": pin is not None,
                "characters": [
                    {
                        "id": c.id,
                        "name": c.name,
                        "pronouns": c.pronouns,
                        "is_active": c.is_active,
                    }
                    for c in own
                ],
            }
        )
    return out


# ── Wiki linkage ──────────────────────────────────────────────────────────────


async def _page_to_adopt(
    db: AsyncSession,
    character: CampaignCharacter,
    name: str,
    actor_id: uuid.UUID | None,
) -> LoreEntry | None:
    """The page already waiting under this character's name, if it is free.

    Linking makes the player the page's owner, so a name is only enough for a
    page that belongs to nobody else: no other owner, nobody else's character,
    no imported player still to be claimed, and nothing the actor couldn't
    open themselves. A GM who means one of the others picks the page.
    """
    from app.models.lore_entry import LoreEntryOwner, LoreType
    from app.models.unlinked_lore_entry_owner import UnlinkedLoreEntryOwner
    from app.models.unlinked_member import UnlinkedMember
    from app.services import audience_service
    from app.services.wiki_audience import page_audience

    taken = (
        select(LoreEntryOwner.lore_entry_id)
        .where(
            LoreEntryOwner.lore_entry_id == LoreEntry.id,
            LoreEntryOwner.user_id != character.user_id,
        )
        .exists(),
        select(CampaignCharacter.id)
        .where(
            CampaignCharacter.lore_entry_id == LoreEntry.id,
            CampaignCharacter.id != character.id,
        )
        .exists(),
        select(UnlinkedLoreEntryOwner.lore_entry_id)
        .where(UnlinkedLoreEntryOwner.lore_entry_id == LoreEntry.id)
        .exists(),
        select(UnlinkedMember.id)
        .where(UnlinkedMember.character_lore_entry_id == LoreEntry.id)
        .exists(),
    )
    pages = (
        await db.scalars(
            select(LoreEntry)
            .where(
                LoreEntry.campaign_id == character.campaign_id,
                LoreEntry.entry_type == LoreType.player_character,
                func.lower(LoreEntry.title) == name.lower(),
                # Matching a trashed page would re-link and resurrect it (#408).
                LoreEntry.deleted_at.is_(None),
                *(~t for t in taken),
            )
            .options(selectinload(LoreEntry.audience_people))
            .order_by(LoreEntry.created_at)
        )
    ).all()
    if not pages or actor_id is None:
        return pages[0] if pages else None
    roster = await audience_service.load_roster(db, character.campaign_id)
    viewer = roster.viewer(actor_id)
    return next((p for p in pages if viewer.can_see(page_audience(p))), None)


async def _ensure_lore_link(
    db: AsyncSession,
    character: CampaignCharacter,
    actor_id: uuid.UUID | None,
    *,
    page_chosen: bool = False,
) -> None:
    """Link or create the player-character wiki entry for this character.

    Carried over from `campaign_service._ensure_character_lore_link`, which did
    this for the one inline character. Keyed per character now, so a player's
    second character gets its own page rather than retitling the first's.

    A free page with the character's name is adopted (``_page_to_adopt``), and
    linking makes the player its owner.

    *page_chosen* says this change is what set the page, so one in the trash is
    refused. A character whose page was thrown away later can still be edited.
    """
    from app.models.lore_entry import (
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
        if page_chosen and entry.deleted_at is not None:
            raise ValueError(
                "That wiki page is in the trash. Restore it first, or choose another."
            )

    if entry is None:
        entry = await _page_to_adopt(db, character, name, actor_id)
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
            # A link to this name written before the page existed finds it.
            from app.services import wiki_links

            await wiki_links.relink(db, character.campaign_id)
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
