"""Lore entry summaries fire when an entry becomes canon (#285).

``generate_lore_entry_summary`` had exactly one caller — the manual
regenerate-summary endpoint — despite a docstring claiming it also fired on
entry creation. So every automatically-created entry had ``summary = NULL``
permanently, and since bot proposals are how the wiki mostly gets populated
after a session, that was most of the wiki.

The trigger is deliberately "became canon", not "row was written": summarising
bot proposals that may never be approved would spend tokens on content that
never becomes real.
"""

import uuid
from unittest.mock import patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.user import User
from app.services import lore_service

_TASK = "app.tasks.reminder_tasks.generate_lore_entry_summary"


@pytest.fixture
def enqueued():
    """Capture entry ids passed to the summary task."""
    with patch(_TASK) as task:
        task.delay = lambda entry_id: task.calls.append(entry_id)
        task.calls = []
        yield task.calls


# ── create ───────────────────────────────────────────────────────────────────


async def test_created_entry_gets_a_summary(
    db: AsyncSession, campaign: Campaign, gm_user: User, enqueued
):
    entry = await lore_service.create_lore_entry(
        db,
        campaign_id=campaign.id,
        creator_id=gm_user.id,
        entry_type=LoreType.npc,
        title="Bram the Ferryman",
        body="A taciturn ferryman who knows the river's moods.",
        linked_session_id=None,
    )
    assert enqueued == [str(entry.id)]


async def test_entry_created_without_a_body_is_skipped(
    db: AsyncSession, campaign: Campaign, gm_user: User, enqueued
):
    """Nothing to summarise — don't spend a call producing a summary of ""."""
    await lore_service.create_lore_entry(
        db,
        campaign_id=campaign.id,
        creator_id=gm_user.id,
        entry_type=LoreType.npc,
        title="Placeholder",
        body="",
        linked_session_id=None,
    )
    assert enqueued == []


# ── approval ─────────────────────────────────────────────────────────────────


async def _proposal(db: AsyncSession, campaign: Campaign, gm_user: User) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=campaign.id,
        created_by=gm_user.id,
        entry_type=LoreType.npc,
        title="Proposed NPC",
        body="Mentioned twice in the transcript as a rival smuggler.",
        proposed_by_bot=True,
    )
    db.add(entry)
    await db.flush()
    return entry


async def test_approving_a_proposal_triggers_a_summary(
    db: AsyncSession, campaign: Campaign, gm_user: User, enqueued
):
    """The most common path, and the one create/update hooks alone would miss:
    approval changes no body, it only flips the entry to canon."""
    entry = await _proposal(db, campaign, gm_user)

    await lore_service.approve_lore_proposal(db, entry)

    assert enqueued == [str(entry.id)]


async def test_an_unapproved_proposal_gets_nothing(
    db: AsyncSession, campaign: Campaign, gm_user: User, enqueued
):
    """A proposal may never be approved; don't summarise it speculatively."""
    entry = await _proposal(db, campaign, gm_user)
    lore_service.enqueue_lore_entry_summary(entry)
    assert enqueued == []


# ── update ───────────────────────────────────────────────────────────────────


async def test_body_edit_regenerates_the_summary(
    db: AsyncSession, campaign: Campaign, gm_user: User, enqueued
):
    entry = await lore_service.create_lore_entry(
        db,
        campaign_id=campaign.id,
        creator_id=gm_user.id,
        entry_type=LoreType.settlement,
        title="The Drowned Chapel",
        body="A flooded shrine below the tideline.",
        linked_session_id=None,
    )
    enqueued.clear()

    await lore_service.update_lore_entry(
        db, entry, {"body": "A flooded shrine that drains at the turning of the tide."}
    )

    assert enqueued == [str(entry.id)]


async def test_non_body_edit_does_not_regenerate(
    db: AsyncSession, campaign: Campaign, gm_user: User, enqueued
):
    """Renaming an entry or editing GM notes must not spend an LLM call — the
    summary would come out the same."""
    entry = await lore_service.create_lore_entry(
        db,
        campaign_id=campaign.id,
        creator_id=gm_user.id,
        entry_type=LoreType.settlement,
        title="Old Name",
        body="Unchanged body.",
        linked_session_id=None,
    )
    enqueued.clear()

    await lore_service.update_lore_entry(
        db, entry, {"title": "New Name", "gm_notes": "Secretly a smuggler cache."}
    )

    assert enqueued == []


async def test_body_set_to_the_same_text_does_not_regenerate(
    db: AsyncSession, campaign: Campaign, gm_user: User, enqueued
):
    entry = await lore_service.create_lore_entry(
        db,
        campaign_id=campaign.id,
        creator_id=gm_user.id,
        entry_type=LoreType.artifact,
        title="The Tide Lantern",
        body="A lantern that burns underwater.",
        linked_session_id=None,
    )
    enqueued.clear()

    await lore_service.update_lore_entry(
        db, entry, {"body": "A lantern that burns underwater."}
    )

    assert enqueued == []


# ── robustness ───────────────────────────────────────────────────────────────


def test_broker_failure_does_not_propagate():
    """A failed enqueue must not fail the write that already succeeded."""
    entry = LoreEntry(
        id=uuid.uuid4(),
        campaign_id=uuid.uuid4(),
        entry_type=LoreType.npc,
        title="X",
        body="Some body.",
        proposed_by_bot=False,
    )
    with patch(_TASK) as task:
        task.delay.side_effect = RuntimeError("broker down")
        lore_service.enqueue_lore_entry_summary(entry)  # must not raise
