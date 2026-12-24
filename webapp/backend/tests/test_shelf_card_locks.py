"""Two hit point changes to one card at the same moment both count (#1659).

Rows are committed for real: the point is what one transaction sees of
another's, which the ``db`` fixture's single transaction can't show.
"""

import asyncio
from datetime import datetime, timezone

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.session import Session
from app.models.shelf_card import ShelfCard
from app.services import shelf_service
from tests.test_poll_marker_claims import _Committed


@pytest_asyncio.fixture
async def rows(engine):
    made = _Committed(
        async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    )
    try:
        yield made
    finally:
        await made.remove()


async def test_two_hits_at_once_both_count(rows, engine):
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    gm_id = await rows.user("Dana")
    campaign_id = await rows.campaign(gm_id)
    session_id = await rows.session(
        campaign_id, gm_id, "The Ogre Bridge", datetime.now(timezone.utc)
    )
    async with factory() as db:
        card = ShelfCard(
            session_id=session_id,
            card_kind="rule",
            snapshot={"kind": "rule", "stats": {"values": {"hp": 58}}},
        )
        db.add(card)
        await db.commit()
        card_id = card.id

    hit = [{"path": "hp", "op": "add", "value": -5}]
    first_is_worked_out = asyncio.Event()
    let_the_first_save = asyncio.Event()

    async def first():
        async with factory() as db:
            save = db.commit

            async def commit():
                first_is_worked_out.set()
                await let_the_first_save.wait()
                await save()

            db.commit = commit
            session = await db.get(Session, session_id)
            await shelf_service.apply_card_resources(db, session, card_id, hit)

    async def second():
        async with factory() as db:
            session = await db.get(Session, session_id)
            # Read before the first hit lands, as a page that is open would.
            await db.get(ShelfCard, card_id)
            await shelf_service.apply_card_resources(db, session, card_id, hit)

    one = asyncio.create_task(first())
    await asyncio.wait_for(first_is_worked_out.wait(), 10)
    two = asyncio.create_task(second())
    # Long enough for the second to reach the card and wait there.
    await asyncio.sleep(0.3)
    let_the_first_save.set()
    await asyncio.wait_for(asyncio.gather(one, two), 10)

    async with factory() as db:
        card = await db.get(ShelfCard, card_id)
        assert card.resources["hp"]["current"] == 48
