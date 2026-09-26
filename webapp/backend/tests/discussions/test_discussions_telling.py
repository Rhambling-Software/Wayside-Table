"""Telling people about discussions: the bell, Needs you and the counts (lane 7
PR 2, #733, #654).

T5(a): everyone who can see a new thread gets a bell row; a reply reaches only
the thread's followers who can see *that post*; a verdict reaches the
followers; widening a thread tells its starter. Email and Discord stay off
unless someone switches them on (the grid's default), so nothing here sends.
"""

from __future__ import annotations

from sqlalchemy import select

from app.models.notification import Notification
from app.models.safety import SafetySubmission
from app.services import notification_settings_service

DISCUSSION_KINDS = (
    "thread_started",
    "thread_reply",
    "rumour_decided",
    "thread_widened",
)


async def _told(db, api, kind: str, subject_id) -> set[str]:
    """Who has a row of *kind* about *subject_id*, by the world's names."""
    rows = await db.execute(
        select(Notification.user_id).where(
            Notification.kind == kind, Notification.subject_id == subject_id
        )
    )
    by_id = {u.id: name for name, u in api.world.users.items()}
    return {by_id[uid] for uid in rows.scalars()}


async def _bell(api, who: str) -> list[dict]:
    response = await api(who, "GET", "/api/me/notifications", params={"limit": 50})
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_every_discussion_kind_is_in_the_discussions_row():
    for kind in DISCUSSION_KINDS:
        assert notification_settings_service.category_of(kind) == "discussions"


# ── A new thread (T5(a)) ─────────────────────────────────────────────────────


async def test_everyone_who_can_see_a_new_thread_is_told(api, db):
    table = await api.start(
        "priya",
        kind="discussion",
        title="Kettlebridge next?",
        body="…",
        audience={"kind": "table"},
    )
    assert await _told(db, api, "thread_started", table["id"]) == {
        "dana",
        "joss",
        "marcus",
        "tomas",
        "ines",
        "ade",
    }
    mine = await api.start(
        "priya", kind="question", title="Can I bring a guest?", body="?"
    )
    assert await _told(db, api, "thread_started", mine["id"]) == {"dana", "joss"}
    party = await api.start(
        "dana",
        kind="discussion",
        title="The party only",
        body="…",
        audience={"kind": "party"},
    )
    assert await _told(db, api, "thread_started", party["id"]) == {
        "joss",
        "priya",
        "marcus",
        "tomas",
    }


async def test_the_new_thread_sentences(api):
    w = api.world
    mine = await api.start(
        "priya", kind="question", title="Can I bring a guest?", body="?"
    )
    for_tomas = await api.start(
        "dana",
        kind="question",
        title="Did Bastian keep the key?",
        body="?",
        audience={"kind": "chosen", "people": [{"user_id": str(w.id("tomas"))}]},
    )
    rumour = await api.start(
        "marcus",
        kind="rumour",
        title="Quill was in Kettlebridge",
        body="!",
        audience={"kind": "table"},
        about={"kind": "quest", "id": str(w.quest.id)},
    )
    table_q = await api.start(
        "dana",
        kind="question",
        title="Level 5 next week?",
        body="?",
        audience={"kind": "table"},
    )

    dana = {i["href"]: i["what"] for i in await _bell(api, "dana")}
    base = f"/campaigns/{w.campaign.id}/discussions"
    assert (
        dana[f"{base}/{mine['id']}"]
        == "Priya asked you something: Can I bring a guest?"
    )
    assert dana[f"{base}/{rumour['id']}"] == (
        "Marcus posted a rumour: Quill was in Kettlebridge"
    )
    tomas = {i["href"]: i["what"] for i in await _bell(api, "tomas")}
    assert tomas[f"{base}/{for_tomas['id']}"] == (
        "A question for you from Dana: Did Bastian keep the key?"
    )
    assert (
        tomas[f"{base}/{table_q['id']}"] == "Dana asked a question: Level 5 next week?"
    )


# ── Replies ──────────────────────────────────────────────────────────────────


async def test_a_reply_reaches_the_followers_who_can_see_it(api, db):
    w = api.world
    thread = await api.start(
        "priya",
        kind="question",
        title="The split-key",
        body="Who?",
        audience={"kind": "table"},
    )
    tid = thread["id"]
    first = await api.reply("marcus", tid, "Not me.")
    # The starter and the GMs follow by default; Marcus wrote it.
    assert await _told(db, api, "thread_reply", first["id"]) == {
        "priya",
        "dana",
        "joss",
    }

    await api(
        "tomas", "PUT", f"/api/discussions/{tid}/follow", json={"following": True}
    )
    await api(
        "priya", "PUT", f"/api/discussions/{tid}/follow", json={"following": False}
    )
    second = await api.reply("dana", tid, "Ossian has it.")
    # Marcus follows now that he has posted; Tomás chose to; Priya chose not to.
    assert await _told(db, api, "thread_reply", second["id"]) == {
        "joss",
        "marcus",
        "tomas",
    }

    note = await api.reply(
        "dana",
        tid,
        "He had a copy cut.",
        audience={"kind": "chosen", "people": [{"user_id": str(w.id("tomas"))}]},
    )
    # Nobody is told of a post they can't see.
    assert await _told(db, api, "thread_reply", note["id"]) == {"joss", "tomas"}

    bell = {i["href"]: i["what"] for i in await _bell(api, "marcus")}
    assert any(what == "Dana replied to The split-key" for what in bell.values()), bell


async def test_a_reply_row_goes_when_its_post_does(api):
    thread = await api.start(
        "priya", kind="discussion", title="T", body="…", audience={"kind": "table"}
    )
    post = await api.reply("marcus", thread["id"], "Regrettable.")
    await api("dana", "DELETE", f"/api/discussion-posts/{post['id']}")
    rows = [i for i in await _bell(api, "priya") if i["kind"] == "thread_reply"]
    assert rows and all(i["unavailable"] for i in rows)
    assert all("Regrettable" not in str(i) for i in rows)


# ── Verdicts and widening ────────────────────────────────────────────────────


async def test_a_verdict_reaches_the_followers(api, db):
    w = api.world
    rumour = await api.start(
        "tomas",
        kind="rumour",
        title="Quill was in Kettlebridge",
        body="!",
        audience={"kind": "table"},
        about={"kind": "quest", "id": str(w.quest.id)},
    )
    await api(
        "ade",
        "PUT",
        f"/api/discussions/{rumour['id']}/follow",
        json={"following": True},
    )
    await api(
        "dana",
        "POST",
        f"/api/discussions/{rumour['id']}/verdict",
        json={"verdict": "confirmed"},
    )
    assert await _told(db, api, "rumour_decided", rumour["id"]) == {
        "tomas",
        "joss",
        "ade",
    }
    bell = [i for i in await _bell(api, "ade") if i["kind"] == "rumour_decided"]
    assert bell[0]["what"] == "Confirmed: Quill was in Kettlebridge"

    # Taking it back tells nobody new, and the row says it is gone.
    await api(
        "dana",
        "POST",
        f"/api/discussions/{rumour['id']}/verdict",
        json={"verdict": None},
    )
    assert await _told(db, api, "rumour_decided", rumour["id"]) == {
        "tomas",
        "joss",
        "ade",
    }
    bell = [i for i in await _bell(api, "ade") if i["kind"] == "rumour_decided"]
    assert bell[0]["unavailable"] is True


async def test_widening_tells_the_starter_and_narrowing_tells_nobody(api, db):
    w = api.world
    thread = await api.start(
        "priya", kind="discussion", title="A debt", body="Just us."
    )
    tid = thread["id"]
    await api(
        "dana", "PATCH", f"/api/discussions/{tid}", json={"audience": {"kind": "table"}}
    )
    assert await _told(db, api, "thread_widened", tid) == {"priya"}
    bell = [i for i in await _bell(api, "priya") if i["kind"] == "thread_widened"]
    assert bell[0]["what"] == "More people can see A debt now"

    narrow = {"kind": "chosen", "people": [{"user_id": str(w.id("tomas"))}]}
    await api("dana", "PATCH", f"/api/discussions/{tid}", json={"audience": narrow})
    assert await _told(db, api, "thread_widened", tid) == {"priya"}  # no new row

    # IS-162: Marcus was told about nothing here, but Priya's own rows about
    # it now read "No longer available", since she can't see it.
    bell = [i for i in await _bell(api, "priya") if i["kind"] == "thread_widened"]
    assert bell[0]["unavailable"] is True
    assert "A debt" not in str(bell)


async def test_a_starter_widening_their_own_thread_is_not_told(api, db):
    thread = await api.start("priya", kind="discussion", title="T", body="…")
    await api(
        "priya",
        "PATCH",
        f"/api/discussions/{thread['id']}",
        json={"audience": {"kind": "table"}},
    )
    assert await _told(db, api, "thread_widened", thread["id"]) == set()


async def test_a_narrowed_thread_s_rows_are_no_longer_available(api):
    thread = await api.start(
        "priya",
        kind="discussion",
        title="Kettlebridge",
        body="…",
        audience={"kind": "table"},
    )
    before = [i for i in await _bell(api, "marcus") if i["kind"] == "thread_started"]
    assert before[0]["what"] == "Priya started a thread: Kettlebridge"
    await api(
        "dana",
        "PATCH",
        f"/api/discussions/{thread['id']}",
        json={"audience": {"kind": "gm"}},
    )
    after = [i for i in await _bell(api, "marcus") if i["kind"] == "thread_started"]
    assert after[0]["unavailable"] is True
    assert "Kettlebridge" not in str(after)
    await api("dana", "DELETE", f"/api/discussions/{thread['id']}")
    rows = [i for i in await _bell(api, "joss") if i["kind"] == "thread_started"]
    assert rows[0]["unavailable"] is True


# ── Needs you (IS-152) ───────────────────────────────────────────────────────


async def _needs(api, who: str) -> list[dict]:
    response = await api(who, "GET", "/api/me/attention")
    assert response.status_code == 200, response.text
    return response.json()["items"]


async def test_the_gms_rumours_to_decide(api):
    w = api.world
    about = {"kind": "quest", "id": str(w.quest.id)}
    ids = []
    for title in ("One", "Two", "Three", "Four"):
        ids.append(
            (
                await api.start(
                    "tomas",
                    kind="rumour",
                    title=title,
                    body="!",
                    audience={"kind": "table"},
                    about=about,
                )
            )["id"]
        )
    await api(
        "dana", "POST", f"/api/discussions/{ids[0]}/verdict", json={"verdict": "denied"}
    )
    await api("dana", "DELETE", f"/api/discussions/{ids[1]}")
    items = [i for i in await _needs(api, "dana") if i["kind"] == "rumours_to_decide"]
    assert len(items) == 1
    assert items[0]["count"] == 2
    assert (
        items[0]["href"]
        == f"/campaigns/{w.campaign.id}/discussions?kind=rumour&state=open"
    )
    assert not [
        i for i in await _needs(api, "tomas") if i["kind"] == "rumours_to_decide"
    ]


async def test_the_gms_questions_waiting(api):
    await api.start("priya", kind="question", title="Guest?", body="?")
    answered_by_gm = await api.start(
        "marcus", kind="question", title="Level?", body="?", audience={"kind": "table"}
    )
    await api.reply("joss", answered_by_gm["id"], "Five.")
    await api.start("dana", kind="question", title="GM's own", body="?")
    items = [i for i in await _needs(api, "dana") if i["kind"] == "questions_waiting"]
    assert [i["count"] for i in items] == [1]


async def test_a_question_for_you_and_for_the_party(api):
    w = api.world
    for_tomas = await api.start(
        "dana",
        kind="question",
        title="Did Bastian keep the key?",
        body="?",
        audience={"kind": "chosen", "people": [{"user_id": str(w.id("tomas"))}]},
    )
    await api.start(
        "dana",
        kind="question",
        title="Level 5 next week?",
        body="?",
        audience={"kind": "table"},
    )
    await api.start(
        "priya",
        kind="question",
        title="A player's own",
        body="?",
        audience={"kind": "table"},
    )

    tomas = {
        i["kind"]: i
        for i in await _needs(api, "tomas")
        if i["kind"].startswith("question_")
    }
    assert tomas["question_for_you"]["title"] == "Did Bastian keep the key?"
    assert tomas["question_for_you"]["href"] == (
        f"/campaigns/{w.campaign.id}/discussions/{for_tomas['id']}"
    )
    assert tomas["question_for_party"]["title"] == "Level 5 next week?"

    marcus = [
        i for i in await _needs(api, "marcus") if i["kind"].startswith("question_")
    ]
    assert [(i["kind"], i["title"]) for i in marcus] == [
        ("question_for_party", "Level 5 next week?")
    ]

    # Once Tomás has posted in it, it no longer waits on him.
    await api.reply("tomas", for_tomas["id"], "He did.")
    tomas = [i["kind"] for i in await _needs(api, "tomas")]
    assert "question_for_you" not in tomas


# ── The counts ───────────────────────────────────────────────────────────────


async def test_talk_counts_carry_the_safety_queue_for_the_gms(api, db):
    w = api.world
    from datetime import date

    for _ in range(2):
        db.add(
            SafetySubmission(
                campaign_id=w.campaign.id,
                kind="veil",
                text="…",
                submitted_on=date.today(),
            )
        )
    await db.flush()
    url = f"/api/campaigns/{w.campaign.id}/talk-counts"
    assert (await api("dana", "GET", url)).json()["safety_waiting"] == 2
    assert (await api("priya", "GET", url)).json()["safety_waiting"] is None
