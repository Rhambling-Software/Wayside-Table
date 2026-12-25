"""Deleting a wiki entry no longer destroys it, or its history (#408).

`lore_entry_versions.lore_entry_id` is ON DELETE CASCADE, so the old hard
delete took the entry's entire edit history with it in the same statement. A GM
who deleted what they thought was a duplicate — and realised afterwards it was
the canonical entry with months of accumulated lore — had nothing to recover
from: not the entry, and not the version list they could have rebuilt it from.

Soft delete only works if *every* read path excludes trashed entries. Missing
one is a silent bug that looks like "the deleted entry is still in the search
results" long after the change that caused it, so there is a test per surface
here rather than one test for the flag.
"""

import uuid
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy import select

from app.models.campaign import Campaign
from app.models.lore_entry import LoreAttachment, LoreEntry, LoreType
from app.models.lore_entry_version import LoreEntryVersion
from app.routers.bot import ask_lore_context
from app.services import files_service, image_service, lore_service, settings_service
from app.tasks.reminder_tasks import _purge_trashed_lore_entries_async

# `same_task_session` (patches `app.database.task_session`) is shared via
# conftest.py — see #457.


async def _entry(db, campaign: Campaign, **overrides) -> LoreEntry:
    fields = {
        "campaign_id": campaign.id,
        "entry_type": LoreType.npc,
        "title": "Marek the Gatekeeper",
        "body": "Guards the eastern gate.",
    }
    fields.update(overrides)
    entry = LoreEntry(**fields)
    db.add(entry)
    await db.flush()
    return entry


async def _trash(db, entry: LoreEntry, *, days_ago: float = 0.0) -> LoreEntry:
    entry.deleted_at = datetime.now(timezone.utc) - timedelta(days=days_ago)
    await db.flush()
    return entry


# ── Delete keeps the entry and its history ────────────────────────────────────


async def test_deleting_an_entry_keeps_the_row_and_its_versions(
    gm_client: AsyncClient, db, campaign: Campaign
):
    """The whole point: the cascade used to take the history in one statement."""
    entry = await _entry(db, campaign)
    await gm_client.patch(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}", json={"body": "Edited once."}
    )

    resp = await gm_client.delete(f"/api/campaigns/{campaign.id}/lore/{entry.id}")
    assert resp.status_code == 204

    still_there = await db.scalar(select(LoreEntry).where(LoreEntry.id == entry.id))
    assert still_there is not None
    assert still_there.deleted_at is not None

    versions = (
        (
            await db.execute(
                select(LoreEntryVersion).where(
                    LoreEntryVersion.lore_entry_id == entry.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(versions) == 1, "the edit history went with the entry"


async def test_delete_records_who_did_it(
    gm_client: AsyncClient, db, campaign: Campaign, gm_user
):
    entry = await _entry(db, campaign)

    await gm_client.delete(f"/api/campaigns/{campaign.id}/lore/{entry.id}")

    await db.refresh(entry)
    assert entry.deleted_by_id == gm_user.id


# ── Every read surface excludes it ────────────────────────────────────────────


async def test_a_trashed_entry_is_gone_from_the_wiki_list(
    gm_client: AsyncClient, db, campaign: Campaign
):
    entry = await _entry(db, campaign)
    await _trash(db, entry)

    entries = await lore_service.list_lore_entries(db, campaign.id)

    assert entry.id not in {e.id for e in entries}


async def test_a_trashed_entry_is_gone_from_search(
    gm_client: AsyncClient, db, campaign: Campaign
):
    entry = await _entry(db, campaign, title="Findable Fortress")
    await _trash(db, entry)

    entries = await lore_service.list_lore_entries(db, campaign.id, search="Findable")

    assert entries == []


async def test_a_trashed_proposal_is_gone_from_the_proposal_queue(
    db, campaign: Campaign
):
    entry = await _entry(
        db, campaign, proposed_by_bot=True, bot_proposed_at=datetime.now(timezone.utc)
    )
    await _trash(db, entry)

    proposals = await lore_service.list_bot_proposals(db, campaign.id)

    assert entry.id not in {e.id for e in proposals}


async def test_a_trashed_proposal_is_gone_from_the_proposal_count(
    db, campaign: Campaign
):
    """The count is the pager's X-Total-Count, not just a badge (#524).

    It was the one proposal surface without the filter, so it promised a page
    of suggestions that came back empty — and disagreed with the dashboard's
    "Needs you" figure, which has always counted correctly.
    """
    live = await _entry(
        db, campaign, proposed_by_bot=True, bot_proposed_at=datetime.now(timezone.utc)
    )
    trashed = await _entry(
        db,
        campaign,
        title="Withdrawn suggestion",
        proposed_by_bot=True,
        bot_proposed_at=datetime.now(timezone.utc),
    )
    await _trash(db, trashed)

    total = await lore_service.count_bot_proposals(db, campaign.id)
    listed = await lore_service.list_bot_proposals(db, campaign.id)

    assert total == 1
    assert total == len(listed), "the count and the page it describes must agree"
    assert {e.id for e in listed} == {live.id}


async def test_the_single_entry_getter_does_not_return_it(db, campaign: Campaign):
    """The getter almost every endpoint funnels through."""
    entry = await _entry(db, campaign)
    await _trash(db, entry)

    assert await lore_service.get_lore_entry(db, entry.id, campaign.id) is None


async def test_the_getter_returns_it_when_asked_to(db, campaign: Campaign):
    """Restore and purge are the two callers that legitimately need one."""
    entry = await _entry(db, campaign)
    await _trash(db, entry)

    found = await lore_service.get_lore_entry(
        db, entry.id, campaign.id, include_deleted=True
    )

    assert found is not None and found.id == entry.id


async def test_a_trashed_entry_404s_from_the_api(
    gm_client: AsyncClient, db, campaign: Campaign
):
    entry = await _entry(db, campaign)
    await _trash(db, entry)

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/lore/{entry.id}")

    assert resp.status_code == 404


async def test_a_trashed_entry_cannot_be_edited(
    gm_client: AsyncClient, db, campaign: Campaign
):
    """Otherwise an edit resurrects it into every list without a restore."""
    entry = await _entry(db, campaign)
    await _trash(db, entry)

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}/lore/{entry.id}", json={"body": "Sneaky edit."}
    )

    assert resp.status_code == 404


async def test_a_trashed_proposal_cannot_be_approved(
    gm_client: AsyncClient, db, campaign: Campaign
):
    """Approving it used to half-resurrect it into nothing at all (#630).

    `approve_lore_proposal` clears `proposed_by_bot` but not `deleted_at`, so
    the entry came out neither a proposal nor a visible entry: in the trash,
    counting down to the purge, with the GM shown a success response. This is
    the one proposal path that does not funnel through `get_lore_entry`.
    """
    entry = await _entry(
        db, campaign, proposed_by_bot=True, bot_proposed_at=datetime.now(timezone.utc)
    )
    await _trash(db, entry)

    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/lore/{entry.id}/approve")

    assert resp.status_code == 404

    await db.refresh(entry)
    assert entry.deleted_at is not None, "it must still be in the trash"
    assert (
        entry.proposed_by_bot is True
    ), "and still a proposal, so restoring it puts it back in the queue"


async def test_a_live_proposal_can_still_be_approved(
    gm_client: AsyncClient, db, campaign: Campaign
):
    """The guard must not cost the ordinary case."""
    entry = await _entry(
        db, campaign, proposed_by_bot=True, bot_proposed_at=datetime.now(timezone.utc)
    )

    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/lore/{entry.id}/approve")

    assert resp.status_code == 200

    await db.refresh(entry)
    assert entry.proposed_by_bot is False
    assert entry.deleted_at is None


# ── Restore ───────────────────────────────────────────────────────────────────


async def test_a_trashed_entry_can_be_restored(
    gm_client: AsyncClient, db, campaign: Campaign
):
    entry = await _entry(db, campaign)
    await _trash(db, entry)

    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/lore/{entry.id}/restore")

    assert resp.status_code == 200
    await db.refresh(entry)
    assert entry.deleted_at is None
    entries = await lore_service.list_lore_entries(db, campaign.id)
    assert entry.id in {e.id for e in entries}


async def test_restoring_something_that_is_not_deleted_is_a_conflict(
    gm_client: AsyncClient, db, campaign: Campaign
):
    entry = await _entry(db, campaign)

    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/lore/{entry.id}/restore")

    assert resp.status_code == 409


async def test_the_trash_list_shows_what_is_in_it_and_when_it_goes(
    gm_client: AsyncClient, db, campaign: Campaign
):
    entry = await _entry(db, campaign, title="On Its Way Out")
    await _trash(db, entry)
    # A live entry too, or this test passes with no filter at all: with nothing
    # live to leak, "show the trash" and "show everything" look identical.
    await _entry(db, campaign, title="Still In Use")

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/lore-trash")

    assert resp.status_code == 200
    rows = resp.json()
    titles = {r["title"] for r in rows}
    assert titles == {"On Its Way Out"}, "the live wiki showed up in the trash"
    assert rows[0]["purge_at"] is not None, "a trash view with no countdown is a list"


async def test_a_player_cannot_see_or_restore_the_trash(
    player_client: AsyncClient, db, campaign_with_player: Campaign
):
    entry = await _entry(db, campaign_with_player)
    await _trash(db, entry)

    assert (
        await player_client.get(f"/api/campaigns/{campaign_with_player.id}/lore-trash")
    ).status_code == 403
    assert (
        await player_client.post(
            f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}/restore"
        )
    ).status_code == 403


# ── Purge ─────────────────────────────────────────────────────────────────────


async def test_the_purge_leaves_an_entry_still_inside_its_grace(
    db, campaign: Campaign, same_task_session
):
    entry = await _entry(db, campaign)
    await _trash(db, entry, days_ago=3)
    await db.commit()

    counts = await _purge_trashed_lore_entries_async()

    assert counts["purged"] == 0
    assert await db.scalar(select(LoreEntry).where(LoreEntry.id == entry.id))


async def test_the_purge_removes_an_entry_past_its_grace(
    db, campaign: Campaign, same_task_session
):
    entry = await _entry(db, campaign)
    await _trash(db, entry, days_ago=90)
    await db.commit()

    counts = await _purge_trashed_lore_entries_async()

    assert counts["purged"] == 1
    assert await db.scalar(select(LoreEntry).where(LoreEntry.id == entry.id)) is None


async def test_the_purge_takes_the_pages_files_and_only_those(
    db, campaign: Campaign, same_task_session, media_root
):
    """Nothing else removed them: the rows that named them cascade away (#1598)."""

    async def with_files(entry):
        picture = image_service._media_dir(campaign.id, entry.id) / "image.png"
        picture.parent.mkdir(parents=True)
        picture.write_bytes(b"x")
        relative = f"campaigns/{campaign.id}/files/{uuid.uuid4()}.txt"
        attached = files_service.absolute_path(campaign.id, relative)
        attached.parent.mkdir(parents=True, exist_ok=True)
        attached.write_bytes(b"y")
        db.add(
            LoreAttachment(lore_entry_id=entry.id, kind="text", path=relative, bytes=1)
        )
        await db.flush()
        return picture, attached

    old = await _entry(db, campaign, title="Long Gone")
    kept = await _entry(db, campaign, title="In use")
    gone, stay = await with_files(old), await with_files(kept)
    await _trash(db, old, days_ago=90)

    assert (await _purge_trashed_lore_entries_async())["purged"] == 1

    assert not any(path.exists() for path in gone)
    assert all(path.exists() for path in stay)


async def test_the_purge_never_touches_a_live_entry(
    db, campaign: Campaign, same_task_session
):
    """The bug that would be worst: a sweep that deletes what is in use."""
    live = await _entry(db, campaign, title="Very Much In Use")
    old = await _entry(db, campaign, title="Long Gone")
    await _trash(db, old, days_ago=90)
    await db.commit()

    await _purge_trashed_lore_entries_async()

    assert await db.scalar(select(LoreEntry).where(LoreEntry.id == live.id))


async def test_the_purge_is_a_noop_when_the_trash_is_empty(
    db, campaign: Campaign, same_task_session
):
    await _entry(db, campaign)
    await db.commit()

    counts = await _purge_trashed_lore_entries_async()

    assert counts == {"considered": 0, "purged": 0}


async def test_the_purge_takes_the_version_history_with_it(
    db, campaign: Campaign, same_task_session
):
    """Waiting is the point; once the grace is spent the cascade is correct."""
    entry = await _entry(db, campaign)
    db.add(
        LoreEntryVersion(
            lore_entry_id=entry.id,
            entry_type=LoreType.npc.value,
            title=entry.title,
            body="An earlier body.",
        )
    )
    await _trash(db, entry, days_ago=90)
    await db.commit()

    await _purge_trashed_lore_entries_async()

    remaining = (
        (
            await db.execute(
                select(LoreEntryVersion).where(
                    LoreEntryVersion.lore_entry_id == entry.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert remaining == []


async def test_the_purge_records_what_it_destroyed(
    db, campaign: Campaign, same_task_session
):
    """After this commit the audit entry is the only record they existed."""
    from app.models.audit_log import AuditLog

    entry = await _entry(db, campaign, title="Worth Naming")
    await _trash(db, entry, days_ago=90)
    await db.commit()

    await _purge_trashed_lore_entries_async()

    row = await db.scalar(
        select(AuditLog)
        .where(AuditLog.event == "lore.trash_purged")
        .order_by(AuditLog.created_at.desc())
        .limit(1)
    )
    assert row is not None
    assert "Worth Naming" in row.context["titles"]


async def test_the_purge_follows_the_administrators_grace(
    db, campaign: Campaign, same_task_session
):
    """#1600: with a 120-day trash, 90 days is not long enough."""
    await settings_service.set_setting(
        db, settings_service.KEY_TRASH_RETENTION_DAYS, {"days": 120}
    )
    entry = await _entry(db, campaign)
    await _trash(db, entry, days_ago=90)
    await db.commit()

    assert (await _purge_trashed_lore_entries_async())["purged"] == 0
    assert await db.get(LoreEntry, entry.id) is not None


async def test_a_page_in_the_trash_answers_no_question_in_discord(
    db, campaign: Campaign
):
    """#1600: `/ask` posts to the channel, so a deleted page stays out of it."""
    await _entry(db, campaign, title="Odile Marsh")
    await _trash(db, await _entry(db, campaign, title="Halvard Crane"))

    titles = [page["title"] for page in await ask_lore_context(db, campaign.id)]

    assert titles == ["Odile Marsh"]


# ── The retention floor ───────────────────────────────────────────────────────


async def test_the_grace_period_is_a_floor_not_a_preference(db):
    """A stored value below the floor is clamped, as with audio (#427)."""
    from app.services.settings_service import (
        KEY_TRASH_RETENTION_DAYS,
        get_trash_retention_days,
        set_setting,
    )

    await set_setting(db, KEY_TRASH_RETENTION_DAYS, {"days": 0})

    assert await get_trash_retention_days(db) >= 7


async def test_a_longer_grace_is_honoured(db):
    from app.services.settings_service import (
        KEY_TRASH_RETENTION_DAYS,
        get_trash_retention_days,
        set_setting,
    )

    await set_setting(db, KEY_TRASH_RETENTION_DAYS, {"days": 120})

    assert await get_trash_retention_days(db) == 120
