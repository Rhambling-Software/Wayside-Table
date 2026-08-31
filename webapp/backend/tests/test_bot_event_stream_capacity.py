"""Sizing the bot event stream is a deployment decision, not a constant (#415).

The stream is the durable delivery path — an event XADD-ed while the bot is
down waits for it. That guarantee holds only until the cap trims the entry: the
oldest go first, read or not, and there is no catch-up for what is gone.

10,000 was chosen for one self-hosted group and never revisited for multi-tenant
volume, where every tenant shares this one stream. The number is now settable,
and the detector below is what lets an operator size it from evidence rather
than guessing.
"""

from unittest.mock import AsyncMock, patch

import pytest

from app.services import bot_pubsub


# ── The cap is configurable ───────────────────────────────────────────────────


def test_the_publish_cap_follows_the_setting(monkeypatch):
    """Read at call time, so changing the setting needs no code change."""
    monkeypatch.setattr(bot_pubsub.settings, "bot_events_maxlen", 250_000)

    assert bot_pubsub._events_maxlen() == 250_000


async def test_a_published_event_uses_the_configured_cap(monkeypatch):
    monkeypatch.setattr(bot_pubsub.settings, "bot_events_maxlen", 250_000)
    fake = AsyncMock()

    with patch("redis.asyncio.Redis", return_value=fake):
        await bot_pubsub.publish_bot_event_async({"event_type": "test"})

    assert fake.xadd.call_args.kwargs["maxlen"] == 250_000
    # Approximate trimming is a deliberate performance choice, not incidental.
    assert fake.xadd.call_args.kwargs["approximate"] is True


# ── Detecting loss that has already happened ─────────────────────────────────


def _stream(first_id: str):
    return {"first-entry": (first_id, {"data": "{}"})}


def _group(last_delivered: str, lag=None):
    g = {"name": bot_pubsub.BOT_EVENTS_GROUP, "last-delivered-id": last_delivered}
    if lag is not None:
        g["lag"] = lag
    return [g]


async def _detect(stream, groups):
    fake = AsyncMock()
    fake.xinfo_stream = AsyncMock(return_value=stream)
    fake.xinfo_groups = AsyncMock(return_value=groups)
    with patch("redis.asyncio.Redis", return_value=fake):
        return await bot_pubsub.detect_unread_trim()


async def test_a_group_keeping_up_reports_no_loss():
    """Delivered past the oldest surviving entry — nothing was missed."""
    assert await _detect(_stream("100-0"), _group("150-0")) == 0


async def test_entries_trimmed_before_delivery_are_reported():
    """The issue's scenario: the bot was down while the cap did its work.

    The group's cursor sits behind the oldest entry still in the stream, so
    everything between them aged out unread.
    """
    assert await _detect(_stream("500-0"), _group("100-0", lag=42)) == 42


async def test_loss_without_a_lag_figure_still_reports_something():
    """Redis cannot always say how many. "At least one" beats reporting zero."""
    assert await _detect(_stream("500-0"), _group("100-0")) == 1


async def test_ids_are_compared_numerically_not_as_text():
    """Stream ids are `<ms>-<seq>`; "9-0" sorts after "10-0" as text.

    Comparing them lexically would invert the exact comparison this makes, and
    report loss on a perfectly healthy stream.
    """
    # Delivered 9-0, oldest surviving 10-0: the group IS behind, genuinely.
    assert await _detect(_stream("10-0"), _group("9-0")) == 1
    # Delivered 10-0, oldest surviving 9-0: the group is ahead. Text comparison
    # would call this loss.
    assert await _detect(_stream("9-0"), _group("10-0")) == 0


async def test_an_empty_stream_reports_unknown_not_zero():
    """ "No data" and "no loss" are different answers.

    Only one of them should reassure anyone, so the absent case is None and
    the gauge is left alone rather than publishing a zero it has not earned.
    """
    assert await _detect({"first-entry": None}, _group("0-0")) is None


async def test_a_missing_consumer_group_reports_unknown():
    assert await _detect(_stream("100-0"), []) is None


async def test_an_unreachable_redis_reports_unknown():
    fake = AsyncMock()
    fake.xinfo_stream = AsyncMock(side_effect=RuntimeError("no such key"))
    with patch("redis.asyncio.Redis", return_value=fake):
        assert await bot_pubsub.detect_unread_trim() is None


# ── The gauge is actually written ────────────────────────────────────────────


async def test_the_check_task_publishes_the_gauge():
    """A gauge nobody sets reads as zero forever, which is the wrong answer."""
    from app.metrics import bot_events_trimmed_unread_total
    from app.tasks.reminder_tasks import _check_bot_event_stream_async

    with patch.object(bot_pubsub, "detect_unread_trim", new=AsyncMock(return_value=7)):
        result = await _check_bot_event_stream_async()

    assert result == 7
    assert bot_events_trimmed_unread_total._value.get() == 7


async def test_an_unknown_reading_leaves_the_gauge_alone():
    """Publishing a reassuring zero it has not earned is the failure to avoid."""
    from app.metrics import bot_events_trimmed_unread_total
    from app.tasks.reminder_tasks import _check_bot_event_stream_async

    bot_events_trimmed_unread_total.set(3)
    with patch.object(
        bot_pubsub, "detect_unread_trim", new=AsyncMock(return_value=None)
    ):
        assert await _check_bot_event_stream_async() is None

    assert bot_events_trimmed_unread_total._value.get() == 3


def test_the_check_is_scheduled():
    """An unread detector nobody runs detects nothing."""
    from app.tasks.celery_app import celery_app

    scheduled = [
        e
        for e in celery_app.conf.beat_schedule.values()
        if e["task"] == "app.tasks.reminder_tasks.check_bot_event_stream"
    ]
    assert scheduled, "check_bot_event_stream is not on the beat schedule"


@pytest.mark.parametrize(
    "entry_id,expected", [("10-0", (10, 0)), ("9-3", (9, 3)), ("7", (7, 0))]
)
def test_stream_id_sort_key(entry_id, expected):
    assert bot_pubsub._stream_id_sort_key(entry_id) == expected
