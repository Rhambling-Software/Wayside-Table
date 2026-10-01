"""A model is shown an unidentified item's party name, and a proposal about
one finds its page (#993; follows #877).

Two things #877 left. The prompts of the draft tools and of the relationship
proposals waited on a GM, so nothing reached a player unreviewed, but they
named an unidentified item by its true title and a model could write that into
text meant for the table. And ``_entry_entity_keys`` matched a proposal to a
page by the true title and aliases only, while the model is shown the party's
name, so a proposal about "A tarnished silver ring" was offered as a new page.

The same table as the other wiki tests: Dana is a GM, Priya plays.
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

from sqlalchemy import select

from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_entry_draft import LoreDraftStatus
from app.providers.llm import LLMConfig
from app.services import draft_service, lore_service
from app.tasks import reminder_tasks
from tests.wiki.test_wiki_edit_api import _create, _lore, _unidentified_ring

TRUE = "Ring of the Drowned Tide"
KNOWN = "A tarnished silver ring"

FAKE_LLM = LLMConfig(
    endpoint_url="http://fake",
    api_key="",
    model="",
    context_tokens=128_000,
    provider="",
)


async def _page(db, entry_id) -> LoreEntry:
    page = await db.get(LoreEntry, uuid.UUID(str(entry_id)))
    await db.refresh(page)
    return page


async def _run_worker(db, draft_id) -> None:
    with patch(
        "app.services.settings_service.get_llm_config",
        new=AsyncMock(return_value=FAKE_LLM),
    ):
        await reminder_tasks.run_lore_entry_draft_generation(db, draft_id)


def _proposal(campaign_id, title, *, for_entry=None, body="Found cold in the tide."):
    return LoreEntry(
        campaign_id=campaign_id,
        entry_type=LoreType.artifact,
        title=title,
        body=body,
        proposed_by_bot=True,
        proposed_for_entry_id=for_entry,
    )


# ── 1. What the model is shown ───────────────────────────────────────────────


async def test_the_draft_tools_show_the_model_the_partys_name(api, world, db):
    ring = await _unidentified_ring(api, world)
    page = await _page(db, ring["id"])
    cases = (
        (
            "rephrase",
            draft_service.start_rephrase_draft,
            {"directives": None, "requested_by": None},
            "app.services.audio_service.rephrase_lore_entry_body",
        ),
        (
            "expand_backstory",
            draft_service.start_expand_backstory_draft,
            {"directives": None, "requested_by": None},
            "app.services.audio_service.expand_lore_entry_backstory",
        ),
        (
            "promote",
            draft_service.start_promote_draft,
            {"source_text": "It hums.", "requested_by": None},
            "app.services.audio_service.promote_lore_entry_body",
        ),
    )
    for mode, start, kwargs, target in cases:
        with patch("app.services.draft_service._enqueue_llm_task"):
            draft = await start(db, page, **kwargs)
        # What an approval writes back is still the page's own.
        assert draft.current_title == TRUE, mode

        model = AsyncMock(return_value="A plain silver band, cold to hold.")
        with patch(target, new=model):
            await _run_worker(db, draft.id)
        await db.refresh(draft)
        assert draft.status == LoreDraftStatus.ready, (mode, draft.last_error)
        prompt = repr(model.await_args)
        assert KNOWN in prompt, mode
        assert TRUE not in prompt, mode
        # The review and the write-back keep the true title.
        assert draft.current_title == TRUE, mode
        await draft_service.discard_draft(db, draft)


async def test_an_identified_page_is_shown_to_the_model_as_before(api, world, db):
    ring = await _unidentified_ring(api, world)
    response = await api(
        "dana",
        "PUT",
        _lore(world, ring["id"], "identity"),
        json={"player_title": KNOWN, "identified": True},
    )
    assert response.status_code == 200, response.text
    page = await _page(db, ring["id"])
    plain = await _page(db, (await _create(api, world, "Plain Page"))["id"])
    for entry, shown in ((page, TRUE), (plain, "Plain Page")):
        with patch("app.services.draft_service._enqueue_llm_task"):
            draft = await draft_service.start_rephrase_draft(
                db, entry, directives=None, requested_by=None
            )
        model = AsyncMock(return_value="Rewritten.")
        with patch("app.services.audio_service.rephrase_lore_entry_body", new=model):
            await _run_worker(db, draft.id)
        assert shown in repr(model.await_args)
        await draft_service.discard_draft(db, draft)
    assert KNOWN not in repr(model.await_args)


async def test_a_merge_draft_shows_the_model_the_partys_name_and_writes_the_true_one(
    api, world, db
):
    ring = await _unidentified_ring(api, world)
    page = await _page(db, ring["id"])
    # A proposal named by the party's name, as a bot or a model might make it.
    proposal = _proposal(world.campaign.id, KNOWN, for_entry=page.id)
    db.add(proposal)
    await db.flush()

    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_merge_draft(
            db, page, proposal, requested_by=None
        )
    assert draft.current_title == TRUE

    model = AsyncMock(return_value="A plain silver band, cold from the tide.")
    with patch("app.services.audio_service.merge_lore_entry_body", new=model):
        await _run_worker(db, draft.id)
    prompt = repr(model.await_args)
    assert KNOWN in prompt
    assert TRUE not in prompt

    await db.refresh(draft)
    assert draft.status == LoreDraftStatus.ready
    approved = await draft_service.approve_draft(db, draft, editor_id=None)
    assert approved.id == page.id
    assert approved.title == TRUE
    assert approved.player_title == KNOWN
    assert approved.identified_at is None
    assert "cold from the tide" in approved.body
    # No second page was made.
    count = (
        await db.scalars(
            select(LoreEntry).where(
                LoreEntry.campaign_id == world.campaign.id,
                LoreEntry.proposed_by_bot.is_(False),
                LoreEntry.deleted_at.is_(None),
                LoreEntry.title.in_([TRUE, KNOWN]),
            )
        )
    ).all()
    assert [e.id for e in count] == [page.id]


async def test_the_relationship_prompt_names_a_page_as_the_table_does(
    api, world, db, same_task_session
):
    ring = await _unidentified_ring(api, world)
    plain = await _create(api, world, "Plain Page")
    prompts: list[str] = []

    async def capture(prompt, _cfg, *args, **kwargs):
        prompts.append(prompt)
        return '{"proposals": []}'

    with patch(
        "app.services.settings_service.get_llm_config",
        new=AsyncMock(return_value=FAKE_LLM),
    ), patch("app.services.audio_service.generate_structured_text", new=capture):
        await reminder_tasks._propose_lore_relationships_async(str(world.campaign.id))

    assert len(prompts) == 1
    prompt = prompts[0]
    assert KNOWN in prompt
    assert TRUE not in prompt
    # The id is still the page's, so a proposal lands on the right one.
    assert ring["id"] in prompt
    # An ordinary page is unchanged.
    assert "Plain Page" in prompt
    assert plain["id"] in prompt


# ── 2. A proposal about an unidentified item finds its page ──────────────────


async def test_a_proposal_naming_the_partys_name_updates_the_page(api, world, db):
    ring = await _unidentified_ring(api, world)
    entries = await lore_service.list_lore_entries(db, world.campaign.id)
    ring_entry = next(e for e in entries if str(e.id) == ring["id"])

    prepared, stats = lore_service._prepare_lore_proposals(
        [
            {
                "entry_type": "artifact",
                "title": "the Tarnished Silver Ring",
                "body": "It is cold to the touch and smells of brine.",
            }
        ],
        entries,
        uuid.uuid4(),
    )
    assert len(prepared) == 1
    assert prepared[0]["proposed_for_entry_id"] == ring_entry.id
    # It is the page's update, under the page's own title: the party's name
    # is not written over it.
    assert prepared[0]["title"] == TRUE


async def test_an_approved_proposal_leaves_the_pages_names_and_state_alone(
    api, world, db
):
    ring = await _unidentified_ring(api, world)
    page = await _page(db, ring["id"])
    # Even a proposal that carries the party's name as its title.
    proposal = _proposal(world.campaign.id, KNOWN, for_entry=page.id)
    db.add(proposal)
    await db.flush()

    updated = await lore_service.approve_lore_proposal(db, proposal, llm_cfg=None)
    assert updated.id == page.id
    assert updated.title == TRUE
    assert updated.player_title == KNOWN
    assert updated.identified_at is None
    assert "Found cold in the tide." in updated.body


async def test_a_proposals_own_new_title_still_renames_an_unidentified_page(
    api, world, db
):
    """Only the party's name is kept out of the title: a GM approving a
    proposal that carries another title is renaming the page, as ever."""
    ring = await _unidentified_ring(api, world)
    page = await _page(db, ring["id"])
    assert lore_service.title_to_write(page, "Ring of the Deep") == "Ring of the Deep"
    assert lore_service.title_to_write(page, "  ") == TRUE
    assert lore_service.title_to_write(page, None) == TRUE


async def test_two_pages_the_party_calls_alike_are_not_guessed_between(api, world, db):
    first = await _unidentified_ring(api, world)
    second = await _create(
        api, world, "Band of the Salt Warden", "Another ring.", entry_type="artifact"
    )
    response = await api(
        "dana",
        "PUT",
        _lore(world, second["id"], "identity"),
        json={"player_title": KNOWN},
    )
    assert response.status_code == 200, response.text
    entries = await lore_service.list_lore_entries(db, world.campaign.id)

    prepared, _ = lore_service._prepare_lore_proposals(
        [{"entry_type": "artifact", "title": KNOWN, "body": "It hums faintly."}],
        entries,
        uuid.uuid4(),
    )
    assert len(prepared) == 1
    # Offered as new, for a GM to place: neither page is picked for them.
    assert prepared[0]["proposed_for_entry_id"] is None
    assert prepared[0]["title"] == KNOWN

    # The model can still name the page by its id.
    prepared, _ = lore_service._prepare_lore_proposals(
        [
            {
                "entry_type": "artifact",
                "title": KNOWN,
                "body": "It hums faintly.",
                "proposed_for_entry_id": first["id"],
            }
        ],
        entries,
        uuid.uuid4(),
    )
    assert str(prepared[0]["proposed_for_entry_id"]) == first["id"]
    assert prepared[0]["title"] == TRUE


async def test_a_true_title_still_wins_over_the_partys_name(api, world, db):
    """A page whose title is what another page's players call it keeps that
    name: the party's name only matches where no page is called it."""
    await _unidentified_ring(api, world)
    named = await _create(api, world, KNOWN, "An ordinary page.", entry_type="artifact")
    entries = await lore_service.list_lore_entries(db, world.campaign.id)

    found = lore_service._find_existing_lore_match(entries, LoreType.artifact, KNOWN)
    assert found is not None
    assert str(found.id) == named["id"]


async def test_an_identified_page_matches_on_its_true_title_as_before(api, world, db):
    ring = await _unidentified_ring(api, world)
    response = await api(
        "dana",
        "PUT",
        _lore(world, ring["id"], "identity"),
        json={"player_title": KNOWN, "identified": True},
    )
    assert response.status_code == 200, response.text
    entries = await lore_service.list_lore_entries(db, world.campaign.id)
    by_id = {str(e.id): e for e in entries}

    found = lore_service._find_existing_lore_match(entries, LoreType.artifact, TRUE)
    assert found is by_id[ring["id"]]
    # Identified, the party's name is no longer a name for it.
    assert (
        lore_service._find_existing_lore_match(entries, LoreType.artifact, KNOWN)
        is None
    )
    assert lore_service._entry_entity_keys(by_id[ring["id"]]) == {
        lore_service._normalise_entity_key(TRUE)
    }


async def test_the_matching_keys_of_an_unidentified_page_include_the_partys_name(
    api, world, db
):
    ring = await _unidentified_ring(api, world)
    entries = await lore_service.list_lore_entries(db, world.campaign.id)
    page = next(e for e in entries if str(e.id) == ring["id"])
    assert lore_service._entry_entity_keys(page) == {
        lore_service._normalise_entity_key(TRUE),
        lore_service._normalise_entity_key(KNOWN),
    }
