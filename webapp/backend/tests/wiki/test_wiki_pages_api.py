"""A page's audience, its text through the API, "See it as…", the old
page's boxes, and the writers that go through the merge (lane 8 PR 1, #734).

The same table as the discussions tests (:mod:`tests.discussions.world`).
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from app.models.lore_entry import LoreEntry, LoreEntryOwner, LoreEntryOwnerRole
from app.models.lore_entry import LoreType
from app.providers.llm import LLMConfig
from app.services import draft_service, lore_service, wiki_text

TEXT = (
    "Kept by the harbour office.\n\n"
    ":::gm\nSister Quill forged the last pages.\n:::\n\n"
    ":::for Ossian Vale\nOssian's mother signed page forty.\n:::\n\n"
    "Bound in grey sealskin."
)


def _lore(world, entry_id=None) -> str:
    base = f"/api/campaigns/{world.campaign.id}/lore"
    return f"{base}/{entry_id}" if entry_id else base


async def _page(api, world, **extra) -> dict:
    payload = {"entry_type": "artifact", "title": "The Tidewatch Ledger", "body": TEXT}
    payload.update(extra)
    response = await api("dana", "POST", _lore(world), json=payload)
    assert response.status_code == 201, response.text
    return response.json()


# ── The page's audience ─────────────────────────────────────────────────────


async def test_a_new_page_is_for_the_table_unless_the_gm_says(api, world):
    page = await _page(api, world)
    assert page["audience"]["kind"] == "table"
    gm_page = await _page(api, world, title="Mercy Adlam", audience={"kind": "gm"})
    assert gm_page["audience"]["kind"] == "gm"
    assert [g["name"] for g in gm_page["audience"]["gms"]] == ["Dana", "Joss"]

    listed = await api("ade", "GET", _lore(world))
    titles = {e["title"] for e in listed.json()}
    assert "The Tidewatch Ledger" in titles and "Mercy Adlam" not in titles
    assert listed.headers["X-Total-Count"] == str(len(listed.json()))


async def test_only_a_gm_sets_who_sees_a_page(api, world, db):
    page = await _page(api, world)
    response = await api(
        "dana",
        "PATCH",
        _lore(world, page["id"]),
        json={"audience": {"kind": "party"}},
    )
    assert response.status_code == 200, response.text
    assert response.json()["audience"]["kind"] == "party"
    assert (await api("ines", "GET", _lore(world, page["id"]))).status_code == 403
    assert (await api("priya", "GET", _lore(world, page["id"]))).status_code == 200

    # A player may not, even on their own character's page.
    own = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.player_character,
        title="Ossian Vale",
        body="A cartographer.",
    )
    db.add(own)
    await db.flush()
    db.add(
        LoreEntryOwner(
            lore_entry_id=own.id,
            user_id=world.id("priya"),
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()
    response = await api(
        "priya", "PATCH", _lore(world, own.id), json={"audience": {"kind": "gm"}}
    )
    assert response.status_code == 403

    # And a GM's choice is checked like any audience.
    response = await api(
        "dana",
        "PATCH",
        _lore(world, page["id"]),
        json={"audience": {"kind": "mine"}},
    )
    assert response.status_code == 422


async def test_a_chosen_page_is_read_only_by_its_people(api, world):
    page = await _page(
        api,
        world,
        audience={
            "kind": "chosen",
            "people": [
                {"user_id": str(world.id("ines"))},
                {"character_id": str(world.characters["Wren Halloway"].id)},
            ],
        },
    )
    for who, code in (
        ("ines", 200),
        ("marcus", 200),
        ("priya", 403),
        ("ade", 403),
        ("joss", 200),
    ):
        response = await api(who, "GET", _lore(world, page["id"]))
        assert response.status_code == code, who


# ── "See it as…" (IS-128) ───────────────────────────────────────────────────


async def test_a_gm_sees_a_page_as_a_player_sees_it(api, world):
    page = await _page(api, world)
    response = await api(
        "dana",
        "GET",
        _lore(world, page["id"]) + f"?as_user={world.id('priya')}",
    )
    assert response.status_code == 200
    body = response.json()
    assert body["viewing_as"]["name"] == "Priya"
    assert "Ossian's mother" in body["entry"]["text"]
    assert "Sister Quill" not in body["entry"]["text"]
    assert body["entry"]["gm_notes"] is None

    as_nix = await api(
        "dana",
        "GET",
        _lore(world, page["id"])
        + f"?as_character={world.characters['Nix Tallow'].id}",
    )
    assert as_nix.json()["viewing_as"]["name"] == "Ines"
    assert "Ossian's mother" not in as_nix.json()["entry"]["text"]


async def test_seeing_a_page_as_someone_it_isnt_shared_with(api, world):
    page = await _page(api, world, audience={"kind": "party"})
    response = await api(
        "dana",
        "GET",
        _lore(world, page["id"]) + f"?as_user={world.id('ines')}",
    )
    assert response.status_code == 403
    assert response.json() == {"detail": "This page isn't shared with Ines."}


async def test_only_a_gm_sees_a_page_as_someone_else(api, world):
    page = await _page(api, world)
    response = await api(
        "priya",
        "GET",
        _lore(world, page["id"]) + f"?as_user={world.id('tomas')}",
    )
    assert response.status_code == 403


# ── The text through the API ────────────────────────────────────────────────


async def _priyas_page(db, world, body: str) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.player_character,
        title="Ossian Vale",
        body=body,
    )
    db.add(entry)
    await db.flush()
    db.add(
        LoreEntryOwner(
            lore_entry_id=entry.id,
            user_id=world.id("priya"),
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()
    return entry


async def test_a_players_save_keeps_the_gms_block(api, world, db):
    entry = await _priyas_page(db, world, TEXT)
    got = await api("priya", "GET", _lore(world, entry.id))
    view = got.json()["entry"]["text"]
    assert "Sister Quill" not in view
    edited = view.replace("Bound in grey sealskin.", "Bound in grey sealskin, worn.")
    response = await api(
        "priya", "PATCH", _lore(world, entry.id), json={"text": edited}
    )
    assert response.status_code == 200, response.text
    assert response.json()["text"] == edited
    await db.refresh(entry)
    assert entry.body == TEXT.replace("sealskin.", "sealskin, worn.")


async def test_a_player_cannot_write_a_gm_block(api, world, db):
    entry = await _priyas_page(db, world, "Plain.")
    response = await api(
        "priya",
        "PATCH",
        _lore(world, entry.id),
        json={"text": "Plain.\n\n:::gm\nMine now.\n:::"},
    )
    assert response.status_code == 422
    assert response.json() == {"detail": "Only a GM can write a block for GMs only."}


async def test_a_text_that_does_not_parse_says_which_line(api, world):
    page = await _page(api, world)
    response = await api(
        "dana",
        "PATCH",
        _lore(world, page["id"]),
        json={"text": "One.\n:::gm\nTwo."},
    )
    assert response.status_code == 422
    assert "line 2" in response.json()["detail"]
    response = await api(
        "dana",
        "POST",
        _lore(world),
        json={"entry_type": "npc", "title": "Wren", "body": ":::for Wren\nx\n:::"},
    )
    assert response.status_code == 422
    assert "No character in this campaign is called Wren" in response.json()["detail"]


async def test_the_text_or_the_old_boxes_not_both(api, world):
    page = await _page(api, world)
    response = await api(
        "dana",
        "PATCH",
        _lore(world, page["id"]),
        json={"text": "a", "body": "b"},
    )
    assert response.status_code == 422


# ── The old page's boxes ────────────────────────────────────────────────────


async def test_the_old_page_reads_and_writes_its_notes_box(api, world, db):
    page = await _page(
        api, world, body="The body.", gm_notes="Quill forged it.", title="Mira"
    )
    assert page["body"] == "The body."
    assert page["gm_notes"] == "Quill forged it."
    assert page["text"] == ":::gm\nQuill forged it.\n:::\n\nThe body."

    # The old editor sends every box back; the body keeps the GM block.
    response = await api(
        "dana",
        "PATCH",
        _lore(world, page["id"]),
        json={"body": "A new body.", "gm_notes": "Quill forged it, twice."},
    )
    assert response.status_code == 200
    assert response.json()["body"] == "A new body."
    assert response.json()["gm_notes"] == "Quill forged it, twice."
    stored = await db.get(LoreEntry, page["id"])
    await db.refresh(stored)
    assert stored.body == ":::gm\nQuill forged it, twice.\n:::\n\nA new body."

    # A player reads the body alone, and no notes.
    got = await api("ade", "GET", _lore(world, page["id"]))
    assert got.json()["entry"]["body"] == "A new body."
    assert got.json()["entry"]["gm_notes"] is None
    assert "Quill" not in got.text


# ── Facts and timeline rows ─────────────────────────────────────────────────


async def test_a_player_chooses_only_audiences_that_include_them(api, world, db):
    entry = await _priyas_page(db, world, "Plain.")
    response = await api(
        "priya",
        "PATCH",
        _lore(world, entry.id),
        json={
            "sidebar_fields": [
                {"label": "Oath", "value": "kept", "audience": {"kind": "gm"}}
            ]
        },
    )
    assert response.status_code == 422
    response = await api(
        "priya",
        "PATCH",
        _lore(world, entry.id),
        json={
            "sidebar_fields": [
                {"label": "Oath", "value": "kept", "audience": {"kind": "mine"}}
            ]
        },
    )
    assert response.status_code == 200, response.text
    assert (await api("marcus", "GET", _lore(world, entry.id))).json()["entry"][
        "sidebar_fields"
    ] == []
    mine = (await api("priya", "GET", _lore(world, entry.id))).json()["entry"]
    assert mine["sidebar_fields"][0]["value"] == "kept"
    # The GM's save of the page sends it back and keeps whose it is.
    fields = (await api("dana", "GET", _lore(world, entry.id))).json()["entry"][
        "sidebar_fields"
    ]
    response = await api(
        "dana", "PATCH", _lore(world, entry.id), json={"sidebar_fields": fields}
    )
    assert response.status_code == 200, response.text
    again = (await api("priya", "GET", _lore(world, entry.id))).json()["entry"]
    assert again["sidebar_fields"][0]["value"] == "kept"


# ── The writers that go through the merge ───────────────────────────────────


async def test_an_appended_draft_keeps_every_block(db, world):
    entry = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.artifact,
        title="The Tidewatch Ledger",
        body=TEXT,
    )
    db.add(entry)
    await db.flush()
    draft = await draft_service.start_append_draft(
        db,
        entry,
        appended_text="It smells of salt.\n:::gm\nnot a block",
        requested_by=world.id("dana"),
    )
    assert "Sister Quill" not in draft.current_body  # the table's view
    await draft_service.approve_draft(db, draft, editor_id=world.id("dana"))
    await db.refresh(entry)
    assert ":::gm\nSister Quill forged the last pages.\n:::" in entry.body
    assert ":::for Ossian Vale\nOssian's mother signed page forty.\n:::" in entry.body
    assert "It smells of salt.\n\\:::gm\nnot a block" in entry.body


async def test_a_model_rewrite_never_sees_a_block_and_keeps_them(db, world):
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    entry = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.artifact,
        title="The Tidewatch Ledger",
        body=TEXT,
    )
    db.add(entry)
    await db.flush()
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_rephrase_draft(
            db, entry, directives=None, requested_by=world.id("dana")
        )
    rephrase = AsyncMock(return_value="The harbour office keeps it.\n:::\nsneaky")
    with patch(
        "app.services.settings_service.get_llm_config",
        new=AsyncMock(
            return_value=LLMConfig(
                endpoint_url="http://fake",
                api_key="",
                model="",
                context_tokens=128_000,
                provider="",
            )
        ),
    ), patch("app.services.audio_service.rephrase_lore_entry_body", new=rephrase):
        await run_lore_entry_draft_generation(db, draft.id)
    assert "Sister Quill" not in rephrase.call_args.args[0]
    await db.refresh(draft)
    await draft_service.approve_draft(db, draft, editor_id=world.id("dana"))
    await db.refresh(entry)
    assert "Sister Quill forged the last pages." in entry.body
    assert "Ossian's mother signed page forty." in entry.body
    table = wiki_text.render_for(entry.body, wiki_text.TABLE_VIEWER)
    assert table == "The harbour office keeps it.\n\\:::\nsneaky"


async def test_a_proposal_merged_without_a_model_keeps_every_block(db, world):
    target = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.artifact,
        title="The Tidewatch Ledger",
        body=TEXT,
    )
    db.add(target)
    await db.flush()
    proposal = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.artifact,
        title="The Tidewatch Ledger",
        body="It was seen at the Sallow Reach bell.",
        proposed_by_bot=True,
        proposed_for_entry_id=target.id,
    )
    db.add(proposal)
    await db.flush()
    await lore_service.approve_lore_proposal(db, proposal, llm_cfg=None)
    await db.refresh(target)
    assert ":::gm\nSister Quill forged the last pages.\n:::" in target.body
    assert target.body.endswith("It was seen at the Sallow Reach bell.")


async def test_a_page_made_by_the_server_can_start_for_the_gms(db, world):
    """D166: what a GM's tool saves starts at GMs only (the shelf's promote
    is held to it in test_shelf_promote)."""
    from app.services.audience_service import Audience

    entry = await lore_service.create_lore_entry(
        db,
        world.campaign.id,
        world.id("dana"),
        LoreType.npc,
        "A stranger",
        "From the shelf.",
        None,
        audience=Audience("gm"),
    )
    assert entry.audience_kind == "gm"
    got = await lore_service.list_lore_entries(
        db, world.campaign.id, viewer=world_viewer(world, "priya")
    )
    assert entry.id not in {e.id for e in got}


def world_viewer(world, who):
    from app.services.audience_service import Viewer

    return Viewer(user_id=world.id(who), is_member=True)
