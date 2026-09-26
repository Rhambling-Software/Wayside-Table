"""The leak crawl (#654 and #593's acceptance, lane 7 PR 1).

Threads and posts of **every** audience are made through the product's own
endpoints, each carrying marker words in its title and body. Then every read
endpoint is walked as every kind of reader — both GMs, a player in the party,
players outside it, a player named only through a character, and someone
outside the campaign — and every response is searched for markers and ids the
reader must not have.

The expectations are written out by hand (``SEES``), not computed by the
audience service, so the crawl can catch the service being wrong. It also
checks the positive side — each reader finds exactly what they may — or a
crawl that sees nothing would pass.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from app.models.lore_entry import LoreEntry, LoreType
from tests.discussions.world import GMS, PEOPLE

EVERYONE = set(PEOPLE) - {"kit"}
PLAYERS = EVERYONE - set(GMS)

#: Which readers may see each thread, besides the GMs (always) and never Kit.
SEES = {
    "table": PLAYERS,
    "party": {
        "priya",
        "marcus",
        "tomas",
    },  # Ines's character isn't active; Ade has none
    "mine": {"priya"},
    "chosen-player": {"tomas", "ines"},  # Tomás's thread, naming Ines
    "chosen-character": {"marcus"},  # Dana's, naming Wren Halloway (Marcus)
    "gm": set(),
    "deleted": None,  # nobody, GMs included, until restored
    "secret-quest": PLAYERS,  # a table rumour about a quest players can't see
    "trashed-article": PLAYERS,  # a table thread whose article went to the trash
}
#: Who starts each thread in ``_seed`` (nobody is told of their own).
STARTERS = {
    "table": "marcus",
    "party": "priya",
    "mine": "priya",
    "chosen-player": "tomas",
    "chosen-character": "dana",
    "gm": "joss",
    "deleted": "priya",
    "secret-quest": "dana",
    "trashed-article": "ade",
}
#: Posts with an audience of their own, inside the "table" thread.
NOTE_SEES = {
    "note-priya": {"priya"},  # chosen: Priya
    "note-gm": set(),  # GMs only
    "note-wren": {"marcus"},  # chosen by character
    "note-party": {"priya", "marcus", "tomas"},
}


def _can(who: str, allowed: set[str] | None) -> bool:
    if allowed is None or who == "kit":
        return False
    return who in GMS or who in allowed


def _mark(key: str, part: str) -> str:
    return f"ZQX{key.replace('-', '')}{part}ZQX"


async def _seed(api, db):
    w = api.world
    chapel = LoreEntry(
        campaign_id=w.campaign.id,
        entry_type=LoreType.settlement,
        title="The drowned chapel ZQXchapelZQX",
        body="Under Sallow Reach.",
    )
    db.add(chapel)
    await db.flush()

    def aud(kind, **people):
        wire = {"kind": kind}
        refs = [{"user_id": str(w.id(u))} for u in people.get("users", ())]
        refs += [
            {"character_id": str(w.characters[c].id)}
            for c in people.get("characters", ())
        ]
        if refs:
            wire["people"] = refs
        return wire

    specs = {
        "table": ("marcus", "question", aud("table"), None),
        "party": (
            "priya",
            "discussion",
            aud("party"),
            {"kind": "session", "id": str(w.played.id)},
        ),
        "mine": (
            "priya",
            "question",
            aud("mine"),
            {"kind": "wiki", "id": str(w.article.id)},
        ),
        "chosen-player": ("tomas", "discussion", aud("chosen", users=["ines"]), None),
        "chosen-character": (
            "dana",
            "question",
            aud("chosen", characters=["Wren Halloway"]),
            None,
        ),
        "gm": (
            "joss",
            "discussion",
            aud("gm"),
            {"kind": "session", "id": str(w.upcoming.id)},
        ),
        "deleted": ("priya", "discussion", aud("table"), None),
        "secret-quest": (
            "dana",
            "rumour",
            aud("table"),
            {"kind": "quest", "id": str(w.secret_quest.id)},
        ),
        "trashed-article": (
            "ade",
            "discussion",
            aud("table"),
            {"kind": "wiki", "id": str(chapel.id)},
        ),
    }
    threads = {}
    for key, (who, kind, audience, about) in specs.items():
        payload = {
            "kind": kind,
            "title": f"Thread {_mark(key, 'title')}",
            "body": f"Opening {_mark(key, 'body')}",
            "audience": audience,
        }
        if about:
            payload["about"] = about
        threads[key] = await api.start(who, **payload)
        # A GM replies, so every thread has a reply.
        reply = await api.reply(
            "dana", threads[key]["id"], f"Reply {_mark(key, 'reply')}"
        )
        threads[key]["posts"].append(reply)

    table = threads["table"]["id"]
    notes = {
        "note-priya": ("dana", aud("chosen", users=["priya"])),
        "note-gm": ("joss", aud("gm")),
        "note-wren": ("dana", aud("chosen", characters=["Wren Halloway"])),
        "note-party": ("dana", aud("party")),
    }
    posts = {}
    for key, (who, audience) in notes.items():
        posts[key] = await api.reply(
            who, table, f"Note {_mark(key, 'body')}", audience=audience
        )
    hidden = await api.reply("tomas", table, f"Hidden {_mark('hidden', 'body')}")
    response = await api("dana", "POST", f"/api/discussion-posts/{hidden['id']}/hide")
    assert response.status_code == 200
    posts["hidden"] = hidden

    # The mine question gets an answer; the rumour a verdict.
    reply = await api.reply("dana", threads["mine"]["id"], "An answer.")
    threads["mine"]["posts"].append(reply)
    await api(
        "priya",
        "POST",
        f"/api/discussions/{threads['mine']['id']}/answer",
        json={"post_id": reply["id"]},
    )
    await api(
        "dana",
        "POST",
        f"/api/discussions/{threads['secret-quest']['id']}/verdict",
        json={"verdict": "confirmed"},
    )

    assert (
        await api("dana", "DELETE", f"/api/discussions/{threads['deleted']['id']}")
    ).status_code == 200
    chapel.deleted_at = datetime.now(timezone.utc)
    await db.flush()
    return threads, posts, chapel


def _forbidden_for(who, threads, posts, chapel, w) -> list[str]:
    """Every string that must not appear in anything *who* reads."""
    bad: list[str] = []
    for key, thread in threads.items():
        if not _can(who, SEES[key]):
            bad += [
                _mark(key, "title"),
                _mark(key, "body"),
                _mark(key, "reply"),
                thread["id"],
            ]
            bad += [p["id"] for p in thread["posts"]]
    for key, allowed in NOTE_SEES.items():
        if not _can(who, allowed & SEES["table"]):
            bad += [_mark(key, "body"), posts[key]["id"]]
    if who not in GMS:
        bad.append(_mark("hidden", "body"))
        bad += [str(w.secret_quest.id), "The Survey Office"]
    # A trashed article is nobody's to be told about.
    bad += [str(chapel.id), "ZQXchapelZQX"]
    return bad


async def test_nothing_leaks_to_anyone(api, db):
    w = api.world
    threads, posts, chapel = await _seed(api, db)
    cid = w.campaign.id
    ids = {key: t["id"] for key, t in threads.items()}

    board_params = [
        {},
        {"kind": "question"},
        {"kind": "discussion"},
        {"kind": "rumour"},
        {"state": "open"},
        {"state": "answered"},
        {"state": "confirmed"},
        {"session_id": str(w.played.id)},
        {"session_id": str(w.upcoming.id)},
        {"lore_entry_id": str(w.article.id)},
        {"lore_entry_id": str(chapel.id)},
        {"plot_thread_id": str(w.quest.id)},
        {"plot_thread_id": str(w.secret_quest.id)},
    ]

    for who in PEOPLE:
        forbidden = _forbidden_for(who, threads, posts, chapel, w)
        seen_text: list[str] = []

        def read(response, *, expect=200):
            assert response.status_code == expect, (
                who,
                response.request.url,
                response.text,
            )
            seen_text.append(response.text)
            return response.json()

        # ── The board, every filter, and every page one row at a time ────
        if who == "kit":
            response = await api(who, "GET", f"/api/campaigns/{cid}/discussions")
            assert response.status_code == 403
            seen_text.append(response.text)
        else:
            board = read(await api(who, "GET", f"/api/campaigns/{cid}/discussions"))
            expected = {ids[k] for k in SEES if _can(who, SEES[k])}
            assert {t["id"] for t in board["threads"]} == expected, who
            for params in board_params:
                read(
                    await api(
                        who, "GET", f"/api/campaigns/{cid}/discussions", params=params
                    )
                )
            page = read(
                await api(
                    who, "GET", f"/api/campaigns/{cid}/discussions", params={"limit": 1}
                )
            )
            walked = [t["id"] for t in page["threads"]]
            while page["next_cursor"]:
                page = read(
                    await api(
                        who,
                        "GET",
                        f"/api/campaigns/{cid}/discussions",
                        params={"limit": 1, "cursor": page["next_cursor"]},
                    )
                )
                walked += [t["id"] for t in page["threads"]]
            assert set(walked) == expected and len(walked) == len(expected), who

            # ── The counts ───────────────────────────────────────────────
            for params in (
                {},
                {"session_id": str(w.played.id)},
                {"session_id": str(w.upcoming.id)},
                {"lore_entry_id": str(w.article.id)},
                {"lore_entry_id": str(chapel.id)},
            ):
                read(
                    await api(
                        who, "GET", f"/api/campaigns/{cid}/talk-counts", params=params
                    )
                )
            counts = read(
                await api(
                    who,
                    "GET",
                    f"/api/campaigns/{cid}/talk-counts",
                    params={"session_id": str(w.upcoming.id)},
                )
            )
            # Only the GMs' thread is about the upcoming session.
            assert counts["about"]["threads"] == (1 if who in GMS else 0), who

            # ── Search, the bell and Needs you ───────────────────────────
            read(
                await api(
                    who, "GET", f"/api/campaigns/{cid}/search-all", params={"q": "ZQX"}
                )
            )
            # The bell carries discussions now (PR 2): each row is rendered
            # at the reader's privilege, so its text is crawled like the rest.
            bell = read(
                await api(who, "GET", "/api/me/notifications", params={"limit": 50})
            )
            told = {
                i["href"].rsplit("/", 1)[-1]
                for i in bell["items"]
                if i["kind"] == "thread_started" and not i["unavailable"]
            }
            # Told of every thread they can see and didn't start, and no other.
            started = {
                ids[k]
                for k in SEES
                if _can(who, SEES[k]) and k != "deleted" and STARTERS[k] != who
            }
            assert told == started, who
            read(await api(who, "GET", "/api/me/attention"))
            read(await api(who, "GET", "/api/me/notifications/unread"))

        # ── Every thread, directly ───────────────────────────────────────
        for key, tid in ids.items():
            response = await api(who, "GET", f"/api/discussions/{tid}")
            if _can(who, SEES[key]):
                thread = read(response)
                visible_posts = {p["id"] for p in thread["posts"]}
                if key == "table":
                    for note, allowed in NOTE_SEES.items():
                        assert (posts[note]["id"] in visible_posts) == _can(
                            who, allowed
                        ), (who, note)
                    # The hidden post is there, as a placeholder, for everyone.
                    assert posts["hidden"]["id"] in visible_posts
            else:
                read(response, expect=404)
                assert response.json() == {"detail": "Thread not found"}

            # Previews, which say who is in an audience.
            for path in ("audience-check", "audience-change"):
                response = await api(
                    who,
                    "POST",
                    f"/api/discussions/{tid}/{path}",
                    json={"audience": {"kind": "gm"}},
                )
                seen_text.append(response.text)
                if not _can(who, SEES[key]):
                    assert response.status_code == 404, (who, key, path)

        # ── Writes on what the reader can't see are 404s, and change nothing
        if who not in GMS:
            for key, tid in ids.items():
                if _can(who, SEES[key]):
                    continue
                for method, url, body in (
                    ("POST", f"/api/discussions/{tid}/posts", {"body": "x"}),
                    ("PATCH", f"/api/discussions/{tid}", {"title": "x"}),
                    ("POST", f"/api/discussions/{tid}/answer", {"post_id": None}),
                    ("POST", f"/api/discussions/{tid}/verdict", {"verdict": None}),
                    ("POST", f"/api/discussions/{tid}/lock", None),
                    ("POST", f"/api/discussions/{tid}/unlock", None),
                    ("DELETE", f"/api/discussions/{tid}", None),
                    ("POST", f"/api/discussions/{tid}/restore", None),
                    ("PUT", f"/api/discussions/{tid}/follow", {"following": True}),
                ):
                    response = await api(who, method, url, json=body)
                    assert response.status_code == 404, (who, key, method, url)
                    seen_text.append(response.text)
            for key, allowed in NOTE_SEES.items():
                if _can(who, allowed):
                    continue
                pid = posts[key]["id"]
                for method, url, body in (
                    ("PATCH", f"/api/discussion-posts/{pid}", {"body": "x"}),
                    ("POST", f"/api/discussion-posts/{pid}/hide", None),
                    ("POST", f"/api/discussion-posts/{pid}/unhide", None),
                    ("DELETE", f"/api/discussion-posts/{pid}", None),
                ):
                    response = await api(who, method, url, json=body)
                    assert response.status_code == 404, (who, key, method)
                    seen_text.append(response.text)

        everything = "\n".join(seen_text)
        for needle in forbidden:
            assert needle not in everything, (who, needle)

    # The GMs, who see every thread, still read the restricted quest's name.
    gm_board = (await api("dana", "GET", f"/api/campaigns/{cid}/discussions")).json()
    assert "The Survey Office" in json.dumps(gm_board)
    # And nothing the crawl wrote changed anything.
    after = (await api("dana", "GET", f"/api/discussions/{ids['table']}")).json()
    assert after["title"] == threads["table"]["title"]
    assert after["locked"] is None
    assert len(after["posts"]) == 7  # opening, reply, four notes, the hidden post
    assert uuid.UUID(after["id"])
