"""What the app asks an add-on, and that a no changes nothing (#1143, step 2)."""

import asyncio
import io
import json
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import func, select

from app.addons import Addon, loader, policy
from app.addons.policy import Action, Question, Refuse
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_invite import CampaignInvite, CampaignJoinRequest
from app.models.campaign_ownership_offer import CampaignOwnershipOffer
from app.models.lore_entry import LoreEntry, LoreType
from app.models.map import Atlas, Map
from app.models.recording_test import RecordingTest
from app.models.room_recording import RoomRecordingPart
from app.models.session import SessionStatus
from app.models.unlinked_member import UnlinkedMember
from app.models.user import User
from app.version import ADDON_API_VERSION
from tests.import_answer import import_answer
from tests.test_auth_callback import (  # noqa: F401 - fixtures
    _callback,
    _message,
    _user_row,
    fake_redis,
    provider_key,
    userinfo,
)
from tests.test_recording_tests import _bot_answers, _bot_ready

NO = Refuse("Not on this server.", Action("See options", "/addon/options"))
REFUSED = {
    "detail": "Not on this server.",
    "code": "addon.refused",
    "action": {"label": "See options", "href": "/addon/options"},
}


class Asked(list):
    """The questions so far; ``answer`` is what the add-on says to each."""

    answer = None

    async def __call__(self, question):
        self.append(question)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def asked(monkeypatch):
    asked = Asked()
    addon = Addon(api_version=ADDON_API_VERSION, policy=asked)
    monkeypatch.setattr(loader, "current", lambda: addon)
    return asked


def refused(resp):
    assert (resp.status_code, resp.json()) == (409, REFUSED), resp.text


# ── The answer ───────────────────────────────────────────────────────────────


async def test_with_no_add_on_every_answer_is_yes(db):
    assert loader.current() is None
    await policy.require(Question("account.create"))
    await policy.require_for(db, "campaign.join", uuid.uuid4())


async def test_an_add_on_with_no_policy_says_yes(monkeypatch):
    addon = Addon(api_version=ADDON_API_VERSION)
    monkeypatch.setattr(loader, "current", lambda: addon)
    assert await policy.ask(Question("account.create")) is None


@pytest.mark.parametrize("answer", [ValueError("secret"), "yes", True])
async def test_no_real_answer_is_unavailable_except_for_a_recording(
    asked, caplog, answer
):
    asked.answer = answer
    assert await policy.ask(Question("file.store")) == policy.Unavailable()
    assert await policy.ask(Question("recording.start")) is None
    with pytest.raises(policy.AddonUnavailable):
        await policy.require(Question("ai.run"))
    assert "secret" not in caplog.text


async def test_a_slow_answer_is_no_answer(monkeypatch):
    async def slow(_question):
        await asyncio.sleep(30)

    addon = Addon(api_version=ADDON_API_VERSION, policy=slow)
    monkeypatch.setattr(loader, "current", lambda: addon)
    monkeypatch.setattr(policy, "ANSWER_SECONDS", 0.01)
    assert await policy.ask(Question("file.store")) == policy.Unavailable()
    assert await policy.ask(Question("recording.start")) is None


@pytest.mark.parametrize(
    "href", ["https://elsewhere.example", "//elsewhere.example", "/\\x", "javascript:0"]
)
def test_a_refusals_link_stays_on_this_server(href):
    assert "action" not in Refuse("No.", Action("Go", href)).as_answer()


async def test_an_add_on_that_fails_is_a_503(gm_client, asked):
    asked.answer = KeyError("x")
    resp = await gm_client.post("/api/campaigns", json={"name": "New"})
    assert resp.status_code == 503
    assert resp.json() == {"detail": policy.MSG_UNAVAILABLE}


# ── campaign.activate ────────────────────────────────────────────────────────


async def test_making_a_campaign(gm_client, gm_user, db, asked):
    asked.answer = NO
    refused(await gm_client.post("/api/campaigns", json={"name": "New"}))
    assert asked == [
        Question("campaign.activate", owner_id=gm_user.id, actor_id=gm_user.id)
    ]
    assert await db.scalar(select(func.count()).select_from(Campaign)) == 0


def bundle() -> dict:
    data = {
        "schema_version": "8",
        "campaign": {"name": "Imported"},
        "members": [],
        "sessions": [],
        "milestones": [],
        "lore_entries": [],
        "lore_relationships": [],
        "npcs": [],
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("data.json", json.dumps(data))
    return {"file": ("export.zip", buf.getvalue(), "application/zip")}


async def test_an_import_is_asked_before_the_upload_and_again_as_it_is_made(
    gm_client, db, asked, monkeypatch
):
    asked.answer = NO
    refused(await gm_client.post("/api/campaigns/import", files=bundle()))
    assert len(asked) == 1

    async def second_thoughts(_question):
        asked.append(_question)
        return NO if len(asked) == 3 else None

    addon = Addon(api_version=ADDON_API_VERSION, policy=second_thoughts)
    monkeypatch.setattr(loader, "current", lambda: addon)
    resp = import_answer(await gm_client.post("/api/campaigns/import", files=bundle()))
    assert (resp.status_code, resp.json()["detail"]) == (409, NO.detail)
    assert [q.kind for q in asked] == ["campaign.activate"] * 3
    assert await db.scalar(select(func.count()).select_from(Campaign)) == 0


async def test_unarchiving(gm_client, gm_user, campaign, db, asked):
    campaign.is_archived = True
    await db.flush()
    asked.answer = NO
    refused(await gm_client.post(f"/api/campaigns/{campaign.id}/restore"))
    assert campaign.is_archived
    assert asked == [
        Question(
            "campaign.activate",
            campaign_id=campaign.id,
            owner_id=gm_user.id,
            actor_id=gm_user.id,
        )
    ]


@pytest.mark.parametrize("archived", [False, True])
async def test_taking_out_of_the_trash(gm_client, campaign, db, asked, archived):
    campaign.deleted_at = datetime.now(timezone.utc)
    campaign.is_archived = archived
    await db.flush()
    asked.answer = NO
    resp = await gm_client.post(f"/api/campaigns/{campaign.id}/undelete")
    if archived:  # it isn't active after this either
        assert resp.status_code == 200 and not asked
    else:
        refused(resp)
        assert campaign.deleted_at is not None


@pytest.mark.parametrize("archived", [False, True])
async def test_accepting_ownership(
    player_client, player_user, gm_user, campaign_with_player, db, asked, archived
):
    campaign = campaign_with_player
    campaign.is_archived = archived
    now = datetime.now(timezone.utc)
    offer = CampaignOwnershipOffer(
        campaign_id=campaign.id,
        from_user_id=gm_user.id,
        to_user_id=player_user.id,
        created_at=now,
        expires_at=now + timedelta(days=7),
    )
    db.add(offer)
    await db.flush()
    asked.answer = NO
    resp = await player_client.post(f"/api/campaigns/{campaign.id}/ownership/accept")
    if archived:
        assert resp.status_code < 300 and not asked
        return
    refused(resp)
    assert campaign.owner_id == gm_user.id
    assert [q.owner_id for q in asked] == [player_user.id], "whose it would be"


# ── campaign.join ────────────────────────────────────────────────────────────


async def is_member(db, campaign, user) -> bool:
    return await db.get(CampaignMember, (campaign.id, user.id)) is not None


async def test_joining_with_an_invite(player_client, player_user, campaign, db, asked):
    invite = CampaignInvite(campaign_id=campaign.id, code="welcome-in")
    db.add(invite)
    await db.flush()
    asked.answer = NO
    refused(
        await player_client.post(
            "/api/campaigns/join", json={"invite_code": "welcome-in"}
        )
    )
    assert invite.use_count == 0
    assert not await is_member(db, campaign, player_user)
    (question,) = asked
    assert question.person_id == question.actor_id == player_user.id
    assert question.owner_id == campaign.owner_id


async def test_approving_a_request(gm_client, player_user, campaign, db, asked):
    request = CampaignJoinRequest(campaign_id=campaign.id, user_id=player_user.id)
    db.add(request)
    await db.flush()
    asked.answer = NO
    refused(
        await gm_client.post(
            f"/api/campaigns/{campaign.id}/join-requests/{request.id}/approve"
        )
    )
    assert not await is_member(db, campaign, player_user)
    assert [(q.kind, q.person_id) for q in asked] == [("campaign.join", player_user.id)]


async def test_adding_a_member(gm_client, player_user, campaign, db, asked):
    asked.answer = NO
    refused(
        await gm_client.post(
            f"/api/campaigns/{campaign.id}/members",
            json={"user_id": str(player_user.id), "role": "player"},
        )
    )
    assert not await is_member(db, campaign, player_user)


async def test_linking_an_imported_member(gm_client, player_user, campaign, db, asked):
    stub = UnlinkedMember(
        campaign_id=campaign.id, display_name="Imported", role=MemberRole.player
    )
    db.add(stub)
    await db.flush()
    asked.answer = NO
    refused(
        await gm_client.post(
            f"/api/campaigns/{campaign.id}/unlinked-members/{stub.id}/assign",
            json={"user_id": str(player_user.id)},
        )
    )
    assert not await is_member(db, campaign, player_user)


# ── recording.start ──────────────────────────────────────────────────────────


async def test_discords_start_is_asked_before_capture_only(
    bot_client, campaign, confirmed_session, db, asked
):
    campaign.guild_id = "g1"
    confirmed_session.confirmed_time = datetime.now(timezone.utc)
    await db.flush()
    url = f"/api/bot/sessions/{confirmed_session.id}/recording-started"
    asked.answer = NO
    refused(await bot_client.post(f"{url}?dry_run=true", json={"guild_id": "g1"}))
    about = [(q.kind, q.actor_id, q.session_id) for q in asked]
    assert about == [("recording.start", None, confirmed_session.id)]
    # The bot is already recording by the time it makes the second call.
    resp = await bot_client.post(url, json={"guild_id": "g1"})
    assert resp.status_code == 200, resp.text
    assert len(asked) == 1


async def test_the_web_start(gm_client, campaign, confirmed_session, db, asked):
    await _bot_ready(db, campaign)
    confirmed_session.confirmed_time = datetime.now(timezone.utc)
    await db.flush()
    bot = _bot_answers(200, {"started": True, "voice_channel": "Tavern"})
    asked.answer = NO
    with patch("httpx.AsyncClient", return_value=bot):
        refused(
            await gm_client.post(f"/api/sessions/{confirmed_session.id}/record/start")
        )
    bot.post.assert_not_called()
    assert confirmed_session.status == SessionStatus.confirmed


async def test_a_recording_in_the_room_is_asked_about_once(
    gm_client, confirmed_session, db, asked, tmp_path, monkeypatch
):
    monkeypatch.setattr("app.config.settings.audio_temp_dir", str(tmp_path))
    confirmed_session.status = SessionStatus.in_progress
    await db.flush()
    base = f"/api/sessions/{confirmed_session.id}/room-recording/parts"
    body = {"kind": "mic", "content_type": "audio/webm;codecs=opus"}
    asked.answer = NO
    refused(await gm_client.post(base, json=body))
    assert await db.scalar(select(func.count()).select_from(RoomRecordingPart)) == 0

    asked.answer = None
    assert (await gm_client.post(base, json=body)).status_code == 201
    part = await db.scalar(select(RoomRecordingPart))
    part.closed_at = datetime.now(timezone.utc)
    await db.flush()
    asked.answer = NO
    # Nothing arrived, so nothing has begun.
    refused(await gm_client.post(base, json=body))
    part.bytes_received = 9
    await db.flush()
    resp = await gm_client.post(base, json=body)
    assert resp.status_code == 201, "a recording that has begun carries on"
    assert len(asked) == 3
    assert all(q.live for q in asked)
    for part in await db.scalars(select(RoomRecordingPart)):
        part.bytes_received, part.closed_at = 0, datetime.now(timezone.utc)
    await db.flush()
    refused(
        await gm_client.post(
            base,
            json={
                "kind": "file",
                "content_type": "audio/mpeg",
                "filename": "a.mp3",
                "size": 9,
            },
        )
    )
    assert asked[-1].live is False


async def test_a_file_sent_first_doesnt_let_the_microphone_in(
    gm_client, confirmed_session, db, asked, tmp_path, monkeypatch
):
    monkeypatch.setattr("app.config.settings.audio_temp_dir", str(tmp_path))
    confirmed_session.status = SessionStatus.in_progress
    db.add(
        RoomRecordingPart(
            session_id=confirmed_session.id,
            seq=1,
            kind="file",
            content_type="audio/mpeg",
            bytes_received=9,
            closed_at=datetime.now(timezone.utc),
        )
    )
    await db.flush()
    base = f"/api/sessions/{confirmed_session.id}/room-recording/parts"
    asked.answer = NO
    mic = {"kind": "mic", "content_type": "audio/webm;codecs=opus"}
    refused(await gm_client.post(base, json=mic))
    assert [q.live for q in asked] == [True]
    another = {
        "kind": "file",
        "content_type": "audio/mpeg",
        "filename": "b.mp3",
        "size": 9,
    }
    assert (await gm_client.post(base, json=another)).status_code == 201
    assert len(asked) == 1


async def test_testing_the_bot(gm_client, campaign, db, asked):
    await _bot_ready(db, campaign)
    bot = _bot_answers(200, {"started": True, "voice_channel": "Tavern"})
    asked.answer = NO
    with patch(
        "app.services.bot_pubsub.get_cached_recording_status",
        AsyncMock(return_value=None),
    ), patch("httpx.AsyncClient", return_value=bot):
        refused(
            await gm_client.post(
                f"/api/campaigns/{campaign.id}/recording-tests", json={}
            )
        )
    bot.post.assert_not_called()
    assert await db.scalar(select(func.count()).select_from(RecordingTest)) == 0


# ── account.create ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("answer", "says"), [(NO, NO.detail), (KeyError(), policy.MSG_UNAVAILABLE)]
)
async def test_a_new_account(anon_client, db, userinfo, asked, answer, says):  # noqa: F811
    asked.answer = answer
    assert _message(await _callback(anon_client)) == says
    assert asked == [Question("account.create")]
    assert await _user_row(db, userinfo["sub"]) is None


async def test_someone_with_an_account_signs_in_unasked(
    anon_client,
    db,
    userinfo,  # noqa: F811
    asked,
):
    db.add(
        User(
            oidc_sub=userinfo["sub"],
            oidc_issuer="http://test-issuer",
            display_name="Here already",
        )
    )
    await db.flush()
    asked.answer = NO
    resp = await _callback(anon_client)
    if "auth-error" in resp.headers["location"]:
        pytest.fail(_message(resp))
    assert not asked


# ── file.store ───────────────────────────────────────────────────────────────


@pytest.fixture
async def page(db, campaign, gm_user, media_root):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Odile Marsh",
        body="Someone at the bell.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()
    return entry


def stored(media_root) -> list:
    return [p for p in media_root.rglob("*") if p.is_file()]


@pytest.mark.parametrize("where", ["image", "attachments"])
async def test_a_file_on_a_page(
    gm_client, gm_user, campaign, page, media_root, tiny_png_bytes, asked, where
):
    asked.answer = NO
    refused(
        await gm_client.post(
            f"/api/campaigns/{campaign.id}/lore/{page.id}/{where}",
            files={"file": ("pike.png", tiny_png_bytes, "image/png")},
        )
    )
    assert asked == [
        Question(
            "file.store",
            campaign_id=campaign.id,
            owner_id=gm_user.id,
            actor_id=gm_user.id,
            size=len(tiny_png_bytes),
        )
    ]
    assert not stored(media_root)


async def test_a_picture_from_a_web_address(
    gm_client, campaign, page, media_root, tiny_png_bytes, asked, monkeypatch
):
    from app.services import image_service, media_limits

    async def fetched(_url):
        return tiny_png_bytes

    monkeypatch.setattr(image_service, "fetch_remote_image", fetched)
    monkeypatch.setattr(media_limits, "charge_fetch", AsyncMock())
    url = f"/api/campaigns/{campaign.id}/lore/{page.id}/image/from-url"
    body = {"url": "https://example.test/pike.png"}
    asked.answer = NO
    refused(await gm_client.post(url, json=body))
    assert [(q.kind, q.size) for q in asked] == [("file.store", len(tiny_png_bytes))]
    assert not stored(media_root)
    asked.answer = None
    assert (await gm_client.post(url, json=body)).status_code == 200
    assert stored(media_root)


async def test_a_maps_picture(
    gm_client, gm_user, campaign, db, media_root, tiny_png_bytes, asked
):
    atlas = Atlas(campaign_id=campaign.id, name="The Coast", created_by=gm_user.id)
    db.add(atlas)
    await db.flush()
    m = Map(
        campaign_id=campaign.id, atlas_id=atlas.id, name="Bay", created_by=gm_user.id
    )
    db.add(m)
    await db.flush()
    asked.answer = NO
    refused(
        await gm_client.post(
            f"/api/campaigns/{campaign.id}/maps/{m.id}/image",
            files={"file": ("bay.png", tiny_png_bytes, "image/png")},
        )
    )
    assert [q.size for q in asked] == [len(tiny_png_bytes)]
    assert not stored(media_root)


@pytest.mark.parametrize("answer", [NO, KeyError()])
async def test_a_foundry_portrait_is_left_out(
    db, campaign, page, asked, same_task_session, answer
):
    from app.services import foundry_members

    asked.answer = answer
    assert not await foundry_members._may_store(campaign.id, b"12345", None)
    assert [(q.kind, q.size) for q in asked] == [("file.store", 5)]
    asked.answer = None
    assert await foundry_members._may_store(campaign.id, b"12345", None)


# ── Two at once ──────────────────────────────────────────────────────────────


async def test_two_changes_against_one_limit_go_one_at_a_time(
    engine, asked, monkeypatch
):
    """Two people accept at once: each would be told there's room for one more."""
    from sqlalchemy.ext.asyncio import AsyncSession

    monkeypatch.setattr(policy, "ANSWER_SECONDS", 0.2)
    owner = uuid.uuid4()
    question = Question("campaign.activate", owner_id=owner)
    async with AsyncSession(engine) as one, AsyncSession(engine) as two:
        await policy.require(question, one)
        with pytest.raises(policy.AddonUnavailable):
            await policy.require(question, two)
        await two.rollback()
        # Somebody else's campaign doesn't wait.
        await policy.require(Question("campaign.activate", owner_id=uuid.uuid4()), two)
        await one.commit()
        await policy.require(question, two)
        await two.rollback()
    assert len(asked) == 3


async def test_an_imports_files_are_asked_about_together(gm_client, db, asked):
    async def no_room(question):
        asked.append(question)
        return NO if question.kind == "file.store" else None

    files = bundle()
    buf = io.BytesIO(files["file"][1])
    with zipfile.ZipFile(buf, "a") as zf:
        zf.writestr("assets/one.png", b"1" * 40)
        zf.writestr("assets/two.png", b"2" * 60)
    addon = Addon(api_version=ADDON_API_VERSION, policy=no_room)
    with patch.object(loader, "current", lambda: addon):
        resp = import_answer(
            await gm_client.post(
                "/api/campaigns/import",
                files={"file": ("export.zip", buf.getvalue(), "application/zip")},
            )
        )
    assert (resp.status_code, resp.json()["detail"]) == (409, NO.detail)
    assert [q.size for q in asked if q.kind == "file.store"] == [100]
    assert await db.scalar(select(func.count()).select_from(Campaign)) == 0


async def test_a_no_part_way_takes_back_the_pictures_already_brought_in(
    db, campaign, gm_user, page, media_root, tiny_png_bytes, asked, monkeypatch
):
    from app.services import image_service, media_limits, wiki_health

    page.body = (
        "![a](https://pictures.example/a.png) ![b](https://pictures.example/b.png)"
    )
    await db.flush()
    monkeypatch.setattr(media_limits, "charge_fetch", AsyncMock())
    monkeypatch.setattr(
        image_service, "fetch_remote_image", AsyncMock(return_value=tiny_png_bytes)
    )

    async def only_one(question):
        asked.append(question)
        return NO if len(asked) > 1 else None

    addon = Addon(api_version=ADDON_API_VERSION, policy=only_one)
    monkeypatch.setattr(loader, "current", lambda: addon)
    with pytest.raises(policy.AddonRefused):
        await wiki_health.bring_pictures_in(
            db, campaign.id, page.id, editor_id=gm_user.id
        )
    assert len(asked) == 2
    assert not stored(media_root)
