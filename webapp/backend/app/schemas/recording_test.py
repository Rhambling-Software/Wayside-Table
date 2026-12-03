"""Schemas for Test the bot (D124, #824). See ``app.models.recording_test``."""

import uuid
from datetime import datetime

from pydantic import BaseModel


class RecordingTestCreate(BaseModel):
    """``POST /api/campaigns/{id}/recording-tests``.

    *keep* is the launch choice (D150): keep the results as a test run, or
    delete them when the GM closes them. False is the page's default.
    """

    keep: bool = False


class RecordingTestLive(BaseModel):
    """What the bot is saying right now about a test it is recording."""

    elapsed_seconds: int = 0
    # ``{"speakers": [{name, seconds}], "silent": [name], "unlinked": n}``.
    heard: dict = {}
    # The bot's check of the last minute (#1492 follow-up): most of what
    # arrived couldn't be decoded. False from a bot that doesn't check.
    audio_damaged: bool = False


class RecordingTestOut(BaseModel):
    id: uuid.UUID
    campaign_id: uuid.UUID
    started_by_name: str | None = None
    keep: bool
    seconds: int
    # ``handing_over`` is reported for a row still ``recording`` once the bot
    # has stopped saying so, which is the moment it is.
    status: str
    failed_stage: str | None = None
    error: str | None = None
    stages: dict = {}
    heard: dict | None = None
    voice_channel: str | None = None
    # Where the announcement landed: "channel", "voice_chat", or None when
    # nobody could be told (D171) — the page warns the GM on None.
    announced_in: str | None = None
    transcript: str | None = None
    summary: str | None = None
    audio_deleted: bool = False
    created_at: datetime
    finished_at: datetime | None = None
    live: RecordingTestLive | None = None
