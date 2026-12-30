"""The adapters under test, and how each one is driven (#359).

Every conformance test takes an ``asr_case`` or ``llm_case`` and asks it for a
provider, a scripted backend, and — where the assertion needs it — a way to see
what actually reached the wire. Adding a provider to the suite is adding a case
here; no test changes.

## What a case has to answer

The three questions that differ between adapters, and nothing else:

- **give me a provider** (``provider()``)
- **script its backend** (``install()``, and the ``require_*`` guards for cases
  that need a specific status code or a look at the request)
- **what vocabulary did it actually send** (``sent_vocabulary()``)

Anything a case cannot answer *skips with a reason* rather than being quietly
dropped. A live endpoint cannot be told to return a 429, and an in-process
adapter makes no HTTP request at all; both are legitimate, and both should show
up in the report as a named skip so nobody mistakes an untested property for a
tested one.

## Live cases

``--live`` adds a case per provider family built from ``QB_CONFORMANCE_*``. It
*adds* rather than replaces, so a live run also re-proves the suite itself is
intact. When the environment is unset the case still appears and every test on
it skips naming the missing variable — a live run that silently tested nothing
is the outcome worth designing against.

Both live cases resolve their adapter through ``app.providers.registry``, the
way production does: ``QB_CONFORMANCE_ASR_PROVIDER`` / ``QB_CONFORMANCE_ASR_MODEL``
select the ASR one and ``QB_CONFORMANCE_LLM_PROVIDER`` the LLM one, and an
unset provider is sniffed from the URL. Hardwiring an adapter here — which the
ASR case did until #502 — quietly decides that the *other* adapters are only
ever tested against a fake, which is the opposite of what live mode is for.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace

import pytest

from app.providers import (
    AssemblyAiProvider,
    LocalWhisperProvider,
    OpenAiCompatibleAsrProvider,
    StubAsrProvider,
)
from app.providers.asr_openai import AsrModelNotConfigured
from app.providers.llm import LLMConfig
from app.providers.registry import resolve_asr_provider, resolve_llm_provider
from tests.conformance.stubs import (
    AssemblyAiFake,
    LlmFake,
    OpenAiTranscriptionFake,
    WhisperFake,
    install_transport,
)

# ── Environment for --live ────────────────────────────────────────────────────

ENV_ASR_URL = "QB_CONFORMANCE_ASR_URL"
ENV_ASR_PROVIDER = "QB_CONFORMANCE_ASR_PROVIDER"
ENV_ASR_MODEL = "QB_CONFORMANCE_ASR_MODEL"
ENV_LLM_URL = "QB_CONFORMANCE_LLM_URL"
ENV_LLM_MODEL = "QB_CONFORMANCE_LLM_MODEL"
ENV_LLM_PROVIDER = "QB_CONFORMANCE_LLM_PROVIDER"
ENV_API_KEY = "QB_CONFORMANCE_API_KEY"

#: Shell-friendly spellings of the registry's ASR provider names.
#:
#: ``local_whisper`` is the canonical name — it is what Admin → AI models
#: stores and what ``registry.ASR_PROVIDERS`` is keyed on, and passing it works.
#: ``local`` is accepted as well because this is an environment variable typed
#: by hand, and rejecting the obvious spelling with ``UnknownProvider`` teaches
#: nothing. Anything not listed here is passed through unchanged, so a genuine
#: typo still gets the registry's error naming the valid options.
ASR_PROVIDER_ALIASES = {"local": "local_whisper", "whisper": "local_whisper"}

# Hosts that exist only inside the suite. Nothing resolves them: every request
# is answered by an httpx.MockTransport installed for the duration of a test,
# and a test that forgets to install one fails on a connection error rather
# than reaching anything real.
FAKE_WHISPER_URL = "http://whisper.conformance.invalid:9000"
#: A second host for the v1 case. The adapter caches its capability probe per
#: endpoint (#352), and giving the two versions the same URL would make each
#: case's declaration depend on which ran first.
FAKE_WHISPER_V1_URL = "http://whisper-v1.conformance.invalid:9000"
FAKE_OPENAI_ASR_URL = "http://asr.conformance.invalid:9100/v1"
FAKE_ASSEMBLYAI_URL = "http://assemblyai.conformance.invalid"
FAKE_LLM_URL = "http://llm.conformance.invalid:8090"
FAKE_OLLAMA_URL = "http://ollama.conformance.invalid:11434"
FAKE_ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
FAKE_OPENAI_URL = "https://api.openai.com/v1/chat/completions"


# ── ASR ───────────────────────────────────────────────────────────────────────


@dataclass
class AsrCase:
    """One ASR adapter, plus the machinery to drive it deterministically."""

    id: str
    #: Does this adapter make an HTTP request? A ``False`` here is not a
    #: weakness of the adapter — the stub is in-process on purpose — but the
    #: status-mapping cases genuinely do not apply to it, and saying so is
    #: better than pretending they passed.
    speaks_http: bool = True
    live: bool = False

    def provider(self):  # pragma: no cover - overridden
        raise NotImplementedError

    def install(self, monkeypatch, **script) -> WhisperFake | None:
        """Install the scripted backend for the happy path. ``None`` if none."""
        return None

    def sent_vocabulary(self, provider, fake) -> tuple[str, ...] | None:
        """The vocabulary as it reached the provider, or ``None`` if unseen."""
        return None

    def requests_seen(self, provider, fake) -> int:
        """How many *transcription* requests the adapter actually made.

        The "declared limits are enforced client side" case needs this to be
        zero: an adapter that raises *after* uploading 400 MB has satisfied the
        exception type and none of the point.

        A capability probe (#352) is deliberately not counted. It carries no
        audio and happens whether or not the input is refused, so counting it
        would turn "no oversized upload was attempted" into "no packet was
        sent", which is a different and less useful claim.
        """
        return len(fake.transcribe_requests) if fake is not None else 0

    async def resolved_capabilities(self, provider):
        """The adapter's capabilities after any discovery it performs (#352).

        The bundled adapter only knows what it can do once it has asked its
        endpoint, so a case that reads a declaration has to install the scripted
        server first and then resolve. Everything else answers immediately.
        """
        from app.providers.asr import resolve_capabilities

        return await resolve_capabilities(provider)

    def silent(self, monkeypatch):
        """An adapter whose backend returns nothing. ``(provider, fake)``.

        Separate from :meth:`install` because "the backend transcribed silence"
        is not an HTTP concern — an in-process adapter can be silent too — while
        "the backend returned a 429" genuinely is.
        """
        if self.live:
            pytest.skip("live provider: cannot guarantee an empty transcript")
        fake = self.install(monkeypatch, segments=[])
        return self.provider(), fake

    # ── Guards ───────────────────────────────────────────────────────────────

    def require_scripting(self) -> None:
        """Skip when the backend's response cannot be chosen by the test."""
        if self.live:
            pytest.skip(
                "live provider: a real endpoint cannot be told to return a "
                "particular status code or body"
            )
        if not self.speaks_http:
            pytest.skip(
                "in-process adapter: it makes no HTTP request, so HTTP status "
                "mapping does not apply to it"
            )

    def require_capture(self) -> None:
        """Skip when the outgoing request cannot be inspected."""
        if self.live:
            pytest.skip("live provider: the outgoing request is not captured here")


@dataclass
class LocalWhisperCase(AsrCase):
    """The bundled server at its current API version (#352): aligned words."""

    id: str = "local_whisper"
    api_version: int = 2
    endpoint_url: str = FAKE_WHISPER_URL

    def provider(self):
        return LocalWhisperProvider(self.endpoint_url)

    def install(self, monkeypatch, **script) -> WhisperFake:
        script.setdefault("api_version", self.api_version)
        fake = WhisperFake(**script)
        install_transport(monkeypatch, fake.handler)
        return fake

    def sent_vocabulary(self, provider, fake) -> tuple[str, ...] | None:
        requests = fake.transcribe_requests if fake else []
        if not requests:
            return None
        raw = requests[-1].fields.get("initial_prompt")
        if raw is None:
            return ()
        return tuple(term.strip() for term in raw.split(","))


@dataclass
class LocalWhisperV1Case(LocalWhisperCase):
    """The pre-#352 server, which a self-hoster may not have upgraded yet.

    Its own case rather than a variant of the one above, because every property
    in the suite has to hold for it too — and because the two disagree on
    exactly the declarations #352 changed, which is what makes running the whole
    file against both worth doing.
    """

    id: str = "local_whisper_v1"
    api_version: int = 1
    endpoint_url: str = FAKE_WHISPER_V1_URL


@dataclass
class OpenAiAsrCase(AsrCase):
    """The OpenAI-compatible adapter — OpenAI, Groq, or a compatible server.

    The model is given explicitly rather than left to the per-host default,
    because the case's URL is a host that exists only inside this suite. That
    is the configuration a self-hoster running their own OpenAI-compatible
    server has, so it is the one worth putting through all fifteen cases; the
    hosted defaults are covered by ``tests/test_asr_openai.py``.

    There is deliberately **no** case here for a server that omits ``words``.
    That adapter still declares ``word_timestamps=True`` — it is a statement
    about the configuration, which #358 reads before anything runs — while
    marking the individual *result* degraded, and
    ``test_the_word_timestamp_declaration_matches_the_words`` requires a
    provider that declares word timestamps to have measured at least one of
    them. A response with no ``words`` at all fails that, which is right:
    making the fallback a conformance case would assert that the declaration is
    wrong. It is tested where it belongs, as adapter behaviour, in
    ``tests/test_asr_openai.py``.
    """

    id: str = "openai"

    def provider(self):
        return OpenAiCompatibleAsrProvider(
            FAKE_OPENAI_ASR_URL,
            "conformance-key",
            model="whisper-large-v3-turbo",
        )

    def install(self, monkeypatch, **script) -> OpenAiTranscriptionFake:
        fake = OpenAiTranscriptionFake(**script)
        install_transport(monkeypatch, fake.handler)
        return fake

    def sent_vocabulary(self, provider, fake) -> tuple[str, ...] | None:
        request = fake.last_request if fake else None
        if request is None:
            return None
        raw = request.fields.get("prompt")
        if raw is None:
            return ()
        return tuple(term.strip() for term in raw.split(","))

    def silent(self, monkeypatch):
        # Both arrays, not just the segments: this adapter reads ``words``
        # first, so emptying only the segments would still return a transcript.
        fake = self.install(monkeypatch, segments=[], words=[])
        return self.provider(), fake


@dataclass
class AssemblyAiCase(AsrCase):
    """Upload, then ask, then fetch: the one that answers later (#1150)."""

    id: str = "assemblyai"

    def provider(self):
        return AssemblyAiProvider(FAKE_ASSEMBLYAI_URL, "conformance-key")

    def install(self, monkeypatch, **script) -> AssemblyAiFake:
        fake = AssemblyAiFake(**script)
        install_transport(monkeypatch, fake.handler)
        return fake

    def sent_vocabulary(self, provider, fake) -> tuple[str, ...] | None:
        requests = fake.transcribe_requests if fake else []
        if not requests:
            return None
        return tuple(requests[-1].json_body.get("keyterms_prompt", ()))


@dataclass
class StubCase(AsrCase):
    id: str = "stub"
    speaks_http: bool = False
    pending_polls: int = 0

    def provider(self, script=None):
        kwargs = {"pending_polls": self.pending_polls}
        if script is not None:
            kwargs["script"] = script
        return StubAsrProvider(**kwargs)

    def sent_vocabulary(self, provider, fake) -> tuple[str, ...] | None:
        request = provider.last_request
        return request.keyterms if request else None

    def requests_seen(self, provider, fake) -> int:
        return len(provider.requests)

    def silent(self, monkeypatch):
        return self.provider(script=()), None


@dataclass
class LiveWhisperCase(AsrCase):
    """Whichever ASR adapter ``QB_CONFORMANCE_*`` points at, against a real one.

    It used to construct ``LocalWhisperProvider`` outright, which made the
    managed adapter the one part of the contract ``--live`` could never reach
    (#502): the suite proved it against a fake built from the vendors' docs and
    nothing had ever put a real OpenAI or Groq response through it. A live run
    is exactly the tool for "is that documentation still accurate", and it was
    pointed at the one adapter whose server the operator already controls.

    So the provider is resolved the way production resolves it — through
    ``registry.resolve_asr_provider`` — and the environment says which. Unset
    means sniff the URL, the same default and the same visible exit the LLM
    side has had.
    """

    id: str = "live_asr"
    live: bool = True

    def provider(self):
        url = os.environ.get(ENV_ASR_URL, "").strip()
        if not url:
            pytest.skip(f"{ENV_ASR_URL} is not set")
        name = os.environ.get(ENV_ASR_PROVIDER, "").strip().lower()
        provider = resolve_asr_provider(
            url,
            provider=ASR_PROVIDER_ALIASES.get(name, name),
            api_key=os.environ.get(ENV_API_KEY, ""),
            model=os.environ.get(ENV_ASR_MODEL, "").strip(),
        )
        # A named skip rather than a ProviderError from inside the first case
        # that happens to submit audio. The OpenAI-compatible adapter needs a
        # model and only guesses one on the two hosts it knows, so a gateway on
        # a custom domain reaches here with nothing to send — which is a
        # missing variable, and this suite's rule for a missing variable is to
        # skip naming it.
        resolve_model = getattr(provider, "resolve_model", None)
        if resolve_model is not None:
            try:
                resolve_model()
            except AsrModelNotConfigured:
                pytest.skip(
                    f"{ENV_ASR_MODEL} is not set, and "
                    f"{ENV_ASR_URL} is not a host with a default model"
                )
        return provider


def asr_cases(live: bool) -> list[AsrCase]:
    cases: list[AsrCase] = [
        LocalWhisperCase(id="local_whisper"),
        # The same adapter against the server it used to be the only one for.
        LocalWhisperV1Case(id="local_whisper_v1"),
        # The second *real* adapter, and the one that makes this a suite about
        # the contract rather than about the bundled server plus a stub: it
        # measures words on a wholly different wire format, caps its input
        # where the local one declares no limit, and spells vocabulary into a
        # differently-named field. Every branch the contract allows is now
        # taken by something that talks to a network.
        OpenAiAsrCase(id="openai"),
        AssemblyAiCase(),
        StubCase(id="stub"),
        # The same adapter in its asynchronous form. Without it nothing in CI
        # ever exercises a ``poll`` that returns ``None`` first, which is how
        # every managed ASR provider behaves and therefore the half of the
        # contract most likely to rot unnoticed.
        StubCase(id="stub_async", pending_polls=2),
    ]
    if live:
        cases.append(LiveWhisperCase())
    return cases


# ── LLM ───────────────────────────────────────────────────────────────────────


@dataclass
class LlmCase:
    """One LLM adapter: its declarations, and the transport that speaks to it."""

    id: str
    provider_name: str
    endpoint_url: str
    model: str
    api_key: str = "conformance-key"
    live: bool = False

    #: What the transport raises when the provider errors.
    #:
    #: ``RuntimeError`` and not ``ProviderError``, and that is a real gap rather
    #: than an oversight: the four ``_structured_*`` functions in
    #: ``llm_service`` still raise a bare ``RuntimeError`` naming the status
    #: code. The ASR side is typed (``app.providers.errors``); typing the LLM
    #: transports is a change to ``llm_service``, which is out of scope for this
    #: branch. ``ProviderError`` subclasses ``RuntimeError``, so when that
    #: happens this assertion keeps passing and the expectation tightens by
    #: editing this one line.
    error_type: type[BaseException] = RuntimeError

    def provider(self):
        """The provider *object* — declarations only, no transport."""
        return resolve_llm_provider(
            self.endpoint_url,
            provider=self.provider_name,
            model=self.model,
        )

    @property
    def wire(self) -> str:
        """The resolved provider name, which is the wire shape to script."""
        return self.provider().capabilities.name

    def target(self, **overrides) -> LLMConfig:
        """A real :class:`LLMConfig`, never a stand-in for one."""
        config = LLMConfig(
            endpoint_url=self.endpoint_url,
            api_key=self.api_key,
            model=self.model,
            provider=self.provider_name,
        )
        return replace(config, **overrides) if overrides else config

    def install(self, monkeypatch, **script) -> LlmFake:
        fake = LlmFake(provider=self.wire, **script)
        install_transport(monkeypatch, fake.handler)
        return fake

    # ── Guards ───────────────────────────────────────────────────────────────

    def require_scripting(self) -> None:
        if self.live:
            pytest.skip(
                "live provider: a real endpoint cannot be told to stop at "
                "max_tokens or return a 500 on demand"
            )

    def require_free_requests(self) -> None:
        """Skip cases that would send a large or wasteful prompt for real."""
        if self.live:
            pytest.skip(
                "live provider: this case sends a deliberately oversized "
                "prompt, which on a metered endpoint costs money"
            )


@dataclass
class LiveLlmCase(LlmCase):
    id: str = "live_llm"
    provider_name: str = ""
    endpoint_url: str = ""
    model: str = ""
    live: bool = True

    def __post_init__(self) -> None:
        self.provider_name = os.environ.get(ENV_LLM_PROVIDER, "").strip()
        self.endpoint_url = os.environ.get(ENV_LLM_URL, "").strip()
        self.model = os.environ.get(ENV_LLM_MODEL, "").strip()
        self.api_key = os.environ.get(ENV_API_KEY, "")

    def provider(self):
        if not self.endpoint_url:
            pytest.skip(f"{ENV_LLM_URL} is not set")
        return super().provider()

    def target(self, **overrides) -> LLMConfig:
        if not self.endpoint_url:
            pytest.skip(f"{ENV_LLM_URL} is not set")
        return super().target(**overrides)


def llm_cases(live: bool) -> list[LlmCase]:
    cases = [
        LlmCase(
            id="anthropic",
            provider_name="anthropic",
            endpoint_url=FAKE_ANTHROPIC_URL,
            model="claude-haiku-4-5-20251001",
        ),
        LlmCase(
            id="openai",
            provider_name="openai",
            endpoint_url=FAKE_OPENAI_URL,
            model="gpt-4o-mini",
        ),
        LlmCase(
            id="ollama",
            provider_name="ollama",
            endpoint_url=FAKE_OLLAMA_URL,
            model="llama3",
        ),
        LlmCase(
            id="llamacpp",
            provider_name="llamacpp",
            endpoint_url=FAKE_LLM_URL,
            model="qwen3-8b",
        ),
    ]
    if live:
        cases.append(LiveLlmCase())
    return cases


__all__ = [
    "AsrCase",
    "LiveLlmCase",
    "LiveWhisperCase",
    "LlmCase",
    "LocalWhisperCase",
    "LocalWhisperV1Case",
    "OpenAiAsrCase",
    "StubCase",
    "asr_cases",
    "llm_cases",
]
