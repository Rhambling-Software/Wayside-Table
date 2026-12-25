"""Tests for the multi-pass lore pipeline checkpoint indexing."""

import asyncio
import json
import os
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from sqlalchemy import delete as sa_delete, select, update
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

import pytest
from celery.exceptions import Retry as CeleryRetry

from app.database import AsyncSessionLocal
from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_extract_cache import LoreExtractCache
from app.models.session import (
    LoreGenerationStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.tasks import wiki_tasks
from app.tasks.wiki_tasks import (
    clear_wiki_suggestions,
    lore_consolidate_proposals,
    lore_match_chunk_index,
)


# Precomputed from sha1(entry_type); they must never change or previously
# checkpointed cache rows become unreachable.
_KNOWN_INDICES = {
    "npc": -2264,
    "location": -8788,
    "concept": -5198,
    "item": -6992,
}


def test_lore_match_chunk_index_matches_precomputed_constants():
    for entry_type, expected in _KNOWN_INDICES.items():
        assert lore_match_chunk_index(entry_type) == expected
        assert lore_match_chunk_index(entry_type) < 0


def test_lore_match_chunk_index_is_stable_across_interpreter_seeds():
    """The index must survive a worker restart, i.e. a new PYTHONHASHSEED."""
    script = (
        "import json;"
        "from app.tasks.wiki_tasks import lore_match_chunk_index as f;"
        "print(json.dumps({'helper': f('npc'), 'builtin': hash('npc')}))"
    )
    results = []
    for seed in ("0", "1"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(Path(__file__).resolve().parents[1]),
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        results.append(json.loads(proc.stdout.strip().splitlines()[-1]))

    assert results[0]["helper"] == results[1]["helper"] == lore_match_chunk_index("npc")
    # Sanity check that the seeds really did differ — otherwise the test above
    # proves nothing about hash-seed independence.
    assert results[0]["builtin"] != results[1]["builtin"]


def test_the_wiki_tasks_do_not_use_builtin_hash_for_cache_indexing():
    source = (
        Path(__file__).resolve().parents[1] / "app" / "tasks" / "wiki_tasks.py"
    ).read_text(encoding="utf-8")
    assert "abs(hash(" not in source
    assert "hash(entry_type)" not in source


async def test_lore_consolidate_finds_match_rows_written_by_helper(engine):
    """Consolidation must locate the rows lore_match_category checkpointed."""
    suffix = uuid.uuid4()
    async with AsyncSessionLocal() as db:
        gm = User(
            oidc_sub=f"lore-gm-{suffix}",
            oidc_issuer="http://test-issuer",
            display_name="Lore GM",
            email=f"lore-{suffix}@test.example",
        )
        db.add(gm)
        await db.flush()
        campaign = Campaign(name=f"Lore Campaign {suffix}", owner_id=gm.id)
        db.add(campaign)
        await db.flush()
        session = Session(
            campaign_id=campaign.id,
            title="Lore Session",
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.completed,
            created_by=gm.id,
            lore_generation_status=LoreGenerationStatus.matching,
        )
        db.add(session)
        await db.flush()

        for entry_type, title in (
            ("npc", "Grim the Smith"),
            ("location", "Ashfen Bog"),
        ):
            db.add(
                LoreExtractCache(
                    session_id=session.id,
                    chunk_index=lore_match_chunk_index(entry_type),
                    extracts=[
                        {
                            "title": title,
                            "body": f"A {entry_type} introduced this session.",
                            "entry_type": entry_type,
                        }
                    ],
                )
            )
        await db.commit()
        session_id = session.id
        campaign_id = campaign.id
        gm_id = gm.id

    try:
        with patch("app.tasks.wiki_tasks.propose_lore_relationships") as mock_rel:
            await asyncio.to_thread(
                lore_consolidate_proposals.run,
                str(session_id),
                ["npc", "location"],
            )
        # Relationship proposals are deliberately NOT fired here any more
        # (#286). This task only considers entries with proposed_by_bot=False,
        # and everything it has just written is an unapproved proposal — firing
        # now ran over a set that structurally excluded the new material.
        # lore_service.approve_lore_proposal schedules it instead, when entries
        # actually become canon.
        mock_rel.delay.assert_not_called()

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed is not None
            assert refreshed.lore_generation_status == LoreGenerationStatus.ready
            assert refreshed.lore_generation_error is None

            leftover = (
                (
                    await db.execute(
                        select(LoreExtractCache).where(
                            LoreExtractCache.session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert leftover == []

            proposals = (
                (
                    await db.execute(
                        select(LoreEntry).where(
                            LoreEntry.linked_session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert {p.title for p in proposals} == {"Grim the Smith", "Ashfen Bog"}
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(
                sa_delete(LoreEntry).where(LoreEntry.campaign_id == campaign_id)
            )
            await db.execute(sa_delete(Session).where(Session.id == session_id))
            await db.execute(sa_delete(Campaign).where(Campaign.id == campaign_id))
            await db.execute(sa_delete(User).where(User.id == gm_id))
            await db.commit()


async def _make_matching_session(db, *, match_types: tuple[str, ...]):
    """Create a campaign/GM/session with match-result cache rows for
    ``match_types`` only — the shared setup for the two tests below."""
    suffix = uuid.uuid4()
    gm = User(
        oidc_sub=f"lore-gm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="Lore GM",
        email=f"lore-{suffix}@test.example",
    )
    db.add(gm)
    await db.flush()
    campaign = Campaign(name=f"Lore Campaign {suffix}", owner_id=gm.id)
    db.add(campaign)
    await db.flush()
    session = Session(
        campaign_id=campaign.id,
        title="Lore Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm.id,
        lore_generation_status=LoreGenerationStatus.matching,
    )
    db.add(session)
    await db.flush()

    for entry_type in match_types:
        db.add(
            LoreExtractCache(
                session_id=session.id,
                chunk_index=lore_match_chunk_index(entry_type),
                extracts=[
                    {
                        "title": f"{entry_type.title()} Entry",
                        "body": f"A {entry_type} introduced this session.",
                        "entry_type": entry_type,
                    }
                ],
            )
        )
    await db.commit()
    return gm, campaign, session


async def test_consolidate_waiting_for_match_tasks_retries_exactly_once(engine):
    """The regression at the heart of #609.

    ``self.retry()`` raises ``celery.exceptions.Retry``, itself an
    ``Exception`` — so the task's outer ``except Exception`` used to catch it
    and call ``task.retry()`` a *second* time, publishing two copies of the
    same retry message with the same countdown. Both would eventually see all
    match rows present and run the write below concurrently. Patching
    ``.retry`` the same way test_provider_concurrency.py does — replacing the
    bound method rather than stubbing a fake task object — exercises the
    exact call the outer handler would otherwise make a second time.
    """
    async with AsyncSessionLocal() as db:
        gm, campaign, session = await _make_matching_session(
            db,
            match_types=("npc",),  # "location" is deliberately missing
        )
        session_id = session.id
        campaign_id = campaign.id
        gm_id = gm.id

    retries: list[dict] = []

    def _fake_retry(**kwargs):
        retries.append(kwargs)
        return CeleryRetry()

    try:
        with patch.object(lore_consolidate_proposals, "retry", _fake_retry):
            with pytest.raises(CeleryRetry):
                await asyncio.to_thread(
                    lore_consolidate_proposals.run,
                    str(session_id),
                    ["npc", "location"],
                )

        assert len(retries) == 1, (
            "the Retry from self.retry() must reach the caller once, not be "
            "caught and retried a second time by _retry_unless_permanent"
        )

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed is not None
            # Still `matching` — a wait is not a failure and must not touch
            # the session's status.
            assert refreshed.lore_generation_status == LoreGenerationStatus.matching
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(
                sa_delete(LoreEntry).where(LoreEntry.campaign_id == campaign_id)
            )
            await db.execute(sa_delete(Session).where(Session.id == session_id))
            await db.execute(sa_delete(Campaign).where(Campaign.id == campaign_id))
            await db.execute(sa_delete(User).where(User.id == gm_id))
            await db.commit()


async def test_consolidate_delivered_twice_writes_suggestions_once(engine):
    """Celery delivers at least once regardless of the Retry leak above, so
    the write has to be idempotent on its own (#609).

    Runs the *same* consolidation twice over a finished state, exactly as two
    deliveries of the same message would if both reached the row lock in
    turn — the second must find the session already ``ready`` with nothing
    left in the cache, and return without writing anything a second time.
    """
    async with AsyncSessionLocal() as db:
        gm, campaign, session = await _make_matching_session(
            db, match_types=("npc", "location")
        )
        session_id = session.id
        campaign_id = campaign.id
        gm_id = gm.id

    try:
        with patch("app.tasks.wiki_tasks.propose_lore_relationships"):
            await asyncio.to_thread(
                lore_consolidate_proposals.run,
                str(session_id),
                ["npc", "location"],
            )
            # A second delivery of the exact same message, over what the
            # first delivery left behind.
            await asyncio.to_thread(
                lore_consolidate_proposals.run,
                str(session_id),
                ["npc", "location"],
            )

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed is not None
            assert refreshed.lore_generation_status == LoreGenerationStatus.ready

            proposals = (
                (
                    await db.execute(
                        select(LoreEntry).where(
                            LoreEntry.linked_session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            # One of each, not two — the second delivery must not have
            # re-run create_bot_lore_proposals' delete-then-insert.
            assert {p.title for p in proposals} == {"Npc Entry", "Location Entry"}
            assert len(proposals) == 2
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(
                sa_delete(LoreEntry).where(LoreEntry.campaign_id == campaign_id)
            )
            await db.execute(sa_delete(Session).where(Session.id == session_id))
            await db.execute(sa_delete(Campaign).where(Campaign.id == campaign_id))
            await db.execute(sa_delete(User).where(User.id == gm_id))
            await db.commit()


async def test_clear_wiki_suggestions_deletes_pending_leaves_approved_resets_status(
    engine,
):
    """#610 — a summary edit invalidates whatever wiki suggestions were
    extracted from the old text.

    Deletes the still-pending bot proposals for the session, leaves an
    already-approved entry (``proposed_by_bot == False``) completely alone,
    and resets ``lore_generation_status``/``error``/``progress_at`` to NULL —
    the same state a session is in before "Suggest wiki updates" is ever
    pressed, which is what sends the session page's button back to offering
    a fresh run.
    """
    suffix = uuid.uuid4()
    async with AsyncSessionLocal() as db:
        gm = User(
            oidc_sub=f"lore-gm-{suffix}",
            oidc_issuer="http://test-issuer",
            display_name="Lore GM",
            email=f"lore-{suffix}@test.example",
        )
        db.add(gm)
        await db.flush()
        campaign = Campaign(name=f"Lore Campaign {suffix}", owner_id=gm.id)
        db.add(campaign)
        await db.flush()
        session = Session(
            campaign_id=campaign.id,
            title="Lore Session",
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.completed,
            created_by=gm.id,
            lore_generation_status=LoreGenerationStatus.ready,
            lore_generation_error=None,
            lore_generation_progress_at=datetime.now(timezone.utc),
        )
        db.add(session)
        await db.flush()

        pending = LoreEntry(
            campaign_id=campaign.id,
            entry_type=LoreType.npc,
            title="Pending Bot NPC",
            body="Not yet reviewed.",
            linked_session_id=session.id,
            proposed_by_bot=True,
        )
        approved = LoreEntry(
            campaign_id=campaign.id,
            entry_type=LoreType.npc,
            title="Approved NPC",
            body="Already accepted by the GM.",
            linked_session_id=session.id,
            proposed_by_bot=False,
        )
        # What a run still going has read (#1696).
        read = LoreExtractCache(session_id=session.id, chunk_index=0, extracts=[])
        db.add_all([pending, approved, read])
        await db.commit()

        session_id = session.id
        campaign_id = campaign.id
        gm_id = gm.id
        approved_id = approved.id

    try:
        await asyncio.to_thread(clear_wiki_suggestions.run, str(session_id))

        async with AsyncSessionLocal() as db:
            refreshed = await db.get(Session, session_id)
            assert refreshed is not None
            assert refreshed.lore_generation_status is None
            assert refreshed.lore_generation_error is None
            assert refreshed.lore_generation_progress_at is None
            assert not await db.scalar(
                select(LoreExtractCache.id).where(
                    LoreExtractCache.session_id == session_id
                )
            )

            remaining = (
                (
                    await db.execute(
                        select(LoreEntry).where(
                            LoreEntry.linked_session_id == session_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert {e.id for e in remaining} == {approved_id}
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(
                sa_delete(LoreEntry).where(LoreEntry.campaign_id == campaign_id)
            )
            await db.execute(sa_delete(Session).where(Session.id == session_id))
            await db.execute(sa_delete(Campaign).where(Campaign.id == campaign_id))
            await db.execute(sa_delete(User).where(User.id == gm_id))
            await db.commit()


@pytest.mark.parametrize(
    "step",
    ["single", "extract", "dedupe", "dedupe later", "match", "consolidate", "saved"],
)
async def test_a_run_cleared_meanwhile_writes_nothing_more(engine, step):
    """Its summary changed and its suggestions were cleared (#1696), before the
    step began or while its model answered."""
    from app.services import lore_service, lore_writer, settings_service

    async with AsyncSessionLocal() as db:
        gm, campaign, session = await _make_matching_session(
            db, match_types=("npc",) if step in ("consolidate", "saved") else ()
        )
        session.summary = "New."
        if step == "dedupe later":
            db.add(
                LoreExtractCache(
                    session_id=session.id, chunk_index=0, extracts=[{"title": "A"}]
                )
            )
        await db.commit()
    sid = session.id

    async def _clear():
        # Its own engine: the step runs in another thread's loop.
        own = create_async_engine(os.environ["TEST_DATABASE_URL"], poolclass=NullPool)
        async with own.begin() as other:
            await other.execute(
                update(Session)
                .where(Session.id == sid)
                .values(lore_generation_status=None)
            )
        await own.dispose()

    def _then_cleared(answer=None):
        async def _call(*args, **kwargs):
            made = await answer(*args, **kwargs) if callable(answer) else answer
            await _clear()
            return made

        return _call

    if step in ("dedupe", "consolidate"):
        await _clear()
    found = [{"title": "A", "body": "B", "entry_type": "npc"}]
    run, args = {
        "single": (wiki_tasks.generate_lore_proposals, ()),
        "extract": (wiki_tasks.lore_chunk_extract, ("text", 0)),
        "dedupe": (wiki_tasks.lore_deduplicate_extracts, ()),
        "dedupe later": (wiki_tasks.lore_deduplicate_extracts, ()),
        "match": (wiki_tasks.lore_match_category, ("npc", found, ["npc"])),
        "consolidate": (lore_consolidate_proposals, (["npc"],)),
        "saved": (lore_consolidate_proposals, (["npc"],)),
    }[step]
    try:
        with (
            patch.object(settings_service, "require_llm_config", AsyncMock()),
            patch.object(
                settings_service,
                "get_lore_pipeline_mode",
                AsyncMock(return_value=settings_service.LORE_PIPELINE_SINGLE_PASS),
            ),
            patch.object(
                lore_service, "generate_session_lore_proposals", _then_cleared()
            ),
            patch.object(lore_writer, "extract_lore_from_chunk", _then_cleared(found)),
            patch.object(lore_writer, "deduplicate_extracts", _then_cleared(found)),
            patch.object(lore_writer, "match_extracts_to_lore", _then_cleared(found)),
            patch.object(
                lore_service,
                "create_bot_lore_proposals",
                _then_cleared(lore_service.create_bot_lore_proposals),
            ),
            patch.object(wiki_tasks.lore_match_category, "delay") as matching,
            patch.object(lore_consolidate_proposals, "apply_async") as consolidating,
            patch.object(wiki_tasks, "propose_lore_relationships"),
        ):
            await asyncio.to_thread(run.run, str(sid), *args)

        matching.assert_not_called()
        consolidating.assert_not_called()
        async with AsyncSessionLocal() as db:
            assert (await db.get(Session, sid)).lore_generation_status is None
            if step in ("extract", "match"):
                assert not await db.scalar(
                    select(LoreExtractCache.id).where(
                        LoreExtractCache.session_id == sid
                    )
                )
            if step == "consolidate":
                assert not await db.scalar(
                    select(LoreEntry.id).where(LoreEntry.linked_session_id == sid)
                )
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(
                sa_delete(LoreEntry).where(LoreEntry.campaign_id == campaign.id)
            )
            await db.execute(sa_delete(Session).where(Session.id == sid))
            await db.execute(sa_delete(Campaign).where(Campaign.id == campaign.id))
            await db.execute(sa_delete(User).where(User.id == gm.id))
            await db.commit()


async def test_a_failed_single_pass_does_not_quote_the_exception(engine):
    from app.services import lore_service, settings_service

    async with AsyncSessionLocal() as db:
        gm, campaign, session = await _make_matching_session(db, match_types=())
        session.summary = "New."
        await db.commit()
    sid = session.id
    try:
        with (
            patch.object(settings_service, "require_llm_config", AsyncMock()),
            patch.object(
                settings_service,
                "get_lore_pipeline_mode",
                AsyncMock(return_value=settings_service.LORE_PIPELINE_SINGLE_PASS),
            ),
            patch.object(
                lore_service,
                "generate_session_lore_proposals",
                AsyncMock(side_effect=RuntimeError("llama.cpp returned 500: trace")),
            ),
        ):
            await asyncio.to_thread(wiki_tasks.generate_lore_proposals.run, str(sid))

        async with AsyncSessionLocal() as db:
            assert (await db.get(Session, sid)).lore_generation_error == (
                "Wayside Table couldn't suggest wiki updates. Try again."
            )
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(sa_delete(Session).where(Session.id == sid))
            await db.execute(sa_delete(Campaign).where(Campaign.id == campaign.id))
            await db.execute(sa_delete(User).where(User.id == gm.id))
            await db.commit()
