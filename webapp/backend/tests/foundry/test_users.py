"""Foundry users, and which member each is (#1427, D368).

Contract: docs/design/foundry-members.md ("Foundry users") and
docs/design/foundry-play-record.md (erasure, whispers, typed chat).
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models.campaign import CampaignMember, MemberRole
from app.models.foundry import FoundryEvent, FoundryUser
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.services import foundry_members, foundry_play, play_evidence
from app.services.play_evidence import PlayEvidence, PlayLine
from tests.foundry.conftest import make_world
from tests.foundry.test_members import (
    KEYS,
    NOW,
    add_character,
    sent_actor,
    url,
)

T0 = datetime(2026, 11, 23, 20, 0, tzinfo=timezone.utc)


async def world_for(db, campaign, gm_user):
    return await make_world(db, campaign, gm_user)


async def make_member(db, campaign, name, role=MemberRole.player) -> User:
    user = User(
        oidc_sub=f"fu-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name=name,
        email=f"{uuid.uuid4()}@test.example",
    )
    db.add(user)
    await db.flush()
    db.add(CampaignMember(campaign_id=campaign.id, user_id=user.id, role=role))
    await db.flush()
    return user


def fu(uid, name, gm=False):
    return {"id": uid, "name": name, "isGM": gm}


async def store(db, campaign, world, actors, users):
    data = {"actors": list(actors), "users": list(users)}
    clean = foundry_members.validate_snapshot(data, KEYS)
    assert clean is not None
    await foundry_members.store_snapshot(
        db,
        campaign.id,
        world.id,
        clean,
        NOW,
        users=foundry_members.validate_users(data),
    )
    await db.flush()


async def users_in(db):
    return {
        u.user_id: u
        for u in (
            await db.execute(
                select(FoundryUser).execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    }


# ── Linking ──────────────────────────────────────────────────────────────────


async def test_a_user_who_owns_a_linked_character_is_that_member(
    db, pf2e_campaign, gm_user
):
    world = await world_for(db, pf2e_campaign, gm_user)
    ann = await make_member(db, pf2e_campaign, "Ann")
    await add_character(db, pf2e_campaign, ann, "Skell Eton")
    await store(
        db,
        pf2e_campaign,
        world,
        [sent_actor("A1", "Skell Eton", owner_ids=["U1"])],
        [fu("U1", "annie"), fu("U2", "lurker")],
    )
    users = await users_in(db)
    assert users["U1"].member_user_id == ann.id
    assert users["U1"].link_source == "auto"
    assert users["U2"].member_user_id is None


async def test_owning_characters_of_two_members_links_to_nobody(
    db, pf2e_campaign, gm_user
):
    world = await world_for(db, pf2e_campaign, gm_user)
    ann = await make_member(db, pf2e_campaign, "Ann")
    bo = await make_member(db, pf2e_campaign, "Bo")
    await add_character(db, pf2e_campaign, ann, "Skell")
    await add_character(db, pf2e_campaign, bo, "Brenna")
    await store(
        db,
        pf2e_campaign,
        world,
        [
            sent_actor("A1", "Skell", owner_ids=["U1"]),
            sent_actor("A2", "Brenna", owner_ids=["U1"]),
        ],
        [fu("U1", "shared")],
    )
    assert (await users_in(db))["U1"].member_user_id is None


async def test_a_gm_user_matches_a_gm_member_by_name_when_exactly_one(
    db, pf2e_campaign, gm_user
):
    world = await world_for(db, pf2e_campaign, gm_user)
    await store(
        db,
        pf2e_campaign,
        world,
        [],
        [fu("G1", "  test GM ", gm=True), fu("G2", "Other", gm=True)],
    )
    users = await users_in(db)
    assert users["G1"].member_user_id == gm_user.id
    assert users["G1"].link_source == "auto"
    assert users["G2"].member_user_id is None


async def test_two_gm_members_with_the_name_link_to_nobody(db, pf2e_campaign, gm_user):
    world = await world_for(db, pf2e_campaign, gm_user)
    await make_member(db, pf2e_campaign, "Test GM", role=MemberRole.gm)
    await store(db, pf2e_campaign, world, [], [fu("G1", "Test GM", gm=True)])
    assert (await users_in(db))["G1"].member_user_id is None


async def test_a_gm_name_never_links_a_player_user(db, pf2e_campaign, gm_user):
    world = await world_for(db, pf2e_campaign, gm_user)
    await store(db, pf2e_campaign, world, [], [fu("U1", "Test GM", gm=False)])
    # Not a GM in Foundry: only ownership can link it.
    assert (await users_in(db))["U1"].member_user_id is None


async def test_a_gm_link_survives_a_refresh_and_beats_ownership(
    db, pf2e_campaign, gm_user
):
    world = await world_for(db, pf2e_campaign, gm_user)
    ann = await make_member(db, pf2e_campaign, "Ann")
    bo = await make_member(db, pf2e_campaign, "Bo")
    await add_character(db, pf2e_campaign, ann, "Skell")
    actors = [sent_actor("A1", "Skell", owner_ids=["U1"])]
    await store(db, pf2e_campaign, world, actors, [fu("U1", "u")])
    await foundry_members.set_user_link(db, pf2e_campaign.id, "U1", bo.id)
    await store(db, pf2e_campaign, world, actors, [fu("U1", "renamed")])
    row = (await users_in(db))["U1"]
    assert (row.member_user_id, row.link_source, row.name) == (bo.id, "gm", "renamed")


async def test_unlinking_goes_back_to_automatic_and_an_auto_link_is_recomputed(
    db, pf2e_campaign, gm_user
):
    world = await world_for(db, pf2e_campaign, gm_user)
    ann = await make_member(db, pf2e_campaign, "Ann")
    char = await add_character(db, pf2e_campaign, ann, "Skell")
    actors = [sent_actor("A1", "Skell", owner_ids=["U1"])]
    await store(db, pf2e_campaign, world, actors, [fu("U1", "u")])
    assert (await users_in(db))["U1"].member_user_id == ann.id
    # The character's link is removed: the user no longer is anyone.
    await foundry_members.set_link(db, pf2e_campaign.id, char.id, None)
    assert (await users_in(db))["U1"].member_user_id is None
    await foundry_members.set_user_link(db, pf2e_campaign.id, "U1", None)
    assert (await users_in(db))["U1"].link_source is None


async def test_set_user_link_refuses_a_stranger_and_an_unknown_user(
    db, pf2e_campaign, gm_user
):
    world = await world_for(db, pf2e_campaign, gm_user)
    await store(db, pf2e_campaign, world, [], [fu("U1", "u")])
    stranger = User(
        oidc_sub=f"x-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Stranger",
        email="s@test.example",
    )
    db.add(stranger)
    await db.flush()
    with pytest.raises(foundry_members.MemberError) as e:
        await foundry_members.set_user_link(db, pf2e_campaign.id, "U1", stranger.id)
    assert e.value.status_code == 404
    with pytest.raises(foundry_members.MemberError) as e:
        await foundry_members.set_user_link(db, pf2e_campaign.id, "NOPE", gm_user.id)
    assert e.value.status_code == 422


async def test_unpairing_clears_the_users(db, pf2e_campaign, gm_user):
    from app.services import foundry_link

    world = await world_for(db, pf2e_campaign, gm_user)
    await store(db, pf2e_campaign, world, [], [fu("G1", "Test GM", gm=True)])
    assert (await users_in(db))["G1"].member_user_id == gm_user.id
    await foundry_link.unpair_world(db, pf2e_campaign.id)
    await db.flush()
    assert await users_in(db) == {}


def test_validate_users_and_owner_ids_are_checked_again():
    data = {
        "actors": [
            {
                "id": "A1",
                "name": "Skell",
                "owner_ids": ["ok1", "Actor.bad", 5, "ok1"],
                "values": {},
            }
        ],
        "users": [
            fu("U1", "Ann"),
            fu("a/b", "Bad id"),
            fu("U2", "   "),
            {"id": "U3", "name": "Cap" * 100, "isGM": "yes"},
            "junk",
        ],
    }
    (actor,) = foundry_members.validate_snapshot(data, KEYS)
    assert actor["owner_ids"] == ["ok1"]
    users = foundry_members.validate_users(data)
    assert [u["user_id"] for u in users] == ["U1", "U3"]
    assert users[1]["is_gm"] is False and len(users[1]["name"]) == 100
    # None sent (an older module) leaves the stored users alone; too many is refused.
    assert foundry_members.validate_users({"actors": []}) is None
    big = {"users": [fu(f"U{i}", "n") for i in range(51)]}
    assert foundry_members.validate_users(big) is None


# ── The routes ───────────────────────────────────────────────────────────────


async def test_actors_route_lists_users_and_the_gm_can_link_one(
    db, pf2e_campaign, gm_user, gm_client
):
    world = await world_for(db, pf2e_campaign, gm_user)
    ann = await make_member(db, pf2e_campaign, "Ann")
    await store(db, pf2e_campaign, world, [], [fu("U1", "annie")])
    body = (await gm_client.get(url(pf2e_campaign, "/actors"))).json()
    assert body["users"] == [
        {
            "user_id": "U1",
            "name": "annie",
            "is_gm": False,
            "member_id": None,
            "link_source": None,
        }
    ]
    r = await gm_client.put(
        url(pf2e_campaign, "/users/U1"), json={"member_id": str(ann.id)}
    )
    assert r.status_code == 200, r.text
    assert r.json()["user"]["member_id"] == str(ann.id)
    assert r.json()["user"]["link_source"] == "gm"
    r = await gm_client.put(url(pf2e_campaign, "/users/U1"), json={"member_id": None})
    assert r.json()["user"]["member_id"] is None
    r = await gm_client.put(url(pf2e_campaign, "/users/U9"), json={"member_id": None})
    assert r.status_code == 422
    r = await gm_client.put(
        url(pf2e_campaign, "/users/a%2Fb"), json={"member_id": None}
    )
    assert r.status_code in (404, 422)


async def test_user_link_route_refuses_a_player(campaign_with_player, player_client):
    path = url(campaign_with_player, "/users/U1")
    assert (await player_client.put(path, json={"member_id": None})).status_code == 403


async def test_user_link_route_refuses_signed_out(campaign, anon_client):
    path = url(campaign, "/users/U1")
    assert (await anon_client.put(path, json={"member_id": None})).status_code == 401


# ── Whispers ─────────────────────────────────────────────────────────────────


async def played_session(db, campaign, gm_user) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title="Play",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        recording_t0=T0,
    )
    db.add(s)
    await db.flush()
    return s


def event(session, sid, seconds, audience="gm", **kw):
    return FoundryEvent(
        campaign_id=session.campaign_id,
        session_id=session.id,
        source_id=sid,
        at=T0 + timedelta(seconds=seconds),
        kind=kw.pop("kind", "chat"),
        audience=audience,
        actor_name=kw.pop("actor_name", "Mira"),
        user_name=kw.pop("user_name", "annie"),
        summary=kw.pop("summary", f"{sid} line"),
        data=kw.pop("data", {"text": sid}),
        **kw,
    )


async def test_a_whisper_between_players_reaches_only_those_members(
    db, campaign, gm_user, player_client, player_user
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    world = await world_for(db, campaign, gm_user)
    bo = await make_member(db, campaign, "Bo")
    session = await played_session(db, campaign, gm_user)
    # The test player is the recipient; Bo wrote it; a third whisper is not theirs.
    db.add_all(
        [
            FoundryUser(
                campaign_id=campaign.id,
                world_id=world.id,
                user_id="FP",
                name="p",
                member_user_id=player_user.id,
                link_source="gm",
                whisper_access=True,
                synced_at=NOW,
            ),
            FoundryUser(
                campaign_id=campaign.id,
                world_id=world.id,
                user_id="FB",
                name="b",
                member_user_id=bo.id,
                link_source="gm",
                whisper_access=True,
                synced_at=NOW,
            ),
            event(session, "pub", 1, audience="public"),
            event(
                session,
                "w1",
                2,
                author_user_id="FB",
                whisper_user_ids=["FP", "GMID"],
            ),
            event(session, "w2", 3, author_user_id="FB", whisper_user_ids=["FX"]),
            # Blind and unknown-recipient events stay with the GMs.
            event(session, "blind", 4, author_user_id="FP"),
            event(session, "gmroll", 5, kind="roll", whisper_user_ids=["GMID"]),
        ]
    )
    await db.flush()
    seen = [
        e["summary"]
        for e in (await player_client.get(f"/api/sessions/{session.id}/play")).json()
    ]
    assert seen == ["pub line", "w1 line"]


async def test_the_sender_sees_their_own_whisper_and_the_gm_sees_all(
    db, campaign, gm_user, gm_client
):
    world = await world_for(db, campaign, gm_user)
    session = await played_session(db, campaign, gm_user)
    db.add_all(
        [
            event(session, "w1", 2, author_user_id="FB", whisper_user_ids=["FP"]),
            event(session, "blind", 3),
        ]
    )
    await db.flush()
    assert world is not None
    body = (await gm_client.get(f"/api/sessions/{session.id}/play")).json()
    assert [e["summary"] for e in body] == ["w1 line", "blind line"]


async def test_the_sender_member_reads_a_whisper_they_sent(
    db, campaign, gm_user, player_client, player_user
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    world = await world_for(db, campaign, gm_user)
    session = await played_session(db, campaign, gm_user)
    db.add_all(
        [
            FoundryUser(
                campaign_id=campaign.id,
                world_id=world.id,
                user_id="FP",
                name="p",
                member_user_id=player_user.id,
                link_source="auto",
                whisper_access=True,
                synced_at=NOW,
            ),
            event(session, "sent", 2, author_user_id="FP", whisper_user_ids=["GMID"]),
        ]
    )
    await db.flush()
    body = (await player_client.get(f"/api/sessions/{session.id}/play")).json()
    assert [e["summary"] for e in body] == ["sent line"]
    assert body[0]["audience"] == "gm"


async def test_a_whisper_never_reaches_the_transcript_or_the_summary(
    db, campaign, gm_user
):
    session = await played_session(db, campaign, gm_user)
    db.add(event(session, "w1", 2, author_user_id="FB", whisper_user_ids=["FP"]))
    await db.flush()
    evidence = await play_evidence.load(db, session)
    assert not evidence.lines


def test_the_module_ids_are_validated_on_the_server():
    raw = foundry_play.validate_event(
        {
            "id": "chat:1",
            "kind_hint": "chat",
            "author_id": "abc123",
            "whisper_ids": ["u1", "Actor.x", "u1", 7, "u2"],
        },
        set(),
    )
    assert raw["author_id"] == "abc123"
    assert raw["whisper_ids"] == ["u1", "u2"]
    bad = foundry_play.validate_event(
        {"id": "chat:2", "kind_hint": "chat", "author_id": "../x"}, set()
    )
    assert bad["author_id"] is None and bad["whisper_ids"] == []


# ── Typed lines: who owns them ───────────────────────────────────────────────


def chat_line(actor_doc, author, actor="Skell", user="annie"):
    return PlayLine(
        5,
        "chat",
        actor,
        user,
        f"{actor}: hi",
        text="hi",
        actor_document_id=actor_doc,
        author_user_id=author,
    )


def test_a_typed_line_is_owned_by_its_authors_member():
    ev = PlayEvidence(lines=[chat_line(None, "FA")])
    (seg,) = play_evidence.typed_chat_segments(ev, 100, {}, {"FA": "member-a"})
    assert seg["track_owner_id"] == "member-a"
    assert seg["speaker"] == "[typed] Skell"
    # No author link: the actor's member, as before. Neither: no owner.
    ev = PlayEvidence(lines=[chat_line("A1", "FA")])
    (seg,) = play_evidence.typed_chat_segments(ev, 100, {"A1": "member-b"}, {})
    assert seg["track_owner_id"] == "member-b"
    (seg,) = play_evidence.typed_chat_segments(ev, 100, {}, {})
    assert "track_owner_id" not in seg


def test_typing_as_another_members_character_is_the_authors_line():
    ev = PlayEvidence(lines=[chat_line("A1", "FA", actor="Brenna", user="annie")])
    (seg,) = play_evidence.typed_chat_segments(
        ev, 100, {"A1": "member-b"}, {"FA": "member-a"}
    )
    assert seg["track_owner_id"] == "member-a"
    assert seg["speaker"] == "[typed] annie"
    assert "Brenna" not in seg["speaker"]
    # The same member typing as their own character keeps the character's name.
    (own,) = play_evidence.typed_chat_segments(
        ev, 100, {"A1": "member-a"}, {"FA": "member-a"}
    )
    assert own["speaker"] == "[typed] Brenna"


async def test_author_owners_resolves_through_the_links(db, campaign, gm_user):
    world = await world_for(db, campaign, gm_user)
    ann = await make_member(db, campaign, "Ann")
    db.add(
        FoundryUser(
            campaign_id=campaign.id,
            world_id=world.id,
            user_id="FA",
            name="a",
            member_user_id=ann.id,
            link_source="gm",
            synced_at=NOW,
        )
    )
    await db.flush()
    ev = PlayEvidence(lines=[chat_line(None, "FA"), chat_line(None, "ZZ")])
    assert await play_evidence.author_owners(db, campaign.id, ev) == {"FA": str(ann.id)}


# ── Erasure ──────────────────────────────────────────────────────────────────


async def erasure_world(db):
    from tests.foundry.test_play_record import seeded_erasure

    data = await seeded_erasure(db)
    world = await make_world(db, data["campaign"], data["gm"])
    return data, world


def link(data, world, uid, member):
    return FoundryUser(
        campaign_id=data["campaign"].id,
        world_id=world.id,
        user_id=uid,
        name=uid,
        member_user_id=member.id,
        link_source="gm",
        synced_at=NOW,
    )


async def chat_events(db):
    return {
        e.source_id: e
        for e in (
            await db.execute(
                select(FoundryEvent).execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    }


def authored(data, sid, author, actor_doc=None):
    return FoundryEvent(
        campaign_id=data["campaign"].id,
        session_id=data["session"].id,
        source_id=sid,
        at=T0,
        kind="chat",
        audience="public",
        actor_name="Someone",
        actor_document_id=actor_doc,
        author_user_id=author,
        summary="Someone: private words",
        data={"text": "private words"},
    )


async def test_typed_chat_from_an_unlinked_actor_is_erased_by_its_author(db):
    from app.tasks.reminder_tasks import run_member_erasure

    data, world = await erasure_world(db)
    db.add_all(
        [
            link(data, world, "FBOB", data["member"]),
            link(data, world, "FGM", data["gm"]),
            authored(data, "u1", "FBOB", actor_doc="NOCHARACTER"),
            authored(data, "u2", "FBOB"),
            authored(data, "u3", "FGM", actor_doc="NOCHARACTER"),
        ]
    )
    await db.flush()
    result = await run_member_erasure(db, data["campaign"].id, data["member"].id)
    events = await chat_events(db)
    assert events["u1"].data == {"text": "[removed]"}
    assert events["u2"].data == {"text": "[removed]"}
    assert events["u3"].data == {"text": "private words"}
    assert result["foundry_chat_cleared"] == 4  # m1, m2 by actor, u1, u2


async def test_a_member_removed_first_is_still_found_by_the_queued_user_ids(db):
    from sqlalchemy import delete

    from app.tasks.reminder_tasks import run_member_erasure

    data, world = await erasure_world(db)
    db.add_all(
        [link(data, world, "FBOB", data["member"]), authored(data, "u1", "FBOB")]
    )
    await db.flush()
    ids = await foundry_members.member_foundry_user_ids(
        db, data["campaign"].id, data["member"].id
    )
    assert ids == ["FBOB"]
    # What removing them and unpairing leaves: no link to read any more.
    await db.execute(delete(FoundryUser))
    await db.flush()
    await run_member_erasure(
        db, data["campaign"].id, data["member"].id, foundry_user_ids=ids
    )
    assert (await chat_events(db))["u1"].data == {"text": "[removed]"}


async def test_typing_as_a_members_character_is_not_erased_with_that_member(db):
    from app.tasks.reminder_tasks import run_member_erasure

    data, world = await erasure_world(db)
    # The GM's Foundry user typed as Bob's character (act1).
    db.add_all(
        [link(data, world, "FGM", data["gm"]), authored(data, "spoof", "FGM", "act1")]
    )
    await db.flush()
    await run_member_erasure(db, data["campaign"].id, data["member"].id)
    events = await chat_events(db)
    assert events["spoof"].data == {"text": "private words"}
    assert events["m1"].data == {"text": "[removed]"}  # Bob's own, unauthored


async def test_the_erase_endpoint_passes_the_members_user_ids(admin_client, db):
    from unittest.mock import patch

    data, world = await erasure_world(db)
    db.add(link(data, world, "FBOB", data["member"]))
    await db.flush()
    with patch("app.tasks.reminder_tasks.erase_member_recordings.delay") as delay:
        resp = await admin_client.post(
            f"/api/campaigns/{data['campaign'].id}/members/"
            f"{data['member'].id}/erase-recordings"
        )
    assert resp.status_code == 202, resp.text
    assert delay.call_args.kwargs["foundry_user_ids"] == ["FBOB"]


# ── Review fixes: blind rolls, redaction, and what may open a whisper ────────


async def test_two_owners_on_one_actor_link_nobody(db, pf2e_campaign, gm_user):
    world = await world_for(db, pf2e_campaign, gm_user)
    ann = await make_member(db, pf2e_campaign, "Ann")
    await add_character(db, pf2e_campaign, ann, "Skell")
    await store(
        db,
        pf2e_campaign,
        world,
        [sent_actor("A1", "Skell", owner_ids=["U1", "U2"])],
        [fu("U1", "a"), fu("U2", "b")],
    )
    users = await users_in(db)
    assert users["U1"].member_user_id is None and users["U2"].member_user_id is None


async def test_a_member_who_would_get_two_automatic_users_gets_neither(
    db, pf2e_campaign, gm_user
):
    world = await world_for(db, pf2e_campaign, gm_user)
    ann = await make_member(db, pf2e_campaign, "Ann")
    await add_character(db, pf2e_campaign, ann, "Skell")
    await add_character(db, pf2e_campaign, ann, "Brenna", is_active=False)
    await store(
        db,
        pf2e_campaign,
        world,
        [
            sent_actor("A1", "Skell", owner_ids=["U1"]),
            sent_actor("A2", "Brenna", owner_ids=["U2"]),
        ],
        [fu("U1", "a"), fu("U2", "b")],
    )
    users = await users_in(db)
    assert users["U1"].member_user_id is None and users["U2"].member_user_id is None
    # A GM can still say which is theirs, and that wins.
    await foundry_members.set_user_link(db, pf2e_campaign.id, "U1", ann.id)
    await store(
        db,
        pf2e_campaign,
        world,
        [
            sent_actor("A1", "Skell", owner_ids=["U1"]),
            sent_actor("A2", "Brenna", owner_ids=["U2"]),
        ],
        [fu("U1", "a"), fu("U2", "b")],
    )
    users = await users_in(db)
    assert users["U1"].member_user_id == ann.id
    assert users["U2"].member_user_id is None


async def test_a_name_only_chain_never_opens_a_whisper_but_a_gm_link_does(
    db, pf2e_campaign, gm_user
):
    world = await world_for(db, pf2e_campaign, gm_user)
    ann = await make_member(db, pf2e_campaign, "Ann")
    char = await add_character(db, pf2e_campaign, ann, "Skell Eton")
    actors = [sent_actor("A1", "Skell Eton", owner_ids=["U1"])]
    await store(db, pf2e_campaign, world, actors, [fu("U1", "a")])
    row = (await users_in(db))["U1"]
    # Linked (auto character link by name, auto user link), but only for
    # erasing and attributing, not for reading whispers.
    assert row.member_user_id == ann.id and row.whisper_access is False
    assert await foundry_members.member_foundry_user_ids(
        db, pf2e_campaign.id, ann.id
    ) == ["U1"]
    assert (
        await foundry_members.member_foundry_user_ids(
            db, pf2e_campaign.id, ann.id, whisper_access_only=True
        )
        == []
    )
    # The GM confirms the character's link: the chain is no longer name-only.
    await foundry_members.set_link(db, pf2e_campaign.id, char.id, "A1")
    assert (await users_in(db))["U1"].whisper_access is True
    # A GM-set user link opens it too, and clearing it closes it.
    await foundry_members.set_user_link(db, pf2e_campaign.id, "U1", None)
    await foundry_members.set_link(db, pf2e_campaign.id, char.id, None)
    await foundry_members.set_user_link(db, pf2e_campaign.id, "U1", ann.id)
    assert (await users_in(db))["U1"].whisper_access is True


async def test_a_name_matched_gm_user_never_opens_a_whisper(db, pf2e_campaign, gm_user):
    world = await world_for(db, pf2e_campaign, gm_user)
    await store(db, pf2e_campaign, world, [], [fu("G1", "Test GM", gm=True)])
    row = (await users_in(db))["G1"]
    assert row.member_user_id == gm_user.id and row.whisper_access is False


async def play_batch(db, campaign, gm_user, world, events):
    session = Session(
        campaign_id=campaign.id,
        title="Live",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.in_progress,
        created_by=gm_user.id,
        started_at=T0,
    )
    db.add(session)
    await db.flush()
    from app.foundry.adapters import adapter_for

    result = await foundry_play.store_events(
        db,
        campaign.id,
        world.id,
        adapter_for("pf2e"),
        {"events": events},
        T0 + timedelta(seconds=30),
    )
    await db.flush()
    return session, result


def ev(eid, **kw):
    return {
        "id": eid,
        "kind_hint": "chat",
        "audience": "gm",
        "actor": "Mira",
        "user": "annie",
        "text": f"{eid} text",
        **kw,
    }


async def test_a_blind_roll_is_invisible_to_its_own_author(
    db, campaign, gm_user, player_client, player_user
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    world = await world_for(db, campaign, gm_user)
    db.add(
        FoundryUser(
            campaign_id=campaign.id,
            world_id=world.id,
            user_id="FP",
            name="p",
            member_user_id=player_user.id,
            link_source="gm",
            whisper_access=True,
            synced_at=NOW,
        )
    )
    session, result = await play_batch(
        db,
        campaign,
        gm_user,
        world,
        [
            ev("blind", author_id="FP"),  # a blind roll: no recipients sent
            ev("whisper", author_id="FP", whisper_ids=["GMID"]),
        ],
    )
    assert result.stored == 2
    rows = {
        e.source_id: e
        for e in (
            await db.execute(
                select(FoundryEvent).execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    }
    # SQL NULL, not a JSON null that a "not null" test would let through.
    from sqlalchemy import text

    nulls = (
        await db.execute(
            text(
                "SELECT source_id, whisper_user_ids IS NULL FROM foundry_events"
                " ORDER BY source_id"
            )
        )
    ).all()
    assert [tuple(r) for r in nulls] == [("blind", True), ("whisper", False)]
    assert rows["blind"].whisper_user_ids is None
    seen = (await player_client.get(f"/api/sessions/{session.id}/play")).json()
    assert [e["summary"] for e in seen] == [rows["whisper"].summary]


async def test_a_json_null_recipient_list_and_an_empty_one_fail_closed(
    db, campaign, gm_user, player_client, player_user
):
    from sqlalchemy import text

    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    world = await world_for(db, campaign, gm_user)
    db.add(
        FoundryUser(
            campaign_id=campaign.id,
            world_id=world.id,
            user_id="FP",
            name="p",
            member_user_id=player_user.id,
            link_source="gm",
            whisper_access=True,
            synced_at=NOW,
        )
    )
    session = await played_session(db, campaign, gm_user)
    db.add_all(
        [
            event(session, "empty", 1, author_user_id="FP", whisper_user_ids=[]),
            event(session, "jsonnull", 2, author_user_id="FP"),
        ]
    )
    await db.flush()
    await db.execute(
        text(
            "UPDATE foundry_events SET whisper_user_ids = 'null'::jsonb"
            " WHERE source_id = 'jsonnull'"
        )
    )
    seen = (await player_client.get(f"/api/sessions/{session.id}/play")).json()
    assert seen == []


async def test_a_whisper_naming_a_hidden_creature_reads_redacted_to_its_parties(
    db, campaign, gm_user, player_client, player_user
):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    world = await world_for(db, campaign, gm_user)
    db.add(
        FoundryUser(
            campaign_id=campaign.id,
            world_id=world.id,
            user_id="FP",
            name="p",
            member_user_id=player_user.id,
            link_source="gm",
            whisper_access=True,
            synced_at=NOW,
        )
    )
    session = await played_session(db, campaign, gm_user)
    db.add(
        event(
            session,
            "w",
            1,
            author_user_id="GMID",
            whisper_user_ids=["FP"],
            actor_name="Hidden Lich",
            summary="Hidden Lich whispers a secret",
            public_summary="A creature whispers a secret",
            public_actor_name="A creature",
            public_data={"text": "x"},
        )
    )
    await db.flush()
    (seen,) = (await player_client.get(f"/api/sessions/{session.id}/play")).json()
    assert seen["summary"] == "A creature whispers a secret"
    assert seen["actor_name"] == "A creature"
    assert "Lich" not in str(seen)


async def test_store_builds_the_public_form_of_a_hidden_whisper_or_drops_its_recipients(
    db, campaign, gm_user
):
    world = await world_for(db, campaign, gm_user)
    session, result = await play_batch(
        db,
        campaign,
        gm_user,
        world,
        [
            ev(
                "ok",
                author_id="GMID",
                whisper_ids=["FP"],
                actor="Hidden Lich",
                hidden_names=["actor"],
            ),
        ],
    )
    row = (
        await db.execute(
            select(FoundryEvent)
            .where(FoundryEvent.source_id == "ok")
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert row.audience == "gm"
    assert row.whisper_user_ids == ["FP"]
    assert row.public_actor_name == "A creature"
    assert "Lich" not in (row.public_summary or "")


async def test_erasing_a_member_reaches_the_chat_of_an_ambiguous_candidate_user(db):
    from app.models.campaign_character import CampaignCharacter
    from app.tasks.reminder_tasks import run_member_erasure

    data, world = await erasure_world(db)
    campaign, bob = data["campaign"], data["member"]
    char = (
        await db.execute(
            select(CampaignCharacter).where(
                CampaignCharacter.campaign_id == campaign.id,
                CampaignCharacter.user_id == bob.id,
            )
        )
    ).scalar_one()
    char.foundry_document_id = "BOBACT"
    # Two Foundry users own Bob's character: neither is auto-linked, both are
    # erasure candidates. A third (a GM-linked other user) is not.
    await store(
        db,
        campaign,
        world,
        [sent_actor("BOBACT", "Thoradin", owner_ids=["U1", "U2"])],
        [fu("U1", "a"), fu("U2", "b"), fu("U3", "c")],
    )
    users = await users_in(db)
    assert users["U1"].member_user_id is None and users["U2"].member_user_id is None
    db.add_all(
        [
            authored(data, "o1", "U1"),
            authored(data, "o2", "U2"),
            authored(data, "o3", "U3"),
        ]
    )
    await db.flush()
    # Neither attribution nor whispers use the ambiguous candidates...
    assert await foundry_members.linked_users(db, campaign.id) == {}
    assert (
        await foundry_members.member_foundry_user_ids(
            db, campaign.id, bob.id, whisper_access_only=True
        )
        == []
    )
    # ...but the enqueue-time snapshot and the erasure do.
    ids = await foundry_members.member_foundry_user_ids(db, campaign.id, bob.id)
    assert ids == ["U1", "U2"]
    await run_member_erasure(db, campaign.id, bob.id, foundry_user_ids=ids)
    events = await chat_events(db)
    assert events["o1"].data == {"text": "[removed]"}
    assert events["o2"].data == {"text": "[removed]"}
    assert events["o3"].data == {"text": "private words"}


async def test_a_gm_link_that_makes_the_automatic_candidate_ambiguous_still_erases(
    db, pf2e_campaign, gm_user
):
    world = await world_for(db, pf2e_campaign, gm_user)
    ann = await make_member(db, pf2e_campaign, "Ann")
    await add_character(db, pf2e_campaign, ann, "Skell")
    actors = [sent_actor("A1", "Skell", owner_ids=["U2"])]
    await store(db, pf2e_campaign, world, actors, [fu("U1", "a"), fu("U2", "b")])
    await foundry_members.set_user_link(db, pf2e_campaign.id, "U1", ann.id)
    await store(db, pf2e_campaign, world, actors, [fu("U1", "a"), fu("U2", "b")])
    users = await users_in(db)
    assert users["U2"].member_user_id is None  # ambiguous: no attribution
    assert await foundry_members.member_foundry_user_ids(
        db, pf2e_campaign.id, ann.id
    ) == ["U1", "U2"]
