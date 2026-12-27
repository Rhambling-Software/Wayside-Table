"""``/ask``'s daily limit for each person (#1820, D418)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.services import settings_service

GUILD = "guild-ask-limit"


@pytest.fixture
async def answers(db, gm_user, monkeypatch):
    """A campaign with something to answer from, and a model that answers."""
    campaign = Campaign(name="Amberwake", guild_id=GUILD, owner_id=gm_user.id)
    db.add(campaign)
    await db.flush()
    now = datetime.now(timezone.utc)
    db.add(
        Session(
            campaign_id=campaign.id,
            title="Session One",
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.completed,
            confirmed_time=now - timedelta(days=1),
            created_by=gm_user.id,
            summary="The party crossed the river.",
            content_approved_at=now,
        )
    )
    await db.flush()
    state = SimpleNamespace(fails=False, calls=0)

    async def answer(*_args, **_kwargs):
        state.calls += 1
        if state.fails:
            raise RuntimeError("no")
        return SimpleNamespace(text="They crossed it.", truncated=False)

    async def config(*_args, **_kwargs):
        return SimpleNamespace()

    monkeypatch.setattr("app.services.ask_service.answer_question", answer)
    monkeypatch.setattr("app.services.settings_service.get_llm_config", config)
    return state


async def _limit(db, n):
    await settings_service.set_setting(
        db, settings_service.KEY_ASK_DAILY_LIMIT, {"questions": n}, commit=False
    )


async def _ask(client, who="100"):
    body = {"question": "What happened?"}
    if who:
        body["discord_user_id"] = who
    return await client.post(f"/api/bot/guilds/{GUILD}/sessions/ask", json=body)


async def test_the_question_after_the_last_is_refused_and_says_when(
    bot_client, db, answers, fake_redis
):
    await _limit(db, 2)
    assert [(await _ask(bot_client)).status_code for _ in range(2)] == [200, 200]
    fake_redis.ttls["qb:ask:100"] = 5 * 3600 - 60
    refused = await _ask(bot_client)
    assert refused.status_code == 429
    assert refused.json()["detail"] == (
        "You've asked 2 questions in the last day, which is the limit here. "
        "You can ask again in about 5 hours."
    )
    assert answers.calls == 2
    # Somebody else has their own.
    assert (await _ask(bot_client, "200")).status_code == 200


async def test_a_question_with_no_answer_does_not_count(bot_client, db, answers):
    await _limit(db, 1)
    answers.fails = True
    assert (await _ask(bot_client)).status_code == 503
    answers.fails = False
    assert (await _ask(bot_client)).status_code == 200
    assert (await _ask(bot_client)).status_code == 429


async def test_nought_is_no_limit_and_an_older_bot_is_not_counted(
    bot_client, db, answers, fake_redis
):
    await _limit(db, 0)
    assert (await _ask(bot_client)).status_code == 200
    await _limit(db, 1)
    for _ in range(2):
        assert (await _ask(bot_client, None)).status_code == 200
    assert not [k for k in fake_redis.values if k.startswith("qb:ask:")]


async def test_it_is_refused_when_it_cannot_be_counted(
    bot_client, answers, monkeypatch
):
    def down():
        raise ConnectionError

    monkeypatch.setattr(
        "app.services.ask_limit.redis_pool", SimpleNamespace(client=down)
    )
    assert (await _ask(bot_client)).status_code == 503
    assert answers.calls == 0


async def test_an_admin_sets_it(admin_client, db):
    url = "/api/admin/settings/bot"
    assert (await admin_client.get(url)).json()["ask_daily_limit"] == 20
    saved = await admin_client.put(url, json={"ask_daily_limit": 5})
    assert saved.status_code == 200, saved.text
    assert saved.json()["ask_daily_limit"] == 5
    # A page that doesn't know about it leaves it alone.
    await admin_client.put(url, json={"summarisation_mode": "beats"})
    assert await settings_service.get_ask_daily_limit(db) == 5
    for wrong in (-1, 1001):
        refused = await admin_client.put(url, json={"ask_daily_limit": wrong})
        assert refused.status_code == 400
