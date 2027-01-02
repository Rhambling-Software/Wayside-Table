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
from dataclasses import dataclass, replace
from typing import Protocol

from app.providers.llm import DEFAULT_CONTEXT_TOKENS, LLMConfig
from app.services.summary_style import SummaryStyle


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
    style: SummaryStyle

    @property
    def model_name(self) -> str: ...

    async def get_beats(
        self, prompt: str, *, window_index: int, total_windows: int
    ) -> list[dict]: ...

    async def compose(
        self, prompt: str, *, events: int | None = None
    ) -> str | None: ...


@dataclass
class StubProvider:
    """Deterministic, no network: returns a fixture's canned ``stub_beats`` verbatim.

    This is what CI runs. The prompt argument is accepted (and ignored) only
    so the interface matches ``LiveProvider``'s — the stub never reads it.
    """

    stub_beats: tuple[dict, ...] | None
    name: str = "stub"
    style: SummaryStyle = SummaryStyle()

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

    async def compose(self, prompt: str, *, events: int | None = None) -> str | None:
        # The stub has no model to write prose with. Returning None tells the
        # runner to fall back to scoring the validated beat rendering
        # instead — see README.md's "what the stub actually scores" section.
        return None


@dataclass
class LiveProvider:
    """Calls the real LLM: ``beat_service.extract_beats`` for beats, and the
    same dispatcher the app's compose step uses for prose.

    Carries the same :class:`LLMConfig` the app does (#484), so the harness
    cannot end up measuring a target assembled differently from the one
    production uses — including the provider, which the harness previously had
    no way to name and therefore always let be guessed from the URL.
    """

    target: LLMConfig
    name: str = "live"
    # A campaign's length and instructions (#1869), applied as the app applies them.
    style: SummaryStyle = SummaryStyle()

    @property
    def model_name(self) -> str:
        return self.target.model

    @classmethod
    def from_env(cls) -> "LiveProvider":
        endpoint_url = os.environ.get("QB_EVAL_ENDPOINT")
        if not endpoint_url:
            raise ProviderError(
                "--provider live requires QB_EVAL_ENDPOINT to be set "
                "(also see QB_EVAL_API_KEY, QB_EVAL_MODEL, "
                "QB_EVAL_CONTEXT_TOKENS, QB_EVAL_PROVIDER)"
            )
        raw_context = os.environ.get("QB_EVAL_CONTEXT_TOKENS")
        return cls(
            target=LLMConfig(
                endpoint_url=endpoint_url,
                api_key=os.environ.get("QB_EVAL_API_KEY", ""),
                model=os.environ.get("QB_EVAL_MODEL", ""),
                # Resolved here rather than left undeclared: the runner already
                # falls back to this same number for window sizing, and the
                # harness measuring against one window while the request
                # declares another is exactly the mismatch it exists to catch.
                context_tokens=int(raw_context)
                if raw_context
                else DEFAULT_CONTEXT_TOKENS,
                provider=os.environ.get("QB_EVAL_PROVIDER", ""),
            )
        )

    def with_window(self, context_tokens: int) -> "LiveProvider":
        """A copy declaring *context_tokens*, for ``--context-tokens``."""
        return replace(self, target=replace(self.target, context_tokens=context_tokens))

    async def get_beats(
        self, prompt: str, *, window_index: int, total_windows: int
    ) -> list[dict]:
        from app.services import beat_service

        return await beat_service.extract_beats(prompt, target=self.target)

    async def compose(self, prompt: str, *, events: int | None = None) -> str | None:
        # `_dispatch_prose` is private to audio_service, but it is the single
        # seam that already knows how to route a prose generation to
        # Anthropic / OpenAI / Ollama / llama.cpp — the whole point of reusing
        # it here is to score the actual compose path the app runs, not a
        # reimplementation of its provider resolution.
        from app.services.summary_writer import _dispatch_prose
        from app.services.beat_service import COMPOSE_SYSTEM_PROMPT

        return await _dispatch_prose(
            prompt,
            target=self.target,
            system_prompt=self.style.apply(COMPOSE_SYSTEM_PROMPT, events=events),
        )
