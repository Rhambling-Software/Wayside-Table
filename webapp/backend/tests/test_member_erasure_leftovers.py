"""What an erase used to leave behind, and what its count used to leave out
(#1583, #1584)."""

import json

import pytest
from sqlalchemy import select

from app.config import settings
from app.models.session import AudioProcessingStatus
from app.models.transcript_segment import TranscriptSegment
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
