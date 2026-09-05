"""The admin hardware preflight (#353, #354).

A self-hoster had no way to learn what hardware they needed or what quality to
expect except by recording a three-hour session and being disappointed. This
endpoint is the cheap version of that experiment: one health round trip, one
small generation, and an extrapolation from numbers the deployment has already
measured about itself.

The tests are about the three things that make it worth trusting:

1. **A measurement of nothing is an absence, not a zero.** A deployment with no
   ``session_usage`` rows must report "not yet measured" for the real-time
   factor, not 0.0 — the second reads as "instant transcription".
2. **The bands mean something.** A classification is only useful if it changes
   behaviour, so a CPU-class result has to reach ``QB_AI_PROFILE=auto``.
3. **Nothing here 500s.** An admin opening the panel because something is wrong
   must be *told* what is wrong. An unconfigured or unreachable provider is the
   finding.

HTTP is faked at the ``httpx.AsyncClient`` constructor with a
``MockTransport`` — not by patching ``.post`` — so the transports really build
a client, enter it and send an encoded body.
"""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app import config as config_module
from app.config import AI_PROFILE_AUTO, AI_PROFILE_CPU, AI_PROFILE_GPU
from app.models.session_usage import USAGE_STATUS_SUCCEEDED, SessionUsage
from app.services import preflight_service, settings_service
from app.services.preflight_service import (
    PREFILL_SPEEDUP,
    PREFLIGHT_SETTING_KEY,
    PROFILE_CPU,
    PROFILE_MODEST,
    PROFILE_UNKNOWN,
    PROFILE_WORKSTATION,
    REPRESENTATIVE_TRACK_SECONDS,
    classify_profile,
    estimate_asr_seconds,
    estimate_llm_seconds,
    timeout_profile_for,
)

_WHISPER_URL = "https://whisper.example.test"
_LLM_URL = "https://llm.example.test"


@pytest.fixture(autouse=True)
def _clean_observed_profile():
    before = config_module.observed_profile()
    config_module.set_observed_profile(None)
    yield
    config_module.set_observed_profile(before)


# ── The pure parts ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "rate,expected",
    [
        # The three configurations actually measured for docs/OPERATIONS.md.
        (0.3, PROFILE_CPU),  # 6 generic QEMU vCPUs, no AVX2, 3B Q4
        (15.6, PROFILE_MODEST),  # Ryzen 7 9800X3D, 8 threads, 3B Q4
        (49.7, PROFILE_WORKSTATION),  # RTX 3090, qwen3.5-9B Q8
        # The boundaries themselves.
        (9.99, PROFILE_CPU),
        (10.0, PROFILE_MODEST),
        (39.9, PROFILE_MODEST),
        (40.0, PROFILE_WORKSTATION),
        (None, PROFILE_UNKNOWN),
        (0.0, PROFILE_UNKNOWN),
    ],
)
def test_bands(rate, expected):
    assert classify_profile(rate) == expected


def test_only_the_cpu_band_asks_for_the_longer_timeouts():
    """``unknown`` must not relax anything.

    An endpoint that could not answer the probe's small request at all has a
    configuration problem, and quietly sextupling every deadline would delay
    the moment anyone finds out.
    """
    assert timeout_profile_for(PROFILE_CPU) == AI_PROFILE_CPU
    assert timeout_profile_for(PROFILE_MODEST) == AI_PROFILE_GPU
    assert timeout_profile_for(PROFILE_WORKSTATION) == AI_PROFILE_GPU
    assert timeout_profile_for(PROFILE_UNKNOWN) == AI_PROFILE_GPU


def test_the_extrapolation_charges_prompt_and_completion_at_different_rates():
    """Because they *are* different rates, by an order of magnitude.

    Charging 60,000 transcript tokens at the generation rate would put a
    working CPU deployment at over an hour when it is really a quarter of that,
    and an estimate that wrong argues against a tier that works.
    """
    seconds = estimate_llm_seconds(10.0, prompt_tokens=10_000, completion_tokens=1_000)

    assert seconds == pytest.approx(1_000 / 10.0 + 10_000 / (10.0 * PREFILL_SPEEDUP))


def test_the_extrapolation_is_absent_rather_than_zero_when_nothing_was_measured():
    assert estimate_llm_seconds(None) is None
    assert estimate_llm_seconds(0.0) is None
    assert estimate_asr_seconds(None) is None


def test_asr_extrapolation_accounts_for_what_vad_removed():
    """RTF is per second of audio *sent*, so the pre-pass has to be applied.

    A deployment that trims 72% of its audio does 28% of the transcription, and
    ignoring that over-states a managed bill and a GPU-hour alike by 3.5x.
    """
    full = estimate_asr_seconds(0.1, retained_fraction=1.0)
    trimmed = estimate_asr_seconds(0.1, retained_fraction=0.28)

    assert full == pytest.approx(REPRESENTATIVE_TRACK_SECONDS * 0.1)
    assert trimmed == pytest.approx(full * 0.28)


# ── The probes ────────────────────────────────────────────────────────────────


def _install_transport(monkeypatch, handler):
    class _Mocked(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _Mocked)


@pytest.mark.asyncio
async def test_a_health_endpoint_that_answers_404_is_reachable(monkeypatch):
    """A managed provider serving no /health is not a broken one.

    Reporting it as unreachable would send an operator chasing an endpoint that
    is working perfectly.
    """
    _install_transport(monkeypatch, lambda request: httpx.Response(404, text="nope"))

    result = await preflight_service.probe_asr_health(_WHISPER_URL)

    assert result["reachable"] is True
    assert result["status_code"] == 404
    assert result["error"] == "HTTP 404"


@pytest.mark.asyncio
async def test_a_health_endpoint_that_does_not_answer_is_recorded_not_raised(
    monkeypatch,
):
    def _boom(request):
        raise httpx.ConnectError("connection refused")

    _install_transport(monkeypatch, _boom)

    result = await preflight_service.probe_asr_health(_WHISPER_URL)

    assert result["reachable"] is False
    assert "connection refused" in result["error"]


@pytest.mark.asyncio
async def test_the_health_probe_keeps_what_the_server_reported(monkeypatch):
    """The bundled WhisperX server declares its own capabilities there, and
    they are worth storing beside the ones the adapter declares — a mismatch
    between the two is a real class of misconfiguration."""
    reported = {"status": "ok", "device": "cuda", "capabilities": {"vad": True}}
    _install_transport(monkeypatch, lambda request: httpx.Response(200, json=reported))

    result = await preflight_service.probe_asr_health(_WHISPER_URL)

    assert result["reported"] == reported


@pytest.mark.asyncio
async def test_the_llm_probe_reports_tokens_per_second(monkeypatch):
    from app.providers.llm import LLMConfig

    def _handler(request):
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": "It happened."}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 197, "completion_tokens": 128},
            },
        )

    _install_transport(monkeypatch, _handler)

    result = await preflight_service.probe_llm(
        LLMConfig(
            endpoint_url=_LLM_URL,
            api_key="",
            model="qwen3.5",
            context_tokens=32768,
            provider="llamacpp",
        )
    )

    assert result["ok"] is True
    assert result["completion_tokens"] == 128
    assert result["tokens_per_second"] > 0


@pytest.mark.asyncio
async def test_a_provider_that_reports_no_tokens_leaves_the_rate_unmeasured(
    monkeypatch,
):
    """Estimating from the response length would be a guess dressed as a
    measurement, and this whole feature exists to avoid those."""
    from app.providers.llm import LLMConfig

    _install_transport(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": "It happened."}, "finish_reason": "stop"}
                ]
            },
        ),
    )

    result = await preflight_service.probe_llm(
        LLMConfig(
            endpoint_url=_LLM_URL,
            api_key="",
            model="m",
            context_tokens=32768,
            provider="llamacpp",
        )
    )

    assert result["tokens_per_second"] is None


# ── The output budget the probe asks for (#507) ───────────────────────────────
#
# The bundled stack is llama.cpp serving qwen3.5, and a reasoning model spends
# hidden thinking tokens out of the same budget as its answer. A 128-token cap
# therefore bought no visible text at all: the default self-hosted deployment
# measured nothing and the panel read "Not measured" beside an endpoint that
# summarises whole sessions fine.
#
# These assert on the *body that goes over the wire* rather than on a patched
# generate_structured_text, because a mock cannot notice a wrong max_tokens —
# which is the entire defect.


def _answered(completion_tokens: int = 128) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [
                {"message": {"content": "It happened."}, "finish_reason": "stop"}
            ],
            "usage": {"prompt_tokens": 197, "completion_tokens": completion_tokens},
        },
    )


def _out_of_budget(completion_tokens: int | None = 128) -> httpx.Response:
    """What a thinking model returns when the cap ran out during the thinking:
    an ordinary 200, no visible content, and ``finish_reason='length'``.

    ``completion_tokens=None`` omits the ``usage`` block entirely — an endpoint
    that reports neither text nor tokens, which is the case that stays a
    failure because there is nothing in it to measure.
    """
    body: dict = {"choices": [{"message": {"content": ""}, "finish_reason": "length"}]}
    if completion_tokens is not None:
        body["usage"] = {"prompt_tokens": 197, "completion_tokens": completion_tokens}
    return httpx.Response(200, json=body)


def _budget_recorder(*responses: httpx.Response):
    """A handler answering with *responses* in turn, recording each max_tokens."""
    budgets: list = []

    def _handler(request: httpx.Request) -> httpx.Response:
        budgets.append(json.loads(request.content).get("max_tokens"))
        assert len(budgets) <= len(responses), "the probe made more calls than that"
        return responses[len(budgets) - 1]

    return _handler, budgets


def _llm(provider: str, model: str = "qwen3.5"):
    from app.providers.llm import LLMConfig

    return LLMConfig(
        endpoint_url=_LLM_URL,
        api_key="",
        model=model,
        context_tokens=32768,
        provider=provider,
    )


@pytest.mark.asyncio
async def test_a_reasoning_provider_is_probed_with_a_budget_it_can_answer_in(
    monkeypatch,
):
    handler, budgets = _budget_recorder(_answered(completion_tokens=900))
    _install_transport(monkeypatch, handler)

    result = await preflight_service.probe_llm(_llm("llamacpp"))

    assert budgets == [preflight_service.PROBE_MAX_TOKENS_REASONING]
    assert result["ok"] is True
    assert result["reasoning"] is True
    assert result["retried_with_reasoning_budget"] is False
    assert result["tokens_per_second"] > 0


@pytest.mark.asyncio
async def test_a_provider_that_does_not_think_keeps_the_small_budget(monkeypatch):
    """The cheap probe is still the default. Raising it for everybody would
    charge a metered provider for tokens nobody needs."""
    handler, budgets = _budget_recorder(_answered())
    _install_transport(monkeypatch, handler)

    result = await preflight_service.probe_llm(_llm("openai", model="gpt-4o-mini"))

    assert budgets == [preflight_service.PROBE_MAX_TOKENS]
    assert result["ok"] is True
    assert result["reasoning"] is False
    assert result["retried_with_reasoning_budget"] is False


@pytest.mark.asyncio
async def test_an_undeclared_thinking_model_is_retried_once_and_says_so(monkeypatch):
    """The declaration is per adapter; the model is the operator's choice. A
    self-hoster who points the OpenAI adapter at an o-series model, or Ollama at
    qwen3, gets a measurement rather than a shrug — and the record says why the
    probe took twice as long."""
    handler, budgets = _budget_recorder(_out_of_budget(), _answered(300))
    _install_transport(monkeypatch, handler)

    result = await preflight_service.probe_llm(_llm("openai", model="o4-mini"))

    assert budgets == [
        preflight_service.PROBE_MAX_TOKENS,
        preflight_service.PROBE_MAX_TOKENS_REASONING,
    ]
    assert result["retried_with_reasoning_budget"] is True
    assert result["ok"] is True
    assert result["error"] == ""
    # And the rate is derived from the retry's own tokens and elapsed time, not
    # from the attempt that produced nothing.
    assert result["completion_tokens"] == 300
    assert result["tokens_per_second"] > 0
    assert preflight_service.classify_profile(result["tokens_per_second"]) != (
        preflight_service.PROFILE_UNKNOWN
    )


@pytest.mark.asyncio
async def test_a_failure_that_is_not_about_the_budget_is_not_retried(monkeypatch):
    """One retry exists for one condition. Retrying a refused connection would
    only make an admin wait twice as long for the same finding."""
    calls: list = []

    def _refused(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise httpx.ConnectError("connection refused")

    _install_transport(monkeypatch, _refused)

    result = await preflight_service.probe_llm(_llm("openai", model="gpt-4o-mini"))

    assert len(calls) == 1
    assert result["ok"] is False
    assert result["retried_with_reasoning_budget"] is False
    assert "refused" in result["error"]


# ── An exhausted budget is a rate, not a failure (#507, second attempt) ───────
#
# Raising the cap was the wrong lever. Live on the bundled llama.cpp stack the
# model spent all 2048 tokens thinking too, in 60.9 seconds — which is 33.6
# tok/s, precisely the figure the whole feature exists to obtain. There is no
# cap that makes qwen3.5 finish this prompt reliably, and any cap large enough
# to try is a deadline timeout on a CPU box. So the probe stopped requiring an
# answer and started keeping the sample.


@pytest.mark.asyncio
async def test_a_thinking_model_that_never_answers_still_measures_its_rate(
    monkeypatch,
):
    """The bundled stack's *normal* successful probe.

    Tokens were decoded, at this endpoint's real speed, over wall clock this
    process timed. That is the measurement; the sentence was never the point.
    """
    import asyncio

    budgets: list = []

    async def _thinks_until_the_cap(request: httpx.Request) -> httpx.Response:
        budgets.append(json.loads(request.content).get("max_tokens"))
        # Long enough that the wall clock the rate divides by is not swamped by
        # the third decimal place ``elapsed_seconds`` is rounded to.
        await asyncio.sleep(0.25)
        return _out_of_budget(
            completion_tokens=preflight_service.PROBE_MAX_TOKENS_REASONING
        )

    _install_transport(monkeypatch, _thinks_until_the_cap)

    result = await preflight_service.probe_llm(_llm("llamacpp"))

    assert budgets == [preflight_service.PROBE_MAX_TOKENS_REASONING]
    assert result["ok"] is True
    assert result["visible_text"] is False
    assert result["error"] == ""
    assert result["note"]
    assert result["completion_tokens"] == preflight_service.PROBE_MAX_TOKENS_REASONING
    assert result["prompt_tokens"] == 197
    # The rate is those tokens over the time the probe itself measured, and
    # nothing else — not the visible text, of which there is none.
    assert result["tokens_per_second"] == pytest.approx(
        preflight_service.PROBE_MAX_TOKENS_REASONING / result["elapsed_seconds"],
        rel=0.02,
    )
    assert (
        preflight_service.classify_profile(result["tokens_per_second"])
        != preflight_service.PROFILE_UNKNOWN
    )


def test_the_reasoning_budget_is_a_sample_and_not_room_for_an_answer():
    """512, not 2048: the cap stopped being "enough to finish in" — which is
    unachievable against unbounded thinking — and became a sample size that
    still lands inside the 300-second deadline on a CPU-class box (512 tokens
    at 5 tok/s is about 100 seconds; 2048 would be 400)."""
    assert preflight_service.PROBE_MAX_TOKENS_REASONING == 512
    assert preflight_service.PROBE_MAX_TOKENS == 128


@pytest.mark.asyncio
async def test_an_undeclared_thinking_model_that_never_answers_is_still_measured(
    monkeypatch,
):
    """The retry now buys a fairer sample rather than only a chance at prose.

    An OpenAI-adapter deployment pointed at a thinking model runs out of both
    budgets, and both attempts report tokens. The second is the better sample —
    128 tokens of decoding is short enough that per-request overhead colours
    the rate — so it is the one kept, and the probe still stops at two calls.
    """
    handler, budgets = _budget_recorder(
        _out_of_budget(completion_tokens=128),
        _out_of_budget(completion_tokens=512),
    )
    _install_transport(monkeypatch, handler)

    result = await preflight_service.probe_llm(_llm("openai", model="o4-mini"))

    assert budgets == [
        preflight_service.PROBE_MAX_TOKENS,
        preflight_service.PROBE_MAX_TOKENS_REASONING,
    ]
    assert len(budgets) == 2, "one retry, never a loop"
    assert result["retried_with_reasoning_budget"] is True
    assert result["ok"] is True
    assert result["visible_text"] is False
    assert result["error"] == ""
    assert result["completion_tokens"] == 512
    assert result["tokens_per_second"] > 0


@pytest.mark.asyncio
async def test_an_endpoint_that_reports_neither_text_nor_tokens_is_still_broken(
    monkeypatch,
):
    """The measurement is what rescues an exhausted budget, so an exhausted
    budget with nothing measurable in it is not rescued. A broken endpoint has
    to keep reading as broken, or this change would paper over the very failure
    the panel exists to surface."""
    handler, budgets = _budget_recorder(_out_of_budget(completion_tokens=None))
    _install_transport(monkeypatch, handler)

    result = await preflight_service.probe_llm(_llm("llamacpp"))

    assert budgets == [preflight_service.PROBE_MAX_TOKENS_REASONING]
    assert result["ok"] is False
    assert result["visible_text"] is False
    assert result["tokens_per_second"] is None
    assert result["retried_with_reasoning_budget"] is False
    assert "output token limit" in result["error"]


# ── Real-time factor, from rows that exist ────────────────────────────────────


def _usage_row(session, campaign, **kwargs) -> SessionUsage:
    started = datetime.now(timezone.utc) - timedelta(days=1)
    row = SessionUsage(
        session_id=session.id,
        campaign_id=campaign.id,
        started_at=started,
        finished_at=started + timedelta(minutes=10),
        wall_clock_seconds=600.0,
        status=USAGE_STATUS_SUCCEEDED,
        audio_seconds_submitted=18_000.0,
        audio_seconds_transcribed=5_040.0,
        asr_provider="local_whisper",
        asr_seconds=504.0,
        llm_provider="llamacpp",
        llm_model="qwen3.5",
        llm_calls=5,
        llm_prompt_tokens=90_000,
        llm_completion_tokens=5_000,
        llm_seconds=180.0,
    )
    for key, value in kwargs.items():
        setattr(row, key, value)
    return row


@pytest.mark.asyncio
async def test_no_runs_yet_reads_as_not_measured(db):
    result = await preflight_service.measure_realtime_factor(db)

    assert result["realtime_factor"] is None
    assert result["runs"] == 0
    assert result["basis"] == "not yet measured"


@pytest.mark.asyncio
async def test_the_realtime_factor_is_pooled_over_recent_runs(
    db, campaign, vote_session
):
    """Pooled, not a mean of ratios.

    A five-minute test recording and a four-hour session are not equally
    informative about throughput, and averaging their ratios weights them as
    though they were.
    """
    session = vote_session

    db.add(_usage_row(session, campaign))
    db.add(
        _usage_row(
            session,
            campaign,
            asr_seconds=100.0,
            audio_seconds_transcribed=1_000.0,
            audio_seconds_submitted=2_000.0,
        )
    )
    await db.flush()

    result = await preflight_service.measure_realtime_factor(db)

    assert result["runs"] == 2
    # (504 + 100) / (5040 + 1000)
    assert result["realtime_factor"] == pytest.approx(0.1, abs=1e-4)
    # (5040 + 1000) / (18000 + 2000)
    assert result["retained_fraction"] == pytest.approx(0.302, abs=1e-3)


# ── The endpoint ──────────────────────────────────────────────────────────────


async def _configure_providers(db):
    await settings_service.set_setting(
        db, settings_service.KEY_WHISPER, {"endpoint_url": _WHISPER_URL, "api_key": ""}
    )
    await settings_service.set_setting(
        db,
        settings_service.KEY_LLM,
        {
            "endpoint_url": _LLM_URL,
            "api_key": "",
            "model": "qwen3.5",
            "provider": "llamacpp",
            "context_tokens": 32768,
        },
    )


def _both_providers_handler(completion_tokens: int = 128):
    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json={"status": "ok", "device": "cpu"})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": "It happened."}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 197, "completion_tokens": completion_tokens},
            },
        )

    return _handler


@pytest.mark.asyncio
async def test_preflight_requires_an_admin(gm_client):
    resp = await gm_client.post("/api/admin/ai/preflight")
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_get_before_any_run_is_data_not_a_404(admin_client):
    resp = await admin_client.get("/api/admin/ai/preflight")

    assert resp.status_code == 200
    assert resp.json() == {"ran_at": None}


@pytest.mark.asyncio
async def test_preflight_measures_classifies_and_stores(admin_client, db, monkeypatch):
    await _configure_providers(db)
    _install_transport(monkeypatch, _both_providers_handler())

    resp = await admin_client.post("/api/admin/ai/preflight")

    assert resp.status_code == 200
    body = resp.json()
    # Check the shape before asserting on keys inside it.
    assert set(body) >= {
        "ran_at",
        "profile",
        "profile_label",
        "timeout_profile",
        "tokens_per_second",
        "asr",
        "llm",
        "expected_session",
        "gaps",
        "timeouts",
        "bands",
    }
    assert body["ran_at"]
    assert body["asr"]["health"]["reachable"] is True
    assert body["asr"]["health"]["reported"]["device"] == "cpu"
    assert body["llm"]["probe"]["ok"] is True
    assert body["profile"] in {
        PROFILE_CPU,
        PROFILE_MODEST,
        PROFILE_WORKSTATION,
        PROFILE_UNKNOWN,
    }
    # With no session_usage rows the ASR half is honestly absent, and the LLM
    # half is still reported — a partial answer beats no answer.
    assert body["expected_session"]["asr_seconds"] is None
    assert body["expected_session"]["complete"] is False
    assert body["asr"]["basis"] == "not yet measured"

    stored = await settings_service.get_setting(db, PREFLIGHT_SETTING_KEY)
    assert stored["ran_at"] == body["ran_at"]


@pytest.mark.asyncio
async def test_the_stored_result_is_what_a_later_get_returns(
    admin_client, db, monkeypatch
):
    await _configure_providers(db)
    _install_transport(monkeypatch, _both_providers_handler())

    posted = (await admin_client.post("/api/admin/ai/preflight")).json()
    fetched = (await admin_client.get("/api/admin/ai/preflight")).json()

    assert fetched["ran_at"] == posted["ran_at"]
    assert fetched["profile"] == posted["profile"]


@pytest.mark.asyncio
async def test_an_unconfigured_deployment_is_described_not_errored(admin_client):
    """The state of every fresh install, and the one where an admin most needs
    to be told something rather than shown a 500."""
    resp = await admin_client.post("/api/admin/ai/preflight")

    assert resp.status_code == 200
    body = resp.json()
    assert body["asr"]["configured"] is False
    assert body["llm"]["configured"] is False
    assert body["profile"] == PROFILE_UNKNOWN
    assert body["expected_session"]["total_seconds"] is None


@pytest.mark.asyncio
async def test_an_unreachable_llm_is_a_finding_not_an_exception(
    admin_client, db, monkeypatch
):
    await _configure_providers(db)

    def _refused(request):
        raise httpx.ConnectError("connection refused")

    _install_transport(monkeypatch, _refused)

    resp = await admin_client.post("/api/admin/ai/preflight")

    assert resp.status_code == 200
    body = resp.json()
    assert body["profile"] == PROFILE_UNKNOWN
    assert body["llm"]["probe"]["ok"] is False
    assert "refused" in body["llm"]["probe"]["error"]
    # And it does not relax the timeouts on the way past.
    assert body["timeout_profile"] == AI_PROFILE_GPU


@pytest.mark.asyncio
async def test_a_probe_that_never_answered_still_produces_a_profile_band(
    admin_client, db, monkeypatch
):
    """End to end for #507's second attempt.

    The default self-hosted deployment — llama.cpp serving a thinking model —
    returns no visible text at any budget, and used to reach the panel as
    "Not measured" beside an endpoint that summarises whole sessions. The band,
    the extrapolation and the timeout decision are all made of the rate, and
    the rate is present, so all three follow.
    """
    await _configure_providers(db)

    def _thinks_forever(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json={"status": "ok", "device": "cuda"})
        return _out_of_budget(
            completion_tokens=preflight_service.PROBE_MAX_TOKENS_REASONING
        )

    _install_transport(monkeypatch, _thinks_forever)

    body = (await admin_client.post("/api/admin/ai/preflight")).json()

    probe = body["llm"]["probe"]
    assert probe["ok"] is True
    assert probe["visible_text"] is False
    assert probe["error"] == ""
    assert body["tokens_per_second"] == probe["tokens_per_second"]
    assert body["profile"] != PROFILE_UNKNOWN
    assert body["profile_label"] != "Not measured"
    # And the extrapolation the panel is really for follows from it.
    assert body["expected_session"]["llm_seconds"] is not None


@pytest.mark.asyncio
async def test_a_cpu_class_measurement_reaches_the_auto_profile(
    admin_client, db, monkeypatch
):
    """The whole point of ``auto``: a slow box gets the longer deadlines
    without anyone editing .env first."""
    monkeypatch.setattr(
        config_module, "settings", _settings_with(ai_profile=AI_PROFILE_AUTO)
    )
    await _configure_providers(db)

    # One token, slowly: a rate under the CPU band's boundary whatever the
    # machine running the test happens to be.
    async def _slow(request: httpx.Request) -> httpx.Response:
        import asyncio

        if request.url.path.endswith("/health"):
            return httpx.Response(200, json={"status": "ok"})
        await asyncio.sleep(0.3)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 197, "completion_tokens": 1},
            },
        )

    _install_transport(monkeypatch, _slow)

    body = (await admin_client.post("/api/admin/ai/preflight")).json()

    assert body["profile"] == PROFILE_CPU
    assert body["timeout_profile"] == AI_PROFILE_CPU
    assert config_module.observed_profile() == AI_PROFILE_CPU
    assert config_module.ai_timeouts().profile == AI_PROFILE_CPU


@pytest.mark.asyncio
async def test_refresh_reloads_the_stored_profile_into_a_fresh_process(db):
    """What application startup does.

    ``auto`` is only worth having if it survives a deploy — the profile is held
    per process, so without this a restart silently drops a CPU-class box back
    to the GPU timings.
    """
    await settings_service.set_setting(
        db,
        PREFLIGHT_SETTING_KEY,
        {"ran_at": "2026-09-04T00:00:00Z", "timeout_profile": AI_PROFILE_CPU},
    )
    config_module.set_observed_profile(None)

    resolved = await preflight_service.refresh_ai_profile(db)

    assert config_module.observed_profile() == AI_PROFILE_CPU
    assert resolved in {AI_PROFILE_CPU, AI_PROFILE_GPU}


def _settings_with(**overrides):
    from app.config import Settings

    kwargs = {
        "secret_key": "0123456789abcdef0123456789abcdef",
        "database_url": "postgresql+asyncpg://questboard:s3cure@db:5432/questboard",
        "database_migrate_url": (
            "postgresql+asyncpg://questboard:s3cure@db:5432/questboard"
        ),
        "oidc_discovery_url": "https://oidc.example.test/.well-known/openid-configuration",
        "oidc_client_id": "client-id",
        "oidc_client_secret": "client-secret",
        "oidc_redirect_uri": "http://localhost:8000/auth/callback",
    }
    kwargs.update(overrides)
    return Settings(**kwargs)
