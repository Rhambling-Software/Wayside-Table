"""The thing a search names comes first (#1020).

The owner searched the wiki for "Odile" and was offered Bastian Crowe, whose
page mentions her, above Odile Marsh, whose page it is. A wiki search had no
ranking: it answered in the wiki's browsing order (kind, then title), and a
character is an earlier kind than an NPC.

``app.services.search_rank`` is the one rule, and every search a person types
into goes through it: the wiki's (``GET /lore?search=``, and the ``wiki`` kind
of ``search-all``, which the app bar, the wiki's front page, Table mode's Find
and the prep sheet's drawers all call), the rules' (``GET
/game-systems/{key}/reference`` and the ``rule`` kind), and ``search-all``'s
people and sessions.

What it must not do is say more than the list it sorts. A page a player can't
see is not in their results and leaves no gap in them; an unidentified item is
found and ranked by what the party calls it, never by its true name.

Every name and every line in this file is invented for it.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audience import AUDIENCE_GM
from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreEntryAlias, LoreType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.services import game_system_service, search_rank
from tests.test_reference_search import make_entry, make_pack

# ── The rule itself ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("query", "name", "aliases", "expected"),
    [
        ("odile marsh", "Odile Marsh", (), search_rank.NAME_IS),
        ("  ODILE   marsh ", "Odile Marsh", (), search_rank.NAME_IS),
        ("odile", "Odilé", (), search_rank.NAME_IS),
        ("odilé", "Odile", (), search_rank.NAME_IS),
        ("odile", "Odile Marsh", (), search_rank.NAME_STARTS),
        ("marsh", "Odile Marsh", (), search_rank.NAME_WORD_STARTS),
        ("marsh", "The Salt-Marsh Road", (), search_rank.NAME_WORD_STARTS),
        ("arsh", "Odile Marsh", (), search_rank.ELSEWHERE),
        ("odile", "The Quartermaster", ("Odile",), search_rank.ALIAS_IS),
        ("odi", "The Quartermaster", ("Odile",), search_rank.ALIAS_STARTS),
        ("marsh", "The Quartermaster", ("Odile Marsh",), search_rank.ALIAS_WORD_STARTS),
        # The best of several aliases, and a name match before any alias.
        ("odile", "The Quartermaster", ("Lady Odile", "Odile"), search_rank.ALIAS_IS),
        ("odile", "Odile Marsh", ("Odile",), search_rank.NAME_STARTS),
        ("odile", "Bastian Crowe", ("Bas",), search_rank.ELSEWHERE),
        ("odile", None, (None,), search_rank.ELSEWHERE),
        ("", "Odile Marsh", (), search_rank.ELSEWHERE),
    ],
)
def test_the_tier_a_name_is_in(query, name, aliases, expected):
    assert search_rank.tier(query, name, aliases) == expected


def test_a_tier_keeps_the_order_it_was_given():
    """Stable: inside a tier the rows stay in the order the search had."""
    rows = ["Zeb mentions odile", "Odile's Rest", "Abe mentions odile", "Odile"]
    assert search_rank.rank(rows, "odile", name=lambda row: row) == [
        "Odile",
        "Odile's Rest",
        "Zeb mentions odile",
        "Abe mentions odile",
    ]


def test_a_group_goes_together_at_its_best_tier():
    rows = [("a", "Mentions it"), ("b", "Gloom (our table)"), ("b", "Gloom")]
    ranked = search_rank.rank(
        rows, "gloom", name=lambda row: row[1], group=lambda row: row[0]
    )
    assert ranked == [("b", "Gloom (our table)"), ("b", "Gloom"), ("a", "Mentions it")]


def test_no_query_is_no_reordering():
    assert search_rank.rank(["b", "a"], "  ", name=lambda row: row) == ["b", "a"]


# ── The wiki ─────────────────────────────────────────────────────────────────


def _all(campaign: Campaign) -> str:
    return f"/api/campaigns/{campaign.id}/search-all"


def _lore(campaign: Campaign) -> str:
    return f"/api/campaigns/{campaign.id}/lore"


async def _page(
    db: AsyncSession,
    campaign: Campaign,
    title: str,
    *,
    entry_type: LoreType = LoreType.npc,
    body: str = "",
    aliases: tuple[str, ...] = (),
    **columns,
) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=entry_type,
        title=title,
        body=body,
        **columns,
    )
    db.add(entry)
    await db.flush()
    for alias in aliases:
        db.add(LoreEntryAlias(lore_entry_id=entry.id, alias=alias))
    await db.flush()
    return entry


async def _amberwake(db: AsyncSession, campaign: Campaign) -> None:
    """The owner's case, and one page for each tier under it.

    Kinds are chosen so the browsing order (kind, then title) is the reverse
    of the right answer: the character who mentions her is first in it.
    """
    await _page(
        db,
        campaign,
        "Bastian Crowe",
        entry_type=LoreType.player_character,
        body="He owes Odile Marsh a favour he would rather not repay.",
    )
    await _page(db, campaign, "Odile Marsh", body="The quartermaster.")
    await _page(
        db, campaign, "Odile's Rest", entry_type=LoreType.settlement, body="An inn."
    )
    await _page(
        db, campaign, "The Lady Odile", entry_type=LoreType.geography, body="A ship."
    )
    await _page(
        db,
        campaign,
        "The Quartermaster's Ledger",
        entry_type=LoreType.document,
        body="A ledger.",
        aliases=("Odile's book",),
    )


async def _wiki_titles(client: AsyncClient, campaign: Campaign, q: str) -> list[str]:
    response = await client.get(_all(campaign), params={"q": q, "kinds": "wiki"})
    assert response.status_code == 200, response.text
    return [item["title"] for item in response.json()["items"]]


async def test_the_page_named_comes_before_the_page_that_mentions_her(
    db: AsyncSession, gm_client: AsyncClient, campaign_with_player: Campaign
):
    await _amberwake(db, campaign_with_player)
    titles = await _wiki_titles(gm_client, campaign_with_player, "odile")
    assert titles == [
        # Starts with it: the two in the browsing order (an NPC, then a place).
        "Odile Marsh",
        "Odile's Rest",
        # A word in the title starts with it.
        "The Lady Odile",
        # An alias starts with it.
        "The Quartermaster's Ledger",
        # Only mentions her.
        "Bastian Crowe",
    ]


async def test_the_exact_name_is_first(
    db: AsyncSession, gm_client: AsyncClient, campaign_with_player: Campaign
):
    await _amberwake(db, campaign_with_player)
    await _page(
        db,
        campaign_with_player,
        "Odile",
        entry_type=LoreType.concept,
        body="A name common on the coast.",
    )
    assert (await _wiki_titles(gm_client, campaign_with_player, "Odile"))[:2] == [
        "Odile",
        "Odile Marsh",
    ]
    assert await _wiki_titles(gm_client, campaign_with_player, "Odile Marsh") == [
        "Odile Marsh",
        "Bastian Crowe",
    ]


async def test_case_accents_and_spacing_do_not_count(
    db: AsyncSession, gm_client: AsyncClient, campaign_with_player: Campaign
):
    await _page(
        db,
        campaign_with_player,
        "Aurélie",
        entry_type=LoreType.player_character,
        body="Rides with Odilé Marsh.",
    )
    await _page(db, campaign_with_player, "Odilé Marsh", body="The quartermaster.")
    for q in ("odile marsh", "ODILÉ MARSH", "  odile   marsh "):
        assert await _wiki_titles(gm_client, campaign_with_player, q) == [
            "Odilé Marsh",
            "Aurélie",
        ], q


async def test_the_wikis_own_list_is_in_the_same_order(
    db: AsyncSession, gm_client: AsyncClient, campaign_with_player: Campaign
):
    """``GET /lore?search=``: the prep sheet's article pickers."""
    await _amberwake(db, campaign_with_player)
    response = await gm_client.get(
        _lore(campaign_with_player), params={"search": "odile"}
    )
    assert response.status_code == 200, response.text
    assert [row["title"] for row in response.json()] == [
        "Odile Marsh",
        "Odile's Rest",
        "The Lady Odile",
        "The Quartermaster's Ledger",
        "Bastian Crowe",
    ]


async def test_a_page_is_ranked_before_the_list_is_paged(
    db: AsyncSession, gm_client: AsyncClient, campaign_with_player: Campaign
):
    """Twelve characters mention her and sort before her; a page of one is
    still her."""
    for n in range(12):
        await _page(
            db,
            campaign_with_player,
            f"Crew member {n:02d}",
            entry_type=LoreType.player_character,
            body="Sails under Odile Marsh.",
        )
    await _page(db, campaign_with_player, "Odile Marsh", body="The quartermaster.")
    response = await gm_client.get(
        _lore(campaign_with_player), params={"search": "odile", "limit": 1}
    )
    assert response.headers["X-Total-Count"] == "13"
    assert [row["title"] for row in response.json()] == ["Odile Marsh"]


async def test_the_cap_on_a_kind_does_not_drop_the_page_named(
    db: AsyncSession, gm_client: AsyncClient, campaign_with_player: Campaign
):
    """``search-all`` shows ten of a kind: she is one of them, and first."""
    for n in range(12):
        await _page(
            db,
            campaign_with_player,
            f"Crew member {n:02d}",
            entry_type=LoreType.player_character,
            body="Sails under Odile Marsh.",
        )
    await _page(db, campaign_with_player, "Odile Marsh", body="The quartermaster.")
    body = (
        await gm_client.get(
            _all(campaign_with_player), params={"q": "odile", "kinds": "wiki"}
        )
    ).json()
    assert body["by_kind"]["wiki"] == 13
    assert len(body["items"]) == 10
    assert body["items"][0]["title"] == "Odile Marsh"


# ── What the order must not say ──────────────────────────────────────────────

TRUE = "Odile's Signet"
KNOWN = "A tarnished silver ring"


async def _ring(db: AsyncSession, campaign: Campaign) -> None:
    """An unidentified item whose true name is the best match there is, and
    a page that only mentions the word the party knows it by."""
    await _page(
        db,
        campaign,
        TRUE,
        entry_type=LoreType.artifact,
        body="Cold to the touch.",
        player_title=KNOWN,
        aliases=("Odile's ring",),
    )
    await _page(
        db,
        campaign,
        "Bastian Crowe",
        entry_type=LoreType.player_character,
        body="He carries a tarnished thing he took from Odile.",
    )


async def test_a_gm_finds_an_unidentified_item_by_its_true_name(
    db: AsyncSession, gm_client: AsyncClient, campaign_with_player: Campaign
):
    await _ring(db, campaign_with_player)
    assert await _wiki_titles(gm_client, campaign_with_player, "odile") == [
        TRUE,
        "Bastian Crowe",
    ]


async def test_a_player_cannot_find_an_unidentified_item_by_its_true_name(
    db: AsyncSession, player_client: AsyncClient, campaign_with_player: Campaign
):
    """Not by the name, not by the alias, and not by where it would sort:
    the only hit is the page that says the word in what the player can read."""
    await _ring(db, campaign_with_player)
    assert await _wiki_titles(player_client, campaign_with_player, "odile") == [
        "Bastian Crowe"
    ]
    assert await _wiki_titles(player_client, campaign_with_player, "signet") == []
    listed = await player_client.get(
        _lore(campaign_with_player), params={"search": "odile"}
    )
    assert listed.headers["X-Total-Count"] == "1"
    assert TRUE not in listed.text


async def test_a_player_finds_an_unidentified_item_by_the_partys_name_for_it(
    db: AsyncSession, player_client: AsyncClient, campaign_with_player: Campaign
):
    await _ring(db, campaign_with_player)
    response = await player_client.get(
        _all(campaign_with_player), params={"q": "tarnished", "kinds": "wiki"}
    )
    body = response.json()
    # Named by the party's name, and ranked by it: a word of it starts with
    # the query, which the character's page only mentions.
    assert [item["title"] for item in body["items"]] == [KNOWN, "Bastian Crowe"]
    assert TRUE not in response.text


async def _hidden(db: AsyncSession, campaign: Campaign) -> None:
    await _page(
        db,
        campaign,
        "Odile",
        entry_type=LoreType.concept,
        body="Who she really is.",
        audience_kind=AUDIENCE_GM,
    )
    await _page(db, campaign, "Odile Marsh", body="The quartermaster.")
    await _page(
        db,
        campaign,
        "Bastian Crowe",
        entry_type=LoreType.player_character,
        body="He owes Odile Marsh a favour.",
    )


async def test_a_page_a_player_cannot_see_is_not_in_their_results(
    db: AsyncSession, player_client: AsyncClient, campaign_with_player: Campaign
):
    """The GMs' page is the exact match. For a player it is not there, the
    count doesn't include it, and the list has no place kept for it."""
    await _hidden(db, campaign_with_player)
    body = (
        await player_client.get(
            _all(campaign_with_player), params={"q": "odile", "kinds": "wiki"}
        )
    ).json()
    assert [item["title"] for item in body["items"]] == ["Odile Marsh", "Bastian Crowe"]
    assert body["total"] == 2
    assert body["by_kind"] == {"wiki": 2}
    listed = await player_client.get(
        _lore(campaign_with_player), params={"search": "odile"}
    )
    assert listed.headers["X-Total-Count"] == "2"
    assert [row["title"] for row in listed.json()] == ["Odile Marsh", "Bastian Crowe"]


async def test_the_gm_sees_the_hidden_page_first(
    db: AsyncSession, gm_client: AsyncClient, campaign_with_player: Campaign
):
    await _hidden(db, campaign_with_player)
    assert await _wiki_titles(gm_client, campaign_with_player, "odile") == [
        "Odile",
        "Odile Marsh",
        "Bastian Crowe",
    ]


# ── The line under a hit found by its own name ───────────────────────────────

SECRET = "She is the Tidewatch's paymaster."
LONG = (
    "The quartermaster of the Amberwake, who keeps the ledgers, the keys to "
    "the powder store and a careful count of who owes what to whom on board."
)


async def _lines(client: AsyncClient, campaign: Campaign, q: str) -> dict[str, str]:
    response = await client.get(_all(campaign), params={"q": q, "kinds": "wiki"})
    assert response.status_code == 200, response.text
    return {item["title"]: item["line"] for item in response.json()["items"]}


async def _named_pages(db: AsyncSession, campaign: Campaign) -> None:
    # The GM's block is first in the text: a GM's line starts with it, a
    # player's must not.
    await _page(db, campaign, "Odile Marsh", body=f":::gm\n{SECRET}\n:::\n{LONG}")
    await _page(db, campaign, "Marsh End", entry_type=LoreType.settlement, body="")
    await _page(
        db,
        campaign,
        "Odile's Rest",
        entry_type=LoreType.settlement,
        body="Odile's Rest.",
    )
    await _page(
        db,
        campaign,
        TRUE,
        entry_type=LoreType.artifact,
        body="Cold to the touch, and older than the harbour.",
        player_title=KNOWN,
    )


async def test_a_gms_hit_by_name_says_how_the_page_starts_not_its_name_again(
    db: AsyncSession, gm_client: AsyncClient, campaign_with_player: Campaign
):
    await _named_pages(db, campaign_with_player)
    lines = await _lines(gm_client, campaign_with_player, "odile")
    # Not "npc · Odile Marsh": the start of the text as a GM reads it, cut at
    # a word like any excerpt.
    assert lines["Odile Marsh"].startswith(f"npc · {SECRET} The quartermaster")
    assert lines["Odile Marsh"].endswith("…")
    assert len(lines["Odile Marsh"]) <= len("npc · ") + 97
    # Text that only says the title again is no line at all.
    assert lines["Odile's Rest"] == "settlement"
    # The GM reads the item by its true name, over its own text.
    assert lines[TRUE] == "artifact · Cold to the touch, and older than the harbour."
    # A page with no text has its kind and nothing else.
    assert (await _lines(gm_client, campaign_with_player, "marsh end"))[
        "Marsh End"
    ] == "settlement"


async def test_a_players_hit_by_name_is_cut_from_what_a_player_may_read(
    db: AsyncSession, player_client: AsyncClient, campaign_with_player: Campaign
):
    await _named_pages(db, campaign_with_player)
    response = await player_client.get(
        _all(campaign_with_player), params={"q": "odile", "kinds": "wiki"}
    )
    lines = {item["title"]: item["line"] for item in response.json()["items"]}
    assert lines["Odile Marsh"].startswith("npc · The quartermaster of the Amberwake")
    # Neither the GM's block nor the item's true name, anywhere in the answer.
    assert "paymaster" not in response.text
    assert TRUE not in response.text

    found = await player_client.get(
        _all(campaign_with_player), params={"q": "tarnished", "kinds": "wiki"}
    )
    assert {item["title"]: item["line"] for item in found.json()["items"]} == {
        KNOWN: "artifact · Cold to the touch, and older than the harbour."
    }
    assert TRUE not in found.text


async def test_a_hit_in_the_text_still_shows_where_it_matched(
    db: AsyncSession, gm_client: AsyncClient, campaign_with_player: Campaign
):
    await _named_pages(db, campaign_with_player)
    lines = await _lines(gm_client, campaign_with_player, "powder store")
    assert "powder store" in lines["Odile Marsh"]


async def test_a_session_found_by_its_title_says_how_its_summary_starts(
    db: AsyncSession,
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
):
    now = datetime.now(timezone.utc)
    for title, summary in (
        ("Odile's Bargain", "A deal was struck at the customs house."),
        ("Odile's Return", None),
    ):
        db.add(
            Session(
                campaign_id=campaign_with_player.id,
                title=title,
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                confirmed_time=now - timedelta(days=3),
                created_by=gm_user.id,
                summary=summary,
            )
        )
    await db.flush()
    body = (
        await gm_client.get(
            _all(campaign_with_player), params={"q": "odile", "kinds": "session"}
        )
    ).json()
    lines = {item["title"]: item["line"] for item in body["items"]}
    assert lines["Odile's Bargain"].endswith(
        "· A deal was struck at the customs house."
    )
    # No summary: the date, and not the title a second time.
    assert "Odile" not in lines["Odile's Return"]
    assert "·" not in lines["Odile's Return"]


# ── Sessions and people, in the same box ─────────────────────────────────────


async def test_a_session_called_it_comes_before_a_later_one_that_mentions_it(
    db: AsyncSession,
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
):
    now = datetime.now(timezone.utc)
    for title, summary, days in (
        ("The Long Night", "They went looking for Odile Marsh.", 1),
        ("Odile's Bargain", "A deal was struck.", 30),
    ):
        db.add(
            Session(
                campaign_id=campaign_with_player.id,
                title=title,
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                confirmed_time=now - timedelta(days=days),
                created_by=gm_user.id,
                summary=summary,
            )
        )
    await db.flush()
    body = (
        await gm_client.get(
            _all(campaign_with_player), params={"q": "odile", "kinds": "session"}
        )
    ).json()
    assert [item["title"] for item in body["items"]] == [
        "Odile's Bargain",
        "The Long Night",
    ]


# ── The rules ────────────────────────────────────────────────────────────────


async def _bestiary(db: AsyncSession):
    pack = await make_pack(db, key="saltmarsh-bestiary")
    # Made in the reverse of the right order, and the text match is the one
    # full-text search likes best.
    await make_entry(
        db,
        pack,
        slug="reed-stalker",
        name="Reed Stalker",
        summary="Adder, adder, adder.",
        body_md="It hunts the adder, eats the adder and fears the adder.",
    )
    await make_entry(db, pack, slug="marsh-adder", name="Marsh Adder")
    await make_entry(db, pack, slug="adder-swarm", name="Adder Swarm")
    await make_entry(db, pack, slug="adder", name="Adder", summary="A small snake.")
    return pack


async def test_a_rule_called_it_is_first_then_prefix_then_word_then_text(
    db: AsyncSession, gm_client: AsyncClient
):
    await _bestiary(db)
    response = await gm_client.get(
        "/api/game-systems/dnd5e/reference", params={"q": "Adder"}
    )
    assert response.status_code == 200, response.text
    assert [row["name"] for row in response.json()] == [
        "Adder",
        "Adder Swarm",
        "Marsh Adder",
        "Reed Stalker",
    ]


async def test_a_rule_is_found_by_the_start_of_a_word_in_its_name(
    db: AsyncSession, gm_client: AsyncClient
):
    """ "stalk" is not a word full-text search knows in "Reed Stalker"."""
    await _bestiary(db)
    response = await gm_client.get(
        "/api/game-systems/dnd5e/reference", params={"q": "stalk"}
    )
    assert [row["name"] for row in response.json()] == ["Reed Stalker"]


async def test_the_limit_does_not_drop_the_rule_called_it(
    db: AsyncSession, gm_client: AsyncClient
):
    pack = await _bestiary(db)
    for n in range(6):
        await make_entry(db, pack, slug=f"adder-{n}", name=f"Adder of the {n}th fen")
    response = await gm_client.get(
        "/api/game-systems/dnd5e/reference", params={"q": "adder", "limit": 2}
    )
    names = [row["name"] for row in response.json()]
    assert len(names) == 2
    assert names[0] == "Adder"


async def test_a_campaigns_version_stays_beside_the_instances_at_their_best_tier(
    db: AsyncSession, gm_client: AsyncClient, campaign: Campaign
):
    """The campaign calls its adder something longer: the pair is still the
    exact match, the campaign's first (#553)."""
    await _bestiary(db)
    ours = await make_pack(
        db, key="our-adders", scope="campaign", campaign_id=campaign.id
    )
    await make_entry(db, ours, slug="adder", name="Adder (our table)")
    response = await gm_client.get(
        "/api/game-systems/dnd5e/reference",
        params={"q": "adder", "campaign_id": str(campaign.id)},
    )
    assert [row["name"] for row in response.json()][:3] == [
        "Adder (our table)",
        "Adder",
        "Adder Swarm",
    ]


async def test_the_rules_in_the_one_box_are_in_the_same_order(
    db: AsyncSession, gm_client: AsyncClient, campaign_with_player: Campaign
):
    await _bestiary(db)
    systems = await game_system_service.ensure_builtin_systems(db)
    campaign_with_player.game_system_id = systems["dnd5e"].id
    await db.flush()
    body = (
        await gm_client.get(
            _all(campaign_with_player), params={"q": "adder", "kinds": "rule"}
        )
    ).json()
    assert [item["title"] for item in body["items"]] == [
        "Adder",
        "Adder Swarm",
        "Marsh Adder",
        "Reed Stalker",
    ]
