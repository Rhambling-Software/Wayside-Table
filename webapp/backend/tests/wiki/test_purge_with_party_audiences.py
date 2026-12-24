"""Deleting a campaign for good, when something in it is shown to a party.

A party that is an audience can't be deleted (#1672). Deleting the campaign
deletes the party and what is shown to it in one statement, and Postgres may
check the party before a deeper cascade has reached a marker or a post.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from app.database import Base
from app.models.discussion import DiscussionPost, DiscussionThread
from app.models.lore_entry import LoreEntry, LoreRelationship
from app.models.map import Atlas, Map, MapMarker
from app.models.party import Party, ReputationChange
from app.models.shelf_reveal import ShelfReveal
from app.services import campaign_service
from tests.discussions.world import world  # noqa: F401

# ruff: noqa: F811


def _audience_tables() -> set[str]:
    return {t.name for t in Base.metadata.tables.values() if "audience_party_id" in t.c}


async def _everything_for(db, world, party) -> None:
    campaign = world.campaign.id
    shown = {"audience_kind": "party", "audience_party_id": party.id}
    atlas = Atlas(campaign_id=campaign, name="The Lowmoor", **shown)
    db.add(atlas)
    await db.flush()
    page = Map(campaign_id=campaign, atlas_id=atlas.id, name="The ford", **shown)
    db.add(page)
    await db.flush()
    thread = DiscussionThread(
        campaign_id=campaign, kind="discussion", title="Who has the key?", **shown
    )
    db.add_all(
        [
            thread,
            MapMarker(map_id=page.id, kind="note", x=0.5, y=0.5, label="Camp", **shown),
            ShelfReveal(
                session_id=world.played.id, title="A key", player_text="Brass.", **shown
            ),
        ]
    )
    order = LoreEntry(
        campaign_id=campaign, entry_type="organization", title="The Reeves", body=""
    )
    db.add(order)
    await db.flush()
    db.add_all(
        [
            DiscussionPost(thread_id=thread.id, body="Not me.", **shown),
            LoreRelationship(
                campaign_id=campaign,
                from_entry_id=world.article.id,
                to_entry_id=order.id,
                relation_label="owes",
                **shown,
            ),
            ReputationChange(
                campaign_id=campaign,
                party_id=party.id,
                org_entry_id=order.id,
                level_position=1,
                **shown,
            ),
        ]
    )
    world.article.audience_party_id = party.id
    await db.flush()


async def _parties_go_first(db) -> None:
    """Postgres runs a campaign's cascades in the order their constraints were
    made. Make every other one again, so the parties are deleted, and their
    checks queued, before anything shown to them. The migrations leave some of
    them in this order; ``create_all`` does not."""
    # Settle the checks already waiting; a table with one can't be altered.
    await db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    await db.execute(text("SET CONSTRAINTS ALL DEFERRED"))
    rows = await db.execute(
        text(
            "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid)"
            " FROM pg_constraint WHERE contype = 'f'"
            " AND confrelid = 'campaigns'::regclass"
            " AND conrelid <> 'parties'::regclass"
        )
    )
    for table, name, rule in rows.all():
        await db.execute(text(f'ALTER TABLE {table} DROP CONSTRAINT "{name}"'))
        await db.execute(text(f'ALTER TABLE {table} ADD CONSTRAINT "{name}" {rule}'))


@pytest.mark.parametrize("table", sorted(_audience_tables()))
async def test_a_campaign_with_a_party_audience_can_be_deleted_for_good(
    db, world, table
):
    party = Party(campaign_id=world.campaign.id, name="The Lowmoor Irregulars")
    db.add(party)
    await db.flush()
    await _parties_go_first(db)
    await _everything_for(db, world, party)
    # One table at a time, so no order of cascades hides another's failure.
    for other in _audience_tables() - {table}:
        await db.execute(text(f"UPDATE {other} SET audience_party_id = NULL"))
    used = f"SELECT count(*) FROM {table} WHERE audience_party_id IS NOT NULL"
    assert (await db.execute(text(used))).scalar() == 1
    kind, campaign_id = type(world.campaign), world.campaign.id
    db.expunge_all()
    campaign = await db.get(kind, campaign_id)

    await campaign_service.purge_campaign(db, campaign)
    # A real purge commits, which is when a deferred check would refuse.
    await db.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))

    assert (await db.execute(text(used))).scalar() == 0
