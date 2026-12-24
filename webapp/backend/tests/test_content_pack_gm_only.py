"""GM-only records and the credits they carry: who gets to see them (#1737, #1741).

A record a GM keeps from their players is one thing; its licence notice is
another, and it can name the thing the record was hiding.
"""

from __future__ import annotations

from app.models.campaign import Campaign, CampaignMember, MemberRole
from tests.test_reference_search import make_entry, make_pack

PAGE = "/api/game-systems/dnd5e/reference/page"
PACKS = "/api/content-packs"


def notice(text: str) -> dict:
    return {
        "id": "marsh-1",
        "name": "Marsh Licence",
        "url": None,
        "notice": text,
        "redistributable": True,
    }


async def test_a_player_gets_no_server_secrets_where_they_play(
    player_client, player_user, campaign_with_player, game_systems, db
):
    """Running a game of the same system elsewhere opens the library to them
    (D306), but not inside the campaign they only play in."""
    system = game_systems["dnd5e"].id
    campaign_with_player.game_system_id = system
    own = Campaign(
        name="Their own game",
        owner_id=player_user.id,
        game_system="D&D 5e",
        game_system_id=system,
    )
    db.add(own)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=own.id, user_id=player_user.id, role=MemberRole.gm)
    )
    server = await make_pack(db, key="adventure")
    twist = await make_entry(
        db, server, slug="twist", name="Secret Twist", visibility="gm"
    )

    async def seen(**where) -> tuple[int, int]:
        page = await player_client.get(PAGE, params={"q": "Secret", **where})
        one = await player_client.get(f"/api/reference/{twist.id}", params=where)
        return page.json()["total"], one.status_code

    assert await seen(campaign_id=str(campaign_with_player.id)) == (0, 404)
    assert await seen(campaign_id=str(own.id)) == (1, 200)
    assert await seen() == (1, 200)


async def _pack_with_three_notices(db, campaign):
    pack = await make_pack(
        db,
        key="ours",
        scope="campaign",
        campaign_id=campaign.id,
        licence=notice("The pack's own."),
    )
    await make_entry(db, pack, slug="a", name="A", licence=notice("The pack's own."))
    await make_entry(db, pack, slug="b", name="B", licence=notice("By Nell Ardwick."))
    await make_entry(
        db,
        pack,
        slug="c",
        name="C",
        visibility="gm",
        licence=notice("From The Traitor Queen."),
    )


async def _notices(client, campaign) -> list[str]:
    resp = await client.get(
        PACKS, params={"scope": "campaign", "campaign_id": str(campaign.id)}
    )
    assert resp.status_code == 200, resp.text
    (listed,) = resp.json()
    return sorted(one["notice"] for one in listed["record_licences"])


async def test_a_player_is_not_shown_the_credit_of_a_gm_only_record(
    player_client, campaign_with_player, db
):
    await _pack_with_three_notices(db, campaign_with_player)
    assert await _notices(player_client, campaign_with_player) == ["By Nell Ardwick."]


async def test_a_gm_is_shown_every_credit_the_pack_does_not_already_give(
    gm_client, campaign, db
):
    await _pack_with_three_notices(db, campaign)
    assert await _notices(gm_client, campaign) == [
        "By Nell Ardwick.",
        "From The Traitor Queen.",
    ]


async def test_only_a_gm_is_sent_what_the_source_said_besides(
    player_client, campaign_with_player, game_systems, db
):
    entry = await _entry_with_more(db, campaign_with_player)
    resp = await player_client.get(f"/api/reference/{entry.id}")
    assert (resp.status_code, resp.json()["extra"]) == (200, {})


async def test_a_gm_is_sent_what_the_source_said_besides(
    gm_client, campaign_with_player, game_systems, db
):
    entry = await _entry_with_more(db, campaign_with_player)
    resp = await gm_client.get(f"/api/reference/{entry.id}")
    assert resp.json()["extra"] == {"notes": "The mayor."}


async def _entry_with_more(db, campaign):
    pack = await make_pack(db, key="ours", scope="campaign", campaign_id=campaign.id)
    entry = await make_entry(db, pack, slug="a", name="A")
    entry.extra = {"notes": "The mayor."}
    await db.flush()
    return entry
