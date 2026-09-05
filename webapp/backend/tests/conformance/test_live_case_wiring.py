"""What ``--live`` actually points at (#502).

The live ASR case used to construct ``LocalWhisperProvider`` outright, which
made the managed adapter the one part of the contract live mode could never
reach: OpenAI and Groq were only ever checked against a fake built from their
documentation, and "is that documentation still accurate" is the single
question a live run exists to answer.

That is not a property of an adapter, so it is not a conformance case — none of
the fifteen cases in this package change. It is a property of the *harness*,
and the way it fails is silently: a run that sets ``QB_CONFORMANCE_ASR_URL`` to
a Groq endpoint and gets the bundled adapter pointed at it produces a wall of
plausible errors, or worse, passes against the wrong wire shape. So it is
asserted here, in the ordinary suite, where nobody has to remember to run it.

These take no ``asr_case`` or ``llm_case`` fixture, so ``pytest_generate_tests``
leaves them alone and they run once, without ``--live`` and without a network:
``provider()`` resolves an adapter object and makes no request.
"""

from __future__ import annotations

import pytest

from app.providers import LocalWhisperProvider, OpenAiCompatibleAsrProvider
from tests.conformance.cases import (
    ENV_API_KEY,
    ENV_ASR_MODEL,
    ENV_ASR_PROVIDER,
    ENV_ASR_URL,
    LiveWhisperCase,
)


def _env(monkeypatch, **values) -> None:
    for name in (ENV_ASR_URL, ENV_ASR_PROVIDER, ENV_ASR_MODEL, ENV_API_KEY):
        monkeypatch.delenv(name, raising=False)
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def test_the_live_asr_case_reaches_the_managed_adapter(monkeypatch):
    """The whole point of the change: a Groq URL and a model, and live mode
    drives the OpenAI-compatible adapter with them."""
    _env(
        monkeypatch,
        **{
            ENV_ASR_URL: "https://api.groq.com/openai/v1",
            ENV_ASR_PROVIDER: "openai",
            ENV_ASR_MODEL: "whisper-large-v3-turbo",
            ENV_API_KEY: "gsk-not-a-real-key",
        },
    )

    provider = LiveWhisperCase().provider()

    assert isinstance(provider, OpenAiCompatibleAsrProvider)
    assert provider.capabilities.name == "openai"
    assert provider.resolve_model() == "whisper-large-v3-turbo"
    assert provider.api_key == "gsk-not-a-real-key"


@pytest.mark.parametrize("name", ["", "local", "local_whisper"])
def test_the_bundled_server_is_still_what_an_unset_or_local_provider_means(
    monkeypatch, name
):
    """Unset sniffs the URL, which is the bundled server for anything that is
    not one of the two managed hosts — the same default the pipeline has. The
    two spellings of "the bundled one" are accepted because this is a variable
    typed into a shell."""
    _env(
        monkeypatch, **{ENV_ASR_URL: "http://whisper.lan:9000", ENV_ASR_PROVIDER: name}
    )

    assert isinstance(LiveWhisperCase().provider(), LocalWhisperProvider)


def test_a_managed_host_is_sniffed_from_the_url_with_no_provider_set(monkeypatch):
    """The migration path the registry documents, exercised here too: a URL
    whose host is unambiguous does not need the variable."""
    _env(monkeypatch, **{ENV_ASR_URL: "https://api.openai.com/v1"})

    provider = LiveWhisperCase().provider()

    assert isinstance(provider, OpenAiCompatibleAsrProvider)
    # Blank model, known host: the per-host default is what would be requested.
    assert provider.resolve_model() == "whisper-1"


def test_a_missing_url_skips_naming_the_variable(monkeypatch):
    """Unchanged behaviour, and the rule the whole suite is built on: a live run
    that silently tested nothing is the outcome worth designing against."""
    _env(monkeypatch)

    with pytest.raises(pytest.skip.Exception, match=ENV_ASR_URL):
        LiveWhisperCase().provider()


def test_a_gateway_with_no_model_skips_rather_than_failing_mid_suite(monkeypatch):
    """An OpenAI-compatible server on a custom domain has no default model and
    cannot be given one by guessing. That is a missing variable, and a missing
    variable is a named skip — not a ProviderError from inside whichever case
    happened to submit audio first."""
    _env(
        monkeypatch,
        **{
            ENV_ASR_URL: "https://gw.example.net/v1",
            ENV_ASR_PROVIDER: "openai",
        },
    )

    with pytest.raises(pytest.skip.Exception, match=ENV_ASR_MODEL):
        LiveWhisperCase().provider()
