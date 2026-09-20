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

The task and its debounce key are campaign-scoped, not session-scoped (#289):
the work itself queries every approved entry in the campaign regardless of
which session (if any) they're linked to, so keying the debounce on session
both skipped hand-written entries with no linked_session_id entirely and let
two sessions in the same campaign schedule duplicate passes over the same
entry set.
"""

from unittest.mock import patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.lore_entry import LoreEntry, LoreType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.services import lore_service

_TASK = "app.tasks.reminder_tasks.propose_lore_relationships"
# approve_lore_proposal also enqueues the entry-summary task (#285); left
# unmocked it attempts a real broker connection and stalls the suite.
_SUMMARY_TASK = "app.tasks.reminder_tasks.generate_lore_entry_summary"


class _FakeRedis:
    """Minimal SET NX EX behaviour — the debounce is the thing under test.

    Also models the focus SET (#289): the ordering between recording a focus
    entry and taking the debounce marker is itself load-bearing, so a fake that
    cannot express both cannot catch getting it wrong.
    """

    def __init__(self, taken=()):
        self.keys = set(taken)
        self.set_calls = []
        self.sets: dict[str, set[str]] = {}

    async def sadd(self, key, *values):
        self.sets.setdefault(key, set()).update(values)

    async def expire(self, key, seconds):
        return True

    async def smembers(self, key):
        return set(self.sets.get(key, set()))

    async def delete(self, key):
        self.sets.pop(key, None)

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


async def _second_campaign(db: AsyncSession, gm_user: User) -> Campaign:
    """An independent second campaign, same GM — for asserting the debounce
    key is scoped per campaign rather than global."""
    c = Campaign(name="Second Test Campaign", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(c)
    await db.flush()
    db.add(CampaignMember(campaign_id=c.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()
    return c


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
    assert task.apply_async.call_args.kwargs["args"] == [str(campaign.id)]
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


async def test_concurrent_approvals_across_two_sessions_in_one_campaign_coalesce(
    db: AsyncSession, campaign: Campaign, gm_user: User, scheduler
):
    """The debounce key is per campaign, not per session (#289) — the task
    reasons over every approved entry in the campaign regardless of which
    session they came from, so two sessions racing to approve concurrently
    must land in the same debounced pass rather than each scheduling their
    own run over a largely overlapping entry set."""
    redis, task = scheduler
    s1 = await _session(db, campaign, gm_user)
    s2 = await _session(db, campaign, gm_user)

    for s in (s1, s2):
        entry = await _proposal(db, campaign, gm_user, s, f"NPC-{s.id}")
        await lore_service.approve_lore_proposal(db, entry)

    assert task.apply_async.call_count == 1
    assert task.apply_async.call_args.kwargs["args"] == [str(campaign.id)]


async def test_approvals_in_different_campaigns_are_scheduled_separately(
    db: AsyncSession, campaign: Campaign, gm_user: User, scheduler
):
    """The debounce key is per campaign — two campaigns must not suppress each
    other."""
    redis, task = scheduler
    c2 = await _second_campaign(db, gm_user)
    s1 = await _session(db, campaign, gm_user)
    s2 = await _session(db, c2, gm_user)

    for c, s in ((campaign, s1), (c2, s2)):
        entry = await _proposal(db, c, gm_user, s, f"NPC-{s.id}")
        await lore_service.approve_lore_proposal(db, entry)

    assert task.apply_async.call_count == 2


async def test_entry_without_a_linked_session_is_still_scheduled(
    db: AsyncSession, campaign: Campaign, gm_user: User, scheduler
):
    """A GM-authored entry with no linked_session_id used to be silently
    dropped (schedule_relationship_proposals returned early on session_id is
    None). The work is campaign-scoped, so a hand-written NPC is just as
    eligible for relationship suggestions as one that came out of a
    transcript (#289)."""
    redis, task = scheduler
    entry = LoreEntry(
        campaign_id=campaign.id,
        created_by=gm_user.id,
        entry_type=LoreType.npc,
        title="Unlinked",
        body="Written by hand, not extracted from a session.",
        proposed_by_bot=True,
        linked_session_id=None,
    )
    db.add(entry)
    await db.flush()

    await lore_service.approve_lore_proposal(db, entry)

    task.apply_async.assert_called_once()
    assert task.apply_async.call_args.kwargs["args"] == [str(campaign.id)]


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


# ── The focus set: what was just approved steers the pass (#289) ─────────────
#
# Campaign scoping removed the single triggering session and with it the
# "[appeared this session]" flag that told the model which pairs mattered.
# Without a replacement a mature wiki is a flat list of a hundred entries with
# no reason to prefer any pair — the pass still runs, but its suggestions get
# worse the more lore a campaign accumulates, which is exactly backwards.
# Approval is the trigger, so what was approved is the focus.


async def test_an_approval_records_its_entry_as_focus(
    db: AsyncSession, campaign: Campaign, gm_user: User, scheduler
):
    redis, _ = scheduler
    session = await _session(db, campaign, gm_user)
    entry = await _proposal(db, campaign, gm_user, session, "Selle")

    await lore_service.approve_lore_proposal(db, entry)

    assert redis.sets[f"lore_rel_focus:{campaign.id}"] == {str(entry.id)}


async def test_focus_is_recorded_even_when_a_pass_is_already_scheduled(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The reason the focus is recorded *before* the debounce check.

    A GM approving eight entries schedules one pass; approvals two through
    eight land inside the open window and return early. Record the focus after
    that check and seven of the eight entries are invisible to the very pass
    they were folded into.
    """
    session = await _session(db, campaign, gm_user)
    first = await _proposal(db, campaign, gm_user, session, "Selle")
    second = await _proposal(db, campaign, gm_user, session, "Marrow")

    redis = _FakeRedis()
    with (
        patch("redis.asyncio.from_url", return_value=redis),
        patch(_SUMMARY_TASK),
        patch(_TASK) as task,
    ):
        await lore_service.approve_lore_proposal(db, first)
        await lore_service.approve_lore_proposal(db, second)

    assert redis.sets[f"lore_rel_focus:{campaign.id}"] == {
        str(first.id),
        str(second.id),
    }
    # Still one pass, not two — the debounce is unaffected by the focus write.
    assert task.apply_async.call_count == 1


async def test_collecting_the_focus_clears_it_for_the_next_window(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Read-and-clear, or every later pass inherits a stale focus forever."""
    session = await _session(db, campaign, gm_user)
    entry = await _proposal(db, campaign, gm_user, session, "Selle")

    redis = _FakeRedis()
    with (
        patch("redis.asyncio.from_url", return_value=redis),
        patch(_SUMMARY_TASK),
        patch(_TASK),
    ):
        await lore_service.approve_lore_proposal(db, entry)
        first = await lore_service.collect_relationship_focus(campaign.id)
        second = await lore_service.collect_relationship_focus(campaign.id)

    assert first == {entry.id}
    assert second == set()


async def test_an_unreadable_focus_set_runs_unfocused_rather_than_failing():
    """Redis is a nice-to-have here. Losing the steer must not lose the pass."""
    import uuid as _uuid

    with patch("redis.asyncio.from_url", side_effect=RuntimeError("redis down")):
        assert await lore_service.collect_relationship_focus(_uuid.uuid4()) == set()
