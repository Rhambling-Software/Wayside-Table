"""Ids a campaign's GM sends must be that campaign's own (#1626), and an
imported member's role is the owner's to give back (#1625)."""

import uuid

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_invite import CampaignJoinRequest
from app.models.lore_entry import LoreEntry, LoreType
from app.models.notification import Notification, NotificationKind
from app.models.session import SchedulingMode, Session
from app.models.shelf_reveal import ShelfReveal
from app.models.unlinked_member import UnlinkedMember
from app.models.user import User
from app.services import settings_service


def _person(name: str) -> User:
    return User(
        oidc_sub=f"{name}-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name=name,
        email=f"{name}@test.example",
    )


@pytest_asyncio.fixture
async def newcomer(db) -> User:
    user = _person("newcomer")
    db.add(user)
    await db.flush()
    return user


@pytest_asyncio.fixture
async def elsewhere(db) -> Session:
    """A session in a campaign the test's GM has nothing to do with."""
    stranger = _person("stranger")
    db.add(stranger)
    await db.flush()
    campaign = Campaign(name="Elsewhere", owner_id=stranger.id)
    db.add(campaign)
    await db.flush()
    session = Session(
        campaign_id=campaign.id,
        title="Their session",
        scheduling_mode=SchedulingMode.direct,
        created_by=stranger.id,
    )
    db.add(session)
    await db.flush()
    return session


async def _imported_gm(db, campaign) -> UnlinkedMember:
    stub = UnlinkedMember(
        campaign_id=campaign.id, display_name="Imported GM", role=MemberRole.gm
    )
    db.add(stub)
    await db.flush()
    return stub


async def _role(db, campaign, user):
    return await db.scalar(
        select(CampaignMember.role).where(
            CampaignMember.campaign_id == campaign.id,
            CampaignMember.user_id == user.id,
        )
    )


# ── An imported member (#1625) ───────────────────────────────────────────────


async def test_a_gm_who_isnt_the_owner_assigns_an_imported_gm_as_a_player(
    player_client, campaign_with_player, player_user, newcomer, db
):
    campaign = campaign_with_player
    member = await db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign.id,
            CampaignMember.user_id == player_user.id,
        )
    )
    member.role = MemberRole.gm
    stub = await _imported_gm(db, campaign)

    response = await player_client.post(
        f"/api/campaigns/{campaign.id}/unlinked-members/{stub.id}/assign",
        json={"user_id": str(newcomer.id)},
    )

    assert response.status_code == 201
    assert response.json()["role"] == "player"
    assert await _role(db, campaign, newcomer) == MemberRole.player


@pytest.mark.parametrize("who", ["system", "stranger"])
async def test_a_place_goes_only_to_somebody_the_search_could_offer(
    gm_client, campaign_with_player, newcomer, db, who
):
    campaign = campaign_with_player
    stub = await _imported_gm(db, campaign)
    if who == "system":
        newcomer.is_system = True
    else:
        await settings_service.set_setting(
            db,
            settings_service.KEY_MEMBER_SEARCH_SCOPE,
            {"scope": settings_service.MEMBER_SEARCH_SCOPE_PLAYED_WITH},
        )
    await db.flush()

    response = await gm_client.post(
        f"/api/campaigns/{campaign.id}/unlinked-members/{stub.id}/assign",
        json={"user_id": str(newcomer.id)},
    )

    assert response.status_code == 404
    assert await _role(db, campaign, newcomer) is None


async def test_the_owner_gives_an_imported_gm_their_role_back(
    gm_client, campaign_with_player, gm_user, newcomer, db
):
    campaign = campaign_with_player
    other_gm = _person("othergm")
    db.add(other_gm)
    await db.flush()
    db.add_all(
        [
            CampaignMember(
                campaign_id=campaign.id, user_id=other_gm.id, role=MemberRole.gm
            ),
            CampaignJoinRequest(campaign_id=campaign.id, user_id=newcomer.id),
        ]
    )
    stub = await _imported_gm(db, campaign)

    response = await gm_client.post(
        f"/api/campaigns/{campaign.id}/unlinked-members/{stub.id}/assign",
        json={"user_id": str(newcomer.id)},
    )

    assert response.status_code == 201
    assert await _role(db, campaign, newcomer) == MemberRole.gm
    # The rest is what adding someone by hand does.
    assert (
        await db.scalar(
            select(CampaignJoinRequest.id).where(
                CampaignJoinRequest.user_id == newcomer.id
            )
        )
        is None
    )
    told = await db.scalars(
        select(Notification.user_id).where(
            Notification.campaign_id == campaign.id,
            Notification.kind == NotificationKind.member_joined.value,
        )
    )
    told = set(told)
    assert other_gm.id in told
    assert gm_user.id not in told  # their own click
    entry = await db.scalar(
        select(AuditLog).where(AuditLog.event == "campaign.member.assigned")
    )
    assert entry.actor_id == gm_user.id
    assert entry.target_id == str(newcomer.id)
    assert entry.context["role"] == "gm"


# ── Sessions and pages of another campaign (#1626) ───────────────────────────


@pytest.fixture(params=["another campaign's", "unknown"])
def foreign_id(request, elsewhere) -> str:
    return str(elsewhere.id if request.param != "unknown" else uuid.uuid4())


@pytest.mark.parametrize("field", ["linked_session_id", "session_appearance_ids"])
async def test_a_page_links_only_its_own_campaigns_sessions(
    gm_client, campaign, confirmed_session, foreign_id, field
):
    def body(session_id):
        many = field == "session_appearance_ids"
        return {field: [session_id] if many else session_id}

    url = f"/api/campaigns/{campaign.id}/lore"
    page = {"title": "Bastian", "entry_type": "npc", "body": "A smith."}

    refused = await gm_client.post(url, json={**page, **body(foreign_id)})
    assert refused.status_code == 400
    assert refused.json()["detail"] == "That session isn't in this campaign."

    own = str(confirmed_session.id)
    made = await gm_client.post(url, json={**page, **body(own)})
    assert made.status_code == 201
    page_url = f"{url}/{made.json()['id']}"
    refused = await gm_client.patch(page_url, json=body(foreign_id))
    assert refused.status_code == 400
    assert (await gm_client.patch(page_url, json=body(own))).status_code == 200
    kept = (await gm_client.get(page_url)).json()["entry"]
    assert kept[field] == body(own)[field]


async def test_a_milestone_links_only_its_own_campaigns_sessions(
    gm_client, campaign, confirmed_session, foreign_id
):
    url = f"/api/campaigns/{campaign.id}/milestones"
    refused = await gm_client.post(url, json={"title": "M", "session_id": foreign_id})
    assert refused.status_code == 400

    made = await gm_client.post(
        url, json={"title": "M", "session_id": str(confirmed_session.id)}
    )
    assert made.status_code == 201
    one = f"{url}/{made.json()['id']}"
    refused = await gm_client.patch(one, json={"session_id": foreign_id})
    assert refused.status_code == 400
    cleared = await gm_client.patch(one, json={"session_id": None})
    assert cleared.status_code == 200
    assert cleared.json()["session_id"] is None


async def test_a_handouts_reveals_are_read_in_its_own_campaign(
    gm_client, campaign, elsewhere, db
):
    page = LoreEntry(
        campaign_id=elsewhere.campaign_id,
        entry_type=LoreType.document,
        title="Their letter",
        body="",
    )
    db.add(page)
    await db.flush()
    db.add(
        ShelfReveal(
            session_id=elsewhere.id,
            lore_entry_id=page.id,
            title="Their letter",
            player_text="",
            targets=[],
            audience_kind="table",
        )
    )
    await db.flush()

    response = await gm_client.get(
        f"/api/campaigns/{campaign.id}/lore/{page.id}/reveals"
    )

    assert response.status_code == 404
