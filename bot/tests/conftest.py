"""Shared fixtures for the Wayside Table bot test suite.

All tests are pure unit tests — no Discord gateway, no real HTTP connections.
Discord objects and the Wayside Table API client are replaced with mocks.
"""

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import discord
import discord.ext.commands  # force full discord.ext import before shim is installed
import pytest

# ── app_commands shim ─────────────────────────────────────────────────────────
# discord.ext.commands internals (cog.py, hybrid.py) do `from discord import
# app_commands` at import time. We must let those complete with the REAL module
# before replacing it, otherwise discord's own metaclass machinery breaks.
#
# We force `discord.ext.commands` to import first (above), then replace
# `discord.app_commands` with a minimal shim so the cog files—imported later—
# get pass-through decorators and their methods remain plain async functions.

class _PassthroughGroup:
    def __init__(self, **kwargs):
        pass
    def command(self, **kwargs):
        return lambda f: f
    def describe(self, **kwargs):
        return lambda f: f

class _Choice:
    """Stands in for app_commands.Choice in autocomplete results (#393).

    Subscriptable because the real one is generic and the cog annotates its
    autocomplete callback with ``list[app_commands.Choice[str]]``, which is
    evaluated at import time.
    """

    def __init__(self, name=None, value=None):
        self.name = name
        self.value = value

    def __class_getitem__(cls, _item):
        return cls

class _AppCommandsShim:
    Group = _PassthroughGroup
    Choice = _Choice
    @staticmethod
    def command(**kwargs):
        return lambda f: f
    @staticmethod
    def describe(**kwargs):
        return lambda f: f
    @staticmethod
    def autocomplete(**kwargs):
        return lambda f: f

discord.app_commands = _AppCommandsShim()

from questboard_bot.api_client import (
    BotSettingsResponse,
    GuildCampaignItem,
    LinkStatusResponse,
    NextSessionResponse,
    PlatformLinkResponse,
    RsvpCounts,
    SessionSummaryResponse,
    SessionTimeslotsResponse,
    TimeSlotItem,
    TimeSlotVoteCounts,
    UpcomingSession,
)


# ── No waiting between tries (#1617) ──────────────────────────────────────────


@pytest.fixture(autouse=True)
def no_retry_waits(monkeypatch):
    from questboard_bot.utils import retry

    monkeypatch.setattr(retry, "RETRY_DELAYS", (0, 0, 0))


@pytest.fixture(autouse=True)
def reaction_pause(monkeypatch):
    """No real wait between two reactions; answers the wait the bot has (#1601)."""
    from questboard_bot.cogs import notifications

    real = notifications.REACTION_PAUSE_SECONDS
    monkeypatch.setattr(notifications, "REACTION_PAUSE_SECONDS", 0)
    return real


# ── Common UUIDs ──────────────────────────────────────────────────────────────


SESSION_ID = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
CAMPAIGN_ID = uuid.UUID("11111111-2222-3333-4444-555555555555")
SLOT_ID_A = uuid.UUID("aaaaaaaa-0000-0000-0000-000000000001")
SLOT_ID_B = uuid.UUID("aaaaaaaa-0000-0000-0000-000000000002")


# ── Settings ──────────────────────────────────────────────────────────────────


@pytest.fixture
def settings():
    s = MagicMock()
    s.bot_api_key = "test-bot-api-key"
    s.questboard_public_url = "https://questboard.example.com"
    s.questboard_api_url = "https://questboard.example.com"
    s.audio_temp_dir = "/tmp/questboard-audio-test"
    s.max_recording_hours = 6
    s.redis_url = ""
    return s


# ── API client mock ───────────────────────────────────────────────────────────


@pytest.fixture
def mock_api():
    api = MagicMock()
    api.get_upcoming_sessions = AsyncMock(return_value=[])
    api.get_linked_users = AsyncMock(return_value=[])
    api.get_session_timeslots = AsyncMock()
    api.get_platform_link = AsyncMock(return_value=None)
    api.get_link_status = AsyncMock(return_value=LinkStatusResponse(linked=False))
    api.get_bot_settings = AsyncMock(return_value=BotSettingsResponse())
    api.get_next_session = AsyncMock(return_value=None)
    api.get_guild_gms = AsyncMock(return_value=[])
    # Default: a campaign *is* bound to the guild, which is the ordinary state
    # of a working server. Tests for the "nobody finished the setup" path
    # (#373) override this with an empty list.
    api.get_recordable_sessions = AsyncMock(return_value=[])
    # Default: the backend lets the recording start (#731). Refusals and an
    # older backend (None) are set up by the tests that are about them.
    api.post_recording_started = AsyncMock(return_value=MagicMock(status="in_progress"))
    api.get_guild_campaigns = AsyncMock(
        return_value=[
            GuildCampaignItem(
                campaign_id=CAMPAIGN_ID, name="Test Campaign", game_system="D&D 5e"
            )
        ]
    )
    api.get_session_summary = AsyncMock()
    api.get_session_history = AsyncMock(return_value=[])
    api.put_vote = AsyncMock(return_value={})
    api.put_attendance = AsyncMock(return_value={})
    api.withdraw_attendance = AsyncMock(return_value={"withdrawn": True})
    api.put_transcript_feedback = AsyncMock(return_value={})
    api.delete_transcript_feedback = AsyncMock(return_value={})
    api.delete_platform_link = AsyncMock(return_value=True)
    api.post_linking_token = AsyncMock(return_value={})
    api.post_session_note = AsyncMock(return_value={})
    api.post_audio_tracks = AsyncMock(return_value={})
    # Whether the campaign's Discord channel could be reached (#369).
    api.post_delivery_status = AsyncMock(return_value=None)
    # Whether Discord let the bot DM someone (#736).
    api.post_dm_status = AsyncMock(return_value=None)
    # Reports where a shelf_reveal embed landed, for "take it back" (O10).
    api.post_reveal_message = AsyncMock(return_value=None)
    # A handout's file (lane 8 PR 5, #734, §3.8): default "gone" (404), same
    # as an older backend that has never heard of this endpoint.
    api.get_file = AsyncMock(return_value=None)
    api.ask_question = AsyncMock(return_value={"answer": "", "sessions_searched": 0})
    api.close = AsyncMock()
    return api


# ── Discord bot mock ──────────────────────────────────────────────────────────


@pytest.fixture
def bot(settings, mock_api):
    b = MagicMock(spec=discord.ext.commands.Bot)
    b.settings = settings
    b.api = mock_api
    b.user = MagicMock()
    b.user.id = 111111111111111111
    b.get_channel = MagicMock(return_value=None)
    b.fetch_channel = AsyncMock()
    b.get_cog = MagicMock(return_value=None)
    b.get_user = MagicMock(return_value=None)
    # Like the other cache lookups, default to "not found" so a test that does
    # not care about guild membership does not silently get a MagicMock member
    # whose display_name is unserialisable.
    b.get_guild = MagicMock(return_value=None)
    b.fetch_user = AsyncMock()
    b.dispatch = MagicMock()
    # The status line (D158) is switched by the recording cog.
    b.change_presence = AsyncMock()
    return b


# ── Discord channel mock ──────────────────────────────────────────────────────


@pytest.fixture
def channel():
    ch = AsyncMock(spec=discord.TextChannel)
    ch.id = 999888777666555444
    ch.send = AsyncMock()
    return ch


@pytest.fixture
def message(channel):
    msg = AsyncMock()
    msg.id = 123456789012345678
    msg.add_reaction = AsyncMock()
    msg.channel = channel
    channel.send.return_value = msg
    return msg


# ── Discord interaction mock ──────────────────────────────────────────────────


@pytest.fixture
def guild():
    g = MagicMock(spec=discord.Guild)
    g.id = 777666555444333222
    g.name = "Test Guild"
    return g


@pytest.fixture
def interaction(guild):
    inter = MagicMock(spec=discord.Interaction)
    inter.guild = guild
    inter.user = MagicMock(spec=discord.Member)
    inter.user.id = 444333222111000999
    inter.channel_id = 999888777666555444
    inter.channel = AsyncMock(spec=discord.TextChannel)
    inter.response = AsyncMock()
    inter.followup = AsyncMock()
    return inter


@pytest.fixture
def upcoming_session():
    return UpcomingSession(
        session_id=SESSION_ID,
        campaign_id=CAMPAIGN_ID,
        campaign_name="Test Campaign",
        title="Test Session",
        confirmed_time=datetime(2026, 4, 1, 19, 0, tzinfo=timezone.utc),
        webhook_url=None,
    )


@pytest.fixture
def next_session_response():
    return NextSessionResponse(
        session_id=SESSION_ID,
        campaign_id=CAMPAIGN_ID,
        campaign_name="Test Campaign",
        game_system="D&D 5e",
        number=14,
        title="Next Big Adventure",
        confirmed_time=datetime(2026, 4, 1, 19, 0, tzinfo=timezone.utc),
        rsvp_counts=RsvpCounts(yes=3, maybe=1, no=1),
    )


@pytest.fixture
def session_summary_response():
    return SessionSummaryResponse(
        session_id=SESSION_ID,
        campaign_name="Test Campaign",
        number=13,
        title="Epic Session",
        confirmed_time=datetime(2026, 3, 15, 19, 0, tzinfo=timezone.utc),
        summary="The party defeated the dragon.",
        session_notes="GM notes here.",
    )


@pytest.fixture
def session_timeslots_response():
    return SessionTimeslotsResponse(
        session_id=SESSION_ID,
        campaign_name="Test Campaign",
        game_system="D&D 5e",
        title="Upcoming Session",
        description=None,
        reminder_offsets_minutes=[60, 1440],
        slots=[
            TimeSlotItem(
                slot_id=SLOT_ID_A,
                proposed_time=datetime(2026, 4, 1, 19, 0, tzinfo=timezone.utc),
                vote_counts=TimeSlotVoteCounts(yes=2, maybe=1, no=0),
            ),
            TimeSlotItem(
                slot_id=SLOT_ID_B,
                proposed_time=datetime(2026, 4, 2, 19, 0, tzinfo=timezone.utc),
                vote_counts=TimeSlotVoteCounts(yes=1, maybe=0, no=1),
            ),
        ],
    )


@pytest.fixture
def platform_link_response():
    return PlatformLinkResponse(
        user_id=uuid.UUID("cccccccc-dddd-eeee-ffff-000000000001"),
        display_name="Test Player",
    )
