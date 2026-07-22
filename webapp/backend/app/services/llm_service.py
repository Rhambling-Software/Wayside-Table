"""LLM transport layer — provider-agnostic structured text generation.

Extracted from ``audio_service`` (#134, GM Workbench foundational refactor) as
the low-level layer other services talk to. ``audio_service`` re-exports the
names below unchanged so existing imports (``from app.services.audio_service
import generate_structured_text``) keep working; domain functions that build
lore proposals, name options, stat blocks, etc. still live in
``audio_service`` and call back into this module through that re-export.

generate_structured_text() is the single entry point. Provider is detected
from endpoint_url:
    contains "anthropic.com" → Anthropic Messages API
    contains "openai.com"    → OpenAI Chat Completions API
    contains ":11434" or "ollama" → Ollama /api/generate
    anything else            → llama.cpp (OpenAI-compatible /v1/chat/completions)

extract_json_object() tolerantly parses a JSON object out of a raw model
response (handles markdown code fences and leading/trailing prose).

This module must not import from ``audio_service`` — it is the lower layer.

Neither the prompt nor the raw model response is ever written to logs.
"""

import json
import logging
import re

import httpx

log = logging.getLogger(__name__)

_LLM_TIMEOUT = 300.0  # 5 minutes


def _is_ollama_url(url: str) -> bool:
    """Return True if *url* looks like an Ollama endpoint.

    Ollama's default port is 11434 and its hostname often contains 'ollama'.
    """
    return ":11434" in url or "ollama" in url.lower()


_LORE_PROPOSAL_SYSTEM_PROMPT = (
    "You are a campaign continuity editor for a tabletop RPG wiki. "
    "You review one session's summary/transcript alongside the current approved lore. "
    "Return only JSON shaped like "
    '{"proposals":[{"entry_type":"<type>",'
    '"title":"...","body":"...","proposed_for_entry_id":"uuid-or-null"}]}. '
    "Valid entry_type values: player_character, npc, settlement, country, geography, "
    "organization, deity, business, historical_event, artifact, creature, concept, document. "
    "Use proposed_for_entry_id when the session materially updates an existing lore entry. "
    "Use null when a genuinely new lore entry should be created. "
    "Do not invent facts unsupported by the supplied session context. "
    "Prefer 0-6 high-signal proposals over speculative or low-value ones."
)


async def generate_structured_text(
    prompt: str,
    endpoint_url: str,
    api_key: str = "",
    model: str = "",
    *,
    system_prompt: str = _LORE_PROPOSAL_SYSTEM_PROMPT,
    max_tokens: int | None = 2048,
    json_mode: bool = True,
    timeout: float = _LLM_TIMEOUT,
) -> str:
    """Return a text completion for the given prompt.

    By default requests JSON output (json_mode=True) as required by lore
    proposal tasks.  Pass json_mode=False for prose outputs such as the
    campaign storyline.  Pass timeout=_PROSE_TIMEOUT for long-form prose.

    Pass ``max_tokens=None`` to opt out of an output cap entirely, which is
    useful for prose flows where the model may use reasoning tokens before
    producing visible output (e.g. local reasoning models). Anthropic still
    requires a value, so a high fallback is used there; OpenAI / llama.cpp
    omit the field when None.
    """
    if "anthropic.com" in endpoint_url:
        return await _structured_anthropic(
            prompt,
            endpoint_url,
            api_key,
            model,
            system_prompt=system_prompt,
            max_tokens=max_tokens,
            json_mode=json_mode,
            timeout=timeout,
        )
    if "openai.com" in endpoint_url:
        return await _structured_openai(
            prompt,
            endpoint_url,
            api_key,
            model,
            system_prompt=system_prompt,
            max_tokens=max_tokens,
            json_mode=json_mode,
            timeout=timeout,
        )
    if _is_ollama_url(endpoint_url):
        return await _structured_ollama(
            prompt,
            endpoint_url,
            model,
            system_prompt=system_prompt,
            json_mode=json_mode,
            timeout=timeout,
        )
    return await _structured_llamacpp(
        prompt,
        endpoint_url,
        api_key,
        model,
        system_prompt=system_prompt,
        max_tokens=max_tokens,
        json_mode=json_mode,
        timeout=timeout,
    )


async def _structured_ollama(
    prompt: str,
    base_url: str,
    model: str,
    *,
    system_prompt: str,
    json_mode: bool = True,
    timeout: float = _LLM_TIMEOUT,
) -> str:
    url = f"{base_url.rstrip('/')}/api/generate"
    body = {
        "model": model or "llama3",
        "system": system_prompt,
        "prompt": prompt,
        "stream": False,
    }
    if json_mode:
        body["format"] = "json"
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, json=body)
    if resp.status_code != 200:
        raise RuntimeError(f"Ollama returned {resp.status_code}: {resp.text[:200]}")
    return resp.json().get("response", "").strip()


async def _structured_llamacpp(
    prompt: str,
    base_url: str,
    api_key: str,
    model: str,
    *,
    system_prompt: str,
    max_tokens: int | None,
    json_mode: bool = True,
    timeout: float = _LLM_TIMEOUT,
) -> str:
    if not model:
        raise RuntimeError(
            "LLM model name is required for llama.cpp — set it in Admin → Bot Settings."
        )
    url = f"{base_url.rstrip('/')}/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
        # Reasoning models (e.g. Qwen3 served via llama.cpp) otherwise spend the
        # entire max_tokens budget on hidden reasoning_content before emitting a
        # single character of JSON, yielding an empty/truncated response. Both
        # llama.cpp and vLLM forward chat_template_kwargs into the chat template,
        # which turns the think block off for models that honour it and is
        # silently ignored by those that don't. Structured output never benefits
        # from reasoning tokens, so disabling it is always safe under json_mode.
        body["chat_template_kwargs"] = {"enable_thinking": False}
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, headers=headers, json=body)
    if resp.status_code != 200:
        raise RuntimeError(f"llama.cpp returned {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    choices = data.get("choices", [])
    if not choices:
        raise RuntimeError("llama.cpp returned no choices")
    choice = choices[0]
    content = choice.get("message", {}).get("content") or ""
    if not content.strip():
        log.warning(
            "llama.cpp returned empty content (finish_reason=%r, usage=%r)",
            choice.get("finish_reason"),
            data.get("usage"),
        )
        raise RuntimeError(
            f"LLM returned an empty response (finish_reason={choice.get('finish_reason')!r}). "
            "The prompt may be too long or the model may not support json_object mode."
        )
    return content.strip()


async def _structured_anthropic(
    prompt: str,
    endpoint_url: str,
    api_key: str,
    model: str,
    *,
    system_prompt: str,
    max_tokens: int | None,
    json_mode: bool = True,
    timeout: float = _LLM_TIMEOUT,
) -> str:
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    messages = [{"role": "user", "content": prompt}]
    if json_mode:
        # Prefill with "{" to steer the model toward a JSON response.
        messages.append({"role": "assistant", "content": "{"})
    body = {
        "model": model or "claude-haiku-4-5-20251001",
        # Anthropic requires max_tokens; treat None as "no caller-imposed cap"
        # by using a high value that's unlikely to clip wiki-scale prose.
        "max_tokens": max_tokens if max_tokens is not None else 16384,
        "system": system_prompt,
        "messages": messages,
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(endpoint_url, headers=headers, json=body)
    if resp.status_code != 200:
        raise RuntimeError(
            f"Anthropic API returned {resp.status_code}: {resp.text[:200]}"
        )
    content = resp.json().get("content", [])
    text = "".join(
        block.get("text", "") for block in content if block.get("type") == "text"
    ).strip()
    return ("{" + text) if json_mode else text


async def _structured_openai(
    prompt: str,
    endpoint_url: str,
    api_key: str,
    model: str,
    *,
    system_prompt: str,
    max_tokens: int | None,
    json_mode: bool = True,
    timeout: float = _LLM_TIMEOUT,
) -> str:
    headers = {"Authorization": f"Bearer {api_key}"}
    body: dict = {
        "model": model or "gpt-4o-mini",
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
    }
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(endpoint_url, headers=headers, json=body)
    if resp.status_code != 200:
        raise RuntimeError(f"OpenAI API returned {resp.status_code}: {resp.text[:200]}")
    choices = resp.json().get("choices", [])
    if not choices:
        raise RuntimeError("OpenAI returned no choices")
    return choices[0]["message"]["content"].strip()


def extract_json_object(text: str) -> dict:
    """Extract and parse the first top-level JSON object from a model response."""
    candidate = text.strip()
    # Strip markdown code fences (```json ... ``` or ``` ... ```)
    fenced = re.sub(r"^```[a-zA-Z]*\s*", "", candidate)
    fenced = re.sub(r"\s*```$", "", fenced).strip()
    if fenced:
        candidate = fenced
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start == -1 or end == -1 or end <= start:
            log.warning("LLM response not parseable as JSON: %r", text[:500])
            raise ValueError("LLM did not return a JSON object") from None
        try:
            return json.loads(candidate[start : end + 1])
        except json.JSONDecodeError as exc:
            log.warning("LLM response not parseable as JSON: %r", text[:500])
            raise ValueError(f"LLM returned invalid JSON: {exc}") from exc
