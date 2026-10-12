"""``wiki_links.visible_links`` and the endpoints that carry it (#1135, D296).

A recap, note or fact is drawn with real links inside the app, and a reader
is only ever given a link to a page they may read. The server decides, per
viewer; a name that means a hidden page, a binned page or no page at all is
simply absent from the answer, so the answer cannot be used to tell them
apart or to count what is hidden.
"""

import json
from datetime import datetime, timezone

from httpx import AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryAlias,
    LoreEntryAudiencePerson,
    LoreType,
)
from app.models.campaign_storyline import CampaignStoryline
from app.models.party import Party
from app.models.session import (
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.services import audience_service, wiki_links


async def _page(
    db: AsyncSession,
    campaign: Campaign,
    title: str,
    *,
    audience: str = "table",
    **extra,
) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.settlement,
        title=title,
        body="",
        audience_kind=audience,
        **extra,
    )
    db.add(entry)
    await db.flush()
    return entry


async def _viewer(db: AsyncSession, campaign: Campaign, user: User):
    roster = await audience_service.load_roster(db, campaign.id)
    return roster.viewer(user.id)


async def test_a_visible_page_resolves_for_a_player(
    db: AsyncSession, campaign_with_player: Campaign, player_user: User
):
    wall = await _page(db, campaign_with_player, "The sea wall")
    viewer = await _viewer(db, campaign_with_player, player_user)
    out = await wiki_links.visible_links(
        db, campaign_with_player.id, viewer, "Under [[The sea wall|the wall]]."
    )
    assert out == [
        {
            "target": "The sea wall",
            "id": wall.id,
            "campaign_id": campaign_with_player.id,
        }
    ]


async def test_names_match_the_way_the_wiki_matches_them(
    db: AsyncSession, campaign_with_player: Campaign, player_user: User
):
    town = await _page(db, campaign_with_player, "Kettlebridge (town)")
    inn = await _page(db, campaign_with_player, "The Drowned Rat")
    db.add(LoreEntryAlias(lore_entry_id=inn.id, alias="The Rat"))
    await db.flush()
    viewer = await _viewer(db, campaign_with_player, player_user)
    out = await wiki_links.visible_links(
        db,
        campaign_with_player.id,
        viewer,
        "To [[kettlebridge]], then [[the  rat]]; see [[The Drowned Rat#Menu|food]].",
    )
    by_target = {row["target"]: row["id"] for row in out}
    # A qualified title answers to its bare name, an alias to the page, case
    # and spacing ignored, and a section anchor is the same page.
    assert by_target["kettlebridge"] == town.id
    assert by_target["the  rat"] == inn.id
    assert by_target["The Drowned Rat"] == inn.id


async def test_a_player_is_given_nothing_they_may_not_read(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    c = campaign_with_player
    await _page(db, c, "Vault", audience="gm")
    party = Party(campaign_id=c.id, name="The Other Table")
    db.add(party)
    await db.flush()
    await _page(db, c, "Party secret", audience="party", audience_party_id=party.id)
    chosen = await _page(db, c, "Chosen secret", audience="chosen")
    db.add(LoreEntryAudiencePerson(lore_entry_id=chosen.id, user_id=gm_user.id))
    await _page(db, c, "Binned", deleted_at=datetime.now(timezone.utc))
    seen = await _page(db, c, "Seen")
    await db.flush()
    text = (
        "[[Vault]] [[Party secret]] [[Chosen secret]] [[Binned]] [[Missing]] [[Seen]]"
    )

    viewer = await _viewer(db, c, player_user)
    out = await wiki_links.visible_links(db, c.id, viewer, text)
    assert out == [{"target": "Seen", "id": seen.id, "campaign_id": c.id}]

    gm = await _viewer(db, c, gm_user)
    gm_out = await wiki_links.visible_links(db, c.id, gm, text)
    assert {r["target"] for r in gm_out} == {
        "Vault",
        "Party secret",
        "Chosen secret",
        "Seen",
    }


async def test_a_name_two_pages_share_and_embeds_are_not_links(
    db: AsyncSession, campaign_with_player: Campaign, player_user: User
):
    await _page(db, campaign_with_player, "Mill (town)")
    await _page(db, campaign_with_player, "Mill (farm)")
    viewer = await _viewer(db, campaign_with_player, player_user)
    out = await wiki_links.visible_links(
        db, campaign_with_player.id, viewer, "[[Mill]] ![[Seen]]"
    )
    assert out == []


async def test_a_non_member_is_given_nothing(
    db: AsyncSession, campaign: Campaign, player_user: User
):
    await _page(db, campaign, "Seen")
    viewer = await _viewer(db, campaign, player_user)
    assert await wiki_links.visible_links(db, campaign.id, viewer, "[[Seen]]") == []


async def test_queries_do_not_grow_with_the_number_of_links(
    db: AsyncSession, campaign_with_player: Campaign, player_user: User
):
    for i in range(8):
        await _page(db, campaign_with_player, f"Place {i}")
    viewer = await _viewer(db, campaign_with_player, player_user)
    counted: list[str] = []

    def count(conn, cursor, statement, *a):
        counted.append(statement)

    bind = db.get_bind()
    event.listen(bind, "before_cursor_execute", count)
    try:
        await wiki_links.visible_links(
            db, campaign_with_player.id, viewer, "[[Place 0]]"
        )
        one = len(counted)
        counted.clear()
        await wiki_links.visible_links(
            db,
            campaign_with_player.id,
            viewer,
            *[f"[[Place {i}]] and [[Nowhere {i}]]" for i in range(8)],
        )
        many = len(counted)
    finally:
        event.remove(bind, "before_cursor_execute", count)
    assert one == many


# ── Endpoints ────────────────────────────────────────────────────────────────


async def _hidden_world(db: AsyncSession, c: Campaign):
    """A GM-only page the text names by its alias, so its title is not in the
    text, plus a table page and a name with no page."""
    vault = await _page(db, c, "The Hidden Vault Of Orsolo", audience="gm")
    db.add(LoreEntryAlias(lore_entry_id=vault.id, alias="the cellar"))
    seen = await _page(db, c, "The sea wall")
    await db.flush()
    return vault, seen


RECAP = "Under [[The sea wall|the wall]] and [[the cellar|a cellar]] and [[Nowhere]]."


async def test_session_detail_carries_only_visible_links(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_client: AsyncClient,
):
    c = campaign_with_player
    vault, seen = await _hidden_world(db, c)
    s = Session(
        campaign_id=c.id,
        title="Played",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        summary=RECAP,
    )
    db.add(s)
    await db.flush()

    resp = await player_client.get(f"/api/sessions/{s.id}")
    assert resp.status_code == 200
    assert resp.json()["summary_links"] == [
        {"target": "The sea wall", "id": str(seen.id), "campaign_id": str(c.id)}
    ]
    raw = json.dumps(resp.json())
    assert str(vault.id) not in raw
    assert "Hidden Vault" not in raw


async def test_session_detail_gives_a_gm_every_link(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    gm_client: AsyncClient,
):
    c = campaign_with_player
    vault, seen = await _hidden_world(db, c)
    s = Session(
        campaign_id=c.id,
        title="Played",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        summary=RECAP,
    )
    db.add(s)
    await db.flush()
    gm = await gm_client.get(f"/api/sessions/{s.id}")
    assert {r["id"] for r in gm.json()["summary_links"]} == {
        str(seen.id),
        str(vault.id),
    }


async def test_cold_open_carries_only_visible_links(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_client: AsyncClient,
):
    c = campaign_with_player
    vault, seen = await _hidden_world(db, c)
    past = Session(
        campaign_id=c.id,
        title="Past",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        summary=RECAP,
        confirmed_time=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    now = Session(
        campaign_id=c.id,
        title="Next",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        created_by=gm_user.id,
        confirmed_time=datetime(2026, 2, 1, tzinfo=timezone.utc),
    )
    db.add_all([past, now])
    await db.flush()

    resp = await player_client.get(f"/api/sessions/{now.id}/shelf/cold-open")
    assert resp.status_code == 200
    recap = resp.json()["previously_on"]
    # The markup reaches the app (it draws the links); the list names only
    # what this reader may open.
    assert "[[The sea wall|the wall]]" in recap["summary"]
    assert recap["links"] == [
        {"target": "The sea wall", "id": str(seen.id), "campaign_id": str(c.id)}
    ]
    raw = json.dumps(resp.json())
    assert str(vault.id) not in raw and "Hidden Vault" not in raw


async def test_storyline_carries_only_visible_links(
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_client: AsyncClient,
):
    c = campaign_with_player
    vault, seen = await _hidden_world(db, c)
    db.add(CampaignStoryline(campaign_id=c.id, body=RECAP))
    await db.flush()
    resp = await player_client.get(f"/api/campaigns/{c.id}/storyline")
    assert resp.status_code == 200
    assert resp.json()["body_links"] == [
        {"target": "The sea wall", "id": str(seen.id), "campaign_id": str(c.id)}
    ]
    assert str(vault.id) not in json.dumps(resp.json())


async def test_a_gm_reads_the_links_in_players_notes(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    gm_client: AsyncClient,
):
    from app.models.session_note import SessionNote

    c = campaign_with_player
    _vault, seen = await _hidden_world(db, c)
    s = Session(
        campaign_id=c.id,
        title="Played",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()
    db.add(
        SessionNote(
            session_id=s.id,
            user_id=player_user.id,
            visibility="mine",
            content="Met someone at [[The sea wall|the wall]].",
        )
    )
    await db.flush()
    resp = await gm_client.get(f"/api/sessions/{s.id}/notes")
    assert resp.status_code == 200
    assert resp.json()["links"] == [
        {"target": "The sea wall", "id": str(seen.id), "campaign_id": str(c.id)}
    ]
