"""Which wiki page a new character gets (#1624).

A character linked to a page makes its player that page's owner, so these check
the page is one they could have: free, open to them, and not in the trash.
"""

import uuid

import pytest
from sqlalchemy import select

from app.models.campaign import CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryOwner,
    LoreEntryOwnerRole,
    LoreType,
)
from app.models.unlinked_member import UnlinkedMember
from app.models.user import User
from app.schemas.campaign import CampaignCreate
from app.services import campaign_character_service, campaign_service, session_service
from app.models.discussion import utcnow


async def _dana(db, campaign) -> User:
    dana = User(
        oidc_sub=f"dana-{uuid.uuid4()}",
        oidc_issuer="https://i.example",
        display_name="Dana",
        email=f"{uuid.uuid4()}@example.com",
        is_admin=False,
    )
    db.add(dana)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=campaign.id, user_id=dana.id, role=MemberRole.player)
    )
    await db.commit()
    return dana


async def _page(db, campaign, owner=None, **fields) -> LoreEntry:
    page = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.player_character,
        title="Kira Vale",
        body="A sellsword.",
        **fields,
    )
    db.add(page)
    await db.flush()
    if owner is not None:
        db.add(
            LoreEntryOwner(
                lore_entry_id=page.id,
                user_id=owner.id,
                owner_role=LoreEntryOwnerRole.primary,
            )
        )
    await db.commit()
    return page


async def _owners(db, page) -> set:
    rows = await db.scalars(
        select(LoreEntryOwner.user_id).where(LoreEntryOwner.lore_entry_id == page.id)
    )
    return set(rows)


async def _add_kira(client, campaign, user, **body):
    return await client.post(
        f"/api/campaigns/{campaign.id}/members/{user.id}/characters",
        json={"name": "kira vale", **body},
    )


async def test_a_free_page_with_the_name_is_linked(
    db, player_client, player_user, campaign_with_player
):
    page = await _page(db, campaign_with_player)
    resp = await _add_kira(player_client, campaign_with_player, player_user)
    assert resp.status_code == 201, resp.text
    assert resp.json()["lore_entry_id"] == str(page.id)
    assert await _owners(db, page) == {player_user.id}


async def test_another_players_page_is_left_alone(
    db, player_client, player_user, campaign_with_player
):
    dana = await _dana(db, campaign_with_player)
    page = await _page(db, campaign_with_player, owner=dana)
    resp = await _add_kira(player_client, campaign_with_player, player_user)
    assert resp.status_code == 201, resp.text
    assert resp.json()["lore_entry_id"] not in (None, str(page.id))
    assert await _owners(db, page) == {dana.id}


async def test_a_page_someone_elses_character_uses_is_left_alone(
    db, player_client, player_user, campaign_with_player
):
    dana = await _dana(db, campaign_with_player)
    page = await _page(db, campaign_with_player)
    db.add(
        CampaignCharacter(
            campaign_id=campaign_with_player.id,
            user_id=dana.id,
            name="Kira Vale",
            lore_entry_id=page.id,
        )
    )
    await db.commit()
    resp = await _add_kira(player_client, campaign_with_player, player_user)
    assert resp.json()["lore_entry_id"] != str(page.id)
    assert await _owners(db, page) == set()


async def test_a_page_kept_for_an_imported_player_is_left_alone(
    db, player_client, player_user, campaign_with_player
):
    page = await _page(db, campaign_with_player)
    db.add(
        UnlinkedMember(
            campaign_id=campaign_with_player.id,
            display_name="Dana",
            role=MemberRole.player,
            character_lore_entry_id=page.id,
        )
    )
    await db.commit()
    resp = await _add_kira(player_client, campaign_with_player, player_user)
    assert resp.json()["lore_entry_id"] != str(page.id)
    assert await _owners(db, page) == set()


async def test_a_page_the_player_cannot_open_is_left_alone(
    db, player_client, player_user, campaign_with_player
):
    page = await _page(db, campaign_with_player, audience_kind="gm")
    resp = await _add_kira(player_client, campaign_with_player, player_user)
    assert resp.status_code == 201, resp.text
    assert resp.json()["lore_entry_id"] != str(page.id)
    assert await _owners(db, page) == set()


async def test_a_gm_links_a_free_page_only_they_can_open(
    db, gm_client, player_user, campaign_with_player
):
    page = await _page(db, campaign_with_player, audience_kind="gm")
    resp = await _add_kira(gm_client, campaign_with_player, player_user)
    assert resp.json()["lore_entry_id"] == str(page.id)


async def test_a_player_cannot_choose_a_page_by_id(
    db, player_client, player_user, campaign_with_player
):
    dana = await _dana(db, campaign_with_player)
    page = await _page(db, campaign_with_player, owner=dana)
    page_id, base = (
        page.id,
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}",
    )
    made = await player_client.post(
        f"{base}/characters", json={"name": "Wren", "lore_entry_id": str(page_id)}
    )
    assert made.status_code == 201, made.text
    changed = await player_client.patch(
        f"{base}/characters/{made.json()['id']}",
        json={"lore_entry_id": str(page_id)},
    )
    assert changed.status_code == 200, changed.text
    legacy = await player_client.patch(
        base, json={"character_lore_entry_id": str(page_id)}
    )
    assert legacy.status_code == 200, legacy.text
    for answer in (made, changed):
        assert answer.json()["lore_entry_id"] != str(page_id)
    assert legacy.json()["character_lore_entry_id"] != str(page_id)
    assert await _owners(db, page) == {dana.id}


async def test_a_page_in_the_trash_cannot_be_chosen(
    db, gm_client, player_user, campaign_with_player
):
    page = await _page(db, campaign_with_player, deleted_at=utcnow())
    character = await campaign_character_service.create_character(
        db, campaign_with_player.id, player_user.id, name="Wren"
    )
    await db.commit()
    url = (
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}"
        f"/characters/{character.id}"
    )
    resp = await gm_client.patch(url, json={"lore_entry_id": str(page.id)})
    assert resp.status_code == 400
    assert "in the trash" in resp.json()["detail"]


async def test_a_character_whose_page_was_thrown_away_can_still_be_edited(
    db, gm_client, player_user, campaign_with_player
):
    character = await campaign_character_service.create_character(
        db, campaign_with_player.id, player_user.id, name="Wren"
    )
    page = await db.get(LoreEntry, character.lore_entry_id)
    page.deleted_at = utcnow()
    await db.commit()
    resp = await gm_client.patch(
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}"
        f"/characters/{character.id}",
        json={"pronouns": "they/them", "lore_entry_id": str(page.id)},
    )
    assert resp.status_code == 200, resp.text


async def test_a_one_shot_that_cannot_make_its_session_makes_no_campaign(
    db, gm_user, monkeypatch
):
    """The ``db`` fixture never really commits, so this watches for one."""
    commits = []

    async def _commit():
        commits.append(True)
        await db.flush()

    async def _fails(*args, **kwargs):
        raise RuntimeError("no session today")

    monkeypatch.setattr(db, "commit", _commit)
    monkeypatch.setattr(session_service, "create_session", _fails)
    with pytest.raises(RuntimeError, match="no session today"):
        await campaign_service.create_campaign(
            db,
            gm_user,
            CampaignCreate(name="One Night", one_shot={"when_text": "Saturday"}),
        )
    assert commits == []
