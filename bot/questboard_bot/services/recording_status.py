"""Helpers for serialising live recording status."""

import time
from typing import Any

from questboard_bot.utils import capture_health


def unknown_speaker_label(user_id: int | str) -> str:
    """Placeholder display name for a speaker Discord's caches cannot resolve.

    Both this module and ``cogs/recording.py`` hit the same cache-miss case —
    a captured speaker whose guild-member and global-user lookups both come
    back empty — and used to fall back to the bare Discord snowflake, which is
    unreadable and, worse, made it into transcripts written under that "name"
    (#344). Shaped to match the backend's own fallback for a *missing*
    speakers.json entry (``f"Unknown speaker {stem[-4:]}"`` in
    ``recording_tasks.py``), so a present-but-unresolved name and an absent one
    read identically to a GM instead of inventing a third form.
    """
    return f"Unknown speaker {str(user_id)[-4:]}"


def build_recording_status(bot: Any, rec: Any) -> dict:
    """Return the dashboard-safe live recording payload for an active session."""
    elapsed = int(time.monotonic() - rec.started_at)
    # Both counters are in the sink's *output* format, so take the rate from
    # the sink that wrote them rather than restating it here. This module
    # carried its own 192_000 (48 kHz stereo) literal for three releases after
    # #176 moved the conversion into the capture path, which reported every
    # track at a sixth of its true length and fired the "falling behind"
    # tripwire on every session over two minutes long (#565). A rate owned by
    # the sink cannot drift from the bytes the sink produces.
    bytes_per_second = rec.sink.BYTES_PER_SECOND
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
        seconds_captured = written // bytes_per_second
        try:
            discord_user = members_by_id.get(int(user_id)) or bot.get_user(user_id)
            display_name = (
                discord_user.display_name if discord_user else unknown_speaker_label(user_id)
            )
        except Exception:
            display_name = unknown_speaker_label(user_id)
        speaker = {
            "user_id": str(user_id),
            "display_name": display_name,
            "seconds_captured": seconds_captured,
            "track_seconds": track_bytes.get(user_id, 0) // bytes_per_second,
        }
        # Whether they are still in the voice channel (#731, D120: "4 of 5
        # here"). ``speakers`` is everyone heard this recording, so without
        # this someone who spoke and left still counted as here until the
        # stop. Read from the channel's member list, which discord.py keeps
        # current from voice-state updates, and this payload is rebuilt every
        # two seconds, so it follows a leave within one tick. Left out when
        # the channel itself is unknown (a voice client mid-reconnect): a
        # missing key reads as "still here" to the backend, which is the
        # better guess than telling the table everyone walked out.
        if channel is not None:
            speaker["in_channel"] = int(user_id) in members_by_id
        speakers.append(speaker)

    uncaptured_members = []
    for member in channel_members:
        member_id = getattr(member, "id", None)
        if member_id is None or int(member_id) in captured_user_ids:
            continue
        if getattr(member, "bot", False):
            continue
        uncaptured_members.append({
            "user_id": str(member_id),
            # The one bare-snowflake fallback #344's sweep missed. Lower stakes
            # than the transcript path — this is the live dashboard, not a name
            # the LLM will read as a person — but it is the same unreadable
            # string in front of the same GM, and there is a helper for it.
            "display_name": getattr(member, "display_name", None)
            or unknown_speaker_label(member_id),
        })

    audio_health = _audio_health(rec)
    # Audio is arriving but the disk refuses it (#1614). Additive, and only
    # when it is true.
    not_saving = getattr(rec.sink, "not_saving", None)
    if callable(not_saving) and not_saving() is True:
        audio_health["not_saving"] = True
    # Off the air, and on its way back into the voice channel (D411). Additive.
    if isinstance(getattr(rec, "lost_at", None), float):
        audio_health["reconnecting"] = True

    test_id = getattr(rec, "test_id", None)
    if test_id is not None:
        # Test the bot (D124): ``test_id`` and **no** ``session_id``, so no
        # reader keyed on the session — the recording panel, the live bar,
        # the quick note's stamp — can take a test for the table being played.
        return {
            "active": True,
            "test_id": str(test_id),
            "started_by": getattr(rec, "started_by", None),
            "campaign_name": getattr(rec, "campaign_name", None),
            "seconds": getattr(rec, "test_seconds", None),
            "elapsed_seconds": elapsed,
            "speakers": speakers,
            "uncaptured_members": uncaptured_members,
            "announced_in": getattr(rec, "announced_in", None),
            **audio_health,
        }

    return {
        "active": True,
        "session_id": str(rec.session_id),
        "session_title": rec.session_title,
        "elapsed_seconds": elapsed,
        "speakers": speakers,
        "uncaptured_members": uncaptured_members,
        # D171: where the start announcement landed, or None if nobody could
        # be told — so a page opened after the fact still sees the warning,
        # not just the GM whose Start click got it.
        "announced_in": getattr(rec, "announced_in", None),
        **audio_health,
    }


def _audio_health(rec: Any) -> dict:
    """``{"audio_health": {damaged, undecodable_ratio}}`` over the last minute,
    or nothing when this recording cannot say (#1492 follow-up).

    Additive on the wire: the backend passes the payload through, and a page
    that does not know the key ignores it. Left out rather than reported
    healthy when the sink or the tracker is missing, so an unknown never reads
    as a clean bill.
    """
    live = getattr(rec, "live_health", None)
    stats = getattr(getattr(rec, "sink", None), "packet_stats", None)
    if not isinstance(live, capture_health.LiveHealth) or not callable(stats):
        return {}
    try:
        receive = capture_health.receive_health(getattr(rec, "voice_client", None))
        packet_stats = stats()
        if not isinstance(packet_stats, dict):
            return {}
        return {"audio_health": live.check(packet_stats, receive)}
    except Exception:  # noqa: BLE001 — the status tick must keep ticking
        return {}


def inactive_recording_status() -> dict:
    return {"active": False}
