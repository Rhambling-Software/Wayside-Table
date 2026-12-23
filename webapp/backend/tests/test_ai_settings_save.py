"""Saving the AI and email settings (#1622, #1623, #1679).

One save is one change: it is checked in full, then written in full. A value
that is sent blank is cleared, one that is not sent is kept, and a stored
secret stays with the address it was entered for.
"""

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.services import audio_service, settings_service
from app.services.url_policy_service import same_service_address

BOT = "/api/admin/settings/bot"
MAIL = "/api/admin/settings/notifications"
ASR = "https://asr.example/v1"
LLM = "https://llm.example/v1"


async def _save(client, expect=200, **body):
    response = await client.put(BOT, json=body)
    assert response.status_code == expect, response.text
    return response.json()


# ── All or nothing ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "bad",
    [
        {"llm_endpoint_url": "http://localhost:1/v1"},
        {"llm_provider": "nonesuch"},
        {"vad_noise_floor_db": 0},
        {"vad_min_silence_ms": 0},
        {"summarisation_mode": "nonesuch"},
        {"lore_pipeline_mode": "nonesuch"},
    ],
)
async def test_a_refused_save_changes_nothing(admin_client, bad):
    before = await _save(
        admin_client, bot_url="https://bot.example", whisper_endpoint_url=ASR
    )

    refusal = await _save(
        admin_client,
        400,
        bot_url="https://bot-two.example",
        whisper_endpoint_url="https://asr-two.example/v1",
        vad_trim_enabled=False,
        **bad,
    )

    assert isinstance(refusal["detail"], str)
    assert (await admin_client.get(BOT)).json() == before


async def test_the_two_modes_are_saved_with_everything_else(admin_client, db):
    data = await _save(
        admin_client,
        llm_endpoint_url=LLM,
        summarisation_mode="prose",
        lore_pipeline_mode="single_pass",
    )

    assert data["summarisation_mode"] == "prose"
    assert data["lore_pipeline_mode"] == "single_pass"
    assert await settings_service.get_summarisation_mode(db) == "prose"
    assert await settings_service.get_lore_pipeline_mode(db) == "single_pass"


async def test_a_mode_is_only_logged_as_changed_when_it_changed(admin_client, db):
    for _ in range(2):
        await _save(
            admin_client, summarisation_mode="prose", lore_pipeline_mode="multi_pass"
        )

    events = (await db.execute(select(AuditLog.event))).scalars().all()
    assert events.count("admin.settings.summarisation.updated") == 1
    # multi_pass is what an instance that never chose already uses.
    assert events.count("admin.settings.lore_pipeline.updated") == 0


# ── Blank clears, absent keeps ────────────────────────────────────────────────


async def test_an_address_and_a_model_can_be_cleared(admin_client, db):
    await _save(
        admin_client,
        whisper_endpoint_url=ASR,
        asr_model="whisper-1",
        llm_endpoint_url=LLM,
        llm_model="big",
    )

    data = await _save(
        admin_client,
        whisper_endpoint_url="",
        asr_model="",
        llm_endpoint_url="",
        llm_model="",
    )

    assert data["whisper_endpoint_url"] == "" and data["asr_model"] == ""
    assert data["llm_endpoint_url"] == "" and data["llm_model"] == ""
    assert not data["whisper_configured"] and not data["llm_configured"]
    assert await settings_service.get_llm_config(db) is None


async def test_a_field_that_is_not_sent_is_kept(admin_client):
    before = await _save(
        admin_client,
        bot_url="https://bot.example",
        whisper_endpoint_url=ASR,
        whisper_api_key="asr-key",
        asr_model="whisper-1",
        llm_endpoint_url=LLM,
        llm_api_key="llm-key",
        llm_model="big",
        llm_context_tokens=9000,
        summarisation_mode="prose",
        vad_min_silence_ms=1500,
    )

    assert await _save(admin_client) == before
    assert before["whisper_api_key_set"] and before["llm_api_key_set"]


async def test_a_blank_bot_address_is_still_kept(admin_client):
    await _save(admin_client, bot_url="https://bot.example")

    assert (await _save(admin_client, bot_url=""))["bot_url"] == "https://bot.example"


# ── A stored key ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("side", "url_field", "key_field", "clear", "key_set", "setting"),
    [
        (
            LLM,
            "llm_endpoint_url",
            "llm_api_key",
            "clear_llm_key",
            "llm_api_key_set",
            settings_service.KEY_LLM,
        ),
        (
            ASR,
            "whisper_endpoint_url",
            "whisper_api_key",
            "clear_whisper_key",
            "whisper_api_key_set",
            settings_service.KEY_WHISPER,
        ),
    ],
)
async def test_a_stored_key_stays_with_its_address(
    admin_client, db, side, url_field, key_field, clear, key_set, setting
):
    async def stored():
        return (await settings_service.get_setting(db, setting))["api_key"]

    data = await _save(admin_client, **{url_field: side, key_field: "first"})
    assert data[key_set] is True

    # Another path on the same service is the same service.
    data = await _save(admin_client, **{url_field: side + "/other", key_field: ""})
    assert data[key_set] is True and await stored() == "first"

    # Another service is not.
    data = await _save(
        admin_client, **{url_field: "https://elsewhere.example/v1", key_field: ""}
    )
    assert data[key_set] is False and await stored() == ""

    # Unless its key comes with it.
    await _save(admin_client, **{url_field: side, key_field: "second"})
    assert await stored() == "second"

    data = await _save(admin_client, **{clear: True})
    assert data[key_set] is False and await stored() == ""
    assert data[url_field] == side


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("https://a.example/v1", "https://a.example/v2", True),
        ("https://a.example", "https://A.example:443/", True),
        ("http://a.example", "http://a.example:80", True),
        ("https://a.example", "http://a.example", False),
        ("https://a.example", "https://a.example:8443", False),
        ("https://a.example", "https://b.example", False),
        ("https://a.example", "https://a.example.evil.example", False),
        ("https://a.example", "", False),
        ("", "", True),
        (None, "", True),
        ("not a url", "https://a.example", False),
        ("http://[broken", "https://a.example", False),
        ("http://a.example:notaport", "http://a.example", False),
    ],
)
def test_same_service_address(one, other, same):
    assert same_service_address(one, other) is same
    assert same_service_address(other, one) is same


async def test_a_campaigns_stored_key_stays_with_its_address(gm_client, db, campaign):
    await settings_service.set_setting(
        db, settings_service.KEY_ALLOW_CAMPAIGN_AI_OVERRIDES, {"enabled": True}
    )
    url = f"/api/campaigns/{campaign.id}/ai-settings"
    both = {"llm_endpoint_url": LLM, "asr_endpoint_url": ASR, "llm_model": "m"}
    first = await gm_client.put(
        url, json={**both, "llm_api_key": "llm-key", "asr_api_key": "asr-key"}
    )
    assert first.status_code == 200, first.text

    # Only the summarizer moves, so only the summarizer's key goes.
    moved = await gm_client.put(
        url, json={**both, "llm_endpoint_url": "https://elsewhere.example/v1"}
    )
    assert moved.status_code == 200, moved.text

    llm = await settings_service.get_llm_config(db, campaign_id=campaign.id)
    asr = await settings_service.get_whisper_config(db, campaign_id=campaign.id)
    assert llm.endpoint_url == "https://elsewhere.example/v1" and not llm.api_key
    assert asr.api_key == "asr-key"


async def test_the_mail_password_stays_with_its_server(admin_client, db):
    async def save(**smtp):
        response = await admin_client.put(
            MAIL,
            json={
                "smtp": {
                    "port": 587,
                    "username": "u",
                    "from_address": "a@b.example",
                    "use_tls": True,
                    **smtp,
                }
            },
        )
        assert response.status_code == 200, response.text
        stored = await settings_service.get_setting(db, settings_service.KEY_SMTP)
        return response.json()["smtp"]["password_set"], stored["password"]

    assert await save(host="smtp.a.example", password="pw") == (True, "pw")
    # The same server, typed differently or on another port.
    assert await save(host=" SMTP.a.example ", port=465) == (True, "pw")
    assert (await admin_client.get(MAIL)).json()["smtp"]["password_set"] is True
    assert await save(host="smtp.b.example") == (False, "")
    assert (await admin_client.get(MAIL)).json()["smtp"]["password_set"] is False


# ── Trimming that would drop the whole recording ──────────────────────────────


@pytest.mark.parametrize("floor", [-61, -9, 0, 40])
async def test_a_noise_floor_that_would_cut_speech_is_refused(admin_client, floor):
    refusal = await _save(admin_client, 400, vad_noise_floor_db=floor)

    assert "-60" in refusal["detail"] and "-10" in refusal["detail"]


@pytest.mark.parametrize("silence", [0, 99, 60001])
async def test_a_silence_length_out_of_range_is_refused(admin_client, silence):
    refusal = await _save(admin_client, 400, vad_min_silence_ms=silence)

    assert "100" in refusal["detail"] and "60000" in refusal["detail"]


async def test_a_stored_value_out_of_range_reads_as_the_default(admin_client, db):
    """An emptied box used to be saved as 0, which cuts everything."""
    await settings_service.set_setting(
        db,
        settings_service.KEY_VAD,
        {"enabled": True, "min_silence_ms": 0, "noise_floor_db": 0},
    )

    config = await settings_service.get_vad_config(db)
    assert (config.min_silence_ms, config.noise_floor_db) == (2000, -45)

    # The page shows what is in effect, and saving something else repairs it.
    data = (await admin_client.get(BOT)).json()
    assert (data["vad_min_silence_ms"], data["vad_noise_floor_db"]) == (2000, -45)
    await _save(admin_client, vad_trim_enabled=False)
    stored = await settings_service.get_setting(db, settings_service.KEY_VAD)
    assert stored == {"enabled": False, "min_silence_ms": 2000, "noise_floor_db": -45}


async def test_a_track_that_keeps_nothing_is_warned_about(monkeypatch, caplog):
    monkeypatch.setattr(audio_service, "_wav_duration_seconds", lambda _path: 3600.0)
    monkeypatch.setattr(
        audio_service,
        "_run_silencedetect",
        lambda *_args: (
            "silence_start: 0\nsilence_end: 3600 | silence_duration: 3600\n"
        ),
    )
    track = SimpleNamespace(path=Path("1.wav"), label="Vex")

    with caplog.at_level(logging.WARNING):
        segments, total, kept = await audio_service.transcribe_track_vad(
            track, ASR, "", noise_floor_db=-10, min_silence_ms=2000
        )

    assert (segments, total, kept) == ([], 3600.0, 0.0)
    assert "check the noise floor" in caplog.text
