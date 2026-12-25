"""Tests for NotificationsCog — on_bot_notify dispatch and embed handlers."""

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from questboard_bot import faces
from questboard_bot.cogs.notifications import (
    ChannelFailure,
    NotificationsCog,
)
from tests.embeds import link_in, tone_of


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture
def cog(bot, channel, message):
    c = NotificationsCog(bot)
    # Patch _resolve_channel to always return our mock channel. It returns
    # (channel, failure) since #369 — the reason a channel could not be
    # reached is now reported back to Wayside Table, not only logged.
    c._resolve_channel = AsyncMock(return_value=(channel, None))
    return c


SESSION_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
CHANNEL_ID = "999888777666555444"
SESSION_URL = f"https://questboard.example.com/sessions/{SESSION_ID}"


def _rendered(embed: discord.Embed | None) -> str:
    """Everything a reader would actually see in the posted embed."""
    if embed is None:
        return ""
    parts = [embed.title or "", embed.description or ""]
    parts += [f"{f.name} {f.value}" for f in embed.fields]
    if embed.footer:
        parts.append(embed.footer.text or "")
    return " ".join(parts)


def _rendered_post(send_call) -> str:
    """A whole post: its text (a mention line has no embed) and its embed."""
    content = send_call.kwargs.get("content") or ""
    return f"{content} {_rendered(send_call.kwargs.get('embed'))}"


def _base_payload(event_type: str, extra: dict | None = None) -> dict:
    return {
        "event_type": event_type,
        "session_id": SESSION_ID,
        "campaign_id": "11111111-2222-3333-4444-555555555555",
        "guild_id": "777666555444333222",
        "channel_id": CHANNEL_ID,
        "extra": extra or {},
    }


# ── on_bot_notify — dispatch ──────────────────────────────────────────────────


async def test_missing_channel_id_is_ignored(cog):
    payload = _base_payload("session_cancelled")
    payload["channel_id"] = ""
    await cog.on_bot_notify(payload)
    cog._resolve_channel.assert_not_called()


async def test_unknown_event_type_is_ignored(cog, channel):
    await cog.on_bot_notify(_base_payload("made_up_event"))
    channel.send.assert_not_called()


async def test_channel_not_found_is_handled_gracefully(bot, message):
    cog = NotificationsCog(bot)
    cog._resolve_channel = AsyncMock(
        return_value=(None, ChannelFailure("not_found", "gone"))
    )
    # Should not raise even though channel is None.
    await cog.on_bot_notify(_base_payload("session_cancelled", {"title": "X", "campaign_name": "Y"}))


# ── _handle_test ──────────────────────────────────────────────────────────────


async def test_handle_test_posts_embed(cog, channel):
    await cog.on_bot_notify(_base_payload("test"))
    channel.send.assert_called_once()
    embed = channel.send.call_args.kwargs["embed"]
    assert "Wayside Table is connected" in embed.title


async def test_the_test_says_who_sent_it_and_for_which_campaign(cog, channel):
    """EX-036: "Dana sent this test. Posts for The Amberwake Accord will arrive
    here." — from the campaign's settings, with no link."""
    await cog.on_bot_notify(
        _base_payload(
            "test", {"sent_by": "Dana", "campaign_name": "The Amberwake Accord"}
        )
    )
    embed = channel.send.call_args.kwargs["embed"]
    assert embed.description == (
        "Dana sent this test. Posts for The Amberwake Accord will arrive here."
    )
    assert link_in(embed) is None


# ── _handle_cancelled ─────────────────────────────────────────────────────────


async def test_handle_cancelled_posts_embed(cog, channel):
    await cog.on_bot_notify(
        _base_payload("session_cancelled", {"title": "Dragon Fight", "campaign_name": "Westmarch"})
    )
    channel.send.assert_called_once()
    embed = channel.send.call_args.kwargs["embed"]
    assert embed.title == "Cancelled: Dragon Fight"


async def test_a_cancellation_says_who_and_why(cog, channel):
    """EX-028: the reason arrived in extra since D101 and was never shown."""
    await cog.on_bot_notify(
        _base_payload(
            "session_cancelled",
            {
                "number": 14,
                "title": "Dragon Fight",
                "campaign_name": "Westmarch",
                "reason": "Half of us are ill. Next week instead.",
                "cancelled_by": "Dana",
            },
        )
    )
    embed = channel.send.call_args.kwargs["embed"]
    assert embed.title == "Cancelled: Session 14 · Dragon Fight"
    assert embed.description.startswith("Dana canceled Session 14")
    assert "“Half of us are ill. Next week instead.”" in embed.description
    assert tone_of(embed) == "muted"


# ── _handle_session_at_risk ───────────────────────────────────────────────────


async def test_handle_session_at_risk_posts_embed(cog, channel):
    await cog.on_bot_notify(
        _base_payload(
            "session_at_risk",
            {
                "title": "Dragon Fight",
                "campaign_name": "Westmarch",
                "confirmed_time": "2026-04-01T19:00:00+00:00",
                "likely_attendance": 2,
                "quorum": 4,
            },
        )
    )
    channel.send.assert_called_once()
    embed = channel.send.call_args.kwargs["embed"]
    assert embed.title == "Short-handed: Dragon Fight"
    # Counts surface in the description.
    assert "2" in embed.description
    assert "4" in embed.description


# ── _handle_audio_deletion_pending (#402) ─────────────────────────────────────


async def test_handle_audio_deletion_pending_posts_embed(cog, channel):
    """The only notice a GM gets before a recording is removed for good."""
    await cog.on_bot_notify(
        _base_payload(
            "audio_deletion_pending",
            {
                "title": "The Salt Marsh Job",
                "campaign_name": "Westmarch",
                "deletion_at": "2026-04-01T19:00:00+00:00",
                "processing_failed": False,
            },
        )
    )
    channel.send.assert_called_once()
    embed = channel.send.call_args.kwargs["embed"]
    assert embed.title == "Audio about to go · The Salt Marsh Job"
    # It must say when, not merely that something will happen.
    stamp = int(datetime(2026, 4, 1, 19, tzinfo=timezone.utc).timestamp())
    assert f"<t:{stamp}:F>" in embed.description
    # And how to stop it, since doing nothing is what loses the recording.
    assert "restore it" in embed.description


async def test_handle_audio_deletion_pending_says_when_there_is_no_transcript(
    cog, channel
):
    """The failed case is the one where the recording is the only copy.

    A GM triaging a notification needs to know that losing this audio loses the
    session entirely, not just its media.
    """
    await cog.on_bot_notify(
        _base_payload(
            "audio_deletion_pending",
            {
                "title": "The Salt Marsh Job",
                "campaign_name": "Westmarch",
                "deletion_at": "2026-04-01T19:00:00+00:00",
                "processing_failed": True,
            },
        )
    )
    embed = channel.send.call_args.kwargs["embed"]
    assert "the audio is the only copy" in embed.description


# ── _handle_confirmed ─────────────────────────────────────────────────────────


async def test_handle_confirmed_posts_embed_and_seeds_reactions(cog, channel, message):
    await cog.on_bot_notify(
        _base_payload(
            "session_confirmed",
            {
                "title": "Boss Fight",
                "campaign_name": "Westmarch",
                "confirmed_time": "2026-04-01T19:00:00+00:00",
            },
        )
    )
    channel.send.assert_called_once()
    embed = channel.send.call_args.kwargs["embed"]
    assert embed.title == "On: Boss Fight · Westmarch"
    # Attendance reactions seeded: ✅, ❌ and ❔ (EX-023, D50)
    assert message.add_reaction.call_count == 3
    reaction_emojis = [call.args[0] for call in message.add_reaction.call_args_list]
    assert "✅" in reaction_emojis
    assert "❌" in reaction_emojis
    assert "❔" in reaction_emojis


async def test_handle_confirmed_stores_attendance_mapping(cog, channel, message):
    await cog.on_bot_notify(
        _base_payload(
            "session_confirmed",
            {"title": "T", "campaign_name": "C", "confirmed_time": "2026-04-01T19:00:00+00:00"},
        )
    )
    mapping = await cog.get_message_mapping(message.id)
    assert mapping is not None
    assert mapping["type"] == "attendance"
    assert mapping["session_id"] == SESSION_ID


async def test_reactions_are_added_with_a_pause_after_each(
    cog, message, reaction_pause, monkeypatch
):
    """The other tests don't wait, so this one holds the wait in place (#1601)."""
    from questboard_bot.cogs import notifications

    assert reaction_pause >= 0.5
    monkeypatch.setattr(notifications, "REACTION_PAUSE_SECONDS", reaction_pause)
    with patch("questboard_bot.cogs.notifications.asyncio.sleep", AsyncMock()) as wait:
        await cog._seed_reactions(message, ["✅", "❌", "❔"])
    assert [c.args for c in wait.await_args_list] == [(reaction_pause,)] * 3


# ── _handle_reminder ──────────────────────────────────────────────────────────


async def test_handle_reminder_posts_embed(cog, channel):
    await cog.on_bot_notify(
        _base_payload(
            "session_reminder",
            {
                "title": "Weekly Game",
                "campaign_name": "Westmarch",
                "confirmed_time": "2026-04-01T19:00:00+00:00",
                "hours_until": 24,
            },
        )
    )
    channel.send.assert_called_once()
    embed = channel.send.call_args.kwargs["embed"]
    assert embed.title == "Tomorrow: Weekly Game"


def _field_names(embed: discord.Embed) -> list[str]:
    return [f.name for f in embed.fields]


async def test_handle_reminder_without_recap_is_unchanged(cog, channel):
    """No recap_excerpt/open_threads in extra -> no recap fields (#110)."""
    await cog.on_bot_notify(
        _base_payload(
            "session_reminder",
            {
                "title": "Weekly Game",
                "campaign_name": "Westmarch",
                "confirmed_time": "2026-04-01T19:00:00+00:00",
                "hours_until": 1,
            },
        )
    )
    embed = channel.send.call_args.kwargs["embed"]
    names = _field_names(embed)
    assert not any("Last time" in n for n in names)
    assert not any("Open threads" in n for n in names)


async def test_handle_reminder_with_recap_excerpt_adds_field(cog, channel):
    await cog.on_bot_notify(
        _base_payload(
            "session_reminder",
            {
                "title": "Weekly Game",
                "campaign_name": "Westmarch",
                "confirmed_time": "2026-04-01T19:00:00+00:00",
                "hours_until": 1,
                "recap_excerpt": "Last time, the party stormed the keep.",
            },
        )
    )
    embed = channel.send.call_args.kwargs["embed"]
    recap_fields = [f for f in embed.fields if "Last time" in f.name]
    assert len(recap_fields) == 1
    assert "stormed the keep" in recap_fields[0].value


async def test_handle_reminder_with_open_threads_adds_field(cog, channel):
    await cog.on_bot_notify(
        _base_payload(
            "session_reminder",
            {
                "title": "Weekly Game",
                "campaign_name": "Westmarch",
                "confirmed_time": "2026-04-01T19:00:00+00:00",
                "hours_until": 1,
                "open_threads": ["The Missing Heir", "Rumors of a Dragon"],
            },
        )
    )
    embed = channel.send.call_args.kwargs["embed"]
    thread_fields = [f for f in embed.fields if "Open threads" in f.name]
    assert len(thread_fields) == 1
    assert "The Missing Heir" in thread_fields[0].value
    assert "Rumors of a Dragon" in thread_fields[0].value


async def test_handle_reminder_with_empty_open_threads_omits_field(cog, channel):
    await cog.on_bot_notify(
        _base_payload(
            "session_reminder",
            {
                "title": "Weekly Game",
                "campaign_name": "Westmarch",
                "confirmed_time": "2026-04-01T19:00:00+00:00",
                "hours_until": 1,
                "open_threads": [],
            },
        )
    )
    embed = channel.send.call_args.kwargs["embed"]
    names = _field_names(embed)
    assert not any("Open threads" in n for n in names)


async def test_a_reminder_says_where_and_who_is_in(cog, channel):
    """EX-026: "Who's in: Priya, Marcus, Tomás · Ines maybe" and the voice
    channel as a mention (D159)."""
    await cog.on_bot_notify(
        _base_payload(
            "session_reminder",
            {
                "number": 14,
                "title": "Weekly Game",
                "campaign_name": "Westmarch",
                "confirmed_time": "2026-04-01T19:00:00+00:00",
                "hours_until": 1,
                "voice_channel_id": "123456789012345678",
                "rsvp": {
                    "yes": ["Priya", "Marcus", "Tomás"],
                    "maybe": ["Ines"],
                    "no": ["Ade"],
                },
            },
        )
    )
    embed = channel.send.call_args.kwargs["embed"]
    assert embed.title == "In 1 hour: Session 14 · Weekly Game"
    fields = {f.name: f.value for f in embed.fields}
    assert fields["Where"] == "<#123456789012345678>"
    assert fields["Who's in"] == "Priya, Marcus, Tomás · Ines maybe"
    assert "Ade" not in fields["Who's in"]


# ── _handle_session_completed ─────────────────────────────────────────────────


async def test_handle_session_completed_with_summary(
    cog, channel, bot, session_summary_response
):
    bot.api.get_session_summary.return_value = session_summary_response
    await cog.on_bot_notify(
        _base_payload("session_completed", {"title": "Big Fight", "campaign_name": "C"})
    )
    channel.send.assert_called_once()
    embed = channel.send.call_args.kwargs["embed"]
    assert embed.title == "Played: Big Fight"
    # D96: the summary itself never rides on this post.
    assert session_summary_response.summary not in _rendered(embed)


async def test_handle_session_completed_no_summary(cog, channel, bot, session_summary_response):
    session_summary_response.summary = None
    bot.api.get_session_summary.return_value = session_summary_response
    await cog.on_bot_notify(
        _base_payload("session_completed", {"title": "Big Fight", "campaign_name": "C"})
    )
    channel.send.assert_called_once()


async def test_handle_session_completed_summary_awaiting_approval(
    cog, channel, bot, session_summary_response
):
    """D96: no text, and no nudge to record a session that was recorded."""
    session_summary_response.summary = None
    session_summary_response.summary_status = "awaiting_approval"
    bot.api.get_session_summary.return_value = session_summary_response
    await cog.on_bot_notify(
        _base_payload("session_completed", {"title": "Big Fight", "campaign_name": "C"})
    )
    embed = channel.send.call_args.kwargs["embed"]
    assert embed.description == "The summary follows once the GM has approved it."
    assert "/record" not in _rendered(embed)


async def test_played_says_how_long_and_drops_the_register(
    cog, channel, bot, session_summary_response
):
    """EX-029: "3 hours 40 minutes. The summary follows once the GM has
    approved it." The Present/Absent lists are gone from the drawing."""
    session_summary_response.summary = None
    session_summary_response.summary_status = None
    bot.api.get_session_summary.return_value = session_summary_response
    await cog.on_bot_notify(
        _base_payload(
            "session_completed",
            {
                "number": 14,
                "title": "Big Fight",
                "campaign_name": "C",
                "duration_s": 3 * 3600 + 40 * 60,
                "attended": ["Priya"],
                "absent": ["Ines"],
            },
        )
    )
    embed = channel.send.call_args.kwargs["embed"]
    assert embed.title == "Played: Session 14 · Big Fight"
    assert embed.description == (
        "3 hours 40 minutes. The summary follows once the GM has approved it."
    )
    assert "Priya" not in _rendered(embed)


async def test_handle_session_completed_api_error(cog, channel, bot):
    bot.api.get_session_summary.side_effect = Exception("network error")
    await cog.on_bot_notify(
        _base_payload("session_completed", {"title": "T", "campaign_name": "C"})
    )
    # Still posts the embed even if summary fetch fails.
    channel.send.assert_called_once()


# ── _handle_session_summarised: retired (D96, D231, EX-033) ───────────────────
#
# The backend stopped sending session_summarised with D96. An event queued
# before the upgrade must not post: a summary reaches Discord only once a GM
# approves it (D96), and a failed one never reaches the channel (D231).


@pytest.mark.parametrize(
    "extra",
    [
        {"title": "Dragon Slain", "campaign_name": "Westmarch", "summary": "The party won."},
        {"title": "Dragon Slain", "campaign_name": "Westmarch", "error": "HTTP 500"},
    ],
    ids=["summary", "failure"],
)
async def test_a_queued_summarised_event_posts_nothing(cog, channel, message, bot, extra):
    await cog.on_bot_notify({**_base_payload("session_summarised", extra), "event_id": "e-1"})
    channel.send.assert_not_called()
    message.add_reaction.assert_not_called()
    bot.api.post_summary_message_id.assert_not_called()
    # Handled, not unknown: a redelivery is not retried for ever.
    assert await cog._already_handled("e-1")


# ── _handle_summary_approved (D96) ────────────────────────────────────────────
#
# Since D96 the backend posts no draft when processing finishes, so approval is
# the first post and usually arrives with no draft id. A session processed
# before D96 still has one, and its draft is deleted before the post, as ever.
# Neither case needed a handler change (contract 2 is about the withheld
# summary on /recap, not about this); these pin both.

APPROVED_EXTRA = {
    "title": "The Amberwake Accord",
    "campaign_name": "C",
    "summary": "Ossian Vale signed the accord.",
}


async def test_approval_with_a_stored_draft_deletes_it_then_posts(cog, channel):
    draft = AsyncMock()
    order = MagicMock()
    order.attach_mock(draft.delete, "delete")
    order.attach_mock(channel.send, "send")
    channel.fetch_message = AsyncMock(return_value=draft)

    await cog.on_bot_notify(
        _base_payload(
            "session_summary_approved",
            {**APPROVED_EXTRA, "summary_discord_message_id": "555444333222111000"},
        )
    )

    channel.fetch_message.assert_awaited_once_with(555444333222111000)
    draft.delete.assert_awaited_once()
    channel.send.assert_called_once()
    assert [c[0] for c in order.mock_calls] == ["delete", "send"]


async def test_approval_without_a_draft_id_just_posts(cog, channel):
    channel.fetch_message = AsyncMock()

    await cog.on_bot_notify(
        _base_payload(
            "session_summary_approved",
            {**APPROVED_EXTRA, "summary_discord_message_id": None},
        )
    )

    channel.fetch_message.assert_not_called()
    channel.send.assert_called_once()
    embed = channel.send.call_args.kwargs["embed"]
    assert embed.title == "The summary · The Amberwake Accord"
    assert embed.description == "Ossian Vale signed the accord."


async def test_the_approved_post_carries_the_summary_and_who_approved_it(cog, channel):
    """EX-035: the only summary post since D96, so it carries the summary."""
    channel.fetch_message = AsyncMock()
    await cog.on_bot_notify(
        _base_payload(
            "session_summary_approved",
            {**APPROVED_EXTRA, "number": 14, "approved_by": "Dana"},
        )
    )
    embed = channel.send.call_args.kwargs["embed"]
    assert embed.title == "The summary · Session 14 · The Amberwake Accord"
    assert embed.description == "Ossian Vale signed the accord."
    assert embed.footer.text.startswith("Approved by Dana.")
    assert tone_of(embed) == "good"


# ── _handle_proposed ──────────────────────────────────────────────────────────


async def test_handle_proposed_fetches_timeslots(
    cog, channel, message, bot, session_timeslots_response
):
    slot_ids = [
        "aaaaaaaa-0000-0000-0000-000000000001",
        "aaaaaaaa-0000-0000-0000-000000000002",
    ]
    bot.api.get_session_timeslots.return_value = session_timeslots_response
    await cog.on_bot_notify(
        _base_payload(
            "session_proposed",
            {"slot_ids": slot_ids, "title": "Big Adventure", "campaign_name": "C"},
        )
    )
    channel.send.assert_called_once()
    embed = channel.send.call_args.kwargs["embed"]
    assert embed.title == "When should Big Adventure be? · Test Campaign"
    assert [f.name for f in embed.fields][:2] == ["🇦", "🇧"]
    assert embed.footer.text == faces.POLL_FOOTER
    # Two slot emojis seeded.
    assert message.add_reaction.call_count == 2


async def test_handle_proposed_stores_voting_mapping(
    cog, channel, message, bot, session_timeslots_response
):
    slot_ids = ["aaaaaaaa-0000-0000-0000-000000000001"]
    bot.api.get_session_timeslots.return_value = session_timeslots_response
    await cog.on_bot_notify(
        _base_payload(
            "session_proposed",
            {"slot_ids": slot_ids, "title": "T", "campaign_name": "C"},
        )
    )
    mapping = await cog.get_message_mapping(message.id)
    assert mapping is not None
    assert mapping["type"] == "voting"
    # The event's order is kept, then extended with anything Wayside Table has
    # that the event did not name (#371). The slate is read live, so the poll
    # cannot show fewer options than exist — which is what a slot added between
    # publishing and posting would otherwise produce: an option nobody can vote
    # for, because it never got a letter.
    assert mapping["slot_order"][0] == slot_ids[0]
    assert mapping["slot_order"] == [
        str(s.slot_id) for s in session_timeslots_response.slots
    ]
    # The channel is remembered too, so the poll can be found again from its
    # session id when the vote closes or the GM edits the slate.
    assert mapping["channel_id"] == channel.id


async def test_handle_proposed_api_error_falls_back_to_description(cog, channel, message, bot):
    bot.api.get_session_timeslots.side_effect = Exception("timeout")
    slot_ids = ["aaaaaaaa-0000-0000-0000-000000000001"]
    await cog.on_bot_notify(
        _base_payload(
            "session_proposed",
            {"slot_ids": slot_ids, "title": "T", "campaign_name": "C"},
        )
    )
    channel.send.assert_called_once()
    embed = channel.send.call_args.kwargs["embed"]
    # Fallback description instead of timeslot fields.
    assert embed.description is not None


# ── _handle_vote_update ───────────────────────────────────────────────────────


async def test_handle_vote_update_posts_embed(cog, channel, bot, session_timeslots_response):
    bot.api.get_session_timeslots.return_value = session_timeslots_response
    await cog.on_bot_notify(_base_payload("vote_update"))
    channel.send.assert_called_once()
    embed = channel.send.call_args.kwargs["embed"]
    assert embed.title == "Votes so far · Upcoming Session"
    # EX-037: one line per time, the yes count in bold, and no link (drawn so).
    assert embed.fields[0].name == "🇦"
    assert embed.fields[0].value.endswith("· **2** · 1 maybe")
    assert link_in(embed) is None


async def test_handle_vote_update_api_error_silently_exits(cog, channel, bot):
    bot.api.get_session_timeslots.side_effect = Exception("timeout")
    await cog.on_bot_notify(_base_payload("vote_update"))
    channel.send.assert_not_called()


# ── Deep links in every template (#391) ───────────────────────────────────────
#
# One case per notification template the backend can send about a session. If a
# new template is added without a link, adding it here is the failing test.

_SLOT_ID = "aaaaaaaa-0000-0000-0000-000000000001"

LINKABLE_TEMPLATES = [
    ("session_proposed", {"slot_ids": [_SLOT_ID], "title": "T", "campaign_name": "C"}),
    (
        "session_confirmed",
        {"title": "T", "campaign_name": "C", "confirmed_time": "2026-04-01T19:00:00+00:00"},
    ),
    (
        "session_reminder",
        {
            "title": "T",
            "campaign_name": "C",
            "confirmed_time": "2026-04-01T19:00:00+00:00",
            "hours_until": 24,
        },
    ),
    (
        "session_vote_reminder",
        {
            "title": "T",
            "campaign_name": "C",
            "discord_user_ids": [],
            "unlinked_names": [],
            "nonresponder_count": 2,
        },
    ),
    ("session_cancelled", {"title": "T", "campaign_name": "C"}),
    ("session_completed", {"title": "T", "campaign_name": "C"}),
    (
        "session_at_risk",
        {
            "title": "T",
            "campaign_name": "C",
            "confirmed_time": "2026-04-01T19:00:00+00:00",
            "likely_attendance": 2,
            "quorum": 4,
        },
    ),
    # session_summarised is retired (D96) and posts nothing; vote_update's
    # count so far is drawn with no link (EX-037).
    ("session_summary_approved", {"title": "T", "campaign_name": "C", "summary": "S"}),
    ("shelf_reveal", {"title": "T", "player_text": "A lantern.", "campaign_name": "C"}),
    (
        "audio_deletion_pending",
        {
            "title": "T",
            "campaign_name": "C",
            "deletion_at": "2026-04-01T19:00:00+00:00",
            "processing_failed": False,
        },
    ),
]

_TEMPLATE_IDS = [
    f"{event_type}-error" if "error" in extra else event_type
    for event_type, extra in LINKABLE_TEMPLATES
]


@pytest.fixture
def linkable_cog(cog, bot, session_timeslots_response, session_summary_response):
    """A cog whose API calls all succeed, so every template reaches channel.send."""
    bot.api.get_session_timeslots.return_value = session_timeslots_response
    bot.api.get_session_summary.return_value = session_summary_response
    return cog


@pytest.mark.parametrize(
    "event_type, extra", LINKABLE_TEMPLATES, ids=_TEMPLATE_IDS
)
async def test_every_template_renders_the_deep_link(
    linkable_cog, channel, event_type, extra
):
    """A reader in Discord can get to the session page from any notification."""
    await linkable_cog.on_bot_notify(
        _base_payload(event_type, {**extra, "session_url": SESSION_URL})
    )

    channel.send.assert_called_once()
    rendered = _rendered_post(channel.send.call_args)
    assert SESSION_URL in rendered
    # Rendered as a markdown link, not a bare URL pasted into a field.
    assert f"]({SESSION_URL})" in rendered
    # One link, and only one (EXT-2's one shape).
    assert rendered.count("](") == 1


@pytest.mark.parametrize(
    "event_type, extra", LINKABLE_TEMPLATES, ids=_TEMPLATE_IDS
)
async def test_every_template_renders_without_a_deep_link(
    linkable_cog, channel, event_type, extra
):
    """An instance with no APP_URL gets the embed it had before, not a broken one."""
    await linkable_cog.on_bot_notify(_base_payload(event_type, extra))

    channel.send.assert_called_once()
    rendered = _rendered_post(channel.send.call_args)
    assert "Open in Wayside Table" not in rendered
    assert "](" not in rendered


async def test_vote_reminder_still_links_after_moving_to_the_shared_helper(
    linkable_cog, channel
):
    """The one template that already linked must not regress. With no poll
    message known, the link is the session page."""
    await linkable_cog.on_bot_notify(
        _base_payload(
            "session_vote_reminder",
            {
                "title": "T",
                "campaign_name": "C",
                "discord_user_ids": ["1234"],
                "unlinked_names": [],
                "nonresponder_count": 1,
                "session_url": SESSION_URL,
            },
        )
    )

    content = channel.send.call_args.kwargs["content"]
    assert f"[Vote in Wayside Table]({SESSION_URL})" in content


async def test_the_nudge_names_who_has_not_voted_and_jumps_to_the_poll(
    linkable_cog, channel
):
    """EX-027: one line of mentions and a link to the poll message itself; the
    unlinked are named with the one thing that fixes it (#392)."""
    await linkable_cog._store_poll_pointer(SESSION_ID, 4242, 5151)
    channel.guild = MagicMock(id=777)
    await linkable_cog.on_bot_notify(
        _base_payload(
            "session_vote_reminder",
            {
                "number": 14,
                "title": "T",
                "campaign_name": "C",
                "discord_user_ids": ["1234", "5678"],
                "unlinked_names": ["Wes"],
                "nonresponder_count": 3,
                "session_url": SESSION_URL,
            },
        )
    )
    kwargs = channel.send.call_args.kwargs
    assert kwargs.get("embed") is None
    content = kwargs["content"]
    assert content.startswith("<@1234> <@5678> Voting on Session 14 is still open.")
    assert "[The poll](https://discord.com/channels/777/5151/4242)" in content
    assert "1 other hasn't linked Discord: `/link`" in content
    assert "Wes" not in content
    assert "`/link`" in content


async def test_a_campaign_url_is_used_when_there_is_no_session_url(
    linkable_cog, channel
):
    """Campaign-level events have no session page; the campaign page is the link."""
    campaign_url = "https://questboard.example.com/campaigns/11111111-2222-3333-4444-555555555555"
    await linkable_cog.on_bot_notify(
        _base_payload(
            "session_cancelled",
            {"title": "T", "campaign_name": "C", "campaign_url": campaign_url},
        )
    )

    embed = channel.send.call_args.kwargs["embed"]
    assert f"[Open in Wayside Table]({campaign_url})" in _rendered(embed)


# ── message map in-memory storage ────────────────────────────────────────────


async def test_get_message_mapping_unknown_returns_none(cog):
    result = await cog.get_message_mapping(99999999)
    assert result is None


async def test_store_and_retrieve_message_map(cog):
    await cog._store_message_map(
        12345, SESSION_ID, ["slot-a", "slot-b"], "voting", channel_id=777
    )
    result = await cog.get_message_mapping(12345)
    assert result == {
        "session_id": SESSION_ID,
        "slot_order": ["slot-a", "slot-b"],
        "type": "voting",
        "channel_id": 777,
    }


async def test_storing_a_voting_map_also_points_the_session_at_its_poll(cog):
    """Confirming a vote and editing a slate both start from a session id."""
    await cog._store_message_map(
        12345, SESSION_ID, ["slot-a"], "voting", channel_id=777
    )
    assert await cog.get_poll_pointer(SESSION_ID) == {
        "message_id": 12345,
        "channel_id": 777,
    }


async def test_an_attendance_map_is_not_mistaken_for_a_poll(cog):
    await cog._store_message_map(999, SESSION_ID, [], "attendance", channel_id=777)
    assert await cog.get_poll_pointer(SESSION_ID) is None


# ── event_id idempotency ──────────────────────────────────────────────────────


async def test_duplicate_event_id_is_skipped(cog, channel):
    """A redelivered event_id must post to Discord at most once (in-memory store)."""
    payload = _base_payload("session_cancelled", {"title": "X", "campaign_name": "Y"})
    payload["event_id"] = "evt-123"

    await cog.on_bot_notify(payload)
    await cog.on_bot_notify(payload)

    channel.send.assert_called_once()


async def test_distinct_event_ids_both_post(cog, channel):
    first = _base_payload("session_cancelled", {"title": "X", "campaign_name": "Y"})
    first["event_id"] = "evt-a"
    second = _base_payload("session_cancelled", {"title": "X", "campaign_name": "Y"})
    second["event_id"] = "evt-b"

    await cog.on_bot_notify(first)
    await cog.on_bot_notify(second)

    assert channel.send.call_count == 2


async def test_events_without_event_id_are_not_deduped(cog, channel):
    """Legacy payloads without an event_id fall through un-deduplicated."""
    payload = _base_payload("session_cancelled", {"title": "X", "campaign_name": "Y"})

    await cog.on_bot_notify(payload)
    await cog.on_bot_notify(payload)

    assert channel.send.call_count == 2


async def test_event_id_recorded_only_after_successful_handling(cog, channel):
    """A handler failure must not mark the event handled (so a retry can post)."""
    payload = _base_payload("session_cancelled", {"title": "X", "campaign_name": "Y"})
    payload["event_id"] = "evt-retry"

    channel.send.side_effect = [RuntimeError("discord down"), None]
    await cog.on_bot_notify(payload)  # first attempt raises inside handler
    assert not await cog._already_handled("evt-retry")

    await cog.on_bot_notify(payload)  # retry succeeds and posts
    assert channel.send.call_count == 2
    assert await cog._already_handled("evt-retry")


# ── The reminder's lead, from any offset the campaign chose ───────────────────


@pytest.mark.parametrize(
    "hours, lead",
    [
        (0.5, "In 30 minutes"),
        (1, "In 1 hour"),
        (3, "In 3 hours"),
        (24, "Tomorrow"),
        (48, "In 2 days"),
        (7 * 24, "In 1 week"),
        (10 * 24, "In 10 days"),
    ],
)
def test_reminder_lead(hours, lead):
    assert faces.reminder_lead(hours) == lead


# ── _handle_shelf_reveal (#245) ───────────────────────────────────────────────


async def test_handle_shelf_reveal_posts_the_player_safe_layer(cog, channel):
    await cog.on_bot_notify(
        _base_payload(
            "shelf_reveal",
            {
                "title": "The Whispering Lantern",
                "player_text": "A lantern swings over the door.",
                "campaign_name": "Westmarch",
            },
        )
    )
    channel.send.assert_called_once()
    embed = channel.send.call_args.kwargs["embed"]
    assert "The Whispering Lantern" in embed.title
    # Posted verbatim — the bot must not enrich a reveal from any other source.
    assert embed.description == "A lantern swings over the door."
    assert embed.footer.text == "Westmarch"


async def test_handle_shelf_reveal_without_player_text_posts_nothing(cog, channel):
    """An empty player-safe layer is a bug upstream; never fall back to the title."""
    await cog.on_bot_notify(
        _base_payload(
            "shelf_reveal",
            {"title": "The Whispering Lantern", "campaign_name": "Westmarch"},
        )
    )
    channel.send.assert_not_called()


async def test_handle_shelf_reveal_reports_its_message_id(cog, channel, bot):
    """O10: so "take it back" later knows what to delete."""
    channel.send.return_value.id = 555
    await cog.on_bot_notify(
        _base_payload(
            "shelf_reveal",
            {
                "title": "The Whispering Lantern",
                "player_text": "A lantern swings over the door.",
                "campaign_name": "Westmarch",
                "reveal_id": "reveal-1",
            },
        )
    )
    bot.api.post_reveal_message.assert_called_once_with(
        "reveal-1", str(channel.id), 555
    )


async def test_handle_shelf_reveal_without_a_reveal_id_reports_nothing(
    cog, channel, bot
):
    """An older backend never sends ``reveal_id``; nothing to call back with."""
    await cog.on_bot_notify(
        _base_payload(
            "shelf_reveal",
            {
                "title": "The Whispering Lantern",
                "player_text": "A lantern swings over the door.",
                "campaign_name": "Westmarch",
            },
        )
    )
    bot.api.post_reveal_message.assert_not_called()


async def test_handle_shelf_reveal_swallows_a_failed_report(cog, channel, bot):
    """The reveal already posted; a failed callback must not raise."""
    bot.api.post_reveal_message.side_effect = Exception("network error")
    await cog.on_bot_notify(
        _base_payload(
            "shelf_reveal",
            {
                "title": "The Whispering Lantern",
                "player_text": "A lantern swings over the door.",
                "campaign_name": "Westmarch",
                "reveal_id": "reveal-1",
            },
        )
    )
    channel.send.assert_called_once()


# ── _handle_reveal_taken_back (O10, lane 10 PR 4b) ────────────────────────────


async def test_handle_reveal_taken_back_deletes_the_message(cog, channel):
    old_message = AsyncMock()
    channel.fetch_message = AsyncMock(return_value=old_message)

    await cog.on_bot_notify(
        _base_payload("reveal_taken_back", {"message_id": "555"})
    )

    channel.fetch_message.assert_called_once_with(555)
    old_message.delete.assert_called_once()
    # No embed of its own — this event only ever removes something.
    channel.send.assert_not_called()


async def test_handle_reveal_taken_back_with_no_message_id_does_nothing(cog, channel):
    channel.fetch_message = AsyncMock()
    await cog.on_bot_notify(_base_payload("reveal_taken_back", {}))
    channel.fetch_message.assert_not_called()


async def test_handle_reveal_taken_back_swallows_an_already_gone_message(
    cog, channel
):
    channel.fetch_message = AsyncMock(side_effect=discord.NotFound(MagicMock(), "gone"))
    # Must not raise.
    await cog.on_bot_notify(
        _base_payload("reveal_taken_back", {"message_id": "555"})
    )
