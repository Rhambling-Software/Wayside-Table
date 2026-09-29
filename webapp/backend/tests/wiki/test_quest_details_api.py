"""A quest's own facts and objectives (#925, D242; IS-100 to IS-104, IS-155).

``GET /lore/{id}/quest`` reads them for anyone who may read the page, with
only the objectives that reader may see; ``PATCH`` is a GM's, and a status
change leaves a line on the page's timeline and in Recent changes.
"""

from __future__ import annotations


def _url(world, entry, tail: str = "/quest") -> str:
    return f"/api/campaigns/{world.campaign.id}/lore/{entry.id}{tail}"


async def test_a_gm_sets_a_quests_facts_and_a_player_reads_them(api, world):
    patch = await api(
        "dana",
        "PATCH",
        _url(world, world.quest),
        json={
            "main": True,
            "giver_entry_id": str(world.article.id),
            "reward": "Passage home, and a name cleared",
            "started_session_id": str(world.played.id),
        },
    )
    assert patch.status_code == 200, patch.text

    hers = (await api("priya", "GET", _url(world, world.quest))).json()
    assert hers["main"] is True
    assert hers["reward"] == "Passage home, and a name cleared"
    assert hers["giver"]["id"] == str(world.article.id)
    assert hers["started_session_id"] == str(world.played.id)


async def test_a_hidden_objective_is_never_sent_to_a_player(api, world):
    response = await api(
        "dana",
        "PATCH",
        _url(world, world.quest),
        json={
            "objectives": [
                {"text": "Find the missing pages"},
                {"text": "The pages are in the bell", "audience": {"kind": "gm"}},
            ]
        },
    )
    assert response.status_code == 200, response.text
    assert [o["text"] for o in response.json()["objectives"]] == [
        "Find the missing pages",
        "The pages are in the bell",
    ]

    hers = (await api("priya", "GET", _url(world, world.quest))).json()
    assert [o["text"] for o in hers["objectives"]] == ["Find the missing pages"]


async def test_a_status_change_is_on_the_timeline_and_in_recent_changes(api, world):
    response = await api(
        "dana",
        "PATCH",
        _url(world, world.quest),
        json={"status": "completed", "ended_session_id": str(world.played.id)},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed"

    page = (await api("priya", "GET", _url(world, world.quest, ""))).json()
    lines = [e["title"] for e in page["entry"]["timeline_events"]]
    assert "Completed" in lines
    recent = (
        await api("dana", "GET", f"/api/campaigns/{world.campaign.id}/wiki/recent")
    ).json()
    items = recent["items"] if isinstance(recent, dict) else recent
    assert any(str(r.get("lore_entry_id")) == str(world.quest.id) for r in items)


async def test_confirming_a_rumour_makes_it_active(api, world, db):
    from app.models.plot_thread import QuestStatus
    from app.services import quest_service

    details = await quest_service.get_details(db, world.quest.id)
    details.status = QuestStatus.rumored
    await db.commit()

    response = await api(
        "dana", "PATCH", _url(world, world.quest), json={"status": "active"}
    )
    assert response.status_code == 200
    assert response.json()["status"] == "active"


async def test_only_a_gm_changes_a_quest(api, world):
    response = await api(
        "priya", "PATCH", _url(world, world.quest), json={"status": "failed"}
    )
    assert response.status_code == 403


async def test_a_gm_only_quest_is_not_shared_with_a_player(api, world):
    response = await api("priya", "GET", _url(world, world.secret_quest))
    assert response.status_code in (403, 404)


async def test_a_page_that_is_not_a_quest_has_no_quest_facts(api, world):
    response = await api("dana", "GET", _url(world, world.article))
    assert response.status_code == 404


async def test_another_campaigns_session_or_giver_is_refused(api, world, db):
    from app.models.lore_entry import LoreEntry, LoreType

    theirs = LoreEntry(
        campaign_id=world.other_campaign.id,
        entry_type=LoreType.npc,
        title="Elsewhere",
        body="",
    )
    db.add(theirs)
    await db.commit()

    session = await api(
        "dana",
        "PATCH",
        _url(world, world.quest),
        json={"started_session_id": str(world.other_session.id)},
    )
    assert session.status_code == 400
    giver = await api(
        "dana",
        "PATCH",
        _url(world, world.quest),
        json={"giver_entry_id": str(theirs.id)},
    )
    assert giver.status_code == 422
