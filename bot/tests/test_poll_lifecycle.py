"""A Discord poll now has a life beyond the moment it is posted (#371).

Three things used to be true of a poll message and are not any more:

It never said what its own reactions meant. "Add = yes, remove = no" was in a
docstring and nowhere a player could read it, and "remove" is universally
assumed to mean "withdraw", which is a materially different vote once
auto-close totals things up.

It never changed when the vote closed. A confirmed session left its poll sitting
in the channel looking open, collecting reactions the backend has (since this
issue) started refusing — so a player got a rejection for reading the message
exactly as written.

And it never changed when the slate did. The only way to alter a live slate was
"Reopen for voting", which threw away every vote; a single-slot edit keeps them,
but the reaction→slot mapping is *positional*, so an edit that did not reach
Discord would leave 🇧 pointing at whatever now sits second.
"""

import uuid
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from questboard_bot.api_client import QuestBoardClient, VotingClosedError
from questboard_bot.cogs.notifications import NotificationsCog

SESSION_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
CAMPAIGN_ID = "11111111-2222-3333-4444-555555555555"
CHANNEL_ID = "999888777666555444"
SLOT_A = "aaaaaaaa-0000-0000-0000-000000000001"
SLOT_B = "aaaaaaaa-0000-0000-0000-000000000002"


@pytest.fixture
def cog(bot, channel, message):
    c = NotificationsCog(bot)
    c._resolve_channel = AsyncMock(return_value=(channel, None))
    return c


def _payload(event_type: str, extra: dict | None = None) -> dict:
    return {
        "event_type": event_type,
        "session_id": SESSION_ID,
        "campaign_id": CAMPAIGN_ID,
        "guild_id": "777666555444333222",
        "channel_id": CHANNEL_ID,
        "extra": extra or {},
    }


def _rendered(embed: discord.Embed) -> str:
    parts = [embed.title or "", embed.description or ""]
    parts += [f"{f.name} {f.value}" for f in embed.fields]
    # The reaction legend lives in the footer since lane 10 (EX-019).
    if embed.footer and embed.footer.text:
        parts.append(embed.footer.text)
    return " ".join(parts)


# ── The poll explains itself ──────────────────────────────────────────────────


async def test_the_poll_says_what_removing_a_reaction_does(
    cog, channel, message, bot, session_timeslots_response
):
    bot.api.get_session_timeslots.return_value = session_timeslots_response

    await cog.on_bot_notify(
        _payload("session_proposed", {"slot_ids": [SLOT_A], "title": "T"})
    )

    said = _rendered(channel.send.call_args.kwargs["embed"])
    # Taking a letter off is a "no" for that time, not a blank (#371), in the
    # drawn words (EX-019).
    assert "Taking a reaction off means that time doesn't" in said
    # And where the answer the reactions cannot express actually lives.
    assert "maybe" in said.lower()
    assert "Wayside Table" in said


# ── Confirming a session closes its poll ──────────────────────────────────────


async def test_confirming_a_session_relabels_its_poll(
    cog, channel, message, bot, session_timeslots_response
):
    bot.api.get_session_timeslots.return_value = session_timeslots_response
    await cog.on_bot_notify(
        _payload("session_proposed", {"slot_ids": [SLOT_A], "title": "T"})
    )

    open_embed = discord.Embed(title="📋 New Session Proposed — T")
    open_embed.add_field(name="🇦 Option A", value="<t:1775070000:F>", inline=True)
    open_embed.add_field(name="How to vote", value="React with the letter…", inline=False)
    poll_message = AsyncMock()
    poll_message.embeds = [open_embed]
    poll_channel = MagicMock(spec=discord.TextChannel)
    poll_channel.fetch_message = AsyncMock(return_value=poll_message)
    bot.get_channel.return_value = poll_channel

    await cog.on_bot_notify(
        _payload(
            "session_confirmed",
            {"title": "T", "confirmed_time": "2026-04-01T19:00:00+00:00"},
        )
    )

    poll_message.edit.assert_awaited_once()
    edited = poll_message.edit.call_args.kwargs["embed"]
    # EX-021: relabelled and grey — this poll predates the one shape, and is
    # relabelled all the same.
    assert edited.title == "Closed: When should T be?"
    assert "Voting has closed: T is **<t:" in edited.description
    assert "no longer counts reactions" in _rendered(edited)
    # What the table was asked stays — the winning time means less without it.
    assert "Option A" in _rendered(edited)
    # The instructions go, because they are the part that is now false.
    assert "How to vote" not in _rendered(edited)


async def test_a_session_with_no_poll_confirms_normally(cog, channel, bot):
    """Direct-mode sessions never had a poll; that must not be an error."""
    await cog.on_bot_notify(
        _payload(
            "session_confirmed",
            {"title": "T", "confirmed_time": "2026-04-01T19:00:00+00:00"},
        )
    )

    channel.send.assert_called_once()  # the confirmation embed still went out


# ── Editing the slate rebuilds the poll ───────────────────────────────────────


def _timeslots(slot_ids: list[str]):
    from datetime import datetime, timezone

    from questboard_bot.api_client import (
        SessionTimeslotsResponse,
        TimeSlotItem,
        TimeSlotVoteCounts,
    )

    return SessionTimeslotsResponse(
        session_id=uuid.UUID(SESSION_ID),
        campaign_name="Westmarch",
        game_system=None,
        title="T",
        description=None,
        reminder_offsets_minutes=None,
        slots=[
            TimeSlotItem(
                slot_id=uuid.UUID(sid),
                proposed_time=datetime(2026, 4, 1 + i, 19, 0, tzinfo=timezone.utc),
                vote_counts=TimeSlotVoteCounts(),
            )
            for i, sid in enumerate(slot_ids)
        ],
    )


async def _post_poll(cog, bot, slot_ids):
    bot.api.get_session_timeslots.return_value = _timeslots(slot_ids)
    await cog.on_bot_notify(
        _payload("session_proposed", {"slot_ids": slot_ids, "title": "T"})
    )


async def test_adding_a_slot_extends_the_poll_and_its_mapping(
    cog, channel, message, bot
):
    await _post_poll(cog, bot, [SLOT_A])
    assert (await cog.get_message_mapping(message.id))["slot_order"] == [SLOT_A]

    poll_message = AsyncMock()
    poll_message.id = message.id
    poll_message.embeds = [discord.Embed(title="x")]
    channel.fetch_message = AsyncMock(return_value=poll_message)
    bot.get_channel.return_value = channel
    bot.api.get_session_timeslots.return_value = _timeslots([SLOT_A, SLOT_B])

    await cog.on_bot_notify(_payload("session_slate_changed", {"title": "T"}))

    poll_message.edit.assert_awaited_once()
    # The mapping is what a reaction is resolved through, so it is the thing
    # that actually has to move — an edited embed over a stale mapping would
    # record votes against the wrong times.
    assert (await cog.get_message_mapping(message.id))["slot_order"] == [
        SLOT_A,
        SLOT_B,
    ]
    assert "🇧" in [c.args[0] for c in poll_message.add_reaction.call_args_list]


async def test_removing_a_slot_shrinks_the_poll_and_clears_its_letter(
    cog, channel, message, bot
):
    await _post_poll(cog, bot, [SLOT_A, SLOT_B])

    poll_message = AsyncMock()
    poll_message.id = message.id
    poll_message.embeds = [discord.Embed(title="x")]
    channel.fetch_message = AsyncMock(return_value=poll_message)
    bot.get_channel.return_value = channel
    bot.api.get_session_timeslots.return_value = _timeslots([SLOT_A])

    await cog.on_bot_notify(_payload("session_slate_changed", {"title": "T"}))

    assert (await cog.get_message_mapping(message.id))["slot_order"] == [SLOT_A, ""]
    # 🇧 now maps to nothing; leaving it would be a button that silently fails.
    assert "🇧" in [c.args[0] for c in poll_message.clear_reaction.call_args_list]


def _posted(bot, channel, message):
    """The poll as it stands in the channel, to be edited."""
    poll = AsyncMock()
    poll.id = message.id
    poll.embeds = [discord.Embed(title="x")]
    channel.fetch_message = AsyncMock(return_value=poll)
    bot.get_channel.return_value = channel
    return poll


async def test_removing_the_first_time_leaves_every_other_letter_alone(
    cog, channel, message, bot
):
    """#1615: 🇧 was pressed for the second time and must go on meaning it."""
    slots = [f"aaaaaaaa-0000-0000-0000-00000000000{n}" for n in range(1, 8)]
    await _post_poll(cog, bot, slots[:3])
    poll = _posted(bot, channel, message)

    bot.api.get_session_timeslots.return_value = _timeslots(slots[1:3])
    await cog.on_bot_notify(_payload("session_slate_changed", {"title": "T"}))

    assert (await cog.get_message_mapping(message.id))["slot_order"] == [
        "",
        slots[1],
        slots[2],
    ]
    shown = _rendered(poll.edit.call_args.kwargs["embed"])
    assert "🇦" not in shown and "🇧" in shown and "🇨" in shown
    cleared = {c.args[0] for c in poll.clear_reaction.call_args_list}
    assert "🇦" in cleared and not cleared & {"🇧", "🇨"}

    # New times take unused letters first, then the retired one.
    poll.clear_reaction.reset_mock()
    bot.api.get_session_timeslots.return_value = _timeslots(slots[1:6])
    await cog.on_bot_notify(
        {**_payload("session_slate_changed", {"title": "T"}), "event_id": "evt-2"}
    )
    assert (await cog.get_message_mapping(message.id))["slot_order"] == [
        slots[5],
        slots[1],
        slots[2],
        slots[3],
        slots[4],
    ]
    assert "🇦" in {c.args[0] for c in poll.clear_reaction.call_args_list}


async def test_a_vote_update_uses_the_polls_own_letters(cog, channel, message, bot):
    await _post_poll(cog, bot, [SLOT_A, SLOT_B])
    _posted(bot, channel, message)
    bot.api.get_session_timeslots.return_value = _timeslots([SLOT_B])
    await cog.on_bot_notify(_payload("session_slate_changed", {"title": "T"}))

    channel.send.reset_mock()
    await cog.on_bot_notify(_payload("vote_update", {"title": "T"}))

    said = _rendered(channel.send.call_args.kwargs["embed"])
    assert "🇧" in said and "🇦" not in said


async def test_a_slate_change_with_no_poll_is_a_no_op(cog, channel, bot):
    bot.api.get_session_timeslots.return_value = _timeslots([SLOT_A])

    await cog.on_bot_notify(_payload("session_slate_changed", {"title": "T"}))

    channel.send.assert_not_called()  # never posts a *new* message


# ── The in-memory fallback announces itself ───────────────────────────────────


async def test_the_memory_fallback_is_warned_about_once(bot, caplog):
    """Polls keep their reactions and stop recording votes — say so, loudly."""
    import logging

    bot.settings.redis_url = ""
    cog = NotificationsCog(bot)

    with caplog.at_level(logging.WARNING):
        await cog._get_redis()
        await cog._get_redis()

    warnings = [
        r for r in caplog.records
        if r.levelno == logging.WARNING and "in memory" in r.getMessage()
    ]
    assert len(warnings) == 1, "once per process, not once per notification"
    said = warnings[0].getMessage()
    assert "LOST on restart" in said
    assert "stop recording votes" in said


# ── A closed poll is a distinct error, not a retryable one ────────────────────


async def test_put_vote_raises_voting_closed_on_409():
    http = AsyncMock()
    resp = MagicMock()
    resp.status_code = 409
    resp.json = MagicMock(
        return_value={
            "detail": "Voting is closed — this session is confirmed for 01 Apr 2026."
        }
    )
    http.put.return_value = resp

    client = QuestBoardClient("https://questboard.example.com", "k")
    client._http = http

    with pytest.raises(VotingClosedError) as excinfo:
        await client.put_vote(
            session_id=uuid.UUID(SESSION_ID),
            slot_id=uuid.UUID(SLOT_A),
            discord_user_id="1",
            availability="yes",
        )

    # It is a QuestBoardApiError (#373), so it carries the backend's own words
    # in `detail` and renders through the shared `user_message_for` — which is
    # what the bot posts. `str(exc)` is "HTTP 409 from Wayside Table: …" and is
    # for the log, not the channel.
    from questboard_bot.api_client import QuestBoardApiError, user_message_for

    exc = excinfo.value
    assert isinstance(exc, QuestBoardApiError)
    assert exc.status_code == 409
    assert "confirmed for" in exc.detail
    assert user_message_for(exc) == exc.detail
    # Not turned into a generic HTTP error, which the caller would offer a
    # retry for — and retrying a closed poll can never work.
    resp.raise_for_status.assert_not_called()
