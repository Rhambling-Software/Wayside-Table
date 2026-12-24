"""Editing a page whose facts or events name something that is gone (#1596).

A fact or an event keeps the id of the page, session or milestone it names.
When that is deleted for good the id stays, and saving any *other* row sends it
back: the dead link is left out then, and the rest is saved. An id the page
never had is still refused.
"""

from __future__ import annotations

import uuid

import pytest

from app.models.lore_entry import LoreEntry, LoreType
from app.models.milestone import Milestone
from tests.wiki.test_infobox import _base, _page


def _fact(label: str, value: str, **links) -> dict:
    return {"id": label, "label": label, "value": value, **links}


def _event(title: str, **links) -> dict:
    return {"id": title, "title": title, **links}


async def _saved(api, who, url, **body) -> dict:
    r = await api(who, "PATCH", url, json=body)
    assert r.status_code == 200, r.text
    return r.json()


async def test_a_fact_that_links_to_a_purged_page_does_not_block_the_rest(
    api, world, db
):
    inn = await _page(db, world, "The Drowned Lantern", LoreType.business)
    npc = await _page(db, world, "Ysolde Marsh", LoreType.npc)
    url = f"{_base(world)}/lore/{npc.id}"
    home = _fact("Home", "The inn", related_entry_id=str(inn.id))
    await _saved(api, "dana", url, sidebar_fields=[home])

    await db.delete(inn)
    await db.flush()
    await _saved(api, "dana", url, sidebar_fields=[home, _fact("Age", "41")])

    await db.refresh(npc)
    assert [(f["label"], f["value"]) for f in npc.sidebar_fields] == [
        ("Home", "The inn"),
        ("Age", "41"),
    ]
    assert npc.sidebar_fields[0]["related_entry_id"] is None


async def test_an_event_that_names_a_deleted_milestone_does_not_block_the_rest(
    api, world, db
):
    milestone = Milestone(campaign_id=world.campaign.id, title="The gate falls")
    db.add(milestone)
    await db.flush()
    town = await _page(db, world, "Kettlebridge", LoreType.settlement)
    url = f"{_base(world)}/lore/{town.id}"
    fell = _event(
        "The gate falls",
        milestone_id=str(milestone.id),
        session_id=str(world.played.id),
    )
    await _saved(api, "dana", url, timeline_events=[fell])

    await db.delete(milestone)
    await db.flush()
    await _saved(api, "dana", url, timeline_events=[fell, _event("Rebuilt")])

    await db.refresh(town)
    first, second = town.timeline_events
    assert (first["milestone_id"], first["session_id"]) == (None, str(world.played.id))
    assert second["title"] == "Rebuilt"


@pytest.mark.parametrize("where", ["nowhere", "another campaign"])
async def test_a_link_the_page_never_had_is_still_refused(api, world, db, where):
    target = uuid.uuid4()
    if where == "another campaign":
        theirs = LoreEntry(
            campaign_id=world.other_campaign.id,
            entry_type=LoreType.npc,
            title="Theirs",
            body="x",
        )
        db.add(theirs)
        await db.flush()
        target = theirs.id
    npc = await _page(db, world, "Ysolde Marsh", LoreType.npc)
    url = f"{_base(world)}/lore/{npc.id}"
    linked = {"related_entry_id": str(target)}

    r = await api(
        "dana", "PATCH", url, json={"sidebar_fields": [_fact("Home", "x", **linked)]}
    )
    assert r.status_code == 422
    assert r.json()["detail"] == (
        "A sidebar field can link only to pages in this campaign."
    )
    r = await api(
        "dana", "PATCH", url, json={"timeline_events": [_event("Then", **linked)]}
    )
    assert r.status_code == 422
    assert r.json()["detail"] == (
        "A timeline event can link only to pages in this campaign."
    )
