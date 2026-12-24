"""Tests for campaign CRUD, membership management, lore, and milestones."""

import io
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.campaign_invite import CampaignInvite
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryAlias,
    LoreEntryOwner,
    LoreEntryOwnerRole,
    LoreRelationship,
    LoreType,
)
from app.models.lore_entry_version import LoreEntryVersion
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_note import NOTE_GM, NOTE_MINE, NOTE_TABLE, SessionNote
from app.models.user import User
from app.services import wiki_text
from tests.import_answer import import_answer


# ── List campaigns ─────────────────────────────────────────────────────────────


async def test_list_campaigns_empty(
    gm_client: AsyncClient, gm_user: User, db: AsyncSession
):
    resp = await gm_client.get("/api/campaigns")
    assert resp.status_code == 200
    assert resp.json() == []


async def test_list_campaigns_returns_members_campaigns(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.get("/api/campaigns")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["name"] == "Test Campaign"


async def test_list_campaigns_says_the_owner_owns_it(
    gm_client: AsyncClient, campaign: Campaign
):
    """The list row says whether the caller owns the campaign (D93).

    The shell's Contents reads this row, and Settings' Ownership and Archive
    sections are the owner's whatever role they hold (#644).
    """
    resp = await gm_client.get("/api/campaigns")
    assert resp.status_code == 200
    assert resp.json()[0]["is_owner"] is True


async def test_list_campaigns_owner_who_only_plays_is_still_the_owner(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    db: AsyncSession,
):
    """A player who owns the game is told so; the role alone would say no."""
    campaign_with_player.owner_id = player_user.id
    await db.flush()

    resp = await player_client.get("/api/campaigns")
    assert resp.status_code == 200
    row = resp.json()[0]
    assert row["my_role"] == "player"
    assert row["is_owner"] is True


async def test_list_campaigns_plain_player_is_not_the_owner(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.get("/api/campaigns")
    assert resp.status_code == 200
    row = resp.json()[0]
    assert row["my_role"] == "player"
    assert row["is_owner"] is False


async def test_list_campaigns_requires_auth(anon_client: AsyncClient):
    resp = await anon_client.get("/api/campaigns")
    assert resp.status_code == 401


async def test_list_campaigns_shows_resolved_game_system(
    gm_client: AsyncClient, campaign: Campaign, game_systems: dict, db: AsyncSession
):
    """CampaignSummary resolves the linked system's short_name (#133)."""
    campaign.game_system_id = game_systems["pf2e"].id
    await db.flush()

    resp = await gm_client.get("/api/campaigns")
    assert resp.status_code == 200
    data = resp.json()[0]
    assert data["game_system"] == "PF2e"
    assert data["game_system_ref"]["key"] == "pf2e"


# ── Create campaign ────────────────────────────────────────────────────────────


async def test_create_campaign(gm_client: AsyncClient):
    resp = await gm_client.post(
        "/api/campaigns",
        json={"name": "New Campaign", "game_system": "Pathfinder"},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "New Campaign"
    assert data["game_system"] == "Pathfinder"


async def test_create_campaign_creator_becomes_gm(
    gm_client: AsyncClient, gm_user: User, db: AsyncSession
):
    resp = await gm_client.post("/api/campaigns", json={"name": "GM Test"})
    assert resp.status_code == 201
    campaign_id = resp.json()["id"]

    from sqlalchemy import select

    member = await db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == gm_user.id,
        )
    )
    assert member is not None
    assert member.role == MemberRole.gm


async def test_create_campaign_requires_auth(anon_client: AsyncClient):
    resp = await anon_client.post("/api/campaigns", json={"name": "Nope"})
    assert resp.status_code == 401


async def test_create_campaign_accepts_four_reminder_offsets(gm_client: AsyncClient):
    offsets = [10080, 1440, 60, 15]
    resp = await gm_client.post(
        "/api/campaigns",
        json={"name": "Four Reminders", "reminder_offsets_minutes": offsets},
    )
    assert resp.status_code == 201
    assert resp.json()["reminder_offsets_minutes"] == offsets


async def test_create_campaign_rejects_more_than_four_reminder_offsets(
    gm_client: AsyncClient,
):
    resp = await gm_client.post(
        "/api/campaigns",
        json={
            "name": "Too Many Reminders",
            "reminder_offsets_minutes": [10080, 1440, 60, 15, 5],
        },
    )
    assert resp.status_code == 422


async def test_a_reminder_is_at_most_thirty_days_ahead(gm_client: AsyncClient):
    """A number too large to be a time stopped every campaign's reminders (#1654)."""

    async def create(offset: int):
        return await gm_client.post(
            "/api/campaigns",
            json={"name": "Far Ahead", "reminder_offsets_minutes": [offset]},
        )

    assert (await create(30 * 24 * 60)).status_code == 201
    assert (await create(30 * 24 * 60 + 1)).status_code == 422


# ── Game system linkage (#133) ──────────────────────────────────────────────────


async def test_create_campaign_with_linked_game_system(
    gm_client: AsyncClient, game_systems: dict
):
    resp = await gm_client.post(
        "/api/campaigns",
        json={
            "name": "Linked Campaign",
            "game_system_id": str(game_systems["dnd5e"].id),
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["game_system"] == "D&D 5e"
    assert data["game_system_ref"] == {
        "id": str(game_systems["dnd5e"].id),
        "key": "dnd5e",
        "name": "Dungeons & Dragons 5th Edition",
        "short_name": "D&D 5e",
    }


async def test_create_campaign_with_invalid_game_system_id_rejected(
    gm_client: AsyncClient,
):
    import uuid

    resp = await gm_client.post(
        "/api/campaigns",
        json={"name": "Bad Link", "game_system_id": str(uuid.uuid4())},
    )
    assert resp.status_code == 400


async def test_create_campaign_with_inactive_game_system_id_rejected(
    gm_client: AsyncClient, game_systems: dict, db: AsyncSession
):
    game_systems["pf2e"].is_active = False
    await db.flush()

    resp = await gm_client.post(
        "/api/campaigns",
        json={
            "name": "Inactive Link",
            "game_system_id": str(game_systems["pf2e"].id),
        },
    )
    assert resp.status_code == 400


async def test_create_campaign_free_text_only_has_null_ref(gm_client: AsyncClient):
    """A campaign with only the legacy free-text field is unaffected by #133."""
    resp = await gm_client.post(
        "/api/campaigns",
        json={"name": "Free Text Campaign", "game_system": "Homebrew"},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["game_system"] == "Homebrew"
    assert data["game_system_ref"] is None


# ── Get campaign ───────────────────────────────────────────────────────────────


async def test_get_campaign(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}")
    assert resp.status_code == 200
    assert resp.json()["id"] == str(campaign.id)


async def test_get_campaign_404(gm_client: AsyncClient):
    import uuid

    resp = await gm_client.get(f"/api/campaigns/{uuid.uuid4()}")
    assert resp.status_code == 403  # not a member → 403 before 404


async def test_get_campaign_non_member_forbidden(
    player_client: AsyncClient, campaign: Campaign
):
    resp = await player_client.get(f"/api/campaigns/{campaign.id}")
    assert resp.status_code == 403


# ── Get campaign — GM-only fields (#671) ───────────────────────────────────────


_WEBHOOK = "https://discord.com/api/webhooks/123456789012345678/s3cr3t"
_GUILD_ID = "700000000000000001"
_CHANNEL_ID = "700000000000000002"
_DELIVERY_STATUS = {
    "state": "failing",
    "reason": "forbidden",
    "channel_id": _CHANNEL_ID,
    "event_type": "session_reminder",
    "at": "2026-09-01T12:00:00+00:00",
    "message": "The bot is not allowed to post in that channel.",
}


async def _wire_up_discord_and_sharing(db: AsyncSession, campaign: Campaign) -> None:
    """Give *campaign* every field #671 redacts, plus the one it must not."""
    campaign.discord_webhook_url = _WEBHOOK
    campaign.guild_id = _GUILD_ID
    campaign.notification_channel_id = _CHANNEL_ID
    campaign.analytics_share_token = "share-me-not"
    campaign.discord_delivery_status = _DELIVERY_STATUS
    await db.flush()


async def test_get_campaign_hides_gm_only_fields_from_a_player(
    player_client: AsyncClient, campaign_with_player: Campaign, db: AsyncSession
):
    """A plain member must not be able to read the campaign's credentials (#671).

    The webhook URL is the one that matters: anyone holding it can post to the
    group's Discord as Quest Board, unauthenticated, with nothing tying the
    message back to them. The page never showed a player these — the Edit form
    is GM-gated — but the response carried them all the same.
    """
    await _wire_up_discord_and_sharing(db, campaign_with_player)

    resp = await player_client.get(f"/api/campaigns/{campaign_with_player.id}")

    assert resp.status_code == 200
    data = resp.json()
    assert data["discord_webhook_url"] is None
    assert data["analytics_share_token"] is None
    assert data["guild_id"] is None
    assert data["notification_channel_id"] is None
    # Neither credential may leak through the serialised body by any other
    # route either — a field, a nested dict, anywhere.
    for secret in (_WEBHOOK, "s3cr3t", "share-me-not", _GUILD_ID):
        assert secret not in resp.text
    # What a player does keep: that a public link to their own attendance
    # exists, and why the reminders stopped. `discord_delivery_status` is
    # member-visible on purpose (#369) and is left alone by #671 — note that it
    # legitimately names the channel it could not deliver to, which is why the
    # scan above does not look for the channel id.
    assert data["analytics_share_link_exists"] is True
    assert data["discord_delivery_status"] == _DELIVERY_STATUS


async def test_get_campaign_still_gives_the_gm_the_settings_fields(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    """The Edit Campaign form loads from this response, so a GM keeps all four (#671)."""
    await _wire_up_discord_and_sharing(db, campaign)

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}")

    assert resp.status_code == 200
    data = resp.json()
    assert data["discord_webhook_url"] == _WEBHOOK
    assert data["analytics_share_token"] == "share-me-not"
    assert data["guild_id"] == _GUILD_ID
    assert data["notification_channel_id"] == _CHANNEL_ID
    assert data["analytics_share_link_exists"] is True


# ── Update campaign ────────────────────────────────────────────────────────────


async def test_update_campaign(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"name": "Renamed Campaign", "game_system": "Call of Cthulhu"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["name"] == "Renamed Campaign"
    assert data["game_system"] == "Call of Cthulhu"


async def test_update_campaign_player_forbidden(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
):
    resp = await player_client.patch(
        f"/api/campaigns/{campaign_with_player.id}",
        json={"name": "Hacked"},
    )
    assert resp.status_code == 403


# ── Update campaign — game system linkage (#133) ────────────────────────────────


async def test_update_campaign_links_game_system(
    gm_client: AsyncClient, campaign: Campaign, game_systems: dict
):
    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"game_system_id": str(game_systems["pf2e"].id)},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["game_system"] == "PF2e"
    assert data["game_system_ref"]["key"] == "pf2e"


async def test_update_campaign_with_invalid_game_system_id_rejected(
    gm_client: AsyncClient, campaign: Campaign
):
    import uuid

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"game_system_id": str(uuid.uuid4())},
    )
    assert resp.status_code == 400
    # The campaign's free-text game_system (set by the `campaign` fixture) is
    # unchanged by the rejected update.
    get_resp = await gm_client.get(f"/api/campaigns/{campaign.id}")
    assert get_resp.json()["game_system"] == "D&D 5e"


async def test_update_campaign_with_inactive_game_system_id_rejected(
    gm_client: AsyncClient, campaign: Campaign, game_systems: dict, db: AsyncSession
):
    game_systems["generic"].is_active = False
    await db.flush()

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"game_system_id": str(game_systems["generic"].id)},
    )
    assert resp.status_code == 400


async def test_update_campaign_unlink_restores_free_text(
    gm_client: AsyncClient, campaign: Campaign, game_systems: dict
):
    """Linking then unlinking (game_system_id: null) never touches the
    free-text `game_system` column, so the display reverts to it (#133)."""
    link_resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"game_system_id": str(game_systems["pf2e"].id)},
    )
    assert link_resp.status_code == 200
    assert link_resp.json()["game_system"] == "PF2e"

    unlink_resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"game_system_id": None},
    )
    assert unlink_resp.status_code == 200
    data = unlink_resp.json()
    assert data["game_system_ref"] is None
    # The `campaign` fixture's free-text game_system is "D&D 5e".
    assert data["game_system"] == "D&D 5e"


async def test_update_campaign_without_touching_game_system_id_preserves_link(
    gm_client: AsyncClient, campaign: Campaign, game_systems: dict
):
    """A PATCH that omits game_system_id must not silently unlink (#133)."""
    link_resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"game_system_id": str(game_systems["dnd5e"].id)},
    )
    assert link_resp.status_code == 200

    rename_resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}",
        json={"name": "Renamed, Still Linked"},
    )
    assert rename_resp.status_code == 200
    data = rename_resp.json()
    assert data["name"] == "Renamed, Still Linked"
    assert data["game_system_ref"]["key"] == "dnd5e"
    assert data["game_system"] == "D&D 5e"


async def test_archive_campaign_marks_campaign_archived(
    gm_client: AsyncClient,
    campaign: Campaign,
):
    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/archive")
    assert resp.status_code == 200
    data = resp.json()
    assert data["is_archived"] is True
    assert data["archived_at"] is not None


async def test_the_owner_can_restore_their_archived_campaign(
    gm_client: AsyncClient,
    campaign: Campaign,
):
    """Un-archive was admin-only until #644; the owner has it now.

    `gm_user` owns the `campaign` fixture. That a GM who is *not* the owner is
    still refused is pinned in `test_campaign_ownership.py`.
    """
    await gm_client.post(f"/api/campaigns/{campaign.id}/archive")
    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/restore")
    assert resp.status_code == 200
    assert resp.json()["is_archived"] is False


async def test_admin_can_restore_archived_campaign(
    admin_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
):
    campaign.is_archived = True
    campaign.archived_at = datetime.now(timezone.utc)
    await db.flush()

    resp = await admin_client.post(f"/api/campaigns/{campaign.id}/restore")
    assert resp.status_code == 200
    data = resp.json()
    assert data["is_archived"] is False
    assert data["archived_at"] is None


# ── Delete campaign ────────────────────────────────────────────────────────────


async def test_delete_campaign(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    """Still a 204, but a trash rather than a cascade now (#405)."""
    resp = await gm_client.delete(
        f"/api/campaigns/{campaign.id}", params={"confirm_name": campaign.name}
    )
    assert resp.status_code == 204

    # The row survives — this is the whole point of the change. It used to be
    # gone, along with every session and wiki entry under it.
    await db.refresh(campaign)
    assert campaign.deleted_at is not None


async def test_delete_campaign_player_forbidden(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
):
    resp = await player_client.delete(f"/api/campaigns/{campaign_with_player.id}")
    assert resp.status_code == 403


# ── Join campaign ──────────────────────────────────────────────────────────────


async def test_join_campaign_by_invite_code(
    player_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
):
    # Seed the invite directly to avoid multi-client auth override conflict
    db.add(CampaignInvite(campaign_id=campaign.id, code="TESTJOIN8"))
    await db.flush()

    resp = await player_client.post(
        "/api/campaigns/join", json={"invite_code": "TESTJOIN8"}
    )
    assert resp.status_code == 200
    assert resp.json() == {
        "outcome": "joined",
        "campaign_id": str(campaign.id),
        "campaign_name": campaign.name,
    }


async def test_join_campaign_invalid_code(player_client: AsyncClient):
    resp = await player_client.post(
        "/api/campaigns/join", json={"invite_code": "BADCODE"}
    )
    assert resp.status_code == 400


async def test_join_campaign_rejects_archived_campaign(
    player_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
):
    db.add(CampaignInvite(campaign_id=campaign.id, code="ARCHIVE01"))
    campaign.is_archived = True
    await db.flush()

    resp = await player_client.post(
        "/api/campaigns/join", json={"invite_code": "ARCHIVE01"}
    )
    assert resp.status_code == 400
    # The generic dead-invite answer (#643), not "archived": a link holder is
    # told nothing about a campaign the link no longer opens.
    assert "no longer valid" in resp.json()["detail"]


# ── Members ────────────────────────────────────────────────────────────────────


async def test_list_members(
    gm_client: AsyncClient, campaign_with_player: Campaign, player_user: User
):
    resp = await gm_client.get(f"/api/campaigns/{campaign_with_player.id}/members")
    assert resp.status_code == 200
    members = resp.json()
    assert len(members) == 2
    roles = {m["role"] for m in members}
    assert roles == {"gm", "player"}


async def _third_member(db: AsyncSession, campaign: Campaign) -> User:
    third = User(
        oidc_sub=f"third-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Third Player",
        email="third@test.example",
        is_admin=False,
    )
    db.add(third)
    await db.flush()
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=third.id, role=MemberRole.player
        )
    )
    await db.flush()
    return third


async def test_a_players_member_list_has_only_their_own_email(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    """#677 (D275): another member's address is the GM's to read."""
    third = await _third_member(db, campaign_with_player)

    resp = await player_client.get(f"/api/campaigns/{campaign_with_player.id}/members")

    assert resp.status_code == 200
    by_id = {m["user_id"]: m for m in resp.json()}
    assert by_id[str(player_user.id)]["email"] == "player@test.example"
    assert by_id[str(gm_user.id)]["email"] is None
    assert by_id[str(third.id)]["email"] is None
    assert "@test.example" not in resp.text.replace("player@test.example", "")


async def test_a_gms_member_list_has_every_email(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    third = await _third_member(db, campaign_with_player)

    resp = await gm_client.get(f"/api/campaigns/{campaign_with_player.id}/members")

    assert resp.status_code == 200
    by_id = {m["user_id"]: m["email"] for m in resp.json()}
    assert by_id == {
        str(gm_user.id): "gm@test.example",
        str(player_user.id): "player@test.example",
        str(third.id): "third@test.example",
    }


async def test_a_gms_page_of_members_still_has_every_email(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
):
    """The GM check is its own query, not read off the page: a page that does
    not contain the GM must not lose the addresses."""
    await _third_member(db, campaign_with_player)

    resp = await gm_client.get(
        f"/api/campaigns/{campaign_with_player.id}/members?limit=1&offset=1"
    )

    assert resp.status_code == 200
    assert len(resp.json()) == 1
    assert resp.json()[0]["email"]


async def test_an_owner_who_only_plays_reads_every_email(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    """#677 (D285, amending D275): the owner manages who is in the campaign,
    so the owner reads the addresses too, whatever their role."""
    third = await _third_member(db, campaign_with_player)
    campaign_with_player.owner_id = player_user.id
    await db.flush()

    resp = await player_client.get(f"/api/campaigns/{campaign_with_player.id}/members")

    assert resp.status_code == 200
    by_id = {m["user_id"]: m["email"] for m in resp.json()}
    assert by_id == {
        str(gm_user.id): "gm@test.example",
        str(player_user.id): "player@test.example",
        str(third.id): "third@test.example",
    }


async def test_a_player_who_is_not_the_owner_reads_only_their_own_email(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    third = await _third_member(db, campaign_with_player)
    # Someone else owns it (the GM), not the reader.
    assert campaign_with_player.owner_id == gm_user.id

    resp = await player_client.get(f"/api/campaigns/{campaign_with_player.id}/members")

    by_id = {m["user_id"]: m["email"] for m in resp.json()}
    assert by_id[str(player_user.id)] == "player@test.example"
    assert by_id[str(gm_user.id)] is None
    assert by_id[str(third.id)] is None


async def test_a_former_owner_who_plays_no_longer_reads_other_emails(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    """Ownership is read at the time of the request: once it is transferred
    away, the address goes with it."""
    campaign_with_player.owner_id = player_user.id
    await db.flush()
    campaign_with_player.owner_id = gm_user.id
    await db.flush()

    resp = await player_client.get(f"/api/campaigns/{campaign_with_player.id}/members")

    by_id = {m["user_id"]: m["email"] for m in resp.json()}
    assert by_id[str(player_user.id)] == "player@test.example"
    assert by_id[str(gm_user.id)] is None


async def test_a_players_own_record_update_returns_their_own_email_only(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
):
    resp = await player_client.patch(
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}",
        json={"character_name": "Vex"},
    )

    assert resp.status_code == 200
    assert resp.json()["email"] == "player@test.example"


async def test_adding_a_member_returns_their_email_to_the_gm(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    player_user: User,
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/members", json={"user_id": str(player_user.id)}
    )

    assert resp.status_code == 201
    assert resp.json()["email"] == "player@test.example"


async def test_list_members_carries_the_persons_own_pronouns(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    player_user: User,
):
    """`IS-230`, #653: the *person's* pronouns, beside their name.

    Members & characters draws the person and the character on separate lines,
    each with its own pronouns, and the whole point of the page is that one can
    never be read as the other. The character's have always been on the wire;
    the person's were not, so the page had nothing to print but the
    character's — which is precisely the mistake the page exists to prevent.
    """
    player_user.pronouns = "she/her"
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign_with_player.id}/members")

    assert resp.status_code == 200
    by_id = {m["user_id"]: m for m in resp.json()}
    assert by_id[str(player_user.id)]["pronouns"] == "she/her"


async def test_list_members_says_nothing_when_a_person_has_not_said(
    gm_client: AsyncClient, campaign_with_player: Campaign, player_user: User
):
    """Null, never a guess: nothing is inferred from a display name, and the
    character's pronouns are not borrowed for the person."""
    resp = await gm_client.get(f"/api/campaigns/{campaign_with_player.id}/members")

    assert resp.status_code == 200
    assert {m["pronouns"] for m in resp.json()} == {None}


async def test_remove_member(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
):
    resp = await gm_client.delete(
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}"
    )
    assert resp.status_code == 204


async def test_remove_member_player_forbidden(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
):
    resp = await player_client.delete(
        f"/api/campaigns/{campaign_with_player.id}/members/{gm_user.id}"
    )
    assert resp.status_code == 403


async def test_leave_campaign(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.delete(
        f"/api/campaigns/{campaign_with_player.id}/members/me"
    )
    assert resp.status_code == 204


# -- Session search ------------------------------------------------------------


async def test_session_search_finds_summaries_for_members(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    session = Session(
        campaign_id=campaign_with_player.id,
        title="Moonlit Ambush",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime(2026, 5, 1, 1, 0, tzinfo=timezone.utc),
        created_by=gm_user.id,
        summary="The party survived a moonlit ambush outside the old keep.",
        transcript="The table discussed supplies and marching order.",
    )
    db.add(session)
    await db.flush()

    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/search?q=moonlit"
    )

    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["session_id"] == str(session.id)
    assert data[0]["session_title"] == "Moonlit Ambush"
    assert "@@QB_HIT_START@@" in data[0]["snippet"]


async def test_session_search_transcripts_are_gm_only(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    session = Session(
        campaign_id=campaign_with_player.id,
        title="Hidden Vault",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime(2026, 5, 2, 1, 0, tzinfo=timezone.utc),
        created_by=gm_user.id,
        summary="The party regrouped in town.",
        transcript="The GM described an obsidian reliquary beneath the chapel.",
    )
    db.add(session)
    await db.flush()

    gm_no_transcript = await gm_client.get(
        f"/api/campaigns/{campaign_with_player.id}/search?q=obsidian"
    )
    assert gm_no_transcript.status_code == 200
    assert gm_no_transcript.json() == []

    gm_with_transcript = await gm_client.get(
        f"/api/campaigns/{campaign_with_player.id}/search?q=obsidian&include_transcripts=true"
    )
    assert gm_with_transcript.status_code == 200
    assert [row["session_id"] for row in gm_with_transcript.json()] == [str(session.id)]


async def test_session_search_transcripts_are_hidden_from_players(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    session = Session(
        campaign_id=campaign_with_player.id,
        title="Hidden Vault",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime(2026, 5, 2, 1, 0, tzinfo=timezone.utc),
        created_by=gm_user.id,
        summary="The party regrouped in town.",
        transcript="The GM described an obsidian reliquary beneath the chapel.",
    )
    db.add(session)
    await db.flush()

    player_with_transcript = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/search?q=obsidian&include_transcripts=true"
    )
    assert player_with_transcript.status_code == 200
    assert player_with_transcript.json() == []


async def test_session_search_non_member_forbidden(
    player_client: AsyncClient,
    campaign: Campaign,
):
    resp = await player_client.get(f"/api/campaigns/{campaign.id}/search?q=moonlit")

    assert resp.status_code == 403


# ── Milestones ─────────────────────────────────────────────────────────────────


async def test_create_milestone(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/milestones",
        json={"title": "First Session", "description": "We started!"},
    )
    assert resp.status_code == 201
    assert resp.json()["title"] == "First Session"


async def test_create_milestone_player_forbidden(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/milestones",
        json={"title": "Nope"},
    )
    assert resp.status_code == 403


async def test_list_milestones(gm_client: AsyncClient, campaign: Campaign):
    await gm_client.post(
        f"/api/campaigns/{campaign.id}/milestones",
        json={"title": "Milestone 1"},
    )
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/milestones")
    assert resp.status_code == 200
    assert len(resp.json()) == 1


async def test_delete_milestone(gm_client: AsyncClient, campaign: Campaign):
    create = await gm_client.post(
        f"/api/campaigns/{campaign.id}/milestones",
        json={"title": "To Delete"},
    )
    milestone_id = create.json()["id"]
    resp = await gm_client.delete(
        f"/api/campaigns/{campaign.id}/milestones/{milestone_id}"
    )
    assert resp.status_code == 204


async def test_list_milestones_includes_generated_recurring_npc_entry(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
    gm_user: User,
):
    from app.models.npc import NPC, NPCAppearance
    from app.models.session import Session, SchedulingMode, SessionStatus
    from datetime import datetime, timedelta, timezone

    second_session = Session(
        campaign_id=campaign.id,
        title="Later Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=10),
        created_by=gm_user.id,
    )
    db.add(second_session)
    await db.flush()

    npc = NPC(
        campaign_id=campaign.id,
        created_by=gm_user.id,
        name="Captain Mire",
        tags=["ally"],
    )
    db.add(npc)
    await db.flush()
    db.add(NPCAppearance(npc_id=npc.id, session_id=confirmed_session.id))
    db.add(NPCAppearance(npc_id=npc.id, session_id=second_session.id))
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/milestones")
    assert resp.status_code == 200
    data = resp.json()
    generated = [m for m in data if m.get("generated")]
    assert len(generated) == 1
    assert generated[0]["title"] == "Captain Mire reappeared"
    assert generated[0]["source_npc_id"] == str(npc.id)


async def test_list_milestones_emits_each_reappearance(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
    gm_user: User,
):
    from app.models.npc import NPC, NPCAppearance
    from app.models.session import Session, SchedulingMode, SessionStatus
    from datetime import datetime, timedelta, timezone

    second_session = Session(
        campaign_id=campaign.id,
        title="Second Return",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=10),
        created_by=gm_user.id,
    )
    third_session = Session(
        campaign_id=campaign.id,
        title="Third Return",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=15),
        created_by=gm_user.id,
    )
    db.add(second_session)
    db.add(third_session)
    await db.flush()

    npc = NPC(
        campaign_id=campaign.id,
        created_by=gm_user.id,
        name="Captain Mire",
        tags=["ally"],
    )
    db.add(npc)
    await db.flush()
    db.add(NPCAppearance(npc_id=npc.id, session_id=confirmed_session.id))
    db.add(NPCAppearance(npc_id=npc.id, session_id=second_session.id))
    db.add(NPCAppearance(npc_id=npc.id, session_id=third_session.id))
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/milestones")
    assert resp.status_code == 200
    generated = [m for m in resp.json() if m.get("generated")]
    assert len(generated) == 2
    assert {m["session_id"] for m in generated} == {
        str(second_session.id),
        str(third_session.id),
    }


# ── Lore entries ───────────────────────────────────────────────────────────────


async def test_create_lore_entry(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore",
        json={"entry_type": "settlement", "title": "The Tavern", "body": "A cozy inn."},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["title"] == "The Tavern"
    assert data["entry_type"] == "settlement"


async def test_create_lore_invalid_type(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore",
        json={"entry_type": "dragon", "title": "Oops", "body": "Bad type."},
    )
    assert resp.status_code == 422


async def test_list_lore_entries(
    campaign_with_player: Campaign, player_client: AsyncClient, db: AsyncSession
):
    from app.models.lore_entry import LoreEntry, LoreType

    db.add(
        LoreEntry(
            campaign_id=campaign_with_player.id,
            entry_type=LoreType.npc,
            title="Elara",
            body="An elf.",
        )
    )
    await db.flush()

    resp = await player_client.get(f"/api/campaigns/{campaign_with_player.id}/lore")
    assert resp.status_code == 200
    assert len(resp.json()) == 1


async def test_gm_setting_character_creates_linked_player_character_entry(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    db: AsyncSession,
):
    resp = await gm_client.patch(
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}",
        json={"character_name": "Zara", "character_pronouns": "she/her"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["character_name"] == "Zara"
    assert data["character_lore_entry_id"] is not None

    entry = await db.get(LoreEntry, data["character_lore_entry_id"])
    assert entry is not None
    assert entry.entry_type == LoreType.player_character
    assert entry.title == "Zara"
    assert entry.pronouns == "she/her"

    owner = await db.scalar(
        select(LoreEntryOwner).where(
            LoreEntryOwner.lore_entry_id == entry.id,
            LoreEntryOwner.user_id == player_user.id,
        )
    )
    assert owner is not None
    assert owner.owner_role == LoreEntryOwnerRole.primary


async def test_gm_can_explicitly_link_member_to_existing_player_character_entry(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    db: AsyncSession,
):
    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Zara",
        pronouns="she/her",
        body="Existing page",
    )
    db.add(entry)
    await db.flush()

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}",
        json={
            "character_name": "Zara",
            "character_pronouns": "she/her",
            "character_lore_entry_id": str(entry.id),
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["character_lore_entry_id"] == str(entry.id)

    owner = await db.scalar(
        select(LoreEntryOwner).where(
            LoreEntryOwner.lore_entry_id == entry.id,
            LoreEntryOwner.user_id == player_user.id,
        )
    )
    assert owner is not None
    assert owner.owner_role == LoreEntryOwnerRole.primary


async def test_gm_cannot_link_member_to_non_player_character_entry(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    db: AsyncSession,
):
    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.npc,
        title="Not A PC",
        body="NPC page",
    )
    db.add(entry)
    await db.flush()

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}",
        json={
            "character_name": "Zara",
            "character_lore_entry_id": str(entry.id),
        },
    )
    assert resp.status_code == 422


async def test_primary_owner_can_edit_player_character_private_notes(
    campaign_with_player: Campaign,
    player_client: AsyncClient,
    player_user: User,
    db: AsyncSession,
):
    # Since lane 8 the private notes are a block at the foot of the text, for
    # the primary owner (8a1b2c3d4e5f's shape).
    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Zara",
        pronouns="she/her",
        body=wiki_text.compose_legacy(
            None, "Old body", "Old secret", ":::for @Test Player"
        ),
    )
    db.add(entry)
    await db.flush()
    db.add(
        LoreEntryOwner(
            lore_entry_id=entry.id,
            user_id=player_user.id,
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()

    resp = await player_client.patch(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}",
        json={"body": "New body", "player_private_notes": "New secret"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["body"] == "New body"
    assert data["player_private_notes"] == "New secret"
    assert data["can_edit"] is True
    assert data["can_view_private_notes"] is True
    assert data["viewer_owner_role"] == "primary"

    await db.refresh(entry)
    assert entry.body == "New body\n\n:::for @Test Player\nNew secret\n:::"


async def test_renaming_player_character_creates_alias(
    campaign_with_player: Campaign,
    player_client: AsyncClient,
    player_user: User,
    db: AsyncSession,
):
    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Zara Vale",
        body="A wandering captain.",
    )
    db.add(entry)
    await db.flush()
    db.add(
        LoreEntryOwner(
            lore_entry_id=entry.id,
            user_id=player_user.id,
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()

    resp = await player_client.patch(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}",
        json={"title": "Captain Zara"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["title"] == "Captain Zara"
    assert any(alias["alias"] == "Zara Vale" for alias in data["aliases"])

    aliases = (
        (
            await db.execute(
                select(LoreEntryAlias).where(LoreEntryAlias.lore_entry_id == entry.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(aliases) == 1
    assert aliases[0].alias == "Zara Vale"


async def test_primary_owner_can_update_player_character_structured_fields(
    campaign_with_player: Campaign,
    player_client: AsyncClient,
    player_user: User,
    db: AsyncSession,
):
    session = Session(
        campaign_id=campaign_with_player.id,
        title="Promotion Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        created_by=player_user.id,
    )
    db.add(session)
    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Captain Zara",
        body="A wandering captain.",
    )
    db.add(entry)
    await db.flush()
    db.add(
        LoreEntryOwner(
            lore_entry_id=entry.id,
            user_id=player_user.id,
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()

    resp = await player_client.patch(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}",
        json={
            "sidebar_fields": [
                {
                    "label": "Rank",
                    "value": "Captain",
                    "start_session_id": str(session.id),
                }
            ],
            "timeline_events": [
                {
                    "title": "Promoted to captain",
                    "details": "Earned command after the harbor battle.",
                    "session_id": str(session.id),
                }
            ],
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["sidebar_fields"][0]["label"] == "Rank"
    assert data["sidebar_fields"][0]["value"] == "Captain"
    assert data["timeline_events"][0]["title"] == "Promoted to captain"

    await db.refresh(entry)
    assert entry.sidebar_fields[0]["label"] == "Rank"
    assert entry.timeline_events[0]["title"] == "Promoted to captain"


async def test_structured_fields_filter_visibility_for_players(
    campaign_with_player: Campaign,
    player_client: AsyncClient,
    gm_user: User,
    db: AsyncSession,
):
    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Captain Zara",
        body="A wandering captain.",
        created_by=gm_user.id,
        sidebar_fields=[
            {
                "id": "field-public",
                "label": "Rank",
                "value": "Captain",
                "visibility": "public",
            },
            {
                "id": "field-gm",
                "label": "Secret Patron",
                "value": "The Veil",
                "visibility": "gm",
            },
            {
                "id": "field-private",
                "label": "Private Vow",
                "value": "Find the heir",
                "visibility": "player_private",
            },
        ],
        timeline_events=[
            {"id": "event-public", "title": "Joined the crew", "visibility": "public"},
            {"id": "event-gm", "title": "Secretly marked", "visibility": "gm"},
            {
                "id": "event-private",
                "title": "Swore a private oath",
                "visibility": "player_private",
            },
        ],
    )
    db.add(entry)
    await db.flush()

    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}"
    )
    assert resp.status_code == 200
    data = resp.json()["entry"]
    assert [field["id"] for field in data["sidebar_fields"]] == ["field-public"]
    assert [event["id"] for event in data["timeline_events"]] == ["event-public"]


async def test_primary_owner_can_view_player_private_structured_fields(
    campaign_with_player: Campaign,
    player_client: AsyncClient,
    player_user: User,
    gm_user: User,
    db: AsyncSession,
):
    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Captain Zara",
        body="A wandering captain.",
        created_by=gm_user.id,
        sidebar_fields=[
            {
                "id": "field-public",
                "label": "Rank",
                "value": "Captain",
                "visibility": "public",
            },
            {
                "id": "field-gm",
                "label": "Secret Patron",
                "value": "The Veil",
                "visibility": "gm",
            },
            {
                "id": "field-private",
                "label": "Private Vow",
                "value": "Find the heir",
                "visibility": "player_private",
            },
        ],
        timeline_events=[
            {"id": "event-public", "title": "Joined the crew", "visibility": "public"},
            {"id": "event-gm", "title": "Secretly marked", "visibility": "gm"},
            {
                "id": "event-private",
                "title": "Swore a private oath",
                "visibility": "player_private",
            },
        ],
    )
    db.add(entry)
    await db.flush()
    db.add(
        LoreEntryOwner(
            lore_entry_id=entry.id,
            user_id=player_user.id,
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()

    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}"
    )
    assert resp.status_code == 200
    data = resp.json()["entry"]
    assert [field["id"] for field in data["sidebar_fields"]] == [
        "field-public",
        "field-private",
    ]
    assert [event["id"] for event in data["timeline_events"]] == [
        "event-public",
        "event-private",
    ]


async def test_primary_owner_structured_update_preserves_hidden_gm_items(
    campaign_with_player: Campaign,
    player_client: AsyncClient,
    player_user: User,
    gm_user: User,
    db: AsyncSession,
):
    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Captain Zara",
        body="A wandering captain.",
        created_by=gm_user.id,
        sidebar_fields=[
            {
                "id": "field-public",
                "label": "Rank",
                "value": "Captain",
                "visibility": "public",
            },
            {
                "id": "field-gm",
                "label": "Secret Patron",
                "value": "The Veil",
                "visibility": "gm",
            },
        ],
        timeline_events=[
            {"id": "event-public", "title": "Joined the crew", "visibility": "public"},
            {"id": "event-gm", "title": "Secretly marked", "visibility": "gm"},
        ],
    )
    db.add(entry)
    await db.flush()
    db.add(
        LoreEntryOwner(
            lore_entry_id=entry.id,
            user_id=player_user.id,
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()

    resp = await player_client.patch(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}",
        json={
            "sidebar_fields": [
                {
                    "id": "field-public",
                    "label": "Rank",
                    "value": "Commander",
                    "visibility": "public",
                },
                {
                    "id": "field-private",
                    "label": "Private Vow",
                    "value": "Find the heir",
                    "visibility": "player_private",
                },
            ],
            "timeline_events": [
                {"id": "event-public", "title": "Took command", "visibility": "public"},
                {
                    "id": "event-private",
                    "title": "Swore a private oath",
                    "visibility": "player_private",
                },
            ],
        },
    )
    assert resp.status_code == 200
    await db.refresh(entry)
    assert [field["id"] for field in entry.sidebar_fields] == [
        "field-public",
        "field-private",
        "field-gm",
    ]
    assert [event["id"] for event in entry.timeline_events] == [
        "event-public",
        "event-private",
        "event-gm",
    ]


async def test_non_gm_cannot_set_gm_structured_visibility(
    campaign_with_player: Campaign,
    player_client: AsyncClient,
    player_user: User,
    gm_user: User,
    db: AsyncSession,
):
    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Captain Zara",
        body="A wandering captain.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()
    db.add(
        LoreEntryOwner(
            lore_entry_id=entry.id,
            user_id=player_user.id,
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()

    resp = await player_client.patch(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}",
        json={
            "sidebar_fields": [
                {"label": "Secret Patron", "value": "The Veil", "visibility": "gm"},
            ],
        },
    )
    assert resp.status_code == 403


async def test_lore_search_respects_structured_field_visibility(
    campaign_with_player: Campaign,
    player_client: AsyncClient,
    gm_user: User,
    db: AsyncSession,
):
    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Captain Zara",
        body="A wandering captain.",
        created_by=gm_user.id,
        sidebar_fields=[
            {
                "id": "field-public",
                "label": "Rank",
                "value": "Harbor Captain",
                "visibility": "public",
            },
            {
                "id": "field-gm",
                "label": "Secret Patron",
                "value": "The Veil",
                "visibility": "gm",
            },
        ],
    )
    db.add(entry)
    await db.flush()

    public_resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore?search=Harbor Captain"
    )
    assert public_resp.status_code == 200
    assert [row["id"] for row in public_resp.json()] == [str(entry.id)]

    hidden_resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore?search=The Veil"
    )
    assert hidden_resp.status_code == 200
    assert hidden_resp.json() == []


async def test_secondary_owner_cannot_view_or_edit_private_notes(
    campaign_with_player: Campaign,
    player_client: AsyncClient,
    player_user: User,
    db: AsyncSession,
):
    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Zara",
        body="Public body",
        player_private_notes="Hidden secret",
    )
    db.add(entry)
    await db.flush()
    db.add(
        LoreEntryOwner(
            lore_entry_id=entry.id,
            user_id=player_user.id,
            owner_role=LoreEntryOwnerRole.secondary,
        )
    )
    await db.flush()

    get_resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}"
    )
    assert get_resp.status_code == 200
    article = get_resp.json()["entry"]
    assert article["player_private_notes"] is None
    assert article["can_edit"] is True
    assert article["can_view_private_notes"] is False
    assert article["viewer_owner_role"] == "secondary"

    patch_resp = await player_client.patch(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}",
        json={"player_private_notes": "Leaked"},
    )
    assert patch_resp.status_code == 403


async def test_primary_owner_can_view_filtered_lore_history(
    campaign_with_player: Campaign,
    player_client: AsyncClient,
    player_user: User,
    db: AsyncSession,
):
    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Zara",
        pronouns="she/her",
        body=wiki_text.compose_legacy(
            "GM-only", "Current body", "Current secret", ":::for @Test Player"
        ),
    )
    db.add(entry)
    await db.flush()
    db.add(
        LoreEntryOwner(
            lore_entry_id=entry.id,
            user_id=player_user.id,
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    db.add(
        LoreEntryVersion(
            lore_entry_id=entry.id,
            entry_type="player_character",
            title="Zara",
            pronouns="she/her",
            # Versions were moved too (8a1b2c3d4e5f): History reads the same.
            body=wiki_text.compose_legacy(
                "Old GM secret", "Old body", "Old secret", ":::for @Test Player"
            ),
            sidebar_fields=[{"id": "field-1", "label": "Rank", "value": "Captain"}],
            timeline_events=[
                {"id": "event-1", "title": "Promoted", "details": "Rose to captain"}
            ],
            edited_by=player_user.id,
        )
    )
    await db.flush()

    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}/versions"
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["body"] == "Old body"
    assert data[0]["player_private_notes"] == "Old secret"
    assert data[0]["gm_notes"] is None
    assert "Old GM secret" not in str(data)
    assert data[0]["sidebar_fields"][0]["label"] == "Rank"
    assert data[0]["timeline_events"][0]["title"] == "Promoted"


async def test_gm_search_includes_player_private_notes(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.player_character,
        title="Zara",
        body=wiki_text.compose_legacy(None, "Public body", "Secret oath", ":::gm"),
    )
    db.add(entry)
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/lore?search=Secret oath")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["id"] == str(entry.id)


async def test_lore_search_includes_aliases(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.player_character,
        title="Captain Zara",
        body="Public body",
    )
    db.add(entry)
    await db.flush()
    db.add(
        LoreEntryAlias(
            lore_entry_id=entry.id,
            alias="Zara Vale",
        )
    )
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/lore?search=Zara Vale")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["id"] == str(entry.id)


async def test_primary_owner_search_includes_own_private_notes(
    campaign_with_player: Campaign,
    player_client: AsyncClient,
    player_user: User,
    db: AsyncSession,
):
    owned_entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Zara",
        body=wiki_text.compose_legacy(
            None, "Public body", "Hidden vow", ":::for @Test Player"
        ),
    )
    other_entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Elira",
        # Nobody owns it: its private notes are the GMs' (8a1b2c3d4e5f).
        body=wiki_text.compose_legacy(
            None, "Public body", "Different secret Hidden vow", ":::gm"
        ),
    )
    db.add_all([owned_entry, other_entry])
    await db.flush()
    db.add(
        LoreEntryOwner(
            lore_entry_id=owned_entry.id,
            user_id=player_user.id,
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()

    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore?search=Hidden vow"
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["id"] == str(owned_entry.id)


async def test_secondary_owner_search_does_not_include_private_notes(
    campaign_with_player: Campaign,
    player_client: AsyncClient,
    player_user: User,
    db: AsyncSession,
):
    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Zara",
        body="Public body",
        player_private_notes="Invisible secret",
    )
    db.add(entry)
    await db.flush()
    db.add(
        LoreEntryOwner(
            lore_entry_id=entry.id,
            user_id=player_user.id,
            owner_role=LoreEntryOwnerRole.secondary,
        )
    )
    await db.flush()

    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore?search=Invisible secret"
    )
    assert resp.status_code == 200
    assert resp.json() == []


async def test_a_secondary_owner_may_view_lore_history_too(
    campaign_with_player: Campaign,
    player_client: AsyncClient,
    player_user: User,
    db: AsyncSession,
):
    """D69 (lane 8 PR 2b): History opens to anyone who may edit the page, not
    only the GM and the primary owner. A secondary owner already has the
    ``own_pages`` right to save this page (``wiki_edit.owns_page`` counts any
    owner role) — she could edit it before this change and could not see its
    History, which this closes."""
    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Zara",
        body="Current body",
    )
    db.add(entry)
    await db.flush()
    db.add(
        LoreEntryOwner(
            lore_entry_id=entry.id,
            user_id=player_user.id,
            owner_role=LoreEntryOwnerRole.secondary,
        )
    )
    db.add(
        LoreEntryVersion(
            lore_entry_id=entry.id,
            entry_type="player_character",
            title="Zara",
            body="Old body",
            edited_by=player_user.id,
        )
    )
    await db.flush()

    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}/versions"
    )
    assert resp.status_code == 200
    assert resp.json()[0]["body"] == "Old body"


async def test_gm_can_replace_player_character_owners(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    db: AsyncSession,
):
    second_user = User(
        oidc_sub="second-owner-test",
        oidc_issuer="http://test-issuer",
        display_name="Second Owner",
        email="second@test.example",
        is_admin=False,
    )
    db.add(second_user)
    await db.flush()
    db.add(
        CampaignMember(
            campaign_id=campaign_with_player.id,
            user_id=second_user.id,
            role=MemberRole.player,
        )
    )
    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Zara",
        body="Player character page",
    )
    db.add(entry)
    await db.flush()

    resp = await gm_client.put(
        f"/api/campaigns/{campaign_with_player.id}/lore/{entry.id}/owners",
        json=[
            {"user_id": str(player_user.id), "owner_role": "primary"},
            {"user_id": str(second_user.id), "owner_role": "secondary"},
        ],
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2
    by_user = {item["user_id"]: item for item in data}
    assert by_user[str(player_user.id)]["owner_role"] == "primary"
    assert by_user[str(second_user.id)]["owner_role"] == "secondary"

    owners = await db.execute(
        select(LoreEntryOwner).where(LoreEntryOwner.lore_entry_id == entry.id)
    )
    persisted = owners.scalars().all()
    assert len(persisted) == 2


async def test_primary_owner_can_create_player_character_relationship(
    campaign_with_player: Campaign,
    player_client: AsyncClient,
    player_user: User,
    db: AsyncSession,
):
    source = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Zara",
        body="Player character page",
    )
    target = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.organization,
        title="Silver Banner",
        body="A mercenary company.",
    )
    db.add_all([source, target])
    await db.flush()
    db.add(
        LoreEntryOwner(
            lore_entry_id=source.id,
            user_id=player_user.id,
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()

    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/lore/relationships",
        json={
            "from_entry_id": str(source.id),
            "to_entry_id": str(target.id),
            "relation_label": "member of",
            "inverse_label": "has member",
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["from_entry_id"] == str(source.id)
    assert data["to_entry_id"] == str(target.id)
    assert data["relation_label"] == "member of"


async def test_primary_owner_can_update_player_character_relationship(
    campaign_with_player: Campaign,
    player_client: AsyncClient,
    player_user: User,
    db: AsyncSession,
):
    source = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Zara",
        body="Player character page",
    )
    first_target = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.organization,
        title="Silver Banner",
        body="A mercenary company.",
    )
    second_target = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.organization,
        title="Golden Charter",
        body="A rival company.",
    )
    db.add_all([source, first_target, second_target])
    await db.flush()
    db.add(
        LoreEntryOwner(
            lore_entry_id=source.id,
            user_id=player_user.id,
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    relationship = LoreRelationship(
        campaign_id=campaign_with_player.id,
        from_entry_id=source.id,
        to_entry_id=first_target.id,
        relation_label="member of",
        inverse_label="has member",
        created_by=player_user.id,
    )
    db.add(relationship)
    await db.flush()

    resp = await player_client.patch(
        f"/api/campaigns/{campaign_with_player.id}/lore/relationships/{relationship.id}",
        json={
            "to_entry_id": str(second_target.id),
            "relation_label": "captain of",
            "inverse_label": "commanded by",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["to_entry_id"] == str(second_target.id)
    assert data["relation_label"] == "captain of"
    assert data["inverse_label"] == "commanded by"

    await db.refresh(relationship)
    assert relationship.to_entry_id == second_target.id
    assert relationship.relation_label == "captain of"


async def test_primary_owner_can_delete_player_character_relationship(
    campaign_with_player: Campaign,
    player_client: AsyncClient,
    player_user: User,
    db: AsyncSession,
):
    source = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.player_character,
        title="Zara",
        body="Player character page",
    )
    target = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.organization,
        title="Silver Banner",
        body="A mercenary company.",
    )
    db.add_all([source, target])
    await db.flush()
    db.add(
        LoreEntryOwner(
            lore_entry_id=source.id,
            user_id=player_user.id,
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    relationship = LoreRelationship(
        campaign_id=campaign_with_player.id,
        from_entry_id=source.id,
        to_entry_id=target.id,
        relation_label="member of",
        inverse_label="has member",
        created_by=player_user.id,
    )
    db.add(relationship)
    await db.flush()

    resp = await player_client.delete(
        f"/api/campaigns/{campaign_with_player.id}/lore/relationships/{relationship.id}"
    )
    assert resp.status_code == 204
    assert await db.get(LoreRelationship, relationship.id) is None


async def test_delete_lore_entry(gm_client: AsyncClient, campaign: Campaign):
    create = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore",
        json={"entry_type": "artifact", "title": "Sword", "body": "A magic sword."},
    )
    entry_id = create.json()["id"]
    resp = await gm_client.delete(f"/api/campaigns/{campaign.id}/lore/{entry_id}")
    assert resp.status_code == 204


async def test_approve_lore_update_proposal_updates_existing_entry(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
):
    target = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Archivist Pell",
        body="A careful city archivist.",
    )
    db.add(target)
    await db.flush()

    proposal = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Archivist Pell",
        body="Archivist Pell secretly serves the Ashen Circle.",
        linked_session_id=confirmed_session.id,
        proposed_by_bot=True,
        proposed_for_entry_id=target.id,
    )
    db.add(proposal)
    await db.flush()

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{proposal.id}/approve"
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == str(target.id)
    assert data["body"] == (
        "A careful city archivist.\n\n"
        "Archivist Pell secretly serves the Ashen Circle."
    )
    assert data["proposed_by_bot"] is False

    await db.refresh(target)
    assert target.body == (
        "A careful city archivist.\n\n"
        "Archivist Pell secretly serves the Ashen Circle."
    )

    deleted_proposal = await db.get(LoreEntry, proposal.id)
    assert deleted_proposal is None

    versions = (
        (
            await db.execute(
                select(LoreEntryVersion).where(
                    LoreEntryVersion.lore_entry_id == target.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(versions) == 1
    assert versions[0].body == "A careful city archivist."


async def test_approve_player_character_proposal_preserves_private_notes(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
):
    target = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.player_character,
        title="Captain Zara",
        pronouns="she/her",
        body=wiki_text.compose_legacy(
            None,
            "A careful naval officer.",
            "Secretly planning a mutiny.",
            ":::for @Test GM",
        ),
    )
    db.add(target)
    await db.flush()

    proposal = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.player_character,
        title="Captain Zara",
        body="Captain Zara was publicly promoted after the battle.",
        linked_session_id=confirmed_session.id,
        proposed_by_bot=True,
        proposed_for_entry_id=target.id,
    )
    db.add(proposal)
    await db.flush()

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/lore/{proposal.id}/approve"
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == str(target.id)
    assert data["body"] == (
        "A careful naval officer.\n\n"
        "Captain Zara was publicly promoted after the battle."
    )
    assert data["player_private_notes"] == "Secretly planning a mutiny."

    await db.refresh(target)
    # The private block stays at the foot, after the merged text (lane 8).
    assert target.body == (
        "A careful naval officer.\n\n"
        "Captain Zara was publicly promoted after the battle.\n\n"
        ":::for @Test GM\nSecretly planning a mutiny.\n:::"
    )

    versions = (
        (
            await db.execute(
                select(LoreEntryVersion).where(
                    LoreEntryVersion.lore_entry_id == target.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(versions) == 1
    assert "Secretly planning a mutiny." in versions[0].body


async def test_create_npc(gm_client: AsyncClient, confirmed_session: Session):
    resp = await gm_client.post(
        f"/api/campaigns/{confirmed_session.campaign_id}/npcs",
        json={
            "name": "Archivist Pell",
            "description": "Knows too much.",
            "tags": ["scholar", "ally"],
            "session_ids": [str(confirmed_session.id)],
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Archivist Pell"
    assert data["appearance_count"] == 1
    assert data["session_ids"] == [str(confirmed_session.id)]


async def test_create_npc_rejects_blank_name(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/npcs",
        json={"name": "   ", "description": "Blank name should fail."},
    )
    assert resp.status_code == 422


async def test_list_npcs_player_can_view(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    from app.models.npc import NPC

    npc = NPC(
        campaign_id=campaign_with_player.id,
        created_by=gm_user.id,
        name="Elowen",
        tags=["npc"],
    )
    db.add(npc)
    await db.flush()

    resp = await player_client.get(f"/api/campaigns/{campaign_with_player.id}/npcs")
    assert resp.status_code == 200
    assert len(resp.json()) == 1


async def test_update_npc(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
    gm_user: User,
):
    from app.models.npc import NPC

    npc = NPC(campaign_id=campaign.id, created_by=gm_user.id, name="Old Name", tags=[])
    db.add(npc)
    await db.flush()

    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}/npcs/{npc.id}",
        json={
            "name": "New Name",
            "tags": ["villain"],
            "session_ids": [str(confirmed_session.id)],
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["name"] == "New Name"
    assert data["tags"] == ["villain"]
    assert data["appearance_count"] == 1


async def test_delete_npc(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    from app.models.npc import NPC

    npc = NPC(campaign_id=campaign.id, created_by=gm_user.id, name="Temp NPC", tags=[])
    db.add(npc)
    await db.flush()

    resp = await gm_client.delete(f"/api/campaigns/{campaign.id}/npcs/{npc.id}")
    assert resp.status_code == 204


async def test_export_campaign_includes_npcs_md(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
    gm_user: User,
):
    from app.models.npc import NPC, NPCAppearance

    npc = NPC(
        campaign_id=campaign.id,
        created_by=gm_user.id,
        name="Archivist Pell",
        description="Keeps the vault ledgers.",
        tags=["ally", "scholar"],
    )
    db.add(npc)
    await db.flush()
    db.add(NPCAppearance(npc_id=npc.id, session_id=confirmed_session.id))
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/export")
    assert resp.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    assert "npcs.md" in zf.namelist()
    text = zf.read("npcs.md").decode()
    assert "Archivist Pell" in text
    assert "Confirmed Session" in text


# ── Export (data.json completeness) ────────────────────────────────────────────


async def test_export_contains_data_json(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/export")
    assert resp.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    assert "data.json" in zf.namelist()


async def test_export_data_json_schema_version(
    gm_client: AsyncClient, campaign: Campaign
):
    import json

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/export")
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    data = json.loads(zf.read("data.json"))
    assert data["schema_version"] == "21"
    assert "exported_at" in data


async def test_export_data_json_campaign_fields(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    import json

    campaign.timezone = "America/Chicago"
    campaign.reminder_offsets_minutes = [60, 1440]
    campaign.narrative_style = "Epic fantasy"
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/export")
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    data = json.loads(zf.read("data.json"))
    c = data["campaign"]
    assert c["name"] == "Test Campaign"
    assert c["timezone"] == "America/Chicago"
    assert c["reminder_offsets_minutes"] == [60, 1440]
    assert c["narrative_style"] == "Epic fantasy"


async def test_export_data_json_includes_lore_gm_notes(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    import json

    body = wiki_text.compose_legacy("Actually a spy.", "A mysterious figure.")
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Mira",
        body=body,
        pronouns="she/her",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/export")
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    data = json.loads(zf.read("data.json"))
    lore = data["lore_entries"]
    assert len(lore) == 1
    # Since lane 8 the GM's notes travel inside the text, as a block.
    assert lore[0]["body"] == body
    assert lore[0]["gm_notes"] is None
    assert lore[0]["audience"] == {"kind": "table"}
    assert lore[0]["pronouns"] == "she/her"

    # The wiki file path uses entry_type + safe title, not the key
    wiki_files = [n for n in zf.namelist() if n.startswith("wiki/")]
    assert len(wiki_files) == 1
    wiki_md = zf.read(wiki_files[0]).decode()
    assert "Actually a spy." in wiki_md
    assert "she/her" in wiki_md


async def test_export_data_json_includes_members_with_character_info(
    gm_client: AsyncClient,
    campaign: Campaign,
    campaign_with_player: Campaign,
    db: AsyncSession,
    player_user: User,
):
    import json

    db.add(
        CampaignCharacter(
            campaign_id=campaign.id,
            user_id=player_user.id,
            name="Zara",
            pronouns="they/them",
            sheet_notes="Level 5 Rogue",
            is_active=True,
            position=0,
        )
    )
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/export")
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    data = json.loads(zf.read("data.json"))
    members = data["members"]
    player_export = next(
        (m for m in members if m["display_name"] == "Test Player"), None
    )
    assert player_export is not None
    assert player_export["character_name"] == "Zara"
    assert player_export["character_pronouns"] == "they/them"
    assert player_export["character_sheet_notes"] == "Level 5 Rogue"
    assert player_export["role"] == "player"


async def test_export_data_json_includes_character_lore_links_and_owners(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    import json

    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.player_character,
        title="Captain Zara",
        body=wiki_text.compose_legacy(
            None, "A naval officer.", "Private plan", ":::for Captain Zara"
        ),
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    db.add(
        CampaignCharacter(
            campaign_id=campaign.id,
            user_id=gm_user.id,
            name="Captain Zara",
            lore_entry_id=entry.id,
            is_active=True,
            position=0,
        )
    )
    db.add(
        LoreEntryOwner(
            lore_entry_id=entry.id,
            user_id=gm_user.id,
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/export")
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    data = json.loads(zf.read("data.json"))

    exported_member = next(
        (m for m in data["members"] if m["display_name"] == "Test GM"), None
    )
    exported_entry = next(
        (e for e in data["lore_entries"] if e["title"] == "Captain Zara"), None
    )
    assert exported_member is not None
    assert exported_entry is not None
    assert exported_member["character_lore_entry_key"] == exported_entry["key"]
    assert "Private plan" in exported_entry["body"]
    assert exported_entry["owners"] == [
        {"member_key": exported_member["key"], "owner_role": "primary"}
    ]


async def test_export_and_import_preserve_lore_aliases(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.player_character,
        title="Captain Zara",
        body="A naval officer.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()
    db.add(
        LoreEntryAlias(
            lore_entry_id=entry.id,
            alias="Zara Vale",
        )
    )
    await db.flush()

    zip_bytes = await _export_zip(gm_client, campaign)
    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", zip_bytes, "application/zip")},
        )
    )
    assert resp.status_code == 201
    new_campaign_id = resp.json()["id"]

    imported_entry = await db.scalar(
        select(LoreEntry).where(
            LoreEntry.campaign_id == new_campaign_id,
            LoreEntry.title == "Captain Zara",
        )
    )
    assert imported_entry is not None
    aliases = (
        (
            await db.execute(
                select(LoreEntryAlias).where(
                    LoreEntryAlias.lore_entry_id == imported_entry.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(aliases) == 1
    assert aliases[0].alias == "Zara Vale"


async def test_export_and_import_preserve_structured_character_data(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
    gm_user: User,
):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.player_character,
        title="Captain Zara",
        body="A naval officer.",
        sidebar_fields=[
            {
                "id": "field-1",
                "label": "Rank",
                "value": "Captain",
                "visibility": "player_private",
                "start_session_id": str(confirmed_session.id),
            }
        ],
        timeline_events=[
            {
                "id": "event-1",
                "title": "Promoted to captain",
                "details": "Recognized after the harbor battle.",
                "visibility": "gm",
                "session_id": str(confirmed_session.id),
            }
        ],
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    zip_bytes = await _export_zip(gm_client, campaign)
    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", zip_bytes, "application/zip")},
        )
    )
    assert resp.status_code == 201
    new_campaign_id = resp.json()["id"]

    imported_entry = await db.scalar(
        select(LoreEntry).where(
            LoreEntry.campaign_id == new_campaign_id,
            LoreEntry.title == "Captain Zara",
        )
    )
    assert imported_entry is not None
    assert imported_entry.sidebar_fields[0]["label"] == "Rank"
    assert imported_entry.sidebar_fields[0]["visibility"] == "player_private"
    assert imported_entry.timeline_events[0]["title"] == "Promoted to captain"
    assert imported_entry.timeline_events[0]["visibility"] == "gm"


# ── "heard as" aliases survive a round trip (#580) ───────────────────────────
#
# `heard_as` (#579) is what stops a transcript spelling a character's name the
# way the ASR mishears it all evening. It lives on `campaign_characters`, which
# an import does not create — it creates `unlinked_members` stubs — so without
# somewhere on the stub to hold the list, exporting a campaign and importing it
# elsewhere lost every alias silently.


async def _import_zip(client: AsyncClient, zip_bytes: bytes) -> str:
    resp = import_answer(
        await client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", zip_bytes, "application/zip")},
        )
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def test_export_carries_a_characters_heard_as(
    gm_client: AsyncClient, campaign_with_player: Campaign, player_user: User
):
    import json

    resp = await gm_client.post(
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}/characters",
        json={"name": "Viquilonto", "heard_as": ["Vic", "Vick"]},
    )
    assert resp.status_code == 201, resp.text

    zip_bytes = await _export_zip(gm_client, campaign_with_player)
    data = json.loads(zipfile.ZipFile(io.BytesIO(zip_bytes)).read("data.json"))

    characters = [c for m in data["members"] for c in m["characters"]]
    viq = next(c for c in characters if c["name"] == "Viquilonto")
    assert viq["heard_as"] == ["Vic", "Vick"]


async def test_import_keeps_heard_as_on_the_member_stub(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    db: AsyncSession,
):
    """The stub is the only place they can live until a GM claims it."""
    from app.models.unlinked_member import UnlinkedMember

    resp = await gm_client.post(
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}/characters",
        json={"name": "Viquilonto", "heard_as": ["Vic"]},
    )
    assert resp.status_code == 201, resp.text

    new_campaign_id = await _import_zip(
        gm_client, await _export_zip(gm_client, campaign_with_player)
    )

    stub = await db.scalar(
        select(UnlinkedMember).where(
            UnlinkedMember.campaign_id == new_campaign_id,
            UnlinkedMember.character_name == "Viquilonto",
        )
    )
    assert stub is not None
    assert stub.character_heard_as == ["Vic"]


async def test_claiming_the_stub_restores_heard_as_to_the_character(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    admin_user: User,
    db: AsyncSession,
):
    """The whole point of holding them on the stub."""
    from app.models.campaign_character import CampaignCharacter
    from app.models.unlinked_member import UnlinkedMember

    resp = await gm_client.post(
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}/characters",
        json={"name": "Viquilonto", "heard_as": ["Vic", "Vick"]},
    )
    assert resp.status_code == 201, resp.text

    new_campaign_id = await _import_zip(
        gm_client, await _export_zip(gm_client, campaign_with_player)
    )
    stub = await db.scalar(
        select(UnlinkedMember).where(
            UnlinkedMember.campaign_id == new_campaign_id,
            UnlinkedMember.character_name == "Viquilonto",
        )
    )
    assert stub is not None

    resp = await gm_client.post(
        f"/api/campaigns/{new_campaign_id}/unlinked-members/{stub.id}/assign",
        json={"user_id": str(admin_user.id)},
    )
    assert resp.status_code in (200, 201), resp.text

    character = await db.scalar(
        select(CampaignCharacter).where(
            CampaignCharacter.campaign_id == new_campaign_id,
            CampaignCharacter.name == "Viquilonto",
        )
    )
    assert character is not None
    assert character.heard_as == ["Vic", "Vick"]


async def test_claiming_a_stub_whose_alias_is_another_characters_name_is_refused(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    player_user: User,
    admin_user: User,
    db: AsyncSession,
):
    """A failure mode this change introduces, and where it is best raised.

    Quest Board refuses such an alias when a GM types it, so only a hand-edited
    export can carry one. Stubs are not characters, so nothing checks them at
    import time — the collision surfaces when the stub becomes a real character,
    which is the first moment the alias could actually rewrite a transcript. The
    claim is refused with the message naming the clash, the stub is left intact,
    and the GM can fix either side and try again.
    """
    import json

    from app.models.unlinked_member import UnlinkedMember

    resp = await gm_client.post(
        f"/api/campaigns/{campaign_with_player.id}/members/{player_user.id}/characters",
        json={"name": "Wyatt"},
    )
    assert resp.status_code == 201, resp.text

    zip_bytes = await _export_zip(gm_client, campaign_with_player)
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        payload = json.loads(zf.read("data.json"))
        # The export also carries README.md, members.md and the wiki markdown;
        # they are copied through untouched so this stays a real export with
        # one field edited, rather than a hand-built minimal one.
        others = {n: zf.read(n) for n in zf.namelist() if n != "data.json"}

    # What only a hand-edited export can contain: Idani heard as Wyatt, while
    # Wyatt is a real character in the same campaign.
    payload["members"].append(
        {
            "key": "imported-idani",
            "display_name": "Imported Player",
            "role": "player",
            "character_name": "Idani",
            "characters": [
                {
                    "name": "Idani",
                    "heard_as": ["Wyatt"],
                    "is_active": True,
                    "position": 0,
                }
            ],
        }
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("data.json", json.dumps(payload))
        for name, content in others.items():
            zf.writestr(name, content)
    buf.seek(0)

    new_campaign_id = await _import_zip(gm_client, buf.read())

    stub = await db.scalar(
        select(UnlinkedMember).where(
            UnlinkedMember.campaign_id == new_campaign_id,
            UnlinkedMember.character_name == "Idani",
        )
    )
    assert stub is not None, "the import itself must succeed"
    assert stub.character_heard_as == ["Wyatt"]

    resp = await gm_client.post(
        f"/api/campaigns/{new_campaign_id}/unlinked-members/{stub.id}/assign",
        json={"user_id": str(admin_user.id)},
    )

    assert resp.status_code == 400, resp.text
    assert "Wyatt" in resp.json()["detail"]

    await db.refresh(stub)
    assert stub.character_heard_as == ["Wyatt"], "the stub survives the refusal"


async def test_an_export_from_before_v10_imports_with_no_aliases(
    gm_client: AsyncClient, db: AsyncSession
):
    """No export before v10 could carry aliases, so [] is the true value.

    The importer has to keep accepting the old shape — a self-hoster's backup
    does not get rewritten when the schema moves.
    """
    import json

    from app.models.unlinked_member import UnlinkedMember

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "data.json",
            json.dumps(
                {
                    "schema_version": "9",
                    "campaign": {"name": "Pre-v10 Campaign"},
                    "members": [
                        {
                            "key": "0",
                            "display_name": "Old Player",
                            "role": "player",
                            "character_name": "Viquilonto",
                            "characters": [
                                {"name": "Viquilonto", "is_active": True, "position": 0}
                            ],
                        }
                    ],
                    "sessions": [],
                    "milestones": [],
                    "lore_entries": [],
                    "lore_relationships": [],
                    "npcs": [],
                }
            ),
        )
    buf.seek(0)

    new_campaign_id = await _import_zip(gm_client, buf.read())

    stub = await db.scalar(
        select(UnlinkedMember).where(UnlinkedMember.campaign_id == new_campaign_id)
    )
    assert stub is not None
    assert stub.character_heard_as == []


async def test_a_messy_alias_in_a_hand_edited_export_is_normalised_on_import(
    gm_client: AsyncClient, db: AsyncSession
):
    """data.json is hand-editable text from another instance, so the same rules
    the API applies run here too — an alias with a stray space silently never
    matches anything once the pipeline builds its alias map."""
    import json

    from app.models.unlinked_member import UnlinkedMember

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "data.json",
            json.dumps(
                {
                    "schema_version": "10",
                    "campaign": {"name": "Hand Edited"},
                    "members": [
                        {
                            "key": "0",
                            "display_name": "Player",
                            "role": "player",
                            "character_name": "Viquilonto",
                            "characters": [
                                {
                                    "name": "Viquilonto",
                                    "heard_as": ["  Vic  ", "Vic   Toria"],
                                    "is_active": True,
                                    "position": 0,
                                }
                            ],
                        }
                    ],
                    "sessions": [],
                    "milestones": [],
                    "lore_entries": [],
                    "lore_relationships": [],
                    "npcs": [],
                }
            ),
        )
    buf.seek(0)

    new_campaign_id = await _import_zip(gm_client, buf.read())

    stub = await db.scalar(
        select(UnlinkedMember).where(UnlinkedMember.campaign_id == new_campaign_id)
    )
    assert stub is not None
    assert stub.character_heard_as == ["Vic", "Vic Toria"]


async def test_an_export_whose_aliases_break_the_rules_refuses_with_a_message(
    gm_client: AsyncClient,
):
    """Refused, not silently dropped, and not a stack trace.

    Carrying on without the aliases would restore a campaign whose transcripts
    quietly spell the name wrong — the exact failure this carries them to
    prevent — so it refuses the way an invalid member role does.
    """
    import json

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "data.json",
            json.dumps(
                {
                    "schema_version": "10",
                    "campaign": {"name": "Broken Aliases"},
                    "members": [
                        {
                            "key": "0",
                            "display_name": "Player",
                            "role": "player",
                            "character_name": "Viquilonto",
                            "characters": [
                                {
                                    "name": "Viquilonto",
                                    "heard_as": ["Vic", "vic"],
                                    "is_active": True,
                                    "position": 0,
                                }
                            ],
                        }
                    ],
                    "sessions": [],
                    "milestones": [],
                    "lore_entries": [],
                    "lore_relationships": [],
                    "npcs": [],
                }
            ),
        )
    buf.seek(0)

    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("broken.zip", buf.read(), "application/zip")},
        )
    )

    assert resp.status_code == 422, resp.text
    assert "Viquilonto" in resp.json()["detail"]


def _alembic_scripts():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend_root = Path(__file__).resolve().parent.parent
    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "alembic"))
    return ScriptDirectory.from_config(config)


def test_the_heard_as_stub_migration_is_on_the_one_chain():
    """It was the head; #534 chained ``c2d3e4f5a6b7`` onto it.

    What stays true as migrations land: exactly one head, and this migration is
    still on the way to it. The current tip is pinned by
    ``tests/test_campaign_ownership.py``.
    """
    scripts = _alembic_scripts()
    heads = list(scripts.get_heads())
    assert len(heads) == 1, heads
    chain = {rev.revision for rev in scripts.iterate_revisions(heads[0], "base")}
    assert "b1c2d3e4f5a6" in chain
    assert scripts.get_revision("b1c2d3e4f5a6").down_revision == "a0f1a2b3c4d5"


def test_the_heard_as_stub_migration_is_raw_ddl_with_a_default():
    """Raw SQL per CLAUDE.md, and defaulted so every reader gets a list.

    A stub imported before the column existed has no aliases rather than
    unmeasured ones, so ``'[]'`` is the true value and NOT NULL is honest —
    unlike the nullable "not measured" JSONB columns on ``summarisation_runs``.
    """
    source = (
        Path(__file__).resolve().parent.parent
        / "alembic"
        / "versions"
        / "b1c2d3e4f5a6_unlinked_member_character_heard_as.py"
    ).read_text(encoding="utf-8")

    assert "ALTER TABLE unlinked_members " in source
    assert "ADD COLUMN character_heard_as JSONB NOT NULL DEFAULT '[]'::jsonb" in source
    assert "op.add_column(" not in source
    assert "sa.Enum(" not in source


async def test_export_and_import_preserve_lore_stats_envelope(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """A lore entry's #139 stats envelope round-trips through export→import
    verbatim (#214). system/schema_version/values/visibility are preserved and
    NOT re-validated against the destination campaign's (unlinked) system — the
    envelope self-describes its system + schema version."""
    import json

    stats = {
        "system": "dnd5e",
        "schema_version": 1,
        "values": {"armor_class": 15, "hit_points": 22, "size": "Small"},
        "visibility": "gm",
    }
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Grix the Sly",
        body="A sneaky goblin.",
        stats=stats,
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    # The stats envelope must appear in the exported bundle...
    zip_bytes = await _export_zip(gm_client, campaign)
    data = json.loads(zipfile.ZipFile(io.BytesIO(zip_bytes)).read("data.json"))
    exported = next(e for e in data["lore_entries"] if e["title"] == "Grix the Sly")
    assert exported["stats"] == stats

    # ...and survive re-import unchanged. The destination campaign is unlinked, so
    # a re-validation against its system would have dropped/altered the envelope.
    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", zip_bytes, "application/zip")},
        )
    )
    assert resp.status_code == 201
    new_campaign_id = resp.json()["id"]

    imported = await db.scalar(
        select(LoreEntry).where(
            LoreEntry.campaign_id == new_campaign_id,
            LoreEntry.title == "Grix the Sly",
        )
    )
    assert imported is not None
    assert imported.stats == stats


async def test_import_lore_without_stats_key_yields_none(
    gm_client: AsyncClient, db: AsyncSession
):
    """A bundle whose lore entry omits the additive `stats` key imports fine,
    leaving stats=None — backwards compatibility with pre-#139 exports (#214)."""
    import json

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "data.json",
            json.dumps(
                {
                    "schema_version": "8",
                    "campaign": {"name": "No Stats Campaign"},
                    "members": [],
                    "sessions": [],
                    "milestones": [],
                    "lore_entries": [
                        {
                            "key": "0",
                            "entry_type": "npc",
                            "title": "Plain NPC",
                            "body": "No stats here.",
                        }
                    ],
                    "lore_relationships": [],
                    "npcs": [],
                }
            ),
        )
    buf.seek(0)

    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("nostats.zip", buf.read(), "application/zip")},
        )
    )
    assert resp.status_code == 201
    new_campaign_id = resp.json()["id"]

    imported = await db.scalar(
        select(LoreEntry).where(
            LoreEntry.campaign_id == new_campaign_id,
            LoreEntry.title == "Plain NPC",
        )
    )
    assert imported is not None
    assert imported.stats is None


async def test_export_data_json_includes_session_notes(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
    gm_user: User,
):
    import json

    db.add(
        SessionNote(
            session_id=confirmed_session.id,
            user_id=gm_user.id,
            content="Private note",
            visibility=NOTE_GM,
        )
    )
    db.add(
        SessionNote(
            session_id=confirmed_session.id,
            user_id=gm_user.id,
            content="Public note",
            visibility=NOTE_TABLE,
        )
    )
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/export")
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    data = json.loads(zf.read("data.json"))
    session_export = data["sessions"][0]
    visibilities = {n["visibility"] for n in session_export["notes"]}
    assert "gm" in visibilities
    assert "table" in visibilities
    contents = {n["content"] for n in session_export["notes"]}
    assert "Private note" in contents
    assert "Public note" in contents


async def test_export_data_json_includes_player_and_gm_notes(
    gm_client: AsyncClient,
    campaign: Campaign,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
    gm_user: User,
    player_user: User,
):
    import json

    db.add(
        SessionNote(
            session_id=confirmed_session.id,
            user_id=gm_user.id,
            content="GM secret",
            visibility=NOTE_GM,
        )
    )
    db.add(
        SessionNote(
            session_id=confirmed_session.id,
            user_id=player_user.id,
            content="Player journal",
            visibility=NOTE_MINE,
        )
    )
    db.add(
        SessionNote(
            session_id=confirmed_session.id,
            user_id=gm_user.id,
            content="Table recap",
            visibility=NOTE_TABLE,
        )
    )
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/export")
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    data = json.loads(zf.read("data.json"))
    session_export = data["sessions"][0]

    exported_notes = {
        note["content"]: note["author_member_key"] for note in session_export["notes"]
    }
    assert exported_notes["GM secret"] is not None
    assert exported_notes["Player journal"] is not None
    assert exported_notes["Table recap"] is not None


async def test_export_bundles_lore_image_assets(
    gm_client: AsyncClient,
    campaign: Campaign,
    lore_image_file,
):
    import json

    await lore_image_file(title="Illustrated Mira", pronouns="she/her")

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/export")
    assert resp.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    data = json.loads(zf.read("data.json"))
    exported_entry = next(
        item for item in data["lore_entries"] if item["title"] == "Illustrated Mira"
    )

    assert exported_entry["pronouns"] == "she/her"
    assert exported_entry["image_asset_path"] is not None
    assert exported_entry["image_asset_path"] in zf.namelist()
    assert zf.read(exported_entry["image_asset_path"]).startswith(b"\x89PNG")


async def test_export_data_json_includes_lore_relationships(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    import json
    from app.models.lore_entry import LoreRelationship

    a = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Kira",
        body="",
        created_by=gm_user.id,
    )
    b = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.organization,
        title="Guild",
        body="",
        created_by=gm_user.id,
    )
    db.add(a)
    db.add(b)
    await db.flush()
    db.add(
        LoreRelationship(
            campaign_id=campaign.id,
            from_entry_id=a.id,
            to_entry_id=b.id,
            relation_label="member of",
            inverse_label="has member",
            proposed_by_bot=False,
            created_by=gm_user.id,
        )
    )
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/export")
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    data = json.loads(zf.read("data.json"))
    rels = data["lore_relationships"]
    assert len(rels) == 1
    assert rels[0]["relation_label"] == "member of"
    assert rels[0]["inverse_label"] == "has member"


# ── Import round-trip ──────────────────────────────────────────────────────────


async def _export_zip(client: AsyncClient, campaign: Campaign) -> bytes:
    resp = await client.get(f"/api/campaigns/{campaign.id}/export")
    assert resp.status_code == 200
    return resp.content


async def test_import_creates_new_campaign(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    zip_bytes = await _export_zip(gm_client, campaign)
    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", zip_bytes, "application/zip")},
        )
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Test Campaign"
    assert "id" in data


async def test_import_maps_legacy_milestone_session_ids(
    gm_client: AsyncClient,
    db: AsyncSession,
):
    import json
    import uuid
    from app.models.milestone import Milestone

    legacy_session_id = str(uuid.uuid4())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "data.json",
            json.dumps(
                {
                    "schema_version": "5",
                    "campaign": {"name": "Legacy Campaign"},
                    "members": [],
                    "sessions": [
                        {
                            "key": "0",
                            "id": legacy_session_id,
                            "title": "Legacy Session",
                            "scheduling_mode": "direct",
                            "status": "completed",
                            "confirmed_time": "2026-03-24T00:00:00+00:00",
                        }
                    ],
                    "milestones": [
                        {
                            "key": "0",
                            "title": "Game Start",
                            "description": "First session.",
                            "session_id": legacy_session_id,
                            "milestone_date": "2026-03-24T00:00:00+00:00",
                            "icon": "star",
                        }
                    ],
                    "lore_entries": [],
                    "lore_relationships": [],
                    "npcs": [],
                }
            ),
        )
    buf.seek(0)

    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("legacy.zip", buf.read(), "application/zip")},
        )
    )
    assert resp.status_code == 201
    new_campaign_id = resp.json()["id"]

    milestone = await db.scalar(
        select(Milestone).where(Milestone.campaign_id == new_campaign_id)
    )
    assert milestone is not None
    assert str(milestone.session_id) != legacy_session_id

    imported_session = await db.scalar(
        select(Session).where(Session.campaign_id == new_campaign_id)
    )
    assert imported_session is not None
    assert milestone.session_id == imported_session.id


async def test_import_original_campaign_unchanged(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    zip_bytes = await _export_zip(gm_client, campaign)
    import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", zip_bytes, "application/zip")},
        )
    )
    original = await db.get(Campaign, campaign.id)
    assert original is not None
    assert original.name == "Test Campaign"


async def test_import_restores_sessions(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
):
    zip_bytes = await _export_zip(gm_client, campaign)
    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", zip_bytes, "application/zip")},
        )
    )
    new_campaign_id = resp.json()["id"]

    result = await db.execute(
        select(Session).where(Session.campaign_id == new_campaign_id)
    )
    sessions = result.scalars().all()
    assert len(sessions) == 1
    assert sessions[0].title == "Confirmed Session"


async def test_import_restores_lore_with_gm_notes(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    body = wiki_text.compose_legacy("Actually a spy.", "A mysterious figure.")
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Mira",
        body=body,
        audience_kind="gm",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    zip_bytes = await _export_zip(gm_client, campaign)
    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", zip_bytes, "application/zip")},
        )
    )
    new_campaign_id = resp.json()["id"]

    result = await db.execute(
        select(LoreEntry).where(LoreEntry.campaign_id == new_campaign_id)
    )
    entries = result.scalars().all()
    assert len(entries) == 1
    assert entries[0].title == "Mira"
    # The GM's block comes back as it went, and so does who sees the page.
    assert entries[0].body == body
    assert entries[0].audience_kind == "gm"


async def test_import_of_an_old_export_moves_its_notes_into_the_text(
    gm_client: AsyncClient, db: AsyncSession
):
    """An export from before lane 8 carries the notes beside the body, and
    its body's ':::' lines were plain text: they stay text."""
    import json

    data = {
        "schema_version": "13",
        "campaign": {"name": "The Amberwake Accord"},
        "lore_entries": [
            {
                "key": "1",
                "entry_type": "npc",
                "title": "Sister Quill",
                "body": "Keeps the ledger.\n:::gm\nnot a block",
                "gm_notes": "Forged three pages.",
                "player_private_notes": "Bastian's debt.",
            }
        ],
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("data.json", json.dumps(data))
    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", buf.getvalue(), "application/zip")},
        )
    )
    assert resp.status_code in (200, 201), resp.text
    entry = (
        await db.execute(
            select(LoreEntry).where(LoreEntry.campaign_id == resp.json()["id"])
        )
    ).scalar_one()
    assert entry.body == (
        ":::gm\nForged three pages.\n:::\n\n"
        "Keeps the ledger.\n\\:::gm\nnot a block\n\n"
        ":::gm\nBastian's debt.\n:::"
    )
    assert entry.audience_kind == "table"


async def test_import_restores_lore_image_assets(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    lore_image_file,
):
    entry = await lore_image_file(title="Illustrated Mira", pronouns="she/her")

    zip_bytes = await _export_zip(gm_client, campaign)
    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", zip_bytes, "application/zip")},
        )
    )
    new_campaign_id = resp.json()["id"]

    result = await db.execute(
        select(LoreEntry).where(LoreEntry.campaign_id == new_campaign_id)
    )
    entries = result.scalars().all()
    assert len(entries) == 1
    assert entries[0].title == entry.title
    assert entries[0].pronouns == "she/her"
    assert entries[0].image_url is not None
    # Restored privately, served through the page's own route (#894).
    route = f"/api/campaigns/{new_campaign_id}/lore/{entries[0].id}/image?v="
    assert entries[0].image_url.startswith(route)


async def test_import_restores_session_note_content(
    gm_client: AsyncClient,
    campaign: Campaign,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
    gm_user: User,
    player_user: User,
):
    db.add(
        SessionNote(
            session_id=confirmed_session.id,
            user_id=gm_user.id,
            content="GM secret",
            visibility=NOTE_GM,
        )
    )
    db.add(
        SessionNote(
            session_id=confirmed_session.id,
            user_id=player_user.id,
            content="Player journal",
            visibility=NOTE_MINE,
        )
    )
    db.add(
        SessionNote(
            session_id=confirmed_session.id,
            user_id=gm_user.id,
            content="Shared recap",
            visibility=NOTE_TABLE,
        )
    )
    await db.flush()

    zip_bytes = await _export_zip(gm_client, campaign)
    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", zip_bytes, "application/zip")},
        )
    )
    new_campaign_id = resp.json()["id"]

    session_result = await db.execute(
        select(Session).where(Session.campaign_id == new_campaign_id)
    )
    imported_session = session_result.scalars().one()
    note_result = await db.execute(
        select(SessionNote).where(SessionNote.session_id == imported_session.id)
    )
    notes = note_result.scalars().all()

    assert len(notes) == 2
    note_bodies = {note.visibility: note.content for note in notes}
    assert note_bodies["gm"].startswith("GM secret")
    # A player's own note has no account to belong to here, so it joins the
    # GMs' note under their name (D106).
    assert note_bodies["gm"] == "GM secret\n\n— Test Player\nPlayer journal"
    assert note_bodies["table"] == "Shared recap"


async def test_import_creates_member_stubs(
    gm_client: AsyncClient,
    campaign: Campaign,
    campaign_with_player: Campaign,
    db: AsyncSession,
    player_user: User,
):
    from app.models.unlinked_member import UnlinkedMember

    zip_bytes = await _export_zip(gm_client, campaign)
    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", zip_bytes, "application/zip")},
        )
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["unlinked_member_count"] == 2  # gm + player become stubs

    new_campaign_id = data["id"]
    result = await db.execute(
        select(UnlinkedMember).where(UnlinkedMember.campaign_id == new_campaign_id)
    )
    stubs = result.scalars().all()
    assert len(stubs) == 2
    names = {s.display_name for s in stubs}
    assert "Test GM" in names
    assert "Test Player" in names


async def test_import_preserves_member_stub_character_lore_link(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.player_character,
        title="Captain Zara",
        pronouns="she/her",
        body="A naval officer.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    db.add(
        CampaignCharacter(
            campaign_id=campaign.id,
            user_id=gm_user.id,
            name="Captain Zara",
            pronouns="she/her",
            lore_entry_id=entry.id,
            is_active=True,
            position=0,
        )
    )
    await db.flush()

    zip_bytes = await _export_zip(gm_client, campaign)
    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", zip_bytes, "application/zip")},
        )
    )
    assert resp.status_code == 201
    new_campaign_id = resp.json()["id"]

    from app.models.unlinked_member import UnlinkedMember

    result = await db.execute(
        select(UnlinkedMember).where(UnlinkedMember.campaign_id == new_campaign_id)
    )
    stubs = result.scalars().all()
    gm_stub = next((stub for stub in stubs if stub.display_name == "Test GM"), None)
    assert gm_stub is not None
    assert gm_stub.character_name == "Captain Zara"
    assert gm_stub.character_lore_entry_id is not None

    imported_entry = await db.get(LoreEntry, gm_stub.character_lore_entry_id)
    assert imported_entry is not None
    assert str(imported_entry.campaign_id) == new_campaign_id
    assert imported_entry.title == "Captain Zara"


async def test_import_preserves_unlinked_lore_entry_owners(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    player_user: User,
):
    from app.models.unlinked_lore_entry_owner import UnlinkedLoreEntryOwner

    player_member = CampaignMember(
        campaign_id=campaign.id,
        user_id=player_user.id,
        role=MemberRole.player,
    )
    db.add(player_member)
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.player_character,
        title="Captain Zara",
        body="A naval officer.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    db.add(
        CampaignCharacter(
            campaign_id=campaign.id,
            user_id=gm_user.id,
            name="Captain Zara",
            lore_entry_id=entry.id,
            is_active=True,
            position=0,
        )
    )
    db.add(
        CampaignCharacter(
            campaign_id=campaign.id,
            user_id=player_user.id,
            name="Captain Zara",
            lore_entry_id=entry.id,
            is_active=True,
            position=0,
        )
    )

    db.add(
        LoreEntryOwner(
            lore_entry_id=entry.id,
            user_id=gm_user.id,
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    db.add(
        LoreEntryOwner(
            lore_entry_id=entry.id,
            user_id=player_user.id,
            owner_role=LoreEntryOwnerRole.secondary,
        )
    )
    await db.flush()

    zip_bytes = await _export_zip(gm_client, campaign)
    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", zip_bytes, "application/zip")},
        )
    )
    assert resp.status_code == 201
    new_campaign_id = resp.json()["id"]

    from app.models.unlinked_member import UnlinkedMember

    stubs_result = await db.execute(
        select(UnlinkedMember).where(UnlinkedMember.campaign_id == new_campaign_id)
    )
    stubs = {stub.display_name: stub for stub in stubs_result.scalars().all()}
    imported_entry = await db.scalar(
        select(LoreEntry).where(
            LoreEntry.campaign_id == new_campaign_id,
            LoreEntry.title == "Captain Zara",
        )
    )
    assert imported_entry is not None

    owners_result = await db.execute(
        select(UnlinkedLoreEntryOwner).where(
            UnlinkedLoreEntryOwner.lore_entry_id == imported_entry.id
        )
    )
    owners = owners_result.scalars().all()
    assert len(owners) == 2
    by_stub = {owner.unlinked_member_id: owner for owner in owners}
    assert by_stub[stubs["Test GM"].id].owner_role == LoreEntryOwnerRole.primary
    assert by_stub[stubs["Test Player"].id].owner_role == LoreEntryOwnerRole.secondary


async def test_gm_can_list_unlinked_members_with_owner_assignments(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    from app.models.unlinked_lore_entry_owner import UnlinkedLoreEntryOwner
    from app.models.unlinked_member import UnlinkedMember

    stub = UnlinkedMember(
        campaign_id=campaign.id,
        display_name="Imported Player",
        role=MemberRole.player,
        character_name="Captain Zara",
        character_pronouns="she/her",
    )
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.player_character,
        title="Captain Zara",
        body="A naval officer.",
        created_by=gm_user.id,
    )
    db.add_all([stub, entry])
    await db.flush()
    stub.character_lore_entry_id = entry.id
    db.add(
        UnlinkedLoreEntryOwner(
            lore_entry_id=entry.id,
            unlinked_member_id=stub.id,
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/unlinked-members")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["display_name"] == "Imported Player"
    assert data[0]["character_lore_entry_id"] == str(entry.id)
    assert data[0]["owner_assignments"] == [
        {
            "lore_entry_id": str(entry.id),
            "lore_entry_title": "Captain Zara",
            "owner_role": "primary",
        }
    ]


async def test_gm_can_assign_unlinked_member_to_real_user(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    player_user: User,
    gm_user: User,
):
    from app.models.unlinked_lore_entry_owner import UnlinkedLoreEntryOwner
    from app.models.unlinked_member import UnlinkedMember

    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.player_character,
        title="Captain Zara",
        body="A naval officer.",
        created_by=gm_user.id,
    )
    stub = UnlinkedMember(
        campaign_id=campaign.id,
        display_name="Imported Player",
        role=MemberRole.player,
        character_name="Captain Zara",
        character_pronouns="she/her",
        character_lore_entry_id=entry.id,
    )
    db.add_all([entry, stub])
    await db.flush()
    db.add(
        UnlinkedLoreEntryOwner(
            lore_entry_id=entry.id,
            unlinked_member_id=stub.id,
            owner_role=LoreEntryOwnerRole.secondary,
        )
    )
    await db.flush()

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/unlinked-members/{stub.id}/assign",
        json={"user_id": str(player_user.id)},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["user_id"] == str(player_user.id)
    assert data["character_name"] == "Captain Zara"
    assert data["character_lore_entry_id"] == str(entry.id)

    member = await db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign.id,
            CampaignMember.user_id == player_user.id,
        )
    )
    assert member is not None
    assert member.character_lore_entry_id == entry.id

    restored_owner = await db.scalar(
        select(LoreEntryOwner).where(
            LoreEntryOwner.lore_entry_id == entry.id,
            LoreEntryOwner.user_id == player_user.id,
        )
    )
    assert restored_owner is not None
    assert restored_owner.owner_role == LoreEntryOwnerRole.secondary

    deleted_stub = await db.get(UnlinkedMember, stub.id)
    assert deleted_stub is None


async def test_gm_cannot_assign_unlinked_member_to_existing_campaign_member(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    from app.models.unlinked_member import UnlinkedMember

    stub = UnlinkedMember(
        campaign_id=campaign.id,
        display_name="Imported GM",
        role=MemberRole.gm,
    )
    db.add(stub)
    await db.flush()

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/unlinked-members/{stub.id}/assign",
        json={"user_id": str(gm_user.id)},
    )
    assert resp.status_code == 400
    assert "already a member" in resp.json()["detail"]


async def test_import_restores_npcs(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    from app.models.npc import NPC

    npc = NPC(
        campaign_id=campaign.id,
        created_by=gm_user.id,
        name="Archivist",
        pronouns="they/them",
        tags=["ally"],
    )
    db.add(npc)
    await db.flush()

    zip_bytes = await _export_zip(gm_client, campaign)
    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", zip_bytes, "application/zip")},
        )
    )
    new_campaign_id = resp.json()["id"]

    result = await db.execute(select(NPC).where(NPC.campaign_id == new_campaign_id))
    npcs = result.scalars().all()
    assert len(npcs) == 1
    assert npcs[0].name == "Archivist"
    assert npcs[0].pronouns == "they/them"
    assert npcs[0].tags == ["ally"]


async def test_import_rejects_non_zip(gm_client: AsyncClient):
    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("export.txt", b"not a zip", "text/plain")},
        )
    )
    assert resp.status_code == 422


async def test_import_rejects_zip_without_data_json(gm_client: AsyncClient):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("README.md", "# Old export")
    buf.seek(0)
    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("old.zip", buf.read(), "application/zip")},
        )
    )
    assert resp.status_code == 422
    assert "data.json" in resp.json()["detail"]


async def test_import_rejects_invalid_schema_version(gm_client: AsyncClient):
    import json

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "data.json",
            json.dumps(
                {
                    "schema_version": "99",
                    "campaign": {"name": "Future Export"},
                    "members": [],
                    "sessions": [],
                    "milestones": [],
                    "lore_entries": [],
                    "lore_relationships": [],
                    "npcs": [],
                }
            ),
        )
    buf.seek(0)
    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("future.zip", buf.read(), "application/zip")},
        )
    )
    assert resp.status_code == 422
    assert "schema version" in resp.json()["detail"]


async def test_import_rejects_missing_campaign_name(gm_client: AsyncClient):
    import json

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "data.json",
            json.dumps(
                {
                    "schema_version": "2",
                    "campaign": {},
                    "members": [],
                    "sessions": [],
                    "milestones": [],
                    "lore_entries": [],
                    "lore_relationships": [],
                    "npcs": [],
                }
            ),
        )
    buf.seek(0)
    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={"file": ("bad.zip", buf.read(), "application/zip")},
        )
    )
    assert resp.status_code == 422


async def test_import_requires_auth(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    from app.auth.dependencies import get_current_user
    from app.main import app
    from httpx import ASGITransport

    zip_bytes = await _export_zip(gm_client, campaign)

    # Remove the auth override so the next request hits real 401 logic.
    app.dependency_overrides.pop(get_current_user, None)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as anon:
        resp = import_answer(
            await anon.post(
                "/api/campaigns/import",
                files={"file": ("export.zip", zip_bytes, "application/zip")},
            )
        )
    assert resp.status_code == 401


# ── Analytics ──────────────────────────────────────────────────────────────────


async def test_get_analytics(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/analytics")
    assert resp.status_code == 200
    data = resp.json()
    assert "total_sessions" in data
    assert "members" in data


async def test_analytics_counts_twelve_months_as_well_as_thirty_days(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """D89 (#728): the drawn sentence reads over twelve months.

    The public share page has counted twelve months since lane 2 and this one
    had not, so the two pages said different things about the same campaign.
    """
    from datetime import datetime, timedelta, timezone

    from app.models.session import SchedulingMode, Session, SessionStatus

    now = datetime.now(timezone.utc)
    for ago in (timedelta(days=3), timedelta(days=200), timedelta(days=400)):
        db.add(
            Session(
                campaign_id=campaign.id,
                title="Played",
                scheduling_mode=SchedulingMode.direct,
                status=SessionStatus.completed,
                confirmed_time=now - ago,
                created_by=gm_user.id,
            )
        )
    await db.flush()

    data = (await gm_client.get(f"/api/campaigns/{campaign.id}/analytics")).json()

    assert data["sessions_last_30_days"] == 1
    assert data["sessions_last_12_months"] == 2


async def test_a_player_reads_only_their_own_row_of_the_analytics_table(
    player_client: AsyncClient, campaign_with_player: Campaign, player_user: User
):
    """D14: a league table of who turns up is not a player's business.

    CAMP-7 draws a player only their own row, and lane 3 built it that way —
    but a page that hides a row the server sent is a decoration, not a rule:
    the whole table would be one look at the network tab away. So the filter
    is on the endpoint, and this is the test that says so.
    """
    resp = await player_client.get(
        f"/api/campaigns/{campaign_with_player.id}/analytics"
    )

    assert resp.status_code == 200
    data = resp.json()
    assert [m["user_id"] for m in data["members"]] == [str(player_user.id)]
    # The campaign-wide figures stay everybody's — D14 keeps the page for
    # every member and takes away only the table.
    assert "total_sessions" in data
    assert "average_gap_days" in data


async def test_the_gm_still_reads_the_whole_analytics_table(
    gm_client: AsyncClient, campaign_with_player: Campaign
):
    """The other half of D14, so the filter cannot quietly apply to everyone."""
    resp = await gm_client.get(f"/api/campaigns/{campaign_with_player.id}/analytics")

    assert resp.status_code == 200
    assert len(resp.json()["members"]) == 2
