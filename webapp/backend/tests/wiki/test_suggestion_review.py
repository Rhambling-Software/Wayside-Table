"""What a GM changes in a player's suggestion is what the page gets (#1713)."""

from tests.wiki.test_wiki_edit_api import _create, _lore, _mode, _read, _save

HOME = {"id": "f1", "label": "Home", "value": "The safe house on Tallow Lane"}


async def _suggest(api, world, **fields):
    """Priya's suggestion for Odile's page: ``(page id, the queued draft)``."""
    await _mode(api, world, "suggest")
    odile = await _create(api, world, "Odile Marsh", "A surveyor.")
    r = await _save(api, world, "priya", odile["id"], text="A surveyor.", **fields)
    assert r.status_code == 202, r.text
    return odile["id"], (await api("dana", "GET", _lore(world, "suggestions"))).json()[
        0
    ]


async def _review(api, world, page, draft, **changes):
    return await api(
        "dana", "PATCH", _lore(world, page, "drafts", draft["id"]), json=changes
    )


async def _approve(api, world, page, draft):
    r = await api("dana", "POST", _lore(world, page, "drafts", draft["id"], "approve"))
    assert r.status_code == 200, r.text


async def test_a_fact_made_gm_only_in_review_is_published_gm_only(api, world, db):
    page, draft = await _suggest(
        api,
        world,
        sidebar_fields=[HOME, {"id": "f2", "label": "Age", "value": "50"}],
        timeline_events=[{"id": "t1", "title": "Drowned", "details": "At the weir."}],
    )
    assert [e["title"] for e in draft["current_timeline_events"]] == ["Drowned"]
    r = await _review(
        api,
        world,
        page,
        draft,
        current_sidebar_fields=[
            {**HOME, "visibility": "gm"},
            {"label": "Trade", "value": "Maps", "visibility": "public"},
        ],
        current_timeline_events=[{"id": "t1", "visibility": "gm"}],
    )
    assert r.status_code == 200, r.text
    await _approve(api, world, page, draft)

    for player in ("marcus", "priya"):
        read = await _read(api, world, player, page)
        assert [f["label"] for f in read["sidebar_fields"]] == ["Trade"]
        assert read["timeline_events"] == []
    read = await _read(api, world, "dana", page)
    # The one left out is gone, and a timeline row keeps what isn't reviewed.
    assert [f["label"] for f in read["sidebar_fields"]] == ["Home", "Trade"]
    assert read["timeline_events"][0]["details"] == "At the weir."


async def test_the_players_own_choice_is_kept_and_can_be_put_back(api, world, db):
    mine = {
        "kind": "chosen",
        "people": [{"user_id": str(world.id("priya"))}],
    }
    page, draft = await _suggest(
        api, world, sidebar_fields=[{**HOME, "audience": mine}]
    )
    theirs = draft["current_sidebar_fields"][0]["audience"]
    r = await _review(
        api,
        world,
        page,
        draft,
        current_sidebar_fields=[{**HOME, "visibility": "public"}],
    )
    row = r.json()["current_sidebar_fields"][0]
    assert row["visibility"] == "public" and "audience" not in row
    r = await _review(
        api, world, page, draft, current_sidebar_fields=[{**HOME, "audience": theirs}]
    )
    assert r.status_code == 200, r.text
    await _approve(api, world, page, draft)

    assert (await _read(api, world, "marcus", page))["sidebar_fields"] == []
    [fact] = (await _read(api, world, "priya", page))["sidebar_fields"]
    assert fact["value"] == HOME["value"] and "suggested_audience" not in fact


async def test_a_change_that_cannot_be_kept_is_refused(api, world, db):
    page, draft = await _suggest(api, world, sidebar_fields=[HOME])
    for changes in (
        {"current_stats": {"values": {}}},
        {"current_sidebar_fields": [{**HOME, "id": "other", "visibility": "gm"}]},
        {"current_sidebar_fields": [{**HOME, "visibility": "everyone"}]},
        {"current_sidebar_fields": [{**HOME, "value": " ", "visibility": "gm"}]},
        {"current_sidebar_fields": [{**HOME, "audience": {"kind": "table"}}]},
        {"current_sidebar_fields": None},
        {"current_timeline_events": [{"title": "New", "visibility": "gm"}]},
    ):
        r = await _review(api, world, page, draft, **changes)
        assert r.status_code == 400, (changes, r.text)
    # Not part of the suggestion, and not said to be: nothing to refuse.
    r = await _review(api, world, page, draft, current_title="Odile")
    assert r.status_code == 200


async def test_a_fact_hidden_since_the_suggestion_stays_hidden(api, world, db):
    await _mode(api, world, "suggest")
    odile = await _create(api, world, "Odile Marsh", "A surveyor.")
    page = odile["id"]
    fact = {**HOME, "visibility": "public"}
    r = await _save(api, world, "dana", page, sidebar_fields=[fact])
    assert r.status_code == 200, r.text
    r = await _save(
        api, world, "priya", page, text="A tall surveyor.", sidebar_fields=[fact]
    )
    assert r.status_code == 202, r.text
    draft = (await api("dana", "GET", _lore(world, "suggestions"))).json()[0]
    r = await _save(
        api, world, "dana", page, sidebar_fields=[{**HOME, "visibility": "gm"}]
    )
    assert r.status_code == 200, r.text
    await _approve(api, world, page, draft)
    assert (await _read(api, world, "marcus", page))["sidebar_fields"] == []
    assert len((await _read(api, world, "dana", page))["sidebar_fields"]) == 1


async def _narrowed_after(api, world, suggested, **review):
    """Everyone's fact, suggested by Priya as *suggested*, then narrowed to
    Priya by the GM on the page, reviewed as *review* and accepted."""
    await _mode(api, world, "suggest")
    page = (await _create(api, world, "Odile Marsh", "A surveyor."))["id"]
    r = await _save(
        api, world, "dana", page, sidebar_fields=[{**HOME, "visibility": "public"}]
    )
    assert r.status_code == 200, r.text
    r = await _save(api, world, "priya", page, sidebar_fields=[suggested])
    assert r.status_code == 202, r.text
    draft = (await api("dana", "GET", _lore(world, "suggestions"))).json()[0]
    hers = {"kind": "chosen", "people": [{"user_id": str(world.id("priya"))}]}
    r = await _save(
        api, world, "dana", page, sidebar_fields=[{**HOME, "audience": hers}]
    )
    assert r.status_code == 200, r.text
    if review:
        r = await _review(
            api, world, page, draft, current_sidebar_fields=[{**suggested, **review}]
        )
        assert r.status_code == 200, r.text
    await _approve(api, world, page, draft)
    return page


async def test_a_fact_narrowed_since_the_suggestion_stays_narrowed(api, world, db):
    edited = {**HOME, "value": "The attic", "visibility": "public"}
    page = await _narrowed_after(api, world, edited)
    assert (await _read(api, world, "marcus", page))["sidebar_fields"] == []
    [fact] = (await _read(api, world, "priya", page))["sidebar_fields"]
    assert fact["value"] == "The attic" and "audience_chosen" not in fact


async def test_a_review_that_leaves_the_audience_alone_keeps_the_pages(api, world, db):
    edited = {**HOME, "visibility": "public"}
    page = await _narrowed_after(api, world, edited, value="The cellar")
    assert (await _read(api, world, "marcus", page))["sidebar_fields"] == []
    [fact] = (await _read(api, world, "priya", page))["sidebar_fields"]
    assert fact["value"] == "The cellar"


async def test_an_audience_the_gm_chose_in_review_wins(api, world, db):
    edited = {**HOME, "visibility": "public"}
    page = await _narrowed_after(api, world, edited, visibility="gm")
    assert (await _read(api, world, "priya", page))["sidebar_fields"] == []
    assert len((await _read(api, world, "dana", page))["sidebar_fields"]) == 1
