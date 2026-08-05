"""Tests for the multi-pass lore pipeline checkpoint indexing."""

import asyncio
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import delete as sa_delete, select

from app.database import AsyncSessionLocal
from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry
from app.models.lore_extract_cache import LoreExtractCache
from app.models.session import (
    LoreGenerationStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.tasks.reminder_tasks import lore_consolidate_proposals, lore_match_chunk_index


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
        "from app.tasks.reminder_tasks import lore_match_chunk_index as f;"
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


def test_reminder_tasks_does_not_use_builtin_hash_for_cache_indexing():
    source = (
        Path(__file__).resolve().parents[1] / "app" / "tasks" / "reminder_tasks.py"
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
        campaign = Campaign(name=f"Lore Campaign {suffix}")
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
        with patch("app.tasks.reminder_tasks.propose_lore_relationships") as mock_rel:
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
