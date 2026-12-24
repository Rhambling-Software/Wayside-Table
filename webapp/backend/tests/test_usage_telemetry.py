"""Per-session cost and usage telemetry (#357).

Four things have to hold for any of the numbers to be worth reading:

1. **Every LLM call inside a scope is counted, and none outside one is.** The
   meter exists so that a call site added next year is counted without anyone
   remembering to count it, which only works if the funnel really is a funnel —
   so these go through the real transports with a mocked HTTP layer rather than
   through ``record_llm_call`` directly.
2. **A row records what actually happened**, including the VAD saving, which is
   the single figure the milestone's cost projection turns on.
3. **A price is either right or absent.** An unknown model must produce no
   number rather than a plausible one, and a self-hosted run must produce
   seconds rather than $0.00.
4. **The rollups add up**, across a month boundary in particular, because "what
   does a customer cost per month" is the question the endpoint exists for.

HTTP is faked at the ``httpx.AsyncClient`` *constructor* with a
``MockTransport``, not by patching ``.post``: the transports build a client,
enter it as a context manager and post through it, and swapping the transport
underneath exercises every one of those steps for real.
"""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest

from app.models.session_usage import (
    USAGE_PURPOSE_SESSION,
    USAGE_PURPOSE_TEST,
    USAGE_STATUS_FAILED,
    USAGE_STATUS_SUCCEEDED,
    SessionUsage,
)
from app.providers.llm import LLMConfig, Usage
from app.services import ai_pricing, llm_service
from app.services.settings_service import WhisperConfig
from app.services.usage_meter import (
    UsageMeter,
    current_meter,
    meter_scope,
    record_llm_call,
)
from app.services.usage_service import (
    record_session_usage,
    resolve_asr_identity,
    resolve_llm_identity,
    serialise_usage_row,
)

_ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
_OPENAI_URL = "https://api.openai.com/v1/chat/completions"

# The real class, captured before anything patches the name — the fake client
# factory below has to build a genuine client, and would otherwise recurse into
# its own patch.
_REAL_ASYNC_CLIENT = httpx.AsyncClient


def _target(url: str, *, model: str, provider: str) -> LLMConfig:
    """A real LLMConfig. A stand-in that drifts from the dataclass is a test
    that keeps passing while production breaks (#484)."""
    return LLMConfig(endpoint_url=url, api_key="k", model=model, provider=provider)


# ── Provider-shaped responses, including the cached-token blocks ──────────────
#
# The cached fields are the point of these fixtures. Both hosted providers bill
# a cached prefix at a fraction of the input rate, and they report it in
# different places *and* with different relationships to the prompt count — see
# ai_pricing. A payload without them would let a wrong reading pass.

_ANTHROPIC_BODY = {
    "content": [{"type": "text", "text": '{"ok": true}'}],
    "stop_reason": "end_turn",
    "usage": {
        "input_tokens": 1000,
        "output_tokens": 50,
        "cache_read_input_tokens": 400,
        "cache_creation_input_tokens": 0,
    },
}

_OPENAI_BODY = {
    "choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}],
    "usage": {
        "prompt_tokens": 2000,
        "completion_tokens": 80,
        "prompt_tokens_details": {"cached_tokens": 1500},
    },
}


def _handler(request: httpx.Request) -> httpx.Response:
    if "anthropic" in str(request.url):
        return httpx.Response(200, json=_ANTHROPIC_BODY)
    return httpx.Response(200, json=_OPENAI_BODY)


def _fake_clients():
    """Patch the AsyncClient constructor so every transport talks to MockTransport."""

    def _factory(*_args, **kwargs):
        kwargs.pop("transport", None)
        return _REAL_ASYNC_CLIENT(transport=httpx.MockTransport(_handler), **kwargs)

    return patch("httpx.AsyncClient", _factory)


# ── The meter ─────────────────────────────────────────────────────────────────


async def test_the_meter_counts_every_call_made_inside_its_scope():
    """Two different providers, two different usage shapes, one meter — and no
    parameter passed to either transport to make it happen.

    That is the whole design: `process_audio` opens a scope and everything
    underneath is counted, so a transport written next year is counted too.
    """
    with _fake_clients():
        with meter_scope() as meter:
            await llm_service.generate_structured_text(
                "summarise the session",
                _target(
                    _ANTHROPIC_URL,
                    model="claude-haiku-4-5-20251001",
                    provider="anthropic",
                ),
            )
            await llm_service.generate_structured_text(
                "extract the highlights",
                _target(_OPENAI_URL, model="gpt-4o-mini", provider="openai"),
            )

    assert meter.calls == 2
    assert meter.prompt_tokens == 3000
    assert meter.completion_tokens == 130
    # Anthropic's cache_read + cache_creation, plus OpenAI's cached_tokens.
    assert meter.cached_tokens == 1900
    # First provider seen wins, and the disagreement is flagged rather than
    # quietly overwritten.
    assert meter.provider == "anthropic"
    assert meter.mixed is True
    assert meter.seconds >= 0.0


async def test_the_meter_is_inert_when_nothing_opened_a_scope():
    """A GM generating an NPC or asking /ask goes through the same transports.

    Those calls belong to no session run, so they must be counted against
    nothing — not against whatever ran last, which is what a module-level
    accumulator would do.
    """
    assert current_meter() is None

    with _fake_clients():
        await llm_service.generate_structured_text(
            "name a tavern",
            _target(_OPENAI_URL, model="gpt-4o-mini", provider="openai"),
        )

    # Nothing was retroactively attributed, and the record path outside a scope
    # is a no-op rather than an error.
    record_llm_call(Usage(prompt_tokens=99), provider="openai", model="gpt-4o-mini")
    with meter_scope() as meter:
        assert meter.calls == 0


async def test_two_scopes_accumulate_onto_one_meter():
    """`process_audio` meters summarisation and highlights separately, because
    database work sits between them and counting it as LLM time would inflate
    the figure a self-hoster reads as GPU occupancy."""
    meter = UsageMeter()
    with _fake_clients():
        with meter_scope(meter):
            await llm_service.generate_structured_text(
                "one", _target(_OPENAI_URL, model="gpt-4o-mini", provider="openai")
            )
        assert current_meter() is None  # restored between phases
        with meter_scope(meter):
            await llm_service.generate_structured_text(
                "two", _target(_OPENAI_URL, model="gpt-4o-mini", provider="openai")
            )

    assert meter.calls == 2
    assert meter.prompt_tokens == 4000


async def test_a_summary_is_counted_and_not_only_structured_output():
    """The prose path is the largest LLM call a session makes.

    Its four transports used to run their own truncation checks instead of the
    shared one, which left the single most expensive call in the product outside
    the funnel every other call goes through — so the headline number would have
    been missing the headline.
    """
    from app.services import audio_service

    with _fake_clients():
        with meter_scope() as meter:
            await audio_service._dispatch_prose(
                "the party crossed the river",
                target=_target(
                    _ANTHROPIC_URL,
                    model="claude-haiku-4-5-20251001",
                    provider="anthropic",
                ),
                system_prompt="write a summary",
            )

    assert meter.calls == 1
    assert meter.prompt_tokens == 1000
    assert meter.model == "claude-haiku-4-5-20251001"


def test_the_meter_remembers_that_a_call_stopped_at_its_output_cap():
    """#507. ``Usage`` has always carried this per call; the meter now keeps the
    disjunction, because a caller that made one metered call needs to tell "the
    endpoint answered with nothing because the budget ran out" from "the
    endpoint answered with nothing".

    Only llama.cpp raises on that condition — the other transports hand back an
    empty string — so the preflight probe reads this flag instead of an error
    message, which is free to be reworded.
    """
    with meter_scope() as clean:
        record_llm_call(Usage(prompt_tokens=100, completion_tokens=10))

    with meter_scope() as capped:
        record_llm_call(Usage(prompt_tokens=100, completion_tokens=128, truncated=True))
        record_llm_call(Usage(prompt_tokens=100, completion_tokens=10))

    assert clean.truncated is False
    assert capped.truncated is True
    # One truncated call does not disturb the counting it shares a scope with.
    assert capped.completion_tokens == 138


# ── Pricing ───────────────────────────────────────────────────────────────────


def _row(**kwargs) -> SimpleNamespace:
    """A usage row's pricing-relevant columns, without a database."""
    fields = {
        "asr_provider": "local_whisper",
        "audio_seconds_transcribed": 0.0,
        "llm_provider": None,
        "llm_model": None,
        "llm_prompt_tokens": 0,
        "llm_completion_tokens": 0,
        "llm_cached_tokens": 0,
    }
    fields.update(kwargs)
    return SimpleNamespace(**fields)


def test_a_known_model_is_priced_from_the_dated_rate_table():
    """Claude Haiku 4.5: $1/1M in, $5/1M out, cache reads at a tenth of input.

    Anthropic's input_tokens *excludes* the cached prefix, so the two add rather
    than overlapping — 1M uncached + 500k cached + 200k output.
    """
    asr, llm, is_estimate, as_of = ai_pricing.estimate_costs(
        _row(
            llm_provider="anthropic",
            llm_model="claude-haiku-4-5-20251001",
            llm_prompt_tokens=1_000_000,
            llm_completion_tokens=200_000,
            llm_cached_tokens=500_000,
        )
    )

    # $1.00 uncached input + $0.05 cache reads + $1.00 output.
    assert llm == Decimal("2.050000")
    assert asr is None  # the bundled Whisper has no list rate
    assert is_estimate is True
    assert as_of == ai_pricing.PRICING_AS_OF


def test_openai_cached_tokens_are_not_billed_twice():
    """OpenAI's prompt_tokens *includes* the cached ones; Anthropic's does not.

    Reading it the wrong way round double-bills on one provider and under-bills
    on the other, and both produce a number that looks perfectly reasonable.
    """
    cost = ai_pricing.estimate_llm_cost(
        provider="openai",
        model="gpt-4o-mini",
        prompt_tokens=1_000_000,
        completion_tokens=0,
        cached_tokens=800_000,
    )
    # 200k uncached at $0.15/1M + 800k cached at $0.075/1M.
    assert cost == Decimal("0.090000")


def test_an_unknown_model_gets_no_price_rather_than_a_guess():
    """A guessed price is worse than none: on screen it is indistinguishable
    from a measured one."""
    asr, llm, is_estimate, as_of = ai_pricing.estimate_costs(
        _row(
            llm_provider="openai",
            llm_model="gpt-9-omni-2029",
            llm_prompt_tokens=500_000,
            llm_completion_tokens=100_000,
        )
    )

    assert llm is None
    assert asr is None
    assert is_estimate is True
    # Nothing was priced, so no rate table applied to this row.
    assert as_of is None


def test_a_self_hosted_run_has_no_dollars_and_keeps_its_seconds():
    """Free and unpriceable are different claims, and only one of them belongs
    in a monthly total. The seconds are the currency here."""
    row = SessionUsage(
        session_id=uuid.uuid4(),
        campaign_id=uuid.uuid4(),
        started_at=datetime.now(timezone.utc),
        finished_at=datetime.now(timezone.utc),
        status=USAGE_STATUS_SUCCEEDED,
        asr_provider="local_whisper",
        asr_seconds=420.0,
        llm_provider="llamacpp",
        llm_model="qwen3-30b",
        llm_prompt_tokens=90_000,
        llm_completion_tokens=4_000,
        llm_seconds=180.0,
        audio_seconds_submitted=3600.0,
        audio_seconds_transcribed=1000.0,
    )
    asr, llm, _is_estimate, as_of = ai_pricing.estimate_costs(row)

    assert (asr, llm, as_of) == (None, None, None)
    assert row.est_cost_usd is None
    assert row.compute_seconds == 600.0


# ── Writing a row ─────────────────────────────────────────────────────────────


async def test_record_session_usage_writes_a_row_with_the_vad_saving(
    db, campaign, ready_audio_session
):
    """The VAD reduction is the number the whole cost projection turns on —
    roughly 72% of the audio, per the review this issue came from. It is derived
    from the two stored columns rather than stored a third time."""
    meter = UsageMeter(
        calls=6,
        prompt_tokens=120_000,
        completion_tokens=8_000,
        cached_tokens=40_000,
        seconds=93.5,
        provider="anthropic",
        model="claude-haiku-4-5-20251001",
    )
    started = datetime.now(timezone.utc) - timedelta(minutes=12)

    row = await record_session_usage(
        db,
        session_id=ready_audio_session.id,
        campaign_id=campaign.id,
        started_at=started,
        finished_at=started + timedelta(minutes=12),
        status=USAGE_STATUS_SUCCEEDED,
        retry_count=1,
        audio_seconds_submitted=18_000.0,
        audio_seconds_transcribed=5_040.0,
        asr_provider="local_whisper",
        asr_seconds=610.0,
        meter=meter,
    )

    assert row is not None
    assert row.vad_reduction_pct == pytest.approx(72.0)
    assert row.wall_clock_seconds == pytest.approx(720.0)
    assert row.retry_count == 1
    assert row.llm_calls == 6
    assert row.llm_cached_tokens == 40_000
    assert row.compute_seconds == pytest.approx(703.5)
    # Hosted LLM, self-hosted ASR: one side priced, the other not.
    assert row.llm_cost_usd is not None
    assert row.asr_cost_usd is None
    assert row.cost_is_estimate is True
    assert row.pricing_as_of == ai_pricing.PRICING_AS_OF


async def test_a_failed_run_is_recorded_because_it_still_cost_money(
    db, campaign, ready_audio_session
):
    """ASR is the expensive half and it finishes long before most failures do.

    A run that transcribed three hours and then fell over has been paid for; not
    recording it would under-report exactly the deployments having trouble.
    """
    now = datetime.now(timezone.utc)
    row = await record_session_usage(
        db,
        session_id=ready_audio_session.id,
        campaign_id=campaign.id,
        started_at=now - timedelta(minutes=5),
        finished_at=now,
        status=USAGE_STATUS_FAILED,
        audio_seconds_submitted=10_800.0,
        audio_seconds_transcribed=10_800.0,
        asr_provider="local_whisper",
        asr_seconds=300.0,
        # No LLM call was ever made — the configured provider is still worth
        # recording, and is what the fallback arguments are for.
        llm_provider="anthropic",
        llm_model="claude-haiku-4-5-20251001",
    )

    assert row is not None
    assert row.status == USAGE_STATUS_FAILED
    assert row.llm_calls == 0
    assert row.llm_provider == "anthropic"
    # VAD off: submitted == transcribed, which reads as "saved nothing" rather
    # than as missing data.
    assert row.vad_reduction_pct == 0.0


# ── The admin endpoints ───────────────────────────────────────────────────────


def _seed(session, campaign, *, started_at, **kwargs) -> SessionUsage:
    row = SessionUsage(
        session_id=session.id,
        campaign_id=campaign.id,
        started_at=started_at,
        finished_at=started_at + timedelta(minutes=10),
        wall_clock_seconds=600.0,
        status=USAGE_STATUS_SUCCEEDED,
        audio_seconds_submitted=18_000.0,
        audio_seconds_transcribed=5_040.0,
        asr_provider="local_whisper",
        asr_seconds=600.0,
        llm_provider="anthropic",
        llm_model="claude-haiku-4-5-20251001",
        llm_calls=5,
        llm_prompt_tokens=100_000,
        llm_completion_tokens=10_000,
        llm_cached_tokens=25_000,
        llm_seconds=120.0,
        llm_cost_usd=Decimal("0.150000"),
        pricing_as_of=ai_pricing.PRICING_AS_OF,
    )
    for key, value in kwargs.items():
        setattr(row, key, value)
    return row


async def test_usage_report_rolls_up_by_campaign_and_by_month(
    db, admin_client, campaign, ready_audio_session
):
    """The question this exists for: what does a customer cost per month.

    Two runs a month apart, so the monthly line has to bucket rather than
    total — subtracting 35 days always crosses a calendar boundary.
    """
    now = datetime.now(timezone.utc)
    db.add(_seed(ready_audio_session, campaign, started_at=now))
    db.add(_seed(ready_audio_session, campaign, started_at=now - timedelta(days=35)))
    await db.flush()

    resp = await admin_client.get("/api/admin/ai/usage?days=60")
    assert resp.status_code == 200
    data = resp.json()

    # Schema first: assert the shape exists before reading into it.
    assert {"sessions", "campaigns", "months", "pricing_as_of"} <= set(data)
    assert len(data["sessions"]) == 2
    assert data["pricing_as_of"] == ai_pricing.PRICING_AS_OF.isoformat()

    assert len(data["campaigns"]) == 1
    rollup = data["campaigns"][0]
    assert {
        "campaign_id",
        "name",
        "sessions",
        "audio_hours_submitted",
        "audio_hours_transcribed",
        "vad_reduction_pct",
        "llm_prompt_tokens",
        "llm_completion_tokens",
        "llm_cached_tokens",
        "est_cost_usd",
        "compute_seconds",
    } <= set(rollup)
    assert rollup["name"] == campaign.name
    assert rollup["sessions"] == 2
    assert rollup["audio_hours_submitted"] == pytest.approx(10.0)
    assert rollup["audio_hours_transcribed"] == pytest.approx(2.8)
    assert rollup["vad_reduction_pct"] == pytest.approx(72.0)
    assert rollup["llm_prompt_tokens"] == 200_000
    assert rollup["est_cost_usd"] == pytest.approx(0.30)
    assert rollup["compute_seconds"] == pytest.approx(1440.0)

    # Two calendar months, newest first.
    assert len(data["months"]) == 2
    assert {"month", "sessions", "est_cost_usd", "compute_seconds"} <= set(
        data["months"][0]
    )
    assert data["months"][0]["month"] > data["months"][1]["month"]
    assert [m["sessions"] for m in data["months"]] == [1, 1]
    assert data["months"][0]["est_cost_usd"] == pytest.approx(0.15)


async def test_a_self_hosted_run_is_reported_as_compute_rather_than_dollars(
    db, admin_client, campaign, ready_audio_session
):
    """The front end shows compute time in place of a dollar figure for these,
    which it can only do if the API distinguishes "no price" from "$0.00"."""
    db.add(
        _seed(
            ready_audio_session,
            campaign,
            started_at=datetime.now(timezone.utc),
            llm_provider="llamacpp",
            llm_model="qwen3-30b",
            llm_cost_usd=None,
            pricing_as_of=None,
        )
    )
    await db.flush()

    resp = await admin_client.get("/api/admin/ai/usage")
    assert resp.status_code == 200
    data = resp.json()

    assert len(data["sessions"]) == 1
    row = data["sessions"][0]
    assert {"est_cost_usd", "compute_seconds", "self_hosted"} <= set(row)
    assert row["est_cost_usd"] is None
    assert row["self_hosted"] is True
    assert row["compute_seconds"] == pytest.approx(720.0)
    # And the rollup does not invent a zero for it either.
    assert data["campaigns"][0]["est_cost_usd"] is None
    assert data["campaigns"][0]["compute_seconds"] == pytest.approx(720.0)


async def test_the_window_excludes_runs_older_than_the_requested_days(
    db, admin_client, campaign, ready_audio_session
):
    now = datetime.now(timezone.utc)
    db.add(_seed(ready_audio_session, campaign, started_at=now))
    db.add(_seed(ready_audio_session, campaign, started_at=now - timedelta(days=90)))
    await db.flush()

    resp = await admin_client.get("/api/admin/ai/usage?days=30")
    assert resp.status_code == 200
    data = resp.json()

    assert len(data["sessions"]) == 1
    assert data["campaigns"][0]["sessions"] == 1


async def test_one_campaign_can_be_asked_about_on_its_own(
    db, admin_client, campaign, ready_audio_session
):
    """ "What does this group cost" for a single customer, in the same shape."""
    db.add(_seed(ready_audio_session, campaign, started_at=datetime.now(timezone.utc)))
    await db.flush()

    resp = await admin_client.get(f"/api/admin/ai/usage/campaigns/{campaign.id}")
    assert resp.status_code == 200
    data = resp.json()

    assert {"campaign_id", "name", "sessions", "campaigns", "months"} <= set(data)
    assert data["campaign_id"] == str(campaign.id)
    assert data["name"] == campaign.name
    assert len(data["sessions"]) == 1
    assert data["sessions"][0]["campaign_id"] == str(campaign.id)


async def test_an_unknown_campaign_is_a_404_and_an_empty_one_is_not(
    admin_client, campaign
):
    """A group that has recorded nothing is an answer; a group that does not
    exist is an error."""
    missing = await admin_client.get(f"/api/admin/ai/usage/campaigns/{uuid.uuid4()}")
    assert missing.status_code == 404

    empty = await admin_client.get(f"/api/admin/ai/usage/campaigns/{campaign.id}")
    assert empty.status_code == 200
    assert empty.json()["sessions"] == []


async def test_usage_is_admin_only(gm_client):
    """A GM has no use for another group's token counts."""
    resp = await gm_client.get("/api/admin/ai/usage")
    assert resp.status_code == 403


# ── A test's usage counts too, marked as a test (D227) ─────────────────────────


async def _recording_test(db, campaign):
    from app.models.recording_test import RecordingTest

    test = RecordingTest(campaign_id=campaign.id)
    db.add(test)
    await db.flush()
    return test


async def test_a_test_run_is_recorded_with_no_session_id(db, campaign):
    """``process_recording_test`` passes ``recording_test_id`` and
    ``purpose="test"``, never ``session_id`` — the row must still write, and
    the database's own CHECK is what actually enforces the pairing."""
    test = await _recording_test(db, campaign)
    now = datetime.now(timezone.utc)

    row = await record_session_usage(
        db,
        recording_test_id=test.id,
        purpose=USAGE_PURPOSE_TEST,
        campaign_id=campaign.id,
        started_at=now - timedelta(seconds=30),
        finished_at=now,
        status=USAGE_STATUS_SUCCEEDED,
        audio_seconds_submitted=30.0,
        audio_seconds_transcribed=30.0,
        asr_provider="local_whisper",
        asr_seconds=4.0,
    )

    assert row is not None
    assert row.session_id is None
    assert row.recording_test_id == test.id
    assert row.purpose == USAGE_PURPOSE_TEST


async def test_a_session_run_keeps_defaulting_to_the_session_purpose(
    db, campaign, ready_audio_session
):
    """Every existing caller passes only ``session_id`` — ``purpose`` must
    still default to ``session`` without every call site being touched."""
    now = datetime.now(timezone.utc)
    row = await record_session_usage(
        db,
        session_id=ready_audio_session.id,
        campaign_id=campaign.id,
        started_at=now - timedelta(minutes=5),
        finished_at=now,
        status=USAGE_STATUS_SUCCEEDED,
    )

    assert row is not None
    assert row.purpose == USAGE_PURPOSE_SESSION
    assert row.recording_test_id is None


async def test_serialise_usage_row_never_stringifies_a_null_session_id(db, campaign):
    """The bug this migration exists to prevent: ``str(None)`` reads as the
    four-character string ``"None"``, not as absent."""
    test = await _recording_test(db, campaign)
    now = datetime.now(timezone.utc)
    row = await record_session_usage(
        db,
        recording_test_id=test.id,
        purpose=USAGE_PURPOSE_TEST,
        campaign_id=campaign.id,
        started_at=now - timedelta(seconds=30),
        finished_at=now,
        status=USAGE_STATUS_SUCCEEDED,
    )

    serialised = serialise_usage_row(row)
    assert serialised["session_id"] is None
    assert serialised["purpose"] == USAGE_PURPOSE_TEST
    assert serialised["recording_test_id"] == str(test.id)


async def test_the_admin_usage_report_survives_and_counts_a_test_row(
    db, admin_client, campaign, ready_audio_session
):
    """Every reader of ``session_usage`` must survive a NULL ``session_id``,
    and a test still lands in the totals like any other run."""
    now = datetime.now(timezone.utc)
    db.add(_seed(ready_audio_session, campaign, started_at=now))
    test = await _recording_test(db, campaign)
    db.add(
        SessionUsage(
            session_id=None,
            recording_test_id=test.id,
            purpose=USAGE_PURPOSE_TEST,
            campaign_id=campaign.id,
            started_at=now,
            finished_at=now + timedelta(seconds=30),
            wall_clock_seconds=30.0,
            status=USAGE_STATUS_SUCCEEDED,
            audio_seconds_submitted=30.0,
            audio_seconds_transcribed=30.0,
            asr_provider="local_whisper",
            asr_seconds=4.0,
        )
    )
    await db.flush()

    resp = await admin_client.get("/api/admin/ai/usage?days=30")
    assert resp.status_code == 200
    data = resp.json()

    # Both rows counted — the campaign rollup does not drop the test row.
    assert len(data["sessions"]) == 2
    assert data["campaigns"][0]["sessions"] == 2

    by_purpose = {row["purpose"]: row for row in data["sessions"]}
    assert by_purpose["test"]["session_id"] is None
    assert by_purpose["session"]["session_id"] == str(ready_audio_session.id)

    # The single-campaign endpoint reads the same rows and does not choke
    # on the NULL session_id either.
    resp = await admin_client.get(f"/api/admin/ai/usage/campaigns/{campaign.id}")
    assert resp.status_code == 200
    campaign_data = resp.json()
    assert len(campaign_data["sessions"]) == 2


# ── Which adapter actually ran, and what that costs (#502) ────────────────────
#
# The bug the next few are here for. "Detect from the URL" is the default in
# Admin → Bot Settings, so an operator who pasted a Groq endpoint and left the
# select alone stored an *empty* provider string — and the empty string is in
# SELF_HOSTED_ASR, so a metered run was filed as free compute on the one page
# an operator reads to decide whether they can afford a managed tier. Nothing
# broke loudly; the number was simply wrong, in the reassuring direction.


def _whisper(url: str, *, provider: str = "", model: str = "") -> WhisperConfig:
    """A real WhisperConfig — the sniffed default unless told otherwise."""
    return WhisperConfig(endpoint_url=url, api_key="k", provider=provider, model=model)


def test_a_sniffed_managed_endpoint_resolves_to_the_adapter_that_will_run():
    """No provider configured, a Groq URL: the row must say ``openai``.

    And the *model* must be the one that will actually be requested. Groq's
    per-host default fills a blank field, so the invoice is for
    ``whisper-large-v3-turbo`` while the stored config says "".
    """
    provider, model, host = resolve_asr_identity(
        _whisper("https://api.groq.com/openai/v1")
    )

    assert (provider, model, host) == (
        "openai",
        "whisper-large-v3-turbo",
        "api.groq.com",
    )


def test_a_sniffed_bundled_endpoint_still_resolves_to_the_bundled_adapter():
    """The upgrade half of the same claim: nothing changes for a self-hoster.

    A URL that is not one of the two managed hosts is the bundled server, which
    is what an unset provider has always meant. Nothing has probed this
    endpoint, so there is no model to report and ``None`` is the honest answer
    — see the discovery tests below for the case where there is one.
    """
    provider, model, host = resolve_asr_identity(_whisper("http://whisper.lan:9000"))

    assert (provider, model, host) == ("local_whisper", None, "whisper.lan:9000")


# ── The model the server reports for itself (#508) ────────────────────────────
#
# Real runs through the bundled server wrote ``asr_provider=local_whisper``,
# ``asr_endpoint_host=10.3.0.28:8091`` and an *empty* ``asr_model``, because the
# bundled adapter takes no model parameter: the server loads one at startup and
# names it in ``/health``. So the one column that answers "did the recap get
# worse because somebody moved the box to a smaller model" was blank on exactly
# the deployments where the model changes without a setting being edited.


_BUNDLED_HEALTH = {
    "status": "ok",
    "device": "cuda",
    "model": "large-v3-turbo",
    "model_loaded": True,
    "api_version": 2,
    "capabilities": {
        "word_timestamps": True,
        "initial_prompt": True,
        "concurrency_limit": 1,
    },
}


def _health_client(body, status_code=200):
    """An ``httpx.AsyncClient`` factory that answers ``/health`` with *body*."""

    def _handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/health")
        return httpx.Response(status_code, json=body)

    class _Mocked(_REAL_ASYNC_CLIENT):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(_handler)
            super().__init__(*args, **kwargs)

    return _Mocked


@pytest.mark.real_asr_probe
async def test_a_probed_bundled_server_records_the_model_it_reports():
    """The fix for #508, through the discovery path rather than around it.

    ``resolve_asr_identity`` reads the *last probed answer* — a dictionary
    lookup, not a request — so a caller that resolves identity after something
    has asked the endpoint gets the model, and the hot path pays nothing.
    """
    from app.providers.asr import probe_local_whisper_capabilities

    with patch("httpx.AsyncClient", _health_client(_BUNDLED_HEALTH)):
        caps = await probe_local_whisper_capabilities("http://whisper.lan:9000")
    assert caps.model == "large-v3-turbo"

    provider, model, host = resolve_asr_identity(_whisper("http://whisper.lan:9000"))

    assert (provider, model, host) == (
        "local_whisper",
        "large-v3-turbo",
        "whisper.lan:9000",
    )


@pytest.mark.real_asr_probe
async def test_a_configured_model_still_wins_over_the_reported_one():
    """An operator who typed a model meant it.

    The bundled server has no field to send it to, but the string is what the
    operator believes is running, and a telemetry column that silently replaced
    it would hide the disagreement rather than record it.
    """
    from app.providers.asr import probe_local_whisper_capabilities

    with patch("httpx.AsyncClient", _health_client(_BUNDLED_HEALTH)):
        await probe_local_whisper_capabilities("http://whisper.lan:9000")

    _, model, _ = resolve_asr_identity(
        _whisper("http://whisper.lan:9000", model="distil-large-v3")
    )

    assert model == "distil-large-v3"


@pytest.mark.real_asr_probe
async def test_an_endpoint_that_will_not_answer_records_no_model_at_all():
    """Unknown stays ``None``. A server that did not respond has told us
    nothing, and ``""`` would read as "asked, and it has no model"."""
    from app.providers.asr import probe_local_whisper_capabilities

    def _refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    class _Mocked(_REAL_ASYNC_CLIENT):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(_refused)
            super().__init__(*args, **kwargs)

    with patch("httpx.AsyncClient", _Mocked):
        caps = await probe_local_whisper_capabilities("http://whisper.lan:9000")
    assert caps.model is None

    _, model, _ = resolve_asr_identity(_whisper("http://whisper.lan:9000"))

    assert model is None


@pytest.mark.real_asr_probe
async def test_a_v1_server_reports_its_model_too():
    """The pre-#352 build declares no capabilities and still names its model,
    so a self-hoster who has not updated their image is not the one deployment
    left with a blank column."""
    from app.providers.asr import probe_local_whisper_capabilities

    v1 = {"status": "ok", "device": "cpu", "model": "small", "model_loaded": True}
    with patch("httpx.AsyncClient", _health_client(v1)):
        caps = await probe_local_whisper_capabilities("http://whisper.lan:9000")
    assert caps.word_timestamps is False, "v1 must stay pessimistic about words"

    _, model, _ = resolve_asr_identity(_whisper("http://whisper.lan:9000"))

    assert model == "small"


@pytest.mark.real_asr_probe
async def test_a_reported_model_is_stored_and_still_priced_as_compute(
    db, campaign, ready_audio_session
):
    """End to end for #508: the row now names a model, and naming one must not
    turn a self-hosted run into a priced one. The rate table is keyed on
    (host, model), so a model id appearing where there was none is exactly the
    change that could put a dollar figure on somebody's own GPU."""
    from app.providers.asr import probe_local_whisper_capabilities

    with patch("httpx.AsyncClient", _health_client(_BUNDLED_HEALTH)):
        await probe_local_whisper_capabilities("http://whisper.lan:9000")

    asr_provider, asr_model, asr_host = resolve_asr_identity(
        _whisper("http://whisper.lan:9000")
    )
    now = datetime.now(timezone.utc)

    row = await record_session_usage(
        db,
        session_id=ready_audio_session.id,
        campaign_id=campaign.id,
        started_at=now - timedelta(minutes=20),
        finished_at=now,
        status=USAGE_STATUS_SUCCEEDED,
        audio_seconds_submitted=7_200.0,
        audio_seconds_transcribed=3_600.0,
        asr_provider=asr_provider,
        asr_model=asr_model,
        asr_endpoint_host=asr_host,
        asr_seconds=1_800.0,
        llm_provider="ollama",
        llm_model="qwen3.5",
        llm_endpoint_host="llm.lan:11434",
    )

    assert row is not None
    assert row.asr_model == "large-v3-turbo"
    assert row.asr_cost_usd is None
    assert serialise_usage_row(row)["asr_model"] == "large-v3-turbo"
    assert serialise_usage_row(row)["self_hosted"] is True


def test_the_llm_fallback_names_the_adapter_rather_than_the_configured_string():
    """Only ever used by a run that died before its first LLM call — which is
    exactly the run worth being right about, because ASR has already been paid
    for by the time most failures happen."""
    sniffed = resolve_llm_identity(
        LLMConfig(endpoint_url=_ANTHROPIC_URL, api_key="k", model="claude-opus-5")
    )
    assert sniffed == ("anthropic", "claude-opus-5", "api.anthropic.com")

    # An operator who pinned the provider gets the same answer, which is the
    # point: resolution is the single source of the name either way.
    pinned = resolve_llm_identity(
        LLMConfig(
            endpoint_url="https://llm.example.net",
            api_key="k",
            model="qwen3-30b",
            provider="llamacpp",
        )
    )
    assert pinned == ("llamacpp", "qwen3-30b", "llm.example.net")


def test_an_unresolvable_provider_keeps_the_configured_string_rather_than_raising():
    """A typo'd provider name is a misconfiguration the run itself reports far
    better than telemetry could. Recording what the operator typed names the
    typo; raising here would lose the whole usage row to it."""
    provider, model, host = resolve_asr_identity(
        _whisper("https://api.groq.com/openai/v1", provider="grock")
    )

    assert (provider, model, host) == ("grock", None, "api.groq.com")


async def test_a_sniffed_managed_run_is_recorded_and_priced_as_managed(
    db, campaign, ready_audio_session
):
    """End to end for the bug: the same config that used to write "free
    compute" now writes an adapter, a model, a host and a dollar figure.

    Recorded as a *failure* on purpose. Failed runs are where the configured
    string used to leak through — the meter is empty, so the fallback is all
    there is — and a run that transcribed an hour before falling over has been
    billed for that hour.
    """
    asr_provider, asr_model, asr_host = resolve_asr_identity(
        _whisper("https://api.groq.com/openai/v1")
    )
    llm_provider, llm_model, llm_host = resolve_llm_identity(
        LLMConfig(endpoint_url=_ANTHROPIC_URL, api_key="k", model="claude-opus-5")
    )
    now = datetime.now(timezone.utc)

    row = await record_session_usage(
        db,
        session_id=ready_audio_session.id,
        campaign_id=campaign.id,
        started_at=now - timedelta(minutes=20),
        finished_at=now,
        status=USAGE_STATUS_FAILED,
        audio_seconds_submitted=7_200.0,
        audio_seconds_transcribed=3_600.0,
        asr_provider=asr_provider,
        asr_model=asr_model,
        asr_endpoint_host=asr_host,
        asr_seconds=300.0,
        llm_provider=llm_provider,
        llm_model=llm_model,
        llm_endpoint_host=llm_host,
    )

    assert row is not None
    assert row.asr_provider == "openai"
    assert row.asr_model == "whisper-large-v3-turbo"
    assert row.asr_endpoint_host == "api.groq.com"
    # One hour of audio actually sent, at Groq's $0.04/hr. A floor, not a
    # ceiling — see ai_pricing.GROQ_MINIMUM_BILLED_SECONDS.
    assert row.asr_cost_usd == Decimal("0.040000")
    assert row.pricing_as_of == ai_pricing.PRICING_AS_OF
    assert serialise_usage_row(row)["self_hosted"] is False


async def test_a_sniffed_bundled_run_is_still_reported_as_compute_time(
    db, campaign, ready_audio_session
):
    """The other side of the same fix, and the one that must not regress: a
    self-hoster's run has no dollar figure and is not pretended to have one."""
    asr_provider, asr_model, asr_host = resolve_asr_identity(
        _whisper("http://whisper.lan:9000")
    )
    llm_provider, llm_model, llm_host = resolve_llm_identity(
        LLMConfig(endpoint_url="http://llm.lan:8080", api_key="", model="qwen3-30b")
    )
    now = datetime.now(timezone.utc)

    row = await record_session_usage(
        db,
        session_id=ready_audio_session.id,
        campaign_id=campaign.id,
        started_at=now - timedelta(minutes=20),
        finished_at=now,
        status=USAGE_STATUS_SUCCEEDED,
        audio_seconds_submitted=7_200.0,
        audio_seconds_transcribed=3_600.0,
        asr_provider=asr_provider,
        asr_model=asr_model,
        asr_endpoint_host=asr_host,
        asr_seconds=1_800.0,
        llm_provider=llm_provider,
        llm_model=llm_model,
        llm_endpoint_host=llm_host,
    )

    assert row is not None
    assert row.asr_provider == "local_whisper"
    assert row.llm_provider == "llamacpp"
    assert (row.asr_cost_usd, row.llm_cost_usd, row.pricing_as_of) == (None, None, None)
    assert serialise_usage_row(row)["self_hosted"] is True


# ── Managed ASR has a price now (#502) ────────────────────────────────────────


@pytest.mark.parametrize(
    ("host", "model", "expected"),
    [
        # One hour transcribed, so the figure is the hourly rate itself.
        ("api.openai.com", "whisper-1", Decimal("0.360000")),
        ("api.openai.com", "gpt-4o-transcribe", Decimal("0.360000")),
        # Half the price of the model whose id it extends. Exact matching would
        # miss a dated snapshot of it and a shortest-prefix match would bill it
        # at double.
        ("api.openai.com", "gpt-4o-mini-transcribe", Decimal("0.180000")),
        ("api.groq.com", "whisper-large-v3-turbo", Decimal("0.040000")),
        # A host alone is not a rate, and neither is a model alone. The same
        # adapter serves both of these hosts and a self-hosted server besides,
        # which is why the old provider-name key could never have worked.
        ("api.groq.com", "whisper-1", None),
        ("gateway.example.net", "whisper-1", None),
        ("api.openai.com", "some-model-published-next-year", None),
    ],
)
def test_managed_asr_is_priced_by_host_and_model(host, model, expected):
    cost = ai_pricing.estimate_asr_cost(
        provider="openai",
        host=host,
        model=model,
        audio_seconds_transcribed=3_600.0,
    )
    assert cost == expected


def test_a_self_hosted_adapter_is_never_priced_whatever_its_url_says():
    """Checked before the host, deliberately. A bundled server reached through
    a proxy whose hostname resembles a vendor's must not be billed at that
    vendor's rate — the adapter that ran is the fact that settles it."""
    assert (
        ai_pricing.estimate_asr_cost(
            provider="local_whisper",
            host="api.openai.com",
            model="whisper-1",
            audio_seconds_transcribed=3_600.0,
        )
        is None
    )


def test_managed_asr_pricing_reaches_the_row_through_estimate_costs():
    """The columns are read by name off the row, so a rename that missed one
    would silently stop pricing rather than fail."""
    asr, _llm, _is_estimate, as_of = ai_pricing.estimate_costs(
        _row(
            asr_provider="openai",
            asr_endpoint_host="api.openai.com",
            asr_model="gpt-4o-mini-transcribe",
            audio_seconds_transcribed=1_800.0,
        )
    )

    assert asr == Decimal("0.090000")  # half an hour at $0.18/hr
    assert as_of == ai_pricing.PRICING_AS_OF


# ── The models the docs recommend now have rates (#502) ───────────────────────


def test_the_model_operations_recommends_finally_prices():
    """OPERATIONS.md's Anthropic example is ``claude-opus-5`` and the rate table
    had never heard of it, so following the documentation produced a usage page
    with no costs on it at all."""
    cost = ai_pricing.estimate_llm_cost(
        provider="anthropic",
        model="claude-opus-5-20260201",
        prompt_tokens=1_000_000,
        completion_tokens=200_000,
        cached_tokens=500_000,
    )
    # $5.00 uncached input + $0.25 cache reads + $5.00 output. Anthropic's
    # input_tokens excludes the cached prefix, so the two add.
    assert cost == Decimal("10.250000")


@pytest.mark.parametrize(
    ("model", "rates"),
    [
        ("claude-sonnet-5", ("2.00", "10.00", "0.20")),
        ("claude-opus-5", ("5.00", "25.00", "0.50")),
        ("claude-fable-5", ("10.00", "50.00", "1.00")),
        ("claude-sonnet-4-6", ("3.00", "15.00", "0.30")),
    ],
)
def test_the_claude_5_family_is_in_the_table(model, rates):
    found = ai_pricing.lookup_token_rates("anthropic", f"{model}-20260201")
    assert found is not None
    assert (
        str(found.input_per_mtok),
        str(found.output_per_mtok),
        str(found.cached_input_per_mtok),
    ) == rates


def test_the_claude_5_ids_do_not_collide_with_the_4_family():
    """``claude-sonnet-4`` is the start of ``claude-sonnet-4-5``, and the ``5`` in
    each of the other two means something different."""
    five = ai_pricing.lookup_token_rates("anthropic", "claude-sonnet-5-20260201")
    four_five = ai_pricing.lookup_token_rates("anthropic", "claude-sonnet-4-5-20251001")
    four = ai_pricing.lookup_token_rates("anthropic", "claude-sonnet-4-20250514")

    assert five.input_per_mtok == Decimal("2.00")
    assert four_five.input_per_mtok == Decimal("3.00")
    assert four.input_per_mtok == Decimal("3.00")


# ── Only the named model gets a model's price (#1711) ─────────────────────────


@pytest.mark.parametrize(
    ("provider", "model"),
    [
        ("anthropic", "claude-opus-5-9"),
        ("anthropic", "claude-opus-5-mini"),
        ("anthropic", "claude-opus-5-2026"),
        ("openai", "gpt-5.5-pro-max"),
        ("openai", "gpt-4o-audio-preview"),
        ("openai", "gpt-4o-2024"),
    ],
)
def test_a_longer_name_is_a_different_model(provider, model):
    assert ai_pricing.lookup_token_rates(provider, model) is None


@pytest.mark.parametrize(
    ("provider", "model", "rates"),
    [
        # Each of these was once priced as the shorter name it starts with.
        ("anthropic", "claude-opus-5-5", ("4.00", "20.00", "0.20")),
        ("anthropic", "claude-sonnet-5-6", ("2.00", "10.00", "0.10")),
        ("anthropic", "claude-fable-5-2", ("8.00", "40.00", "0.20")),
        ("openai", "gpt-5.5-pro", ("30.00", "180.00", "30.00")),
        ("openai", "gpt-5.4-mini", ("0.75", "4.50", "0.075")),
        ("openai", "gpt-4o-2024-08-06", ("2.50", "10.00", "1.25")),
        ("openai", " GPT-6-Luna ", ("0.10", "0.50", "0.01")),
    ],
)
def test_a_model_gets_its_own_price(provider, model, rates):
    found = ai_pricing.lookup_token_rates(provider, model)
    assert found is not None
    assert (
        str(found.input_per_mtok),
        str(found.output_per_mtok),
        str(found.cached_input_per_mtok),
    ) == rates


def test_a_transcription_model_is_matched_by_its_whole_name_too():
    def cost(model):
        return ai_pricing.estimate_asr_cost(
            provider="openai",
            host="api.openai.com",
            model=model,
            audio_seconds_transcribed=3_600.0,
        )

    assert cost("gpt-4o-mini-transcribe") == Decimal("0.180000")
    assert cost("gpt-4o-mini-transcribe-2025-12-15") == Decimal("0.180000")
    assert cost("gpt-4o-transcribe-diarize") == Decimal("0.360000")
    assert cost("gpt-transcribe") == Decimal("0.270000")
    assert cost("gpt-4o-transcribe-next") is None


# ── A long prompt costs more, for the whole request (#1711) ───────────────────


def _cost(provider, model, requests, *, split=True):
    calls = [ai_pricing.TokenCounts(*request) for request in requests]
    return ai_pricing.estimate_llm_cost(
        provider=provider,
        model=model,
        prompt_tokens=sum(call.prompt for call in calls),
        completion_tokens=sum(call.completion for call in calls),
        cached_tokens=sum(call.cached for call in calls),
        requests=calls if split else None,
    )


def test_each_request_is_priced_by_its_own_length():
    # (prompt, completion, cached)
    short, long = (100_000, 10_000, 0), (200_000, 10_000, 0)

    # 100k at $0.10 + 10k at $0.50.
    assert _cost("anthropic", "claude-haiku-5-5", [short]) == Decimal("0.015000")
    # 200k at $0.50 + 10k at $2.50.
    assert _cost("anthropic", "claude-haiku-5-5", [long]) == Decimal("0.125000")
    assert _cost("anthropic", "claude-haiku-5-5", [short, long]) == Decimal("0.140000")


def test_many_short_requests_are_not_a_long_one():
    """Together they are far past the line; no single one is."""
    assert _cost("anthropic", "claude-haiku-5-5", [(60_000, 0, 0)] * 10) == Decimal(
        "0.060000"
    )


def test_cached_tokens_count_towards_the_length_of_a_prompt():
    """Anthropic reports them beside the prompt, OpenAI inside it."""
    # 60k + 60k cached is past 100k: $0.50 and $0.05 per 1M.
    assert _cost("anthropic", "claude-haiku-5-5", [(60_000, 0, 60_000)]) == Decimal(
        "0.033000"
    )
    # 200k, of which 180k cached, is not past 272k: $0.10 and $0.01 per 1M.
    assert _cost("openai", "gpt-6-luna", [(200_000, 0, 180_000)]) == Decimal("0.003800")
    # 300k is, whatever share of it was cached: $0.20 and $0.02 per 1M.
    assert _cost("openai", "gpt-6-luna", [(300_000, 0, 200_000)]) == Decimal("0.024000")


def test_totals_alone_price_only_a_run_that_must_have_been_short():
    assert _cost(
        "anthropic", "claude-haiku-5-5", [(50_000, 0, 0)] * 2, split=False
    ) == Decimal("0.010000")
    # Past the line in total: a long request or several short ones, unknowable.
    assert (
        _cost("anthropic", "claude-haiku-5-5", [(60_000, 0, 0)] * 2, split=False)
        is None
    )
    # A model with one rate never needs the split.
    assert _cost(
        "anthropic", "claude-haiku-4-5", [(600_000, 0, 0)] * 2, split=False
    ) == Decimal("1.200000")


async def test_a_recorded_run_is_priced_request_by_request(
    db, campaign, ready_audio_session
):
    """The row keeps totals, so the split has to come from the meter."""
    meter = UsageMeter()
    for prompt in (90_000, 90_000, 200_000):
        meter.record(
            provider="anthropic",
            model="claude-haiku-5-5",
            usage=Usage(prompt_tokens=prompt, completion_tokens=0),
        )
    now = datetime.now(timezone.utc)

    row = await record_session_usage(
        db,
        session_id=ready_audio_session.id,
        campaign_id=campaign.id,
        started_at=now,
        finished_at=now,
        status=USAGE_STATUS_SUCCEEDED,
        meter=meter,
    )

    # 180k at $0.10 + 200k at $0.50.
    assert row.llm_cost_usd == Decimal("0.118000")


async def test_a_meter_without_its_requests_does_not_price_the_run_at_nothing(
    db, campaign, ready_audio_session
):
    """Totals over the long-prompt line and no split: unknown, not zero."""
    meter = UsageMeter(
        calls=2,
        prompt_tokens=120_000,
        provider="anthropic",
        model="claude-haiku-5-5",
    )
    now = datetime.now(timezone.utc)

    row = await record_session_usage(
        db,
        session_id=ready_audio_session.id,
        campaign_id=campaign.id,
        started_at=now,
        finished_at=now,
        status=USAGE_STATUS_SUCCEEDED,
        meter=meter,
    )

    assert row.llm_cost_usd is None
