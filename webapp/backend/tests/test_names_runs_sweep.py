"""Only the names runs that were used are kept (#1345).

Every draw of the Names drawer is a ``generation_results`` row. The daily sweep
drops the ones nothing used after a day, and never touches ``name_offers``.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.generation_result import GenerationResult
from app.models.lore_entry import LoreEntry, LoreEntryAlias, LoreType
from app.models.name_offer import NameOffer
from app.models.prep_item import PrepItem
from app.models.user import User
from app.services import generation_result_service as svc
from app.services import name_service

NOW = datetime.now(timezone.utc)


async def _names_run(
    db: AsyncSession,
    campaign: Campaign,
    names: list[str],
    *,
    hours_ago: float = 48,
    tool_id: str = "names",
) -> GenerationResult:
    run = GenerationResult(
        campaign_id=campaign.id,
        tool_id=tool_id,
        params={"kind": "npc", "style": "common"},
        output={"options": [{"name": n, "description": ""} for n in names]},
        status="ready",
        created_at=NOW - timedelta(hours=hours_ago),
    )
    db.add(run)
    await db.flush()
    return run


async def _left(db: AsyncSession, campaign: Campaign) -> set:
    return set(
        await db.scalars(
            select(GenerationResult.id).where(
                GenerationResult.campaign_id == campaign.id
            )
        )
    )


async def test_an_unused_old_names_run_is_deleted_and_the_rest_kept(
    db: AsyncSession, campaign: Campaign
):
    unused = await _names_run(db, campaign, ["Brenna Voss", "Tam Orrin"])
    recent = await _names_run(db, campaign, ["Idle Name"], hours_ago=2)
    other_tool = await _names_run(db, campaign, ["Brenna Voss"], tool_id="rumor")

    saved = await _names_run(db, campaign, ["Odo Marsh", "Pell Dray"])
    db.add(
        LoreEntry(
            campaign_id=campaign.id,
            entry_type=LoreType.npc,
            title="ODO MARSH!",
            body="",
        )
    )
    aliased = await _names_run(db, campaign, ["Wren Hale"])
    holder = LoreEntry(
        campaign_id=campaign.id, entry_type=LoreType.npc, title="Someone", body=""
    )
    db.add(holder)
    await db.flush()
    db.add(LoreEntryAlias(lore_entry_id=holder.id, alias="wren  hale"))

    # Its page is in the bin: the name is no longer held.
    binned = await _names_run(db, campaign, ["Gone Girl"])
    db.add(
        LoreEntry(
            campaign_id=campaign.id,
            entry_type=LoreType.npc,
            title="Gone Girl",
            body="",
            deleted_at=NOW,
        )
    )

    kept = await _names_run(db, campaign, ["Kept Name"])
    db.add(
        PrepItem(
            campaign_id=campaign.id,
            session_id=None,
            section="generated",
            kind="generation",
            generation_result_id=kept.id,
            snapshot={"kind": "generation", "tool_id": "names"},
        )
    )
    await db.flush()

    assert await svc.delete_unused_names_runs(db) == 2

    left = await _left(db, campaign)
    assert left == {recent.id, other_tool.id, saved.id, aliased.id, kept.id}
    assert unused.id not in left
    assert binned.id not in left
    # A second pass finds nothing more.
    assert await svc.delete_unused_names_runs(db) == 0


async def test_a_name_saved_in_another_campaign_does_not_keep_a_run(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    other = Campaign(name="Elsewhere", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    db.add(
        LoreEntry(
            campaign_id=other.id, entry_type=LoreType.npc, title="Tam Orrin", body=""
        )
    )
    run = await _names_run(db, campaign, ["Tam Orrin"])
    await db.flush()

    await svc.delete_unused_names_runs(db)

    assert run.id not in await _left(db, campaign)


async def test_pruning_runs_leaves_the_never_twice_memory_alone(
    db: AsyncSession, campaign: Campaign
):
    options = await name_service.draw(db, campaign.id, "common")
    run = await _names_run(db, campaign, [o["name"] for o in options])
    count = (
        select(func.count())
        .select_from(NameOffer)
        .where(NameOffer.campaign_id == campaign.id)
    )
    before = await db.scalar(count)
    assert before >= len(options)

    assert await svc.delete_unused_names_runs(db) >= 1
    assert run.id not in await _left(db, campaign)

    assert await db.scalar(count) == before
    # And a new draw still leaves out everything offered before.
    again = await name_service.draw(db, campaign.id, "common")
    assert {o["name"] for o in again}.isdisjoint({o["name"] for o in options})
