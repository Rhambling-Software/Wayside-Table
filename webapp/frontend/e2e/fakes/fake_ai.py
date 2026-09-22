"""Deterministic stand-ins for the Whisper server and the LLM (#726).

The AI pipeline is the one part of Quest Board that is neither in this repo nor
runnable on a CI runner: Whisper and the LLM live on a GPU box (repo
``CLAUDE.md``). A journey that ends "and the summary appeared" therefore needs
something on the other end of those two HTTP calls, and this is it — one small
service speaking both wire shapes, answering instantly and identically every
time.

**Why a fake server and not the stub adapters.** ``app/providers/stub.py``
already contains a complete, conformance-tested ``StubAsrProvider``, and it says
in its own docstring why it is deliberately absent from
``registry.ASR_PROVIDERS``: a provider an operator can select that silently
returns invented text is precisely the foot-gun #359 removed. Registering it
behind an environment flag would put that foot-gun back in the product for the
benefit of tests. There is also no stub *LLM* provider to register, and there
cannot usefully be one: ``LlmProvider`` is a capability declaration, not a
transport — the HTTP call lives in ``llm_service`` and ``audio_service`` — so
the only place to intercept an LLM call is the endpoint URL.

Faking the endpoint instead costs one service and buys more: the real
``LocalWhisperProvider`` and ``LlamaCppProvider`` adapters run, the real
capability probe runs, the real schema spelling is sent and read. Which server
to talk to is already configuration (Admin → Bot Settings), so the seed writes
these URLs there and no product code changes at all.

## The ASR side (the bundled WhisperX server)

* ``GET /health`` → an ``api_version: 2`` answer that declares both vocabulary
  fields, so the adapter takes its word-timestamps branch and sends the
  campaign's proper nouns. Flip ``E2E_ASR_API_VERSION=1`` to exercise the
  pre-#352 branch instead.
* ``POST /transcribe`` (multipart: ``audio``, ``speaker``, optional
  ``language``, ``initial_prompt`` / ``hotwords``) → segments with per-word
  spans, in the shape ``parse_aligned_segments`` reads.

The text is scripted per speaker so a merged, attributed transcript has more
than one voice in it and the ordering assertion has something to order.

## The LLM side (OpenAI / llama.cpp chat completions)

``POST /v1/chat/completions`` answers in the OpenAI shape. If the request
carries a JSON schema — in any of the three spellings the providers use — the
reply is a **minimal instance generated from that schema**, so it validates
whatever the caller asked for without this file having to know which of the
product's dozen structured calls it is serving. Without a schema the reply is a
canned paragraph of prose.

Every request is recorded and readable at ``GET /__e2e/requests``, like the fake
bot's.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

import uvicorn
from fastapi import FastAPI, Form, Request, UploadFile
from fastapi import File as FastApiFile

PORT = int(os.environ.get("E2E_FAKE_AI_PORT", "9100"))
ASR_API_VERSION = int(os.environ.get("E2E_ASR_API_VERSION", "2"))
ASR_MODEL = os.environ.get("E2E_ASR_MODEL", "fake-whisper-large-v3")
LLM_MODEL = os.environ.get("E2E_LLM_MODEL", "fake-llm")

_MAX_RECORDED = 500
_requests: list[dict[str, Any]] = []

app = FastAPI(title="Quest Board e2e fake AI", docs_url=None, redoc_url=None)


def _record(kind: str, detail: dict[str, Any]) -> None:
    _requests.append({"at": time.time(), "kind": kind, **detail})
    del _requests[:-_MAX_RECORDED]


# ── ASR ───────────────────────────────────────────────────────────────────────

#: What each speaker "says", keyed by the tail of the track id the caller sends
#: in the ``speaker`` form field. Anything unrecognised gets the fallback, so a
#: new speaker in a fixture does not produce an empty transcript.
_SCRIPT: dict[str, tuple[str, ...]] = {
    "default": (
        "the council chamber is colder than it should be",
        "something under the amberwake is listening",
    ),
}

#: Seconds per word, and the silence between utterances. The gap is wider than
#: the adapter's segment threshold so each utterance lands as its own segment.
_WORD_SECONDS = 0.4
_UTTERANCE_GAP = 1.2


def _transcribe_script(speaker: str) -> tuple[list[dict], float]:
    """Build the ``segments`` body for *speaker*, and the end time."""
    lines = _SCRIPT.get(speaker, _SCRIPT["default"])
    segments: list[dict] = []
    cursor = 0.0
    for line in lines:
        words = []
        start = cursor
        for token in line.split():
            words.append(
                {
                    "word": token,
                    "start": round(cursor, 3),
                    "end": round(cursor + _WORD_SECONDS, 3),
                    "score": 0.99,
                }
            )
            cursor += _WORD_SECONDS
        segments.append(
            {
                "start": round(start, 3),
                "end": round(cursor, 3),
                "text": line,
                "words": words,
            }
        )
        cursor += _UTTERANCE_GAP
    return segments, cursor


@app.get("/health")
async def asr_health() -> dict:
    """The bundled server's capability declaration (app/providers/asr.py)."""
    if ASR_API_VERSION < 2:
        return {"status": "ok", "api_version": 1, "model": ASR_MODEL}
    return {
        "status": "ok",
        "api_version": 2,
        "model": ASR_MODEL,
        "capabilities": {
            "initial_prompt": True,
            "hotwords": True,
            "concurrency_limit": 4,
        },
    }


@app.post("/transcribe")
async def transcribe(
    audio: UploadFile = FastApiFile(...),
    speaker: str = Form(default=""),
    language: str = Form(default=""),
    initial_prompt: str = Form(default=""),
    hotwords: str = Form(default=""),
) -> dict:
    payload = await audio.read()
    _record(
        "transcribe",
        {
            "speaker": speaker,
            "language": language,
            "audio_bytes": len(payload),
            "filename": audio.filename,
            # Which field the vocabulary arrived in is the thing #577 exists to
            # make visible, so both are recorded verbatim.
            "initial_prompt": initial_prompt,
            "hotwords": hotwords,
        },
    )
    segments, _ = _transcribe_script(speaker)
    return {"segments": segments, "language": language or "en"}


# ── LLM ───────────────────────────────────────────────────────────────────────

_PROSE = (
    "The council met beneath the Amberwake and did not agree. Ossian Vale spoke "
    "for the tidewrights and was heard; the accord held, barely, and the party "
    "left with a name they did not have before."
)


def _find_schema(body: dict) -> dict | None:
    """Pull the JSON schema out of whichever spelling the provider used.

    Three, because three providers spell it differently and llama.cpp sends two
    of them at once on purpose (app/providers/llm.py). Taking the first that is
    a dict means this fake is right for all of them without knowing which
    adapter is calling.
    """
    response_format = body.get("response_format")
    if isinstance(response_format, dict):
        nested = response_format.get("json_schema")
        if isinstance(nested, dict):
            schema = nested.get("schema")
            if isinstance(schema, dict):
                return schema
            return nested
    flat = body.get("json_schema")
    if isinstance(flat, dict):
        return flat.get("schema") if isinstance(flat.get("schema"), dict) else flat
    ollama = body.get("format")
    if isinstance(ollama, dict):
        return ollama
    return None


def _instance(schema: dict, depth: int = 0) -> Any:
    """A minimal value satisfying *schema*.

    Enough JSON Schema to satisfy what the product actually sends: objects with
    ``required``/``properties``, arrays with ``items``, enums, and the scalar
    types. Unknown constructs become ``None`` rather than raising — a fake that
    500s on an unfamiliar schema would report itself as a pipeline failure.
    """
    if depth > 8 or not isinstance(schema, dict):
        return None

    if isinstance(schema.get("enum"), list) and schema["enum"]:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]

    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), "null")

    if kind == "object" or "properties" in schema:
        properties = schema.get("properties") or {}
        required = schema.get("required")
        keys = required if isinstance(required, list) else list(properties)
        return {
            key: _instance(properties.get(key, {}), depth + 1)
            for key in keys
            if key in properties or not properties
        }
    if kind == "array":
        items = schema.get("items")
        minimum = int(schema.get("minItems") or 1)
        if not isinstance(items, dict):
            return []
        return [_instance(items, depth + 1) for _ in range(max(minimum, 1))]
    if kind == "integer":
        return int(schema.get("minimum") or 1)
    if kind == "number":
        return float(schema.get("minimum") or 1)
    if kind == "boolean":
        return True
    if kind == "null":
        return None
    # Strings, and anything untyped. A sentence rather than "string" so a
    # rendered result reads as something instead of as a placeholder.
    return _PROSE.split(".")[0].strip()


@app.post("/v1/chat/completions")
async def chat_completions(request: Request) -> dict:
    body = await request.json()
    messages = body.get("messages") or []
    prompt_chars = sum(len(str(m.get("content") or "")) for m in messages)
    schema = _find_schema(body)
    _record(
        "chat",
        {
            "model": body.get("model"),
            "messages": len(messages),
            "prompt_chars": prompt_chars,
            "schema": bool(schema),
        },
    )

    content = json.dumps(_instance(schema)) if schema else _PROSE
    # Rough but monotonic: the product only reads these to spot truncation and
    # to record usage, and inventing a plausible relationship to the prompt is
    # more useful than inventing a constant.
    prompt_tokens = max(1, prompt_chars // 4)
    return {
        "id": "fake-ai-completion",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": body.get("model") or LLM_MODEL,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": max(1, len(content) // 4),
            "total_tokens": prompt_tokens + max(1, len(content) // 4),
        },
    }


@app.get("/v1/models")
async def models() -> dict:
    return {"object": "list", "data": [{"id": LLM_MODEL, "object": "model"}]}


# ── The harness's own surface ─────────────────────────────────────────────────


@app.get("/__e2e/requests")
async def list_requests(kind: str = "", since: float = 0.0) -> dict:
    items = [
        entry
        for entry in _requests
        if (not kind or entry["kind"] == kind) and entry["at"] > since
    ]
    return {"now": time.time(), "count": len(items), "requests": items}


@app.delete("/__e2e/requests")
async def clear_requests() -> dict:
    count = len(_requests)
    _requests.clear()
    return {"cleared": count}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="warning")
