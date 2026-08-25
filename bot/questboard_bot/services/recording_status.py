"""Helpers for serialising live recording status."""

import time
from typing import Any


_BYTES_PER_SECOND = 192_000  # 48 kHz stereo s16le


def build_recording_status(bot: Any, rec: Any) -> dict:
    """Return the dashboard-safe live recording payload for an active session."""
    elapsed = int(time.monotonic() - rec.started_at)
    # Track position (silence included) vs decoded speech only. Since every
    # track is now gap-filled against the session clock, position tracks
    # elapsed for everyone and is the live capture tripwire (#327); speech is
    # what still answers "is this person's mic reaching us?".
    track_bytes = rec.sink.bytes_written()
    speech_getter = getattr(rec.sink, "speech_bytes_written", None)
    captured = speech_getter() if speech_getter is not None else dict(track_bytes)

    channel = getattr(rec.voice_client, "channel", None)
    channel_members = list(getattr(channel, "members", []) or [])
    members_by_id = {
        int(member.id): member
        for member in channel_members
        if getattr(member, "id", None) is not None
    }
    captured_user_ids = {int(user_id) for user_id in captured}

    speakers = []
    for user_id, written in captured.items():
        seconds_captured = written // _BYTES_PER_SECOND
        try:
            discord_user = members_by_id.get(int(user_id)) or bot.get_user(user_id)
            display_name = discord_user.display_name if discord_user else str(user_id)
        except Exception:
            display_name = str(user_id)
        speakers.append({
            "user_id": str(user_id),
            "display_name": display_name,
            "seconds_captured": seconds_captured,
            "track_seconds": track_bytes.get(user_id, 0) // _BYTES_PER_SECOND,
        })

    uncaptured_members = []
    for member in channel_members:
        member_id = getattr(member, "id", None)
        if member_id is None or int(member_id) in captured_user_ids:
            continue
        if getattr(member, "bot", False):
            continue
        uncaptured_members.append({
            "user_id": str(member_id),
            "display_name": getattr(member, "display_name", str(member_id)),
        })

    return {
        "active": True,
        "session_id": str(rec.session_id),
        "session_title": rec.session_title,
        "elapsed_seconds": elapsed,
        "speakers": speakers,
        "uncaptured_members": uncaptured_members,
    }


def inactive_recording_status() -> dict:
    return {"active": False}
