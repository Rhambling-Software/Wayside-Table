"""A page edited while a draft or a merge of it was waiting keeps the edit (#1648)."""

import uuid
from unittest.mock import patch

import pytest
from sqlalchemy import update

from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_entry_draft import LoreDraftStatus
from app.models.quest import QuestDetails
from app.services import draft_service, lore_service, quest_service
from tests.wiki.test_suggestion_review import _suggest
from tests.wiki.test_wiki_edit_api import _create, _lore, _read, _save


async def _page(api, world, db):
    page = await _create(api, world, "Odile Marsh", "A surveyor.")
    entry = await lore_service.get_lore_entry(
        db, uuid.UUID(page["id"]), world.campaign.id
    )
    return page["id"], entry


async def _ready(db, starting, body=None):
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await starting
    draft.status = LoreDraftStatus.ready
    if body is not None:
        draft.current_body = body
    await db.flush()
    return draft.id


async def _rephrased(world, db, entry):
    return await _ready(
        db,
        draft_service.start_rephrase_draft(
            db, entry, directives=None, requested_by=world.id("dana")
        ),
        "A surveyor, rephrased.",
    )


async def _approve(api, world, page, draft, seen=None):
    return await api(
        "dana",
        "POST",
        _lore(world, page, "drafts", draft, "approve"),
        params={"if_version_id": seen} if seen else None,
    )


async def test_an_edit_after_the_draft_is_not_replaced_unseen(api, world, db):
    page, entry = await _page(api, world, db)
    draft = await _rephrased(world, db, entry)
    shown = (await api("dana", "GET", _lore(world, page, "draft"))).json()
    assert shown["page_changed_since"] is False
    old = (await _read(api, world, "dana", page))["version_id"]

    r = await _save(
        api,
        world,
        "joss",
        page,
        title="Odile Quill",
        text="A surveyor.\n\nShe drowned in the weir.",
    )
    assert r.status_code == 200, r.text
    shown = (await api("dana", "GET", _lore(world, page, "draft"))).json()
    assert shown["page_changed_since"] is True

    for seen in (None, old):
        r = await _approve(api, world, page, draft, seen)
        assert r.status_code == 409, r.text
        assert "Someone changed this page" in r.json()["detail"]
    now = await _read(api, world, "dana", page)
    assert "drowned" in now["body"]

    # Read, then accepted: the text is the draft's and the rename stays.
    r = await _approve(api, world, page, draft, now["version_id"])
    assert r.status_code == 200, r.text
    now = await _read(api, world, "dana", page)
    assert (now["title"], now["body"]) == ("Odile Quill", "A surveyor, rephrased.")


async def test_an_untouched_page_takes_its_draft(api, world, db):
    page, entry = await _page(api, world, db)
    draft = await _rephrased(world, db, entry)
    r = await _approve(api, world, page, draft)
    assert r.status_code == 200, r.text
    now = await _read(api, world, "dana", page)
    assert now["body"] == "A surveyor, rephrased."


async def test_a_draft_that_leaves_the_text_alone_leaves_later_text(api, world, db):
    page, entry = await _page(api, world, db)
    draft = await _ready(
        db,
        draft_service.start_generate_statblock_draft(
            db, entry, directives=None, requested_by=world.id("dana")
        ),
    )
    await _save(api, world, "joss", page, text="A surveyor.\n\nShe drowned.")
    r = await _approve(api, world, page, draft)
    assert r.status_code == 200, r.text
    assert "She drowned." in (await _read(api, world, "dana", page))["body"]


async def test_the_session_link_isnt_put_back(api, world, db):
    page, entry = await _page(api, world, db)
    entry.linked_session_id = world.played.id
    await db.flush()
    draft = await _rephrased(world, db, entry)
    entry.linked_session_id = world.upcoming.id
    await db.flush()
    r = await _approve(api, world, page, draft)
    assert r.status_code == 200, r.text
    assert r.json()["linked_session_id"] == str(world.upcoming.id)


async def test_a_suggestion_doesnt_undo_a_rename(api, world, db):
    page, draft = await _suggest(
        api, world, sidebar_fields=[{"id": "f1", "label": "Age", "value": "50"}]
    )
    await _save(api, world, "dana", page, title="Odile Quill", rename_kind="alias")
    r = await _approve(api, world, page, draft["id"])
    assert r.status_code == 200, r.text
    now = await _read(api, world, "dana", page)
    assert now["title"] == "Odile Quill"
    assert [f["label"] for f in now["sidebar_fields"]] == ["Age"]


@pytest.mark.parametrize("edited", [True, False])
async def test_an_edit_while_a_proposal_is_merged(world, db, api, edited):
    """The model can take minutes; a save that lands meanwhile is kept."""
    page, _ = await _page(api, world, db)
    proposal = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.npc,
        title="Odile Marsh",
        body="She has a scar.",
        proposed_by_bot=True,
        proposed_for_entry_id=uuid.UUID(page),
    )
    db.add(proposal)
    await db.flush()
    proposal = await lore_service.get_lore_entry(db, proposal.id, world.campaign.id)

    async def merge(existing, new, *_args, **_kwargs):
        if edited:
            await db.execute(
                update(LoreEntry)
                .where(LoreEntry.id == uuid.UUID(page))
                .values(body="A surveyor.\n\nJoss wrote this.")
                .execution_options(synchronize_session=False)
            )
        return f"{existing}\n\n{new}"

    with patch("app.services.audio_service.merge_lore_entry_body", new=merge):
        approving = lore_service.approve_lore_proposal(db, proposal, llm_cfg=object())
        if edited:
            with pytest.raises(lore_service.PageChangedError):
                await approving
        else:
            await approving
    now = await _read(api, world, "dana", page)
    added = "Joss wrote this." if edited else "She has a scar."
    assert now["body"] == f"A surveyor.\n\n{added}"


async def test_a_quests_status_keeps_a_timeline_line_just_saved(world, db):
    quest = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.quest,
        title="The weir",
        body="",
        timeline_events=[],
    )
    db.add(quest)
    await db.flush()
    details = QuestDetails(lore_entry_id=quest.id, status="active")
    db.add(details)
    await db.flush()
    await db.execute(
        update(LoreEntry)
        .where(LoreEntry.id == quest.id)
        .values(timeline_events=[{"id": "e1", "title": "Someone else's line"}])
        .execution_options(synchronize_session=False)
    )
    await quest_service.set_status(
        db, quest, details, "completed", actor_id=world.id("dana"), session_id=None
    )
    titles = [e["title"] for e in quest.timeline_events]
    assert titles[0] == "Someone else's line" and len(titles) == 2
