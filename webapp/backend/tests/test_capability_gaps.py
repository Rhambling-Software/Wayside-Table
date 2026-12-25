"""Provider capability gaps are explained rather than suffered (#358).

Everything here exists because a declaration that nothing reads is the same as
no declaration. ``AsrCapabilities`` and ``LlmCapabilities`` have named word
timestamps, schema enforcement and the context window since #350/#351; the
person who picked the model was never told what any of it cost them.

Most of these tests construct capability objects directly rather than going
through the registry. That is deliberate: several of the gaps describe
properties no bundled provider declares today (``ADVISORY`` schema enforcement,
``reports_prompt_tokens=False``), and those are exactly the shapes a future
managed adapter will have. Testing only what ships would leave the interesting
branches unexercised until the day someone depends on them.
"""

import dataclasses
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.session_beat import SummarisationRun
from app.providers.asr import AsrCapabilities, LocalWhisperProvider, VocabularyStyle
from app.providers.llm import (
    AnthropicProvider,
    LlamaCppProvider,
    LLMConfig,
    LlmCapabilities,
    SchemaEnforcement,
)
from app.services import audio_service, settings_service
from app.services.audio_service import SummarisationRecord
from app.services.capability_service import (
    GAP_FRONT_TRUNCATES,
    GAP_NO_PROMPT_TOKEN_REPORTING,
    GAP_NO_VOCABULARY,
    GAP_NO_WORD_TIMESTAMPS,
    GAP_PROVIDER_GUESSED,
    GAP_SCHEMA_NOT_ENFORCED,
    GAP_WINDOW_NEEDS_CHUNKING,
    REPRESENTATIVE_TRANSCRIPT_TOKENS,
    derive_capability_gaps,
    summarisation_chunks,
)
from app.tasks.recording_tasks import _persist_summarisation_run

# A window large enough that a representative session fits in one prompt, so a
# test about some other gap does not also trip the chunking one.
_ROOMY_WINDOW = 1_000_000

# A capability set with nothing wrong with it, to vary one field at a time.
_CLEAN_LLM = LlmCapabilities(
    name="testprovider",
    context_tokens=_ROOMY_WINDOW,
    schema_enforcement=SchemaEnforcement.ENFORCED,
    front_truncates=False,
    reports_prompt_tokens=True,
)

_CLEAN_ASR = AsrCapabilities(
    name="testasr",
    word_timestamps=True,
    vocabulary=VocabularyStyle.KEYTERMS,
)

# Pinned provider, so the guessed-provider gap is off unless a test asks for it.
_PINNED = LLMConfig(
    endpoint_url="https://llm.example.test/v1",
    api_key="k",
    model="testmodel",
    context_tokens=_ROOMY_WINDOW,
    provider="llamacpp",
)


def _codes(gaps) -> set[str]:
    return {gap.code for gap in gaps}


def _find(gaps, code):
    return next(gap for gap in gaps if gap.code == code)


async def _completed_session(db: AsyncSession):
    """A session to hang a summarisation run on."""
    import uuid

    from app.models.campaign import Campaign
    from app.models.session import SchedulingMode, Session, SessionStatus
    from app.models.user import User

    suffix = uuid.uuid4()
    gm = User(
        oidc_sub=f"gaps-gm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="GM",
        email=f"gaps-{suffix}@test.example",
    )
    db.add(gm)
    await db.flush()
    campaign = Campaign(name=f"Gaps Campaign {suffix}", owner_id=gm.id)
    db.add(campaign)
    await db.flush()
    session = Session(
        campaign_id=campaign.id,
        title="Recorded",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm.id,
    )
    db.add(session)
    await db.flush()
    return session


# ── One gap at a time ────────────────────────────────────────────────────────


def test_a_fully_capable_configuration_reports_no_gaps():
    """The control. Without this, every other test could pass on a function that
    returns every gap unconditionally."""
    gaps = derive_capability_gaps(asr=_CLEAN_ASR, llm=_CLEAN_LLM, llm_config=_PINNED)
    assert gaps == []


@pytest.mark.parametrize(
    "enforcement", [SchemaEnforcement.ADVISORY, SchemaEnforcement.NONE]
)
def test_unenforced_schema_is_the_highest_severity_gap(enforcement):
    """The gap the issue calls the highest-risk one.

    ADVISORY and NONE fail differently — one accepts the request and ignores it,
    the other has no mechanism — but the consequence for a GM is identical, so
    both must produce the gap and both must be ``high``.
    """
    caps = dataclasses.replace(_CLEAN_LLM, schema_enforcement=enforcement)
    gap = _find(
        derive_capability_gaps(llm=caps, llm_config=_PINNED), GAP_SCHEMA_NOT_ENFORCED
    )
    assert gap.severity == "high"
    # The text is about what the GM sees, not about response_format.
    assert "response_format" not in gap.consequence


def test_an_enforcing_provider_has_no_schema_gap():
    assert GAP_SCHEMA_NOT_ENFORCED not in _codes(
        derive_capability_gaps(llm=_CLEAN_LLM, llm_config=_PINNED)
    )


def test_segment_only_transcription_is_reported_as_estimated_timings():
    caps = dataclasses.replace(_CLEAN_ASR, word_timestamps=False)
    gap = _find(derive_capability_gaps(asr=caps), GAP_NO_WORD_TIMESTAMPS)
    assert gap.severity == "medium"


def test_word_level_transcription_has_no_timing_gap():
    assert GAP_NO_WORD_TIMESTAMPS not in _codes(derive_capability_gaps(asr=_CLEAN_ASR))


def test_a_small_window_reports_how_many_passes_a_session_takes():
    """The number, not the mechanism.

    'Your context window is small' is not actionable; 'a typical session is
    summarised in 3 passes' is. The count comes from the summariser's own
    splitter, so this also fails if that arithmetic changes underneath it
    without anyone noticing.
    """
    caps = dataclasses.replace(_CLEAN_LLM, context_tokens=32_768)
    gap = _find(
        derive_capability_gaps(llm=caps, llm_config=_PINNED), GAP_WINDOW_NEEDS_CHUNKING
    )
    assert gap.severity == "medium"
    assert str(summarisation_chunks(32_768)) in gap.title
    assert summarisation_chunks(32_768) > 1


def test_a_window_that_holds_a_whole_session_has_no_chunking_gap():
    assert GAP_WINDOW_NEEDS_CHUNKING not in _codes(
        derive_capability_gaps(llm=_CLEAN_LLM, llm_config=_PINNED)
    )


def test_chunk_count_falls_as_the_window_grows():
    """Monotonic, and one at the top end.

    A representative session is ~60k tokens, so a frontier window holds it whole
    while a 32k self-hosted one cannot — which is the entire point of the gap.
    """
    assert summarisation_chunks(8_192) > summarisation_chunks(32_768) > 1
    assert summarisation_chunks(1_000_000) == 1
    assert REPRESENTATIVE_TRANSCRIPT_TOKENS > 0


def test_a_provider_that_hides_prompt_tokens_cannot_be_checked_for_overflow():
    caps = dataclasses.replace(_CLEAN_LLM, reports_prompt_tokens=False)
    gap = _find(
        derive_capability_gaps(llm=caps, llm_config=_PINNED),
        GAP_NO_PROMPT_TOKEN_REPORTING,
    )
    assert gap.severity == "medium"


def test_front_truncation_is_low_while_it_can_still_be_detected():
    caps = dataclasses.replace(
        _CLEAN_LLM, front_truncates=True, reports_prompt_tokens=True
    )
    gap = _find(
        derive_capability_gaps(llm=caps, llm_config=_PINNED), GAP_FRONT_TRUNCATES
    )
    assert gap.severity == "low"


def test_front_truncation_with_no_token_reporting_is_worse_than_either_alone():
    """The combination is the dangerous one.

    Silent front-truncation is survivable while the endpoint at least says how
    much it read — the existing warning fires and the operator lowers the
    window. With neither, a session is summarised from its tail and nothing
    anywhere can notice.
    """
    caps = dataclasses.replace(
        _CLEAN_LLM, front_truncates=True, reports_prompt_tokens=False
    )
    gap = _find(
        derive_capability_gaps(llm=caps, llm_config=_PINNED), GAP_FRONT_TRUNCATES
    )
    assert gap.severity == "medium"


def test_an_unpinned_provider_is_reported_as_guessed():
    guessed = dataclasses.replace(_PINNED, provider="")
    gap = _find(
        derive_capability_gaps(llm=_CLEAN_LLM, llm_config=guessed), GAP_PROVIDER_GUESSED
    )
    assert gap.severity == "low"
    # Names what it guessed, so the operator can tell whether it guessed right.
    assert _CLEAN_LLM.name in gap.consequence


def test_a_pinned_provider_is_not_reported_as_guessed():
    assert GAP_PROVIDER_GUESSED not in _codes(
        derive_capability_gaps(llm=_CLEAN_LLM, llm_config=_PINNED)
    )


def test_a_transcriber_without_vocabulary_bias_is_reported():
    """Medium, not low, since v4.2.1 (#506).

    Pinned because the severity is what orders the panel, and this one is
    ordered by a measurement rather than by taste: #355's A/B put the
    vocabulary list at +9 to +24 points of proper-noun recall on identical
    audio with no WER cost — the largest single effect measured in v4.2.0 —
    which is not something to rank below "the provider was guessed from the
    URL". Lower it only with a measurement that says the effect shrank.
    """
    caps = dataclasses.replace(_CLEAN_ASR, vocabulary=VocabularyStyle.NONE)
    gap = _find(derive_capability_gaps(asr=caps), GAP_NO_VOCABULARY)
    assert gap.severity == "medium"
    # The consequence has to say what is lost, not what the field is called.
    assert "recall" in gap.consequence


def test_an_absent_side_contributes_nothing():
    """Unconfigured is a different question from limited.

    Putting "you have no LLM" in the same list as "your LLM rounds quote
    timings" would make the list unreadable, and the caller is the one that
    knows which it is.
    """
    assert derive_capability_gaps() == []
    assert _codes(derive_capability_gaps(asr=_CLEAN_ASR)) == set()


def test_gaps_come_back_worst_first():
    caps = dataclasses.replace(
        _CLEAN_LLM,
        schema_enforcement=SchemaEnforcement.NONE,
        context_tokens=32_768,
        front_truncates=True,
    )
    gaps = derive_capability_gaps(
        asr=dataclasses.replace(_CLEAN_ASR, word_timestamps=False),
        llm=caps,
        llm_config=dataclasses.replace(_PINNED, provider=""),
    )
    severities = [gap.severity for gap in gaps]
    assert severities == sorted(severities, key=["high", "medium", "low"].index)
    assert gaps[0].code == GAP_SCHEMA_NOT_ENFORCED


def test_the_bundled_providers_report_their_known_gaps():
    """A guard on the shipped defaults, not on the derivation.

    The bundled Whisper server is segment-only and a default llama.cpp window
    cannot hold a long session — both true today, both things #352 and a bigger
    server would change. If either flips, this test should be updated rather
    than the gap quietly disappearing.
    """
    gaps = _codes(
        derive_capability_gaps(
            asr=LocalWhisperProvider("https://whisper.example.test").capabilities,
            llm=LlamaCppProvider(model="qwen3.5").capabilities,
            llm_config=_PINNED,
        )
    )
    assert GAP_NO_WORD_TIMESTAMPS in gaps
    assert GAP_WINDOW_NEEDS_CHUNKING in gaps
    # llama.cpp does enforce a schema via the nested spelling (#281).
    assert GAP_SCHEMA_NOT_ENFORCED not in gaps


def test_a_frontier_hosted_provider_reports_nothing():
    assert (
        derive_capability_gaps(
            llm=AnthropicProvider(
                model="claude-opus-5", context_tokens=1_000_000
            ).capabilities,
            llm_config=dataclasses.replace(_PINNED, provider="anthropic"),
        )
        == []
    )


# ── The admin endpoint ───────────────────────────────────────────────────────


async def test_capabilities_endpoint_describes_a_configured_pair(
    admin_client: AsyncClient, db: AsyncSession
):
    await settings_service.set_setting(
        db,
        settings_service.KEY_WHISPER,
        {"endpoint_url": "https://whisper.example.test", "api_key": ""},
    )
    await settings_service.set_setting(
        db,
        settings_service.KEY_LLM,
        {
            "endpoint_url": "https://llm.example.test/v1",
            "model": "qwen3.5",
            "context_tokens": 32_768,
            "provider": "llamacpp",
        },
    )

    resp = await admin_client.get("/api/admin/ai/capabilities")
    assert resp.status_code == 200
    body = resp.json()
    # Check the shape before asserting on anything inside it.
    assert set(body) == {"asr", "llm", "gaps"}

    assert body["asr"]["configured"] is True
    assert body["asr"]["provider"] == "local_whisper"
    assert body["asr"]["word_timestamps"] is False

    assert body["llm"]["configured"] is True
    assert body["llm"]["provider"] == "llamacpp"
    assert body["llm"]["provider_pinned"] is True
    assert body["llm"]["schema_enforcement"] == "enforced"
    assert body["llm"]["context_tokens"] == 32_768

    codes = {gap["code"] for gap in body["gaps"]}
    assert GAP_NO_WORD_TIMESTAMPS in codes
    assert GAP_WINDOW_NEEDS_CHUNKING in codes
    assert all(
        {"code", "severity", "title", "consequence"} <= set(g) for g in body["gaps"]
    )


async def test_capabilities_endpoint_says_unconfigured_rather_than_erroring(
    admin_client: AsyncClient, db: AsyncSession
):
    """Configuration status is data on this endpoint (#287's fourth case).

    Someone opens this page precisely when something is wrong. Answering a
    missing endpoint with a 500 would hide the one fact they came for.
    """
    await settings_service.set_setting(
        db,
        settings_service.KEY_LLM,
        {
            "endpoint_url": "https://llm.example.test/v1",
            "model": "qwen3.5",
            "provider": "llamacpp",
        },
    )

    resp = await admin_client.get("/api/admin/ai/capabilities")
    assert resp.status_code == 200
    body = resp.json()
    assert body["asr"]["configured"] is False
    assert body["asr"]["detail"]
    assert body["asr"]["gaps"] == []
    assert body["llm"]["configured"] is True
    # Nothing from the missing side leaks into the merged list.
    assert all(gap["code"].startswith("llm_") for gap in body["gaps"])


async def test_capabilities_endpoint_is_admin_only(gm_client: AsyncClient):
    resp = await gm_client.get("/api/admin/ai/capabilities")
    assert resp.status_code == 403


# ── The test buttons report capability, not just reachability ────────────────


async def test_the_llm_test_button_reports_the_resolved_provider_and_gaps(
    admin_client: AsyncClient, db: AsyncSession
):
    await settings_service.set_setting(
        db,
        settings_service.KEY_LLM,
        {
            "endpoint_url": "https://llm.example.test/v1",
            "model": "qwen3.5",
            "context_tokens": 32_768,
        },
    )

    with patch(
        "app.services.audio_service.test_llm", new_callable=AsyncMock
    ) as mock_test:
        mock_test.return_value = "pong"
        resp = await admin_client.post("/api/admin/settings/llm/test")

    assert resp.status_code == 200
    body = resp.json()
    # Existing fields still present — this was an additive change.
    assert body["ok"] is True
    assert body["response"] == "pong"
    assert "elapsed_ms" in body
    assert body["provider"] == "llamacpp"
    assert body["provider_pinned"] is False
    codes = {gap["code"] for gap in body["gaps"]}
    assert GAP_PROVIDER_GUESSED in codes
    assert GAP_WINDOW_NEEDS_CHUNKING in codes


async def test_the_whisper_test_button_reports_gaps_even_when_it_fails(
    admin_client: AsyncClient, db: AsyncSession
):
    """The failure path carries them too, deliberately.

    A wrongly-guessed provider is a plausible cause of the failure being
    reported, so dropping the gap list on the error path would hide the likeliest
    explanation at the exact moment it is wanted.
    """
    import httpx

    await settings_service.set_setting(
        db,
        settings_service.KEY_WHISPER,
        {"endpoint_url": "https://whisper.example.test", "api_key": ""},
    )

    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.post = AsyncMock(side_effect=httpx.ConnectError("refused"))

    with patch("httpx.AsyncClient", return_value=client):
        resp = await admin_client.post("/api/admin/settings/whisper/test")

    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]
    assert body["provider"] == "local_whisper"
    # Both, because an endpoint that will not answer cannot be confirmed to be
    # the #352 server: the pessimistic declaration is no word timings and no
    # vocabulary, and reporting the optimistic one beside "could not reach
    # Whisper" would be a claim about a server nobody has spoken to.
    assert {gap["code"] for gap in body["gaps"]} == {
        GAP_NO_WORD_TIMESTAMPS,
        GAP_NO_VOCABULARY,
    }


# ── Tests on what is typed (A10, D147) ────────────────────────────────────────


async def test_the_llm_test_button_probes_a_typed_endpoint_not_the_stored_one(
    admin_client: AsyncClient, db: AsyncSession
):
    """A body tests exactly what is typed in the form, saved or not."""
    await settings_service.set_setting(
        db,
        settings_service.KEY_LLM,
        {"endpoint_url": "https://old.example.test/v1", "model": "old-model"},
    )

    with patch(
        "app.services.audio_service.test_llm", new_callable=AsyncMock
    ) as mock_test:
        mock_test.return_value = "pong"
        resp = await admin_client.post(
            "/api/admin/settings/llm/test",
            json={
                "endpoint_url": "https://typed.example.test/v1",
                "model": "typed-model",
                "api_key": "typed-key",
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    called_config = mock_test.call_args[0][0]
    assert called_config.endpoint_url == "https://typed.example.test/v1"
    assert called_config.model == "typed-model"
    assert called_config.api_key == "typed-key"


async def test_the_llm_test_reuses_the_stored_key_only_for_the_stored_address(
    admin_client: AsyncClient, db: AsyncSession
):
    await settings_service.set_setting(
        db,
        settings_service.KEY_LLM,
        {"endpoint_url": "https://old.example.test/v1", "api_key": "stored-key"},
    )

    # The same address, key left blank: the stored key is reused.
    with patch(
        "app.services.audio_service.test_llm", new_callable=AsyncMock
    ) as mock_test:
        mock_test.return_value = "pong"
        resp = await admin_client.post(
            "/api/admin/settings/llm/test",
            json={"endpoint_url": "https://old.example.test/v1"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert "detail" not in body
    assert mock_test.call_args[0][0].api_key == "stored-key"


async def test_the_llm_test_probes_keyless_when_a_different_address_withholds_the_stored_key(
    admin_client: AsyncClient, db: AsyncSession
):
    """A different typed address never borrows the stored key — self-hosted
    Ollama and llama.cpp are usually keyless, so the probe still has to run,
    with none, rather than refusing outright. The note is informational and
    rides alongside whatever the probe actually reports.

    Patches the *constructor* (``httpx.AsyncClient`` itself), not
    ``AsyncClient.post`` — the latter is a class attribute, so patching it
    would also replace the method on ``admin_client``, the test's own HTTP
    client, and every request this test makes would be answered by the fake
    instead of the app.
    """
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]
    }
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.post = AsyncMock(return_value=mock_response)

    await settings_service.set_setting(
        db,
        settings_service.KEY_LLM,
        {
            "endpoint_url": "https://old.example.test/v1",
            "api_key": "stored-key-must-not-leak",
            "provider": "llamacpp",
            "model": "qwen3.5",
        },
    )

    with patch("httpx.AsyncClient", return_value=client):
        resp = await admin_client.post(
            "/api/admin/settings/llm/test",
            json={"endpoint_url": "https://new.example.test"},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["response"] == "OK"
    assert body["detail"] == "No key was sent — type it to test this address."
    # llama.cpp only sends Authorization when api_key is truthy — the stored
    # key never reached the request at all.
    call_args, call_kwargs = client.post.call_args
    assert "Authorization" not in (call_kwargs.get("headers") or {})
    assert call_args[0] == "https://new.example.test/v1/chat/completions"


async def test_the_llm_test_probes_keyless_with_no_stored_key_and_carries_no_note(
    admin_client: AsyncClient, db: AsyncSession
):
    """A fresh, never-configured address has nothing to withhold — this is
    the ordinary state of a keyless self-hosted server, not a warning."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]
    }
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.post = AsyncMock(return_value=mock_response)

    with patch("httpx.AsyncClient", return_value=client):
        resp = await admin_client.post(
            "/api/admin/settings/llm/test",
            json={
                "endpoint_url": "https://new.example.test",
                "provider": "llamacpp",
                "model": "qwen3.5",
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert "detail" not in body


async def test_an_absent_body_still_tests_the_stored_llm_config(
    admin_client: AsyncClient, db: AsyncSession
):
    await settings_service.set_setting(
        db,
        settings_service.KEY_LLM,
        {"endpoint_url": "https://stored.example.test/v1", "model": "stored-model"},
    )
    with patch(
        "app.services.audio_service.test_llm", new_callable=AsyncMock
    ) as mock_test:
        mock_test.return_value = "pong"
        resp = await admin_client.post("/api/admin/settings/llm/test")
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    assert mock_test.call_args[0][0].endpoint_url == "https://stored.example.test/v1"


async def test_the_whisper_test_button_probes_a_typed_endpoint_too(
    admin_client: AsyncClient, db: AsyncSession
):
    await settings_service.set_setting(
        db,
        settings_service.KEY_WHISPER,
        {"endpoint_url": "https://old.example.test", "api_key": ""},
    )

    with patch(
        "app.services.ai_probe_service.probe_asr", new_callable=AsyncMock
    ) as mock_probe:
        mock_probe.return_value = {"ok": True}
        resp = await admin_client.post(
            "/api/admin/settings/whisper/test",
            json={"endpoint_url": "https://typed.example.test"},
        )

    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    called_config = mock_probe.call_args[0][0]
    assert called_config.endpoint_url == "https://typed.example.test"


async def test_the_whisper_test_reuses_the_stored_key_only_for_the_stored_address(
    admin_client: AsyncClient, db: AsyncSession
):
    await settings_service.set_setting(
        db,
        settings_service.KEY_WHISPER,
        {"endpoint_url": "https://old.example.test", "api_key": "stored-key"},
    )

    with patch(
        "app.services.ai_probe_service.probe_asr", new_callable=AsyncMock
    ) as mock_probe:
        mock_probe.return_value = {"ok": True}
        resp = await admin_client.post(
            "/api/admin/settings/whisper/test",
            json={"endpoint_url": "https://old.example.test"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert "detail" not in body
    assert mock_probe.call_args[0][0].api_key == "stored-key"


async def test_the_whisper_test_probes_keyless_when_a_different_address_withholds_the_stored_key(
    admin_client: AsyncClient, db: AsyncSession
):
    """A different typed address never borrows the stored key — a
    self-hosted transcriber is usually keyless, so the probe still has to
    run, with none. The note is informational and rides alongside whatever
    the probe reports (A10)."""
    await settings_service.set_setting(
        db,
        settings_service.KEY_WHISPER,
        {"endpoint_url": "https://old.example.test", "api_key": "stored-key"},
    )

    with patch(
        "app.services.ai_probe_service.probe_asr", new_callable=AsyncMock
    ) as mock_probe:
        mock_probe.return_value = {"ok": True}
        resp = await admin_client.post(
            "/api/admin/settings/whisper/test",
            json={"endpoint_url": "https://new.example.test"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["detail"] == "No key was sent — type it to test this address."
    mock_probe.assert_called_once()
    # The stored key never reached the config the probe was given.
    assert mock_probe.call_args[0][0].api_key == ""


async def test_the_whisper_test_probes_keyless_with_no_stored_key_and_carries_no_note(
    admin_client: AsyncClient, db: AsyncSession
):
    with patch(
        "app.services.ai_probe_service.probe_asr", new_callable=AsyncMock
    ) as mock_probe:
        mock_probe.return_value = {"ok": True}
        resp = await admin_client.post(
            "/api/admin/settings/whisper/test",
            json={"endpoint_url": "https://new.example.test"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert "detail" not in body
    mock_probe.assert_called_once()


async def test_the_ai_test_saving_url_policy_rejects_a_private_target(
    admin_client: AsyncClient,
):
    """The same URL policy PUT /api/admin/settings/bot enforces applies here."""
    resp = await admin_client.post(
        "/api/admin/settings/llm/test",
        json={"endpoint_url": "http://localhost:11434/v1"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert "error" in body


# ── Marking a run before anything is generated ───────────────────────────────


class _FakeProvider:
    """An LLM provider that enforces nothing. No bundled provider does, which is
    the point: this is the shape #358 has to be able to describe."""

    def __init__(self) -> None:
        self.capabilities = dataclasses.replace(
            _CLEAN_LLM, name="unenforcing", schema_enforcement=SchemaEnforcement.NONE
        )

    def apply_schema(self, body, schema):  # pragma: no cover — never called here
        pass

    def read_usage(self, payload):  # pragma: no cover — never called here
        raise AssertionError("no usage should be read in this test")


async def test_a_run_under_unenforced_schema_is_marked_before_any_output(monkeypatch):
    """The half of #351 that was left deliberately partial.

    ``schema_degraded`` was set only when the tolerant parser had to repair
    something — the symptom. A provider that *declares* it will not enforce a
    schema is knowable before the first token, and the runs where unenforced
    output came back plausible-but-wrong never tripped the repair path at all.

    The prose call here returns nothing, so the assertion below can only pass if
    the record was stamped from the declaration rather than from a response.
    """
    monkeypatch.setattr(
        audio_service, "llm_provider_for", lambda target: _FakeProvider()
    )

    async def _no_output(*args, **kwargs):
        return ""

    monkeypatch.setattr(audio_service, "_dispatch_prose", _no_output)

    record = SummarisationRecord()
    with pytest.raises(RuntimeError, match="empty summary"):
        await audio_service.summarise(
            "[00:00:01] Kira: we go left",
            "Campaign",
            None,
            _PINNED,
            record=record,
            use_beats=False,
        )

    assert record.schema_degraded is True
    codes = {gap["code"] for gap in record.capability_gaps}
    assert GAP_SCHEMA_NOT_ENFORCED in codes


async def test_a_capable_provider_does_not_mark_a_run_degraded(monkeypatch):
    async def _no_output(*args, **kwargs):
        return ""

    monkeypatch.setattr(audio_service, "_dispatch_prose", _no_output)

    record = SummarisationRecord()
    with pytest.raises(RuntimeError, match="empty summary"):
        await audio_service.summarise(
            "[00:00:01] Kira: we go left",
            "Campaign",
            None,
            _PINNED,
            record=record,
            use_beats=False,
        )

    assert record.schema_degraded is False
    assert GAP_SCHEMA_NOT_ENFORCED not in {g["code"] for g in record.capability_gaps}


async def test_a_run_stores_the_gaps_that_applied_when_it_was_written(db):
    """Stored, not re-derived.

    An operator who fixes their configuration next month must not retroactively
    make an old summary look like it was written under the fixed one.
    """
    session = await _completed_session(db)
    gaps = [
        {
            "code": GAP_SCHEMA_NOT_ENFORCED,
            "severity": "high",
            "title": "t",
            "consequence": "c",
        }
    ]

    await _persist_summarisation_run(
        db,
        session,
        record=SummarisationRecord(schema_degraded=True, capability_gaps=gaps),
        identities=[],
        model="qwen3.5",
    )

    run = (
        (
            await db.execute(
                select(SummarisationRun).where(
                    SummarisationRun.session_id == session.id
                )
            )
        )
        .scalars()
        .one()
    )
    assert run.schema_degraded is True
    assert run.capability_gaps == gaps


async def test_a_run_with_no_record_of_its_gaps_is_null_not_empty(db):
    """NULL and ``[]`` are different claims.

    Every run made before this column existed has NULL, which reads as "not
    recorded". An empty list says the configuration genuinely had no gaps, and
    nothing should assert that on a run nobody observed.
    """
    session = await _completed_session(db)

    await _persist_summarisation_run(
        db, session, record=SummarisationRecord(), identities=[], model=""
    )

    run = (
        (
            await db.execute(
                select(SummarisationRun).where(
                    SummarisationRun.session_id == session.id
                )
            )
        )
        .scalars()
        .one()
    )
    assert run.capability_gaps is None
