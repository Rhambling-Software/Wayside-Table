"""A campaign can pin the language its table speaks (#419).

Follow-up to #347, which stopped the language being guessed per 1-3 second clip
after WhisperX identified three seconds of English as Icelandic and cost a
session. Detection is now reliable enough to be the default, but it is still a
heuristic, and the failure it protects against is worse than the crash we saw:
had the misdetection landed on a language WhisperX *does* align, the clip would
have returned confident, silently wrong text.

A GM knows what their table speaks. These tests pin three things:

  * a configured language reaches transcription and suppresses detection
  * an unset language behaves exactly as before
  * a language the aligner does not support is refused at the boundary, not
    discovered mid-session — otherwise the setting is a loaded gun pointed at
    the exact bug #347 fixed
"""

import uuid

import pytest
from pydantic import ValidationError

from app.schemas.campaign import CampaignCreate, CampaignUpdate
from app.services import language_service


def _speaking(track):
    """One segment attributed to *track*.

    Not an empty list: a fake returning nothing for forty seconds of speech is
    modelling a dropped track, which #343 now correctly refuses. These tests are
    about language plumbing, so they need a track that behaves normally.
    """
    return [
        {
            "start": 1.0,
            "end": 2.0,
            "text": "hi",
            "speaker": track.label,
            "track_owner_id": track.owner_id,
        }
    ]


# ── The allow-list is a safety boundary, not a preference ────────────────────


def test_a_language_the_aligner_cannot_handle_is_refused():
    # 'is' (Icelandic) is precisely what WhisperX guessed and then died on.
    with pytest.raises(ValidationError) as excinfo:
        CampaignUpdate(transcription_language="is")

    assert "not a language the transcription service can align" in str(excinfo.value)


def test_the_refusal_names_what_is_allowed():
    # A validation error that does not tell you the valid options just moves
    # the guessing from the model to the GM.
    with pytest.raises(ValidationError) as excinfo:
        CampaignUpdate(transcription_language="klingon")

    message = str(excinfo.value)
    assert "detect automatically" in message.lower()
    assert "en" in message


def test_supported_languages_are_accepted():
    for code in ("en", "pt", "de", "ja"):
        assert (
            CampaignUpdate(transcription_language=code).transcription_language == code
        )


def test_empty_and_null_both_mean_detect():
    assert CampaignUpdate(transcription_language=None).transcription_language is None
    assert CampaignUpdate(transcription_language="   ").transcription_language is None


def test_casing_and_region_suffixes_are_normalised():
    """Rejecting "en-GB" would be pedantry rather than safety."""
    for given in ("EN", "en-GB", "en_US", " en "):
        assert (
            CampaignUpdate(transcription_language=given).transcription_language == "en"
        )


def test_create_validates_the_same_way_as_update():
    # The field exists on both schemas; a gap in either is a way in.
    with pytest.raises(ValidationError):
        CampaignCreate(name="Test", transcription_language="is")
    assert (
        CampaignCreate(name="Test", transcription_language="fr").transcription_language
        == "fr"
    )


def test_the_default_is_detect_not_english():
    """Load-bearing.

    Defaulting to English would silently mistranscribe every non-English group
    until somebody found this setting — a quiet failure in place of a loud one,
    which is the wrong direction and the opposite of what #347 was for.
    """
    assert CampaignCreate(name="Test").transcription_language is None
    assert language_service.DETECT is None


# ── The service helpers ──────────────────────────────────────────────────────


def test_none_is_supported_because_it_means_detect():
    assert language_service.is_supported(None) is True


def test_the_allow_list_covers_the_languages_a_group_might_use():
    for code in ("en", "es", "fr", "de", "pt", "nl", "ja", "zh", "ko", "pl"):
        assert code in language_service.ALIGNABLE_LANGUAGES


def test_icelandic_is_absent_because_the_aligner_has_no_model_for_it():
    assert "is" not in language_service.ALIGNABLE_LANGUAGES


def test_display_name_explains_the_unset_case():
    assert language_service.display_name(None) == "Detect automatically"
    assert language_service.display_name("pt") == "Portuguese"


# ── Reaching transcription ───────────────────────────────────────────────────


async def test_a_configured_language_suppresses_detection_entirely(monkeypatch):
    """The point of configuring it: no probe, no guess, no chance to be wrong."""
    from pathlib import Path
    from unittest.mock import patch

    from app.services import audio_service
    from app.services.recorded_tracks import Track

    monkeypatch.setattr(audio_service, "_wav_duration_seconds", lambda p: 120.0)
    monkeypatch.setattr(audio_service, "_run_silencedetect", lambda *a, **k: "")
    monkeypatch.setattr(audio_service, "parse_silencedetect", lambda *a, **k: [])
    monkeypatch.setattr(
        audio_service,
        "compute_speech_spans",
        lambda *a, **k: [(0.0, 40.0), (60.0, 61.0)],
    )
    monkeypatch.setattr(audio_service, "_cut_segment", lambda *a, **k: None)
    monkeypatch.setattr(audio_service, "_cut_segments_batch", lambda *a, **k: None)

    probes: list[str] = []
    pinned: list[str | None] = []

    async def fake(track, endpoint_url, api_key="", **kw):
        if kw.get("return_language"):
            probes.append(track.label)
            return _speaking(track), "en"
        pinned.append(kw.get("language"))
        return _speaking(track)

    with patch.object(audio_service, "transcribe_track", side_effect=fake):
        await audio_service.transcribe_with_optional_vad(
            [Track(path=Path("/tmp/x/1.wav"), label="Kira", owner_id="111")],
            "http://w",
            "",
            _VAD(),
            language="pt",
        )

    assert probes == []
    assert set(pinned) == {"pt"}


class _VAD:
    enabled = True
    min_silence_ms = 2000
    noise_floor_db = -45


async def test_an_unset_language_still_detects(monkeypatch):
    from pathlib import Path
    from unittest.mock import patch

    from app.services import audio_service
    from app.services.recorded_tracks import Track

    monkeypatch.setattr(audio_service, "_wav_duration_seconds", lambda p: 120.0)
    monkeypatch.setattr(audio_service, "_run_silencedetect", lambda *a, **k: "")
    monkeypatch.setattr(audio_service, "parse_silencedetect", lambda *a, **k: [])
    monkeypatch.setattr(
        audio_service,
        "compute_speech_spans",
        lambda *a, **k: [(0.0, 40.0), (60.0, 61.0)],
    )
    monkeypatch.setattr(audio_service, "_cut_segment", lambda *a, **k: None)
    monkeypatch.setattr(audio_service, "_cut_segments_batch", lambda *a, **k: None)

    probes: list[str] = []

    async def fake(track, endpoint_url, api_key="", **kw):
        if kw.get("return_language"):
            probes.append(track.label)
            return _speaking(track), "en"
        return _speaking(track)

    with patch.object(audio_service, "transcribe_track", side_effect=fake):
        await audio_service.transcribe_with_optional_vad(
            [Track(path=Path("/tmp/x/1.wav"), label="Kira", owner_id="111")],
            "http://w",
            "",
            _VAD(),
        )

    assert probes == ["Kira"]


# ── The endpoint the UI reads ────────────────────────────────────────────────


async def test_the_language_endpoint_offers_detect_first(gm_client):
    resp = await gm_client.get("/api/campaigns/transcription-languages")
    assert resp.status_code == 200
    body = resp.json()

    assert body["detect"]["value"] is None
    assert "Detect automatically" == body["detect"]["label"]
    codes = {entry["code"] for entry in body["languages"]}
    assert "en" in codes
    # The UI must never be able to offer what the backend would reject.
    assert "is" not in codes
    assert codes == set(language_service.ALIGNABLE_LANGUAGES)


async def test_campaign_response_exposes_the_setting(db, campaign, gm_user):
    from app.services import campaign_service

    campaign.transcription_language = "pt"
    await db.flush()
    await db.refresh(campaign)

    # Through the builder every route uses. A bare `model_validate` passed here
    # while `to_campaign_response` never copied the field, so the edit form
    # always read "detect automatically" back (fixed alongside #644, which made
    # the builder the only way to produce a response: `owner` is not a column).
    loaded = await campaign_service.get_campaign(db, campaign.id)
    payload = await campaign_service.to_campaign_response(db, loaded)
    assert payload.transcription_language == "pt"
    assert isinstance(campaign.id, uuid.UUID)
