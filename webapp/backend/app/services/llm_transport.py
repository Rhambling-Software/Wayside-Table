"""The one place that sends a request to an AI provider for text (#1669).

``app.providers`` declares what each provider can do and how it spells a schema
or reports usage; this module does the talking. One function per provider, each
taking the same options, and :func:`send` picks between them. Summaries,
questions, structured answers and the connection test all come through here:
they used to have four copies of each request between them, and a fix to one
copy was regularly missing from the other three (#338, #351, #426).

What a caller does with the reply stays with the caller: whether a cut-off
answer is refused or only marked, and how the call is counted
(``llm_service._check_usage``).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

import httpx

from app import ai_gate
from app.providers.errors import ProviderError
from app.providers.llm import LLMConfig, LlmProvider
from app.providers.registry import openai_model_fields, openai_output_cap
from app.services.guarded_http import ai_client
from app.services.provider_slots import raise_for_rate_limit

log = logging.getLogger(__name__)


# Characters per token. A rough average for English prose with this tokenizer
# family; deliberately on the low side so the estimate errs toward "too big".
# Real counting needs a provider tokenizer, which the provider abstraction
# (#351) will expose — this is good enough to decide whether to chunk.
_CHARS_PER_TOKEN = 3.4


def estimate_tokens(text: str) -> int:
    """Approximate the token count of *text*.

    An estimate, not a measurement. It exists to answer "must this be chunked?",
    where being roughly right and slightly pessimistic beats being exact and
    expensive.
    """
    if not text:
        return 0
    return int(len(text) / _CHARS_PER_TOKEN) + 1


class ContextWindowExceededError(RuntimeError):
    """The endpoint refused the request because the prompt overran its context.

    Raised where a transport's non-200 response body parses as llama.cpp's
    ``exceed_context_size_error`` shape::

        {"error":{"code":400,"message":"...","type":"exceed_context_size_error",
          "n_prompt_tokens":43382,"n_ctx":40960}}

    which is the server's own, measured token count — a real tokenizer, not
    the char-count estimate this module uses everywhere else. The gap between
    the two is the whole reason this exists: a real merged-transcript prompt
    that :func:`estimate_tokens` sized at 27174 tokens was counted by llama.cpp
    at 43382 against a 40960-token window, a 1.6x under-count, because every
    line of a diarized transcript carries a ``[01:12:47] Name (label): ``
    stamp plus short disfluent fragments that this estimator's constant was
    never tuned against.

    A ``RuntimeError`` subclass, deliberately, for the same reason
    :class:`OutputBudgetExhausted` is one: every caller that already writes
    ``except Exception`` or ``except RuntimeError`` around a
    ``generate_structured_text`` call keeps working completely unchanged if it
    ignores this type, and a caller that *can* recover — the three windowing
    callers this shipped with (#614) — catches the type instead of matching
    English prose in a message an operator is free to reword.

    *n_ctx* and *n_prompt_tokens* are the endpoint's own numbers, verbatim from
    the error body. *estimated_tokens* is what :func:`estimate_tokens` said
    about the prompt actually sent (prompt + system prompt), captured here
    because it is the other half of the ratio a caller needs to calibrate
    against this endpoint — see :func:`record_context_ratio`. *provider* is the
    normalised provider name (``"ollama"``, ``"llamacpp"``), not the
    human-readable label each transport's message text uses.

    Deliberately does **not** carry the endpoint URL: a caller that wants to
    calibrate against it already has ``target.endpoint_url`` in scope, and
    duplicating it here would just be one more thing that could disagree with
    the config the caller is about to retry against.
    """

    def __init__(
        self,
        message: str,
        *,
        n_ctx: int,
        n_prompt_tokens: int,
        estimated_tokens: int,
        provider: str = "",
    ) -> None:
        super().__init__(message)
        self.n_ctx = n_ctx
        self.n_prompt_tokens = n_prompt_tokens
        self.estimated_tokens = estimated_tokens
        self.provider = provider


def _parse_context_exceeded_error(body_text: str) -> tuple[int, int] | None:
    """Return ``(n_ctx, n_prompt_tokens)`` when *body_text* is llama.cpp's
    ``exceed_context_size_error``, else ``None``.

    The shape being matched, verbatim from a real rejection (#613)::

        {"error":{"code":400,"message":"...","type":"exceed_context_size_error",
          "n_prompt_tokens":43382,"n_ctx":40960}}

    Deliberately defensive at every step — a malformed body, a body that is
    valid JSON but not an object, an ``error`` that is not an object, a
    ``type`` that is not this one, or ``n_ctx``/``n_prompt_tokens`` that are
    missing or not coercible to ``int`` all return ``None`` rather than raise.
    A 400 of any other shape must still become the plain, unchanged
    ``RuntimeError`` every caller already catches — see
    :func:`_raise_for_status`, which is the only caller of this
    function and treats ``None`` exactly that way.
    """
    try:
        payload = json.loads(body_text)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    error = payload.get("error")
    if not isinstance(error, dict):
        return None
    if error.get("type") != "exceed_context_size_error":
        return None
    try:
        n_ctx = int(error.get("n_ctx"))
        n_prompt_tokens = int(error.get("n_prompt_tokens"))
    except (TypeError, ValueError):
        return None
    return n_ctx, n_prompt_tokens


def _raise_for_status(
    resp: httpx.Response,
    *,
    label: str,
    provider: str,
    prompt: str,
    system_prompt: str,
) -> None:
    """Raise for a non-200 *resp*: :class:`ContextWindowExceededError` when the
    body says the prompt overran the endpoint's context window, else the same
    plain ``RuntimeError`` every transport has always raised. A no-op when
    *resp* is a 200.

    *label* is the exact word each transport's message has always used
    ("Ollama", "llama.cpp") — kept separate from *provider* (the normalised
    ``capabilities.name``, e.g. ``"ollama"``, carried on the raised exception)
    so the generic-shaped-400 message is unchanged, character for character
    (#614: a reworded message is exactly the kind of drive-by "improvement"
    that would silently break a test — or an operator's grep — matching the
    old one for no functional gain).

    Parses the **untruncated** ``resp.text``. Every call site's own
    ``resp.text[:200]`` truncation, kept below for the generic message, exists
    only for a human reading a log line; the ``exceed_context_size_error``
    body only just fits inside 200 characters, so truncating before parsing
    would silently disable recognising the one payload this function exists
    to recognise.
    """
    if resp.status_code == 200:
        return
    # Only the self-hosted servers answer in this shape (#614).
    self_hosted = provider in ("ollama", "llamacpp")
    parsed = _parse_context_exceeded_error(resp.text) if self_hosted else None
    if parsed is not None:
        n_ctx, n_prompt_tokens = parsed
        estimated = estimate_tokens(prompt) + estimate_tokens(system_prompt)
        raise ContextWindowExceededError(
            f"{label} returned {resp.status_code}: the prompt "
            f"({n_prompt_tokens} tokens, counted by the endpoint) exceeds its "
            f"{n_ctx}-token context window (estimated {estimated} tokens here).",
            n_ctx=n_ctx,
            n_prompt_tokens=n_prompt_tokens,
            estimated_tokens=estimated,
            provider=provider,
        )
    raise ProviderError(
        f"{label} returned {resp.status_code}: {resp.text[:200]}",
        provider=provider,
        status_code=resp.status_code,
    )


@dataclass(frozen=True)
class Reply:
    """What a provider answered."""

    #: The text a person would see, stripped. ``""`` when there was none.
    text: str
    #: The whole response, for ``LlmProvider.read_usage``.
    payload: dict
    #: Why the model stopped, in the provider's own word, where it says.
    finish_reason: str | None = None
    #: The model spent tokens on reasoning nobody sees. With no ``text`` this
    #: tells a live model that ran out of budget from a dead endpoint (#232).
    reasoned: bool = False


@dataclass(frozen=True)
class _Ask:
    """One request, as every provider's function takes it."""

    prompt: str
    target: LLMConfig
    provider: LlmProvider
    #: ``None`` sends no system prompt at all (the connection test).
    system: str | None
    #: ``None`` leaves the output cap to the provider, where it allows that.
    max_tokens: int | None
    timeout: float
    json_mode: bool
    json_schema: dict | None
    #: ``False`` asks a reasoning model not to think. ``None`` says nothing.
    think: bool | None
    #: Whether to declare the context window to a provider that takes one.
    declare_window: bool


async def send(
    prompt: str,
    target: LLMConfig,
    *,
    provider: LlmProvider,
    timeout: float,
    system: str | None = None,
    max_tokens: int | None = None,
    json_mode: bool = False,
    json_schema: dict | None = None,
    think: bool | None = None,
    declare_window: bool = True,
) -> Reply:
    """Send one prompt to *target* in *provider*'s dialect.

    *json_mode* asks for a JSON object, held to *json_schema* when there is one,
    with thinking off and, on the self-hosted providers, greedy decoding.

    Raises :class:`ContextWindowExceededError` when the endpoint says the prompt
    is too long, ``ProviderRateLimitError`` when it is throttling us, and
    :class:`ProviderError` for any other refusal. ``ai_gate.AiTurnedOff`` when the
    campaign has turned AI off since this work began.
    """
    await ai_gate.check(target.campaign_id)
    ask = _Ask(
        prompt=prompt,
        target=target,
        provider=provider,
        system=system,
        max_tokens=max_tokens,
        timeout=timeout,
        json_mode=json_mode,
        json_schema=json_schema,
        think=think,
        declare_window=declare_window,
    )
    return await _SENDERS.get(provider.capabilities.name, _llamacpp)(ask)


async def _post(
    ask: _Ask, url: str, body: dict, *, label: str, headers: dict | None = None
) -> dict:
    """The request itself, and a refusal turned into the right error."""
    name = ask.provider.capabilities.name
    async with ai_client(
        timeout=ask.timeout, campaign_address=ask.target.campaign_address
    ) as client:
        resp = await client.post(url, headers=headers or {}, json=body)
    raise_for_rate_limit(resp, provider=name)
    _raise_for_status(
        resp,
        label=label,
        provider=name,
        prompt=ask.prompt,
        system_prompt=ask.system or "",
    )
    return resp.json()


def _text(value) -> str:
    """One text value out of an answer: ``""`` for null or anything that is not
    text, so an odd answer never fails the call it came from (#1628)."""
    return value.strip() if isinstance(value, str) else ""


async def _ollama(ask: _Ask) -> Reply:
    """Ollama's ``/api/generate``."""
    body: dict = {
        "model": ask.target.model or "llama3",
        "prompt": ask.prompt,
        "stream": False,
    }
    if ask.system is not None:
        body["system"] = ask.system
    # Built as one dict and extended, never assigned twice: a plain
    # reassignment silently dropped one of these once.
    options: dict = {}
    if ask.declare_window:
        # Ollama's default context is 2048-4096 tokens and it **silently
        # truncates** anything longer: no error, no warning, a plausible answer
        # built from a fraction of the input. ``num_ctx`` used to be missing, so
        # every Ollama deployment summarised roughly 2-3% of a session while
        # presenting it as the whole thing (#337). Unconditional: a target that
        # declares no window gets the provider's conservative default.
        options["num_ctx"] = ask.provider.capabilities.context_tokens
    if ask.max_tokens is not None:
        # Otherwise the cap is whatever the operator's version ships (#338).
        options["num_predict"] = int(ask.max_tokens)
    if ask.json_mode:
        body["format"] = "json"
        # Greedy decoding, as on llama.cpp (#423) and for the same reason. The
        # llama.cpp change was measured on real hardware; this one was not, as
        # no Ollama was reachable.
        options["temperature"] = 0
        ask.provider.apply_schema(body, ask.json_schema)
    if ask.json_mode or ask.think is False:
        # Without it a reasoning model spends its whole budget in the separate
        # "thinking" field and "response" comes back empty (#232). Ignored by
        # models that don't support it.
        body["think"] = False
    if options:
        body["options"] = options
    data = await _post(
        ask,
        f"{ask.target.endpoint_url.rstrip('/')}/api/generate",
        body,
        label="Ollama",
    )
    return Reply(
        text=_text(data.get("response")),
        payload=data,
        finish_reason=data.get("done_reason"),
        reasoned=bool(data.get("thinking")),
    )


async def _llamacpp(ask: _Ask) -> Reply:
    """llama.cpp's OpenAI-compatible server, and anything proxying it."""
    if not ask.target.model:
        raise RuntimeError("llama.cpp needs a model name. Set it in Admin → AI models.")
    key = ask.target.api_key
    body: dict = {"model": ask.target.model, "messages": _messages(ask)}
    if ask.json_mode or ask.think is False:
        # Reasoning models (such as Qwen3) otherwise spend the entire budget on
        # hidden reasoning_content before writing a character. llama.cpp and
        # vLLM both forward this to the chat template, which turns the think
        # block off for models that honour it and is ignored by the rest. Always
        # safe for structured output, which never benefits from reasoning.
        body["chat_template_kwargs"] = {"enable_thinking": False}
    if ask.json_mode:
        body["response_format"] = {"type": "json_object"}
        # Greedy decoding (#423). llama.cpp's default sampling is tuned for
        # creative writing, and extraction against a fixed schema has one right
        # answer. Measured: three identical beat extractions gave three
        # different bodies, and with temperature 0 five gave five identical
        # ones. End to end that was summary coverage varying 8x between runs of
        # one session. Not sent for prose, where an operator may want variety.
        body["temperature"] = 0
        # Replaces the json_object mode above: llama.cpp compiles the schema
        # into a grammar, so a malformed answer becomes impossible.
        ask.provider.apply_schema(body, ask.json_schema)
    if ask.max_tokens is not None:
        body["max_tokens"] = ask.max_tokens
    data = await _post(
        ask,
        f"{ask.target.endpoint_url.rstrip('/')}/v1/chat/completions",
        body,
        label="llama.cpp",
        headers={"Authorization": f"Bearer {key}"} if key else None,
    )
    return _chat_reply(data, "llama.cpp")


async def _anthropic(ask: _Ask) -> Reply:
    """Anthropic's Messages API."""
    body: dict = {
        "model": ask.target.model or "claude-haiku-4-5-20251001",
        # Anthropic requires a cap; with none asked for, one unlikely to clip a
        # long wiki page.
        "max_tokens": ask.max_tokens if ask.max_tokens is not None else 16384,
        "messages": [{"role": "user", "content": ask.prompt}],
    }
    if ask.system is not None:
        body["system"] = ask.system
    if ask.json_mode:
        # No temperature, for the same reason as on OpenAI (#423): extended
        # thinking requires 1 and refuses anything else.
        #
        # No prefilled "{" either. Claude 4.6 onward answers it with a 400, and
        # that broke every structured feature at once (#339). A caller with a
        # shape gets it enforced; the rest rely on the tolerant parser.
        ask.provider.apply_schema(body, ask.json_schema)
    data = await _post(
        ask,
        ask.target.endpoint_url,
        body,
        label="Anthropic API",
        headers={
            "x-api-key": ask.target.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
    )
    return Reply(
        text="".join(
            block.get("text", "")
            for block in data.get("content", [])
            if block.get("type") == "text"
        ).strip(),
        payload=data,
        finish_reason=data.get("stop_reason"),
    )


async def _openai(ask: _Ask) -> Reply:
    """OpenAI's Chat Completions, and gateways that speak it."""
    body: dict = {**openai_model_fields(ask.target.model), "messages": _messages(ask)}
    if ask.max_tokens is not None:
        body.update(openai_output_cap(ask.target.endpoint_url, ask.max_tokens))
    if ask.json_mode:
        body["response_format"] = {"type": "json_object"}
        # No temperature here, unlike the self-hosted providers (#423): the
        # reasoning models refuse any but the default with a 400, which would
        # trade an occasional quality problem for a total outage.
        ask.provider.apply_schema(body, ask.json_schema)
    data = await _post(
        ask,
        ask.target.endpoint_url,
        body,
        label="OpenAI API",
        headers={"Authorization": f"Bearer {ask.target.api_key}"},
    )
    return _chat_reply(data, "OpenAI")


def _messages(ask: _Ask) -> list[dict]:
    asked = {"role": "user", "content": ask.prompt}
    if ask.system is None:
        return [asked]
    return [{"role": "system", "content": ask.system}, asked]


def _chat_reply(data: dict, label: str) -> Reply:
    """The answer out of an OpenAI-shaped response."""
    choices = data.get("choices", [])
    if not choices:
        raise RuntimeError(f"{label} returned no choices")
    message = choices[0].get("message") or {}
    details = (data.get("usage") or {}).get("completion_tokens_details") or {}
    return Reply(
        # Null when the model refuses or answers with something other than text.
        text=_text(message.get("content")),
        payload=data,
        finish_reason=choices[0].get("finish_reason"),
        # llama.cpp returns the hidden text; OpenAI only bills for it.
        reasoned=bool(
            message.get("reasoning_content") or details.get("reasoning_tokens")
        ),
    )


_SENDERS = {
    "anthropic": _anthropic,
    "openai": _openai,
    "ollama": _ollama,
    "llamacpp": _llamacpp,
}
