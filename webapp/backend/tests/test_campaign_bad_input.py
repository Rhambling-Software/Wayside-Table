"""Ordinary mistakes in a request get an answer about the request, and two
people doing the same thing at once both get an ordinary one (#1633)."""

import asyncio
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_arc import ArcStatus, CampaignArc
from app.models.campaign_character import CampaignCharacter
from app.models.campaign_invite import CampaignInvite, CampaignJoinRequest
from app.models.lore_entry import LoreEntry, LoreType
from app.models.user import User
from app.services import campaign_character_service, campaign_service, invite_service

BIG = 3_000_000_000


@pytest.mark.parametrize(
    "body",
    [
        {field: None}
        for field in (
            "name",
            "recap_email_enabled",
            "journal_entry_enabled",
            "players_can_add_loot",
            "highlights_max_quotes",
            "highlights_in_discord",
            "attendance_autofill",
            "recording_chime",
            "recap_in_reminder",
        )
    ]
    + [
        {"name": ""},
        {"name": "   "},
        {"vote_auto_close_hours": BIG},
        {"vote_auto_close_hours": 0},
        {"quorum_min_players": BIG},
    ],
)
async def test_a_setting_that_cannot_be_stored_is_refused(gm_client, campaign, body):
    r = await gm_client.patch(f"/api/campaigns/{campaign.id}", json=body)
    assert r.status_code == 422, r.text


async def test_a_setting_left_out_or_that_may_be_empty_is_not_refused(
    gm_client, campaign
):
    body = {"vote_auto_close_hours": None, "description": None, "name": " The Weir "}
    r = await gm_client.patch(f"/api/campaigns/{campaign.id}", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "The Weir"


@pytest.mark.parametrize("name", ["", "  "])
async def test_a_new_campaign_needs_a_name(gm_client, name):
    r = await gm_client.post("/api/campaigns", json={"name": name})
    assert r.status_code == 422, r.text


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("loot", {"name": "Rope", "qty": BIG}),
        ("xp", {"amount": BIG, "scope": "party"}),
        ("xp", {"amount": -BIG, "scope": "party"}),
    ],
)
async def test_a_number_no_column_holds_is_refused(gm_client, campaign, path, body):
    r = await gm_client.post(f"/api/campaigns/{campaign.id}/{path}", json=body)
    assert r.status_code == 422, r.text


@pytest.mark.parametrize(
    ("path", "made", "bodies"),
    [
        ("loot", {"name": "Rope"}, [{"name": None}, {"qty": None}, {"qty": BIG}]),
        ("milestones", {"title": "The bell rang"}, [{"title": None}]),
        ("npcs", {"name": "Aldous Pellow"}, [{"name": None}]),
        ("planning/arcs", {"title": "The boats"}, [{"sort_order": BIG}]),
    ],
)
async def test_an_edit_that_cannot_be_stored_is_refused(
    gm_client, campaign, path, made, bodies
):
    url = f"/api/campaigns/{campaign.id}/{path}"
    r = await gm_client.post(url, json=made)
    assert r.status_code == 201, r.text
    for body in bodies:
        r2 = await gm_client.patch(f"{url}/{r.json()['id']}", json=body)
        assert r2.status_code == 422, (body, r2.text)


async def test_whether_a_quest_is_a_main_one_is_yes_or_no(gm_client, db, campaign):
    page = LoreEntry(
        campaign_id=campaign.id, entry_type=LoreType.quest, title="The boats", body=""
    )
    db.add(page)
    await db.flush()
    url = f"/api/campaigns/{campaign.id}/lore/{page.id}/quest"
    assert (await gm_client.patch(url, json={"main": None})).status_code == 422


async def test_adding_someone_who_does_not_exist_is_not_found(gm_client, db, campaign):
    gone = User(
        oidc_sub="gone", oidc_issuer="t", display_name="Deleted user", is_system=True
    )
    db.add(gone)
    await db.flush()
    for user_id in (uuid.uuid4(), gone.id):
        r = await gm_client.post(
            f"/api/campaigns/{campaign.id}/members", json={"user_id": str(user_id)}
        )
        assert r.status_code == 404, r.text


# ── Two GMs in one arc ───────────────────────────────────────────────────────


async def test_an_arc_changed_since_it_was_opened_is_not_written_over(
    gm_client, db, campaign
):
    arc = CampaignArc(
        campaign_id=campaign.id,
        title="The boats",
        status=ArcStatus.planned,
        sort_order=1,
        updated_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
    )
    db.add(arc)
    await db.flush()
    url = f"/api/campaigns/{campaign.id}/planning/arcs/{arc.id}"
    opened = arc.updated_at.isoformat()
    first = await gm_client.patch(
        url, json={"notes": "Counted twice.", "expected_updated_at": opened}
    )
    assert first.status_code == 200, first.text
    second = await gm_client.patch(
        url, json={"notes": "Never counted.", "expected_updated_at": opened}
    )
    assert second.status_code == 409
    await db.refresh(arc)
    assert arc.notes == "Counted twice."
    # A client that names no version writes as it always did.
    assert (await gm_client.patch(url, json={"notes": "Later."})).status_code == 200


async def test_an_arcs_notes_can_be_cleared_and_moving_it_keeps_its_version(
    gm_client, db, campaign
):
    old = datetime(2026, 5, 1, tzinfo=timezone.utc)
    arcs = [
        CampaignArc(
            campaign_id=campaign.id,
            title=title,
            status=ArcStatus.planned,
            sort_order=n,
            notes="Counted twice.",
            updated_at=old,
        )
        for n, title in enumerate(("The boats", "The bell"), start=1)
    ]
    db.add_all(arcs)
    await db.flush()
    url = f"/api/campaigns/{campaign.id}/planning/arcs"
    ids = [str(a.id) for a in reversed(arcs)]
    moved = await gm_client.put(f"{url}/order", json={"ids": ids})
    assert [a["title"] for a in moved.json()] == ["The bell", "The boats"]
    for arc in arcs:
        await db.refresh(arc)
        assert arc.updated_at == old
    r = await gm_client.patch(f"{url}/{ids[0]}", json={"title": "The big bell"})
    assert r.json()["notes"] == "Counted twice."
    r = await gm_client.patch(f"{url}/{ids[0]}", json={"notes": None})
    assert r.json()["notes"] is None


# ── Two at the same moment ───────────────────────────────────────────────────


@pytest.fixture
async def table(engine):
    """A campaign, its GM and one more person, committed: the per-test ``db``
    never commits, and two connections have to see the same rows."""
    tag = uuid.uuid4().hex[:10]
    async with AsyncSession(engine, expire_on_commit=False) as db:
        gm, person = (
            User(oidc_sub=f"{who}-{tag}", oidc_issuer="race", display_name=who)
            for who in ("gm", "person")
        )
        db.add_all([gm, person])
        await db.flush()
        campaign = Campaign(name=f"Race {tag}", owner_id=gm.id)
        db.add(campaign)
        await db.flush()
        db.add(
            CampaignMember(campaign_id=campaign.id, user_id=gm.id, role=MemberRole.gm)
        )
        await db.commit()
    yield campaign.id, person.id, tag
    async with AsyncSession(engine) as db:
        await db.execute(delete(Campaign).where(Campaign.id == campaign.id))
        await db.execute(delete(User).where(User.id.in_([gm.id, person.id])))
        await db.commit()


async def both(engine, first, second):
    """*first* holds its work uncommitted while *second* starts; what each
    returned, or the error it raised."""

    async def run(db, work):
        try:
            out = await work(db)
            await db.commit()
            return out
        except Exception as exc:
            await db.rollback()
            return exc

    async with (
        AsyncSession(engine, expire_on_commit=False) as a,
        AsyncSession(engine, expire_on_commit=False) as b,
    ):
        done = await first(a)
        task = asyncio.create_task(run(b, second))
        await asyncio.sleep(0.5)  # long enough for it to reach the lock
        await a.commit()
        return done, await asyncio.wait_for(task, timeout=15)


async def players(engine, campaign_id) -> int:
    async with AsyncSession(engine) as db:
        return await db.scalar(
            select(func.count())
            .select_from(CampaignMember)
            .where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.role == MemberRole.player,
            )
        )


async def test_two_invites_opened_at_once_join_once(engine, table):
    campaign_id, person_id, tag = table
    async with AsyncSession(engine) as db:
        for n in "ab":
            db.add(CampaignInvite(campaign_id=campaign_id, code=f"{n}-{tag}"))
        await db.commit()

    def redeem(code):
        async def work(db):
            person = await db.get(User, person_id)
            return (await invite_service.redeem_invite(db, code, person)).outcome

        return work

    got = await both(engine, redeem(f"a-{tag}"), redeem(f"b-{tag}"))
    assert got == ("joined", "already_member")
    assert await players(engine, campaign_id) == 1


async def test_two_gms_approving_one_request_both_succeed(engine, table):
    campaign_id, person_id, _ = table
    async with AsyncSession(engine, expire_on_commit=False) as db:
        request = CampaignJoinRequest(campaign_id=campaign_id, user_id=person_id)
        db.add(request)
        await db.commit()

    # The second GM's page read the request before the first one's answer.
    async def approve(db):
        mine = await db.get(CampaignJoinRequest, request.id)
        return await invite_service.approve_join_request(db, mine)

    assert await both(engine, approve, approve) == (None, None)
    assert await players(engine, campaign_id) == 1


async def test_adding_someone_who_is_just_joining_says_they_are_a_member(engine, table):
    campaign_id, person_id, tag = table
    async with AsyncSession(engine) as db:
        db.add(CampaignInvite(campaign_id=campaign_id, code=tag))
        await db.commit()

    async def redeem(db):
        person = await db.get(User, person_id)
        return (await invite_service.redeem_invite(db, tag, person)).outcome

    async def add(db):
        return await campaign_service.add_member(db, campaign_id, person_id)

    joined, refused = await both(engine, redeem, add)
    assert joined == "joined"
    assert isinstance(refused, ValueError) and "already a member" in str(refused)


async def test_two_characters_made_active_at_once_leave_one(engine, table):
    campaign_id, person_id, _ = table
    async with AsyncSession(engine, expire_on_commit=False) as db:
        db.add(
            CampaignMember(
                campaign_id=campaign_id, user_id=person_id, role=MemberRole.player
            )
        )
        await db.flush()
        cast = [
            CampaignCharacter(
                campaign_id=campaign_id, user_id=person_id, name=name, is_active=False
            )
            for name in ("Ossian", "Wren")
        ]
        db.add_all(cast)
        await db.commit()

    def play(character):
        async def work(db):
            # Read before the lock, as the route's own checks do.
            await campaign_character_service.list_characters(db, campaign_id, person_id)
            out = await campaign_character_service.set_active(
                db, campaign_id, person_id, character.id
            )
            return out.name

        return work

    assert await both(engine, play(cast[0]), play(cast[1])) == ("Ossian", "Wren")
    async with AsyncSession(engine) as db:
        active = await db.scalars(
            select(CampaignCharacter.name).where(
                CampaignCharacter.campaign_id == campaign_id,
                CampaignCharacter.is_active.is_(True),
            )
        )
        assert list(active) == ["Wren"]
