"""Links, references, names, relationships and one Save, through the API
(lane 8 PR 2a, #734; IS-033, IS-036, IS-037, IS-042, IS-048, IS-049, IS-085,
IS-130 to IS-134, IS-399; D72).

The same table as the discussions tests (:mod:`tests.discussions.world`):
Dana and Joss are the GMs, Priya plays Ossian Vale, Marcus plays Wren
Halloway, Ade has no character.
"""

from __future__ import annotations

from sqlalchemy import select

from app.models.lore_entry import LoreEntry, LoreEntryAlias, LoreLink


def _lore(world, *parts) -> str:
    base = f"/api/campaigns/{world.campaign.id}/lore"
    return "/".join([base, *[str(p) for p in parts]])


async def _create(api, world, title, body="", who="dana", **extra) -> dict:
    payload = {"entry_type": extra.pop("entry_type", "npc"), "title": title}
    payload["body"] = body
    payload.update(extra)
    response = await api(who, "POST", _lore(world), json=payload)
    assert response.status_code == 201, response.text
    return response.json()


async def _article(api, world, who, entry_id) -> dict:
    response = await api(who, "GET", _lore(world, entry_id))
    assert response.status_code == 200, response.text
    return response.json()


async def _patch(api, world, who, entry_id, expect=200, **payload):
    response = await api(who, "PATCH", _lore(world, entry_id), json=payload)
    assert response.status_code == expect, response.text
    return response.json()


# ── Mentioned in (IS-033) ────────────────────────────────────────────────────


async def test_mentioned_in_names_only_what_the_reader_can_read(api, world):
    odile = await _create(api, world, "Odile Marsh", "A surveyor.")
    await _create(
        api,
        world,
        "The Tidewatch Company",
        "Employs [[Odile Marsh]].",
        entry_type="organization",
    )
    await _create(
        api,
        world,
        "Kettlebridge",
        "A river town.\n\n:::gm\n[[Odile Marsh]] reports here.\n:::",
        entry_type="settlement",
    )
    await _create(
        api, world, "Mercy Adlam", "Pays [[odile marsh]].", audience={"kind": "gm"}
    )

    as_priya = await _article(api, world, "priya", odile["id"])
    assert [p["title"] for p in as_priya["mentioned_in"]] == ["The Tidewatch Company"]
    as_dana = await _article(api, world, "dana", odile["id"])
    assert [p["title"] for p in as_dana["mentioned_in"]] == [
        "Kettlebridge",
        "Mercy Adlam",
        "The Tidewatch Company",
    ]


async def test_what_each_link_means_to_the_reader(api, world):
    await _create(api, world, "Kettlebridge (town)", "", entry_type="settlement")
    boat = await _create(api, world, "Kettlebridge (boat)", "", entry_type="artifact")
    mercy = await _create(api, world, "Mercy Adlam", "", audience={"kind": "gm"})
    odile = await _create(api, world, "Odile Marsh", "")
    page = await _create(
        api,
        world,
        "The survey",
        "[[Kettlebridge]], [[Mercy Adlam|the widow]], [[Halvard Crane]] "
        "and [[odile marsh#Wants]].",
        entry_type="document",
    )

    def states(article):
        return {link["title"]: link for link in article["links"]}

    priya = states(await _article(api, world, "priya", page["id"]))
    assert priya["Kettlebridge"]["state"] == "name"
    assert {p["title"] for p in priya["Kettlebridge"]["pages"]} == {
        "Kettlebridge (town)",
        "Kettlebridge (boat)",
    }
    assert priya["Mercy Adlam"] == {
        "title": "Mercy Adlam",
        "state": "plain",
        "entry_id": None,
    }
    assert priya["Halvard Crane"]["state"] == "wanted"
    assert priya["odile marsh"]["state"] == "page"
    assert priya["odile marsh"]["entry_id"] == odile["id"]

    dana = states(await _article(api, world, "dana", page["id"]))
    assert dana["Mercy Adlam"]["state"] == "page"
    assert dana["Mercy Adlam"]["entry_id"] == mercy["id"]

    # The boat becomes the GMs': to Priya the bare name is simply the town.
    await _patch(api, world, "dana", boat["id"], audience={"kind": "gm"})
    priya = states(await _article(api, world, "priya", page["id"]))
    assert priya["Kettlebridge"]["state"] == "page"


async def test_a_page_written_later_answers_the_links_waiting_for_it(api, world, db):
    survey = await _create(api, world, "The survey", "Ask [[Halvard Crane]].")
    halvard = await _create(api, world, "Halvard Crane", "A ferryman.")
    article = await _article(api, world, "priya", halvard["id"])
    assert [p["id"] for p in article["mentioned_in"]] == [survey["id"]]

    # Trashed, the name is wanted again; put back, it isn't.
    response = await api("dana", "DELETE", _lore(world, halvard["id"]))
    assert response.status_code == 204
    links = (await _article(api, world, "dana", survey["id"]))["links"]
    assert links[0]["state"] == "wanted"
    # #1600: the stored link lets go too, and takes hold again on restore.
    stored = select(LoreLink.to_entry_id).where(LoreLink.to_key == "halvard crane")
    assert await db.scalar(stored) is None
    response = await api("dana", "POST", _lore(world, halvard["id"], "restore"))
    assert response.status_code == 200
    links = (await _article(api, world, "dana", survey["id"]))["links"]
    assert links[0]["entry_id"] == halvard["id"]
    article = await _article(api, world, "priya", halvard["id"])
    assert [p["id"] for p in article["mentioned_in"]] == [survey["id"]]


# ── Renaming (IS-036, IS-037) ────────────────────────────────────────────────


async def test_a_rename_keeps_the_old_name_and_can_change_the_links(api, world, db):
    odile = await _create(api, world, "Odile Marsh", "A surveyor.")
    company = await _create(
        api,
        world,
        "The Tidewatch Company",
        "Employs [[Odile Marsh]] ([[Odile Marsh|her]]).",
        entry_type="organization",
    )
    town = await _create(
        api,
        world,
        "Kettlebridge",
        ":::gm\n[[Odile Marsh#Wants]]\n:::",
        entry_type="settlement",
    )

    renamed = await _patch(
        api, world, "dana", odile["id"], title="Surveyor Odile", rewrite_links=True
    )
    assert renamed["title"] == "Surveyor Odile"
    assert renamed["links_rewritten"] == 2
    assert [a["alias"] for a in renamed["aliases"]] == ["Odile Marsh"]
    company_text = (await _article(api, world, "dana", company["id"]))["entry"]["text"]
    assert company_text == ("Employs [[Surveyor Odile]] ([[Surveyor Odile|her]]).")
    town_text = (await _article(api, world, "dana", town["id"]))["entry"]["text"]
    assert town_text == ":::gm\n[[Surveyor Odile#Wants]]\n:::"

    # Without the rewrite the old name still finds the page: it is another
    # name for it now.
    await _patch(api, world, "dana", odile["id"], title="Odile the Surveyor")
    note = await _create(api, world, "A note", "See [[Surveyor Odile]].")
    links = (await _article(api, world, "priya", note["id"]))["links"]
    assert links[0]["entry_id"] == odile["id"]
    aliases = (
        await db.execute(
            select(LoreEntryAlias.alias).where(
                LoreEntryAlias.lore_entry_id == odile["id"]
            )
        )
    ).scalars()
    assert set(aliases) == {"Odile Marsh", "Surveyor Odile"}


# ── Two pages, one name (D72, IS-399) ────────────────────────────────────────


async def test_two_pages_with_one_name_each_carry_their_kind(api, world, db):
    town = await _create(api, world, "Kettlebridge", "", entry_type="settlement")
    response = await api(
        "dana",
        "POST",
        _lore(world),
        json={"entry_type": "artifact", "title": "Kettlebridge", "body": ""},
    )
    assert response.status_code == 409
    clash = response.json()
    assert clash["detail"] == "Another page is already called Kettlebridge."
    assert clash["clash"]["id"] == town["id"]
    assert clash["clash"]["suggested_title"] == "Kettlebridge (thing)"
    assert clash["clash"]["suggested_other_title"] == "Kettlebridge (settlement)"

    boat = await _create(
        api,
        world,
        "Kettlebridge",
        "",
        entry_type="artifact",
        name_clash={
            "title": "Kettlebridge (boat)",
            "other_title": "Kettlebridge (town)",
        },
    )
    assert boat["title"] == "Kettlebridge (boat)"
    town_now = await _article(api, world, "dana", town["id"])
    assert town_now["entry"]["title"] == "Kettlebridge (town)"
    # The bare name is an alias of neither: it opens the disambiguation page.
    assert town_now["entry"]["aliases"] == []
    response = await api("priya", "GET", _lore(world, "by-name", "Kettlebridge"))
    assert response.status_code == 200
    assert {p["title"] for p in response.json()["pages"]} == {
        "Kettlebridge (town)",
        "Kettlebridge (boat)",
    }

    # A GM points the bare name at one page.
    response = await api(
        "dana",
        "PUT",
        _lore(world, "name-targets"),
        json={"name": "Kettlebridge", "entry_id": boat["id"]},
    )
    assert response.status_code == 200, response.text
    pages = (await api("priya", "GET", _lore(world, "by-name", "kettlebridge"))).json()
    assert [p["id"] for p in pages["pages"]] == [boat["id"]]
    listed = (await api("dana", "GET", _lore(world, "name-targets"))).json()
    assert listed == [{"name": "Kettlebridge", "entry_id": boat["id"]}]
    # Only a page the name could mean, and only a GM.
    odile = await _create(api, world, "Odile Marsh", "")
    response = await api(
        "dana",
        "PUT",
        _lore(world, "name-targets"),
        json={"name": "Kettlebridge", "entry_id": odile["id"]},
    )
    assert response.status_code == 422
    response = await api(
        "priya",
        "PUT",
        _lore(world, "name-targets"),
        json={"name": "Kettlebridge", "entry_id": None},
    )
    assert response.status_code == 403


async def test_a_rename_onto_a_taken_name_asks_first(api, world):
    await _create(api, world, "Odile Marsh", "")
    other = await _create(api, world, "Odile", "")
    response = await api(
        "dana", "PATCH", _lore(world, other["id"]), json={"title": "odile marsh"}
    )
    assert response.status_code == 409
    renamed = await _patch(
        api,
        world,
        "dana",
        other["id"],
        title="Odile Marsh",
        name_clash={"title": "Odile Marsh (the elder)"},
    )
    assert renamed["title"] == "Odile Marsh (the elder)"


async def test_a_name_only_the_gms_can_see_is_nobodys_business(api, world):
    await _create(api, world, "Mercy Adlam", "", audience={"kind": "gm"})
    response = await api("priya", "GET", _lore(world, "by-name", "Mercy Adlam"))
    assert response.status_code == 404
    assert response.json() == {"detail": "No page has that name."}
    # A player writing a page of that name is not told another exists.
    mine = await _create(api, world, "Mercy Adlam", "", who="priya")
    assert mine["title"] == "Mercy Adlam"
    pages = (await api("priya", "GET", _lore(world, "by-name", "Mercy Adlam"))).json()
    assert [p["id"] for p in pages["pages"]] == [mine["id"]]
    pages = (await api("dana", "GET", _lore(world, "by-name", "Mercy Adlam"))).json()
    assert len(pages["pages"]) == 2


async def test_a_player_qualifies_only_their_own_page(api, world):
    town = await _create(api, world, "Kettlebridge", "", entry_type="settlement")
    response = await api(
        "priya",
        "POST",
        _lore(world),
        json={"entry_type": "npc", "title": "Kettlebridge", "body": ""},
    )
    assert response.status_code == 409
    assert response.json()["clash"]["suggested_other_title"] is None
    mine = await _create(api, world, "Kettlebridge", "", who="priya", name_clash={})
    assert mine["title"] == "Kettlebridge (person)"
    assert (await _article(api, world, "dana", town["id"]))["entry"][
        "title"
    ] == "Kettlebridge"


# ── References (IS-042, IS-130 to IS-134) ────────────────────────────────────


async def test_footnotes_are_numbered_for_each_reader(api, world):
    open_thread = await api.start(
        "dana",
        kind="discussion",
        title="Who signed page forty",
        body="Open.",
        audience={"kind": "table"},
    )
    gm_thread = await api.start(
        "dana", kind="discussion", title="GM talk", body="x", audience={"kind": "gm"}
    )
    gm_post = await api.reply("dana", open_thread["id"], "Between us.", {"kind": "gm"})
    played = world.played.id
    page = await _create(
        api,
        world,
        "The Tidewatch Charter",
        "Signed.[^a][^b][^c][^d][^e]\n\n"
        "[^a]: https://example.org/charter\n"
        f"[^b]: thread:{gm_thread['id']}\n"
        f"[^c]: thread:{open_thread['id']}\n"
        f"[^d]: post:{gm_post['id']}\n"
        f"[^e]: session:{played}@1:00\n\n"
        ":::gm\n[^f]: Dana made this up.\n:::",
        entry_type="document",
    )
    priya = (await _article(api, world, "priya", page["id"]))["references"]
    assert [(r["number"], r["label"], r["kind"]) for r in priya] == [
        (1, "a", "url"),
        (2, "c", "thread"),
        (3, "e", "session"),
    ]
    assert priya[1]["title"] == "Who signed page forty"
    assert priya[2]["at_seconds"] == 60
    assert priya[2]["title"] == world.played.title
    dana = (await _article(api, world, "dana", page["id"]))["references"]
    assert [r["label"] for r in dana] == ["a", "b", "c", "d", "e", "f"]
    assert dana[3]["thread_id"] == open_thread["id"]
    assert dana[5] == {
        "label": "f",
        "kind": "note",
        "note": "Dana made this up.",
        "number": 6,
    }


# ── Relationships (IS-085) ───────────────────────────────────────────────────


async def test_a_relationship_has_an_audience_and_a_span(api, world):
    odile = await _create(api, world, "Odile Marsh", "")
    mercy = await _create(api, world, "Mercy Adlam", "")
    rels = f"/api/campaigns/{world.campaign.id}/lore/relationships"
    response = await api(
        "dana",
        "POST",
        rels,
        json={
            "from_entry_id": odile["id"],
            "to_entry_id": mercy["id"],
            "relation_label": "reports to",
            "audience": {"kind": "gm"},
            "start_session_id": str(world.played.id),
            "end_session_id": str(world.upcoming.id),
        },
    )
    assert response.status_code == 201, response.text
    secret = response.json()
    assert secret["audience"]["kind"] == "gm"
    assert secret["start_session_id"] == str(world.played.id)

    for who, sees in (("priya", False), ("ade", False), ("joss", True)):
        listed = (await api(who, "GET", rels)).json()
        assert (secret["id"] in {r["id"] for r in listed}) == sees, who
        article = await _article(api, world, who, odile["id"])
        assert bool(article["relationships"]) == sees, who

    # Sessions from another campaign are refused.
    response = await api(
        "dana",
        "PATCH",
        f"{rels}/{secret['id']}",
        json={"end_session_id": str(world.other_session.id)},
    )
    assert response.status_code == 422
    # Widened to the table, everyone reads it.
    response = await api(
        "dana", "PATCH", f"{rels}/{secret['id']}", json={"audience": {"kind": "table"}}
    )
    assert response.status_code == 200
    assert response.json()["audience"]["kind"] == "table"
    assert (await api("ade", "GET", rels)).json()[0]["id"] == secret["id"]
    # A player can't reach it to change it.
    response = await api(
        "priya", "PATCH", f"{rels}/{secret['id']}", json={"relation_label": "x"}
    )
    assert response.status_code == 403


async def test_a_players_relationship_includes_them(api, world):
    mine = await _create(api, world, "Ossian's sketchbook", "", who="priya")
    odile = await _create(api, world, "Odile Marsh", "")
    response = await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/relationships",
        json={
            "from_entry_id": mine["id"],
            "to_entry_id": odile["id"],
            "relation_label": "drawn in",
            "audience": {
                "kind": "chosen",
                "people": [{"user_id": str(world.id("marcus"))}],
            },
        },
    )
    assert response.status_code == 201, response.text
    people = {p["name"] for p in response.json()["audience"]["people"]}
    assert people == {"Priya", "Marcus"}
    response = await api(
        "priya",
        "POST",
        f"/api/campaigns/{world.campaign.id}/lore/relationships",
        json={
            "from_entry_id": mine["id"],
            "to_entry_id": odile["id"],
            "relation_label": "hidden",
            "audience": {"kind": "gm"},
        },
    )
    assert response.status_code == 422


# ── One Save (IS-049) and sections (IS-048) ──────────────────────────────────


async def test_a_save_from_an_older_version_is_a_conflict(api, world):
    page = await _create(api, world, "Odile Marsh", "A surveyor.")
    v1 = page["version_id"]
    joss = await _patch(
        api, world, "joss", page["id"], text="A surveyor, and tall.", base_version_id=v1
    )
    assert joss["version_id"] != v1

    response = await api(
        "dana",
        "PATCH",
        _lore(world, page["id"]),
        json={"text": "A surveyor, and short.", "base_version_id": v1},
    )
    assert response.status_code == 409
    body = response.json()
    assert body["detail"] == (
        "Joss saved this page while you were editing. Wayside Table didn't save over it."
    )
    assert body["current"]["text"] == "A surveyor, and tall."
    assert body["current"]["version_id"] == joss["version_id"]
    # Choosing: saved again from the version she has now seen.
    saved = await _patch(
        api,
        world,
        "dana",
        page["id"],
        text="A surveyor, tall, and short-tempered.",
        base_version_id=joss["version_id"],
    )
    assert saved["text"] == "A surveyor, tall, and short-tempered."
    # A GM's own second tab.
    response = await api(
        "dana",
        "PATCH",
        _lore(world, page["id"]),
        json={"text": "x", "base_version_id": joss["version_id"]},
    )
    assert response.status_code == 409
    assert response.json()["detail"].startswith("You saved this page somewhere else")


async def test_a_section_saves_alone_and_keeps_what_the_writer_cannot_see(api, world):
    text = (
        "Odile is a surveyor.\n\n## Appearance\n\nTall.\n\n## Wants\n\nThe ledger.\n\n"
        ":::gm\n## Secrets\n\nReports to Mercy.\n:::\n\n## Last\n\nEnd."
    )
    page = await _create(api, world, "Odile Marsh", text)
    settings = f"/api/campaigns/{world.campaign.id}/wiki/settings"
    await api("dana", "PATCH", settings, json={"edit_mode": "everyone"})

    article = await _article(api, world, "priya", page["id"])
    assert [s["title"] for s in article["entry"]["sections"]] == [
        "",
        "Appearance",
        "Wants",
        "Last",
    ]
    section = (
        await api("priya", "GET", _lore(world, page["id"], "sections", 2))
    ).json()
    assert section["text"] == "## Wants\n\nThe ledger.\n"
    await _patch(
        api,
        world,
        "priya",
        page["id"],
        section=2,
        text="## Wants\n\nThe ledger, and a map.\n",
        base_version_id=section["version_id"],
    )
    stored = (await _article(api, world, "dana", page["id"]))["entry"]["text"]
    assert stored == text.replace("The ledger.", "The ledger, and a map.")

    response = await api(
        "priya", "PATCH", _lore(world, page["id"]), json={"section": 9, "text": "x"}
    )
    assert response.status_code == 422
    response = await api("priya", "GET", _lore(world, page["id"], "sections", 9))
    assert response.status_code == 404


async def test_a_players_keep_mine_after_a_conflict_keeps_what_she_cannot_see(
    api, world
):
    """Lane 8 PR P3's editor: Priya's save 409s because Dana saved since and
    added a GM block; the 409's page is Priya's copy (no block), and her
    "Keep mine" sends her own copy again over that version. Dana's new block,
    and the old one, survive — the merge is against the page as it now is."""
    page = await _create(
        api,
        world,
        "Odile Marsh",
        "Odile surveys the coast.\n\n:::gm\nReports to Mercy.\n:::\n\nShe keeps a ledger.",
    )
    settings = f"/api/campaigns/{world.campaign.id}/wiki/settings"
    await api("dana", "PATCH", settings, json={"edit_mode": "everyone"})

    priya = (await _article(api, world, "priya", page["id"]))["entry"]
    assert "Mercy" not in priya["text"]

    dana = (await _article(api, world, "dana", page["id"]))["entry"]
    await _patch(
        api,
        world,
        "dana",
        page["id"],
        text=dana["text"] + "\n\n:::gm\nMercy pays her in amber.\n:::",
        base_version_id=dana["version_id"],
    )

    mine = priya["text"].replace("a ledger.", "a ledger, bound in sealskin.")
    response = await api(
        "priya",
        "PATCH",
        _lore(world, page["id"]),
        json={"text": mine, "base_version_id": priya["version_id"]},
    )
    assert response.status_code == 409
    current = response.json()["current"]
    assert "Mercy" not in current["text"]
    assert "amber" not in current["text"]

    saved = await _patch(
        api,
        world,
        "priya",
        page["id"],
        text=mine,
        base_version_id=current["version_id"],
    )
    assert saved["text"] == mine
    stored = (await _article(api, world, "dana", page["id"]))["entry"]["text"]
    assert ":::gm\nReports to Mercy.\n:::" in stored
    assert ":::gm\nMercy pays her in amber.\n:::" in stored
    assert "a ledger, bound in sealskin." in stored


async def test_the_editors_whole_save_keeps_a_players_hidden_facts(api, world):
    """What the editor sends for a player who changed one fact: her copy of
    the facts, the GM-only one absent from it. The server keeps it."""
    page = await _create(
        api,
        world,
        "Odile Marsh",
        "Odile surveys the coast.",
        sidebar_fields=[
            {"label": "Works for", "value": "The Tidewatch Company"},
            {"label": "Paid by", "value": "Mercy Adlam", "audience": {"kind": "gm"}},
        ],
    )
    settings = f"/api/campaigns/{world.campaign.id}/wiki/settings"
    await api("dana", "PATCH", settings, json={"edit_mode": "everyone"})
    priya = (await _article(api, world, "priya", page["id"]))["entry"]
    assert [f["label"] for f in priya["sidebar_fields"]] == ["Works for"]

    facts = [
        {**priya["sidebar_fields"][0], "value": "The Tidewatch Company, Lowmoor"},
    ]
    await _patch(
        api,
        world,
        "priya",
        page["id"],
        sidebar_fields=facts,
        base_version_id=priya["version_id"],
    )
    stored = (await _article(api, world, "dana", page["id"]))["entry"]
    assert {f["label"]: f["value"] for f in stored["sidebar_fields"]} == {
        "Works for": "The Tidewatch Company, Lowmoor",
        "Paid by": "Mercy Adlam",
    }


# ── A renamed character keeps their blocks (§3.1) ────────────────────────────


async def test_a_renamed_character_keeps_their_blocks(api, world, db):
    page = await _create(
        api,
        world,
        "The Tidewatch Charter",
        "Open.\n\n:::for Ossian Vale\nFor Ossian. [[Odile Marsh]]\n:::",
        entry_type="document",
    )
    ossian = world.characters["Ossian Vale"]
    response = await api(
        "priya",
        "PATCH",
        f"/api/campaigns/{world.campaign.id}/members/{world.id('priya')}"
        f"/characters/{ossian.id}",
        json={"name": "Ossian Marr"},
    )
    assert response.status_code == 200, response.text
    text = (await _article(api, world, "priya", page["id"]))["entry"]["text"]
    assert ":::for Ossian Marr" in text and "For Ossian." in text
    block = (
        await db.execute(
            select(LoreLink.block).where(LoreLink.from_entry_id == page["id"])
        )
    ).scalar_one()
    assert block == ":::for Ossian Marr"
    entry = await db.get(LoreEntry, page["id"])
    assert entry is not None


# ── Facts that link by page id (Fill it in, a picked page) ───────────────────


async def test_a_fact_that_points_at_a_page_links_and_is_mentioned_in(api, world):
    """Amberwake's Ruler fact points at Findan's page by id: the margin can
    draw it as a link, and Findan's page says Amberwake mentions it. A fact
    or a page the reader can't see does neither."""
    findan = await _create(api, world, "Findan Dagrasson", "")
    guild = await _create(
        api, world, "The Wheelwrights' Guild", "", entry_type="organization"
    )
    secret = await _create(api, world, "Mercy Adlam", "", audience={"kind": "gm"})
    town = await _create(
        api,
        world,
        "Amberwake",
        "A harbour city.",
        entry_type="settlement",
        sidebar_fields=[
            {
                "label": "Ruler",
                "value": "Findan Dagrasson",
                "related_entry_id": findan["id"],
                "visibility": "public",
            },
            {
                "label": "Allegiance",
                "value": "The Wheelwrights' Guild",
                "related_entry_id": guild["id"],
                "visibility": "gm",
            },
            {
                "label": "Spymaster",
                "value": "Mercy Adlam",
                "related_entry_id": secret["id"],
                "visibility": "public",
            },
        ],
    )

    def page_links(article):
        return {
            link["entry_id"] for link in article["links"] if link["state"] == "page"
        }

    as_priya = await _article(api, world, "priya", town["id"])
    assert findan["id"] in page_links(as_priya)
    assert guild["id"] not in page_links(as_priya)  # a GM-only fact
    assert secret["id"] not in page_links(as_priya)  # a page she can't see
    as_dana = await _article(api, world, "dana", town["id"])
    assert {findan["id"], guild["id"], secret["id"]} <= page_links(as_dana)

    findan_as_priya = await _article(api, world, "priya", findan["id"])
    assert [p["title"] for p in findan_as_priya["mentioned_in"]] == ["Amberwake"]
    guild_as_priya = await _article(api, world, "priya", guild["id"])
    assert guild_as_priya["mentioned_in"] == []
    guild_as_dana = await _article(api, world, "dana", guild["id"])
    assert [p["title"] for p in guild_as_dana["mentioned_in"]] == ["Amberwake"]
