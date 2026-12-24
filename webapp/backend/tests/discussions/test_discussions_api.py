"""Discussions: starting, reading, replying and looking after a thread (lane 7).

The endpoints of ``app/routers/discussions.py``, one behaviour per test. The
leak crawl, which walks every read as every reader, is
``test_discussions_crawl``.
"""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select

from app.models.campaign import Campaign
from app.models.discussion import DiscussionPost, DiscussionThread


def _cid(api):
    return api.world.campaign.id


async def _board(api, who, **params):
    response = await api(
        who, "GET", f"/api/campaigns/{_cid(api)}/discussions", params=params
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _read(api, who, tid):
    response = await api(who, "POST", f"/api/discussions/{tid}/read")
    assert response.status_code == 204, response.text


async def _thread(api, who, tid):
    response = await api(who, "GET", f"/api/discussions/{tid}")
    assert response.status_code == 200, response.text
    return response.json()


# ── Starting a thread ────────────────────────────────────────────────────────


async def test_a_players_thread_defaults_to_just_them_and_the_gms(api):
    thread = await api.start(
        "priya", kind="question", title="Can I bring a guest?", body="On Monday."
    )
    assert thread["audience"]["kind"] == "mine"
    assert thread["audience"]["user"]["name"] == "Priya"
    assert [g["name"] for g in thread["audience"]["gms"]] == ["Dana", "Joss"]
    assert thread["kind"] == "question"
    assert thread["state"] == "open"
    assert thread["started_by"]["name"] == "Priya"
    assert thread["posts"][0]["body"] == "On Monday."
    assert thread["posts"][0]["is_opening"] is True
    assert {p["name"] for p in thread["seen_by"]} == {"Priya", "Dana", "Joss"}


async def test_a_gms_thread_defaults_to_the_table(api):
    thread = await api.start(
        "dana", kind="discussion", title="Where next?", body="Two roads."
    )
    assert thread["audience"]["kind"] == "table"


async def test_a_thread_about_a_session_that_is_not_cancelled(api):
    """T1(a): an upcoming session can be talked about; a cancelled one can't."""
    w = api.world
    thread = await api.start(
        "priya",
        kind="question",
        title="Are we starting at level 5?",
        body="Asking ahead.",
        audience={"kind": "table"},
        about={"kind": "session", "id": str(w.upcoming.id)},
    )
    assert thread["about"]["kind"] == "session"
    assert thread["about"]["id"] == str(w.upcoming.id)
    assert thread["about"]["label"].startswith("Session ")
    assert thread["about"]["title"] == "Kettlebridge at dusk"

    for session_id in (w.cancelled.id, w.other_session.id, uuid.uuid4()):
        response = await api(
            "priya",
            "POST",
            f"/api/campaigns/{w.campaign.id}/discussions",
            json={
                "kind": "question",
                "title": "Hm",
                "body": "Hm.",
                "about": {"kind": "session", "id": str(session_id)},
            },
        )
        assert response.status_code == 422, response.text


async def test_a_thread_about_an_article(api):
    w = api.world
    thread = await api.start(
        "marcus",
        kind="discussion",
        title="Who keeps the ledger?",
        body="Someone must.",
        about={"kind": "wiki", "id": str(w.article.id)},
    )
    assert thread["about"] == {
        "kind": "wiki",
        "id": str(w.article.id),
        "label": "The Tidewatch Ledger",
        "title": "The Tidewatch Ledger",
    }
    for entry in (w.proposal, w.trashed_article):
        response = await api(
            "marcus",
            "POST",
            f"/api/campaigns/{w.campaign.id}/discussions",
            json={
                "kind": "discussion",
                "title": "Hm",
                "body": "Hm.",
                "about": {"kind": "wiki", "id": str(entry.id)},
            },
        )
        assert response.status_code == 422, response.text


async def test_a_rumour_needs_a_quest_its_writer_can_see(api):
    """T6(a): a rumour is about a quest — a page of kind ``quest`` since lane
    8 PR 4 — or, per D196/W10, about nothing yet."""
    w = api.world
    url = f"/api/campaigns/{w.campaign.id}/discussions"
    base = {
        "kind": "rumour",
        "title": "Quill was in Kettlebridge",
        "body": "So I heard.",
    }

    # D196/W10: a rumour needs no quest at all.
    no_quest = await api.start("tomas", **base, audience={"kind": "table"})
    assert no_quest["about"] is None
    # A quest the players can't see reads exactly like one that doesn't exist.
    hidden = await api(
        "tomas",
        "POST",
        url,
        json={**base, "about": {"kind": "quest", "id": str(w.secret_quest.id)}},
    )
    nowhere = await api(
        "tomas",
        "POST",
        url,
        json={**base, "about": {"kind": "quest", "id": str(uuid.uuid4())}},
    )
    assert hidden.status_code == nowhere.status_code == 422
    assert hidden.json() == nowhere.json()

    rumour = await api.start(
        "tomas",
        **base,
        audience={"kind": "table"},
        about={"kind": "quest", "id": str(w.quest.id)},
    )
    assert rumour["about"]["kind"] == "quest"
    assert rumour["about"]["label"] == "Where Sister Quill has been"
    assert rumour["state"] == "open"

    # Only a rumour is about a quest.
    response = await api(
        "tomas",
        "POST",
        url,
        json={
            "kind": "question",
            "title": "Hm",
            "body": "Hm.",
            "about": {"kind": "quest", "id": str(w.quest.id)},
        },
    )
    assert response.status_code == 422


async def test_what_a_thread_needs(api):
    url = f"/api/campaigns/{_cid(api)}/discussions"
    for payload in (
        {"kind": "question", "title": "  ", "body": "Body."},
        {"kind": "question", "title": "Title", "body": "   "},
        {"kind": "poll", "title": "Title", "body": "Body."},
        {
            "kind": "question",
            "title": "Title",
            "body": "Body.",
            "audience": {"kind": "gm"},
        },
    ):
        response = await api("priya", "POST", url, json=payload)
        assert response.status_code == 422, payload
    outsider = await api(
        "kit", "POST", url, json={"kind": "question", "title": "T", "body": "B"}
    )
    assert outsider.status_code == 403


# ── The board ────────────────────────────────────────────────────────────────


async def test_the_board_is_newest_activity_first_with_counts(api):
    first = await api.start(
        "priya", kind="question", title="First", body="One.", audience={"kind": "table"}
    )
    second = await api.start(
        "marcus",
        kind="discussion",
        title="Second",
        body="Two.",
        audience={"kind": "table"},
    )
    await api.reply("dana", first["id"], "A reply.")

    board = await _board(api, "priya")
    assert [t["title"] for t in board["threads"]] == ["First", "Second"]
    row = board["threads"][0]
    assert row["reply_count"] == 1
    assert row["unread"] == 1  # Dana's reply; her own opening post never counts
    assert row["following"] is True  # the starter follows by default
    assert row["started_by"]["name"] == "Priya"
    assert row["started_by_you"] is True
    other = board["threads"][1]
    assert other["unread"] == 1  # Marcus's opening post
    assert other["following"] is False
    assert other["started_by_you"] is False
    assert board["next_cursor"] is None

    # Opening it (the GET) leaves its count alone; marking it read clears it.
    await _thread(api, "priya", first["id"])
    assert (await _board(api, "priya"))["threads"][0]["unread"] == 1
    await _read(api, "priya", first["id"])
    board = await _board(api, "priya")
    assert board["threads"][0]["unread"] == 0
    assert second["id"] == board["threads"][1]["id"]


async def test_the_board_filters(api):
    w = api.world
    q = await api.start(
        "priya", kind="question", title="Q", body="?", audience={"kind": "table"}
    )
    await api.start(
        "priya",
        kind="discussion",
        title="D",
        body="…",
        audience={"kind": "table"},
        about={"kind": "session", "id": str(w.played.id)},
    )
    r = await api.start(
        "tomas",
        kind="rumour",
        title="R",
        body="!",
        audience={"kind": "table"},
        about={"kind": "quest", "id": str(w.quest.id)},
    )
    reply = await api.reply("dana", q["id"], "Yes.")
    await api(
        "priya",
        "POST",
        f"/api/discussions/{q['id']}/answer",
        json={"post_id": reply["id"]},
    )

    async def titles(**params):
        return [t["title"] for t in (await _board(api, "marcus", **params))["threads"]]

    assert await titles(kind="question") == ["Q"]
    assert await titles(kind="question", state="open") == []
    assert await titles(kind="question", state="answered") == ["Q"]
    assert await titles(session_id=str(w.played.id)) == ["D"]
    assert await titles(plot_thread_id=str(w.quest.id)) == ["R"]
    assert set(await titles(state="open")) == {"D", "R"}
    # A filter on something the reader can't see finds nothing, not an error.
    assert await titles(plot_thread_id=str(w.secret_quest.id)) == []
    assert r["id"]


async def test_the_board_pages_with_a_cursor(api):
    for n in range(5):
        await api.start("dana", kind="discussion", title=f"T{n}", body="…")
    page = await _board(api, "priya", limit=2)
    seen = [t["title"] for t in page["threads"]]
    while page["next_cursor"]:
        page = await _board(api, "priya", limit=2, cursor=page["next_cursor"])
        seen += [t["title"] for t in page["threads"]]
    assert seen == ["T4", "T3", "T2", "T1", "T0"]


async def test_a_gms_note_does_not_count_for_a_player(api):
    """A count that moved would say a hidden post is there (#1664)."""
    thread = await api.start(
        "dana",
        kind="discussion",
        title="The ferry",
        body="Where next?",
        audience={"kind": "table"},
    )
    await api("marcus", "POST", f"/api/discussions/{thread['id']}/read")
    counts = f"/api/campaigns/{_cid(api)}/talk-counts"

    async def seen_by(who):
        (row,) = (await _board(api, who))["threads"]
        talk = (await api(who, "GET", counts)).json()
        return row["reply_count"], row["unread"], talk["discussions_unread"]

    before = await seen_by("marcus")
    await api.reply("dana", thread["id"], "He is lying.", audience={"kind": "gm"})

    assert await seen_by("marcus") == before == (0, 0, 0)
    assert (await seen_by("joss"))[0] == 1


async def test_talk_counts(api):
    w = api.world
    await api.start(
        "dana",
        kind="question",
        title="About 13",
        body="?",
        about={"kind": "session", "id": str(w.played.id)},
    )
    answered = await api.start(
        "dana",
        kind="question",
        title="Also about 13",
        body="?",
        about={"kind": "session", "id": str(w.played.id)},
    )
    reply = await api.reply("priya", answered["id"], "This.")
    await api(
        "dana",
        "POST",
        f"/api/discussions/{answered['id']}/answer",
        json={"post_id": reply["id"]},
    )

    response = await api(
        "marcus",
        "GET",
        f"/api/campaigns/{w.campaign.id}/talk-counts",
        params={"session_id": str(w.played.id)},
    )
    assert response.status_code == 200
    # ``safety_waiting`` is the GMs' only (lane 7 PR 2), so a player's is null.
    assert response.json() == {
        "discussions_unread": 2,
        "about": {"threads": 2, "open": 1},
        "safety_waiting": None,
    }
    plain = await api("marcus", "GET", f"/api/campaigns/{w.campaign.id}/talk-counts")
    assert plain.json() == {
        "discussions_unread": 2,
        "about": None,
        "safety_waiting": None,
    }


# ── A thread ─────────────────────────────────────────────────────────────────


async def test_posts_are_oldest_first_with_who_wrote_them(api):
    thread = await api.start(
        "priya",
        kind="question",
        title="The split-key",
        body="Who has it?",
        audience={"kind": "table"},
    )
    await api.reply("tomas", thread["id"], "Not me.")
    await api.reply("dana", thread["id"], "Ossian does.")
    read = await _thread(api, "marcus", thread["id"])
    assert [p["body"] for p in read["posts"]] == [
        "Who has it?",
        "Not me.",
        "Ossian does.",
    ]
    priya, tomas, dana = (p["author"] for p in read["posts"])
    assert priya == {
        "user_id": str(api.world.id("priya")),
        "name": "Priya",
        "pronouns": "she/her",
        "character": {"name": "Ossian Vale", "pronouns": None},
        "is_gm": False,
    }
    assert tomas["character"]["name"] == "Bastian Crowe"
    assert dana["is_gm"] is True and dana["character"] is None
    assert read["reply_count"] == 2


async def test_the_page_is_told_which_posts_were_unread_as_it_opened(api):
    # #1020: marking a thread read moves the position, but the answer that opens it still
    # says which posts were new, so the page can mark them for this visit.
    thread = await api.start(
        "priya",
        kind="question",
        title="The split-key",
        body="Who has it?",
        audience={"kind": "table"},
    )
    await api.reply("tomas", thread["id"], "Not me.")
    await api.reply("dana", thread["id"], "Ossian does.")

    first = await _thread(api, "priya", thread["id"])
    # Her own opening post is never new; the two replies since she wrote it are.
    assert [p["is_new"] for p in first["posts"]] == [False, True, True]
    assert first["read_through"] is not None

    # The GET moved nothing (#1163): she sees the same again.
    same = await _thread(api, "priya", thread["id"])
    assert [p["is_new"] for p in same["posts"]] == [False, True, True]
    assert same["read_through"] == first["read_through"]

    # Marking it read moves her position on: nothing is new the next time...
    await _read(api, "priya", thread["id"])
    again = await _thread(api, "priya", thread["id"])
    assert [p["is_new"] for p in again["posts"]] == [False, False, False]
    assert again["read_through"] > first["read_through"]

    # ...and only what came after is new the time after that.
    await api.reply("tomas", thread["id"], "Sorry, late.")
    later = await _thread(api, "priya", thread["id"])
    assert [p["is_new"] for p in later["posts"]] == [False, False, False, True]

    # Someone who has never opened it has no position, and everything that is
    # not theirs is new.
    marcus = await _thread(api, "marcus", thread["id"])
    assert marcus["read_through"] is None
    assert [p["is_new"] for p in marcus["posts"]] == [True, True, True, True]


async def test_opening_a_thread_does_not_mark_it_read_but_the_post_does(api):
    # #1163: a GET must not write, so a prefetch or link preview cannot clear
    # someone's unread state.
    thread = await api.start(
        "priya", kind="question", title="Q", body="?", audience={"kind": "table"}
    )
    await api.reply("tomas", thread["id"], "A reply.")
    counts = f"/api/campaigns/{_cid(api)}/talk-counts"

    async def unread(who):
        return (await api(who, "GET", counts)).json()["discussions_unread"]

    assert await unread("priya") == 1
    assert await unread("marcus") == 1

    await _thread(api, "priya", thread["id"])
    assert await unread("priya") == 1  # the GET changed nothing

    response = await api("priya", "POST", f"/api/discussions/{thread['id']}/read")
    assert response.status_code == 204 and response.content == b""
    assert await unread("priya") == 0
    assert await unread("marcus") == 1  # another member's state is theirs

    # Idempotent.
    await _read(api, "priya", thread["id"])
    assert await unread("priya") == 0


async def test_a_hidden_post_is_not_new_to_a_player_but_is_to_the_gm(api):
    thread = await api.start(
        "priya", kind="question", title="Q", body="?", audience={"kind": "table"}
    )
    quiet = await api.reply("tomas", thread["id"], "Something unwise.")
    await api("dana", "POST", f"/api/discussion-posts/{quiet['id']}/hide")

    player = await _thread(api, "marcus", thread["id"])
    assert [p["is_new"] for p in player["posts"] if p["id"] == quiet["id"]] == [False]
    gm = await _thread(api, "dana", thread["id"])
    assert [p["is_new"] for p in gm["posts"] if p["id"] == quiet["id"]] == [True]


async def test_a_thread_nobody_may_see_is_a_404_like_one_that_does_not_exist(api):
    thread = await api.start(
        "priya", kind="discussion", title="Private", body="Just us."
    )
    tid = thread["id"]
    for who in ("marcus", "kit"):
        for method, url, body in (
            ("GET", f"/api/discussions/{tid}", None),
            ("POST", f"/api/discussions/{tid}/read", None),
            ("POST", f"/api/discussions/{tid}/posts", {"body": "Hi."}),
            ("PUT", f"/api/discussions/{tid}/follow", {"following": True}),
            ("POST", f"/api/discussions/{tid}/answer", {"post_id": None}),
            ("PATCH", f"/api/discussions/{tid}", {"title": "Mine now"}),
        ):
            seen = await api(who, method, url, json=body)
            missing = await api(
                who, method, url.replace(tid, str(uuid.uuid4())), json=body
            )
            assert seen.status_code == missing.status_code == 404, (who, url)
            assert seen.json() == missing.json()
    # The GMs see it.
    for gm in ("dana", "joss"):
        assert (await api(gm, "GET", f"/api/discussions/{tid}")).status_code == 200


async def test_a_locked_thread_takes_no_posts_from_anyone(api):
    thread = await api.start(
        "priya", kind="discussion", title="Done", body="…", audience={"kind": "table"}
    )
    tid = thread["id"]
    assert (
        await api("priya", "POST", f"/api/discussions/{tid}/lock")
    ).status_code == 403
    locked = await api("dana", "POST", f"/api/discussions/{tid}/lock")
    assert locked.status_code == 200
    assert locked.json()["locked"]["by"]["name"] == "Dana"
    for who in ("priya", "dana"):
        response = await api(
            who, "POST", f"/api/discussions/{tid}/posts", json={"body": "One more."}
        )
        assert response.status_code == 409, who
    unlocked = await api("dana", "POST", f"/api/discussions/{tid}/unlock")
    assert unlocked.json()["locked"] is None
    await api.reply("priya", tid, "One more.")


async def test_a_gms_note_reaches_only_its_own_audience(api):
    w = api.world
    thread = await api.start(
        "priya",
        kind="question",
        title="The split-key",
        body="Who?",
        audience={"kind": "table"},
    )
    tid = thread["id"]
    note = await api.reply(
        "dana",
        tid,
        "He also had a copy cut.",
        audience={"kind": "chosen", "people": [{"user_id": str(w.id("priya"))}]},
    )
    assert note["audience"]["kind"] == "chosen"
    assert [p["name"] for p in note["audience"]["people"]] == ["Priya"]

    assert any(
        p["id"] == note["id"] for p in (await _thread(api, "priya", tid))["posts"]
    )
    assert any(
        p["id"] == note["id"] for p in (await _thread(api, "joss", tid))["posts"]
    )
    marcus = await _thread(api, "marcus", tid)
    assert all(p["id"] != note["id"] for p in marcus["posts"])
    assert marcus["reply_count"] == 0


async def test_a_note_that_reaches_further_than_its_thread_is_refused(api):
    """IS-145: said before posting (the check), and refused if posted anyway."""
    w = api.world
    thread = await api.start(
        "priya", kind="discussion", title="A debt", body="Just us."
    )
    tid = thread["id"]
    check = await api(
        "dana",
        "POST",
        f"/api/discussions/{tid}/audience-check",
        json={"audience": {"kind": "table"}},
    )
    assert check.status_code == 200
    assert check.json() == {
        "ok": False,
        "reason": "This thread is only Priya, Joss and you, so a post in it cannot "
        "reach further. Widen the thread first, or start a new one for the table.",
    }
    ok = await api(
        "dana",
        "POST",
        f"/api/discussions/{tid}/audience-check",
        json={"audience": {"kind": "gm"}},
    )
    assert ok.json() == {"ok": True, "reason": None}

    refused = await api(
        "dana",
        "POST",
        f"/api/discussions/{tid}/posts",
        json={"body": "Everyone should know.", "audience": {"kind": "table"}},
    )
    assert refused.status_code == 422
    assert refused.json()["detail"] == check.json()["reason"]
    # Tomás is not in the thread, so naming him reaches further too.
    tomas = await api(
        "dana",
        "POST",
        f"/api/discussions/{tid}/posts",
        json={
            "body": "…",
            "audience": {"kind": "chosen", "people": [{"user_id": str(w.id("tomas"))}]},
        },
    )
    assert tomas.status_code == 422


async def test_only_a_gm_writes_a_note(api):
    thread = await api.start(
        "priya", kind="discussion", title="T", body="…", audience={"kind": "table"}
    )
    response = await api(
        "priya",
        "POST",
        f"/api/discussions/{thread['id']}/posts",
        json={"body": "Psst.", "audience": {"kind": "mine"}},
    )
    assert response.status_code == 403
    check = await api(
        "priya",
        "POST",
        f"/api/discussions/{thread['id']}/audience-check",
        json={"audience": {"kind": "mine"}},
    )
    assert check.status_code == 403


# ── Answers and verdicts ─────────────────────────────────────────────────────


async def test_the_asker_or_a_gm_marks_the_answer(api):
    thread = await api.start(
        "priya",
        kind="question",
        title="Level 5?",
        body="Are we?",
        audience={"kind": "table"},
    )
    tid = thread["id"]
    opening = thread["posts"][0]["id"]
    reply = await api.reply("dana", tid, "Yes.")
    url = f"/api/discussions/{tid}/answer"

    assert (
        await api("marcus", "POST", url, json={"post_id": reply["id"]})
    ).status_code == 403
    assert (
        await api("priya", "POST", url, json={"post_id": opening})
    ).status_code == 422
    marked = await api("priya", "POST", url, json={"post_id": reply["id"]})
    assert marked.status_code == 200
    body = marked.json()
    assert body["state"] == "answered"
    assert body["answer_post_id"] == reply["id"]
    assert [p["is_answer"] for p in body["posts"]] == [False, True]

    cleared = await api("joss", "POST", url, json={"post_id": None})
    assert cleared.json()["state"] == "open"

    discussion = await api.start(
        "priya", kind="discussion", title="D", body="…", audience={"kind": "table"}
    )
    other = await api.reply("dana", discussion["id"], "Hm.")
    response = await api(
        "dana",
        "POST",
        f"/api/discussions/{discussion['id']}/answer",
        json={"post_id": other["id"]},
    )
    assert response.status_code == 422


async def test_a_note_is_never_the_answer(api):
    w = api.world
    thread = await api.start(
        "priya", kind="question", title="Q", body="?", audience={"kind": "table"}
    )
    note = await api.reply(
        "dana",
        thread["id"],
        "Only you.",
        audience={"kind": "chosen", "people": [{"user_id": str(w.id("priya"))}]},
    )
    response = await api(
        "dana",
        "POST",
        f"/api/discussions/{thread['id']}/answer",
        json={"post_id": note["id"]},
    )
    assert response.status_code == 422


async def test_deleting_or_hiding_the_answer_reopens_the_question(api):
    thread = await api.start(
        "priya", kind="question", title="Q", body="?", audience={"kind": "table"}
    )
    tid = thread["id"]
    for action in ("hide", "delete"):
        reply = await api.reply("dana", tid, f"Answer to {action}.")
        await api(
            "priya",
            "POST",
            f"/api/discussions/{tid}/answer",
            json={"post_id": reply["id"]},
        )
        assert (await _thread(api, "priya", tid))["state"] == "answered"
        if action == "hide":
            response = await api(
                "dana", "POST", f"/api/discussion-posts/{reply['id']}/hide"
            )
        else:
            response = await api(
                "dana", "DELETE", f"/api/discussion-posts/{reply['id']}"
            )
        assert response.status_code in (200, 204)
        after = await _thread(api, "priya", tid)
        assert after["state"] == "open"
        assert after["answer_post_id"] is None


async def test_a_gm_confirms_or_denies_a_rumour(api):
    w = api.world
    rumour = await api.start(
        "tomas",
        kind="rumour",
        title="Quill was in Kettlebridge",
        body="So I heard.",
        audience={"kind": "table"},
        about={"kind": "quest", "id": str(w.quest.id)},
    )
    url = f"/api/discussions/{rumour['id']}/verdict"
    assert (
        await api("tomas", "POST", url, json={"verdict": "confirmed"})
    ).status_code == 403
    confirmed = await api("dana", "POST", url, json={"verdict": "confirmed"})
    assert confirmed.status_code == 200
    assert confirmed.json()["state"] == "confirmed"
    assert confirmed.json()["verdict"]["by"]["name"] == "Dana"
    denied = await api("joss", "POST", url, json={"verdict": "denied"})
    assert denied.json()["state"] == "denied"
    cleared = await api("dana", "POST", url, json={"verdict": None})
    assert cleared.json()["state"] == "open"
    assert cleared.json()["verdict"] is None
    # The quest itself is untouched (T6: a verdict never changes a quest).
    assert w.extra["quest_details"].status.value == "active"

    question = await api.start("dana", kind="question", title="Q", body="?")
    response = await api(
        "dana",
        "POST",
        f"/api/discussions/{question['id']}/verdict",
        json={"verdict": "denied"},
    )
    assert response.status_code == 422


# ── Who can see it, changed ──────────────────────────────────────────────────


async def test_a_gm_widens_or_narrows_and_is_told_who_gains_and_loses(api):
    w = api.world
    thread = await api.start(
        "priya", kind="discussion", title="A debt", body="Just us."
    )
    tid = thread["id"]
    preview = await api(
        "dana",
        "POST",
        f"/api/discussions/{tid}/audience-change",
        json={"audience": {"kind": "table"}},
    )
    assert preview.status_code == 200
    assert [p["name"] for p in preview.json()["gains"]] == [
        "Ade",
        "Ines",
        "Marcus",
        "Tomás",
    ]
    assert preview.json()["loses"] == []

    widened = await api(
        "dana", "PATCH", f"/api/discussions/{tid}", json={"audience": {"kind": "table"}}
    )
    assert widened.status_code == 200
    assert widened.json()["audience"]["kind"] == "table"
    assert (await api("marcus", "GET", f"/api/discussions/{tid}")).status_code == 200

    narrow = {
        "kind": "chosen",
        "people": [{"user_id": str(w.id("tomas"))}, {"user_id": str(w.id("ines"))}],
    }
    preview = await api(
        "dana",
        "POST",
        f"/api/discussions/{tid}/audience-change",
        json={"audience": narrow},
    )
    assert [p["name"] for p in preview.json()["loses"]] == ["Ade", "Marcus", "Priya"]
    narrowed = await api(
        "dana", "PATCH", f"/api/discussions/{tid}", json={"audience": narrow}
    )
    assert narrowed.status_code == 200
    # Priya started it, and she can't see it any more. Nothing was deleted.
    assert (await api("priya", "GET", f"/api/discussions/{tid}")).status_code == 404
    assert (await _thread(api, "ines", tid))["posts"][0]["body"] == "Just us."


async def test_the_starter_may_widen_but_not_narrow(api):
    thread = await api.start("priya", kind="discussion", title="T", body="…")
    tid = thread["id"]
    party = await api(
        "priya",
        "PATCH",
        f"/api/discussions/{tid}",
        json={"audience": {"kind": "party"}},
    )
    assert party.status_code == 200
    back = await api(
        "priya", "PATCH", f"/api/discussions/{tid}", json={"audience": {"kind": "mine"}}
    )
    assert back.status_code == 403
    assert (
        await api(
            "marcus",
            "PATCH",
            f"/api/discussions/{tid}",
            json={"audience": {"kind": "table"}},
        )
    ).status_code == 403
    # Marcus can see it now, but it isn't his to retitle.
    assert (
        await api("marcus", "PATCH", f"/api/discussions/{tid}", json={"title": "Mine"})
    ).status_code == 403
    retitled = await api(
        "priya", "PATCH", f"/api/discussions/{tid}", json={"title": "Better title"}
    )
    assert retitled.json()["title"] == "Better title"


# ── Posts: edit, hide, delete ────────────────────────────────────────────────


async def test_own_edits_and_gm_edits_are_marked(api):
    """T9(a): the writer and a GM may edit; "Edited" or "Edited by …"."""
    thread = await api.start(
        "priya", kind="discussion", title="T", body="Frist.", audience={"kind": "table"}
    )
    post = await api.reply("tomas", thread["id"], "Bastian hnaded it over.")
    url = f"/api/discussion-posts/{post['id']}"

    own = await api("tomas", "PATCH", url, json={"body": "Bastian handed it over."})
    assert own.status_code == 200
    assert own.json()["body"] == "Bastian handed it over."
    assert own.json()["edited"]["by"] is None  # "Edited"

    by_gm = await api(
        "dana", "PATCH", url, json={"body": "Bastian handed it over, I think."}
    )
    assert by_gm.json()["edited"]["by"]["name"] == "Dana"  # "Edited by Dana"

    assert (await api("priya", "PATCH", url, json={"body": "No."})).status_code == 403
    await api("dana", "POST", f"/api/discussions/{thread['id']}/lock")
    assert (await api("tomas", "PATCH", url, json={"body": "Late."})).status_code == 409


async def test_a_hidden_post_keeps_its_body_from_everyone_but_the_gms(api):
    thread = await api.start(
        "priya", kind="discussion", title="T", body="…", audience={"kind": "table"}
    )
    post = await api.reply(
        "tomas", thread["id"], "Ossian was the only one with a dry pocket."
    )
    url = f"/api/discussion-posts/{post['id']}"
    assert (await api("tomas", "POST", f"{url}/hide")).status_code == 403
    hidden = await api("dana", "POST", f"{url}/hide")
    assert hidden.status_code == 200
    assert hidden.json()["hidden"]["by"]["name"] == "Dana"

    for who in ("priya", "tomas"):
        read = await _thread(api, who, thread["id"])
        shown = next(p for p in read["posts"] if p["id"] == post["id"])
        assert shown["body"] is None
        assert shown["hidden"]["by"]["name"] == "Dana"
        assert "dry pocket" not in str(read)
    gm = await _thread(api, "joss", thread["id"])
    assert next(p for p in gm["posts"] if p["id"] == post["id"])["body"].startswith(
        "Ossian"
    )
    # The writer can't edit a hidden post back into view.
    assert (await api("tomas", "PATCH", url, json={"body": "x"})).status_code == 403

    shown = await api("dana", "POST", f"{url}/unhide")
    assert shown.json()["hidden"] is None
    read = await _thread(api, "priya", thread["id"])
    assert "dry pocket" in str(read)


async def test_a_gm_deletes_a_post_but_never_the_first(api):
    thread = await api.start(
        "priya",
        kind="discussion",
        title="T",
        body="Opening.",
        audience={"kind": "table"},
    )
    post = await api.reply("tomas", thread["id"], "Regrettable.")
    assert (
        await api("tomas", "DELETE", f"/api/discussion-posts/{post['id']}")
    ).status_code == 403
    opening = thread["posts"][0]["id"]
    assert (
        await api("dana", "DELETE", f"/api/discussion-posts/{opening}")
    ).status_code == 409
    assert (
        await api("dana", "DELETE", f"/api/discussion-posts/{post['id']}")
    ).status_code == 204
    read = await _thread(api, "priya", thread["id"])
    assert [p["body"] for p in read["posts"]] == ["Opening."]


async def test_a_post_nobody_may_see_is_a_404(api):
    w = api.world
    thread = await api.start(
        "priya", kind="discussion", title="T", body="…", audience={"kind": "table"}
    )
    note = await api.reply(
        "dana",
        thread["id"],
        "Only Priya.",
        audience={"kind": "chosen", "people": [{"user_id": str(w.id("priya"))}]},
    )
    seen = await api(
        "marcus", "PATCH", f"/api/discussion-posts/{note['id']}", json={"body": "x"}
    )
    missing = await api(
        "marcus", "PATCH", f"/api/discussion-posts/{uuid.uuid4()}", json={"body": "x"}
    )
    assert seen.status_code == missing.status_code == 404
    assert seen.json() == missing.json()


# ── Deleting a thread, and following one ─────────────────────────────────────


async def test_a_gm_deletes_a_thread_with_an_undo(api):
    thread = await api.start(
        "priya", kind="discussion", title="Gone", body="…", audience={"kind": "table"}
    )
    tid = thread["id"]
    assert (await api("priya", "DELETE", f"/api/discussions/{tid}")).status_code == 403
    deleted = await api("dana", "DELETE", f"/api/discussions/{tid}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted_at"] is not None
    for who in ("priya", "dana"):
        assert (await api(who, "GET", f"/api/discussions/{tid}")).status_code == 404
        assert all(t["id"] != tid for t in (await _board(api, who))["threads"])
    assert (
        await api("priya", "POST", f"/api/discussions/{tid}/restore")
    ).status_code == 404
    restored = await api("dana", "POST", f"/api/discussions/{tid}/restore")
    assert restored.status_code == 200
    assert (await api("priya", "GET", f"/api/discussions/{tid}")).status_code == 200


async def test_following_is_explicit_or_implicit(api):
    thread = await api.start(
        "priya", kind="discussion", title="T", body="…", audience={"kind": "table"}
    )
    tid = thread["id"]
    url = f"/api/discussions/{tid}/follow"
    assert (await _thread(api, "marcus", tid))["following"] is False
    assert (await _thread(api, "dana", tid))["following"] is True  # a GM
    await api.reply("marcus", tid, "Me too.")
    assert (await _thread(api, "marcus", tid))["following"] is True  # replied

    response = await api("marcus", "PUT", url, json={"following": False})
    assert response.status_code == 200
    assert response.json() == {"following": False}
    assert (await _thread(api, "marcus", tid))["following"] is False
    await api("ade", "PUT", url, json={"following": True})
    assert (await _thread(api, "ade", tid))["following"] is True


# ── The database ─────────────────────────────────────────────────────────────


async def test_a_campaign_deleted_for_good_takes_its_threads(api, db):
    thread = await api.start(
        "priya", kind="question", title="Q", body="?", audience={"kind": "table"}
    )
    reply = await api.reply("dana", thread["id"], "A.")
    await api(
        "priya",
        "POST",
        f"/api/discussions/{thread['id']}/answer",
        json={"post_id": reply["id"]},
    )
    await db.execute(delete(Campaign).where(Campaign.id == api.world.campaign.id))
    await db.flush()
    assert (await db.scalar(select(DiscussionThread.id))) is None
    assert (await db.scalar(select(DiscussionPost.id))) is None
