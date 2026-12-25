"""Deterministic stand-ins for the Whisper server and the LLM (#726).

The AI pipeline is the one part of Wayside Table that is neither in this repo nor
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
to talk to is already configuration (Admin → AI models), so the seed writes
these URLs there and no product code changes at all.

## The ASR side (the bundled WhisperX server)

* ``GET /health`` → an ``api_version: 2`` answer that declares both vocabulary
  fields, so the adapter takes its word-timestamps branch and sends the
  campaign's proper nouns. Flip ``E2E_ASR_API_VERSION=1`` to exercise the
  pre-#352 branch instead.
* ``POST /transcribe`` (multipart: ``audio``, ``speaker``, optional
  ``language``, ``initial_prompt`` / ``hotwords``) → segments with per-word
  spans, in the shape ``parse_aligned_segments`` reads.

The text is scripted per track. The seeded recording (J5's fixture, the
``recording`` block of ``identities.json``) names each track by the Discord user
id that owns it, and the adapter uploads the file under that name
(``{discord_user_id}.wav``), so the track is recognised by its **filename** —
never by the ``speaker`` label, which the backend derives and is free to
change. Each of that speaker's lines comes back at its own ``at`` second, on
the session's timeline, the way the bot's silence-padded tracks put them. A
track this file does not know gets the two-line fallback, which is all the
admin panel's Test button needs.

## The LLM side (OpenAI / llama.cpp chat completions)

``POST /v1/chat/completions`` answers in the OpenAI shape. If the request
carries a JSON schema — in any of the three spellings the providers use — the
reply is a **minimal instance generated from that schema**, so it validates
whatever the caller asked for without this file having to know which of the
product's dozen structured calls it is serving. Without a schema the reply is a
canned paragraph of prose.

Four calls are **scripted** instead, because J5 reads what they produce and a
minimal instance is one empty beat and a sentence of placeholder:

* **Beat extraction**, recognised by its schema (an array ``beats`` whose items
  carry ``evidence``). The reply is the recording's ``beats``, each citing the
  stamp of the transcript line that holds its ``cite`` phrase — read out of the
  prompt it was sent, so a beat verifies against exactly the text the pipeline
  checks it against, compaction and all. Actors are that line's speaker. The
  beat with no ``cite`` cites a second no line starts on, which is what fails
  verification (IS-240).
* **Highlights**, recognised by their schema (``quotes``): each scripted quote
  is lifted verbatim from the line that holds it, with that line's stamp.
* **The recap**: any prose request whose prompt ends "Write the session summary
  now." — the one sentence every summary prompt in ``audio_service`` shares.
  When the prompt is the beats path's list of verified events, the recap is
  written *from that list*: a scripted paragraph for each event it recognises,
  the event's own words for one it does not (a GM's rewording), and nothing for
  one that is not there (a GM's strike). So a J5 "Rewrite" after a correction
  produces a different version, as a real model would.
* **The wiki run** (#610), which J5's approval starts: its three calls ask for
  JSON by prompt rather than by schema, so without a script they got prose and
  the run retried until it gave up. Recognised by how each opens its user turn,
  they find ``recording.wiki_suggestion`` in the chunk that mentions it and
  propose it as a new entry — enough for the checklist to say a suggestion is
  ready and for J5 to follow it to the suggestions page.

And three more for J3 (lane 6, #732), from the ``prep`` block: **the plan**,
**a read-aloud** and **names**, each recognised by the output schema its tool
sends. See ``_PREP_SCRIPTS`` for why each needs one.

Every request is recorded and readable at ``GET /__e2e/requests``, like the fake
bot's, with ``scripted`` naming which of them it was.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, Form, Request, UploadFile
from fastapi import File as FastApiFile

PORT = int(os.environ.get("E2E_FAKE_AI_PORT", "9100"))
ASR_API_VERSION = int(os.environ.get("E2E_ASR_API_VERSION", "2"))
ASR_MODEL = os.environ.get("E2E_ASR_MODEL", "fake-whisper-large-v3")
LLM_MODEL = os.environ.get("E2E_LLM_MODEL", "fake-llm")
IDENTITIES_PATH = Path(os.environ.get("E2E_IDENTITIES_PATH", "/e2e/identities.json"))


def _load_fiction(block: str) -> dict:
    """One block of the fiction, or an empty one if the file is absent.

    Absent only when this fake is run outside the stack; the image always
    carries ``/e2e/identities.json``.
    """
    try:
        fiction = json.loads(IDENTITIES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return fiction.get(block) or {}


RECORDING = _load_fiction("recording")
#: J3's scripts: the plan, a read-aloud and names (lane 6, #732).
PREP = _load_fiction("prep")

_MAX_RECORDED = 500
_requests: list[dict[str, Any]] = []

app = FastAPI(title="Wayside Table e2e fake AI", docs_url=None, redoc_url=None)


def _record(kind: str, detail: dict[str, Any]) -> None:
    _requests.append({"at": time.time(), "kind": kind, **detail})
    del _requests[:-_MAX_RECORDED]


# ── ASR ───────────────────────────────────────────────────────────────────────

#: What an unknown track "says": two lines from the start of the file. The admin
#: panel's Whisper test lands here, and so would a track added to a fixture
#: without a script, which then produces a transcript rather than nothing.
_FALLBACK = (
    "the council chamber is colder than it should be",
    "something under the amberwake is listening",
)

#: Seconds per word, and the silence between fallback utterances. The gap is
#: wider than the adapter's segment threshold so each utterance lands as its
#: own segment.
_WORD_SECONDS = 0.4
_UTTERANCE_GAP = 1.2


def _track_lines(filename: str) -> list[tuple[float, str]]:
    """``(start, text)`` for the track uploaded as *filename*.

    Recognised by the Discord user id in the file's name, which is how the bot
    names every track (``{discord_user_id}.wav``) and so how the seed names
    them too.
    """
    stem = Path(filename or "").stem
    owners = {
        track["discord_user_id"]: track["key"] for track in RECORDING.get("tracks", [])
    }
    key = owners.get(stem)
    if key is not None:
        return [
            (float(line["at"]), line["text"])
            for line in RECORDING.get("lines", [])
            if line["who"] == key
        ]
    lines: list[tuple[float, str]] = []
    cursor = 0.0
    for text in _FALLBACK:
        lines.append((cursor, text))
        cursor += len(text.split()) * _WORD_SECONDS + _UTTERANCE_GAP
    return lines


def _transcribe_script(filename: str) -> list[dict]:
    """Build the ``segments`` body for the track uploaded as *filename*."""
    segments: list[dict] = []
    for start, line in _track_lines(filename):
        words = []
        cursor = start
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
    return segments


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
    segments = _transcribe_script(audio.filename or "")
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


# ── The scripted answers (J5's recording) ─────────────────────────────────────

#: A transcript line as the pipeline writes it — ``beat_service.LINE_RE``, the
#: pattern the validator itself parses with, so what this reads as a line is
#: what the validator will find at that stamp.
_LINE_RE = re.compile(r"^\[(\d{2}:\d{2}:\d{2})(?:-\d{2}:\d{2}:\d{2})?\]\s(.+?):\s(.*)$")

#: The sentence every summary prompt ends on (``audio_service``: the beats
#: path's compose, the prose path and the chunked reduce alike).
_SUMMARY_ASK = "Write the session summary now."

#: The compose prompt's list, one ``[range] (kind) who: summary`` per event
#: (``beat_service.render_beats_for_compose``).
_EVENTS_HEAD = "Verified events, in order:"
_EVENT_RE = re.compile(r"^\[[^\]]+\]\s\([a-z_]+\)\s[^:]+:\s(.*)$")
_EMPHASIS = "(the GM marked this as essential)"


def _transcript_lines(prompt: str) -> list[tuple[str, str, str]]:
    """``(stamp, speaker, text)`` for every transcript line in *prompt*."""
    found = []
    for raw in prompt.splitlines():
        match = _LINE_RE.match(raw.strip())
        if match:
            found.append((match.group(1), match.group(2), match.group(3)))
    return found


def _seconds(stamp: str) -> int:
    hours, minutes, seconds = (int(part) for part in stamp.split(":"))
    return hours * 3600 + minutes * 60 + seconds


def _stamp(seconds: int) -> str:
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def _line_with(lines: list[tuple[str, str, str]], phrase: str):
    return next((line for line in lines if phrase in line[2]), None)


def _speaker_of(lines: list[tuple[str, str, str]], key: str) -> str | None:
    """The label the pipeline gave *key*'s track, read off one of their lines."""
    for line in RECORDING.get("lines", []):
        if line["who"] != key:
            continue
        hit = _line_with(lines, line["text"][:40])
        if hit:
            return hit[1]
    return None


def _scripted_beats(prompt: str) -> dict | None:
    """The recording's beats, citing the lines of *prompt*; None if it is not ours."""
    lines = _transcript_lines(prompt)
    if not lines or not RECORDING.get("beats"):
        return None
    starts = {_seconds(stamp) for stamp, _, _ in lines}
    beats = []
    for beat in RECORDING["beats"]:
        if beat.get("cite"):
            line = _line_with(lines, beat["cite"])
            if line is None:
                # This excerpt does not hold the line; another window does.
                continue
            stamp, speaker = line[0], line[1]
        else:
            # The beat that must fail: a second no line starts on, a little
            # after the last line of this excerpt, attributed to somebody who
            # did speak. "Cites a line that was never spoken" is the signature
            # of an invented event (beat_service.validate_beats, check 1).
            last = max(starts)
            invented = next(s for s in range(last + 1, last + 60) if s not in starts)
            stamp = _stamp(invented)
            speaker = _speaker_of(lines, beat.get("cited_by", "")) or lines[-1][1]
        beats.append(
            {
                "t_start": stamp,
                "t_end": stamp,
                "actors": [speaker],
                "type": beat["type"],
                "summary": beat["summary"],
                "evidence": [stamp],
                "narrated": False,
            }
        )
    return {"beats": beats}


def _scripted_highlights(prompt: str) -> dict | None:
    """The recording's quotes, lifted verbatim from *prompt*; None if not ours."""
    lines = _transcript_lines(prompt)
    script = RECORDING.get("highlights") or {}
    quotes = []
    for phrase in script.get("quotes", []):
        line = _line_with(lines, phrase)
        if line is not None:
            quotes.append(
                {"speaker": line[1], "quote": line[2], "timestamp_ref": f"[{line[0]}]"}
            )
    if not quotes:
        return None
    return {"quotes": quotes, "moments": list(script.get("moments", []))}


def _scripted_recap(prompt: str) -> str | None:
    """The recording's recap, from the events *prompt* lists; None if not ours."""
    if not RECORDING.get("beats") or not prompt.rstrip().endswith(_SUMMARY_ASK):
        return None
    by_summary = {
        beat["summary"]: beat.get("recap") or beat["summary"]
        for beat in RECORDING["beats"]
    }
    paragraphs: list[str] = []
    if _EVENTS_HEAD in prompt:
        listed = prompt.split(_EVENTS_HEAD, 1)[1]
        for raw in listed.splitlines():
            match = _EVENT_RE.match(raw.strip())
            if not match:
                continue
            summary = match.group(1).replace(_EMPHASIS, "").strip()
            paragraphs.append(by_summary.get(summary, summary))
        if not paragraphs:
            return None
    else:
        # The prose path, which is handed the transcript instead: the whole
        # recap, every event that verifies.
        paragraphs = [
            beat["recap"]
            for beat in RECORDING["beats"]
            if beat.get("cite") and beat.get("recap")
        ]
    return "\n\n".join([*paragraphs, RECORDING.get("whats_next", "")]).strip()


#: How each of the wiki run's three calls opens its user turn
#: (``audio_service.extract_lore_from_chunk``, ``deduplicate_extracts``,
#: ``match_extracts_to_lore``). They ask for JSON by prompt, with no schema, so
#: they are recognised by what they are handed. A prompt may carry the
#: pronouns note in front of it (#999), so the marker is looked for at the
#: start of a line, not only at the start of the prompt.
_LORE_CHUNK = "Session chunk:\n"
_LORE_DEDUP = "Candidate extracts:\n"
_LORE_MATCH = "Candidates:\n"
_LORE_EXISTING = "\n\nExisting wiki entries:\n"


def _json_list(text: str) -> list:
    try:
        value = json.loads(text)
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def _from_marker(prompt: str, markers: tuple[str, ...]) -> str:
    """*prompt* from the first of *markers* that begins a line in it.

    The prompt unchanged when it already opens with one, or holds none.
    """
    starts = []
    for marker in markers:
        if prompt.startswith(marker):
            return prompt
        at = prompt.find("\n" + marker)
        if at >= 0:
            starts.append(at + 1)
    return prompt[min(starts) :] if starts else prompt


def _scripted_lore(prompt: str) -> dict | None:
    """The wiki run's answers (#610), from ``recording.wiki_suggestion``.

    * **Extract**: the one entry, from the chunk that mentions its ``cite``;
      nothing from a chunk that does not.
    * **Merge duplicates**: the candidates it was handed, one per title.
    * **Match**: each candidate as a new entry — none of the wiki's existing
      pages is about it.

    None when the prompt is none of the three, or there is no script.
    """
    wiki = RECORDING.get("wiki_suggestion")
    if not wiki:
        return None
    # The new page, and (lane 8's journeys) an update to a page the wiki
    # already has, each from the chunk that mentions its ``cite``.
    scripted = [w for w in (wiki, RECORDING.get("wiki_update")) if w]
    prompt = _from_marker(prompt, (_LORE_CHUNK, _LORE_DEDUP, _LORE_MATCH))
    if prompt.startswith(_LORE_CHUNK):
        return {
            "extracts": [
                {
                    "title": w["title"],
                    "entry_type": w["entry_type"],
                    "description": w["description"],
                }
                for w in scripted
                if w["cite"] in prompt
            ]
        }
    if prompt.startswith(_LORE_DEDUP):
        unique: dict[str, dict] = {}
        for item in _json_list(prompt[len(_LORE_DEDUP) :]):
            if isinstance(item, dict) and item.get("title"):
                unique.setdefault(str(item["title"]).lower(), item)
        return {"extracts": list(unique.values())}
    if prompt.startswith(_LORE_MATCH) and _LORE_EXISTING in prompt:
        candidates, existing = prompt[len(_LORE_MATCH) :].split(_LORE_EXISTING, 1)
        # The scripted update is an update to the existing page of its title.
        # Only that one: J5's three projects share a database, and the new
        # page an earlier project added must stay a new page in the next.
        update = RECORDING.get("wiki_update") or {}
        page_of = {
            str(page.get("title", "")).lower(): page.get("id")
            for page in _json_list(existing)
            if isinstance(page, dict)
            and str(page.get("title", "")).lower()
            == str(update.get("title", "")).lower()
        }
        return {
            "proposals": [
                {
                    "entry_type": item.get("entry_type") or wiki["entry_type"],
                    "title": item["title"],
                    "body": item.get("description") or wiki["description"],
                    "proposed_for_entry_id": page_of.get(str(item["title"]).lower()),
                }
                for item in _json_list(candidates)
                if isinstance(item, dict) and item.get("title")
            ]
        }
    return None


#: How ``audio_service.merge_lore_entry_body`` opens its prompt (a merge
#: draft of an update, lane 8's journeys).
_MERGE_HEAD = "Entry title: "
_MERGE_EXISTING = "\n\nExisting entry:\n"
_MERGE_NEW = "\n\nNew addition from latest session:\n"


def _scripted_merge(prompt: str) -> str | None:
    """A merge draft's text: the page as it is, then what the session added,
    so a journey can find both halves in the merged page. None when *prompt*
    is not a merge."""
    if not prompt.startswith(_MERGE_HEAD) or _MERGE_EXISTING not in prompt:
        return None
    body = prompt.split(_MERGE_EXISTING, 1)[1]
    existing, _, added = body.partition(_MERGE_NEW)
    return f"{existing.strip()}\n\n{added.strip()}".strip()


def _is_beats_schema(schema: dict) -> bool:
    items = ((schema.get("properties") or {}).get("beats") or {}).get("items") or {}
    return "evidence" in (items.get("properties") or {})


def _is_highlights_schema(schema: dict) -> bool:
    return "quotes" in (schema.get("properties") or {})


# ── The scripted answers (J3's prep) ──────────────────────────────────────────

#: Each of J3's scripted tools, by the properties its output schema declares
#: (``generation_service._OUTPUT_SCHEMAS``) and the ``prep`` key its answer is
#: under. Recognised by the schema rather than the prompt because every tool
#: has sent one since lane 6's PR 2, and a schema is the tool's contract where
#: a prompt is its wording.
#:
#: * **The plan** (``session_prep``): a minimal instance is one scene, one
#:   secret and one NPC, all the same sentence — nothing a spec could tell
#:   apart, and a plan with one part of each is not what the sheet is drawn for.
#: * **Read-aloud** (``description``): the sentence J3 inserts and pins.
#: * **Names**: the tool refuses fewer than two options, and a minimal
#:   instance has one (``tests/test_tool_schemas.py``).
_PREP_SCRIPTS = (
    (
        frozenset(
            {"strong_start", "scenes", "secrets_and_clues", "npcs", "loose_ends"}
        ),
        "plan",
    ),
    (frozenset({"one_liner", "paragraph"}), "read_aloud"),
    (frozenset({"options"}), "names"),
)


def _scripted_prep(schema: dict) -> tuple[dict, str] | None:
    """J3's answer for the tool that sent *schema*, and its name; None if none."""
    keys = frozenset(schema.get("properties") or {})
    for wanted, name in _PREP_SCRIPTS:
        if keys == wanted and PREP.get(name):
            return PREP[name], name
    return None


def _answer(schema: dict | None, prompt: str) -> tuple[str, str]:
    """What to reply with, and which scripted answer it was (or ``""``)."""
    if schema and _is_beats_schema(schema):
        scripted = _scripted_beats(prompt)
        if scripted is not None:
            return json.dumps(scripted), "beats"
    if schema and _is_highlights_schema(schema):
        scripted = _scripted_highlights(prompt)
        if scripted is not None:
            return json.dumps(scripted), "highlights"
    if schema:
        prep = _scripted_prep(schema)
        if prep is not None:
            return json.dumps(prep[0]), prep[1]
        return json.dumps(_instance(schema)), ""
    lore = _scripted_lore(prompt)
    if lore is not None:
        return json.dumps(lore), "lore"
    merged = _scripted_merge(prompt)
    if merged is not None:
        return merged, "merge"
    recap = _scripted_recap(prompt)
    if recap is not None:
        return recap, "recap"
    return _PROSE, ""


@app.post("/v1/chat/completions")
async def chat_completions(request: Request) -> dict:
    body = await request.json()
    messages = body.get("messages") or []
    prompt_chars = sum(len(str(m.get("content") or "")) for m in messages)
    schema = _find_schema(body)
    # The user's turn is the one that carries the transcript or the event list;
    # the system prompt only says what to do with it.
    prompt = "\n".join(
        str(m.get("content") or "") for m in messages if m.get("role") == "user"
    )
    content, scripted = _answer(schema, prompt)
    _record(
        "chat",
        {
            "model": body.get("model"),
            "messages": len(messages),
            "prompt_chars": prompt_chars,
            "schema": bool(schema),
            "scripted": scripted,
        },
    )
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
