"""Making an answer canon (IS-146, T7(a); lane 7 PR 2).

T7(a): canon now only for what everyone at the table can read. A narrower
answer — the party's included, since the wiki page it would land in is read by
the whole table — waits for the wiki lane's party and visibility blocks
(IS-148), so it is refused rather than made public.
"""

from __future__ import annotations

from sqlalchemy import select

from app.models.lore_entry import LoreEntry
from app.models.lore_entry_version import LoreEntryVersion


async def _answered(api, *, audience=None, answer="The twelfth landing was the ferry."):
    thread = await api.start(
        "priya",
        kind="question",
        title="Which landing was it?",
        body="?",
        audience=audience or {"kind": "table"},
    )
    reply = await api.reply("dana", thread["id"], answer)
    response = await api(
        "priya",
        "POST",
        f"/api/discussions/{thread['id']}/answer",
        json={"post_id": reply["id"]},
    )
    assert response.status_code == 200
    return thread, reply


async def test_an_answer_becomes_a_new_article(api, db):
    thread, reply = await _answered(api)
    response = await api(
        "dana",
        "POST",
        f"/api/discussion-posts/{reply['id']}/canon",
        json={
            "target": "new",
            "title": "The twelfth landing",
            "entry_type": "historical_event",
        },
    )
    assert response.status_code == 201, response.text
    entry_id = response.json()["lore_entry_id"]
    entry = await db.scalar(
        select(LoreEntry)
        .where(LoreEntry.id == entry_id)
        .execution_options(populate_existing=True)
    )
    assert entry.title == "The twelfth landing"
    assert entry.body == "The twelfth landing was the ferry."
    assert entry.campaign_id == api.world.campaign.id
    assert entry.proposed_by_bot is False

    read = await api("marcus", "GET", f"/api/discussions/{thread['id']}")
    post = next(p for p in read.json()["posts"] if p["id"] == reply["id"])
    assert post["canon"]["lore_entry_id"] == entry_id
    assert post["canon"]["title"] == "The twelfth landing"

    again = await api(
        "dana",
        "POST",
        f"/api/discussion-posts/{reply['id']}/canon",
        json={"target": "new", "title": "Again", "entry_type": "historical_event"},
    )
    assert again.status_code == 409


async def test_an_answer_becomes_a_section_with_a_version(api, db):
    w = api.world
    _, reply = await _answered(api)
    response = await api(
        "joss",
        "POST",
        f"/api/discussion-posts/{reply['id']}/canon",
        json={
            "target": "section",
            "lore_entry_id": str(w.article.id),
            "heading": "The twelfth landing",
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["lore_entry_id"] == str(w.article.id)
    entry = await db.scalar(
        select(LoreEntry)
        .where(LoreEntry.id == w.article.id)
        .execution_options(populate_existing=True)
    )
    assert entry.body == (
        "Kept by the harbour office.\n\n## The twelfth landing\n\n"
        "The twelfth landing was the ferry."
    )
    versions = (
        (
            await db.execute(
                select(LoreEntryVersion).where(
                    LoreEntryVersion.lore_entry_id == w.article.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert [v.body for v in versions] == ["Kept by the harbour office."]


async def test_a_confirmed_rumour_is_canon_able(api):
    w = api.world
    rumour = await api.start(
        "tomas",
        kind="rumour",
        title="Quill was in Kettlebridge",
        body="She was seen there.",
        audience={"kind": "table"},
        about={"kind": "quest", "id": str(w.quest.id)},
    )
    opening = rumour["posts"][0]["id"]
    url = f"/api/discussion-posts/{opening}/canon"
    body = {
        "target": "new",
        "title": "Quill in Kettlebridge",
        "entry_type": "historical_event",
    }
    assert (await api("dana", "POST", url, json=body)).status_code == 422  # undecided
    await api(
        "dana",
        "POST",
        f"/api/discussions/{rumour['id']}/verdict",
        json={"verdict": "denied"},
    )
    assert (await api("dana", "POST", url, json=body)).status_code == 422  # denied
    await api(
        "dana",
        "POST",
        f"/api/discussions/{rumour['id']}/verdict",
        json={"verdict": "confirmed"},
    )
    assert (await api("dana", "POST", url, json=body)).status_code == 201


async def test_what_cannot_be_made_canon(api):
    w = api.world
    # A narrower answer waits for the wiki lane (T7(a)) — the party's too: a
    # canon answer lands in a page the whole table reads, and Ines and Ade,
    # outside the party, would read it there (the lane 8 survey's leak).
    body = {"target": "new", "title": "T", "entry_type": "concept"}
    for audience in ({"kind": "mine"}, {"kind": "party"}):
        _, narrower = await _answered(api, audience=audience)
        response = await api(
            "dana", "POST", f"/api/discussion-posts/{narrower['id']}/canon", json=body
        )
        assert response.status_code == 422, audience
        assert "everyone at the table" in response.json()["detail"]

    thread, answer = await _answered(api)
    other = await api.reply("marcus", thread["id"], "Not the answer.")
    url = f"/api/discussion-posts/{other['id']}/canon"
    assert (await api("dana", "POST", url, json=body)).status_code == 422
    assert (
        await api(
            "priya", "POST", f"/api/discussion-posts/{answer['id']}/canon", json=body
        )
    ).status_code == 403
    # A section of something that isn't a live article of this campaign.
    for entry in (w.proposal, w.trashed_article):
        response = await api(
            "dana",
            "POST",
            f"/api/discussion-posts/{answer['id']}/canon",
            json={"target": "section", "lore_entry_id": str(entry.id), "heading": "H"},
        )
        assert response.status_code == 422
    # A title and a heading are needed.
    for bad in (
        {"target": "new", "title": " ", "entry_type": "concept"},
        {"target": "section", "lore_entry_id": str(w.article.id), "heading": " "},
    ):
        response = await api(
            "dana", "POST", f"/api/discussion-posts/{answer['id']}/canon", json=bad
        )
        assert response.status_code == 422
