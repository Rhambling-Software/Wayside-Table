"""The prep sheet's plan (lane 6 PR 1b, #732, D38, IS-328–IS-330).

Draft the plan queues ``session_prep`` with what the GM wants as its
direction, and **the worker writes the plan into the sheet** when it finishes,
if the sheet still names that run, so a GM who closes the tab finds it there.
A redraft replaces the run the sheet names; "Use this draft" puts an earlier
run back. Each scene, secret and NPC goes to the shelf on its own: an NPC with
a wiki article as a wiki card, anything else as a note.

The LLM is mocked at ``generation_service.generate_structured_text``, and the
worker is driven through ``run_workbench_generation_core`` on the test's own
session, as the workbench tests do. Every name here is invented.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.generation_result import GenerationResult
from app.models.lore_entry import LoreEntry, LoreType
from app.models.prep_sheet import PrepSheet
from app.models.scene import Scene
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.providers.llm import LLMConfig

_LLM_CFG = LLMConfig(
    endpoint_url="https://api.openai.com/v1/chat/completions",
    api_key="test-key",
    model="gpt-4o-mini",
    context_tokens=128_000,
    provider="",
)

_PLAN = {
    "strong_start": "The toll bridge at Kettlebridge is already burning.",
    "scenes": [
        "The ferry is stuck on a sandbar at slack water.",
        "The Duchess's barge drops anchor beside it.",
    ],
    "secrets_and_clues": [
        "The surveyor's warrant was forged in Amberwake.",
        "Pike has been paid twice for the same crossing.",
    ],
    "npcs": [
        {"name": "pike", "note": "Wants the fare, and his silence costs more."},
        {"name": "Halvard Crane", "note": "The Duchess's quiet factor."},
    ],
    "loose_ends": ["Nobody has asked who cut the bridge's chain."],
}


def _plan_url(session: Session) -> str:
    return f"/api/sessions/{session.id}/prep/plan"


async def _session(db: AsyncSession, campaign: Campaign, gm_user: User) -> Session:
    session = Session(
        campaign_id=campaign.id,
        title="Kettlebridge",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=7),
        created_by=gm_user.id,
        beat_notes="1. The bridge.\n2. The barge.",
    )
    db.add(session)
    await db.flush()
    return session


async def _sheet(client: AsyncClient, session: Session) -> dict:
    resp = await client.get(f"/api/sessions/{session.id}/prep")
    assert resp.status_code == 200
    return resp.json()


@pytest.fixture
def llm():
    with (
        patch(
            "app.services.settings_service.get_llm_config", new_callable=AsyncMock
        ) as config,
        patch(
            "app.services.generation_service.generate_structured_text",
            new_callable=AsyncMock,
        ) as generate,
        patch("app.tasks.reminder_tasks.run_workbench_generation.delay") as delay,
    ):
        config.return_value = _LLM_CFG
        generate.return_value = json.dumps(_PLAN)
        yield {"config": config, "generate": generate, "delay": delay}


async def _draft(client: AsyncClient, session: Session) -> dict:
    resp = await client.post(_plan_url(session))
    assert resp.status_code == 202, resp.text
    return resp.json()


async def _work(db: AsyncSession, run_id) -> None:
    from app.tasks.reminder_tasks import run_workbench_generation_core

    await run_workbench_generation_core(db, uuid.UUID(str(run_id)))


async def _drafted(client, db, session) -> dict:
    run_id = (await _draft(client, session))["plan_run"]["id"]
    await _work(db, run_id)
    return await _sheet(client, session)


# ── Drafting ─────────────────────────────────────────────────────────────────


async def test_drafting_queues_the_plan_steered_by_what_i_want(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _session(db, campaign, gm_user)
    await gm_client.patch(
        f"/api/sessions/{session.id}/prep",
        json={"want": "They finally meet the Duchess.", "expected_version": 0},
    )

    body = await _draft(gm_client, session)

    run = body["plan_run"]
    assert run["status"] == "pending"
    llm["delay"].assert_called_once_with(run["id"])
    row = await db.get(GenerationResult, uuid.UUID(run["id"]))
    assert row.tool_id == "session_prep"
    assert row.session_id == session.id
    assert row.created_by == gm_user.id
    assert row.params == {
        "session_id": str(session.id),
        "direction": "They finally meet the Duchess.",
    }
    assert body["plan"] is None


async def test_drafting_a_sheet_nobody_has_saved_leaves_it_at_version_zero(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    """The plan is the server's, not autosave's: a page still at version 0
    saves without a conflict."""
    session = await _session(db, campaign, gm_user)
    body = await _draft(gm_client, session)
    assert body["version"] == 0

    saved = await gm_client.patch(
        f"/api/sessions/{session.id}/prep",
        json={"want": "A chase.", "expected_version": 0},
    )
    assert saved.status_code == 200
    assert saved.json()["version"] == 1
    assert saved.json()["plan_run"]["id"] == body["plan_run"]["id"]


async def test_the_worker_writes_the_plan_into_the_sheet(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _session(db, campaign, gm_user)
    pike = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Pike",
        body="A heron-necked ferryman.",
        created_by=gm_user.id,
    )
    # #1600: the other NPC's page is in the trash, so nothing links to it.
    binned = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Halvard Crane",
        body="A factor.",
        created_by=gm_user.id,
        deleted_at=datetime.now(timezone.utc),
    )
    db.add_all([pike, binned])
    await db.flush()

    sheet = await _drafted(gm_client, db, session)

    assert sheet["plan_run"]["status"] == "ready"
    assert sheet["plan_drafted_at"] is not None
    assert sheet["plan_stale"] is False
    plan = sheet["plan"]
    assert plan["strong_start"] == _PLAN["strong_start"]
    assert [s["text"] for s in plan["scenes"]] == _PLAN["scenes"]
    assert [s["text"] for s in plan["secrets"]] == _PLAN["secrets_and_clues"]
    assert plan["loose_ends"] == _PLAN["loose_ends"]
    # An NPC is linked to the wiki when an article has that name, ignoring case.
    pike_row, crane_row = plan["npcs"]
    assert pike_row["name"] == "pike"
    assert pike_row["lore_entry_id"] == str(pike.id)
    assert crane_row["lore_entry_id"] is None
    assert all(not p["on_shelf"] for p in plan["scenes"] + plan["secrets"])
    # Nothing the GM typed moved.
    assert sheet["version"] == 0


async def test_the_run_is_never_ready_without_its_plan(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    """The run turns ready in the commit that writes its plan (J3, #732).

    The sheet polls while its plan run is pending and stops once the run
    reads ready. When the worker committed the run's status first and the
    plan a moment later, a poll landing between the two stopped asking and
    showed "Nothing drafted yet" beside a plan that was already written — J3
    met it on the desktop project. So every commit the worker makes is looked
    at: none may leave the run ready and the sheet without its plan.
    """
    session = await _session(db, campaign, gm_user)
    run_id = uuid.UUID((await _draft(gm_client, session))["plan_run"]["id"])

    seen: list[tuple[str, bool]] = []
    commit = db.commit

    async def watched() -> None:
        run = await db.get(GenerationResult, run_id)
        sheet = await db.scalar(
            select(PrepSheet).where(PrepSheet.session_id == session.id)
        )
        seen.append((run.status, sheet is not None and sheet.plan is not None))
        await commit()

    with patch.object(db, "commit", watched):
        await _work(db, run_id)

    assert seen, "the worker committed nothing"
    assert ("ready", False) not in seen, seen
    assert seen[-1] == ("ready", True)
    sheet = await _sheet(gm_client, session)
    assert sheet["plan_run"]["status"] == "ready"
    assert sheet["plan"]["strong_start"] == _PLAN["strong_start"]


async def test_a_replaced_run_is_marked_ready_and_does_not_land(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    """A run the sheet no longer names finishes like any other run — History
    lists it as ready ("Replaced") — and writes nothing into the sheet."""
    session = await _session(db, campaign, gm_user)
    first = (await _draft(gm_client, session))["plan_run"]["id"]
    await _draft(gm_client, session)

    await _work(db, first)

    run = await db.get(GenerationResult, uuid.UUID(first))
    await db.refresh(run)
    assert run.status == "ready"
    assert run.output["strong_start"] == _PLAN["strong_start"]
    assert (await _sheet(gm_client, session))["plan"] is None


async def test_a_replaced_run_never_lands(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _session(db, campaign, gm_user)
    first = (await _draft(gm_client, session))["plan_run"]["id"]
    second = (await _draft(gm_client, session))["plan_run"]["id"]

    await _work(db, first)
    assert (await _sheet(gm_client, session))["plan"] is None

    await _work(db, second)
    sheet = await _sheet(gm_client, session)
    assert sheet["plan"] is not None
    assert sheet["plan_run"]["id"] == second


async def test_a_failed_draft_leaves_the_sheet_untouched(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _session(db, campaign, gm_user)
    await _drafted(gm_client, db, session)
    llm["generate"].side_effect = TimeoutError("the model did not answer")
    run_id = (await _draft(gm_client, session))["plan_run"]["id"]

    await _work(db, run_id)

    sheet = await _sheet(gm_client, session)
    assert sheet["plan_run"]["status"] == "failed"
    assert sheet["plan_run"]["error"]
    # The earlier plan is still there; the page decides what to show.
    assert sheet["plan"]["strong_start"] == _PLAN["strong_start"]


async def test_with_no_model_configured_nothing_is_queued(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    llm["config"].return_value = None
    session = await _session(db, campaign, gm_user)
    resp = await gm_client.post(_plan_url(session))
    assert resp.status_code == 503
    llm["delay"].assert_not_called()


async def test_a_lost_enqueue_is_a_failed_run_and_a_503(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    llm["delay"].side_effect = ConnectionError("Redis unreachable")
    session = await _session(db, campaign, gm_user)

    resp = await gm_client.post(_plan_url(session))

    assert resp.status_code == 503
    assert "try again" in resp.json()["detail"].lower()
    sheet = await _sheet(gm_client, session)
    assert sheet["plan_run"]["status"] == "failed"


async def test_changing_the_beats_after_the_draft_marks_it_stale(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _session(db, campaign, gm_user)
    sheet = await _drafted(gm_client, db, session)

    changed = await gm_client.patch(
        f"/api/sessions/{session.id}/prep",
        json={
            "beat_notes": "1. The bridge, burning.",
            "expected_version": sheet["version"],
        },
    )

    assert changed.json()["plan_stale"] is True
    redrafted = await _drafted(gm_client, db, session)
    assert redrafted["plan_stale"] is False


# ── Use this draft ───────────────────────────────────────────────────────────


async def test_use_this_draft_puts_an_earlier_run_back(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _session(db, campaign, gm_user)
    first = (await _drafted(gm_client, db, session))["plan_run"]["id"]
    llm["generate"].return_value = json.dumps(
        {**_PLAN, "strong_start": "The barge is already sinking."}
    )
    await _drafted(gm_client, db, session)

    used = await gm_client.post(f"{_plan_url(session)}/use", json={"result_id": first})

    assert used.status_code == 200, used.text
    body = used.json()
    assert body["plan_run"]["id"] == first
    assert body["plan"]["strong_start"] == _PLAN["strong_start"]


async def test_use_this_draft_refuses_what_is_not_this_sheets_plan(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _session(db, campaign, gm_user)
    other = await _session(db, campaign, gm_user)
    elsewhere = (await _drafted(gm_client, db, other))["plan_run"]["id"]
    pending = (await _draft(gm_client, session))["plan_run"]["id"]
    not_a_plan = GenerationResult(
        campaign_id=campaign.id,
        tool_id="description",
        params={},
        output={"read_aloud": "Fog."},
        status="ready",
        session_id=session.id,
    )
    db.add(not_a_plan)
    await db.flush()

    for result_id in (elsewhere, pending, str(not_a_plan.id), str(uuid.uuid4())):
        resp = await gm_client.post(
            f"{_plan_url(session)}/use", json={"result_id": result_id}
        )
        assert resp.status_code == 422, result_id


# ── Each part to the shelf (IS-330) ──────────────────────────────────────────


async def test_a_secret_goes_to_the_shelf_as_a_note(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _session(db, campaign, gm_user)
    await _drafted(gm_client, db, session)

    resp = await gm_client.post(
        f"{_plan_url(session)}/shelf", json={"part": "secrets", "index": 1}
    )

    assert resp.status_code == 200, resp.text
    secret = resp.json()["plan"]["secrets"][1]
    assert secret["on_shelf"] is True
    (card,) = (await gm_client.get(f"/api/sessions/{session.id}/shelf")).json()
    assert card["id"] == secret["shelf_card_id"]
    assert card["card_kind"] == "note"
    assert card["snapshot"]["summary"] == _PLAN["secrets_and_clues"][1]
    # Putting it there again is the same card.
    again = await gm_client.post(
        f"{_plan_url(session)}/shelf", json={"part": "secrets", "index": 1}
    )
    assert again.json()["plan"]["secrets"][1]["shelf_card_id"] == card["id"]
    assert len((await gm_client.get(f"/api/sessions/{session.id}/shelf")).json()) == 1


async def test_an_npc_in_the_wiki_goes_as_a_wiki_card_into_a_scene(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _session(db, campaign, gm_user)
    pike = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Pike",
        body="A heron-necked ferryman.",
        created_by=gm_user.id,
    )
    scene = Scene(campaign_id=campaign.id, name="Sallow Reach ferry")
    db.add_all([pike, scene])
    await db.flush()
    await _drafted(gm_client, db, session)

    resp = await gm_client.post(
        f"{_plan_url(session)}/shelf",
        json={"part": "npcs", "index": 0, "scene_id": str(scene.id)},
    )

    assert resp.status_code == 200, resp.text
    (card,) = (await gm_client.get(f"/api/sessions/{session.id}/shelf")).json()
    assert card["card_kind"] == "lore"
    assert card["lore_entry_id"] == str(pike.id)
    assert card["scene_id"] == str(scene.id)


async def test_an_npc_whose_page_was_deleted_goes_as_a_note(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    """#1600: starting a session must not put a deleted page on the shelf."""
    session = await _session(db, campaign, gm_user)
    pike = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Pike",
        body="A heron-necked ferryman.",
        created_by=gm_user.id,
    )
    db.add(pike)
    await db.flush()
    await _drafted(gm_client, db, session)
    pike.deleted_at = datetime.now(timezone.utc)
    await db.flush()

    resp = await gm_client.post(
        f"{_plan_url(session)}/shelf", json={"part": "npcs", "index": 0}
    )

    assert resp.status_code == 200, resp.text
    (card,) = (await gm_client.get(f"/api/sessions/{session.id}/shelf")).json()
    assert card["card_kind"] == "note"
    assert card["lore_entry_id"] is None


async def test_an_npc_not_in_the_wiki_goes_as_a_note(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _session(db, campaign, gm_user)
    await _drafted(gm_client, db, session)
    await gm_client.post(
        f"{_plan_url(session)}/shelf", json={"part": "npcs", "index": 1}
    )
    (card,) = (await gm_client.get(f"/api/sessions/{session.id}/shelf")).json()
    assert card["card_kind"] == "note"
    assert card["snapshot"]["title"] == "Halvard Crane"
    assert card["snapshot"]["summary"] == "The Duchess's quiet factor."


async def test_a_part_taken_off_the_shelf_is_not_on_it_and_goes_back(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _session(db, campaign, gm_user)
    await _drafted(gm_client, db, session)
    shelved = await gm_client.post(
        f"{_plan_url(session)}/shelf", json={"part": "scenes", "index": 0}
    )
    card_id = shelved.json()["plan"]["scenes"][0]["shelf_card_id"]
    await gm_client.delete(f"/api/sessions/{session.id}/shelf/{card_id}")

    assert (await _sheet(gm_client, session))["plan"]["scenes"][0]["on_shelf"] is False

    back = await gm_client.post(
        f"{_plan_url(session)}/shelf", json={"part": "scenes", "index": 0}
    )
    assert back.json()["plan"]["scenes"][0]["on_shelf"] is True
    assert len((await gm_client.get(f"/api/sessions/{session.id}/shelf")).json()) == 1


async def test_a_part_that_is_not_there_is_refused(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _session(db, campaign, gm_user)
    nothing = await gm_client.post(
        f"{_plan_url(session)}/shelf", json={"part": "scenes", "index": 0}
    )
    assert nothing.status_code == 422
    await _drafted(gm_client, db, session)
    for body in (
        {"part": "scenes", "index": 9},
        {"part": "loose_ends", "index": 0},
        {"part": "strong_start", "index": 0},
    ):
        resp = await gm_client.post(f"{_plan_url(session)}/shelf", json=body)
        assert resp.status_code == 422, body


async def test_the_plan_is_the_gms(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _session(db, campaign_with_player, gm_user)
    assert (await player_client.post(_plan_url(session))).status_code == 403
    llm["delay"].assert_not_called()
    assert await db.scalar(select(PrepSheet)) is None


# ── Editing the plan (D38; lane 6 PR 2) ──────────────────────────────────────
#
# The plan is the GM's to edit once it lands, and an edit is the GM's typing,
# so it saves under the sheet's version like what they want and the beats. It
# also names the draft it was made on (``plan_drafted_at``): a draft that lands
# while the GM is editing the one before does not move the version (it is not
# the GM's typing), so without that token the edit would write over it.


def _edited(plan: dict) -> dict:
    return {
        **plan,
        "strong_start": "The bridge is ash by the time they arrive.",
        "scenes": plan["scenes"][:1],
    }


async def test_editing_the_plan_saves_under_the_version(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _session(db, campaign, gm_user)
    sheet = await _drafted(gm_client, db, session)

    resp = await gm_client.patch(
        f"/api/sessions/{session.id}/prep",
        json={
            "plan": _edited(sheet["plan"]),
            "plan_drafted_at": sheet["plan_drafted_at"],
            "expected_version": sheet["version"],
        },
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["version"] == sheet["version"] + 1
    assert body["plan"]["strong_start"] == "The bridge is ash by the time they arrive."
    assert len(body["plan"]["scenes"]) == 1
    # Editing the plan is not a change to what it was drafted from.
    assert body["plan_stale"] is False
    assert body["plan_drafted_at"] == sheet["plan_drafted_at"]


async def test_a_plan_edit_keeps_what_went_to_the_shelf(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _session(db, campaign, gm_user)
    await _drafted(gm_client, db, session)
    sheet = (
        await gm_client.post(
            f"{_plan_url(session)}/shelf", json={"part": "scenes", "index": 0}
        )
    ).json()

    body = (
        await gm_client.patch(
            f"/api/sessions/{session.id}/prep",
            json={
                "plan": _edited(sheet["plan"]),
                "plan_drafted_at": sheet["plan_drafted_at"],
                "expected_version": sheet["version"],
            },
        )
    ).json()
    assert body["plan"]["scenes"][0]["on_shelf"] is True


async def test_a_draft_that_lands_while_editing_is_not_written_over(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _session(db, campaign, gm_user)
    opened = await _drafted(gm_client, db, session)
    llm["generate"].return_value = json.dumps(
        {**_PLAN, "strong_start": "The barge is already sinking."}
    )
    await _drafted(gm_client, db, session)

    stale = await gm_client.patch(
        f"/api/sessions/{session.id}/prep",
        json={
            "plan": _edited(opened["plan"]),
            "plan_drafted_at": opened["plan_drafted_at"],
            "expected_version": opened["version"],
        },
    )

    assert stale.status_code == 409
    body = stale.json()
    assert "new draft" in body["detail"]
    assert body["current"]["plan"]["strong_start"] == "The barge is already sinking."

    # Keep mine: the same edit, on the draft that is there now.
    kept = await gm_client.patch(
        f"/api/sessions/{session.id}/prep",
        json={
            "plan": _edited(opened["plan"]),
            "plan_drafted_at": body["current"]["plan_drafted_at"],
            "expected_version": body["current"]["version"],
        },
    )
    assert kept.status_code == 200
    assert kept.json()["plan"]["strong_start"].startswith("The bridge is ash")


async def test_a_plan_edit_must_name_its_draft(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _session(db, campaign, gm_user)
    sheet = await _drafted(gm_client, db, session)
    resp = await gm_client.patch(
        f"/api/sessions/{session.id}/prep",
        json={"plan": sheet["plan"], "expected_version": sheet["version"]},
    )
    assert resp.status_code == 422


async def test_a_plan_can_be_written_by_hand(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    session = await _session(db, campaign, gm_user)
    resp = await gm_client.patch(
        f"/api/sessions/{session.id}/prep",
        json={
            "plan": {"strong_start": "Rain on the ferry roof.", "scenes": []},
            "plan_drafted_at": None,
            "expected_version": 0,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["plan"]["strong_start"] == "Rain on the ferry roof."
    assert body["plan_drafted_at"] is None
    assert body["version"] == 1
