"""What happens to discussions when an account goes, and in an export and an
import (lane 7 PR 2, #733, #654)."""

from __future__ import annotations

import io
import json
import uuid
import zipfile

from sqlalchemy import func, select

from app.models.discussion import (
    DiscussionAudiencePerson,
    DiscussionFollow,
    DiscussionPost,
    DiscussionRead,
    DiscussionThread,
)
from app.models.user import TOMBSTONE_USER_ID
from app.services import account_deletion_service
from tests.import_answer import import_answer


# ── Account deletion ─────────────────────────────────────────────────────────


async def test_a_departed_members_posts_stay_as_deleted_user(api, db):
    w = api.world
    thread = await api.start(
        "tomas",
        kind="question",
        title="Who has the key?",
        body="Not me.",
        audience={"kind": "table"},
    )
    await api.reply("tomas", thread["id"], "Still not me.")
    chosen = await api.start(
        "dana",
        kind="discussion",
        title="For Tomás",
        body="…",
        audience={"kind": "chosen", "people": [{"user_id": str(w.id("tomas"))}]},
    )
    await api(
        "tomas",
        "PUT",
        f"/api/discussions/{chosen['id']}/follow",
        json={"following": True},
    )
    await api("tomas", "GET", f"/api/discussions/{chosen['id']}")

    tomas = w.users["tomas"]
    counts = await account_deletion_service.delete_user_account(
        db, tomas, actor_id=tomas.id
    )
    assert counts["discussion_posts"] == 2
    assert counts["discussion_threads"] == 1

    for model, column in (
        (DiscussionFollow, DiscussionFollow.user_id),
        (DiscussionRead, DiscussionRead.user_id),
        (DiscussionAudiencePerson, DiscussionAudiencePerson.user_id),
    ):
        assert (
            await db.scalar(
                select(func.count()).select_from(model).where(column == tomas.id)
            )
            == 0
        )
    assert (
        await db.scalar(
            select(func.count())
            .select_from(DiscussionPost)
            .where(DiscussionPost.author_id == TOMBSTONE_USER_ID)
        )
        == 2
    )

    read = (await api("priya", "GET", f"/api/discussions/{thread['id']}")).json()
    assert read["started_by"]["name"] == "Deleted user"
    assert [p["author"]["name"] for p in read["posts"]] == [
        "Deleted user",
        "Deleted user",
    ]
    # A chosen audience that named only them is the GMs' now.
    assert (
        await api("priya", "GET", f"/api/discussions/{chosen['id']}")
    ).status_code == 404
    assert (
        await api("joss", "GET", f"/api/discussions/{chosen['id']}")
    ).status_code == 200


# ── Export and import ────────────────────────────────────────────────────────


async def _export(api) -> dict:
    response = await api(
        "dana", "GET", f"/api/campaigns/{api.world.campaign.id}/export"
    )
    assert response.status_code == 200, response.text
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    return archive, json.loads(archive.read("data.json"))


async def _seed(api):
    w = api.world
    question = await api.start(
        "priya",
        kind="question",
        title="Which landing?",
        body="?",
        audience={"kind": "table"},
        about={"kind": "session", "id": str(w.played.id)},
    )
    answer = await api.reply("dana", question["id"], "The twelfth.")
    await api(
        "priya",
        "POST",
        f"/api/discussions/{question['id']}/answer",
        json={"post_id": answer["id"]},
    )
    await api(
        "dana",
        "POST",
        f"/api/discussion-posts/{answer['id']}/canon",
        json={
            "target": "section",
            "lore_entry_id": str(w.article.id),
            "heading": "The landing",
        },
    )
    await api.reply(
        "dana",
        question["id"],
        "A note for Priya.",
        audience={"kind": "chosen", "people": [{"user_id": str(w.id("priya"))}]},
    )
    hidden = await api.reply("tomas", question["id"], "Hidden words.")
    await api("dana", "POST", f"/api/discussion-posts/{hidden['id']}/hide")
    private = await api.start(
        "marcus", kind="discussion", title="Just Marcus", body="Mine."
    )
    party = await api.start(
        "dana",
        kind="discussion",
        title="For the party",
        body="…",
        audience={"kind": "party"},
    )
    await api("dana", "POST", f"/api/discussions/{party['id']}/lock")
    gone = await api.start("dana", kind="discussion", title="Deleted one", body="…")
    await api("dana", "DELETE", f"/api/discussions/{gone['id']}")
    return question, private, party


async def test_the_export_carries_threads_but_not_the_deleted_or_reads(api):
    await _seed(api)
    archive, data = await _export(api)
    assert data["schema_version"] == "20"
    threads = {t["title"]: t for t in data["discussions"]}
    assert set(threads) == {"Which landing?", "Just Marcus", "For the party"}
    question = threads["Which landing?"]
    assert question["kind"] == "question"
    assert question["about"]["session_key"] is not None
    assert question["audience"] == {
        "kind": "table",
        "member_keys": [],
        "characters": [],
    }
    assert question["started_by"]["name"] == "Priya"
    bodies = [p["body"] for p in question["posts"]]
    assert bodies == ["?", "The twelfth.", "A note for Priya.", "Hidden words."]
    assert question["answer_post"] == 1
    assert question["posts"][1]["canon_lore_key"] is not None
    assert question["posts"][2]["audience"]["kind"] == "chosen"
    assert question["posts"][2]["audience"]["member_keys"]
    assert question["posts"][3]["hidden"] is True
    assert threads["For the party"]["locked"] is True
    assert threads["Just Marcus"]["audience"]["kind"] == "mine"
    for name in archive.namelist():
        assert b"Deleted one" not in archive.read(name), name


async def test_an_import_restores_threads_never_wider(api, db):
    await _seed(api)
    response = await api(
        "dana", "GET", f"/api/campaigns/{api.world.campaign.id}/export"
    )
    imported = import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={"file": ("export.zip", response.content, "application/zip")},
        )
    )
    assert imported.status_code == 201, imported.text
    new_id = uuid.UUID(imported.json()["id"])

    threads = {
        t.title: t
        for t in (
            await db.execute(
                select(DiscussionThread).where(DiscussionThread.campaign_id == new_id)
            )
        ).scalars()
    }
    assert set(threads) == {"Which landing?", "Just Marcus", "For the party"}
    # Nobody named in an audience has an account here yet, so a narrow
    # audience comes back as the GMs' — never wider than it was.
    assert threads["Just Marcus"].audience_kind == "gm"
    assert threads["For the party"].audience_kind == "party"
    assert threads["For the party"].locked_at is not None
    question = threads["Which landing?"]
    assert question.audience_kind == "table"
    assert question.session_id is not None
    assert question.started_by is None
    assert question.imported_starter == "Priya"

    posts = (
        (
            await db.execute(
                select(DiscussionPost)
                .where(DiscussionPost.thread_id == question.id)
                .order_by(DiscussionPost.created_at)
            )
        )
        .scalars()
        .all()
    )
    assert [p.body for p in posts] == [
        "?",
        "The twelfth.",
        "A note for Priya.",
        "Hidden words.",
    ]
    assert [p.imported_author for p in posts] == ["Priya", "Dana", "Dana", "Tomás"]
    assert question.answer_post_id == posts[1].id
    assert posts[1].canon_lore_entry_id is not None
    assert posts[2].audience_kind == "gm"
    assert posts[3].hidden_at is not None

    # The importer reads it, and imported writers are named.
    read = (await api("dana", "GET", f"/api/discussions/{question.id}")).json()
    assert [p["author"]["name"] for p in read["posts"]] == [
        "Priya",
        "Dana",
        "Dana",
        "Tomás",
    ]
    assert read["started_by"]["name"] == "Priya"
