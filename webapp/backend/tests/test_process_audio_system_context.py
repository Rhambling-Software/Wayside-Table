"""``process_audio`` threads the resolved game-system context into
``summarise`` (#457).

``test_system_aware_prompts.py`` unit-tests
``game_system_service.resolve_system_prompt_context`` directly and covers
one of its call sites (the lore proposer), but nothing
exercised ``process_audio``'s own use of it — the note that used to sit at the
top of that file (removed in the same change as this one) recorded the gap
rather than leaving it silent. This file is what closes it.

The seam is the one in ``test_hallucination_filter.py``: ``process_audio.run``
with only the two provider calls stubbed. The one deliberate difference is
that ``summary_writer.summarise`` is intercepted rather than given a canned
answer, so what it is called with can be asserted directly rather than only
that it was called.

Both cases below let the REAL ``resolve_system_prompt_context`` run against an
in-memory, never-persisted ``Campaign`` — no database needed for either
branch: the free-form branch returns ``campaign.game_system`` on a plain
attribute read, and the linked branch reads ``campaign.game_system_ref`` once
that relationship is set directly, which is enough to satisfy the resolver's
``sqlalchemy.inspect``-based loaded check without ever touching a session.
"""

import json
import types
import uuid
from contextlib import asynccontextmanager

import pytest

from app.models.campaign import Campaign
from app.models.game_system import GameSystem
from app.models.session import AudioProcessingStatus
from app.services import game_system_service
from app.services.speaker_service import SpeakerIdentity
from tests.fake_redis import install_fake_redis

#: Two lines are enough — this test's subject is the game-system argument
#: `summarise` receives, not anything about the transcript itself.
FAKE_SEGMENTS = [
    {"start": 1.0, "end": 4.0, "text": "We regroup at the old mill."},
    {"start": 6.0, "end": 9.0, "text": "The mill door is barred from inside."},
]


@pytest.fixture
def seam(monkeypatch, tmp_path):
    """``process_audio`` with only the two provider calls stubbed, and
    ``summary_writer.summarise`` replaced with a capture instead of a canned
    answer.

    Returns a factory: call it with the ``Campaign`` (or ``None``)
    ``get_campaign_even_in_trash`` should resolve to. It returns ``(captured,
    session_id)`` — ``captured`` fills in as ``process_audio`` runs, and ends
    up holding ``game_system``, whatever ``summarise`` was called with.
    """
    from app.providers.llm import LLMConfig
    from app.services import (
        audio_path_service,
        audio_service,
        campaign_service,
        highlight_finder,
        post_session_tasks,
        recorded_tracks,
        settings_service,
        speaker_service,
        summary_events,
        summary_writer,
        transcript_assembly,
        usage_service,
    )
    from app.services.settings_service import WhisperConfig
    from app.tasks import recording_tasks

    install_fake_redis(monkeypatch)

    session_dir = tmp_path / "session"
    session_dir.mkdir()
    (session_dir / "222.wav").write_bytes(b"RIFF")
    (session_dir / "speakers.json").write_text(json.dumps({"222": "Kira"}))

    monkeypatch.setattr(
        audio_path_service, "validate_audio_path", lambda *a, **k: session_dir
    )
    monkeypatch.setattr(
        transcript_assembly, "check_tracks_cover_session", lambda *a, **k: None
    )
    monkeypatch.setattr(
        recorded_tracks, "drop_silent_tracks", lambda tracks: (tracks, [])
    )

    identity = SpeakerIdentity(
        owner_id="222", label="Kira", role="player", display_name="ash"
    )

    async def _identities(*a, **k):
        return [identity]

    monkeypatch.setattr(speaker_service, "resolve_speakers", _identities)
    monkeypatch.setattr(speaker_service, "format_legend", lambda ids: "Kira = Kira")

    async def _whisper(*a, **k):
        return WhisperConfig(
            endpoint_url="http://asr:9000", api_key="", provider="local_whisper"
        )

    async def _llm(*a, **k):
        return LLMConfig(
            endpoint_url="http://gpu:8080", api_key="", model="m", provider="llamacpp"
        )

    async def _vad(*a, **k):
        return None

    async def _beats_mode(*a, **k):
        return settings_service.SUMMARISATION_MODE_BEATS

    monkeypatch.setattr(settings_service, "get_whisper_config", _whisper)
    monkeypatch.setattr(settings_service, "get_llm_config", _llm)
    monkeypatch.setattr(settings_service, "get_vad_config", _vad)
    monkeypatch.setattr(settings_service, "get_summarisation_mode", _beats_mode)

    async def _noop(*a, **k):
        return None

    async def _empty_vocabulary(*a, **k):
        return ()

    async def _empty_frozenset(*a, **k):
        return frozenset()

    async def _empty_dict(*a, **k):
        return {}

    monkeypatch.setattr(recording_tasks, "resolve_asr_vocabulary", _empty_vocabulary)
    monkeypatch.setattr(recording_tasks, "resolve_person_names", _empty_frozenset)
    monkeypatch.setattr(recording_tasks, "resolve_character_aliases", _empty_dict)

    async def _transcribe(tracks, *a, **k):
        return (
            [
                dict(seg, speaker=tracks[0].label, track_owner_id=tracks[0].owner_id)
                for seg in FAKE_SEGMENTS
            ],
            None,
            None,
        )

    monkeypatch.setattr(audio_service, "transcribe_with_optional_vad", _transcribe)

    async def _highlights(*a, **k):
        return []

    async def _persist(db, session, *, record, identities, model):
        pass

    monkeypatch.setattr(highlight_finder, "extract_highlights", _highlights)
    monkeypatch.setattr(recording_tasks, "_persist_summarisation_run", _persist)
    monkeypatch.setattr(recording_tasks, "apply_post_processing_audio_retention", _noop)
    monkeypatch.setattr(
        summary_events, "on_session_summary_available", lambda *a, **k: []
    )
    monkeypatch.setattr(post_session_tasks, "record_fanout", _noop)
    monkeypatch.setattr(recording_tasks, "_notify_gms_processing_failed", _noop)

    async def _usage(db, *, status, **kwargs):
        return None

    monkeypatch.setattr(usage_service, "record_session_usage", _usage)

    captured: dict = {}

    async def _summarise(transcript, campaign_name, game_system, target, *a, **kw):
        captured["game_system"] = game_system
        captured["campaign_name"] = campaign_name
        return "A quiet session summary."

    monkeypatch.setattr(summary_writer, "summarise", _summarise)

    def _build(campaign: Campaign | None):
        async def _get_live_campaign(*a, **k):
            return campaign

        monkeypatch.setattr(
            campaign_service, "get_campaign_even_in_trash", _get_live_campaign
        )

        session_id = uuid.uuid4()
        row = types.SimpleNamespace(
            id=session_id,
            campaign_id=campaign.id if campaign is not None else uuid.uuid4(),
            transcript_updated_at=None,
            audio_processed_at=None,
            canonical_names=[],
            audio_processing_status=AudioProcessingStatus.processing,
            audio_processing_started_at=None,
            audio_processing_error=None,
            title=None,
            confirmed_time=None,
        )

        class _Db:
            async def get(self, model, pk):
                return row

            async def scalar(self, *a, **k):
                return None

            async def execute(self, *a, **k):
                return None

            def add(self, obj):
                pass

            async def refresh(self, *a, **k):
                pass

            async def commit(self):
                pass

        @asynccontextmanager
        async def _session():
            yield _Db()

        monkeypatch.setattr("app.database.task_session", _session)
        return captured, str(session_id)

    return _build


def test_free_form_campaign_game_system_reaches_summarise(seam):
    """A free-form (unlinked) campaign's raw ``game_system`` string arrives at
    ``summarise`` unchanged — ``resolve_system_prompt_context``'s
    byte-identical branch, run for real."""
    from app.tasks.recording_tasks import process_audio

    campaign = Campaign(
        id=uuid.uuid4(),
        name="Homebrew Table",
        game_system="Homebrew Steampunk System",
        game_system_id=None,
    )
    captured, session_id = seam(campaign)

    process_audio.run(session_id, "/audio/session", "", "", 600)

    assert captured["game_system"] == "Homebrew Steampunk System"


def test_linked_registry_campaign_prompt_hint_reaches_summarise(seam):
    """A campaign linked to a registry system gets that system's rich
    ``prompt_hint``, not the raw free-text column — the resolver's other
    branch, also run for real, with ``game_system_ref`` set directly so its
    loaded-relationship check passes without a database."""
    from app.tasks.recording_tasks import process_audio

    dnd5e = game_system_service.BUILTIN_SYSTEMS["dnd5e"]
    campaign = Campaign(
        id=uuid.uuid4(),
        name="Waterdeep Table",
        game_system="D&D 5e",
        game_system_id=dnd5e["id"],
    )
    campaign.game_system_ref = GameSystem(**dnd5e)
    captured, session_id = seam(campaign)

    process_audio.run(session_id, "/audio/session", "", "", 600)

    assert captured["game_system"] == dnd5e["prompt_hint"]
    assert captured["game_system"] != campaign.game_system
