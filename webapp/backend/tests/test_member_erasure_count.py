"""The erase confirmation's count is the erase's own (#778, CA-203).

``GET /api/campaigns/{id}/members/{user_id}/recordings`` counts what erasing a
member would remove — "Ade's audio from 11 sessions" — from
``plan_member_erasure``, the same plan ``run_member_erasure`` applies. The test
that matters is the last kind here: count, erase, and check the erase did
exactly what the count said, then count again and find nothing left.

Dana Whitlock is the GM; Ade is the member whose recordings are erased.
"""

import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import delete as sa_delete

from app.config import settings
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.session_highlight import HighlightKind, SessionHighlight
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User
from app.services.transcript_assembly import render_transcript_from_rows
from app.tasks.erasure_tasks import run_member_erasure

ADE_DISCORD = "count-ade-111"
OTHER_DISCORD = "count-other-222"
LONG_AGO = datetime(2019, 3, 2, 19, 0, tzinfo=timezone.utc)


@pytest.fixture
def audio_dirs():
    made: list[Path] = []

    def make(*owners: str) -> Path:
        root = Path(settings.audio_temp_dir)
        root.mkdir(parents=True, exist_ok=True)
        path = root / f"count-{uuid.uuid4()}"
        path.mkdir(parents=True)
        for owner in owners:
            (path / f"{owner}.wav").write_bytes(b"RIFF....WAVEfake")
        (path / "speakers.json").write_text("{}")
        made.append(path)
        return path

    yield make
    for path in made:
        shutil.rmtree(path, ignore_errors=True)


async def _session(db, campaign, gm, title, *, audio_dir=None, rows=(), text=None):
    session = Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm.id,
        confirmed_time=LONG_AGO,
        transcript_updated_at=LONG_AGO,
        audio_file_path=str(audio_dir) if audio_dir else None,
        audio_processing_status=AudioProcessingStatus.ready if audio_dir else None,
    )
    db.add(session)
    await db.flush()
    stored = []
    for seq, (owner, label, line) in enumerate(rows):
        segment = TranscriptSegment(
            session_id=session.id,
            seq=seq,
            track_owner_id=owner,
            speaker_label=label,
            start_seconds=float(seq),
            end_seconds=float(seq) + 1.0,
            text=line,
        )
        db.add(segment)
        stored.append(segment)
    await db.flush()
    if stored:
        session.transcript = render_transcript_from_rows(stored)
    elif text is not None:
        session.transcript = text
    await db.flush()
    return session


async def _seed(db, campaign: Campaign, gm: User, audio_dirs) -> dict:
    ade = User(
        oidc_sub=f"ade-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Ade",
        email=f"ade-{uuid.uuid4()}@test.example",
    )
    db.add(ade)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=campaign.id, user_id=ade.id, role=MemberRole.player)
    )
    db.add(
        CampaignCharacter(
            campaign_id=campaign.id,
            user_id=ade.id,
            name="Wren Ashdown",
            is_active=True,
            position=0,
        )
    )
    db.add(
        PlatformLink(
            user_id=ade.id,
            platform=PlatformType.discord,
            platform_user_id=ADE_DISCORD,
            verified_at=LONG_AGO,
        )
    )
    await db.flush()

    both = await _session(
        db,
        campaign,
        gm,
        "The drowned road",
        audio_dir=audio_dirs(ADE_DISCORD, OTHER_DISCORD),
        rows=[
            (OTHER_DISCORD, "Dana Whitlock", "The water is rising."),
            (ADE_DISCORD, "Wren Ashdown", "I climb the mast."),
        ],
    )
    words_only = await _session(
        db,
        campaign,
        gm,
        "The assayer’s ledger",
        rows=[(ADE_DISCORD, "Wren Ashdown", "Count it twice.")],
    )
    not_there = await _session(
        db,
        campaign,
        gm,
        "Kettlebridge",
        audio_dir=audio_dirs(OTHER_DISCORD),
        rows=[(OTHER_DISCORD, "Dana Whitlock", "Nobody else came.")],
    )
    # Recorded before transcript rows existed (#335): matched by name.
    before_rows = await _session(
        db,
        campaign,
        gm,
        "The first one",
        text="[00:00:01] Dana Whitlock: Welcome.\n[00:00:04] Wren Ashdown: Hello.",
    )
    voice_only = await _session(
        db, campaign, gm, "Unprocessed", audio_dir=audio_dirs(ADE_DISCORD)
    )
    db.add_all(
        [
            SessionHighlight(
                session_id=both.id,
                campaign_id=campaign.id,
                kind=HighlightKind.quote,
                speaker="Wren Ashdown",
                text="I climb the mast.",
            ),
            SessionHighlight(
                session_id=both.id,
                campaign_id=campaign.id,
                kind=HighlightKind.quote,
                speaker="Dana Whitlock",
                text="The water is rising.",
            ),
        ]
    )
    await db.flush()
    return {
        "ade": ade,
        "both": both,
        "words_only": words_only,
        "not_there": not_there,
        "before_rows": before_rows,
        "voice_only": voice_only,
    }


NOTHING = {
    "sessions": 0,
    "recordings": 0,
    "room_recordings": 0,
    "transcripts": 0,
    "quotes": 0,
    "foundry_chat": 0,
    "quotes_withheld": 0,
    "sessions_to_review": 0,
    "foundry_chat_withheld": 0,
    "recordings_not_ready": 0,
}


def _url(campaign, user) -> str:
    return f"/api/campaigns/{campaign.id}/members/{user.id}/recordings"


async def test_it_counts_what_the_erase_would_take(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User, audio_dirs
):
    data = await _seed(db, campaign, gm_user, audio_dirs)

    resp = await gm_client.get(_url(campaign, data["ade"]))

    assert resp.status_code == 200
    assert resp.json() == NOTHING | {
        "sessions": 4,
        "recordings": 2,
        "transcripts": 3,
        "quotes": 1,
    }


async def test_counting_changes_nothing(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User, audio_dirs
):
    data = await _seed(db, campaign, gm_user, audio_dirs)
    before = data["both"].transcript

    await gm_client.get(_url(campaign, data["ade"]))

    await db.refresh(data["both"])
    assert data["both"].transcript == before
    assert data["both"].erasure_notes in (None, [])
    assert (Path(data["both"].audio_file_path) / f"{ADE_DISCORD}.wav").exists()


async def test_the_erase_does_exactly_what_the_count_said(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User, audio_dirs
):
    """Count, erase, compare — then count again and find nothing left."""
    data = await _seed(db, campaign, gm_user, audio_dirs)
    counted = (await gm_client.get(_url(campaign, data["ade"]))).json()

    result = await run_member_erasure(db, campaign.id, data["ade"].id)

    assert result["sessions_scrubbed"] == counted["transcripts"]
    assert result["wavs_deleted"] == counted["recordings"]
    assert result["quotes_deleted"] == counted["quotes"]
    # Every session the erase changed carries its note; the count said how many.
    noted = set()
    for key in ("both", "words_only", "not_there", "before_rows", "voice_only"):
        await db.refresh(data[key])
        if data[key].erasure_notes:
            noted.add(key)
    assert len(noted) == counted["sessions"]
    assert noted == {"both", "words_only", "before_rows", "voice_only"}

    again = (await gm_client.get(_url(campaign, data["ade"]))).json()
    assert again == NOTHING


async def test_a_member_with_no_discord_link_has_no_recording_to_count(
    db, gm_client: AsyncClient, campaign: Campaign, gm_user: User, audio_dirs
):
    """The WAV is named for the Discord account, so without one none is theirs.

    The erase skips audio in that case, so the count does too — and says so by
    counting none, rather than promising a removal that will not happen.
    """
    data = await _seed(db, campaign, gm_user, audio_dirs)
    await db.execute(
        sa_delete(PlatformLink).where(PlatformLink.user_id == data["ade"].id)
    )
    await db.flush()

    counted = (await gm_client.get(_url(campaign, data["ade"]))).json()
    result = await run_member_erasure(db, campaign.id, data["ade"].id)

    assert counted["recordings"] == 0
    assert result["wavs_deleted"] == 0
    assert (Path(data["both"].audio_file_path) / f"{ADE_DISCORD}.wav").exists()


async def test_a_player_may_not_count(
    db, player_client: AsyncClient, campaign_with_player: Campaign, player_user: User
):
    resp = await player_client.get(_url(campaign_with_player, player_user))
    assert resp.status_code == 403


async def test_somebody_not_in_the_campaign_is_not_found(
    gm_client: AsyncClient, campaign: Campaign
):
    stranger = type("U", (), {"id": uuid.uuid4()})()
    resp = await gm_client.get(_url(campaign, stranger))
    assert resp.status_code == 404
