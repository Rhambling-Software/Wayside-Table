"""Merging two pages loses nothing (#1594): what is moved, what is refused,
and a guard so a new table that points at a page is not forgotten.

A merged-away page is deleted for good after its grace, taking with it (or
blanking) whatever still points at it. So the tests here delete it for real
and look at what is left.
"""

from __future__ import annotations

import importlib
import pkgutil
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import func, select

import app.models
from app.database import Base
from app.models.campaign import MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.fact_suggestion import FactSuggestion
from app.models.loot import LootEntry
from app.models.lore_entry import (
    LoreAttachment,
    LoreEntry,
    LoreEntryAlias,
    LoreEntryOwner,
    LoreEntryOwnerRole,
    LoreReference,
    LoreType,
)
from app.models.lore_entry_draft import LoreDraftStatus, LoreEntryDraft
from app.models.lore_personal_note import LorePersonalNote
from app.models.map import Atlas, Map, MapMarker
from app.models.party import LootCustody, Party, PartyMember, ReputationChange
from app.models.quest import QuestDetails, QuestObjective
from app.models.sheet import CharacterSheet, SheetDefinition
from app.models.shelf_card import ShelfCard
from app.models.shelf_reveal import ShelfReveal
from app.models.unlinked_lore_entry_owner import UnlinkedLoreEntryOwner
from app.models.unlinked_member import UnlinkedMember
from app.services import draft_service, lore_service, wiki_merge
from app.services import sheet_definitions_service as defs

NOW = datetime(2026, 12, 1, 20, 0, tzinfo=timezone.utc)

#: Columns merge_pages handles in a function of its own, because a unique rule
#: could clash or the rows are folded together.
FOLDED = {
    "FactSuggestion.lore_entry_id",
    "LoreEntryAlias.lore_entry_id",
    "LoreEntryOwner.lore_entry_id",
    "LorePersonalNote.lore_entry_id",
    "LoreSessionAppearance.lore_entry_id",
    "PartyMember.lore_entry_id",
    "QuestDetails.lore_entry_id",
    "ShelfCard.lore_entry_id",
    "UnlinkedLoreEntryOwner.lore_entry_id",
}

#: Columns that stay with the merged-away page, and why.
STAYS = {
    "LoreEntryAudiencePerson.lore_entry_id": "who could read that page",
    "LoreEntryVersion.lore_entry_id": "the history of that page's own text",
    "LoreEntryDraft.lore_entry_id": "a GM's unfinished edit of that page; a "
    "player's suggestion refuses the merge instead",
    "LoreEntryDraft.source_proposal_id": "a draft into a third page: approving "
    "it is refused while the page is in the bin",
    "WikiEvent.lore_entry_id": "what happened to that page",
}


def test_every_table_that_points_at_a_page_is_decided():
    for module in pkgutil.iter_modules(app.models.__path__):
        importlib.import_module(f"app.models.{module.name}")
    found = {
        f"{mapper.class_.__name__}.{mapper.get_property_by_column(column).key}"
        for mapper in Base.registry.mappers
        for column in mapper.local_table.c
        if any(fk.column.table.name == "lore_entries" for fk in column.foreign_keys)
    }
    repointed = {f"{c.class_.__name__}.{c.key}" for c in wiki_merge.REPOINTED}
    assert not (repointed & FOLDED) and not ((repointed | FOLDED) & set(STAYS))
    assert found == repointed | FOLDED | set(STAYS), (
        "A column that points at a wiki page is new or gone. Decide what "
        "merging two pages does with it (app/services/wiki_merge.py), then "
        "list it here."
    )


# ── Helpers ──────────────────────────────────────────────────────────────────


async def _pages(db, world, *, source=None, target=None):
    made = []
    for title, extra in (("Odile Marsh", target), ("Odille Marsh", source)):
        page = LoreEntry(
            campaign_id=world.campaign.id,
            entry_type=LoreType.npc,
            title=title,
            body=f"About {title}.",
            **(extra or {}),
        )
        db.add(page)
        made.append(page)
    await db.flush()
    return made


async def _merge(db, world, target, source):
    await wiki_merge.merge_pages(
        db, target=target, source=source, actor_id=world.id("dana")
    )
    await db.flush()


async def _merge_then_purge(db, world, target, source):
    """What is left once the bin has been emptied."""
    await _merge(db, world, target, source)
    source_id = source.id
    db.expire_all()
    await db.delete(await db.get(LoreEntry, source_id))
    await db.flush()
    db.expire_all()


async def _ready_draft(db, world, target, source, body="Both, in one."):
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_merge_draft(
            db, target, source, requested_by=world.id("dana")
        )
    draft.current_body = body
    draft.status = LoreDraftStatus.ready
    await db.flush()
    return draft


async def _sheet(db, world, page):
    await defs.ensure_builtin(db)
    definition = (await db.execute(select(SheetDefinition).limit(1))).scalar_one()
    sheet = CharacterSheet(
        campaign_id=world.campaign.id,
        lore_entry_id=page.id,
        definition_id=definition.id,
        system_id=definition.system_id,
        entity_kind=definition.entity_kind,
        definition_version=definition.version,
        data={"name": page.title},
    )
    db.add(sheet)
    await db.flush()
    return sheet


# ── Moved ────────────────────────────────────────────────────────────────────


async def test_what_points_at_the_page_survives_the_bin_being_emptied(db, world):
    target, source = await _pages(db, world)
    source_id, target_id = source.id, target.id
    camp = world.campaign.id
    source.stats = {"armor_class": 13}
    sheet = await _sheet(db, world, source)
    party = Party(
        campaign_id=camp,
        name="The Accord",
        lore_entry_id=source_id,
        home_entry_id=source_id,
    )
    atlas = Atlas(campaign_id=camp, name="The coast")
    db.add_all([party, atlas])
    await db.flush()
    chart = Map(campaign_id=camp, atlas_id=atlas.id, name="Amberwake")
    db.add(chart)
    await db.flush()
    character = await db.get(CampaignCharacter, world.characters["Ossian Vale"].id)
    character.lore_entry_id = source_id
    rows = {
        "file": LoreAttachment(
            lore_entry_id=source_id, kind="image", path="lore/odille.png", bytes=10
        ),
        "marker": MapMarker(
            map_id=chart.id,
            x=0.5,
            y=0.5,
            kind="place",
            label="Her house",
            lore_entry_id=source_id,
            org_entry_id=source_id,
        ),
        "loot": LootEntry(
            campaign_id=camp,
            name="A brass theodolite",
            holder_kind="npc",
            holder_entry_id=source_id,
        ),
        "custody": LootCustody(
            campaign_id=camp,
            lore_entry_id=source_id,
            event="given",
            from_kind="npc",
            from_entry_id=source_id,
        ),
        "reputation": ReputationChange(
            campaign_id=camp,
            party_id=party.id,
            org_entry_id=source_id,
            level_position=1,
        ),
        "member": PartyMember(party_id=party.id, lore_entry_id=source_id),
        "note": LoreReference(
            campaign_id=camp,
            lore_entry_id=source_id,
            label="Her letter",
            kind="note",
            position=0,
        ),
    }
    db.add_all(rows.values())
    await db.flush()
    ids = {name: (type(row), row.id) for name, row in rows.items()}
    sheet_id, party_id, character_id = sheet.id, party.id, character.id

    await _merge_then_purge(db, world, target, source)

    left = {name: await db.get(cls, pk) for name, (cls, pk) in ids.items()}
    assert [n for n, row in left.items() if row is None] == []
    assert left["file"].lore_entry_id == target_id
    assert left["marker"].lore_entry_id == target_id
    assert left["marker"].org_entry_id == target_id
    assert left["loot"].holder_entry_id == target_id
    assert left["custody"].lore_entry_id == target_id
    assert left["custody"].from_entry_id == target_id
    assert left["reputation"].org_entry_id == target_id
    assert left["member"].lore_entry_id == target_id
    assert left["note"].lore_entry_id == target_id
    assert (await db.get(CharacterSheet, sheet_id)).lore_entry_id == target_id
    assert (await db.get(LoreEntry, target_id)).stats == {"armor_class": 13}
    assert (await db.get(CampaignCharacter, character_id)).lore_entry_id == target_id
    moved = await db.get(Party, party_id)
    assert (moved.lore_entry_id, moved.home_entry_id) == (target_id, target_id)


async def test_two_notes_by_one_writer_become_one(db, world):
    target, source = await _pages(db, world)
    for page, who, body in (
        (target, "priya", "Friendly."),
        (source, "priya", "Lies about the tide."),
        (source, "marcus", "Owes me."),
    ):
        db.add(
            LorePersonalNote(user_id=world.id(who), lore_entry_id=page.id, body=body)
        )
    await db.flush()
    target_id, priya, marcus = target.id, world.id("priya"), world.id("marcus")

    await _merge_then_purge(db, world, target, source)

    notes = (
        await db.execute(
            select(LorePersonalNote.user_id, LorePersonalNote.body).where(
                LorePersonalNote.lore_entry_id == target_id
            )
        )
    ).all()
    assert {tuple(n) for n in notes} == {
        (priya, "Friendly.\n\nLies about the tide."),
        (marcus, "Owes me."),
    }


@pytest.mark.parametrize("same_party", [True, False])
async def test_both_pages_travelling_with_a_party(db, world, same_party):
    target, source = await _pages(db, world)
    first = Party(campaign_id=world.campaign.id, name="The Accord")
    second = Party(campaign_id=world.campaign.id, name="The other boat")
    db.add_all([first, second])
    await db.flush()
    ours = PartyMember(party_id=first.id, lore_entry_id=target.id, joined_at=NOW)
    theirs = PartyMember(
        party_id=first.id if same_party else second.id,
        lore_entry_id=source.id,
        joined_at=NOW - timedelta(days=30),
    )
    db.add_all([ours, theirs])
    await db.flush()
    target_id, first_id, second_id = target.id, first.id, second.id

    await _merge_then_purge(db, world, target, source)

    rows = (
        (
            await db.execute(
                select(PartyMember).where(PartyMember.lore_entry_id == target_id)
            )
        )
        .scalars()
        .all()
    )
    current = [r for r in rows if r.left_at is None]
    assert [r.party_id for r in current] == [first_id]
    if same_party:
        # One member, who joined when the first of the two did.
        assert len(rows) == 1 and rows[0].joined_at == NOW - timedelta(days=30)
    else:
        (past,) = [r for r in rows if r.left_at is not None]
        assert (past.party_id, past.left_reason) == (second_id, "left")


async def test_one_waiting_fact_per_session_and_label(db, world):
    target, source = await _pages(db, world)

    def fact(page, label, value):
        return FactSuggestion(
            campaign_id=world.campaign.id,
            lore_entry_id=page.id,
            session_id=world.played.id,
            label=label,
            value=value,
        )

    db.add_all(
        [
            fact(target, "Age", "40"),
            fact(source, "age", "41"),
            fact(source, "Home", "Amberwake"),
        ]
    )
    await db.flush()
    target_id = target.id

    await _merge_then_purge(db, world, target, source)

    left = (await db.execute(select(FactSuggestion))).scalars().all()
    assert {(f.lore_entry_id, f.label, f.value) for f in left} == {
        (target_id, "Age", "40"),
        (target_id, "Home", "Amberwake"),
    }


async def test_two_cards_on_one_shelf_become_one(db, world):
    target, source = await _pages(db, world)

    def card(page, **kw):
        return ShelfCard(
            session_id=world.upcoming.id,
            card_kind="lore",
            lore_entry_id=page.id,
            **kw,
        )

    kept = card(target, tonight_notes="Waits at the dock.", removed_at=NOW)
    gone = card(source, tonight_notes="Has the key.", resources={"hp": 9})
    db.add_all([kept, gone])
    await db.flush()
    shown = ShelfReveal(
        session_id=world.upcoming.id,
        lore_entry_id=source.id,
        shelf_card_id=gone.id,
        title="Odille Marsh",
        player_text="A surveyor.",
    )
    db.add(shown)
    await db.flush()
    target_id, kept_id, shown_id = target.id, kept.id, shown.id

    await _merge_then_purge(db, world, target, source)

    (card_left,) = (
        (await db.execute(select(ShelfCard).where(ShelfCard.card_kind == "lore")))
        .scalars()
        .all()
    )
    assert (card_left.id, card_left.lore_entry_id) == (kept_id, target_id)
    assert card_left.tonight_notes == "Waits at the dock.\n\nHas the key."
    assert card_left.resources == {"hp": 9}
    assert card_left.removed_at is None  # the other one was still on the shelf
    reveal = await db.get(ShelfReveal, shown_id)
    assert (reveal.lore_entry_id, reveal.shelf_card_id) == (target_id, kept_id)


@pytest.mark.parametrize("off_with_pin", [True, False])
async def test_a_card_the_gm_took_off_stays_off_after_a_merge(db, world, off_with_pin):
    """Pinning again brings back a card only when the pin took off both (#1597)."""
    target, source = await _pages(db, world)

    def card(page, off_with_pin):
        return ShelfCard(
            session_id=world.upcoming.id,
            card_kind="lore",
            lore_entry_id=page.id,
            removed_at=NOW,
            off_with_pin=off_with_pin,
        )

    kept, gone = card(target, True), card(source, off_with_pin)
    db.add_all([kept, gone])
    await db.flush()
    kept_id = kept.id

    await _merge_then_purge(db, world, target, source)

    left = await db.get(ShelfCard, kept_id)
    assert left.removed_at is not None
    assert left.off_with_pin is off_with_pin


async def _objectives(db, page_id):
    return (
        (
            await db.execute(
                select(QuestObjective.text)
                .where(QuestObjective.lore_entry_id == page_id)
                .order_by(QuestObjective.position)
            )
        )
        .scalars()
        .all()
    )


async def test_a_quest_moves_to_a_page_that_is_not_one(db, world):
    target, _ = await _pages(db, world)
    quest = world.quest
    world.extra["quest_details"].reward = "Forty crowns"
    db.add_all(
        [
            QuestObjective(lore_entry_id=quest.id, position=0, text="Ask the ferryman"),
            QuestObjective(lore_entry_id=quest.id, position=1, text="Find her boots"),
        ]
    )
    await db.flush()
    target_id = target.id

    await _merge_then_purge(db, world, target, quest)

    details = await db.get(QuestDetails, target_id)
    assert details is not None and details.reward == "Forty crowns"
    assert await _objectives(db, target_id) == ["Ask the ferryman", "Find her boots"]


async def test_two_quests_become_one(db, world):
    target, quest = (await _pages(db, world))[0], world.quest
    db.add(QuestDetails(lore_entry_id=target.id, reward="A boat"))
    world.extra["quest_details"].reward = "Forty crowns"
    world.extra["quest_details"].giver_note = "Met at the quay"
    await db.flush()
    db.add_all(
        [
            QuestObjective(lore_entry_id=target.id, position=0, text="Find her boots"),
            QuestObjective(lore_entry_id=quest.id, position=0, text="find her  boots"),
            QuestObjective(lore_entry_id=quest.id, position=1, text="Ask the ferryman"),
        ]
    )
    await db.flush()
    target_id = target.id

    await _merge_then_purge(db, world, target, quest)

    details = await db.get(QuestDetails, target_id)
    assert (details.reward, details.giver_note) == ("A boat", "Met at the quay")
    assert await _objectives(db, target_id) == ["Find her boots", "Ask the ferryman"]


async def test_owners_who_have_not_joined_yet_move_too(db, world):
    target, source = await _pages(db, world)
    people = [
        UnlinkedMember(
            campaign_id=world.campaign.id, display_name=name, role=MemberRole.player
        )
        for name in ("Rowan", "Sil")
    ]
    db.add_all(people)
    await db.flush()
    rowan, sil = (p.id for p in people)
    for page, who in ((target, rowan), (source, rowan), (source, sil)):
        db.add(
            UnlinkedLoreEntryOwner(
                lore_entry_id=page.id,
                unlinked_member_id=who,
                owner_role=LoreEntryOwnerRole.secondary,
            )
        )
    await db.flush()
    target_id = target.id

    await _merge_then_purge(db, world, target, source)

    rows = (await db.execute(select(UnlinkedLoreEntryOwner))).scalars().all()
    assert {(r.lore_entry_id, r.unlinked_member_id) for r in rows} == {
        (target_id, rowan),
        (target_id, sil),
    }


async def test_an_unidentified_items_real_name_stays_with_the_gms(db, world):
    target, source = await _pages(db, world, source={"player_title": "A strange ring"})
    await _merge(db, world, target, source)

    alias = await db.scalar(
        select(LoreEntryAlias).where(
            LoreEntryAlias.lore_entry_id == target.id,
            LoreEntryAlias.alias == "Odille Marsh",
        )
    )
    assert alias.kind == "former" and alias.audience is None


# ── Refused ──────────────────────────────────────────────────────────────────


def _reveal(page, who):
    return ShelfReveal(
        lore_entry_id=page.id,
        title=page.title,
        player_text="",
        audience_kind="mine",
        audience_user_id=who,
    )


async def test_a_page_with_fewer_readers_is_not_merged_into_one_with_more(db, world):
    target, source = await _pages(db, world, source={"audience_kind": "gm"})
    why = await wiki_merge.merge_blocker(db, target=target, source=source)
    assert why is not None and "Not everyone who can read Odile Marsh" in why

    with pytest.raises(wiki_merge.MergeRefused):
        await _merge(db, world, target, source)
    assert source.deleted_at is None


async def test_a_page_may_be_merged_into_one_with_fewer_readers(db, world):
    target, source = await _pages(db, world, target={"audience_kind": "gm"})
    assert await wiki_merge.merge_blocker(db, target=target, source=source) is None


async def test_what_was_shown_counts_as_reading(db, world):
    """Two GM pages, one of them shown to a player."""
    both = {"audience_kind": "gm"}
    target, source = await _pages(db, world, source=both, target=both)
    assert await wiki_merge.merge_blocker(db, target=target, source=source) is None

    of_target = _reveal(target, world.id("priya"))
    db.add(of_target)
    await db.flush()
    why = await wiki_merge.merge_blocker(db, target=target, source=source)
    assert why is not None and "Not everyone who can read Odile Marsh" in why

    of_target.revoked_at = NOW
    of_source = _reveal(source, world.id("priya"))
    db.add(of_source)
    await db.flush()
    why = await wiki_merge.merge_blocker(db, target=target, source=source)
    assert why is not None and "has been shown to someone who" in why

    # Both shown to the same player: nobody gains anything.
    of_target.revoked_at = None
    await db.flush()
    assert await wiki_merge.merge_blocker(db, target=target, source=source) is None


@pytest.mark.parametrize("joined", [True, False])
async def test_pages_of_two_players_are_refused(db, world, joined):
    """The other page's owner would read what was kept for this one's (#1594)."""
    target, source = await _pages(db, world)
    if joined:
        first, second = world.id("priya"), world.id("dana")
        model, column = LoreEntryOwner, "user_id"
    else:
        people = [
            UnlinkedMember(
                campaign_id=world.campaign.id, display_name=n, role=MemberRole.player
            )
            for n in ("Rowan", "Sil")
        ]
        db.add_all(people)
        await db.flush()
        first, second = (p.id for p in people)
        model, column = UnlinkedLoreEntryOwner, "unlinked_member_id"

    def owns(page, who):
        return model(
            lore_entry_id=page.id,
            owner_role=LoreEntryOwnerRole.primary,
            **{column: who},
        )

    db.add(owns(source, first))
    await db.flush()
    # Nobody else's page: nobody gains anything.
    assert await wiki_merge.merge_blocker(db, target=target, source=source) is None

    of_target = owns(target, second)
    db.add(of_target)
    await db.flush()
    why = await wiki_merge.merge_blocker(db, target=target, source=source)
    assert why is not None and "don’t have the same player" in why
    with pytest.raises(wiki_merge.MergeRefused):
        await _merge(db, world, target, source)

    await db.delete(of_target)
    await db.flush()
    db.add(owns(target, first))
    await db.flush()
    assert await wiki_merge.merge_blocker(db, target=target, source=source) is None


@pytest.mark.parametrize("held", ["target", "source"])
@pytest.mark.parametrize("joined", [True, False])
async def test_a_sheet_does_not_reach_the_other_pages_player(db, world, held, joined):
    """Playing the character a page is about opens its sheet's private fields,
    with no owner on either page (#1594)."""
    target, source = await _pages(db, world)
    with_sheet, other = (target, source) if held == "target" else (source, target)
    await _sheet(db, world, with_sheet)
    assert await wiki_merge.merge_blocker(db, target=target, source=source) is None

    camp = world.campaign.id
    if joined:
        link = CampaignCharacter(
            campaign_id=camp,
            user_id=world.id("priya"),
            name="Rowan",
            is_active=False,
            position=9,
            lore_entry_id=other.id,
        )
    else:
        link = UnlinkedMember(
            campaign_id=camp,
            display_name="Rowan",
            role=MemberRole.player,
            character_lore_entry_id=other.id,
        )
    db.add(link)
    await db.flush()
    why = await wiki_merge.merge_blocker(db, target=target, source=source)
    assert why is not None and "don’t have the same player" in why

    # The sheet's own page is theirs: they read it already.
    if joined:
        link.lore_entry_id = with_sheet.id
    else:
        link.character_lore_entry_id = with_sheet.id
    await db.flush()
    assert await wiki_merge.merge_blocker(db, target=target, source=source) is None


@pytest.mark.parametrize("held", ["target", "source"])
async def test_owning_a_page_does_not_open_its_sheet(db, world, held):
    """Only whoever plays the character reads the sheet's private fields. An
    owner who plays the other page would gain them by the merge (#1594)."""
    target, source = await _pages(db, world)
    with_sheet, other = (target, source) if held == "target" else (source, target)
    await _sheet(db, world, with_sheet)
    db.add_all(
        [
            LoreEntryOwner(
                lore_entry_id=with_sheet.id,
                user_id=world.id("priya"),
                owner_role=LoreEntryOwnerRole.primary,
            ),
            CampaignCharacter(
                campaign_id=world.campaign.id,
                user_id=world.id("priya"),
                name="Rowan",
                is_active=False,
                position=9,
                lore_entry_id=other.id,
            ),
        ]
    )
    await db.flush()
    why = await wiki_merge.merge_blocker(db, target=target, source=source)
    assert why is not None and "don’t have the same player" in why


@pytest.mark.parametrize("column", ["sidebar_fields", "timeline_events"])
async def test_a_players_own_facts_do_not_reach_the_other_pages_owner(
    db, world, column
):
    target, source = await _pages(db, world)
    item = {"label": "Debt", "value": "Forty crowns", "visibility": "player_private"}
    setattr(target, column, [item])
    db.add(
        LoreEntryOwner(
            lore_entry_id=source.id,
            user_id=world.id("priya"),
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()
    why = await wiki_merge.merge_blocker(db, target=target, source=source)
    assert why is not None and "don’t have the same player" in why

    setattr(target, column, [{**item, "visibility": "public"}])
    await db.flush()
    assert await wiki_merge.merge_blocker(db, target=target, source=source) is None


async def test_two_sheets_are_refused(db, world):
    target, source = await _pages(db, world)
    await _sheet(db, world, target)
    await _sheet(db, world, source)
    why = await wiki_merge.merge_blocker(db, target=target, source=source)
    assert why is not None and "both have a character sheet" in why


async def test_a_players_waiting_suggestion_is_answered_first(db, world):
    target, source = await _pages(db, world)
    db.add(
        LoreEntryDraft(
            lore_entry_id=source.id,
            current_title=source.title,
            current_body="She is left-handed.",
            status=LoreDraftStatus.ready,
            suggested_by=world.id("priya"),
        )
    )
    await db.flush()
    why = await wiki_merge.merge_blocker(db, target=target, source=source)
    assert why is not None and "suggestion is waiting on Odille Marsh" in why


async def test_starting_a_merge_that_would_be_refused(api, db, world):
    target, source = await _pages(db, world, source={"audience_kind": "gm"})
    url = f"/api/campaigns/{world.campaign.id}/lore/{target.id}/merge"
    answer = await api("dana", "POST", url, json={"from_entry_id": str(source.id)})
    assert answer.status_code == 422
    assert "Give both pages the same audience first" in answer.json()["detail"]
    drafts = await db.scalar(select(func.count()).select_from(LoreEntryDraft))
    assert drafts == 0


# ── Approving ────────────────────────────────────────────────────────────────


def _approve_url(world, target_id, draft_id: uuid.UUID) -> str:
    base = f"/api/campaigns/{world.campaign.id}/lore/{target_id}"
    return f"{base}/drafts/{draft_id}/approve"


@pytest.mark.parametrize("why", ["audience", "bin"])
async def test_a_refused_approval_changes_nothing(api, db, world, why):
    """Something changed between the draft and its approval."""
    target, source = await _pages(db, world)
    draft = await _ready_draft(db, world, target, source)
    if why == "audience":
        source.audience_kind = "gm"
    else:
        source.deleted_at = NOW
    await db.flush()
    target_id, source_id, draft_id = target.id, source.id, draft.id

    answer = await api("dana", "POST", _approve_url(world, target_id, draft_id))

    assert answer.status_code == 422, answer.text
    assert "Odille Marsh" in answer.json()["detail"]
    db.expire_all()
    assert (await db.get(LoreEntry, target_id)).body == "About Odile Marsh."
    assert (await db.get(LoreEntryDraft, draft_id)) is not None
    if why == "audience":
        assert (await db.get(LoreEntry, source_id)).deleted_at is None


async def test_the_answer_already_lists_what_moved(api, db, world):
    target, source = await _pages(db, world)
    db.add_all(
        [
            LoreEntryAlias(lore_entry_id=source.id, alias="The surveyor's clerk"),
            LoreEntryOwner(
                lore_entry_id=source.id,
                user_id=world.id("priya"),
                owner_role=LoreEntryOwnerRole.secondary,
            ),
        ]
    )
    draft = await _ready_draft(db, world, target, source)

    target_id = target.id

    answer = await api("dana", "POST", _approve_url(world, target_id, draft.id))

    assert answer.status_code == 200, answer.text
    assert "Both, in one." in answer.text
    assert "The surveyor's clerk" in answer.text
    assert "Odille Marsh" in answer.text
    owned = select(LoreEntryOwner.user_id).where(
        LoreEntryOwner.lore_entry_id == target_id
    )
    assert await db.scalar(owned) == world.id("priya")


async def test_the_text_and_the_move_are_saved_together(db, world, monkeypatch):
    """A failure while moving leaves the page's text unsaved as well."""
    target, source = await _pages(db, world)
    draft = await _ready_draft(db, world, target, source)
    commits = []

    async def commit():
        commits.append(1)
        await db.flush()

    async def fails(*args, **kwargs):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(db, "commit", commit)
    monkeypatch.setattr(wiki_merge, "merge_pages", fails)
    with pytest.raises(RuntimeError):
        await draft_service.approve_draft(db, draft, editor_id=world.id("dana"))
    assert commits == []


async def test_the_merged_text_is_summarised_once_it_is_saved(db, world, monkeypatch):
    target, source = await _pages(db, world)
    draft = await _ready_draft(db, world, target, source)
    asked = []

    async def enqueue(entry):
        asked.append((entry.id, entry.body))

    monkeypatch.setattr(lore_service, "enqueue_lore_entry_summary", enqueue)
    await draft_service.approve_draft(db, draft, editor_id=world.id("dana"))
    assert asked == [(target.id, "Both, in one.")]
