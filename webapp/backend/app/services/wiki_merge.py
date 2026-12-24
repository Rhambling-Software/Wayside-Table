"""Merging two pages into one (lane 8 PR 2b, #734, IS-060).

Reached from Wiki health's "Merge or Keep both" on a possible duplicate.
*target* keeps its id and its title. Everything in the campaign that points at
*source* points at *target* afterwards: its other names, links, relationships,
references, files, threads, map markers, sheet, quest, party and treasure
records, and so on. *source* becomes a trashed page whose title is another name
of *target*, so an old address, a bookmark or a Discord message naming it still
finds the merged page.

A trashed page is deleted for good after its grace, and the database then
deletes (or blanks) whatever still points at it. So what is left behind here is
lost later, not now (#1594). ``tests/wiki/test_merge_covers_every_table.py``
fails when a new table references a page and nobody has decided what a merge
does with it.

What stays on *source*, on purpose: its versions, its audience, its feed events
and its own GM draft are about that page and nothing else. Its text is folded
in by the reviewed draft; its infobox facts, timeline and picture are not.

Some merges are refused (:func:`merge_blocker`), because they would show
somebody a page they can't read or lose one of two things a page has one of.

The GM's route is the existing LLM-merge draft
(:func:`app.services.draft_service.start_merge_draft`): the two bodies are
folded together for review like a bot's duplicate proposal, and approving it
(:func:`app.services.draft_service.approve_draft`) calls :func:`merge_pages`
once the reviewed text is written, distinguishing this from a bot's own
duplicate (which is deleted outright, never merged as a page) by
``proposed_by_bot`` on the *source* row.

Nothing here commits: the caller's transaction (``approve_draft``'s) covers
it, so a merge and the draft's own body write land together or not at all.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from typing import Iterable

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign_character import CampaignCharacter
from app.models.discussion import DiscussionPost, DiscussionThread
from app.models.fact_suggestion import PENDING, FactSuggestion
from app.models.loot import LootEntry
from app.models.lore_entry import (
    FORMER_KIND,
    LoreAttachment,
    LoreEntry,
    LoreEntryAlias,
    LoreEntryOwner,
    LoreEntryOwnerRole,
    LoreLink,
    LoreNameTarget,
    LoreReference,
    LoreRelationship,
    LoreSessionAppearance,
)
from app.models.lore_entry_draft import LoreEntryDraft
from app.models.lore_personal_note import LorePersonalNote
from app.models.map import MapMarker
from app.models.party import LootCustody, Party, PartyMember, ReputationChange
from app.models.plot_thread import PlotThread
from app.models.prep_item import PrepItem
from app.models.quest import QuestDetails, QuestObjective
from app.models.sheet import CharacterSheet
from app.models.shelf_card import ShelfCard
from app.models.shelf_pin import ShelfPin
from app.models.shelf_reveal import ShelfReveal
from app.models.unlinked_lore_entry_owner import UnlinkedLoreEntryOwner
from app.models.unlinked_member import UnlinkedMember
from app.services import shelf_service, wiki_audience, wiki_feed, wiki_links
from app.services.audience_service import (
    AUDIENCE_GM,
    AUDIENCE_PARTY,
    AUDIENCE_TABLE,
    Audience,
    Roster,
    load_roster,
)

#: Every column that is simply re-pointed from *source* to *target*: no unique
#: rule can clash, and the row means the same thing about the merged page.
REPOINTED = (
    CampaignCharacter.lore_entry_id,
    CharacterSheet.lore_entry_id,
    DiscussionPost.canon_lore_entry_id,
    DiscussionThread.lore_entry_id,
    LootCustody.lore_entry_id,
    LootCustody.from_entry_id,
    LootCustody.to_entry_id,
    LootEntry.holder_entry_id,
    LootEntry.lore_entry_id,
    LoreAttachment.lore_entry_id,
    LoreEntry.proposed_for_entry_id,
    LoreLink.from_entry_id,
    LoreLink.to_entry_id,
    LoreNameTarget.lore_entry_id,
    LoreReference.lore_entry_id,
    LoreRelationship.from_entry_id,
    LoreRelationship.to_entry_id,
    MapMarker.lore_entry_id,
    MapMarker.org_entry_id,
    Party.lore_entry_id,
    Party.home_entry_id,
    PartyMember.place_entry_id,
    PlotThread.linked_lore_entry_id,
    PrepItem.lore_entry_id,
    QuestDetails.giver_entry_id,
    ReputationChange.org_entry_id,
    ShelfPin.lore_entry_id,
    ShelfReveal.lore_entry_id,
    UnlinkedMember.character_lore_entry_id,
)


class MergeRefused(Exception):
    """These two pages can't be merged as they are. The text says what to
    change first."""


def _covered(inner: Audience, outers: Iterable[Audience], roster: Roster) -> bool:
    """Whether everyone *inner* reaches is reached by one of *outers*. A table
    or party audience is compared by what it is, not by who is in it today:
    somebody who joins tomorrow must not gain a page by it."""

    def key(audience: Audience) -> Audience:
        if audience.kind == AUDIENCE_PARTY and audience.party_id is None:
            return Audience(AUDIENCE_PARTY, party_id=roster.main_party_id)
        return audience

    outers = [key(o) for o in outers]
    inner = key(inner)
    if inner.kind == AUDIENCE_GM or inner in outers:
        return True
    if any(o.kind == AUDIENCE_TABLE for o in outers):
        return True
    if inner.kind in (AUDIENCE_TABLE, AUDIENCE_PARTY):
        return False
    reached: set[uuid.UUID] = set()
    for outer in outers:
        reached |= roster.members_of(outer)
    return roster.members_of(inner) <= reached


async def _players(
    db: AsyncSession, entry_id: uuid.UUID
) -> tuple[set[uuid.UUID], set[uuid.UUID]]:
    """A page's primary owners, and whoever plays the character it is about,
    those who haven't joined since an import too. The owners read its "player
    private" facts, and only the players its sheet's private fields
    (``Roster.plays_page``)."""
    owners: set[uuid.UUID] = set()
    for model, person in (
        (LoreEntryOwner, LoreEntryOwner.user_id),
        (UnlinkedLoreEntryOwner, UnlinkedLoreEntryOwner.unlinked_member_id),
    ):
        owners.update(
            await db.scalars(
                select(person).where(
                    model.lore_entry_id == entry_id,
                    model.owner_role == LoreEntryOwnerRole.primary,
                )
            )
        )
    players: set[uuid.UUID] = set()
    for person, page in (
        (CampaignCharacter.user_id, CampaignCharacter.lore_entry_id),
        (UnlinkedMember.id, UnlinkedMember.character_lore_entry_id),
    ):
        players.update(await db.scalars(select(person).where(page == entry_id)))
    return owners, players - {None}


async def merge_blocker(
    db: AsyncSession, *, target: LoreEntry, source: LoreEntry
) -> str | None:
    """Why *source* can't be merged into *target* now, in words for the GM, or
    ``None``. Asked when the draft is started and again when it is approved."""
    from app.services import handout_service

    names = {"source": source.title, "target": target.title}
    if source.deleted_at is not None:
        return (
            "{source} is in the bin. Restore it, then approve this draft, "
            "or discard the draft."
        ).format(**names)

    # Who reads what. Files, notes, threads and names move to the target's
    # readers, and what was shown of the source opens the target.
    roster = await load_roster(db, target.campaign_id)
    pages = await wiki_audience.page_audiences(db, [target.id, source.id])
    shown = {
        page.id: [
            handout_service._reveal_audience(r)
            for r in await handout_service._live_reveals(db, page.id)
        ]
        for page in (target, source)
    }
    source_readers = [pages[source.id], *shown[source.id]]
    target_readers = [pages[target.id], *shown[target.id]]
    same_first = " Give both pages the same audience first, then merge them."
    if not all(_covered(a, source_readers, roster) for a in target_readers):
        return (
            "Not everyone who can read {target} can read {source}." + same_first
        ).format(**names)
    if not all(_covered(a, target_readers, roster) for a in shown[source.id]):
        return (
            "{source} has been shown to someone who can’t read {target}." + same_first
        ).format(**names)

    # A page's players read what was kept for its player: old "player private"
    # facts, and the sheet's own private fields. Afterwards both pages' players
    # read the target's, and the source's sheet, which moves to it.
    sheets = set(
        await db.scalars(
            select(CharacterSheet.lore_entry_id).where(
                CharacterSheet.lore_entry_id.in_([target.id, source.id])
            )
        )
    )
    source_owners, source_players = await _players(db, source.id)
    target_owners, target_players = await _players(db, target.id)
    kept_private = any(
        not isinstance(item.get("audience"), dict)
        and item.get("visibility") == "player_private"
        for item in (target.sidebar_fields or []) + (target.timeline_events or [])
    )
    if (
        (source_owners and target_owners and source_owners != target_owners)
        or (kept_private and source_owners - target_owners)
        or (target.id in sheets and source_players - target_players)
        or (source.id in sheets and target_players - source_players)
    ):
        return (
            "{source} and {target} don’t have the same player, and one may hold "
            "something only its own player can read. Give both pages the same "
            "owner and character first, then merge them."
        ).format(**names)

    if len(sheets) == 2:
        return (
            "{source} and {target} both have a character sheet, and a page can "
            "only have one. Remove one of the sheets first, then merge them."
        ).format(**names)

    if await db.scalar(
        select(LoreEntryDraft.id)
        .where(
            LoreEntryDraft.lore_entry_id == source.id,
            LoreEntryDraft.suggested_by.is_not(None),
        )
        .limit(1)
    ):
        return (
            "A player’s suggestion is waiting on {source}. Accept it or turn it "
            "down first, then merge them."
        ).format(**names)
    return None


async def _repoint(
    db: AsyncSession, column, source_id: uuid.UUID, target_id: uuid.UUID, *where
) -> None:
    await db.execute(
        update(column.class_)
        .where(column == source_id, *where)
        .values({column.key: target_id})
        .execution_options(synchronize_session=False)
    )


async def _move_party_places(
    db: AsyncSession, target_id: uuid.UUID, source_id: uuid.UUID
) -> None:
    """A page travels with one party at a time. If both do, the merged page
    stays where *target* is and *source*'s place becomes history; in the same
    party they are one member, who joined when the first of them did."""
    current = {
        row.lore_entry_id: row
        for row in (
            await db.execute(
                select(PartyMember).where(
                    PartyMember.lore_entry_id.in_([target_id, source_id]),
                    PartyMember.left_at.is_(None),
                )
            )
        ).scalars()
    }
    theirs, ours = current.get(source_id), current.get(target_id)
    if theirs is not None and ours is not None:
        if theirs.party_id == ours.party_id:
            await db.delete(max(theirs, ours, key=lambda m: m.joined_at))
        else:
            theirs.left_at = datetime.now(timezone.utc)
            theirs.left_reason = "left"
        await db.flush()
    await _repoint(db, PartyMember.lore_entry_id, source_id, target_id)


async def _move_fact_suggestions(
    db: AsyncSession, target_id: uuid.UUID, source_id: uuid.UUID
) -> None:
    """One waiting suggestion per session and fact: *target*'s is kept."""
    waiting = select(FactSuggestion.session_id, func.lower(FactSuggestion.label)).where(
        FactSuggestion.lore_entry_id == target_id, FactSuggestion.status == PENDING
    )
    taken = {tuple(row) for row in (await db.execute(waiting)).all()}
    for row in (
        await db.execute(
            select(
                FactSuggestion.id,
                FactSuggestion.session_id,
                func.lower(FactSuggestion.label),
            ).where(
                FactSuggestion.lore_entry_id == source_id,
                FactSuggestion.status == PENDING,
            )
        )
    ).all():
        if (row[1], row[2]) in taken:
            await db.execute(
                delete(FactSuggestion)
                .where(FactSuggestion.id == row[0])
                .execution_options(synchronize_session=False)
            )
    await _repoint(db, FactSuggestion.lore_entry_id, source_id, target_id)


async def _move_shelf_cards(
    db: AsyncSession, target_id: uuid.UUID, source_id: uuid.UUID
) -> None:
    """One card per page and session: *target*'s is kept, with what was shown
    from the other and the GM's notes on it."""
    ours = {
        card.session_id: card
        for card in (
            await db.execute(
                select(ShelfCard).where(ShelfCard.lore_entry_id == target_id)
            )
        ).scalars()
    }
    for card in (
        await db.execute(select(ShelfCard).where(ShelfCard.lore_entry_id == source_id))
    ).scalars():
        kept = ours.get(card.session_id)
        if kept is None:
            card.lore_entry_id = target_id
            continue
        if card.tonight_notes and card.notes_harvested_at is None:
            if kept.tonight_notes and kept.notes_harvested_at is None:
                kept.tonight_notes += "\n\n" + card.tonight_notes
            else:
                kept.tonight_notes = card.tonight_notes
                kept.notes_harvested_at = None
        if kept.resources is None:
            # Hit points and the like, when only the other page had a sheet.
            kept.resources = card.resources
        if card.removed_at is None:
            if kept.removed_at is not None:
                shelf_service.put_back(kept)
        elif not card.off_with_pin:
            # The GM took the other one off, so a pin doesn't bring this back.
            kept.off_with_pin = False
        await _repoint(db, ShelfReveal.shelf_card_id, card.id, kept.id)
        await db.delete(card)
    await db.flush()


async def _move_quest(
    db: AsyncSession, target_id: uuid.UUID, source_id: uuid.UUID
) -> None:
    """A page is one quest at most. *target*'s own details win; *source*'s
    fill what is empty, and its objectives come after *target*'s."""
    theirs = await db.get(QuestDetails, source_id)
    if theirs is None:
        return
    fill = (
        "arc_id",
        "giver_entry_id",
        "giver_note",
        "reward",
        "started_session_id",
        "ended_session_id",
        "posted_by_user_id",
        "legacy_plot_thread_id",
    )
    ours = await db.get(QuestDetails, target_id)
    if ours is None:
        ours = QuestDetails(
            lore_entry_id=target_id, status=theirs.status, main=theirs.main
        )
        db.add(ours)
    for name in fill:
        if getattr(ours, name) in (None, ""):
            setattr(ours, name, getattr(theirs, name))
    await db.flush()

    def same(text: str) -> str:
        return " ".join(text.casefold().split())

    rows = (
        await db.execute(
            select(
                QuestObjective.id,
                QuestObjective.lore_entry_id,
                QuestObjective.position,
                QuestObjective.text,
            )
            .where(QuestObjective.lore_entry_id.in_([target_id, source_id]))
            .order_by(QuestObjective.position)
        )
    ).all()
    have = {same(r.text) for r in rows if r.lore_entry_id == target_id}
    position = max(
        (r.position for r in rows if r.lore_entry_id == target_id), default=-1
    )
    for row in rows:
        if row.lore_entry_id == target_id or same(row.text) in have:
            continue
        position += 1
        await db.execute(
            update(QuestObjective)
            .where(QuestObjective.id == row.id)
            .values(lore_entry_id=target_id, position=position)
            .execution_options(synchronize_session=False)
        )
    # Core, not the session: the relationship would take the moved objectives
    # with it.
    await db.execute(
        delete(QuestDetails)
        .where(QuestDetails.lore_entry_id == source_id)
        .execution_options(synchronize_session=False)
    )
    db.expunge(theirs)


async def merge_pages(
    db: AsyncSession,
    *,
    target: LoreEntry,
    source: LoreEntry,
    actor_id: uuid.UUID | None,
) -> None:
    """Fold *source* into *target*. Both must be live pages of the same
    campaign, and *source* must not already be *target*."""
    if source.id == target.id:
        return
    if source.campaign_id != target.campaign_id:
        raise ValueError("Both pages must be in the same campaign.")
    refused = await merge_blocker(db, target=target, source=source)
    if refused is not None:
        raise MergeRefused(refused)

    # Its old name still finds it.
    existing_aliases = {
        a.lower()
        for a in (
            await db.execute(
                select(LoreEntryAlias.alias).where(
                    LoreEntryAlias.lore_entry_id == target.id
                )
            )
        )
        .scalars()
        .all()
    }
    if (
        source.title.lower() != target.title.lower()
        and source.title.lower() not in existing_aliases
    ):
        # An item nobody has identified: its real name is the GMs' until they
        # say so, and a former name with no audience is theirs alone.
        hidden = {"kind": FORMER_KIND} if wiki_audience.is_unidentified(source) else {}
        db.add(LoreEntryAlias(lore_entry_id=target.id, alias=source.title, **hidden))

    # The rest of source's own aliases move over too, minus any that would
    # collide with target's title or one it already has.
    await db.execute(
        delete(LoreEntryAlias).where(
            LoreEntryAlias.lore_entry_id == source.id,
            LoreEntryAlias.alias.ilike(target.title),
        )
    )
    kept_aliases = {a.lower() for a in existing_aliases} | {target.title.lower()}
    for alias in (
        await db.execute(
            select(LoreEntryAlias).where(LoreEntryAlias.lore_entry_id == source.id)
        )
    ).scalars():
        if alias.alias.lower() in kept_aliases:
            await db.delete(alias)
        else:
            alias.lore_entry_id = target.id
            kept_aliases.add(alias.alias.lower())

    # Relationships: repoint, except one that would become a self-loop (the
    # two pages were already related to each other before the merge).
    await db.execute(
        delete(LoreRelationship).where(
            LoreRelationship.from_entry_id == source.id,
            LoreRelationship.to_entry_id == target.id,
        )
    )
    await db.execute(
        delete(LoreRelationship).where(
            LoreRelationship.from_entry_id == target.id,
            LoreRelationship.to_entry_id == source.id,
        )
    )
    # A proposal the target once was for the source would point at itself.
    if target.proposed_for_entry_id == source.id:
        target.proposed_for_entry_id = None
        await db.flush()

    # The sheet's own projection on the page goes with the sheet.
    if await db.scalar(
        select(CharacterSheet.id).where(CharacterSheet.lore_entry_id == source.id)
    ):
        target.stats = source.stats
        source.stats = None

    # Links are re-pointed now and re-resolved below, so a link to source's
    # old title finds target through the new alias.
    for column in REPOINTED:
        await _repoint(db, column, source.id, target.id)
    await _move_party_places(db, target.id, source.id)
    await _move_fact_suggestions(db, target.id, source.id)
    await _move_shelf_cards(db, target.id, source.id)
    await _move_quest(db, target.id, source.id)

    # Session appearances: additive (the composite key means a row already
    # there for target must not clash).
    existing_sessions = set(
        (
            await db.execute(
                select(LoreSessionAppearance.session_id).where(
                    LoreSessionAppearance.lore_entry_id == target.id
                )
            )
        )
        .scalars()
        .all()
    )
    for appearance in (
        await db.execute(
            select(LoreSessionAppearance).where(
                LoreSessionAppearance.lore_entry_id == source.id
            )
        )
    ).scalars():
        if appearance.session_id not in existing_sessions:
            db.add(
                LoreSessionAppearance(
                    lore_entry_id=target.id, session_id=appearance.session_id
                )
            )
            existing_sessions.add(appearance.session_id)

    # Owners: additive, same reasoning (a user may already own both).
    existing_owners = set(
        (
            await db.execute(
                select(LoreEntryOwner.user_id).where(
                    LoreEntryOwner.lore_entry_id == target.id
                )
            )
        )
        .scalars()
        .all()
    )
    for owner in (
        await db.execute(
            select(LoreEntryOwner).where(LoreEntryOwner.lore_entry_id == source.id)
        )
    ).scalars():
        if owner.user_id not in existing_owners:
            db.add(
                LoreEntryOwner(
                    lore_entry_id=target.id,
                    user_id=owner.user_id,
                    owner_role=owner.owner_role,
                )
            )
            existing_owners.add(owner.user_id)

    # The same for whoever hasn't joined since an import.
    existing_unlinked = set(
        (
            await db.execute(
                select(UnlinkedLoreEntryOwner.unlinked_member_id).where(
                    UnlinkedLoreEntryOwner.lore_entry_id == target.id
                )
            )
        )
        .scalars()
        .all()
    )
    await _repoint(
        db,
        UnlinkedLoreEntryOwner.lore_entry_id,
        source.id,
        target.id,
        UnlinkedLoreEntryOwner.unlinked_member_id.not_in(existing_unlinked),
    )

    # Personal notes: one per writer and page, so somebody with a note on both
    # gets the two in one.
    existing_notes = {
        note.user_id: note
        for note in (
            await db.execute(
                select(LorePersonalNote).where(
                    LorePersonalNote.lore_entry_id == target.id
                )
            )
        ).scalars()
    }
    for note in (
        await db.execute(
            select(LorePersonalNote).where(LorePersonalNote.lore_entry_id == source.id)
        )
    ).scalars():
        ours = existing_notes.get(note.user_id)
        if ours is None:
            note.lore_entry_id = target.id
        elif note.body.strip():
            ours.body = "\n\n".join(b for b in (ours.body.rstrip(), note.body) if b)
            await db.delete(note)

    source.deleted_at = datetime.now(timezone.utc)
    source.deleted_by_id = actor_id
    await db.flush()

    await wiki_links.relink(db, target.campaign_id)
    await wiki_feed.record_event(db, target, "merged", actor_id=actor_id)
    await wiki_feed.record_event(db, source, "merged", actor_id=actor_id)


__all__ = ["REPOINTED", "MergeRefused", "merge_blocker", "merge_pages"]
