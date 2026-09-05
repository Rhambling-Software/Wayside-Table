"""Timeouts are configuration, and the CPU profile is a real one (#353).

Every AI deadline in this product used to be a module constant chosen against
a GPU. That is not a style problem: a five-minute cap on a structured call and
a ten-minute one on an ASR track are budgets a CPU-only deployment cannot meet,
so the self-hoster without a GPU saw *failures*, not slowness, with a recording
already made and nothing naming the cause.

What has to hold:

1. ``ai_timeouts()`` is the only place any of it is resolved, and it resolves
   the same three numbers everywhere.
2. ``cpu`` scales the **defaults**, and never a value the operator wrote down.
3. The Celery task limits are *derived*, not a second set of constants — and on
   the GPU profile they are byte-identical to what shipped before, so this
   change moves nothing for an existing deployment.
4. ``auto`` reads the last preflight, and falls back to ``gpu`` when there has
   not been one.
"""

import pytest

from app import config as config_module
from app.config import (
    AI_PROFILE_AUTO,
    AI_PROFILE_CPU,
    AI_PROFILE_GPU,
    BASE_ASR_TIMEOUT_SECONDS,
    BASE_LLM_PROSE_TIMEOUT_SECONDS,
    BASE_LLM_TIMEOUT_SECONDS,
    CPU_TIMEOUT_MULTIPLIER,
    TASK_TIME_LIMIT_FLOOR_SECONDS,
    TASK_TIME_LIMIT_GRACE_SECONDS,
    Settings,
    ai_timeouts,
    observed_profile,
    resolve_ai_profile,
    set_observed_profile,
)

VALID_SECRET = "0123456789abcdef0123456789abcdef"
VALID_DB_URL = "postgresql+asyncpg://questboard:s3cure-pass@db:5432/questboard"


def _settings(**overrides) -> Settings:
    kwargs = {
        "secret_key": VALID_SECRET,
        "database_url": VALID_DB_URL,
        "database_migrate_url": VALID_DB_URL,
        "oidc_discovery_url": "https://oidc.example.test/.well-known/openid-configuration",
        "oidc_client_id": "client-id",
        "oidc_client_secret": "client-secret",
        "oidc_redirect_uri": "http://localhost:8000/auth/callback",
    }
    kwargs.update(overrides)
    return Settings(**kwargs)


@pytest.fixture(autouse=True)
def _clean_observed_profile():
    """No test may leak a measured profile into the next one.

    ``_observed_profile`` is process state by design — the transports need
    ``auto`` resolved without a database read — which makes it exactly the kind
    of thing that turns one failing test into three.
    """
    before = observed_profile()
    set_observed_profile(None)
    yield
    set_observed_profile(before)


@pytest.fixture
def use_settings(monkeypatch):
    """Swap the module singleton ``ai_timeouts`` reads."""

    def _install(**overrides):
        monkeypatch.setattr(config_module, "settings", _settings(**overrides))

    return _install


# ── The profile itself ────────────────────────────────────────────────────────


def test_default_profile_is_auto_and_resolves_to_gpu(use_settings):
    """An upgrade changes nothing until something measures otherwise."""
    use_settings()

    assert resolve_ai_profile() == AI_PROFILE_GPU
    resolved = ai_timeouts()
    assert resolved.configured_profile == AI_PROFILE_AUTO
    assert resolved.profile == AI_PROFILE_GPU
    assert resolved.llm_seconds == BASE_LLM_TIMEOUT_SECONDS
    assert resolved.prose_seconds == BASE_LLM_PROSE_TIMEOUT_SECONDS
    assert resolved.asr_seconds == BASE_ASR_TIMEOUT_SECONDS


def test_cpu_profile_multiplies_all_three_defaults(use_settings):
    use_settings(ai_profile=AI_PROFILE_CPU)

    resolved = ai_timeouts()

    assert resolved.profile == AI_PROFILE_CPU
    assert resolved.multiplier == CPU_TIMEOUT_MULTIPLIER
    assert resolved.llm_seconds == BASE_LLM_TIMEOUT_SECONDS * CPU_TIMEOUT_MULTIPLIER
    assert (
        resolved.prose_seconds
        == BASE_LLM_PROSE_TIMEOUT_SECONDS * CPU_TIMEOUT_MULTIPLIER
    )
    assert resolved.asr_seconds == BASE_ASR_TIMEOUT_SECONDS * CPU_TIMEOUT_MULTIPLIER


def test_an_explicit_timeout_is_taken_as_written_on_every_profile(use_settings):
    """The multiplier scales defaults, not decisions.

    An operator who measured their endpoint and wrote 900 down means 900.
    Silently sending 5,400 would make the setting mean something other than
    what it says, and would be invisible — a timeout that is too *long* never
    announces itself.
    """
    use_settings(ai_profile=AI_PROFILE_CPU, llm_timeout_seconds=900.0)

    resolved = ai_timeouts()

    assert resolved.llm_seconds == 900.0
    # The ones left alone still scale.
    assert resolved.asr_seconds == BASE_ASR_TIMEOUT_SECONDS * CPU_TIMEOUT_MULTIPLIER


def test_an_unknown_profile_fails_at_boot(use_settings):
    """Not a silent fallback to gpu — that is the CPU box that times out."""
    with pytest.raises(Exception) as exc:
        _settings(ai_profile="turbo")
    assert "QB_AI_PROFILE" in str(exc.value)


@pytest.mark.parametrize(
    "field", ["llm_timeout_seconds", "llm_prose_timeout_seconds", "asr_timeout_seconds"]
)
def test_a_non_positive_timeout_fails_at_boot(field):
    with pytest.raises(Exception) as exc:
        _settings(**{field: 0})
    assert f"QB_{field.upper()}" in str(exc.value)


# ── auto reads the last preflight ─────────────────────────────────────────────


def test_auto_follows_a_cpu_class_preflight(use_settings):
    use_settings(ai_profile=AI_PROFILE_AUTO)
    set_observed_profile(AI_PROFILE_CPU)

    resolved = ai_timeouts()

    assert resolved.configured_profile == AI_PROFILE_AUTO
    assert resolved.profile == AI_PROFILE_CPU
    assert resolved.llm_seconds == BASE_LLM_TIMEOUT_SECONDS * CPU_TIMEOUT_MULTIPLIER


def test_a_pinned_profile_ignores_what_the_preflight_measured(use_settings):
    """Pinning is an override, or it is nothing."""
    use_settings(ai_profile=AI_PROFILE_GPU)
    set_observed_profile(AI_PROFILE_CPU)

    assert ai_timeouts().profile == AI_PROFILE_GPU


def test_a_nonsense_observed_profile_is_discarded(use_settings):
    """The stored record is data from an older release's schema, one day."""
    use_settings(ai_profile=AI_PROFILE_AUTO)
    set_observed_profile("workstation")  # a *band*, not a timeout profile

    assert observed_profile() is None
    assert ai_timeouts().profile == AI_PROFILE_GPU


# ── The Celery limits are derived ─────────────────────────────────────────────


def test_gpu_task_limits_are_exactly_what_shipped_before(use_settings):
    """6 h and 6 h 10 m — the numbers #398 chose, now arrived at rather than
    written down. If this moves, an existing deployment's behaviour moved."""
    use_settings()

    resolved = ai_timeouts()

    assert resolved.task_soft_time_limit_seconds == 6 * 3600
    assert resolved.task_time_limit_seconds == 6 * 3600 + 600


def test_cpu_task_limits_scale_with_the_timeouts(use_settings):
    use_settings(ai_profile=AI_PROFILE_CPU)

    resolved = ai_timeouts()

    assert resolved.task_soft_time_limit_seconds == int(
        TASK_TIME_LIMIT_FLOOR_SECONDS * CPU_TIMEOUT_MULTIPLIER
    )
    assert (
        resolved.task_time_limit_seconds
        == resolved.task_soft_time_limit_seconds + TASK_TIME_LIMIT_GRACE_SECONDS
    )


def test_the_task_limit_always_exceeds_the_longest_provider_call(use_settings):
    """The invariant the derivation exists for.

    A limit shorter than the calls the task is allowed to make kills a run that
    was working exactly as intended, and the GM sees a session that failed for
    no reason.
    """
    use_settings(ai_profile=AI_PROFILE_CPU, asr_timeout_seconds=20_000.0)

    resolved = ai_timeouts()

    assert resolved.task_soft_time_limit_seconds > resolved.asr_seconds
    assert resolved.task_soft_time_limit_seconds > resolved.prose_seconds


def test_a_shortened_timeout_cannot_shrink_the_pathology_bound(use_settings):
    """The floor is about a stuck worker, not about speed."""
    use_settings(
        llm_timeout_seconds=5.0, llm_prose_timeout_seconds=5.0, asr_timeout_seconds=5.0
    )

    assert ai_timeouts().task_soft_time_limit_seconds == TASK_TIME_LIMIT_FLOOR_SECONDS


def test_celery_reads_its_limits_from_the_derivation():
    """Not a second set of constants living beside the first."""
    from app.tasks.celery_app import celery_app

    expected = ai_timeouts()
    assert celery_app.conf.task_soft_time_limit == expected.task_soft_time_limit_seconds
    assert celery_app.conf.task_time_limit == expected.task_time_limit_seconds


# ── The short timeouts scale too ──────────────────────────────────────────────


def test_short_timeouts_scale_with_the_profile(use_settings):
    """The admin's "test connection" and the monthly canary.

    Neither is worth its own setting, and both were fixed at under a minute —
    which on a CPU deployment means they can only ever report failure. A health
    check that is always red is a health check nobody reads.
    """
    use_settings(ai_profile=AI_PROFILE_CPU)

    assert ai_timeouts().scaled(30.0) == 30.0 * CPU_TIMEOUT_MULTIPLIER

    use_settings(ai_profile=AI_PROFILE_GPU)
    assert ai_timeouts().scaled(30.0) == 30.0
