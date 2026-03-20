"""Audio processing service — transcription and summarisation.

Called by the process_audio Celery task after the bot uploads an MP3 to
the shared audio_temp volume.

Transcription:
  Whisper config is read from app_settings (key: whisper_config).
  endpoint_url: POST {url}/asr?encode=true&task=transcribe&output=txt
  api_key: Bearer token if set (e.g. OpenAI Whisper API).

Summarisation:
  LLM config is read from app_settings (key: llm_config).
  provider is detected from endpoint_url:
    contains "anthropic.com" → Anthropic Messages API
    contains "openai.com"    → OpenAI Chat Completions API
    anything else            → Ollama /api/generate

Neither the transcript nor the summary is ever written to logs.
Only metadata (char counts, word count, session_id) appears in log lines.
"""

import logging
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

_TRANSCRIBE_TIMEOUT = 600.0   # 10 minutes — large files take a while
_LLM_TIMEOUT = 300.0          # 5 minutes

_SUMMARISE_SYSTEM_PROMPT = (
    "You are a campaign scribe for a tabletop RPG group. "
    "Write a concise session summary (3–6 paragraphs) from the transcript below. "
    "Cover: key events and encounters, important NPC introductions or revelations, "
    "significant player decisions, and end with a short 'What's next?' hook. "
    "Use plain prose — no bullet lists. Do not repeat filler or crosstalk."
)

_QA_SYSTEM_PROMPT = (
    "You are a knowledgeable campaign historian for a tabletop RPG group. "
    "Answer questions using only the session summaries provided. "
    "If the answer cannot be found in the summaries, say so clearly. "
    "Be concise and cite which sessions are relevant where possible."
)


# ── Transcription ─────────────────────────────────────────────────────────────


async def transcribe(mp3_path: Path, endpoint_url: str, api_key: str = "") -> str:
    """Return the transcript of *mp3_path* as a plain string.

    Sends a multipart POST to the Whisper ASR service.
    Raises RuntimeError on any unrecoverable failure.
    """
    url = f"{endpoint_url.rstrip('/')}/asr"
    params = {"encode": "true", "task": "transcribe", "output": "txt"}
    headers = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    log.info("Transcribing %s via %s", mp3_path.name, endpoint_url)

    async with httpx.AsyncClient(timeout=_TRANSCRIBE_TIMEOUT) as client:
        with mp3_path.open("rb") as fh:
            resp = await client.post(
                url,
                params=params,
                headers=headers,
                files={"audio_file": (mp3_path.name, fh, "audio/mpeg")},
            )

    if resp.status_code != 200:
        raise RuntimeError(
            f"Whisper service returned {resp.status_code}: {resp.text[:200]}"
        )

    transcript = resp.text.strip()
    log.info("Transcription complete: %d chars", len(transcript))
    return transcript


# ── Summarisation ─────────────────────────────────────────────────────────────


async def summarise(
    transcript: str,
    campaign_name: str,
    game_system: str | None,
    endpoint_url: str,
    api_key: str = "",
    model: str = "",
) -> str:
    """Return a summary string for *transcript*.

    Provider is inferred from endpoint_url.
    Raises RuntimeError on failure.
    """
    context = campaign_name + (f" ({game_system})" if game_system else "")
    log.info("Summarising %d chars for %r", len(transcript), context)

    prompt = (
        f"Campaign: {context}\n\n"
        f"Transcript:\n{transcript}\n\n"
        f"Write the session summary now."
    )

    if "anthropic.com" in endpoint_url:
        summary = await _summarise_anthropic(prompt, endpoint_url, api_key, model)
    elif "openai.com" in endpoint_url:
        summary = await _summarise_openai(prompt, endpoint_url, api_key, model)
    else:
        summary = await _summarise_ollama(prompt, endpoint_url, model)

    log.info("Summary complete: %d chars", len(summary))
    return summary


async def _summarise_ollama(prompt: str, base_url: str, model: str) -> str:
    url = f"{base_url.rstrip('/')}/api/generate"
    body = {
        "model": model or "llama3",
        "system": _SUMMARISE_SYSTEM_PROMPT,
        "prompt": prompt,
        "stream": False,
    }
    async with httpx.AsyncClient(timeout=_LLM_TIMEOUT) as client:
        resp = await client.post(url, json=body)
    if resp.status_code != 200:
        raise RuntimeError(f"Ollama returned {resp.status_code}: {resp.text[:200]}")
    return resp.json().get("response", "").strip()


async def _summarise_anthropic(
    prompt: str, endpoint_url: str, api_key: str, model: str
) -> str:
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body = {
        "model": model or "claude-haiku-4-5-20251001",
        "max_tokens": 1024,
        "system": _SUMMARISE_SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": prompt}],
    }
    async with httpx.AsyncClient(timeout=_LLM_TIMEOUT) as client:
        resp = await client.post(endpoint_url, headers=headers, json=body)
    if resp.status_code != 200:
        raise RuntimeError(f"Anthropic API returned {resp.status_code}: {resp.text[:200]}")
    content = resp.json().get("content", [])
    return "".join(
        block.get("text", "") for block in content if block.get("type") == "text"
    ).strip()


async def _summarise_openai(
    prompt: str, endpoint_url: str, api_key: str, model: str
) -> str:
    headers = {"Authorization": f"Bearer {api_key}"}
    body = {
        "model": model or "gpt-4o-mini",
        "messages": [
            {"role": "system", "content": _SUMMARISE_SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 1024,
    }
    async with httpx.AsyncClient(timeout=_LLM_TIMEOUT) as client:
        resp = await client.post(endpoint_url, headers=headers, json=body)
    if resp.status_code != 200:
        raise RuntimeError(f"OpenAI API returned {resp.status_code}: {resp.text[:200]}")
    choices = resp.json().get("choices", [])
    if not choices:
        raise RuntimeError("OpenAI returned no choices")
    return choices[0]["message"]["content"].strip()


# ── Campaign Q&A ──────────────────────────────────────────────────────────────


async def answer_question(
    question: str,
    session_summaries: list[dict],
    campaign_name: str,
    endpoint_url: str,
    api_key: str = "",
    model: str = "",
) -> str:
    """Answer *question* using *session_summaries* as context.

    Each item in session_summaries must have "title" and "summary" keys.
    Raises RuntimeError on LLM failure.
    """
    context_lines = []
    for i, s in enumerate(session_summaries, 1):
        title = s.get("title") or f"Session {i}"
        context_lines.append(f"--- {title} ---\n{s['summary']}")
    context = "\n\n".join(context_lines)

    prompt = (
        f"Campaign: {campaign_name}\n\n"
        f"Session summaries:\n{context}\n\n"
        f"Question: {question}\n\nAnswer:"
    )

    log.info(
        "Answering question for %r using %d sessions", campaign_name, len(session_summaries)
    )

    if "anthropic.com" in endpoint_url:
        answer = await _qa_anthropic(prompt, endpoint_url, api_key, model)
    elif "openai.com" in endpoint_url:
        answer = await _qa_openai(prompt, endpoint_url, api_key, model)
    else:
        answer = await _qa_ollama(prompt, endpoint_url, model)

    return answer


async def _qa_ollama(prompt: str, base_url: str, model: str) -> str:
    url = f"{base_url.rstrip('/')}/api/generate"
    body = {
        "model": model or "llama3",
        "system": _QA_SYSTEM_PROMPT,
        "prompt": prompt,
        "stream": False,
    }
    async with httpx.AsyncClient(timeout=_LLM_TIMEOUT) as client:
        resp = await client.post(url, json=body)
    if resp.status_code != 200:
        raise RuntimeError(f"Ollama returned {resp.status_code}: {resp.text[:200]}")
    return resp.json().get("response", "").strip()


async def _qa_anthropic(
    prompt: str, endpoint_url: str, api_key: str, model: str
) -> str:
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body = {
        "model": model or "claude-haiku-4-5-20251001",
        "max_tokens": 1024,
        "system": _QA_SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": prompt}],
    }
    async with httpx.AsyncClient(timeout=_LLM_TIMEOUT) as client:
        resp = await client.post(endpoint_url, headers=headers, json=body)
    if resp.status_code != 200:
        raise RuntimeError(f"Anthropic API returned {resp.status_code}: {resp.text[:200]}")
    content = resp.json().get("content", [])
    return "".join(
        block.get("text", "") for block in content if block.get("type") == "text"
    ).strip()


async def _qa_openai(
    prompt: str, endpoint_url: str, api_key: str, model: str
) -> str:
    headers = {"Authorization": f"Bearer {api_key}"}
    body = {
        "model": model or "gpt-4o-mini",
        "messages": [
            {"role": "system", "content": _QA_SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 1024,
    }
    async with httpx.AsyncClient(timeout=_LLM_TIMEOUT) as client:
        resp = await client.post(endpoint_url, headers=headers, json=body)
    if resp.status_code != 200:
        raise RuntimeError(f"OpenAI API returned {resp.status_code}: {resp.text[:200]}")
    choices = resp.json().get("choices", [])
    if not choices:
        raise RuntimeError("OpenAI returned no choices")
    return choices[0]["message"]["content"].strip()
