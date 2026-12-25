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
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.user import User
from app.services import lore_service
from app.providers.llm import LLMConfig

_TASK = "app.tasks.wiki_tasks.generate_lore_entry_summary"


@asynccontextmanager
async def _same_session(db):
    """Yield the test transaction in place of the task's own connection."""
    yield db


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
    await lore_service.enqueue_lore_entry_summary(entry)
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


async def test_a_rename_regenerates_the_summary(
    db: AsyncSession, campaign: Campaign, gm_user: User, enqueued
):
    """The old summary may use the old name, so it goes (#1646)."""
    entry = await lore_service.create_lore_entry(
        db,
        campaign_id=campaign.id,
        creator_id=gm_user.id,
        entry_type=LoreType.npc,
        title="Lady Vex, the vampire",
        body="A noblewoman.",
        linked_session_id=None,
    )
    enqueued.clear()

    await lore_service.update_lore_entry(db, entry, {"title": "Lady Vex"})

    assert enqueued == [str(entry.id)]


async def test_non_body_edit_does_not_regenerate(
    db: AsyncSession, campaign: Campaign, gm_user: User, enqueued
):
    """Editing GM notes must not spend an LLM call — the summary would come out
    the same."""
    entry = await lore_service.create_lore_entry(
        db,
        campaign_id=campaign.id,
        creator_id=gm_user.id,
        entry_type=LoreType.settlement,
        title="The Cove",
        body="Unchanged body.",
        linked_session_id=None,
    )
    enqueued.clear()

    await lore_service.update_lore_entry(
        db, entry, {"gm_notes": "Secretly a smuggler cache."}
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


async def test_broker_failure_does_not_propagate():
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
        await lore_service.enqueue_lore_entry_summary(entry)  # must not raise


# ── the summary must be prose, not JSON (#285 follow-up) ─────────────────────


async def test_summary_generation_requests_prose_not_json(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Found on a live deploy: entries came out with a summary of
    `{"proposals":[]}`.

    `generate_structured_text` defaults to json_mode=True with the lore-proposal
    system prompt, so calling it bare asked the model for "plain prose only"
    while simultaneously instructing it to emit proposal JSON — and it obliged.
    Latent while only the manual button reached this task; not latent once every
    approval does.
    """
    from app.tasks.wiki_tasks import _generate_lore_entry_summary_async

    entry = await lore_service.create_lore_entry(
        db,
        campaign_id=campaign.id,
        creator_id=gm_user.id,
        entry_type=LoreType.npc,
        title="Bram",
        body="A ferryman who reads the river's moods.",
        linked_session_id=None,
    )

    captured = {}

    async def _fake(prompt, target, **kwargs):
        captured.update(kwargs)
        return "Bram ferries travellers across the Ashfen. He reads the river well."

    with (
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(
                return_value=LLMConfig(
                    endpoint_url="http://llm.local",
                    api_key="",
                    model="m",
                    context_tokens=128_000,
                    provider="",
                )
            ),
        ),
        patch("app.services.llm_service.generate_structured_text", new=_fake),
        patch("app.database.task_session", lambda: _same_session(db)),
    ):
        await _generate_lore_entry_summary_async(str(entry.id))

    assert captured.get("json_mode") is False, "a prose summary must not be json_mode"
    assert captured.get("system_prompt"), "must not fall back to the proposal prompt"
    assert "prose" in captured["system_prompt"].lower()

    await db.refresh(entry)
    assert entry.summary.startswith("Bram ferries")
    assert not entry.summary.lstrip().startswith("{"), "never store raw JSON"


async def test_regenerate_says_so_when_no_llm_is_set(
    gm_client, db: AsyncSession, campaign: Campaign, gm_user: User, enqueued
):
    entry = LoreEntry(
        campaign_id=campaign.id,
        created_by=gm_user.id,
        entry_type=LoreType.npc,
        title="Bram",
        body="A ferryman.",
    )
    db.add(entry)
    await db.flush()
    with patch(
        "app.services.settings_service.get_llm_config", AsyncMock(return_value=None)
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/lore/{entry.id}/regenerate-summary"
        )
    assert resp.status_code == 503
    assert enqueued == []
