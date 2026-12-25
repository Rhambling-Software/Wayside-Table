"""Fill it in's routes (#1328): roll, company and save, through the API.

*The Amberwake Accord* (:mod:`tests.discussions.world`): Dana and Joss are GMs,
Priya and the others players, Kit is not a member.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import func, select

from app.fill import data as D
from app.models.lore_entry import LoreEntry, LoreType
from app.services import lore_service, wiki_edit

ENQUEUE = "app.services.lore_service.enqueue_lore_entry_summary"


def _url(world, *parts) -> str:
    return "/".join(
        [f"/api/campaigns/{world.campaign.id}/wiki", *[str(p) for p in parts]]
    )


async def _mode(api, world, mode: str) -> None:
    response = await api(
        "dana", "PATCH", _url(world, "settings"), json={"edit_mode": mode}
    )
    assert response.status_code == 200, response.text


async def _roll(api, world, who="dana", expect=200, **payload):
    payload.setdefault("entry_type", "npc")
    response = await api(who, "POST", _url(world, "fill", "roll"), json=payload)
    assert response.status_code == expect, response.text
    return response.json()


async def _company(api, world, who="dana", expect=200, **payload):
    response = await api(who, "POST", _url(world, "fill", "company"), json=payload)
    assert response.status_code == expect, response.text
    return response.json()


async def _save(api, world, payload, who="dana", expect=201):
    response = await api(who, "POST", _url(world, "fill", "save"), json=payload)
    assert response.status_code == expect, response.text
    return response.json()


async def _count(db, world) -> int:
    return await db.scalar(
        select(func.count())
        .select_from(LoreEntry)
        .where(LoreEntry.campaign_id == world.campaign.id)
    )


async def _page(db, world, title, entry_type=LoreType.settlement, **kw) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=entry_type,
        title=title,
        body="",
        **kw,
    )
    db.add(entry)
    await db.flush()
    return entry


def _page_in(title, key=None, entry_type="npc", body="", facts=None, **extra):
    return {
        "key": key,
        "entry_type": entry_type,
        "title": title,
        "body": body,
        "facts": facts or [],
        **extra,
    }


# ── Roll ─────────────────────────────────────────────────────────────────────


async def test_a_gm_rolls_one_value_fact(api, world, db):
    before = await _count(db, world)
    got = await _roll(api, world, fact="Status")
    assert got["facts"] == [
        {"label": "Status", "value": got["facts"][0]["value"], "kind": "value"}
    ]
    assert got["facts"][0]["value"] in {"Alive", "Dead", "Missing", "Unknown"}
    assert await _count(db, world) == before  # stateless


async def test_a_fact_label_is_matched_without_case(api, world):
    got = await _roll(api, world, fact="status")
    assert got["facts"][0]["label"] == "Status"


async def test_roll_the_rest_skips_known_and_filled_facts(api, world):
    got = await _roll(
        api,
        world,
        entry_type="settlement",
        filled={"Size": "City", "Known for": "Salt"},
    )
    labels = [f["label"] for f in got["facts"]]
    assert "Size" not in labels and "Known for" not in labels
    assert "Population" in labels
    pop = next(f for f in got["facts"] if f["label"] == "Population")
    assert pop["value"] in D.FACT_VALUES["settlement"]["Population"]["by"]["City"]
    # A greyed (known) fact the editor names is never rolled over.
    got = await _roll(api, world, entry_type="settlement", known=["Population"])
    assert "Population" not in [f["label"] for f in got["facts"]]


async def test_a_link_fact_is_a_new_page_and_offers_pages_the_reader_can_see(
    api, world, db
):
    table = await _page(db, world, "Kettlebridge", audience_kind="table")
    secret = await _page(db, world, "The Hollow", audience_kind="gm")
    await _page(db, world, "Not a place", LoreType.npc, audience_kind="table")
    await _page(
        db, world, "Gone", deleted_at=datetime.now(timezone.utc), audience_kind="table"
    )
    got = await _roll(api, world, who="priya", fact="Home")
    fact = got["facts"][0]
    assert fact["kind"] == "page"
    assert fact["new"]["entry_type"] == "settlement"
    assert fact["new"]["key"] == "n1" and fact["new"]["title"]
    assert {o["title"] for o in fact["existing"]} == {"Kettlebridge"}
    assert fact["existing"][0]["id"] == str(table.id)
    # A GM is offered the page she can't.
    gm = await _roll(api, world, who="dana", fact="Home")
    assert {o["id"] for o in gm["facts"][0]["existing"]} == {
        str(table.id),
        str(secret.id),
    }


async def test_at_most_eight_pages_are_offered(api, world, db):
    for i in range(12):
        await _page(db, world, f"Place {i}", audience_kind="table")
    got = await _roll(api, world, fact="Home")
    assert len(got["facts"][0]["existing"]) == 8


async def test_a_roll_never_names_a_page_that_is_already_called_that(api, world, db):
    """The GM's draw leaves out every page's name, so Save doesn't clash."""
    from app.fill import engine

    seen: list[str] = []
    orig = engine.make_draw

    def spy(rng, exclude=()):
        seen.extend(exclude)
        return orig(rng, exclude)

    await _page(db, world, "Ickhurst")
    with patch("app.services.fill_service.engine.make_draw", spy):
        await _roll(api, world, fact="Home", context={"title": "Brenna Hask"})
    assert "ickhurst" in seen and "Brenna Hask" in seen


@pytest.mark.parametrize(
    "payload",
    [
        {"entry_type": "nonsense"},
        {"entry_type": "npc", "fact": "Nonsense"},
        {"entry_type": "player_character", "fact": "Role"},  # free text
        {"entry_type": "quest", "fact": "Status"},
    ],
)
async def test_a_fact_that_cannot_be_rolled_is_a_422(api, world, payload):
    response = await api("dana", "POST", _url(world, "fill", "roll"), json=payload)
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)


async def test_the_roll_follows_the_campaigns_system(api, world, db, game_systems):
    world.campaign.game_system_id = game_systems["pf2e"].id
    await db.flush()
    seen = set()
    for _ in range(30):
        got = await _roll(api, world, entry_type="geography", fact="Climate")
        seen.add(got["facts"][0]["value"])
    # pf2e's list, not dnd5e's ("Arctic" is only in that one).
    assert seen <= set(D.FACT_VALUES["geography"]["Climate"]["pf2e"])


async def test_rolling_is_limited_to_60_a_minute(api, world):
    for _ in range(60):
        await _roll(api, world, fact="Status")
    await _roll(api, world, fact="Status", expect=429)


# ── Who may roll ─────────────────────────────────────────────────────────────


async def test_players_roll_where_they_may_make_pages(api, world):
    await _mode(api, world, wiki_edit.OWN_PAGES)
    await _roll(api, world, who="priya", fact="Status")
    await _mode(api, world, wiki_edit.SUGGEST_MODE)
    await _roll(api, world, who="priya", fact="Status")
    await _company(api, world, who="priya")


async def test_a_player_where_the_gms_write_is_refused(api, world):
    await _mode(api, world, wiki_edit.GM_ONLY)
    response = await api(
        "priya",
        "POST",
        _url(world, "fill", "roll"),
        json={"entry_type": "npc", "fact": "Status"},
    )
    assert response.status_code == 403
    assert response.json()["detail"] == wiki_edit.refusal(wiki_edit.GM_ONLY)
    await _company(api, world, who="priya", expect=403)
    await _save(api, world, {"page": _page_in("X")}, who="priya", expect=403)
    # A GM always may.
    await _roll(api, world, who="dana", fact="Status")


async def test_a_stranger_is_refused_on_every_route(api, world):
    for route, body in (
        ("roll", {"entry_type": "npc", "fact": "Status"}),
        ("company", {}),
        ("save", {"page": _page_in("X")}),
    ):
        response = await api("kit", "POST", _url(world, "fill", route), json=body)
        assert response.status_code in (403, 404), route


# ── The company ──────────────────────────────────────────────────────────────


async def test_the_company_is_a_business_and_its_people(api, world):
    got = await _company(api, world, size="medium", trade="smithy")
    assert got["size"] == "medium" and got["trade"] == "smithy"
    assert got["title"] and got["does"]
    for line in got["does"]:
        assert line in got["body"]
    keys = [p["key"] for p in got["pages"]]
    assert keys == [f"p{i}" for i in range(1, len(keys) + 1)]
    assert got["pages"][0]["entry_type"] == "npc"
    assert got["pages"][-1]["entry_type"] == "settlement"
    owner = got["pages"][0]
    assert ":::gm" in owner["body"]  # the secret
    assert {"label": "Want", "visibility": "gm"}.items() <= next(
        f for f in owner["facts"] if f["label"] == "Want"
    ).items()
    assert {f["label"] for f in got["facts"]} >= {
        "Trade",
        "Owner",
        "Staff",
        "Location",
        "Prices",
        "Hours",
    }


async def test_surprise_me_is_null_for_everything(api, world):
    got = await _company(api, world, size=None, trade=None, location_id=None)
    assert got["trade"] in D.TRADES_BY_ID and got["size"] in D.SIZES


async def test_a_players_company_has_nothing_a_player_may_not_save(api, world):
    got = await _company(api, world, who="priya", trade="inn")
    for p in [got, *got["pages"]]:
        assert ":::gm" not in p["body"]
        assert all(f.get("visibility", "public") == "public" for f in p["facts"])


async def test_the_magic_trade_is_offered_only_where_the_system_sells_magic(
    api, world, db, game_systems
):
    # The Amberwake Accord has no game system: generic.
    got = await _company(api, world, trade="magic", expect=422)
    assert "game system" in got["detail"]
    world.campaign.game_system_id = game_systems["dnd5e"].id
    await db.flush()
    got = await _company(api, world, trade="magic", size="small")
    assert got["trade"] == "magic"


async def test_a_company_can_be_at_a_settlement_the_reader_has(api, world, db):
    place = await _page(db, world, "Kettlebridge", audience_kind="table")
    got = await _company(api, world, trade="smithy", location_id=str(place.id))
    assert all(p["entry_type"] == "npc" for p in got["pages"])
    loc = next(f for f in got["facts"] if f["label"] == "Location")
    assert loc["related_entry_id"] == str(place.id) and loc["value"] == "Kettlebridge"


async def test_a_company_cannot_be_put_in_a_place_the_reader_cannot_see(api, world, db):
    secret = await _page(db, world, "The Hollow", audience_kind="gm")
    npc = await _page(
        db, world, "Not a settlement", LoreType.npc, audience_kind="table"
    )
    deleted = await _page(
        db, world, "Gone", deleted_at=datetime.now(timezone.utc), audience_kind="table"
    )
    for page in (secret, npc, deleted):
        await _company(api, world, who="priya", location_id=str(page.id), expect=422)
    await _company(api, world, who="priya", location_id=str(uuid.uuid4()), expect=422)


@pytest.mark.parametrize(
    "payload",
    [
        {"trade": "no-such-trade"},
        {"size": "huge"},
        {"trade": "mercenary", "size": "small"},
    ],
)
async def test_a_company_that_cannot_be_rolled_is_a_422(api, world, payload):
    response = await api("dana", "POST", _url(world, "fill", "company"), json=payload)
    assert response.status_code == 422


# ── Save ─────────────────────────────────────────────────────────────────────


def _bundle(got: dict) -> dict:
    """What the editor sends back for a company: the draft as it came."""
    return {
        "page": {
            "id": None,
            "entry_type": "business",
            "title": got["title"],
            "body": got["body"],
            "facts": got["facts"],
        },
        "pages": [
            {
                k: p[k]
                for k in ("key", "entry_type", "title", "body", "facts", "pronouns")
                if k in p
            }
            for p in got["pages"]
        ],
    }


async def test_a_gm_saves_a_company_in_one_go(api, world, db):
    got = await _company(api, world, size="medium", trade="smithy")
    before = await _count(db, world)
    with patch(ENQUEUE, new=AsyncMock()) as queued:
        saved = await _save(api, world, _bundle(got))
    assert await _count(db, world) == before + 1 + len(got["pages"])
    assert saved["page"]["title"] == got["title"]
    made = {m["key"]: m for m in saved["made"]}
    assert set(made) == {p["key"] for p in got["pages"]}
    # The keys were resolved to the new ids, and the facts link by them.
    owner_fact = next(
        f for f in saved["page"]["sidebar_fields"] if f["label"] == "Owner"
    )
    assert owner_fact["related_entry_id"] == made["p1"]["id"]
    assert owner_fact["value"] == made["p1"]["title"]
    staff = [f for f in saved["page"]["sidebar_fields"] if f["label"] == "Staff"]
    assert {f["related_entry_id"] for f in staff} == {
        made[k]["id"]
        for k in made
        if k not in ("p1",) and not k == got["pages"][-1]["key"]
    }
    loc = next(f for f in saved["page"]["sidebar_fields"] if f["label"] == "Location")
    assert loc["related_entry_id"] == made[got["pages"][-1]["key"]]["id"]
    # Stored: the owner's page holds the secret in a GM block; want and fear
    # are GM-only facts.
    owner = await db.get(LoreEntry, uuid.UUID(made["p1"]["id"]))
    assert ":::gm" in owner.body and owner.campaign_id == world.campaign.id
    assert owner.created_by == world.id("dana") and not owner.proposed_by_bot
    vis = {f["label"]: f["visibility"] for f in owner.sidebar_fields}
    assert vis["Want"] == vis["Fear"] == "gm" and vis["Role"] == "public"
    # Everyone at the table can see them (D166).
    assert owner.audience_kind == "table"
    # One summary, for the page with text; the NPCs' pages hold only GM blocks
    # or nothing.
    titles = {e.args[0].title for e in queued.await_args_list}
    assert got["title"] in titles
    assert all(e.args[0].body.strip() for e in queued.await_args_list)


async def test_a_summary_is_queued_only_for_pages_with_text(api, world):
    payload = {
        "page": _page_in("Hask's Forge", entry_type="business", body="A forge."),
        "pages": [
            _page_in("Hask Pennick", key="p1", body=""),
            _page_in("Brenna Hask", key="p2", body="   \n"),
            _page_in("Odd Fellow", key="p3", body="Writes letters."),
        ],
    }
    with patch(ENQUEUE, new=AsyncMock()) as queued:
        await _save(api, world, payload)
    assert sorted(e.args[0].title for e in queued.await_args_list) == [
        "Hask's Forge",
        "Odd Fellow",
    ]


async def test_a_fact_can_link_a_page_the_campaign_has(api, world, db):
    place = await _page(db, world, "Kettlebridge", audience_kind="table")
    saved = await _save(
        api,
        world,
        {
            "page": _page_in(
                "Hask's Forge",
                entry_type="business",
                facts=[
                    {"label": "Location", "related_entry_id": str(place.id)},
                    {"label": "Trade", "value": "Smithy"},
                ],
            ),
        },
    )
    loc = next(f for f in saved["page"]["sidebar_fields"] if f["label"] == "Location")
    assert loc["related_entry_id"] == str(place.id)
    assert loc["value"] == "Kettlebridge"  # filled from the page


async def test_a_fact_cannot_link_a_page_the_reader_cannot_see(api, world, db):
    secret = await _page(db, world, "The Hollow", audience_kind="gm")
    other = LoreEntry(
        campaign_id=world.other_campaign.id,
        entry_type=LoreType.settlement,
        title="Elsewhere",
        body="",
        audience_kind="table",
    )
    db.add(other)
    await db.flush()
    gone = await _page(
        db, world, "Gone", deleted_at=datetime.now(timezone.utc), audience_kind="table"
    )
    before = await _count(db, world)
    for target in (secret.id, other.id, gone.id, uuid.uuid4()):
        await _save(
            api,
            world,
            {
                "page": _page_in(
                    "Priya's Forge",
                    entry_type="business",
                    facts=[{"label": "Location", "related_entry_id": str(target)}],
                )
            },
            who="priya",
            expect=422,
        )
    # A GM can see the hollow, but not another campaign's page, or the trash.
    await _save(
        api,
        world,
        {
            "page": _page_in(
                "Dana's Forge",
                entry_type="business",
                facts=[{"label": "Location", "related_entry_id": str(secret.id)}],
            )
        },
    )
    for target in (other.id, gone.id):
        await _save(
            api,
            world,
            {
                "page": _page_in(
                    "Joss's Forge",
                    entry_type="business",
                    facts=[{"label": "Location", "related_entry_id": str(target)}],
                )
            },
            expect=422,
        )
    assert await _count(db, world) == before + 1


async def test_a_name_clash_is_a_409_naming_the_keys_and_nothing_is_written(
    api, world, db
):
    taken = await _page(db, world, "Hask Pennick", LoreType.npc, audience_kind="table")
    before = await _count(db, world)
    response = await api(
        "dana",
        "POST",
        _url(world, "fill", "save"),
        json={
            "page": _page_in("Hask's Forge", entry_type="business"),
            "pages": [
                _page_in("Brenna Hask", key="p1"),
                _page_in("hask  pennick", key="p2"),  # the same name, however written
            ],
        },
    )
    assert response.status_code == 409
    body = response.json()
    assert body["clashes"] == [
        {"key": "p2", "title": "hask  pennick", "existing_id": str(taken.id)}
    ]
    assert "detail" in body
    assert await _count(db, world) == before
    await db.refresh(taken)
    assert taken.title == "Hask Pennick"  # nothing is renamed


async def test_every_clash_is_reported_not_only_the_first(api, world, db):
    a = await _page(db, world, "Ann", LoreType.npc, audience_kind="table")
    b = await _page(db, world, "Bea", LoreType.npc, audience_kind="table")
    response = await api(
        "dana",
        "POST",
        _url(world, "fill", "save"),
        json={
            "page": _page_in("Ann", entry_type="business"),
            "pages": [_page_in("Bea", key="p1"), _page_in("Cat", key="p2")],
        },
    )
    assert response.status_code == 409
    assert {(c["key"], c["existing_id"]) for c in response.json()["clashes"]} == {
        ("page", str(a.id)),
        ("p1", str(b.id)),
    }


async def test_two_new_pages_with_one_name_clash_with_each_other(api, world, db):
    before = await _count(db, world)
    response = await api(
        "dana",
        "POST",
        _url(world, "fill", "save"),
        json={
            "page": _page_in("Forge", entry_type="business"),
            "pages": [_page_in("Twin", key="p1"), _page_in("TWIN", key="p2")],
        },
    )
    assert response.status_code == 409
    assert response.json()["clashes"] == [
        {"key": "p2", "title": "TWIN", "existing_id": None}
    ]
    assert await _count(db, world) == before


async def test_a_page_the_reader_cannot_see_is_not_a_clash(api, world, db):
    await _page(db, world, "Hidden Name", LoreType.npc, audience_kind="gm")
    await _save(api, world, {"page": _page_in("Hidden Name")}, who="priya")


async def test_the_caps(api, world, db):
    before = await _count(db, world)
    # 12 new pages is the most; the editor's own new page counts.
    twelve = [_page_in(f"Person {i}", key=f"p{i}") for i in range(12)]
    await _save(
        api,
        world,
        {"page": _page_in("Forge", entry_type="business"), "pages": twelve},
        expect=422,
    )
    await _save(
        api,
        world,
        {
            "page": _page_in("Forge", entry_type="business"),
            "pages": twelve + [_page_in("One more", key="p99")],
        },
        expect=422,
    )
    facts = [{"label": f"Fact {i}", "value": "x"} for i in range(41)]
    await _save(
        api,
        world,
        {"page": _page_in("Forge", entry_type="business", facts=facts)},
        expect=422,
    )
    await _save(api, world, {"page": _page_in("T" * 201)}, expect=422)
    await _save(
        api,
        world,
        {"page": _page_in("Forge", facts=[{"label": "x", "value": "v" * 301}])},
        expect=422,
    )
    assert await _count(db, world) == before
    # At the caps.
    ok = [_page_in(f"Person {i}", key=f"p{i}") for i in range(11)]
    await _save(
        api,
        world,
        {
            "page": _page_in("Forge", entry_type="business", facts=facts[:40]),
            "pages": ok,
        },
    )
    assert await _count(db, world) == before + 12


@pytest.mark.parametrize(
    "bad",
    [
        "duplicate",
        "unknown",
        "self",
        "both",
        "no-key",
        "blank-title",
        "blank-value",
        "bad-type",
        "bad-visibility",
    ],
)
async def test_a_bundle_that_does_not_hold_together_writes_nothing(api, world, db, bad):
    before = await _count(db, world)
    page = _page_in(
        "Forge", entry_type="business", facts=[{"label": "Owner", "page_key": "p1"}]
    )
    pages = [_page_in("Hask", key="p1"), _page_in("Brenna", key="p2")]
    if bad == "duplicate":
        pages[1]["key"] = "p1"
    elif bad == "unknown":
        page["facts"] = [{"label": "Owner", "page_key": "p9"}]
    elif bad == "self":
        pages[0]["facts"] = [{"label": "Boss", "page_key": "p1"}]
    elif bad == "both":
        page["facts"] = [
            {"label": "Owner", "page_key": "p1", "related_entry_id": str(uuid.uuid4())}
        ]
    elif bad == "no-key":
        pages[1]["key"] = None
    elif bad == "blank-title":
        pages[1]["title"] = "   "
    elif bad == "blank-value":
        page["facts"] = [{"label": "Hours", "value": "  "}]
    elif bad == "bad-type":
        pages[1]["entry_type"] = "nonsense"
    elif bad == "bad-visibility":
        pages[1]["facts"] = [{"label": "Want", "value": "x", "visibility": "everyone"}]
    await _save(api, world, {"page": page, "pages": pages}, expect=422)
    assert await _count(db, world) == before


async def test_a_failure_part_way_leaves_nothing(api, world, db):
    """One transaction: the third page failing takes the first two with it."""
    real = lore_service.create_lore_entry_draft
    calls = 0

    async def flaky(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise RuntimeError("disk full")
        return await real(*args, **kwargs)

    before = await _count(db, world)
    payload = {
        "page": _page_in(
            "Forge", entry_type="business", facts=[{"label": "Owner", "page_key": "p1"}]
        ),
        "pages": [_page_in("Hask", key="p1"), _page_in("Brenna", key="p2")],
    }
    with patch.object(lore_service, "create_lore_entry_draft", flaky), patch(
        ENQUEUE, new=AsyncMock()
    ) as queued:
        with pytest.raises(RuntimeError):
            await api("dana", "POST", _url(world, "fill", "save"), json=payload)
    assert calls == 3
    assert await _count(db, world) == before
    queued.assert_not_awaited()


async def test_the_save_makes_the_audit_trail_a_hand_made_page_does(api, world, db):
    from app.models.wiki_event import WikiEvent

    saved = await _save(
        api,
        world,
        {
            "page": _page_in("Forge", entry_type="business"),
            "pages": [_page_in("Hask", key="p1")],
        },
    )
    ids = {uuid.UUID(saved["page"]["id"]), uuid.UUID(saved["made"][0]["id"])}
    events = (
        await db.scalars(select(WikiEvent).where(WikiEvent.lore_entry_id.in_(ids)))
    ).all()
    assert {e.lore_entry_id for e in events} == ids
    assert {e.kind for e in events} == {"created"}


async def test_the_pages_text_links_are_recorded(api, world, db):
    from app.models.lore_entry import LoreLink

    saved = await _save(
        api,
        world,
        {
            "page": _page_in("Forge", entry_type="business", body="Owned by [[Hask]]."),
            "pages": [_page_in("Hask", key="p1")],
        },
    )
    link = await db.scalar(
        select(LoreLink).where(LoreLink.from_entry_id == uuid.UUID(saved["page"]["id"]))
    )
    assert str(link.to_entry_id) == saved["made"][0]["id"]


# ── Save: the editor's page that already exists ──────────────────────────────


async def test_facts_are_added_to_a_page_that_already_exists(api, world, db):
    page = await _page(
        db,
        world,
        "Hask Pennick",
        LoreType.npc,
        audience_kind="table",
        sidebar_fields=[
            {"id": "a", "label": "Role", "value": "Smith", "visibility": "public"}
        ],
    )
    version = page.version_id
    saved = await _save(
        api,
        world,
        {
            "page": {
                "id": str(page.id),
                "entry_type": "npc",
                "title": "ignored",
                "body": "ignored",
                "facts": [
                    {"label": "Role", "value": "Harbourmaster"},  # already filled: kept
                    {"label": "Status", "value": "Alive"},
                    {"label": "Home", "page_key": "p1"},
                ],
            },
            "pages": [_page_in("Ickhurst", key="p1", entry_type="settlement")],
        },
    )
    assert (
        saved["page"]["id"] == str(page.id) and saved["page"]["title"] == "Hask Pennick"
    )
    facts = {f["label"]: f for f in saved["page"]["sidebar_fields"]}
    assert facts["Role"]["value"] == "Smith"
    assert facts["Status"]["value"] == "Alive"
    assert facts["Home"]["related_entry_id"] == saved["made"][0]["id"]
    await db.refresh(page)
    assert page.version_id != version  # a version was written


async def test_a_page_saved_since_is_a_conflict_and_nothing_is_made(api, world, db):
    """#1715: the pages are made only against the version the editor read."""
    page = await _page(
        db,
        world,
        "Hask Pennick",
        LoreType.npc,
        audience_kind="table",
        sidebar_fields=[
            {"id": "a", "label": "Role", "value": "Smith", "visibility": "public"}
        ],
    )
    now = page.version_id
    body = {
        "page": {
            "id": str(page.id),
            "base_version_id": str(uuid.uuid4()),
            "entry_type": "npc",
            "title": "Hask Pennick",
            "body": "",
            "facts": [{"label": "Home", "page_key": "p1"}],
        },
        "pages": [_page_in("Ickhurst", key="p1", entry_type="settlement")],
    }
    url = _url(world, "fill", "save")
    response = await api("dana", "POST", url, json=body)
    assert response.status_code == 409, response.text
    current = response.json()["current"]
    assert current["version_id"] == str(now)
    assert current["sidebar_fields"][0]["value"] == "Smith"
    assert current["facts"]  # the whole of the page, as a read gives it
    assert not await db.scalar(
        select(LoreEntry.id).where(LoreEntry.title == "Ickhurst")
    )

    body["page"]["base_version_id"] = str(now)
    response = await api("dana", "POST", url, json=body)
    assert response.status_code == 201, response.text


async def test_an_existing_page_in_another_campaign_is_not_found(api, world, db):
    other = LoreEntry(
        campaign_id=world.other_campaign.id,
        entry_type=LoreType.npc,
        title="Stranger",
        body="",
        audience_kind="table",
    )
    db.add(other)
    await db.flush()
    await _save(
        api,
        world,
        {"page": {"id": str(other.id), "entry_type": "npc", "title": "x", "facts": []}},
        expect=404,
    )
    await _save(
        api,
        world,
        {
            "page": {
                "id": str(uuid.uuid4()),
                "entry_type": "npc",
                "title": "x",
                "facts": [],
            }
        },
        expect=404,
    )


async def test_a_player_cannot_add_facts_to_a_page_she_may_not_edit(api, world, db):
    await _mode(api, world, wiki_edit.OWN_PAGES)
    page = await _page(db, world, "Hask Pennick", LoreType.npc, audience_kind="table")
    await _save(
        api,
        world,
        {
            "page": {
                "id": str(page.id),
                "entry_type": "npc",
                "title": "x",
                "facts": [{"label": "Status", "value": "Alive"}],
            }
        },
        who="priya",
        expect=403,
    )
    await db.refresh(page)
    assert page.sidebar_fields == []


# ── Save: who may, and what a player gets ────────────────────────────────────


async def test_a_player_under_players_suggest_gets_proposals_not_pages(api, world, db):
    await _mode(api, world, wiki_edit.SUGGEST_MODE)
    before = await _count(db, world)
    with patch(ENQUEUE, new=AsyncMock()) as queued:
        got = await _save(
            api,
            world,
            {
                "page": _page_in(
                    "Forge",
                    entry_type="business",
                    facts=[{"label": "Owner", "page_key": "p1"}],
                    body="A forge.",
                ),
                "pages": [_page_in("Hask", key="p1")],
            },
            who="priya",
            expect=202,
        )
    assert got["suggested"] is True and got["detail"] == wiki_edit.SUGGESTED
    assert len(got["made"]) == 1
    assert await _count(db, world) == before + 2
    ids = [uuid.UUID(got["page_id"]), uuid.UUID(got["made"][0]["id"])]
    rows = (await db.scalars(select(LoreEntry).where(LoreEntry.id.in_(ids)))).all()
    assert len(rows) == 2 and all(r.proposed_by_bot for r in rows)
    assert all(r.created_by == world.id("priya") for r in rows)
    forge = next(r for r in rows if r.title == "Forge")
    assert forge.sidebar_fields[0]["related_entry_id"] == got["made"][0]["id"]
    queued.assert_not_awaited()  # proposals are not summarised
    # They are not pages: the page list the table reads doesn't have them.
    listing = await api("joss", "GET", f"/api/campaigns/{world.campaign.id}/lore")
    assert "Hask" not in [e["title"] for e in listing.json()]


async def test_a_suggested_handout_keeps_who_may_read_it(api, world, db):
    await _mode(api, world, wiki_edit.SUGGEST_MODE)
    got = await _save(
        api,
        world,
        {
            "page": _page_in(
                "A letter to my brother",
                entry_type="document",
                body="I am working for the Duke.",
                audience={"kind": "mine"},
                facts_dismissed=["Written by"],
            )
        },
        who="priya",
        expect=202,
    )
    entry = await db.get(LoreEntry, uuid.UUID(got["page_id"]))
    assert entry.audience_kind == "mine"
    assert entry.audience_user_id == world.id("priya")
    assert entry.facts_dismissed == ["Written by"]


async def test_a_suggestion_is_not_held_to_the_name_check(api, world, db):
    """As a hand-made suggestion isn't: the GMs settle the name when they accept."""
    await _mode(api, world, wiki_edit.SUGGEST_MODE)
    await _page(db, world, "Hask", LoreType.npc, audience_kind="table")
    await _save(api, world, {"page": _page_in("Hask")}, who="priya", expect=202)


async def test_a_player_under_suggest_cannot_add_facts_to_an_existing_page(
    api, world, db
):
    await _mode(api, world, wiki_edit.SUGGEST_MODE)
    page = await _page(db, world, "Hask", LoreType.npc, audience_kind="table")
    await _save(
        api,
        world,
        {
            "page": {
                "id": str(page.id),
                "entry_type": "npc",
                "title": "x",
                "facts": [{"label": "Status", "value": "Alive"}],
            }
        },
        who="priya",
        expect=403,
    )


async def test_a_player_where_players_write_makes_pages(api, world, db):
    await _mode(api, world, wiki_edit.EVERYONE)
    saved = await _save(api, world, {"page": _page_in("Priya's page")}, who="priya")
    entry = await db.get(LoreEntry, uuid.UUID(saved["page"]["id"]))
    assert entry.created_by == world.id("priya") and not entry.proposed_by_bot


async def test_a_player_cannot_set_what_only_a_gm_may(api, world, db):
    before = await _count(db, world)
    # A GM-only fact.
    await _save(
        api,
        world,
        {
            "page": _page_in(
                "Forge", facts=[{"label": "Want", "value": "x", "visibility": "gm"}]
            )
        },
        who="priya",
        expect=403,
    )
    # A GM block in the text.
    response = await api(
        "priya",
        "POST",
        _url(world, "fill", "save"),
        json={"page": _page_in("Forge", body=":::gm\nsecret\n:::")},
    )
    assert 400 <= response.status_code < 500
    # An audience is a GM's to set, as on a hand-made page (see the audience tests below).
    await _save(
        api,
        world,
        {"page": _page_in("Forge", audience={"kind": "gm"})},
        who="priya",
        expect=403,
    )
    assert await _count(db, world) == before


async def test_saving_is_limited_to_10_a_minute(api, world):
    for i in range(10):
        await _save(api, world, {"page": _page_in(f"Page {i}")})
    await _save(api, world, {"page": _page_in("Page 11")}, expect=429)


async def test_a_gms_save_sets_the_default_audience_everyone_at_the_table(
    api, world, db
):
    saved = await _save(api, world, {"page": _page_in("Forge")})
    entry = await db.get(LoreEntry, uuid.UUID(saved["page"]["id"]))
    assert entry.audience_kind == "table"
    assert saved["page"]["campaign_id"] == str(world.campaign.id)


# ── Save: what a hand-made new page takes besides text and facts ─────────────


async def test_a_gm_only_page_is_saved_gm_only_in_one_go(api, world, db):
    page = _page_in(
        "Secret hideout",
        facts=[{"label": "Home", "page_key": "p1"}],
        audience={"kind": "gm"},
        pronouns="she/her",
        timeline_events=[{"title": "Found", "details": "By Brenna"}],
        image_caption="A map",
    )
    with patch(ENQUEUE, new=AsyncMock()), patch.object(
        lore_service, "update_lore_entry", new=AsyncMock()
    ) as updated:
        saved = await _save(
            api,
            world,
            {
                "page": page,
                "pages": [_page_in("Ickhurst", key="p1", entry_type="settlement")],
            },
        )
    entry = await db.get(LoreEntry, uuid.UUID(saved["page"]["id"]))
    assert entry.audience_kind == "gm"
    assert entry.pronouns == "she/her"
    assert [e["title"] for e in entry.timeline_events] == ["Found"]
    assert entry.image_caption == "A map"
    updated.assert_not_awaited()  # no follow-up write: it was never stored any other way
    other = await db.get(LoreEntry, uuid.UUID(saved["made"][0]["id"]))
    assert other.audience_kind == "table"


async def test_a_players_disallowed_audience_is_refused_and_nothing_is_written(
    api, world, db
):
    await _mode(api, world, wiki_edit.EVERYONE)
    before = await _count(db, world)
    for extra in (
        {"audience": {"kind": "gm"}},
        {"audience": {"kind": "party"}},
        {"image_caption": "A map"},
    ):
        await _save(
            api,
            world,
            {
                "page": _page_in(
                    "Forge", facts=[{"label": "Owner", "page_key": "p1"}], **extra
                ),
                "pages": [_page_in("Hask", key="p1")],
            },
            who="priya",
            expect=403,
        )
    assert await _count(db, world) == before


async def test_a_bad_audience_writes_nothing(api, world, db):
    before = await _count(db, world)
    response = await api(
        "dana",
        "POST",
        _url(world, "fill", "save"),
        json={
            "page": _page_in("Forge", audience={"kind": "chosen", "people": []}),
            "pages": [_page_in("Hask", key="p1")],
        },
    )
    assert 400 <= response.status_code < 500
    assert await _count(db, world) == before


async def test_a_failure_setting_the_audience_leaves_nothing(api, world, db):
    from app.services import wiki_audience

    before = await _count(db, world)
    payload = {
        "page": _page_in(
            "Forge",
            facts=[{"label": "Owner", "page_key": "p1"}],
            audience={"kind": "gm"},
        ),
        "pages": [_page_in("Hask", key="p1")],
    }
    with patch.object(
        wiki_audience, "set_page_audience", AsyncMock(side_effect=RuntimeError("down"))
    ), patch(ENQUEUE, new=AsyncMock()) as queued:
        with pytest.raises(RuntimeError):
            await api("dana", "POST", _url(world, "fill", "save"), json=payload)
    assert await _count(db, world) == before
    queued.assert_not_awaited()


async def test_those_fields_are_refused_on_a_page_that_exists(api, world, db):
    page = await _page(db, world, "Hask Pennick", LoreType.npc, audience_kind="table")
    response = await api(
        "dana",
        "POST",
        _url(world, "fill", "save"),
        json={
            "page": {
                "id": str(page.id),
                "entry_type": "npc",
                "title": "x",
                "facts": [],
                "audience": {"kind": "gm"},
            }
        },
    )
    assert response.status_code == 422


async def test_a_facts_own_audience_is_kept(api, world, db):
    """A party or chosen people, as the editor's picker sets them (#1724)."""
    party = str(world.party.id) if hasattr(world, "party") else None
    wire = {"kind": "party", **({"party_id": party} if party else {})}
    chosen = {"kind": "chosen", "people": [{"user_id": str(world.id("priya"))}]}
    page = _page_in(
        "Brenna Hask",
        facts=[
            {"label": "Home", "value": "Ickhurst", "audience": wire},
            {"label": "Debt", "value": "40 gp", "audience": chosen},
            {"label": "Role", "value": "Boatwright", "visibility": "gm"},
        ],
    )
    got = await _save(api, world, {"page": page, "pages": []})
    stored = await db.get(LoreEntry, uuid.UUID(got["page"]["id"]))
    facts = {f["label"]: f for f in stored.sidebar_fields}
    assert facts["Home"]["audience"]["kind"] == "party"
    assert facts["Debt"]["audience"] == chosen
    assert "visibility" not in facts["Home"] and "visibility" not in facts["Debt"]
    assert facts["Role"]["visibility"] == "gm" and "audience" not in facts["Role"]


async def test_a_player_cannot_give_a_fact_to_the_gms_only(api, world, db):
    before = await _count(db, world)
    page = _page_in(
        "Brenna Hask",
        facts=[{"label": "Home", "value": "Ickhurst", "audience": {"kind": "gm"}}],
    )
    await _save(api, world, {"page": page, "pages": []}, who="priya", expect=422)
    assert await _count(db, world) == before
