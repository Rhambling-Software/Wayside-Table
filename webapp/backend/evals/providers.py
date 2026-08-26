"""Beat-extraction providers for the eval harness.

Both providers expose the same two async methods — ``get_beats`` and
``compose`` — so ``runner.py`` never has to ask "which provider is this" to
decide what to do next; see each method's docstring for how the "no
compose model available" and "no stub beats for this fixture" cases are
signalled through the interface itself rather than through provider-type
checks.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol


class NoStubBeatsError(RuntimeError):
    """Raised by ``StubProvider`` when a fixture carries no ``stub_beats``.

    This is the private fixture's case: real per-session data has no
    hand-authored canned beat list, and the runner must skip it cleanly
    rather than crash or silently score an empty run. Only ``StubProvider``
    can raise this — ``LiveProvider`` never does — so the runner can catch
    it without branching on provider type.
    """


class ProviderError(RuntimeError):
    """Raised for a provider misconfiguration (e.g. ``--provider live`` with
    no endpoint configured)."""


class EvalProvider(Protocol):
    """The interface ``runner.py`` codes against, regardless of provider."""

    name: str

    @property
    def model_name(self) -> str: ...

    async def get_beats(
        self, prompt: str, *, window_index: int, total_windows: int
    ) -> list[dict]: ...

    async def compose(self, prompt: str) -> str | None: ...


@dataclass
class StubProvider:
    """Deterministic, no network: returns a fixture's canned ``stub_beats`` verbatim.

    This is what CI runs. The prompt argument is accepted (and ignored) only
    so the interface matches ``LiveProvider``'s — the stub never reads it.
    """

    stub_beats: tuple[dict, ...] | None
    name: str = "stub"

    def __post_init__(self) -> None:
        self._served = False

    @property
    def model_name(self) -> str:
        return "stub"

    async def get_beats(
        self, prompt: str, *, window_index: int, total_windows: int
    ) -> list[dict]:
        if self.stub_beats is None:
            raise NoStubBeatsError(
                "fixture has no 'stub_beats' — nothing for the stub provider "
                "to return (this is expected for the private, real-session "
                "fixture; see README.md)"
            )
        if window_index > 0 or self._served:
            # The canned list already represents the whole session's beats;
            # only hand it back once so a fixture split into several windows
            # is not duplicated.
            return []
        self._served = True
        return list(self.stub_beats)

    async def compose(self, prompt: str) -> str | None:
        # The stub has no model to write prose with. Returning None tells the
        # runner to fall back to scoring the validated beat rendering
        # instead — see README.md's "what the stub actually scores" section.
        return None


@dataclass
class LiveProvider:
    """Calls the real LLM: ``beat_service.extract_beats`` for beats, and the
    same dispatcher the app's compose step uses for prose.
    """

    endpoint_url: str
    api_key: str
    model: str
    context_tokens: int | None = None
    name: str = "live"

    @property
    def model_name(self) -> str:
        return self.model

    @classmethod
    def from_env(cls) -> "LiveProvider":
        endpoint_url = os.environ.get("QB_EVAL_ENDPOINT")
        if not endpoint_url:
            raise ProviderError(
                "--provider live requires QB_EVAL_ENDPOINT to be set "
                "(also see QB_EVAL_API_KEY, QB_EVAL_MODEL, QB_EVAL_CONTEXT_TOKENS)"
            )
        model = os.environ.get("QB_EVAL_MODEL", "")
        api_key = os.environ.get("QB_EVAL_API_KEY", "")
        raw_context = os.environ.get("QB_EVAL_CONTEXT_TOKENS")
        context_tokens = int(raw_context) if raw_context else None
        return cls(
            endpoint_url=endpoint_url,
            api_key=api_key,
            model=model,
            context_tokens=context_tokens,
        )

    async def get_beats(
        self, prompt: str, *, window_index: int, total_windows: int
    ) -> list[dict]:
        from app.services import beat_service

        return await beat_service.extract_beats(
            prompt,
            endpoint_url=self.endpoint_url,
            api_key=self.api_key,
            model=self.model,
            context_tokens=self.context_tokens,
        )

    async def compose(self, prompt: str) -> str | None:
        # `_dispatch_prose` is private to audio_service, but it is the single
        # seam that already knows how to route a prose generation to
        # Anthropic / OpenAI / Ollama / llama.cpp by endpoint_url — the whole
        # point of reusing it here is to score the actual compose path the
        # app runs, not a reimplementation of its provider-detection logic.
        from app.services.audio_service import _dispatch_prose
        from app.services.beat_service import COMPOSE_SYSTEM_PROMPT

        return await _dispatch_prose(
            prompt,
            endpoint_url=self.endpoint_url,
            api_key=self.api_key,
            model=self.model,
            system_prompt=COMPOSE_SYSTEM_PROMPT,
            context_tokens=self.context_tokens,
        )
