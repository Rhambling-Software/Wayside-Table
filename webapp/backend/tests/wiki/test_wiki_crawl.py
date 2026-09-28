"""The wiki's leak crawl (lane 8 PR 1, #734; lane 7's crawl, extended).

Pages of every audience, with blocks of every kind in their text and facts
and timeline rows of several audiences, are made through the product's own
endpoints, each secret carrying a marker word. Then every read that touches
the wiki is walked as every kind of reader — both GMs, three players in the
party, one outside it, one with no character, and someone outside the
campaign — and everything they get back is searched for the markers and for
the ids of pages they may not know of.

The expectations are written out by hand (``SEES``), not computed by the
audience service, so the crawl can catch the service being wrong; and each
reader must find exactly what they may, or a crawl that sees nothing would
pass.

It grows with each lane 8 server PR (the survey's list: an unidentified
item's true name, a hidden objective, map markers, handouts).
"""

from __future__ import annotations

import json

from app.routers.bot import ask_lore_context
from app.services import vocabulary_service, wiki_text
from tests.discussions.world import GMS, PEOPLE

EVERYONE = set(PEOPLE) - {"kit"}
PARTY = {"priya", "marcus", "tomas"}  # Ines's Nix isn't active; Ade has none

#: marker → who may read it, besides the GMs (always) and never Kit.
SEES = {
    "public": EVERYONE,
    "gmblock": set(),
    "forossian": {"priya"},
    "party": PARTY,
    "fortomas": {"tomas"},
    "gmfact": set(),
    "wrenfact": {"marcus"},
    "ossianrow": {"priya"},
    "gmrow": set(),
    "gmpage": set(),  # title, text and a public row of a GM-only page
    "partypage": PARTY,
    "inespage": {"ines"},
    "oldgm": set(),  # a GM block in an old version
    # Lane 8 PR 2a: a footnote to a thread only the GMs can open, and
    # relationships with audiences of their own.
    "gmthread": set(),
    "gmrel": set(),
    "priyarel": {"priya"},
}


def _m(key: str) -> str:
    return f"ZQX{key}ZQX"


def _can(who: str, key: str) -> bool:
    return who != "kit" and (who in GMS or who in SEES[key])


async def _seed(api, world):
    w = world
    cid = w.campaign.id
    ossian = str(w.characters["Ossian Vale"].id)
    wren = str(w.characters["Wren Halloway"].id)

    async def create(title, body, audience=None, entry_type="document", **extra):
        payload = {"entry_type": entry_type, "title": title, "body": body, **extra}
        if audience:
            payload["audience"] = audience
        response = await api("dana", "POST", f"/api/campaigns/{cid}/lore", json=payload)
        assert response.status_code == 201, response.text
        return response.json()

    ledger = await create(
        "The Harbour Ledger",
        f"Kept by the harbour office. {_m('public')}\n\n"
        f":::gm\nSister Quill forged the last pages. {_m('gmblock')}\n:::\n\n"
        f":::for Ossian Vale\nOssian's mother signed page forty. {_m('forossian')}\n:::\n\n"
        f":::party\nThe party saw it burn in a dream. {_m('party')}\n:::\n\n"
        f":::for @Tomás\nTomás owes the harbour office. {_m('fortomas')}\n:::\n\n"
        "Bound in grey sealskin.",
        entry_type="artifact",
        sidebar_fields=[
            {"label": "Kept by", "value": "The harbour office"},
            {"label": "Forged by", "value": _m("gmfact"), "visibility": "gm"},
            {
                "label": "Owed to",
                "value": _m("wrenfact"),
                "audience": {"kind": "chosen", "people": [{"character_id": wren}]},
            },
        ],
        timeline_events=[
            {
                "title": f"Ossian reads it {_m('ossianrow')}",
                "session_id": str(w.played.id),
                "audience": {"kind": "chosen", "people": [{"character_id": ossian}]},
            },
            {
                "title": f"Quill takes it {_m('gmrow')}",
                "session_id": str(w.played.id),
                "visibility": "gm",
            },
            {"title": "It is bound", "session_id": str(w.played.id)},
        ],
    )
    gm_page = await create(
        f"Mercy Adlam {_m('gmpage')}",
        f"The Crown's informant. {_m('gmpage')}",
        audience={"kind": "gm"},
        entry_type="npc",
        timeline_events=[
            {"title": f"Mercy arrives {_m('gmpage')}", "session_id": str(w.played.id)}
        ],
    )
    party_page = await create(
        f"The bell rumour {_m('partypage')}",
        f"Heard at the Sallow Reach bell. {_m('partypage')}",
        audience={"kind": "party"},
        entry_type="settlement",
    )
    ines_page = await create(
        f"Nix's debt {_m('inespage')}",
        f"Only Ines's. {_m('inespage')}",
        audience={"kind": "chosen", "people": [{"user_id": str(w.id("ines"))}]},
    )
    # A version with a GM block the table never read, via the GM's own edit.
    response = await api(
        "dana",
        "PATCH",
        f"/api/campaigns/{cid}/lore/{ledger['id']}",
        json={"gm_notes": f"Superseded note {_m('oldgm')}"},
    )
    assert response.status_code == 200, response.text
    response = await api(
        "dana",
        "PATCH",
        f"/api/campaigns/{cid}/lore/{ledger['id']}",
        json={"gm_notes": None},
    )
    assert response.status_code == 200, response.text
    # A relationship to the GM-only page, and a thread about it.
    response = await api(
        "dana",
        "POST",
        f"/api/campaigns/{cid}/lore/relationships",
        json={
            "from_entry_id": ledger["id"],
            "to_entry_id": gm_page["id"],
            "relation_label": "names",
        },
    )
    assert response.status_code == 201, response.text
    thread = await api.start(
        "dana",
        kind="discussion",
        title="What the ledger says",
        body="Open to all.",
        audience={"kind": "table"},
        about={"kind": "wiki", "id": gm_page["id"]},
    )

    # ── Lane 8 PR 2a: links, footnotes and relationships ──
    gm_thread = await api.start(
        "dana",
        kind="discussion",
        title=f"Who pays Mercy {_m('gmthread')}",
        body="GMs only.",
        audience={"kind": "gm"},
    )
    # A GM-only page with a plain name, linked from the open text: a player
    # gets "plain", never its id.
    informant = await create(
        "The Informant", f"Nobody else knows. {_m('gmpage')}", audience={"kind": "gm"}
    )
    current = await api("dana", "GET", f"/api/campaigns/{cid}/lore/{ledger['id']}")
    response = await api(
        "dana",
        "PATCH",
        f"/api/campaigns/{cid}/lore/{ledger['id']}",
        json={
            "text": current.json()["entry"]["text"]
            + "\n\nAsk [[The Informant]].[^9]\n\n"
            + f"[^9]: thread:{gm_thread['id']}\n\n"
            + f":::gm\nSee [[{gm_page['title']}]].\n:::"
        },
    )
    assert response.status_code == 200, response.text
    # Pages narrower than the table that mention the ledger: "Mentioned in"
    # must not name them to anyone outside them.
    for key, page in (("party", party_page), ("ines", ines_page)):
        response = await api(
            "dana",
            "PATCH",
            f"/api/campaigns/{cid}/lore/{page['id']}",
            json={"text": page["text"] + "\n\nSee [[The Harbour Ledger]]."},
        )
        assert response.status_code == 200, response.text
    for label, audience in (
        (f"owes {_m('gmrel')}", {"kind": "gm"}),
        (
            f"was shown {_m('priyarel')}",
            {"kind": "chosen", "people": [{"user_id": str(w.id("priya"))}]},
        ),
    ):
        response = await api(
            "dana",
            "POST",
            f"/api/campaigns/{cid}/lore/relationships",
            json={
                "from_entry_id": ledger["id"],
                "to_entry_id": str(w.article.id),
                "relation_label": label,
                "audience": audience,
                "start_session_id": str(w.played.id),
            },
        )
        assert response.status_code == 201, response.text
    return {
        "ledger": ledger,
        "gm": gm_page,
        "party": party_page,
        "ines": ines_page,
        "thread": thread,
        "informant": informant,
    }


async def _walk(api, world, who: str, pages: dict) -> tuple[str, dict]:
    """Every wiki-touching read, as *who*: the concatenated responses, and
    the status of each page's own read."""
    cid = world.campaign.id
    urls = [
        f"/api/campaigns/{cid}/lore",
        f"/api/campaigns/{cid}/lore?search=ZQX",
        f"/api/campaigns/{cid}/lore?search=Quill",
        f"/api/campaigns/{cid}/lore/relationships",
        f"/api/campaigns/{cid}/lore/relationships?entry_id={pages['ledger']['id']}",
        f"/api/campaigns/{cid}/search?q=ZQX",
        f"/api/campaigns/{cid}/search?q=Mercy",
        f"/api/campaigns/{cid}/timeline",
        f"/api/campaigns/{cid}/discussions",
        f"/api/campaigns/{cid}/talk-counts",
        f"/api/discussions/{pages['thread']['id']}",
        "/api/me/notifications",
        "/api/me/attention",
        "/api/me/home",
        # Lane 8 PR 2a.
        f"/api/campaigns/{cid}/lore/by-name/The Informant",
        f"/api/campaigns/{cid}/lore/by-name/{pages['gm']['title']}",
        f"/api/campaigns/{cid}/lore/by-name/The Harbour Ledger",
        f"/api/campaigns/{cid}/lore/{pages['ledger']['id']}/sections/0",
        f"/api/campaigns/{cid}/wiki/settings",
        f"/api/campaigns/{cid}/wiki/templates",
    ]
    status = {}
    for key in ("ledger", "gm", "party", "ines", "informant"):
        entry_id = pages[key]["id"]
        urls.append(f"/api/campaigns/{cid}/lore/{entry_id}/versions")
        response = await api(who, "GET", f"/api/campaigns/{cid}/lore/{entry_id}")
        status[key] = response.status_code
        urls.append(f"/api/campaigns/{cid}/lore/{entry_id}")
    urls.append(f"/api/campaigns/{cid}/lore/{world.proposal.id}")
    seen = []
    for url in urls:
        response = await api(who, "GET", url)
        seen.append(response.text)
    return "\n".join(seen), status


async def test_nobody_reads_a_page_or_a_block_they_are_outside(api, world, db):
    pages = await _seed(api, world)
    hidden_ids = {
        "gm": (pages["gm"]["id"], "gmpage"),
        "party": (pages["party"]["id"], "partypage"),
        "ines": (pages["ines"]["id"], "inespage"),
        "informant": (pages["informant"]["id"], "gmpage"),
    }
    for who in PEOPLE:
        text, status = await _walk(api, world, who, pages)
        for key in SEES:
            present = _m(key) in text
            assert present == _can(who, key), (who, key, present)
        for key, (entry_id, marker) in hidden_ids.items():
            if not _can(who, marker):
                assert entry_id not in text, (who, key)
                # D167: "This page isn't shared with you", and nothing else.
                if who != "kit":
                    assert status[key] == 403, (who, key, status[key])
            else:
                assert status[key] == 200, (who, key, status[key])
        if who != "kit":
            assert status["ledger"] == 200
        # A proposal is a GM's only, even by its id.
        assert (world.proposal.title in text) == (who in GMS), who


async def test_the_not_shared_answer_says_nothing_about_the_page(api, world):
    pages = await _seed(api, world)
    response = await api(
        "ade",
        "GET",
        f"/api/campaigns/{world.campaign.id}/lore/{pages['gm']['id']}",
    )
    assert response.status_code == 403
    assert response.json() == {"detail": "This page isn't shared with you."}


async def test_what_the_ai_and_the_transcriber_are_given(api, world, db):
    """/ask's context, the transcriber's vocabulary and the summary's input
    carry only what everyone at the table reads."""
    pages = await _seed(api, world)
    cid = world.campaign.id
    context = json.dumps(await ask_lore_context(db, cid), default=str)
    assert _m("public") in context
    for key in SEES:
        if key != "public":
            assert _m(key) not in context, key

    terms = " ".join(
        c.term for c in await vocabulary_service._lore_candidates(db, cid, fetch=200)
    )
    assert "The Harbour Ledger" in terms
    assert "Mercy Adlam" not in terms and _m("partypage") not in terms

    from app.models.lore_entry import LoreEntry

    ledger = await db.get(LoreEntry, pages["ledger"]["id"])
    summary_input = wiki_text.table_view(ledger.body)
    assert _m("public") in summary_input
    assert "ZQXgm" not in summary_input and _m("party") not in summary_input
