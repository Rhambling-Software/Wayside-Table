"""Tests for multiple characters per player (#330).

Covers the character CRUD sub-resource under a campaign member, the legacy
single-character PATCH endpoint (which now routes onto the active character),
the per-session character override endpoint, and the `character_names`
model property the speaker legend reads from.

Only one authenticated client fixture (`gm_client` / `player_client`) is used
per test: both patch the SAME `app.dependency_overrides` entries, so mixing
them in one test would make every request run as whichever fixture happened
to be torn up last, not whichever client variable the call looks like it uses.
"""

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember
from app.models.campaign_character import SessionCharacterOverride
from app.models.session import Session
from app.models.user import User
from app.services import campaign_character_service


async def _get_member(client: AsyncClient, campaign_id, user_id) -> dict:
    resp = await client.get(f"/api/campaigns/{campaign_id}/members")
    assert resp.status_code == 200
    for m in resp.json():
        if m["user_id"] == str(user_id):
            return m
    raise AssertionError(f"member {user_id} not found in response")


# ── Single-character parity ─────────────────────────────────────────────────────


async def test_one_character_behaves_exactly_as_before(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}/characters",
        json={"name": "Kira", "pronouns": "she/her"},
    )
    assert resp.status_code == 201
    character = resp.json()
    assert character["is_active"] is True

    member = await _get_member(gm_client, campaign_with_player.id, player_user.id)
    assert member["character_name"] == "Kira"
    assert member["character_pronouns"] == "she/her"
    assert len(member["characters"]) == 1
    assert member["characters"][0]["name"] == "Kira"


# ── Adding a second character ───────────────────────────────────────────────────


async def test_adding_second_character_does_not_change_active(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
):
    base = (
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}/characters"
    )

    resp = await gm_client.post(base, json={"name": "Kira"})
    assert resp.status_code == 201

    resp = await gm_client.post(base, json={"name": "Sidekick"})
    assert resp.status_code == 201
    assert resp.json()["is_active"] is False

    member = await _get_member(gm_client, campaign_with_player.id, player_user.id)
    assert member["character_name"] == "Kira"
    assert len(member["characters"]) == 2


async def test_activating_second_character_flips_active(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
):
    base = (
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}/characters"
    )
    kira = (await gm_client.post(base, json={"name": "Kira"})).json()
    sidekick = (await gm_client.post(base, json={"name": "Sidekick"})).json()

    resp = await gm_client.post(f"{base}/{sidekick['id']}/activate")
    assert resp.status_code == 200
    assert resp.json()["is_active"] is True

    member = await _get_member(gm_client, campaign_with_player.id, player_user.id)
    assert member["character_name"] == "Sidekick"
    actives = [c for c in member["characters"] if c["is_active"]]
    assert len(actives) == 1
    assert actives[0]["id"] == sidekick["id"]
    assert kira["name"] == "Kira"  # sanity: kira still exists in the fixture


async def test_deleting_active_character_promotes_another(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
):
    base = (
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}/characters"
    )
    kira = (await gm_client.post(base, json={"name": "Kira"})).json()
    sidekick = (await gm_client.post(base, json={"name": "Sidekick"})).json()
    await gm_client.post(f"{base}/{sidekick['id']}/activate")

    resp = await gm_client.delete(f"{base}/{sidekick['id']}")
    assert resp.status_code == 204

    member = await _get_member(gm_client, campaign_with_player.id, player_user.id)
    assert member["character_name"] == "Kira"
    assert len(member["characters"]) == 1
    assert kira["name"] == "Kira"


async def test_deleting_last_character_leaves_no_active_character(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
):
    base = (
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}/characters"
    )
    kira = (await gm_client.post(base, json={"name": "Kira"})).json()

    resp = await gm_client.delete(f"{base}/{kira['id']}")
    assert resp.status_code == 204

    member = await _get_member(gm_client, campaign_with_player.id, player_user.id)
    assert member["character_name"] is None
    assert member["characters"] == []


async def test_duplicate_character_name_rejected(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
):
    base = (
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}/characters"
    )
    resp = await gm_client.post(base, json={"name": "Kira"})
    assert resp.status_code == 201

    resp = await gm_client.post(base, json={"name": "kira"})  # case-insensitive
    assert resp.status_code == 400


# ── Legacy single-character PATCH endpoint ──────────────────────────────────────


async def test_legacy_member_patch_creates_updates_and_clears_active_character(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
):
    url = f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}"

    resp = await gm_client.patch(url, json={"character_name": "Aria"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["character_name"] == "Aria"
    assert len(data["characters"]) == 1

    resp = await gm_client.patch(url, json={"character_name": "Aria Prime"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["character_name"] == "Aria Prime"
    assert len(data["characters"]) == 1  # updated in place, not a new character

    resp = await gm_client.patch(url, json={"character_name": ""})
    assert resp.status_code == 200
    data = resp.json()
    assert data["character_name"] is None
    assert data["characters"] == []


# ── Authorisation ────────────────────────────────────────────────────────────────


async def test_player_can_manage_own_characters(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
):
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}/characters",
        json={"name": "Kira"},
    )
    assert resp.status_code == 201


async def test_different_player_cannot_manage_anothers_characters(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
):
    """`player_client` is a plain player (not the GM), acting on gm_user's characters."""
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/members/{gm_user.id}/characters",
        json={"name": "Not Yours"},
    )
    assert resp.status_code == 403


# ── Session character overrides ─────────────────────────────────────────────────


async def test_session_character_override_requires_gm(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    player_user: User,
    db: AsyncSession,
):
    character = await campaign_character_service.create_character(
        db, campaign_with_player.id, player_user.id, name="Kira"
    )
    await db.commit()

    resp = await player_client.put(
        f"/api/sessions/{confirmed_session.id}"
        f"/character-overrides/{player_user.id}",
        json={"character_id": str(character.id)},
    )
    assert resp.status_code == 403


async def test_session_character_override_set_and_clear(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    player_user: User,
    db: AsyncSession,
):
    character = await campaign_character_service.create_character(
        db, campaign_with_player.id, player_user.id, name="Kira"
    )
    await db.commit()

    override_url = (
        f"/api/sessions/{confirmed_session.id}" f"/character-overrides/{player_user.id}"
    )

    resp = await gm_client.put(override_url, json={"character_id": str(character.id)})
    assert resp.status_code == 204

    override = await db.get(
        SessionCharacterOverride, (confirmed_session.id, player_user.id)
    )
    assert override is not None
    assert override.character_id == character.id

    resp = await gm_client.put(override_url, json={"character_id": None})
    assert resp.status_code == 204

    override = await db.get(
        SessionCharacterOverride, (confirmed_session.id, player_user.id)
    )
    assert override is None


async def test_session_character_pins_are_read_back(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    player_user: User,
    db: AsyncSession,
):
    """The read the pin never had (#730, IS-236): who each member played here,
    whether that is a pin, and what they could be pinned to."""
    first = await campaign_character_service.create_character(
        db, campaign_with_player.id, player_user.id, name="Wren Halloway"
    )
    second = await campaign_character_service.create_character(
        db,
        campaign_with_player.id,
        player_user.id,
        name="Corvin Ash",
        pronouns="he/him",
    )
    await db.commit()
    url = f"/api/sessions/{confirmed_session.id}/character-overrides"

    # Nothing pinned: the session is attributed to the active character.
    resp = await gm_client.get(url)
    assert resp.status_code == 200
    rows = {row["user_id"]: row for row in resp.json()}
    mine = rows[str(player_user.id)]
    assert mine["character_id"] == str(first.id)
    assert mine["pinned"] is False
    assert [c["name"] for c in mine["characters"]] == ["Wren Halloway", "Corvin Ash"]
    assert mine["characters"][0]["is_active"] is True
    assert mine["characters"][1]["pronouns"] == "he/him"

    # Pinned to the second: read back as the pin, whatever is active.
    resp = await gm_client.put(
        f"{url}/{player_user.id}", json={"character_id": str(second.id)}
    )
    assert resp.status_code == 204
    rows = {row["user_id"]: row for row in (await gm_client.get(url)).json()}
    assert rows[str(player_user.id)]["character_id"] == str(second.id)
    assert rows[str(player_user.id)]["pinned"] is True

    # A member with no character in the campaign is not listed at all.
    assert all(row["characters"] for row in rows.values())


async def test_session_character_pins_are_the_gms(
    player_client: AsyncClient,
    confirmed_session: Session,
):
    resp = await player_client.get(
        f"/api/sessions/{confirmed_session.id}/character-overrides"
    )
    assert resp.status_code == 403


# ── character_names property ────────────────────────────────────────────────────


async def test_character_names_lists_all_characters_active_first(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    db: AsyncSession,
):
    base = (
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}/characters"
    )
    await gm_client.post(base, json={"name": "Aria"})
    sidekick = (await gm_client.post(base, json={"name": "Ember"})).json()
    await gm_client.post(f"{base}/{sidekick['id']}/activate")

    member = await db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_with_player.id,
            CampaignMember.user_id == player_user.id,
        )
    )
    await db.refresh(member, ["characters"])
    assert member.character_names == ["Ember", "Aria"]


# ── The permission boundary #330 had to carry across (both directions) ────────


async def test_a_gm_may_not_write_another_players_sheet_url_or_notes(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    db: AsyncSession,
):
    """Assigning who someone plays is a table decision. Editing their sheet
    notes is not — and the pre-#330 member PATCH enforced exactly that split.

    Moving characters onto their own endpoints is precisely when a rule like
    this gets dropped, because only half of it is obvious from the new code.
    """
    character = await campaign_character_service.create_character(
        db,
        campaign_with_player.id,
        player_user.id,
        name="Kira",
        sheet_url="https://player-chose-this.example",
        sheet_notes="my private notes",
    )
    await db.commit()

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}"
        f"/characters/{character.id}",
        json={
            "name": "Kira the Bold",
            "sheet_url": "https://gm-overwrote-it.example",
            "sheet_notes": "gm edited this",
        },
    )
    assert resp.status_code == 200

    body = resp.json()
    assert body["name"] == "Kira the Bold", "a GM may still rename the character"
    assert body["sheet_url"] == "https://player-chose-this.example"
    assert body["sheet_notes"] == "my private notes"


async def test_a_player_may_write_their_own_sheet_fields(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    db: AsyncSession,
):
    character = await campaign_character_service.create_character(
        db, campaign_with_player.id, player_user.id, name="Kira"
    )
    await db.commit()

    resp = await player_client.patch(
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}"
        f"/characters/{character.id}",
        json={"sheet_url": "https://mine.example", "sheet_notes": "notes"},
    )
    assert resp.status_code == 200
    assert resp.json()["sheet_url"] == "https://mine.example"
    assert resp.json()["sheet_notes"] == "notes"


async def test_a_gm_adding_a_character_for_someone_else_sets_no_sheet_fields(
    gm_client: AsyncClient, campaign_with_player: Campaign, player_user: User
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}/characters",
        json={
            "name": "Brenna",
            "sheet_url": "https://gm-set-this.example",
            "sheet_notes": "gm notes",
        },
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["name"] == "Brenna"
    assert resp.json()["sheet_url"] is None
    assert resp.json()["sheet_notes"] is None
