"""A campaign's scenes (#689, D33, D114; lane 5 PR 1).

Scenes stopped being a free-text tag on each shelf card and became rows of
the campaign. These cover the scene endpoints (make, list with tonight's
counts, rename and reorder, delete that keeps the cards, and its undo), filing
a card by ``scene_id``, the old page's file-by-name path, and a scene riding
along with a carried or copied card.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.scene import Scene
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.services import scene_service


def _scenes(campaign: Campaign) -> str:
    return f"/api/campaigns/{campaign.id}/scenes"


async def _note_card(client: AsyncClient, session: Session) -> str:
    resp = await client.post(
        f"/api/sessions/{session.id}/shelf", json={"card_kind": "note"}
    )
    assert resp.status_code == 201
    return resp.json()["id"]


async def _file(client: AsyncClient, session: Session, card_id: str, body: dict):
    return await client.patch(f"/api/sessions/{session.id}/shelf/{card_id}", json=body)


async def _shelf(client: AsyncClient, session: Session) -> dict[str, dict]:
    resp = await client.get(f"/api/sessions/{session.id}/shelf")
    assert resp.status_code == 200
    return {c["id"]: c for c in resp.json()}


async def _other_campaign(db: AsyncSession, gm_user: User) -> Campaign:
    """Another campaign the same GM runs: GM-ness is per campaign, and a scene
    is its campaign's alone."""
    other = Campaign(name="Hollow & Ash", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    db.add(CampaignMember(campaign_id=other.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()
    return other


def _session(campaign: Campaign, gm_user: User, *, days: int, title: str) -> Session:
    return Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=days),
        created_by=gm_user.id,
    )


# ── Making scenes ────────────────────────────────────────────────────────────


async def test_a_scene_is_made_cleaned_and_at_the_end_of_the_bar(
    gm_client: AsyncClient, campaign: Campaign, gm_user: User
):
    first = await gm_client.post(
        _scenes(campaign), json={"name": "  The   coast\troad "}
    )
    assert first.status_code == 201
    body = first.json()
    assert body["name"] == "The coast road"
    assert body["campaign_id"] == str(campaign.id)
    assert body["sort"] == 0
    assert body["deleted_at"] is None
    assert body["card_count"] is None

    second = await gm_client.post(_scenes(campaign), json={"name": "Sallow Reach"})
    assert second.json()["sort"] == 1


async def test_a_name_taken_ignoring_case_and_spacing_is_a_409_naming_the_scene(
    gm_client: AsyncClient, campaign: Campaign
):
    made = (await gm_client.post(_scenes(campaign), json={"name": "The docks"})).json()

    again = await gm_client.post(_scenes(campaign), json={"name": " the  DOCKS"})
    assert again.status_code == 409
    body = again.json()
    assert body["detail"] == "There is already a scene called “The docks”."
    assert body["scene"]["id"] == made["id"]

    listed = (await gm_client.get(_scenes(campaign))).json()
    assert [s["name"] for s in listed] == ["The docks"]


@pytest.mark.parametrize("change", ["create", "rename", "restore"])
async def test_a_name_taken_in_the_same_moment_is_the_same_409(
    gm_client: AsyncClient, campaign: Campaign, monkeypatch, change: str
):
    """Two requests that both found the name free: the index refuses the
    second, and that is a name taken, not a server error (#1703)."""
    base = _scenes(campaign)
    taken = "The docks"
    if change == "restore":
        mine = (await gm_client.post(base, json={"name": taken})).json()
        await gm_client.delete(f"{base}/{mine['id']}")
    else:
        mine = (await gm_client.post(base, json={"name": "The keep"})).json()
    theirs = (await gm_client.post(base, json={"name": taken})).json()

    look, looks = scene_service.find_live_by_name, []

    async def missed_the_first_time(*args, **kwargs):
        looks.append(args)
        return None if len(looks) == 1 else await look(*args, **kwargs)

    monkeypatch.setattr(scene_service, "find_live_by_name", missed_the_first_time)
    if change == "create":
        resp = await gm_client.post(base, json={"name": taken})
    elif change == "rename":
        resp = await gm_client.patch(f"{base}/{mine['id']}", json={"name": taken})
    else:
        resp = await gm_client.post(f"{base}/{mine['id']}/restore")

    assert resp.status_code == 409, resp.text
    assert resp.json()["scene"]["id"] == theirs["id"]
    names = [s["name"] for s in (await gm_client.get(base)).json()]
    assert names.count(taken) == 1


async def test_the_same_name_is_fine_in_another_campaign(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    other = await _other_campaign(db, gm_user)
    assert (
        await gm_client.post(_scenes(campaign), json={"name": "The docks"})
    ).status_code == 201
    assert (
        await gm_client.post(_scenes(other), json={"name": "The docks"})
    ).status_code == 201


async def test_a_scene_needs_a_name(gm_client: AsyncClient, campaign: Campaign):
    for name in ("", "   \t"):
        resp = await gm_client.post(_scenes(campaign), json={"name": name})
        assert resp.status_code == 422
    too_long = await gm_client.post(_scenes(campaign), json={"name": "x" * 121})
    assert too_long.status_code == 422


# ── Listing ──────────────────────────────────────────────────────────────────


async def test_the_list_is_in_bar_order_and_counts_tonights_cards(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
    gm_user: User,
):
    road = (await gm_client.post(_scenes(campaign), json={"name": "Coast road"})).json()
    ferry = (await gm_client.post(_scenes(campaign), json={"name": "Ferry"})).json()
    empty = (
        await gm_client.post(_scenes(campaign), json={"name": "Kettlebridge"})
    ).json()
    # Move Kettlebridge to the front of the bar.
    assert (
        await gm_client.patch(f"{_scenes(campaign)}/{empty['id']}", json={"sort": 0})
    ).status_code == 200
    await gm_client.patch(f"{_scenes(campaign)}/{road['id']}", json={"sort": 1})
    await gm_client.patch(f"{_scenes(campaign)}/{ferry['id']}", json={"sort": 2})

    for scene in (road, road, ferry):
        card = await _note_card(gm_client, confirmed_session)
        await _file(gm_client, confirmed_session, card, {"scene_id": scene["id"]})
    await _note_card(gm_client, confirmed_session)  # Unfiled

    # A card on another session doesn't count towards tonight.
    later = _session(campaign, gm_user, days=10, title="Later")
    db.add(later)
    await db.flush()
    elsewhere = await _note_card(gm_client, later)
    await _file(gm_client, later, elsewhere, {"scene_id": road["id"]})

    resp = await gm_client.get(
        _scenes(campaign), params={"session_id": str(confirmed_session.id)}
    )
    assert resp.status_code == 200
    assert [(s["name"], s["card_count"]) for s in resp.json()] == [
        ("Kettlebridge", 0),
        ("Coast road", 2),
        ("Ferry", 1),
    ]

    # Without a session, there is nothing to count.
    plain = (await gm_client.get(_scenes(campaign))).json()
    assert [s["card_count"] for s in plain] == [None, None, None]


async def test_the_list_refuses_another_campaigns_session(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    other = await _other_campaign(db, gm_user)
    theirs = _session(other, gm_user, days=2, title="Theirs")
    db.add(theirs)
    await db.flush()
    resp = await gm_client.get(_scenes(campaign), params={"session_id": str(theirs.id)})
    assert resp.status_code == 404


async def test_scenes_are_the_gms(
    player_client: AsyncClient, campaign_with_player: Campaign, db: AsyncSession
):
    scene = Scene(campaign_id=campaign_with_player.id, name="The docks")
    db.add(scene)
    await db.flush()
    base = _scenes(campaign_with_player)
    for resp in (
        await player_client.get(base),
        await player_client.post(base, json={"name": "Mine"}),
        await player_client.patch(f"{base}/{scene.id}", json={"name": "Mine"}),
        await player_client.delete(f"{base}/{scene.id}"),
        await player_client.post(f"{base}/{scene.id}/restore"),
    ):
        assert resp.status_code == 403


async def test_another_campaigns_scene_is_not_found(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    other = await _other_campaign(db, gm_user)
    theirs = Scene(campaign_id=other.id, name="Their docks")
    db.add(theirs)
    await db.flush()
    base = _scenes(campaign)
    for resp in (
        await gm_client.patch(f"{base}/{theirs.id}", json={"name": "Ours"}),
        await gm_client.delete(f"{base}/{theirs.id}"),
        await gm_client.post(f"{base}/{theirs.id}/restore"),
        await gm_client.delete(f"{base}/{uuid.uuid4()}"),
    ):
        assert resp.status_code == 404
        assert resp.json() == {
            "detail": "Wayside Table can't find that scene. Check the link and try again."
        }


# ── Renaming ─────────────────────────────────────────────────────────────────


async def test_renaming(gm_client: AsyncClient, campaign: Campaign):
    docks = (await gm_client.post(_scenes(campaign), json={"name": "The docks"})).json()
    ferry = (await gm_client.post(_scenes(campaign), json={"name": "Ferry"})).json()
    url = f"{_scenes(campaign)}/{docks['id']}"

    # Its own name in another case is a rename, not a clash.
    resp = await gm_client.patch(url, json={"name": "the Docks"})
    assert resp.status_code == 200
    assert resp.json()["name"] == "the Docks"

    clash = await gm_client.patch(url, json={"name": "FERRY "})
    assert clash.status_code == 409
    assert clash.json()["scene"]["id"] == ferry["id"]

    blank = await gm_client.patch(url, json={"name": "  "})
    assert blank.status_code == 422


async def test_a_rename_shows_on_every_card_filed_there(
    gm_client: AsyncClient, campaign: Campaign, confirmed_session: Session
):
    docks = (await gm_client.post(_scenes(campaign), json={"name": "The docks"})).json()
    card = await _note_card(gm_client, confirmed_session)
    await _file(gm_client, confirmed_session, card, {"scene_id": docks["id"]})

    await gm_client.patch(
        f"{_scenes(campaign)}/{docks['id']}", json={"name": "Sallow Reach ferry"}
    )
    shelf = await _shelf(gm_client, confirmed_session)
    assert shelf[card]["scene_id"] == docks["id"]
    assert shelf[card]["scene"] == "Sallow Reach ferry"


# ── Deleting, and the undo (IS-318) ──────────────────────────────────────────


async def test_deleting_keeps_the_cards_and_the_undo_files_them_back(
    gm_client: AsyncClient, campaign: Campaign, confirmed_session: Session
):
    ferry = (await gm_client.post(_scenes(campaign), json={"name": "Ferry"})).json()
    cards = [await _note_card(gm_client, confirmed_session) for _ in range(2)]
    for card in cards:
        await _file(gm_client, confirmed_session, card, {"scene_id": ferry["id"]})
    url = f"{_scenes(campaign)}/{ferry['id']}"

    deleted = await gm_client.delete(url)
    assert deleted.status_code == 200
    assert deleted.json()["deleted_at"] is not None

    # The cards are still on the shelf, Unfiled.
    shelf = await _shelf(gm_client, confirmed_session)
    assert set(cards) <= set(shelf)
    for card in cards:
        assert shelf[card]["scene_id"] is None
        assert shelf[card]["scene"] is None
    assert (await gm_client.get(_scenes(campaign))).json() == []
    # Deleting it again changes nothing; renaming it is a 404.
    assert (await gm_client.delete(url)).json()["deleted_at"] == deleted.json()[
        "deleted_at"
    ]
    assert (
        await gm_client.patch(url, json={"name": "Ferry crossing"})
    ).status_code == 404

    restored = await gm_client.post(f"{url}/restore")
    assert restored.status_code == 200
    assert restored.json()["deleted_at"] is None
    assert restored.json()["sort"] == ferry["sort"]
    shelf = await _shelf(gm_client, confirmed_session)
    for card in cards:
        assert shelf[card]["scene_id"] == ferry["id"]
        assert shelf[card]["scene"] == "Ferry"
    # Restoring a live scene is a no-op.
    assert (await gm_client.post(f"{url}/restore")).status_code == 200


async def test_a_deleted_scene_gives_up_its_name(
    gm_client: AsyncClient, campaign: Campaign
):
    old = (await gm_client.post(_scenes(campaign), json={"name": "The docks"})).json()
    await gm_client.delete(f"{_scenes(campaign)}/{old['id']}")

    new = await gm_client.post(_scenes(campaign), json={"name": "The Docks"})
    assert new.status_code == 201

    # So the old one can't come back while the new one has it.
    back = await gm_client.post(f"{_scenes(campaign)}/{old['id']}/restore")
    assert back.status_code == 409
    assert back.json()["scene"]["id"] == new.json()["id"]


async def test_a_card_cant_be_filed_in_a_deleted_scene(
    gm_client: AsyncClient, campaign: Campaign, confirmed_session: Session
):
    ferry = (await gm_client.post(_scenes(campaign), json={"name": "Ferry"})).json()
    await gm_client.delete(f"{_scenes(campaign)}/{ferry['id']}")
    card = await _note_card(gm_client, confirmed_session)

    resp = await _file(gm_client, confirmed_session, card, {"scene_id": ferry["id"]})
    assert resp.status_code == 422
    assert "deleted" in resp.json()["detail"]


# ── Filing a card ────────────────────────────────────────────────────────────


async def test_filing_a_card_by_scene_id(
    gm_client: AsyncClient, campaign: Campaign, confirmed_session: Session
):
    road = (await gm_client.post(_scenes(campaign), json={"name": "Coast road"})).json()
    card = await _note_card(gm_client, confirmed_session)
    assert (await _shelf(gm_client, confirmed_session))[card]["scene_id"] is None

    filed = await _file(gm_client, confirmed_session, card, {"scene_id": road["id"]})
    assert filed.status_code == 200
    assert filed.json()["scene_id"] == road["id"]
    assert filed.json()["scene"] == "Coast road"

    # Leaving scene_id out leaves the filing alone.
    notes = await _file(gm_client, confirmed_session, card, {"tonight_notes": "Hm."})
    assert notes.json()["scene_id"] == road["id"]

    # An explicit null takes it out of the scene.
    unfiled = await _file(gm_client, confirmed_session, card, {"scene_id": None})
    assert unfiled.status_code == 200
    assert unfiled.json()["scene_id"] is None
    assert unfiled.json()["scene"] is None


async def test_filing_refuses_a_scene_from_another_campaign(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
    gm_user: User,
):
    other = await _other_campaign(db, gm_user)
    theirs = Scene(campaign_id=other.id, name="Their docks")
    db.add(theirs)
    await db.flush()
    card = await _note_card(gm_client, confirmed_session)

    for scene_id in (theirs.id, uuid.uuid4()):
        resp = await _file(
            gm_client, confirmed_session, card, {"scene_id": str(scene_id)}
        )
        assert resp.status_code == 422
        assert resp.json() == {"detail": "Scene not found for this campaign."}


async def test_filing_takes_one_way_at_a_time(
    gm_client: AsyncClient, campaign: Campaign, confirmed_session: Session
):
    road = (await gm_client.post(_scenes(campaign), json={"name": "Coast road"})).json()
    card = await _note_card(gm_client, confirmed_session)
    resp = await _file(
        gm_client,
        confirmed_session,
        card,
        {"scene_id": road["id"], "scene": "Coast road"},
    )
    assert resp.status_code == 422


async def test_the_old_page_files_by_name_into_the_same_scene(
    gm_client: AsyncClient, campaign: Campaign, confirmed_session: Session
):
    """``{scene: "name"}`` still works while the old page uses it: it finds the
    live scene of that name (D114's matching) or makes it."""
    road = (await gm_client.post(_scenes(campaign), json={"name": "Coast road"})).json()
    card = await _note_card(gm_client, confirmed_session)

    same = await _file(gm_client, confirmed_session, card, {"scene": " coast  ROAD"})
    assert same.status_code == 200
    assert same.json()["scene_id"] == road["id"]
    assert same.json()["scene"] == "Coast road"

    made = await _file(gm_client, confirmed_session, card, {"scene": "Kettlebridge"})
    assert made.json()["scene"] == "Kettlebridge"
    names = [s["name"] for s in (await gm_client.get(_scenes(campaign))).json()]
    assert names == ["Coast road", "Kettlebridge"]

    cleared = await _file(gm_client, confirmed_session, card, {"scene": ""})
    assert cleared.json()["scene_id"] is None


async def test_one_scene_files_cards_on_every_session(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    db: AsyncSession,
    gm_user: User,
):
    later = _session(campaign, gm_user, days=10, title="Later")
    db.add(later)
    await db.flush()
    first = await _note_card(gm_client, confirmed_session)
    second = await _note_card(gm_client, later)

    a = await _file(gm_client, confirmed_session, first, {"scene": "The docks"})
    b = await _file(gm_client, later, second, {"scene": "the docks"})
    assert a.json()["scene_id"] == b.json()["scene_id"]


# ── Carried and copied cards keep their scene ────────────────────────────────


async def test_a_carried_card_arrives_in_its_scene(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    s1 = _session(campaign, gm_user, days=1, title="One")
    s2 = _session(campaign, gm_user, days=2, title="Two")
    s3 = _session(campaign, gm_user, days=3, title="Three")
    db.add_all([s1, s2, s3])
    await db.flush()
    road = (await gm_client.post(_scenes(campaign), json={"name": "Coast road"})).json()

    card = await _note_card(gm_client, s1)
    await _file(gm_client, s1, card, {"scene_id": road["id"]})
    assert (
        await gm_client.post(f"/api/sessions/{s1.id}/shelf/{card}/pin")
    ).status_code == 200

    carried = list((await _shelf(gm_client, s2)).values())
    assert len(carried) == 1
    assert carried[0]["scene_id"] == road["id"]


async def test_filing_a_pinned_card_later_moves_where_it_arrives(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """Pin first, file after: the pin follows the GM's latest filing, so later
    shelves don't all arrive Unfiled. A shelf the card already reached keeps
    its own filing."""
    s1 = _session(campaign, gm_user, days=1, title="One")
    s2 = _session(campaign, gm_user, days=2, title="Two")
    s3 = _session(campaign, gm_user, days=3, title="Three")
    db.add_all([s1, s2, s3])
    await db.flush()
    road = (await gm_client.post(_scenes(campaign), json={"name": "Coast road"})).json()
    ferry = (await gm_client.post(_scenes(campaign), json={"name": "Ferry"})).json()

    card = await _note_card(gm_client, s1)
    await gm_client.post(f"/api/sessions/{s1.id}/shelf/{card}/pin")
    reached = list((await _shelf(gm_client, s2)).values())[0]
    assert reached["scene_id"] is None

    await _file(gm_client, s1, card, {"scene_id": road["id"]})
    arrived = list((await _shelf(gm_client, s3)).values())[0]
    assert arrived["scene_id"] == road["id"]
    # Session 2's card was already there, and stays where it was.
    assert (await _shelf(gm_client, s2))[reached["id"]]["scene_id"] is None

    # Filing a carried copy moves it too.
    await _file(gm_client, s3, arrived["id"], {"scene_id": ferry["id"]})
    s4 = _session(campaign, gm_user, days=4, title="Four")
    db.add(s4)
    await db.flush()
    assert list((await _shelf(gm_client, s4)).values())[0]["scene_id"] == ferry["id"]


async def test_a_copied_card_keeps_its_scene(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    source = _session(campaign, gm_user, days=1, title="Source")
    target = _session(campaign, gm_user, days=2, title="Target")
    db.add_all([source, target])
    await db.flush()
    card = await _note_card(gm_client, source)
    filed = await _file(gm_client, source, card, {"scene": "Kettlebridge"})

    copied = await gm_client.post(
        f"/api/sessions/{target.id}/shelf/copy-from/{source.id}"
    )
    assert copied.status_code == 200
    assert [c["scene_id"] for c in copied.json()] == [filed.json()["scene_id"]]
