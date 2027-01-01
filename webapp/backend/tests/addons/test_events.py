"""What an add-on is told, and how it is handed over (#1143, step 3)."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.addons import Addon, events, loader
from app.models.addon_event import AddonEvent
from app.models.campaign import Campaign
from app.models.session_usage import SessionUsage
from app.models.user import TOMBSTONE_USER_ID, User
from app.services import account_deletion_service, campaign_service, usage_service
from app.services.usage_meter import UsageMeter
from app.version import ADDON_API_VERSION


class Told(list):
    """What the add-on took; ``refuses`` is how many it raises on first."""

    refuses = 0

    async def __call__(self, told):
        if self.refuses:
            self.refuses -= 1
            raise RuntimeError("down")
        self.append(told)

    @property
    def names(self):
        return [told.name for told in self]


@pytest.fixture
def told(monkeypatch):
    told = Told()
    addon = Addon(api_version=ADDON_API_VERSION, on_event=told)
    monkeypatch.setattr(loader, "current", lambda: addon)
    return told


async def written(db) -> list[AddonEvent]:
    return list(await db.scalars(select(AddonEvent).order_by(AddonEvent.seq)))


def person(**fields) -> User:
    return User(
        oidc_sub=str(uuid.uuid4()),
        oidc_issuer="http://test-issuer",
        display_name="Somebody",
        **fields,
    )


# ── Writing ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("addon", [None, Addon(api_version=ADDON_API_VERSION)])
async def test_nothing_is_written_when_nobody_listens(db, gm_user, monkeypatch, addon):
    monkeypatch.setattr(loader, "current", lambda: addon)
    campaign = Campaign(name="Quiet", owner_id=gm_user.id)
    db.add(campaign)
    await db.flush()
    campaign.is_archived = True
    await db.flush()
    await events.account_deleted(db, uuid.uuid4())
    assert await db.scalar(select(func.count()).select_from(AddonEvent)) == 0
    assert await events.deliver(db) == 0


async def test_a_campaigns_life(db, gm_user, player_user, told):
    campaign = Campaign(name="The Coast", owner_id=gm_user.id)
    db.add(campaign)
    await db.flush()
    campaign.name = "The Far Coast"  # nobody needs to hear this
    await db.flush()
    await campaign_service.archive_campaign(db, campaign)
    await campaign_service.restore_campaign(db, campaign)
    await campaign_service.delete_campaign(db, campaign)
    campaign.deleted_at = None
    await db.flush()
    campaign.owner_id = player_user.id
    await db.flush()
    await campaign_service.purge_campaign(db, campaign)
    await db.flush()
    rows = await written(db)
    assert [row.name for row in rows] == [
        "campaign.created",
        "campaign.archived",
        "campaign.unarchived",
        "campaign.trashed",
        "campaign.untrashed",
        "campaign.owner_changed",
        "campaign.deleted",
    ]
    ids = {"campaign_id": str(campaign.id), "owner_id": str(gm_user.id)}
    assert rows[0].data == ids
    assert rows[-1].data == ids | {"owner_id": str(player_user.id)}


async def test_a_campaign_that_goes_with_its_owners_account(
    db, campaign, gm_user, told
):
    """#1872: trashed by its owner, then nobody's, then the account is gone."""
    owner = str(gm_user.id)
    await account_deletion_service.delete_user_account(
        db, gm_user, actor_id=gm_user.id, delete_campaigns={campaign.id}
    )
    rows = await written(db)
    assert [(row.name, row.data.get("owner_id")) for row in rows] == [
        ("campaign.trashed", owner),
        ("campaign.owner_changed", str(TOMBSTONE_USER_ID)),
        ("account.deleted", None),
    ]


async def test_a_change_that_is_undone_tells_nothing(db, campaign, told):
    held = await db.begin_nested()
    campaign.is_archived = True
    await db.flush()
    await held.rollback()
    assert await written(db) == []


async def test_an_account(db, told):
    user = person()
    db.add_all([user, person(is_system=True)])
    await db.flush()
    gone = user.id
    await account_deletion_service.delete_user_account(db, user, actor_id=gone)
    assert [(row.name, row.data) for row in await written(db)] == [
        ("account.created", {"account_id": str(gone)}),
        ("account.deleted", {"account_id": str(gone)}),
    ]


async def test_usage(db, campaign, told):
    now = datetime.now(timezone.utc)
    row = await usage_service.record_session_usage(
        db,
        purpose="wiki.draft",
        campaign_id=campaign.id,
        started_at=now,
        finished_at=now,
        status="succeeded",
        meter=UsageMeter(
            calls=1,
            prompt_tokens=1000,
            completion_tokens=50,
            provider="anthropic",
            model="claude-opus-4-5",
        ),
        llm_own_keys=True,
    )
    assert isinstance(row.llm_cost_usd, Decimal)
    (event,) = await written(db)
    assert event.name == "usage.recorded"
    wanted = {
        "usage_id": str(row.id),
        "campaign_id": str(campaign.id),
        "owner_id": str(campaign.owner_id),
        "session_id": None,
        "transcript_saved": False,
        "purpose": "wiki.draft",
        "succeeded": True,
        "llm_own_keys": True,
        "asr_own_keys": False,
        "llm_prompt_tokens": 1000,
        "audio_seconds_transcribed": 0.0,
        "asr_cost_usd": None,
    }
    assert wanted.items() <= event.data.items()
    assert Decimal(event.data["llm_cost_usd"]) == row.llm_cost_usd


async def test_a_run_belongs_to_who_owned_it_when_it_began(
    db, campaign, player_user, told
):
    now = datetime.now(timezone.utc)
    before, campaign.owner_id = campaign.owner_id, player_user.id
    for began_with in (before, None):
        await usage_service.record_session_usage(
            db,
            purpose="wiki.draft",
            campaign_id=campaign.id,
            started_at=now,
            finished_at=now,
            status="succeeded",
            owner_id=began_with,
            transcript_saved=began_with is not None,
        )
    used = [row for row in await written(db) if row.name == "usage.recorded"]
    owners = [row.data["owner_id"] for row in used]
    assert owners == [str(before), str(player_user.id)]
    assert [row.data["transcript_saved"] for row in used] == [True, False]


async def test_a_recordings_length_isnt_its_speakers_added_up(
    db, confirmed_session, told
):
    confirmed_session.recorded_seconds = 10_800
    now = datetime.now(timezone.utc)
    row = SessionUsage(
        campaign_id=confirmed_session.campaign_id,
        session_id=confirmed_session.id,
        started_at=now,
        finished_at=now,
        status="succeeded",
        audio_seconds_submitted=54_000.0,
    )
    db.add(row)
    await db.flush()
    event = (await written(db))[-1]
    assert event.data["recording_seconds"] == 10_800
    assert event.data["audio_seconds_submitted"] == 54_000.0


# ── Handing over ─────────────────────────────────────────────────────────────


async def three(db) -> list[uuid.UUID]:
    db.add_all([AddonEvent(name=f"e{n}", data={"n": n}) for n in range(3)])
    await db.flush()
    return [row.id for row in await written(db)]


async def test_they_are_handed_over_once_and_in_order(db, told):
    ids = await three(db)
    assert await events.deliver(db) == 3
    assert [event.id for event in told] == ids
    assert told[1].data == {"n": 1}
    assert await events.deliver(db) == 0
    assert len(told) == 3


async def test_one_that_is_not_taken_is_given_again_and_the_rest_wait(db, told, caplog):
    ids = await three(db)
    told.refuses = 1
    assert await events.deliver(db) == 0
    assert str(ids[0]) in caplog.text
    assert await events.deliver(db) == 3
    assert [event.id for event in told] == ids


async def test_a_slow_add_on_is_given_it_again(db, monkeypatch):
    import asyncio

    async def slow(_event):
        await asyncio.sleep(30)

    addon = Addon(api_version=ADDON_API_VERSION, on_event=slow)
    monkeypatch.setattr(loader, "current", lambda: addon)
    monkeypatch.setattr(events, "TAKE_SECONDS", 0.01)
    await three(db)
    assert await events.deliver(db) == 0
    assert all(row.delivered_at is None for row in await written(db))


async def test_delivered_ones_go_after_a_month(db, told):
    now = datetime.now(timezone.utc)
    for days in (events.KEEP_DAYS + 1, events.KEEP_DAYS - 1):
        db.add(AddonEvent(name="old", data={}, delivered_at=now - timedelta(days=days)))
    await db.flush()
    await events.deliver(db)
    assert len(await written(db)) == 1
