"""Relationship proposals are scheduled on approval, not generation (#286).

`propose_lore_relationships` only considers entries with
``proposed_by_bot == False``, but it used to be fired the moment the lore
pipeline finished — when everything it had just produced was still an
unapproved proposal. It therefore ran at the exact instant new material
appeared and structurally could not see any of it, only ever relating entries
approved before the session ran.

Approval is the correct trigger, debounced so a GM clicking through eight
proposals causes one pass over the final set rather than eight over successive
prefixes.
"""

from unittest.mock import patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.services import lore_service

_TASK = "app.tasks.reminder_tasks.propose_lore_relationships"
# approve_lore_proposal also enqueues the entry-summary task (#285); left
# unmocked it attempts a real broker connection and stalls the suite.
_SUMMARY_TASK = "app.tasks.reminder_tasks.generate_lore_entry_summary"


class _FakeRedis:
    """Minimal SET NX EX behaviour — the debounce is the thing under test."""

    def __init__(self, taken=()):
        self.keys = set(taken)
        self.set_calls = []

    async def set(self, key, value, nx=False, ex=None):
        self.set_calls.append((key, ex))
        if nx and key in self.keys:
            return None
        self.keys.add(key)
        return True

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


@pytest.fixture
def scheduler():
    """Patch redis + the task, exposing both so tests can assert on either."""
    redis = _FakeRedis()
    with (
        patch("redis.asyncio.from_url", return_value=redis),
        patch(_SUMMARY_TASK),
        patch(_TASK) as task,
    ):
        yield redis, task


async def _session(db: AsyncSession, campaign: Campaign, gm_user: User) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title="Session With Lore",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()
    return s


async def _proposal(
    db: AsyncSession, campaign: Campaign, gm_user: User, session: Session, title: str
) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=campaign.id,
        created_by=gm_user.id,
        entry_type=LoreType.npc,
        title=title,
        body=f"{title} appeared in the transcript.",
        proposed_by_bot=True,
        linked_session_id=session.id,
    )
    db.add(entry)
    await db.flush()
    return entry


# ── scheduling ───────────────────────────────────────────────────────────────


async def test_approval_schedules_a_relationship_pass(
    db: AsyncSession, campaign: Campaign, gm_user: User, scheduler
):
    redis, task = scheduler
    s = await _session(db, campaign, gm_user)
    entry = await _proposal(db, campaign, gm_user, s, "Bram")

    await lore_service.approve_lore_proposal(db, entry)

    task.apply_async.assert_called_once()
    assert task.apply_async.call_args.kwargs["args"] == [str(s.id)]
    assert task.apply_async.call_args.kwargs["countdown"] > 0, "must be debounced"


async def test_a_burst_of_approvals_schedules_one_pass(
    db: AsyncSession, campaign: Campaign, gm_user: User, scheduler
):
    """The regression this debounce exists for: approving a batch one at a time
    should not fire an LLM pass per click."""
    redis, task = scheduler
    s = await _session(db, campaign, gm_user)

    for name in ("Bram", "Kira", "Wren", "Sable"):
        entry = await _proposal(db, campaign, gm_user, s, name)
        await lore_service.approve_lore_proposal(db, entry)

    assert task.apply_async.call_count == 1
    assert len(redis.set_calls) == 4, "each approval still checks the marker"


async def test_approvals_in_different_sessions_are_scheduled_separately(
    db: AsyncSession, campaign: Campaign, gm_user: User, scheduler
):
    """The debounce key is per session — two sessions must not suppress each
    other."""
    redis, task = scheduler
    s1 = await _session(db, campaign, gm_user)
    s2 = await _session(db, campaign, gm_user)

    for s in (s1, s2):
        entry = await _proposal(db, campaign, gm_user, s, f"NPC-{s.id}")
        await lore_service.approve_lore_proposal(db, entry)

    assert task.apply_async.call_count == 2


async def test_entry_without_a_linked_session_is_skipped(
    db: AsyncSession, campaign: Campaign, gm_user: User, scheduler
):
    redis, task = scheduler
    entry = LoreEntry(
        campaign_id=campaign.id,
        created_by=gm_user.id,
        entry_type=LoreType.npc,
        title="Unlinked",
        body="No session to relate against.",
        proposed_by_bot=True,
        linked_session_id=None,
    )
    db.add(entry)
    await db.flush()

    await lore_service.approve_lore_proposal(db, entry)

    task.apply_async.assert_not_called()


async def test_scheduling_failure_does_not_break_approval(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """A relationship suggestion is a nice-to-have; it must not fail the
    approval that triggered it."""
    s = await _session(db, campaign, gm_user)
    entry = await _proposal(db, campaign, gm_user, s, "Bram")

    with (
        patch("redis.asyncio.from_url", side_effect=RuntimeError("redis down")),
        patch(_SUMMARY_TASK),
    ):
        approved = await lore_service.approve_lore_proposal(db, entry)

    assert approved.proposed_by_bot is False, "approval itself must still succeed"


# ── the pipeline no longer fires it ──────────────────────────────────────────


def test_pipeline_does_not_fire_relationship_proposals():
    """Firing at generation time is the bug: at that moment every new entry is
    still proposed_by_bot=True and therefore invisible to the task."""
    import inspect

    from app.tasks import reminder_tasks

    src = inspect.getsource(reminder_tasks.generate_lore_proposals)
    assert "propose_lore_relationships.delay" not in src

    consolidate = inspect.getsource(reminder_tasks.lore_consolidate_proposals)
    assert "propose_lore_relationships.delay" not in consolidate
