"""What an erase used to leave behind, and what its count used to leave out
(#1583, #1584)."""

import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.config import settings
from app.models.campaign import CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.foundry import FoundryEvent
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import AudioProcessingStatus
from app.models.session_highlight import HighlightKind, SessionHighlight
from app.models.session_transcript_version import SOURCE_ERASURE
from app.models.room_recording import SessionVoice
from app.models.transcript_segment import TranscriptSegment
from app.services import transcript_versions
from app.tasks.reminder_tasks import count_member_erasure, run_member_erasure
from tests.test_member_erasure_labels import Table


@pytest.fixture
def audio_root(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "audio_temp_dir", str(tmp_path))
    return tmp_path


def _recording(root, session, speakers):
    folder = root / str(session.id)
    folder.mkdir()
    for owner in speakers:
        (folder / f"{owner}.wav").write_bytes(b"RIFF")
    (folder / "speakers.json").write_text(json.dumps(speakers))
    session.audio_file_path = str(folder)
    session.audio_processing_status = AudioProcessingStatus.ready
    return folder


async def test_the_timed_words_of_a_line_go_with_it(db):
    table = Table(db)
    ade = await table.person("Ade")
    bo = await table.person("Bo")
    session = await table.session(
        [(table.track(ade), "Ade", "secret"), (table.track(bo), "Bo", "hello")]
    )
    rows = {
        r.speaker_label: r
        for r in await db.scalars(
            select(TranscriptSegment).where(TranscriptSegment.session_id == session.id)
        )
    }
    for row in rows.values():
        row.words = [{"word": row.text, "start": 0, "end": 1}]
    await db.flush()

    await run_member_erasure(db, table.campaign.id, ade.id)

    for row in rows.values():
        await db.refresh(row)
    assert not rows["Ade"].words
    assert rows["Bo"].words == [{"word": "hello", "start": 0, "end": 1}]


@pytest.mark.parametrize("label", ["Addy", "Addy (Thoradin)", "Ade (Thoradin)"])
async def test_the_name_they_chose_and_the_name_with_a_character(db, label):
    """Without a Discord account the label is all there is to go by."""
    table = Table(db)
    ade = await table.person("Ade", linked=False, character="Thoradin")
    ade.display_name_override = "Addy"
    session = await table.session(
        transcript=f"[00:00:00] {label}: Their words.\n[00:00:10] Bo: Mine.",
        quotes=[(label, "Their quote"), ("Bo", "Bo's quote")],
    )

    count = await count_member_erasure(db, table.campaign.id, ade.id)
    await run_member_erasure(db, table.campaign.id, ade.id)

    assert (count["transcripts"], count["quotes"]) == (1, 1)
    assert "Their words." not in session.transcript
    assert "Mine." in session.transcript
    assert await table.quotes() == ["Bo's quote"]


async def test_a_second_paragraph_belongs_to_the_line_above(db):
    table = Table(db)
    ade = await table.person("Ade", linked=False)
    session = await table.session(
        transcript=(
            "Session notes.\n"
            "[00:00:00] Ade: First part.\n"
            "Second part.\n"
            "[00:00:10] Bo: Mine.\n"
            "And more of mine."
        )
    )

    await run_member_erasure(db, table.campaign.id, ade.id)

    assert "First part." not in session.transcript
    assert "Second part." not in session.transcript
    for kept in ("Session notes.", "Bo: Mine.", "And more of mine."):
        assert kept in session.transcript


async def test_a_quote_whose_speaker_was_typed_differently(db):
    table = Table(db)
    ade = await table.person("Ade", character="Thoradin")
    await table.session(
        [(table.track(ade), "Thoradin", "Words.")],
        quotes=[("thoradin", "lower"), (" Thoradin ", "spaced"), ("Bo", "Bo's")],
    )

    count = await count_member_erasure(db, table.campaign.id, ade.id)
    await run_member_erasure(db, table.campaign.id, ade.id)

    assert count["quotes"] == 2
    assert await table.quotes() == ["Bo's"]


async def test_the_discord_nickname_goes_from_the_text_and_the_recording(
    db, audio_root
):
    """An earlier version was labelled with the nickname the recording kept."""
    table = Table(db)
    ade = await table.person("Ade")
    bo = await table.person("Bo")
    session = await table.session(
        [(table.track(ade), "Ade", "Now."), (table.track(bo), "Bo", "Mine.")],
        version="[00:00:00] Adester: Then.\n[00:00:10] Bo: Mine.",
    )
    folder = _recording(
        audio_root, session, {table.track(ade): "Adester", table.track(bo): "Bo"}
    )
    await db.flush()

    await run_member_erasure(db, table.campaign.id, ade.id)

    for text in await table.versions(session):
        assert "Then." not in text and "Mine." in text
    speakers = json.loads((folder / "speakers.json").read_text())
    assert speakers == {table.track(bo): "Bo"}
    assert not (folder / f"{table.track(ade)}.wav").exists()
    assert (folder / f"{table.track(bo)}.wav").exists()


async def test_words_left_only_in_an_earlier_version_are_counted_and_noted(db):
    table = Table(db)
    ade = await table.person("Ade", linked=False)
    session = await table.session(
        transcript="[00:00:00] Bo: Mine.",
        version="[00:00:00] Ade: Then.\n[00:00:10] Bo: Mine.",
    )

    count = await count_member_erasure(db, table.campaign.id, ade.id)
    await run_member_erasure(db, table.campaign.id, ade.id)

    assert count["sessions"] == 1
    assert not any("Then." in text for text in await table.versions(session))
    assert len(session.erasure_notes) == 1
    again = await count_member_erasure(db, table.campaign.id, ade.id)
    assert not any(again.values())


async def test_the_count_says_when_a_shared_name_is_left_alone(db):
    table = Table(db)
    ade = await table.person("Alex", linked=False)
    other = await table.person("Bo", linked=False)
    other.display_name_override = "Alex"
    session = await table.session(
        transcript="[00:00:00] Alex: Whose?", quotes=[("Alex", "Whose quote?")]
    )

    count = await count_member_erasure(db, table.campaign.id, ade.id)
    await run_member_erasure(db, table.campaign.id, ade.id)

    assert count["quotes"] == 0
    assert count["quotes_withheld"] == 1
    assert count["sessions_to_review"] == 1
    assert "Whose?" in session.transcript
    assert await table.quotes() == ["Whose quote?"]


async def test_an_erase_stays_inside_its_own_campaign(db):
    """The same person at another table keeps everything there (#1586)."""
    here, there = Table(db), Table(db)
    ade = await here.person("Ade")
    await there.person("Bo", linked=False)
    db.add(
        CampaignMember(
            campaign_id=there.campaign.id, user_id=ade.id, role=MemberRole.player
        )
    )
    theirs = await here.session(
        [(here.track(ade), "Ade", "here")], quotes=[("Ade", "quote here")]
    )
    other = await there.session(
        [(here.track(ade), "Ade", "elsewhere")], quotes=[("Ade", "quote there")]
    )
    chat = FoundryEvent(
        campaign_id=there.campaign.id,
        session_id=other.id,
        source_id="c1",
        at=datetime.now(timezone.utc),
        kind="chat",
        audience="public",
        author_member_id=ade.id,
        summary="Ade: typed there",
        data={"text": "typed there"},
    )
    db.add(chat)
    await db.flush()

    await run_member_erasure(db, here.campaign.id, ade.id)

    assert "here" not in theirs.transcript
    assert "elsewhere" in other.transcript
    assert await there.quotes() == ["quote there"]
    await db.refresh(chat)
    assert chat.data == {"text": "typed there"}


async def test_an_unverified_discord_link_selects_nobody_elses_track(db, audio_root):
    """Anyone can start linking an account they do not own (#1586)."""
    table = Table(db)
    ade = await table.person("Ade", linked=False)
    db.add(
        PlatformLink(
            user_id=ade.id,
            platform=PlatformType.discord,
            platform_user_id="victim-track",
        )
    )
    session = await table.session([("victim-track", "Victim", "Mine alone.")])
    folder = _recording(audio_root, session, {"victim-track": "Victim"})
    await db.flush()

    await run_member_erasure(db, table.campaign.id, ade.id)

    assert "Mine alone." in session.transcript
    assert (folder / "victim-track.wav").exists()


async def test_the_lines_of_retired_characters_go_too(db):
    """Every character they ever ran, not only the current one (#330, #1586)."""
    table = Table(db)
    ade = await table.person("Ade", linked=False, character="Thoradin")
    db.add_all(
        [
            CampaignCharacter(
                campaign_id=table.campaign.id,
                user_id=ade.id,
                name=name,
                is_active=False,
                position=position,
            )
            for position, name in enumerate(["Mira", "Orsk"], start=1)
        ]
    )
    await db.flush()
    session = await table.session(
        transcript="[00:00:00] Thoradin: first words\n"
        "[00:00:10] Mira: second words\n"
        "[00:00:20] Orsk: third words"
    )

    await run_member_erasure(db, table.campaign.id, ade.id)

    assert session.transcript == (
        "[00:00:00] Thoradin: [removed]\n"
        "[00:00:10] Mira: [removed]\n"
        "[00:00:20] Orsk: [removed]"
    )


@pytest.mark.parametrize("recorded", [False, True])
async def test_the_erase_commits_what_it_did(db, audio_root, monkeypatch, recorded):
    """The test session only flushes, so a lost commit would go unseen (#1586)."""
    table = Table(db)
    ade = await table.person("Ade")
    session = await table.session([(table.track(ade), "Ade", "secret")])
    if recorded:
        _recording(audio_root, session, {table.track(ade): "Ade"})
        await db.flush()
    committed = []

    async def commit():
        await db.flush()
        entry = await table.audit()
        committed.append(entry.context["wavs_deleted"])

    monkeypatch.setattr(db, "commit", commit)

    await run_member_erasure(db, table.campaign.id, ade.id)

    # The words first; then, once the file has gone, the record saying so.
    assert committed == ([0, 1] if recorded else [0])


async def test_two_players_typing_under_one_name_in_an_edited_transcript(db):
    """Only the erased player's typed line goes (#1586)."""
    table = Table(db)
    ade = await table.person("Ade", linked=False)
    bo = await table.person("Bo", linked=False)
    label = "[typed] Thoradin"
    session = await table.session(
        [(str(ade.id), label, "mine typed"), (str(bo.id), label, "gm typed")],
        transcript="Edited by hand.\n"
        f"[00:00:00] {label}: mine typed\n"
        f"[00:00:10] {label}: gm typed",
    )

    await run_member_erasure(db, table.campaign.id, ade.id)

    assert "mine typed" not in session.transcript
    assert "gm typed" in session.transcript


async def test_anothers_put_aside_room_line_under_a_shared_name_stays(db):
    """A "noise" voice's lines are matched by label, which two people can share
    (#1586)."""
    table = Table(db)
    ade = await table.person("Ade", linked=False)
    bo = await table.person("Bo", linked=False)
    session = await table.session([(f"room:{ade.id}", "Alex", "leaver words")])
    session.recording_source = "room"
    voice = SessionVoice(
        session_id=session.id,
        number=2,
        label="SPEAKER_02",
        seconds=3.0,
        turns=1,
        clips=[],
        removed_lines=[
            {
                "start": 5.0,
                "end": 6.0,
                "text": "stayer aside",
                "speaker": "Alex",
                "speaker_label": "Alex",
                "track_owner_id": f"room:{bo.id}",
                "words": [],
            }
        ],
    )
    db.add(voice)
    await db.flush()

    await run_member_erasure(db, table.campaign.id, ade.id)

    assert "leaver words" not in session.transcript
    await db.refresh(voice)
    assert voice.removed_lines[0]["text"] == "stayer aside"


async def test_room_lines_go_after_the_speaker_has_linked_discord(db):
    """With a link, names no longer find them: only the room owner does (#1586)."""
    table = Table(db)
    ade = await table.person("Ade")
    session = await table.session([(f"room:{ade.id}", "Ade", "room words")])

    await run_member_erasure(db, table.campaign.id, ade.id)

    assert session.transcript == "[00:00:00] Ade: [removed]"


async def test_the_redacted_transcript_is_kept_as_an_erasure_version(db):
    """The history must show that the text changed, and why (D376, #1586)."""
    table = Table(db)
    ade = await table.person("Ade")
    session = await table.session([(table.track(ade), "Ade", "secret")])

    await run_member_erasure(db, table.campaign.id, ade.id)

    (version,) = await transcript_versions.list_for_session(db, session.id)
    assert (version.source, version.text) == (SOURCE_ERASURE, session.transcript)


async def test_a_moment_naming_them_is_kept_when_their_quotes_go(db):
    """Only quotes are their words (#1586)."""
    table = Table(db)
    ade = await table.person("Ade")
    session = await table.session(
        [(table.track(ade), "Ade", "secret")], quotes=[("Ade", "a quote")]
    )
    db.add(
        SessionHighlight(
            session_id=session.id,
            campaign_id=table.campaign.id,
            kind=HighlightKind.moment,
            speaker="Ade",
            text="a moment",
        )
    )
    await db.flush()

    await run_member_erasure(db, table.campaign.id, ade.id)

    assert await table.quotes() == ["a moment"]
