"""Tests for per-player erasure from transcripts and recordings (#118).

Covers the testable core ``run_member_erasure`` (driven directly with the
per-test transactional session) and the ``erase-recordings`` endpoint authz.

The core is exercised in-transaction (no ``task_session``) so transcript FTS
re-indexing, highlight/cache deletes and the erasure note are all visible on the
same ``db`` connection the assertions query.
"""

import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import func, select

from app.config import settings
from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.lore_extract_cache import LoreExtractCache
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.session_highlight import HighlightKind, SessionHighlight
from app.models.user import User
from app.tasks.reminder_tasks import _scrub_transcript_for_labels, run_member_erasure

# Unique tokens so FTS assertions are unambiguous. The *_WORD tokens live in the
# speaker labels (character name / display name), which the scrub deliberately
# PRESERVES (the "[HH:MM:SS] Speaker:" skeleton stays for timeline readability).
# The *_SPOKEN tokens live in the spoken text, which is what erasure redacts — so
# FTS-after-scrub assertions target the SPOKEN tokens, not the label tokens.
_CHAR_WORD = "zzqxcharacterword"
_DISPLAY_WORD = "zzqxdisplayword"
_OTHER_WORD = "zzqxotherword"
_CHAR_SPOKEN = "zzqxcharspokenword"
_DISPLAY_SPOKEN = "zzqxdisplayspokenword"

_DISCORD_ID = "erase-discord-777"


async def _seed(db, *, with_discord=True):
    """Seed a campaign with a GM, a target member (character + display name),
    a linked Discord account, one recorded session and one clean session."""
    suffix = uuid.uuid4()
    gm = User(
        oidc_sub=f"erase-gm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="Erase GM",
        email=f"erase-gm-{suffix}@test.example",
    )
    member = User(
        oidc_sub=f"erase-member-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name=f"Bob {_DISPLAY_WORD}",  # the Discord-fallback speaker label
        email=f"erase-member-{suffix}@test.example",
    )
    db.add_all([gm, member])
    await db.flush()

    campaign = Campaign(name=f"Erase Campaign {suffix}", owner_id=gm.id)
    db.add(campaign)
    await db.flush()
    db.add_all(
        [
            CampaignMember(campaign_id=campaign.id, user_id=gm.id, role=MemberRole.gm),
            CampaignMember(
                campaign_id=campaign.id,
                user_id=member.id,
                role=MemberRole.player,
            ),
        ]
    )
    await db.flush()
    db.add(
        CampaignCharacter(
            campaign_id=campaign.id,
            user_id=member.id,
            name=f"Thoradin {_CHAR_WORD}",
            is_active=True,
            position=0,
        )
    )
    if with_discord:
        db.add(
            PlatformLink(
                user_id=member.id,
                platform=PlatformType.discord,
                platform_user_id=_DISCORD_ID,
                verified_at=datetime.now(timezone.utc),
            )
        )
    await db.flush()

    # A recorded session where the member speaks under BOTH labels, plus another
    # speaker who must be left untouched.
    transcript = "\n".join(
        [
            f"[00:00:01] Thoradin {_CHAR_WORD}: I strike the {_CHAR_SPOKEN} down.",
            f"[00:00:05] Alice: watch out for the {_OTHER_WORD} trap.",
            f"[00:00:09] Bob {_DISPLAY_WORD}: rolling {_DISPLAY_SPOKEN} now.",
            "[00:00:12] Alice: nicely done everyone.",
        ]
    )
    session = Session(
        campaign_id=campaign.id,
        title="Recorded Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm.id,
        transcript=transcript,
        summary="The party fought goblins.",
        transcript_updated_at=datetime.now(timezone.utc),
    )
    # A clean session with no member lines (control for cache selectivity).
    clean = Session(
        campaign_id=campaign.id,
        title="Clean Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm.id,
        transcript="[00:00:01] Alice: nothing to see here.",
    )
    db.add_all([session, clean])
    await db.flush()
    return {
        "gm": gm,
        "member": member,
        "campaign": campaign,
        "session": session,
        "clean": clean,
    }


async def _fts_hits(db, session_id, word) -> int:
    return (
        await db.execute(
            select(func.count())
            .select_from(Session)
            .where(
                Session.id == session_id,
                Session.transcript_search_vector.op("@@")(
                    func.plainto_tsquery("english", word)
                ),
            )
        )
    ).scalar_one()


# ── Overlap-range lines are scrubbed like any other (#345) ────────────────────


def test_scrub_redacts_an_old_form_line():
    transcript = "\n".join(
        [
            "[00:00:01] Thorry: something incriminating.",
            "[00:00:05] Alice: unrelated.",
        ]
    )
    new_transcript, changed = _scrub_transcript_for_labels(transcript, {"Thorry"})
    assert changed is True
    assert new_transcript.split("\n") == [
        "[00:00:01] Thorry: [removed]",
        "[00:00:05] Alice: unrelated.",
    ]


def test_scrub_redacts_a_range_form_line_and_keeps_the_range():
    # A line that overlapped another track renders `[start-end]` (#345); the
    # scrub must still recognise it as that speaker's line, and the range
    # stamp itself is preserved — only the spoken text is redacted.
    transcript = "\n".join(
        [
            "[00:00:01-00:00:12] Thorry: something incriminating, overlapping GM.",
            "[00:00:05] Alice: unrelated.",
        ]
    )
    new_transcript, changed = _scrub_transcript_for_labels(transcript, {"Thorry"})
    assert changed is True
    assert new_transcript.split("\n") == [
        "[00:00:01-00:00:12] Thorry: [removed]",
        "[00:00:05] Alice: unrelated.",
    ]


# ── 1. Transcript scrub + FTS re-index ─────────────────────────────────────────


async def test_transcript_scrub_redacts_both_labels_and_reindexes(db):
    data = await _seed(db)
    session = data["session"]

    # Sanity: the member's spoken words (under both labels) are FTS-indexed.
    assert await _fts_hits(db, session.id, _CHAR_SPOKEN) == 1
    assert await _fts_hits(db, session.id, _DISPLAY_SPOKEN) == 1

    result = await run_member_erasure(db, data["campaign"].id, data["member"].id)
    assert result["sessions_scrubbed"] == 1

    await db.refresh(session)
    lines = session.transcript.split("\n")
    # Member lines redacted (spoken text gone), skeleton preserved.
    assert lines[0] == f"[00:00:01] Thoradin {_CHAR_WORD}: [removed]"
    assert lines[2] == f"[00:00:09] Bob {_DISPLAY_WORD}: [removed]"
    # The other speaker's lines are untouched.
    assert lines[1] == f"[00:00:05] Alice: watch out for the {_OTHER_WORD} trap."
    assert lines[3] == "[00:00:12] Alice: nicely done everyone."

    # FTS: the member's spoken words are gone (searching them returns nothing);
    # the other speaker's word remains. (The speaker labels are preserved by
    # design, so we assert on spoken content, not the label tokens.)
    assert await _fts_hits(db, session.id, _CHAR_SPOKEN) == 0
    assert await _fts_hits(db, session.id, _DISPLAY_SPOKEN) == 0
    assert await _fts_hits(db, session.id, _OTHER_WORD) == 1


# ── 2. Highlights: only the member's quotes are deleted ────────────────────────


async def test_erasure_deletes_member_quotes_only(db):
    data = await _seed(db)
    campaign, session = data["campaign"], data["session"]
    db.add_all(
        [
            SessionHighlight(
                session_id=session.id,
                campaign_id=campaign.id,
                kind=HighlightKind.quote,
                speaker=f"Thoradin {_CHAR_WORD}",
                text="I strike the goblin down.",
            ),
            SessionHighlight(
                session_id=session.id,
                campaign_id=campaign.id,
                kind=HighlightKind.quote,
                speaker=f"Bob {_DISPLAY_WORD}",
                text="rolling for initiative now.",
            ),
            SessionHighlight(
                session_id=session.id,
                campaign_id=campaign.id,
                kind=HighlightKind.quote,
                speaker="Alice",
                text="nicely done everyone.",
            ),
            SessionHighlight(
                session_id=session.id,
                campaign_id=campaign.id,
                kind=HighlightKind.moment,
                speaker=None,
                text="The goblin ambush was survived.",
            ),
        ]
    )
    await db.flush()

    result = await run_member_erasure(db, campaign.id, data["member"].id)
    assert result["quotes_deleted"] == 2

    remaining = (
        (
            await db.execute(
                select(SessionHighlight).where(
                    SessionHighlight.campaign_id == campaign.id
                )
            )
        )
        .scalars()
        .all()
    )
    speakers = {(h.kind, h.speaker) for h in remaining}
    assert (HighlightKind.quote, "Alice") in speakers
    assert (HighlightKind.moment, None) in speakers
    assert len(remaining) == 2


# ── 3. Pipeline cache purge (scrubbed sessions only) ───────────────────────────


async def test_erasure_purges_cache_for_scrubbed_sessions_only(db):
    data = await _seed(db)
    campaign, session, clean = data["campaign"], data["session"], data["clean"]
    db.add_all(
        [
            LoreExtractCache(session_id=session.id, chunk_index=0, extracts=[]),
            LoreExtractCache(session_id=session.id, chunk_index=1, extracts=[]),
            LoreExtractCache(session_id=clean.id, chunk_index=0, extracts=[]),
        ]
    )
    await db.flush()

    result = await run_member_erasure(db, campaign.id, data["member"].id)
    assert result["cache_rows"] == 2

    scrubbed_cache = (
        await db.execute(
            select(func.count())
            .select_from(LoreExtractCache)
            .where(LoreExtractCache.session_id == session.id)
        )
    ).scalar_one()
    clean_cache = (
        await db.execute(
            select(func.count())
            .select_from(LoreExtractCache)
            .where(LoreExtractCache.session_id == clean.id)
        )
    ).scalar_one()
    assert scrubbed_cache == 0
    assert clean_cache == 1  # untouched


# ── 4. Audio: member WAV deleted, others kept; missing dir is a no-op ──────────


async def test_erasure_deletes_member_wav_keeps_others(db):
    root = Path(settings.audio_temp_dir)
    root.mkdir(parents=True, exist_ok=True)
    audio_dir = root / f"erase-{uuid.uuid4()}"
    audio_dir.mkdir(parents=True, exist_ok=True)
    member_wav = audio_dir / f"{_DISCORD_ID}.wav"
    other_wav = audio_dir / "other-speaker-999.wav"
    member_wav.write_bytes(b"RIFFmember")
    other_wav.write_bytes(b"RIFFother")
    (audio_dir / "speakers.json").write_text("{}")

    try:
        data = await _seed(db)
        session = data["session"]
        session.audio_file_path = str(audio_dir)
        session.audio_processing_status = AudioProcessingStatus.ready
        await db.flush()

        result = await run_member_erasure(db, data["campaign"].id, data["member"].id)
        assert result["wavs_deleted"] == 1
        assert not member_wav.exists()
        assert other_wav.exists()
        assert (audio_dir / "speakers.json").exists()
    finally:
        import shutil

        shutil.rmtree(audio_dir, ignore_errors=True)


async def test_erasure_missing_audio_dir_is_noop(db):
    data = await _seed(db)
    session = data["session"]
    session.audio_file_path = str(
        Path(settings.audio_temp_dir) / f"does-not-exist-{uuid.uuid4()}"
    )
    await db.flush()

    result = await run_member_erasure(db, data["campaign"].id, data["member"].id)
    # Transcript still scrubbed; no WAV deleted, no crash.
    assert result["wavs_deleted"] == 0
    assert result["sessions_scrubbed"] == 1


async def test_erasure_without_discord_link_skips_audio(db):
    data = await _seed(db, with_discord=False)
    result = await run_member_erasure(db, data["campaign"].id, data["member"].id)
    assert result["wavs_deleted"] == 0
    # Transcript + quotes work regardless of a Discord link.
    assert result["sessions_scrubbed"] == 1


# ── 5. Erasure note + audit; idempotent second run writes nothing ──────────────


async def test_erasure_note_audit_and_idempotency(db):
    data = await _seed(db)
    campaign, session, member = data["campaign"], data["session"], data["member"]

    actor_id = uuid.uuid4()
    result = await run_member_erasure(db, campaign.id, member.id, actor_id=actor_id)
    assert result["changed"] is True

    await db.refresh(session)
    assert session.erasure_notes is not None
    assert len(session.erasure_notes) == 1
    note = session.erasure_notes[0]
    assert note["member_user_id"] == str(member.id)
    assert "removed" in note["note"]
    assert "erased_at" in note
    # Never leak transcript text into the note.
    assert _CHAR_WORD not in note["note"]

    audit_count = (
        await db.execute(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.event == "member.recordings_erased",
                AuditLog.target_id == str(member.id),
            )
        )
    ).scalar_one()
    assert audit_count == 1

    entry = (
        await db.execute(
            select(AuditLog).where(
                AuditLog.event == "member.recordings_erased",
                AuditLog.target_id == str(member.id),
            )
        )
    ).scalar_one()
    assert entry.target_type == "user"
    assert entry.campaign_id == campaign.id
    # The acting GM/admin is recorded on the audit entry (accountability for a
    # destructive privacy action), not the system actor.
    assert entry.actor_id == actor_id
    assert entry.context["sessions_scrubbed"] == 1

    # ── Second run: nothing left to change → no new note, no new audit entry ──
    result2 = await run_member_erasure(db, campaign.id, member.id)
    assert result2["changed"] is False

    await db.refresh(session)
    assert len(session.erasure_notes) == 1  # unchanged

    audit_count2 = (
        await db.execute(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.event == "member.recordings_erased",
                AuditLog.target_id == str(member.id),
            )
        )
    ).scalar_one()
    assert audit_count2 == 1


# ── 6. Endpoint authz + enqueue ────────────────────────────────────────────────


async def test_erase_endpoint_gm_allowed(gm_client, db, campaign, player_user):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.flush()

    with patch("app.tasks.reminder_tasks.erase_member_recordings.delay") as mock_delay:
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/members/{player_user.id}/erase-recordings",
        )
    assert resp.status_code == 202
    mock_delay.assert_called_once()


async def test_erase_endpoint_tolerates_old_regenerate_summaries_body(
    gm_client, db, campaign, player_user
):
    """A pre-D94 client still sending ``regenerate_summaries`` must not 422.

    The option is gone (#797) and the endpoint takes no body, so FastAPI never
    parses this request's JSON at all — it is simply ignored.
    """
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.flush()

    with patch("app.tasks.reminder_tasks.erase_member_recordings.delay") as mock_delay:
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/members/{player_user.id}/erase-recordings",
            json={"regenerate_summaries": False},
        )
    assert resp.status_code == 202
    mock_delay.assert_called_once()


async def test_erase_endpoint_admin_allowed(admin_client, db, campaign, player_user):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.flush()

    with patch("app.tasks.reminder_tasks.erase_member_recordings.delay") as mock_delay:
        resp = await admin_client.post(
            f"/api/campaigns/{campaign.id}/members/{player_user.id}/erase-recordings",
        )
    assert resp.status_code == 202
    mock_delay.assert_called_once()


async def test_erase_endpoint_non_gm_member_forbidden(
    player_client, db, campaign_with_player, player_user
):
    with patch("app.tasks.reminder_tasks.erase_member_recordings.delay") as mock_delay:
        resp = await player_client.post(
            f"/api/campaigns/{campaign_with_player.id}"
            f"/members/{player_user.id}/erase-recordings",
        )
    assert resp.status_code == 403
    mock_delay.assert_not_called()


async def test_erase_endpoint_gm_of_another_campaign_forbidden(
    gm_client, db, campaign, player_user
):
    """Running one campaign gives no power over the people in another (#1586)."""
    data = await _seed(db)
    with patch("app.tasks.reminder_tasks.erase_member_recordings.delay") as mock_delay:
        resp = await gm_client.post(
            f"/api/campaigns/{data['campaign'].id}"
            f"/members/{data['member'].id}/erase-recordings",
        )
    assert resp.status_code == 403
    mock_delay.assert_not_called()


async def test_erase_endpoint_unknown_member_404(gm_client, campaign):
    with patch("app.tasks.reminder_tasks.erase_member_recordings.delay") as mock_delay:
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/members/{uuid.uuid4()}/erase-recordings",
        )
    assert resp.status_code == 404
    mock_delay.assert_not_called()


# ── Erasing one member must not destroy another's written work (#397) ────────


async def test_erasure_never_calls_process_audio(db):
    """Erasure no longer touches summaries at all (D94, #797).

    The erase dialog used to offer to regenerate summaries afterwards, which
    queued `process_audio` directly, bypassing the bot-upload endpoint where
    the overwrite check used to live — silently replacing a *different* GM's
    edited summary, the same loss #397 was filed for. The option is gone: a
    recap or summary a GM wrote stays exactly as written, so `run_member_erasure`
    must never reach for `process_audio` at all, with anything erased or not.
    """
    from app.tasks import reminder_tasks

    root = Path(settings.audio_temp_dir)
    root.mkdir(parents=True, exist_ok=True)
    audio_dir = root / f"erase-noregen-{uuid.uuid4()}"
    audio_dir.mkdir(parents=True, exist_ok=True)
    (audio_dir / f"{_DISCORD_ID}.wav").write_bytes(b"RIFFmember")
    (audio_dir / "speakers.json").write_text("{}")

    data = await _seed(db)
    session = data["session"]
    session.audio_file_path = str(audio_dir)
    session.audio_processing_status = AudioProcessingStatus.ready
    await db.flush()

    with patch.object(reminder_tasks, "process_audio") as mock_process_audio:
        await run_member_erasure(db, data["campaign"].id, data["member"].id)

    mock_process_audio.delay.assert_not_called()


async def test_reprocessing_deliberately_still_replaces():
    """The other half: an explicit replace must still work, or retry and admin
    reprocess would silently do nothing."""
    import inspect

    from app.tasks.reminder_tasks import process_audio

    params = inspect.signature(process_audio).parameters
    assert (
        "replace_existing" in params
    ), "callers that mean to replace need a way to say so"
    assert (
        params["replace_existing"].default is False
    ), "the safe behaviour must be the default; replacing is what gets spelled out"
