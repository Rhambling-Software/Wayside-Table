"""Audio processing service — transcription and summarisation.

Called by the process_audio Celery task after the bot writes per-speaker 16 kHz
mono WAV files to a session directory on the shared audio_temp volume and POSTs
the directory path to POST /api/bot/sessions/{id}/audio.

Transcription:
  Whisper config is read from app_settings (key: whisper_config).
  Uses a custom WhisperX FastAPI server with these endpoints:
    POST {url}/transcribe         — single file; form: audio (file), speaker (str)
                                    returns {"segments": [{start, end, text, speaker}], "language"}
    POST {url}/transcribe/session — multi-track; form: audio (multiple files),
                                    speakers (JSON array of names), language (optional)
                                    returns same shape, segments merged and sorted

Summarisation:
  LLM config is read from app_settings (key: llm_config) as one LLMConfig, which
  is what every function here takes and passes on unchanged (#484).
  The provider comes from app.providers.registry: a configured provider name
  wins, and only an unset one is guessed from the endpoint URL (#351).

Neither the transcript nor the summary is ever written to logs.
Only metadata (char counts, word count, session_id) appears in log lines.
"""

import array
import asyncio
import json
import logging
import os
import re
import subprocess
import tempfile
import unicodedata
import wave
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field as dataclass_field, replace
from pathlib import Path

import httpx

from app.config import (
    BASE_ASR_TIMEOUT_SECONDS,
    BASE_LLM_PROSE_TIMEOUT_SECONDS,
    ai_timeouts,
)
from app.providers.asr import audio_duration_seconds, transcribe_to_completion
from app.providers.errors import ProviderInputTooLargeError, ProviderRateLimitError
from app.providers.llm import LLMConfig, LlmProvider
from app.providers.registry import (
    llm_provider_for,
    openai_model_fields,
    openai_output_cap,
    resolve_asr_provider,
    resolve_llm_provider,
)
from app.services import beat_service, play_evidence, pronoun_context, provider_slots
from app.services.guarded_http import AddressRefused, ai_client
from app.services.provider_slots import raise_for_rate_limit
from app.services.transcription_losses import TranscriptionLosses
from app.services.llm_service import (  # noqa: F401 — re-exported for backward compat (#134)
    _LLM_TIMEOUT,
    DEFAULT_CONTEXT_TOKENS,
    ContextWindowExceededError,
    _check_usage,
    _reject_if_truncated,
    _warn_if_prompt_truncated,
    effective_prompt_budget_tokens,
    estimate_tokens,
    extract_json_object,
    fits_in_context,
    generate_structured_text,
    preflight_prompt,
    prompt_budget_tokens,
    rank_by_word_overlap,
    record_context_ratio,
    repair_json_object,
    resolve_window,
    sample_evenly,
    truncate,
    truncate_keeping_ends,
)

log = logging.getLogger(__name__)

#: What reading a WAV raises when the file is missing, damaged or cut short. An
#: empty file is an ``EOFError``, not a ``wave.Error`` (#1605).
UNREADABLE_WAV = (OSError, wave.Error, EOFError)

# The GPU-profile baselines. What is actually used is ``ai_timeouts()``,
# resolved per call, so the CPU profile can multiply them (#353). Kept as names
# because they are still the numbers to reason about, and because
# ``_PROSE_TIMEOUT`` is imported elsewhere.
_TRANSCRIBE_TIMEOUT = BASE_ASR_TIMEOUT_SECONDS  # 10 minutes on a GPU
_FFMPEG_TIMEOUT = 600.0  # 10 minutes — silencedetect scans the whole track

# The admin "test connection" button and nothing else. Short on purpose — it is
# a button someone is watching — but scaled with the profile like everything
# else, because a 30-second cap on a CPU endpoint could only ever report
# failure, and a test that always says "broken" tells the operator nothing.
_TEST_LLM_TIMEOUT = 30.0

# Padding kept on each side of a detected speech span so word onsets/offsets are
# not clipped when the track is cut for transcription.
_VAD_PADDING_MS = 300

# Peak 16-bit sample below which a track is treated as containing no speech
# (#348). Roughly -60 dBFS: comfortably under any real utterance, comfortably
# over the dither and comfort noise a silent Discord client emits.
_SILENT_TRACK_PEAK = 32
_PROSE_TIMEOUT = BASE_LLM_PROSE_TIMEOUT_SECONDS  # 10 minutes on a GPU

# Output cap for prose generations. Well above what a 3-6 paragraph summary
# needs (400-900 tokens), but bounded — the previous 1024 clipped occasionally
# and silently, and llama.cpp had no cap at all (#338).
_PROSE_MAX_TOKENS = 4096

# Lines of overlap between adjacent transcript windows, so an exchange split
# across a boundary is visible from both sides (#331).
#
# Overridable, because #331 asks for "configurable overlap" and a module constant
# is not that. Same shape as QB_EXTRACTION_CONTEXT_CAP below and for the same
# reason: the useful value moves with the model and the transcript, and it should
# be tunable with the #349 harness rather than by argument. Zero disables overlap.
_WINDOW_OVERLAP_LINES = max(0, int(os.environ.get("QB_WINDOW_OVERLAP_LINES") or 2))

# How many times _summarise_chunked may fold its own notes down before giving up
# and sampling them to fit instead (#331). Folding only terminates if each pass
# shrinks the text, and a model is under no obligation to shorten what it is
# given — unbounded, that recursion climbs until the OOM killer takes the worker
# and the session sits in "processing" forever with nothing logged.
_MAX_FOLD_DEPTH = 3

# Longest span a merged same-speaker run may cover (#341). The merged line keeps
# the run's first timestamp, so this is the worst-case error between when a beat
# says something happened and when it actually did.
_COMPACT_MAX_RUN_SECONDS = 30

_SUMMARISE_SYSTEM_PROMPT = (
    "You are a campaign scribe for a tabletop RPG group. "
    "The transcript is a list of lines in the exact format "
    "'[HH:MM:SS] Speaker: text'. The leading timestamp is when the line was "
    "spoken, and the name before the colon is who spoke it. "
    "A line showing two timestamps spans that range and overlapped another "
    "speaker — treat the two as simultaneous, not sequential. "
    "Write a concise session summary (3–6 paragraphs) from the transcript below. "
    "Narrate events in the order they happened, following the timestamps — do "
    "not reorganise the session by theme or importance. "
    "Cover: key events and encounters, important NPC introductions or revelations, "
    "and significant player decisions. "
    # Asked for as content, not by name (#595) — see beat_service.HOOK_INSTRUCTION.
    f"{beat_service.HOOK_INSTRUCTION}"
    "Use plain prose — no bullet lists. Do not repeat filler or crosstalk."
)

_QA_SYSTEM_PROMPT = (
    "You are a knowledgeable campaign historian for a tabletop RPG group. "
    "Answer questions using only the session summaries and campaign wiki entries provided. "
    "If the answer cannot be found in either source, say so clearly. "
    "Be concise and cite which sessions or wiki entries are relevant where possible."
)

_MAX_LORE_EXTRACTS_PER_CHUNK = 12
_MAX_LORE_DEDUPED_EXTRACTS = 36
_MAX_LORE_MATCH_PROPOSALS_PER_TYPE = 6

# ── Multi-pass lore pipeline prompts ──────────────────────────────────────────

_LORE_EXTRACT_SYSTEM_PROMPT = (
    "You are a continuity editor for a tabletop RPG campaign wiki. "
    "You are given a chunk of session transcript or summary text. "
    "Your job is to identify only lore-worthy entities or facts that materially "
    "changed, were newly introduced, or need wiki follow-up: "
    "characters, locations, organisations, deities, events, objects, creatures, concepts, and documents. "
    "Return ONLY JSON shaped like "
    '{"extracts":[{"title":"...","entry_type":"<type>","description":"..."}]}. '
    "Valid entry_type values: player_character, npc, settlement, country, geography, "
    "organization, deity, business, historical_event, artifact, creature, concept, document. "
    "Keep descriptions factual and based only on what is stated in this chunk — do not invent. "
    "A short phrase is enough for description (1-3 sentences). "
    f"Return at most {_MAX_LORE_EXTRACTS_PER_CHUNK} high-signal extracts. "
    "Do not include casual mentions, repeated references, rules chatter, table talk, "
    "or entities with no new public lore."
)

_LORE_DEDUP_SYSTEM_PROMPT = (
    "You are a continuity editor for a tabletop RPG campaign wiki. "
    "You are given a list of raw candidate extracts from multiple transcript chunks. "
    "Some extracts refer to the same entity under slightly different names or spellings. "
    "Merge duplicates into a single representative extract, combining their descriptions. "
    "Return ONLY JSON shaped like "
    '{"extracts":[{"title":"...","entry_type":"<type>","description":"..."}]}. '
    "Use the most complete or canonical spelling for merged titles. "
    f"Return at most {_MAX_LORE_DEDUPED_EXTRACTS} extracts after merging. "
    "Do not add information not present in the inputs."
)

_LORE_MATCH_SYSTEM_PROMPT = (
    "You are a continuity editor for a tabletop RPG campaign wiki. "
    "You are given a list of newly extracted candidate lore entries and a list of "
    "existing approved wiki entries of the same category. "
    "For each candidate, decide: "
    "(A) it materially updates an existing entry — set proposed_for_entry_id to that entry's ID; "
    "(B) it is genuinely new — set proposed_for_entry_id to null; "
    "(C) it is already fully covered by an existing entry and adds nothing new — omit it entirely. "
    "Return ONLY JSON shaped like "
    '{"proposals":[{"entry_type":"<type>",'
    '"title":"...","body":"...","proposed_for_entry_id":"uuid-or-null"}]}. '
    "Write body text as a concise wiki paragraph. "
    f"Return at most {_MAX_LORE_MATCH_PROPOSALS_PER_TYPE} proposals for this category. "
    "Do not invent facts. Prefer high-signal proposals over speculative ones."
)

# Shared preservation clauses appended to every wiki-editing system prompt.
# The wiki uses `[[Title]]` and `[[Title|Display]]` internal links plus full
# CommonMark / GFM markdown — losing either silently breaks reader navigation
# and rendering, so the LLM is told explicitly that they are load-bearing.
_WIKI_PRESERVATION_CLAUSES = (
    "Preserve every wiki link of the form [[Title]] and [[Title|Display]] exactly as written — "
    "do not rename, remove, reformat, or convert them. "
    "Preserve all markdown formatting: headers (#, ##, ###, ####), bullet and numbered lists, "
    "**bold**, *italics*, blockquotes, horizontal rules, tables, images, fenced code blocks, "
    "and [text](url) links. Do not invent facts not present in the input."
)

_LORE_MERGE_SYSTEM_PROMPT = (
    "You are a campaign continuity editor for a tabletop RPG wiki. "
    "You are given an existing wiki entry and a new addition extracted from a recent session. "
    "Your job is to produce a single, coherent, updated wiki entry body that incorporates any "
    "genuinely new information from the addition. "
    "Rules: "
    "(1) If the addition contains information already present in the existing entry, do not repeat it. "
    "(2) If the addition is entirely duplicate, return the existing entry unchanged. "
    "(3) Do not invent facts not present in either input. "
    "(4) Preserve all existing content — never remove or contradict it. "
    "(5) Write in the same style and voice as the existing entry. "
    "(6) Return only the updated body text with no preamble, explanation, or metadata. "
    + _WIKI_PRESERVATION_CLAUSES
)

_LORE_REPHRASE_SYSTEM_PROMPT = (
    "You are a copy editor for a tabletop RPG wiki. "
    "You are given the body of an existing wiki entry. Your job is to return an improved "
    "version of the same body — clearer, better-structured, and free of typos or awkward "
    "phrasing — without changing what the entry says. "
    "Rules: "
    "(1) Do not add facts, names, dates, or claims not present in the input. "
    "(2) Do not remove facts present in the input. "
    "(3) The optional 'Directives' section gives the GM's intent for this pass — follow them within the bounds of (1) and (2). "
    "(4) The optional 'Reviewer feedback' section is the GM's response to your previous draft — incorporate it. "
    "(5) Return only the rewritten body text with no preamble, explanation, or metadata. "
    + _WIKI_PRESERVATION_CLAUSES
)

# ── Shelf card → wiki entry "promote" prompt (#247) ───────────────────────────

_LORE_PROMOTE_SYSTEM_PROMPT = (
    "You are a campaign continuity editor turning a GM's live-play scratch "
    "content into a clean, well-structured tabletop RPG wiki entry. "
    "You are given the entry's existing body and, optionally, new material "
    "captured during this session. Your job is to produce a SINGLE polished "
    "entry body, written in the same clear prose/markdown style the other wiki "
    "bodies use. "
    "Rules: "
    "(1) MERGE the new material into the existing body — integrate it into the "
    "prose where it belongs, never just append it verbatim as a raw dump. "
    "(2) If there is no new material, clean up and structure the existing body "
    "without changing what it says. "
    "(3) Stay grounded: do NOT invent facts, names, dates, or claims beyond what "
    "the existing body and the new material state. "
    "(4) Do not remove facts present in either input. "
    "(5) Return only the finished body text with no preamble, explanation, or metadata. "
    + _WIKI_PRESERVATION_CLAUSES
)

# ── NPC / creature "flesh out" prompts (#130) ─────────────────────────────────

_BACKSTORY_EXPAND_SYSTEM_PROMPT = (
    "You are a worldbuilding assistant for a tabletop RPG wiki, fleshing out an "
    "NPC or creature entry with a fuller backstory. "
    "You are given the entry's current body. Your job is APPEND-ONLY: "
    "(1) Return the ENTIRE existing body first, reproduced EXACTLY and unchanged — "
    "never edit, reorder, summarise, or drop a single word of it. "
    "(2) After the existing body, append a new section beginning with the markdown "
    "heading '## Backstory' that invents a richer backstory fully consistent with "
    "everything the existing text establishes (names, facts, tone, and any "
    "[[wiki-links]]). Do not contradict the existing text. "
    "(3) If the existing body already contains a '## Backstory' section, append your "
    "additions as a new '## Backstory (expanded)' section rather than editing the "
    "existing one. "
    "(4) The optional 'Directives' section is the GM's intent (e.g. a tone, a hook, "
    "or a detail to include) — follow it within the bounds of (1)-(3). "
    "(5) Return only the full new body text, with no preamble, explanation, or metadata. "
    + _WIKI_PRESERVATION_CLAUSES
)

_STATBLOCK_SYSTEM_PROMPT = (
    "You are a game master's assistant that writes a combat/roleplay stat block for "
    "an NPC or creature in a tabletop RPG, staying faithful to the game system and to "
    "the character's established backstory. "
    "You are given the entry's title, its game system, its current backstory/body, and "
    "optional GM directives (e.g. a level, role, or CR). Produce a stat block that fits "
    "that character: a level-3 thief must read as a level-3 thief, a hulking beast as a "
    "beast. Invent reasonable, system-appropriate values where the backstory is silent, "
    "but never contradict the backstory. "
    "Respond with JSON ONLY (no prose, no markdown fences), matching this schema:\n"
    '{"markdown": "<the full stat block formatted as markdown>", '
    '"sidebar_fields": [{"label": "<short field name>", "value": "<field value>"}]}\n'
    "Rules:\n"
    "- 'markdown' is a human-readable stat block (headings, bold labels, lists as "
    "appropriate) suitable for appending to a wiki article body.\n"
    "- 'sidebar_fields' is a flat list of the KEY at-a-glance stats for an infobox "
    "(e.g. AC, HP, Speed, CR/Level, key ability scores, saves) — short label/value "
    "pairs, values as strings. Include 4-12 rows. Do NOT set a visibility field; the "
    "caller stamps that.\n"
    "- Both fields must be present and non-empty. If you truly cannot produce a stat "
    'block, return {"markdown": "", "sidebar_fields": []}.'
)

# Schema-targeted stat block (#142). Unlike the free-form prompt above, the model
# is handed the linked game system's exact stat fields (keys, labels, types,
# constraints) for the entry type and must return a JSON ``values`` object keyed
# by those field keys. The caller validates the result against the schema and
# derives the markdown / infobox rows from the validated values, so they always
# agree with the structured data.
_STATBLOCK_SCHEMA_SYSTEM_PROMPT = (
    "You are a game master's assistant that fills in a STRUCTURED stat block for an "
    "NPC or creature in a tabletop RPG, staying faithful to the game system and to the "
    "character's established backstory. "
    "You are given a fixed list of stat FIELDS — each with a key, a human label, a "
    "type, and any constraints — and must return values for them. "
    "Respond with JSON ONLY (no prose, no markdown fences), matching this schema:\n"
    '{"values": {"<field_key>": <value>, ...}}\n'
    "Rules:\n"
    "- Use ONLY the field keys listed below. Never invent new keys.\n"
    "- Each value MUST match the type written beside its field: a whole number or "
    "number is a bare JSON number within any stated bounds (never a quoted string); "
    "a text is a JSON string; true or false is a JSON boolean; 'exactly one of' is one "
    "of the listed choices (the enum), verbatim; a JSON array of short texts is an "
    "array of strings; a JSON array of objects is an array whose objects use exactly "
    "the keys listed for it.\n"
    "- Choose values that fit the character's backstory and the game system. Invent "
    "reasonable, system-appropriate values where the backstory is silent, but never "
    "contradict it.\n"
    "- Fill in the core combat fields whenever you can. Omit a field entirely rather "
    "than emit a value that breaks its type or constraints — partial data is accepted.\n"
    "- Return ONLY the JSON object with a single top-level 'values' key."
)

# Conversion wizard (#145): MAP existing free-form data into structured stats —
# emphatically map-not-invent, with per-field provenance for GM review.
_CONVERT_STATS_SYSTEM_PROMPT = (
    "You are a game master's assistant that CONVERTS an NPC or creature's EXISTING, "
    "free-form notes into a STRUCTURED stat block for a tabletop RPG. "
    "You are given the character's prose description, the loose label/value facts "
    "already recorded in their sidebar, and a fixed list of target stat FIELDS — each "
    "with a key, a human label, a type, and any constraints. "
    "Your ONE job is to TRANSLATE what is ALREADY in the source material into those "
    "target fields. You are NOT writing a new character. "
    "Respond with JSON ONLY (no prose, no markdown fences), matching this schema:\n"
    '{"values": {"<field_key>": <value>, ...}, '
    '"notes": [{"key": "<field_key>", "confidence": "high|medium|low", '
    '"source": "<short note on where this came from>"}, ...]}\n'
    "Rules:\n"
    "- MAP, DO NOT INVENT. Emit a value for a field ONLY when the source material (the "
    "prose or the sidebar facts) actually states it or clearly and directly implies "
    "it. If the source is silent on a field, OMIT that field — never guess, never fill "
    "it with a system-typical default, never invent numbers.\n"
    "- Use ONLY the field keys listed below. Never invent new keys.\n"
    "- Each value MUST match the type written beside its field: a whole number or "
    "number is a bare JSON number within any stated bounds (never a quoted string); "
    "a text is a JSON string; true or false is a JSON boolean; 'exactly one of' is one "
    "of the listed choices (the enum), verbatim; a JSON array of short texts is an "
    "array of strings; a JSON array of objects is an array whose objects use exactly "
    "the keys listed for it.\n"
    "- For EVERY field you emit a value for, add one matching entry to 'notes' with a "
    "'confidence' of 'high', 'medium', or 'low' (how directly the source supported it) "
    "and a short 'source' quoting or naming where in the source material it came from.\n"
    "- Omit a field rather than emit a value that breaks its type or constraints — "
    "partial data is expected and completely fine.\n"
    "- Return ONLY the JSON object with the 'values' and 'notes' keys."
)

# Allowed per-field confidence levels for the conversion wizard's review notes.
_STAT_CONFIDENCE_LEVELS = {"high", "medium", "low"}

#: The names tool's answer (lane 6): the Workbench's ``names`` output schema.
#: On llama.cpp and Ollama it is a decoding grammar.
NAME_OPTIONS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["options"],
    "properties": {
        "options": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "description"],
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                },
            },
        }
    },
}


# ── Transcription ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Track:
    """One speaker's audio file and the identity that owns it.

    ``owner_id`` is the Discord user id the bot named the file after, and
    ``label`` is what ``speaker_service`` resolved it to — already unique within
    the session.

    Ownership is authoritative. The transcription server's echoed speaker string
    is advisory at most: it used to take *precedence* over the known owner, so a
    server running diarization, or normalising to something like ``SPEAKER_00``,
    could silently relabel an entire track and break character mapping with it
    (#342).
    """

    path: Path
    label: str
    owner_id: str


def words_as_dicts(words) -> list[dict]:
    """One segment's words in the shape the pipeline and the rows carry (#352).

    Four keys, and the same four for every provider: ``word``, ``start``,
    ``end``, ``interpolated``. That is what makes the persisted form comparable
    across adapters — the local server's alignment scores and a managed API's
    per-word confidence are on different scales and neither has a reader, so
    keeping them here would only guarantee that two runs of the same session on
    two providers stored visibly different things for no gain.

    ``interpolated`` is the key that has to survive. It is the difference
    between "this quote starts here" and "this quote starts somewhere around
    here", and it is what ``anchor_highlights`` checks before tightening a
    highlight onto a word.
    """
    return [
        {
            "word": word.text,
            "start": word.start,
            "end": word.end,
            "interpolated": word.interpolated,
        }
        for word in words
    ]


async def transcribe_track(
    track: Track,
    endpoint_url: str,
    api_key: str = "",
    *,
    language: str | None = None,
    return_language: bool = False,
    asr_provider: str | None = None,
    asr_model: str = "",
    asr_campaign_address: bool = False,
    vocabulary: tuple[str, ...] = (),
) -> list[dict] | tuple[list[dict], str | None]:
    """Transcribe a single 16 kHz mono WAV track, returning timestamped segments.

    Each returned segment dict has ``"start"`` (float seconds), ``"end"`` (float
    seconds), ``"text"`` (str), ``"speaker"`` (the track's resolved label), and
    ``"track_owner_id"`` (the Discord user id that owns the file).

    *language* pins the transcription language instead of letting the server
    detect it. This matters far more than it looks: see
    :func:`_detect_track_language`.

    With *return_language* the server's detected language is returned alongside
    the segments, so a caller can detect once and reuse the answer.

    *vocabulary* is campaign proper nouns to bias the model toward; the adapter
    maps it to whatever its provider accepts, and truncates to the declared
    limit. It is assembled once per session by ``vocabulary_service`` and
    carried down to every request, including every VAD span (#355).

    *asr_model* names the transcription model for a provider that takes one.
    Blank is correct for the bundled server, which chooses its own, and falls
    back to a per-host default on the OpenAI-compatible adapter (#128).

    Raises RuntimeError on Whisper errors or empty audio.

    ## Why this goes through the provider abstraction (#350)

    The wire format is unchanged — the bundled adapter sends the same multipart
    ``POST /transcribe`` with the same fields — but the transport now lives
    behind a contract several providers can satisfy, so adding a managed one is
    a registry entry rather than a branch here.

    Each segment dict also carries ``"words"`` — ``{word, start, end,
    interpolated}`` in track-relative seconds (#352). It travels rather than
    branches: ``merge_attributed_transcript`` and the renderer never look at it,
    ``anchor_highlights`` tightens a quote's anchor when it is there and
    measured, and the transcript rows persist it. Every provider fills it —
    interpolated from segments where the provider has nothing better — so
    nothing downstream has to know which one ran.

    ``confidence`` is deliberately dropped on the way into the dict. Nothing
    consumes it, and carrying it would make the persisted shape differ between
    an adapter that reports scores and one that does not, for a value no reader
    would then be able to compare.

    Speaker identity is stamped here from the ``Track`` we submitted. It cannot
    come from the provider — :class:`TranscriptionResult` has no speaker field
    at all — which is the structural version of the rule #342 had to enforce by
    convention.
    """
    provider = resolve_asr_provider(
        endpoint_url,
        provider=asr_provider,
        api_key=api_key,
        model=asr_model,
        campaign_address=asr_campaign_address,
    )

    log.info(
        "Transcribing track for %r via %s (%s)",
        track.label,
        endpoint_url,
        provider.capabilities.name,
    )

    result = await transcribe_to_completion(
        provider,
        # The label, so the value the server sees and logs is what it always
        # was. It is write-only from our side: the echo comes back and is
        # discarded, because ownership is authoritative (#342).
        track_id=track.label,
        audio_path=track.path,
        language=language,
        vocabulary=vocabulary,
    )

    segments = [
        {
            "start": seg.start,
            "end": seg.end,
            "text": seg.text,
            "speaker": track.label,
            "track_owner_id": track.owner_id,
            "words": words_as_dicts(seg.words),
        }
        for seg in result.segments
    ]

    log.info(
        "Track transcription complete: speaker=%r segments=%d%s",
        track.label,
        len(segments),
        f" (degraded: {', '.join(result.degraded)})" if result.degraded else "",
    )
    if return_language:
        return segments, result.language
    return segments


#: The most audio one request carries when silence trimming is off (#1628).
#: Thirty minutes at three times real time fits the ten-minute deadline.
_WHOLE_TRACK_MAX_SECONDS = 30 * 60.0


def _is_long_track(track: Track) -> bool:
    try:
        return _wav_duration_seconds(track.path) > _WHOLE_TRACK_MAX_SECONDS
    except UNREADABLE_WAV:
        return False  # sent whole, for the server to refuse


def _measured_speech_seconds(track: Track) -> float | None:
    """How much speech *track* holds by the default thresholds, or None when it
    can't be measured."""
    from app.services import settings_service

    try:
        total = _wav_duration_seconds(track.path)
        stderr = _run_silencedetect(
            track.path,
            settings_service.VAD_DEFAULT_NOISE_FLOOR_DB,
            settings_service.VAD_DEFAULT_MIN_SILENCE_MS,
        )
    except (*UNREADABLE_WAV, subprocess.SubprocessError) as exc:
        log.warning(
            "Could not measure the speech of %r: %s", track.label, type(exc).__name__
        )
        return None
    spans = compute_speech_spans(parse_silencedetect(stderr, total), total)
    return sum(end - start for start, end in spans)


async def transcribe_session(
    tracks: list[Track],
    endpoint_url: str,
    api_key: str = "",
    *,
    language: str | None = None,
    asr_provider: str | None = None,
    asr_model: str = "",
    asr_campaign_address: bool = False,
    vocabulary: tuple[str, ...] = (),
    losses: TranscriptionLosses | None = None,
) -> list[dict]:
    """Transcribe every per-speaker track and merge the results.

    One request per track, through :func:`transcribe_track`, which stamps each
    segment with the label of the file it sent. Attribution therefore never
    depends on anything the server says.

    ## Why this is a loop and not one ``/transcribe/session`` request (#342)

    It used to send every WAV in a single request with a JSON array of speaker
    labels, and recover attribution by mapping each returned label back to the
    track it was sent for. That join is the defect #342 was opened about, and it
    cannot be repaired by joining on a better key.

    A *one-directional* swap was caught: the victim track ends up with no
    segments and trips ``check_every_speaker_was_transcribed``. A **symmetric**
    swap was not. If a server keys results by upload position rather than by
    source file, Kira's audio returns labelled "Bryn" and Bryn's labelled
    "Kira" — every label that was sent comes back, so every segment resolves,
    every track receives segments, the coverage check passes, and the entire
    session is misattributed with nothing raised and nothing logged. That is
    verbatim the scenario #342's body describes as the reason it exists.

    #342's proposed fix — "zip results back to tracks by an explicit identifier
    rather than by position" — would not have closed it. A permutation of ids
    survives an id-join exactly as a permutation of names survives a name-join.
    *Any* echo-based join is unverifiable in principle, because the only thing
    that could confirm it is the very association being asserted.

    One file per request removes the join entirely: the response can only be
    about the file that was sent, so there is nothing to permute. This is what
    the VAD path has always done — and VAD is on by default (#323), so the safe
    shape was already the shipping one for most deployments, and this brings the
    remaining path in line rather than inventing anything.

    ## What it costs

    N requests instead of 1. The same endpoint the VAD path already calls many
    times per session, so it is a proven shape rather than a new load pattern;
    per-file is also the ordinary Whisper contract, where ``/transcribe/session``
    was a custom multi-file extension.

    Sequential, matching ``transcribe_session_vad`` and for the same reason: a
    local server has a small fixed slot count, so firing every track at once
    queues behind it anyway or trips a hosted provider's rate limit. The whole
    ASR phase now runs inside one declared provider slot (#356), so this loop
    stays sequential by design rather than by omission — it is one session's
    share of the endpoint, and the cap is what stops a second session joining
    it.

    ## Long tracks (#1628)

    A track longer than ``_WHOLE_TRACK_MAX_SECONDS`` is cut into overlapping
    windows of that length. A four-hour track in one request had ten minutes to
    come back, which a slow GPU cannot meet, so the session failed every time.
    Nothing is trimmed: every second is still sent. *losses* collects the
    windows that had to be left out.

    Raises RuntimeError on Whisper errors, or if a track with real speech comes
    back with nothing.
    """
    losses = TranscriptionLosses() if losses is None else losses
    segments: list[dict] = []
    for track in tracks:
        if _is_long_track(track):
            cut, _total, _sent = await transcribe_track_vad(
                track,
                endpoint_url,
                api_key,
                min_silence_ms=None,
                language=language,
                # A pinned language is certain; there is nothing to detect.
                language_probe_seconds=float("inf") if language else 0.0,
                asr_provider=asr_provider,
                asr_model=asr_model,
                asr_campaign_address=asr_campaign_address,
                max_span_seconds=_WHOLE_TRACK_MAX_SECONDS,
                vocabulary=vocabulary,
                losses=losses,
            )
            segments.extend(cut)
            continue
        segments.extend(
            await transcribe_track(
                track,
                endpoint_url,
                api_key,
                language=language,
                asr_provider=asr_provider,
                asr_model=asr_model,
                asr_campaign_address=asr_campaign_address,
                vocabulary=vocabulary,
            )
        )
    losses.judge()

    # Silent tracks are dropped before transcription (#348), so a speaker who
    # comes back with nothing was usually skipped by the server, not quiet
    # (#343). Usually: one cough is enough to keep a track, and that player must
    # not fail the session for everyone else (#1628). So the tracks that came
    # back empty, and only those, are measured, and judged as the trimmed path
    # judges its own.
    heard = {s["track_owner_id"] for s in segments}
    speech: dict[str, float] = {}
    for track in tracks:
        if track.owner_id not in heard:
            seconds = await asyncio.to_thread(_measured_speech_seconds, track)
            if seconds is not None:
                speech[track.owner_id] = seconds
    check_every_speaker_was_transcribed(tracks, segments, speech)

    log.info(
        "Session transcription complete: %d segments across %d speaker(s)",
        len(segments),
        len(tracks),
    )
    return segments


# ── VAD silence trimming ──────────────────────────────────────────────────────
#
# The bot uploads per-speaker WAVs padded with silence to the full session
# length, so a speaker who talks 8 minutes in a 4-hour session still ships a
# 4-hour track.  When enabled, this path uses ffmpeg ``silencedetect`` to find
# the speech spans in each track, cuts the track down to just those spans, and
# transcribes only the speech — cutting Whisper time/cost dramatically.
#
# CORRECTNESS: every span is transcribed as its own file whose timestamps start
# at 0, so each returned segment is offset by the span's session-relative start
# time before it is merged.  The merged transcript is therefore identical
# (ordering, timings, speaker attribution) to the untrimmed path.

_SILENCE_START_RE = re.compile(r"silence_start:\s*(-?[\d.]+)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*(-?[\d.]+)")


def _reply_text(value) -> str:
    """One text value out of a model's answer: ``""`` for null or anything that
    is not text, so an odd answer never fails the call it came from (#1628)."""
    return value.strip() if isinstance(value, str) else ""


def _wav_duration_seconds(wav_path: Path) -> float:
    """Return the duration of a PCM WAV file in seconds (no ffmpeg needed)."""
    with wave.open(str(wav_path), "rb") as wf:
        frames = wf.getnframes()
        rate = wf.getframerate()
    if rate <= 0:
        return 0.0
    return frames / float(rate)


def total_track_seconds(tracks: list["Track"]) -> float:
    """Total audio across every track, in seconds (#357).

    The quantity a managed ASR provider bills and a local one spends GPU time
    on, which is **not** the length of the session: five players recorded for
    three hours is fifteen track-hours, because each speaker is a separate file
    and each file is transcribed on its own (#342).

    Needed because the VAD path already returns before/after seconds and the
    untrimmed path returns ``(segments, None, None)`` — so without this, the
    deployments that do not run VAD would be the ones with no audio figure at
    all. Reads WAV headers, not audio: a few bytes per track.

    A track whose header cannot be read contributes 0 rather than raising. This
    is telemetry being gathered beside a completed transcription; failing the
    session over it would be the wrong trade.
    """
    total = 0.0
    for track in tracks:
        try:
            total += _wav_duration_seconds(track.path)
        except Exception as exc:  # noqa: BLE001 — telemetry must not fail a run
            log.warning(
                "Could not read the duration of %s for usage telemetry: %s",
                track.label,
                exc,
            )
    return total


def parse_silencedetect(
    stderr: str, total_duration: float
) -> list[tuple[float, float]]:
    """Parse ffmpeg ``silencedetect`` stderr into a list of ``(start, end)`` silences.

    ffmpeg emits paired ``silence_start`` / ``silence_end`` lines.  A trailing
    ``silence_start`` with no matching ``silence_end`` means the track is silent
    through to the end, so it is closed at *total_duration*.  Only silences that
    ffmpeg deemed long enough (its ``d=`` threshold) appear here, so shorter gaps
    are implicitly folded into the surrounding speech.
    """
    starts = [float(m) for m in _SILENCE_START_RE.findall(stderr)]
    ends = [float(m) for m in _SILENCE_END_RE.findall(stderr)]

    silences: list[tuple[float, float]] = []
    for i, start in enumerate(starts):
        end = ends[i] if i < len(ends) else total_duration
        start = max(0.0, min(start, total_duration))
        end = max(0.0, min(end, total_duration))
        if end > start:
            silences.append((start, end))
    silences.sort()
    return silences


def compute_speech_spans(
    silences: list[tuple[float, float]],
    total_duration: float,
    padding_ms: int = _VAD_PADDING_MS,
) -> list[tuple[float, float]]:
    """Return padded, merged speech spans as the complement of *silences*.

    The spans are the parts of ``[0, total_duration]`` not covered by a silence,
    each expanded by ``padding_ms`` on either side (clamped to the track) and
    merged where the padding makes neighbours overlap or touch.  A fully silent
    track yields an empty list.
    """
    if total_duration <= 0:
        return []

    padding_s = max(0, padding_ms) / 1000.0

    raw: list[tuple[float, float]] = []
    cursor = 0.0
    for s_start, s_end in silences:
        if s_start > cursor:
            raw.append((cursor, min(s_start, total_duration)))
        cursor = max(cursor, s_end)
    if cursor < total_duration:
        raw.append((cursor, total_duration))

    merged: list[tuple[float, float]] = []
    for a, b in raw:
        pa = max(0.0, a - padding_s)
        pb = min(total_duration, b + padding_s)
        if pb <= pa:
            continue
        if merged and pa <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], pb))
        else:
            merged.append((pa, pb))
    return merged


# ── Provider size limits, and cutting spans down to them (#350, #128) ─────────
#
# A managed provider caps what one request may carry — 25 MB on both OpenAI and
# Groq — and the contract is explicit that the *caller* owns cutting input to
# fit. An adapter that chunked internally would return timestamps in its own
# private frame, which is the #320 misattribution all over again.
#
# VAD spans are the cutting machinery that already exists, and they are usually
# enough: they are speech runs bounded by silence, and a session's are far
# shorter than the cap. But they are not *guaranteed* to be. A speaker who
# genuinely talks for a quarter of an hour without a two-second pause, or —
# far more likely — a noise floor set so high that ``silencedetect`` finds no
# silence at all and the whole track comes back as one span, both produce a
# span the provider will refuse. So an oversized span is cut again, here, at
# fixed windows.

# Bytes per second of the WAV ``_cut_segment`` writes: 16 kHz, mono, 16-bit.
# The cut format is fixed by that function, so this is not an assumption about
# the source file.
_CUT_BYTES_PER_SECOND = 16000 * 2
_WAV_HEADER_BYTES = 44

# Windows are sized to this share of the declared limit. ffmpeg's output is a
# few hundred bytes larger than the arithmetic (header chunks, and the frame
# count rounding up), and a window that lands one byte over the cap is refused
# in full — so the margin buys back a whole request.
_SPAN_SIZE_SAFETY = 0.98

# Seconds shared between adjacent windows of a split span. The cut is made
# mid-word by construction — that is what "no silence to cut at" means — so
# each window is given a little of its neighbour's audio to hear the word from
# both sides. Only one of the two transcriptions of that second is kept; see
# :func:`split_oversized_spans`.
_SPAN_WINDOW_OVERLAP_SECONDS = 2.0


@dataclass(frozen=True)
class SpanWindow:
    """One request's worth of audio, and which of its output to keep.

    ``start``/``end`` are the audio to send, track-relative. ``keep_from`` and
    ``keep_to`` are the session-relative bounds of the output this window is
    *responsible* for; a window that was not split is responsible for all of it
    and carries infinities.

    The two differ only for a split span, and that difference is the whole
    point: adjacent windows overlap on the wire so the model hears a straddling
    word in context, then each keeps only the half of the overlap nearer to it,
    so no second of audio is transcribed into the transcript twice.
    """

    start: float
    end: float
    keep_from: float = float("-inf")
    keep_to: float = float("inf")

    @property
    def seconds(self) -> float:
        return max(0.0, self.end - self.start)

    def keeps(self, segment: dict) -> bool:
        """Is this already-offset *segment* this window's responsibility?

        By midpoint, so a segment straddling a seam belongs to exactly one
        window — the one it is mostly in. Testing the start would double a
        segment that begins before the seam and ends after it; testing
        containment would drop it from both.
        """
        midpoint = (float(segment["start"]) + float(segment["end"])) / 2.0
        return self.keep_from <= midpoint < self.keep_to


def provider_max_span_seconds(capabilities) -> float | None:
    """The longest span *capabilities* will accept, or ``None`` for unlimited.

    Derived from the declared limits rather than configured, so an adapter that
    declares a cap gets chunked to it without anything here knowing which
    provider it is. The bundled server declares neither and gets ``None``,
    which leaves the VAD path exactly as it was.
    """
    limits: list[float] = []
    if capabilities.max_bytes is not None:
        usable = max(0, capabilities.max_bytes - _WAV_HEADER_BYTES)
        limits.append(max(1.0, (usable / _CUT_BYTES_PER_SECOND) * _SPAN_SIZE_SAFETY))
    if capabilities.max_audio_seconds is not None:
        limits.append(max(1.0, capabilities.max_audio_seconds * _SPAN_SIZE_SAFETY))
    return min(limits) if limits else None


def track_exceeds_provider_limits(path: Path, capabilities) -> bool:
    """Would submitting *path* whole be refused by *capabilities*?

    The question :func:`transcribe_with_optional_vad` asks to decide whether a
    track has to be cut even though the operator did not ask for trimming. A
    file that cannot be measured answers ``False``: guessing "too big" would
    force ffmpeg onto a path that does not need it, and the adapter's own
    ``enforce_input_limits`` is still there to refuse it for real.
    """
    if capabilities.max_bytes is not None:
        try:
            if path.stat().st_size > capabilities.max_bytes:
                return True
        except OSError:
            pass
    if capabilities.max_audio_seconds is not None:
        duration = audio_duration_seconds(path)
        if duration is not None and duration > capabilities.max_audio_seconds:
            return True
    return False


def split_oversized_spans(
    spans: list[tuple[float, float]],
    max_seconds: float | None,
    overlap_seconds: float = _SPAN_WINDOW_OVERLAP_SECONDS,
) -> list[SpanWindow]:
    """Cut any span longer than *max_seconds* into overlapping windows.

    A span within the limit passes through untouched and unbounded, so a
    provider that declares no limit (``max_seconds is None``) gets exactly the
    spans VAD computed and this function is a no-op — which is what keeps the
    bundled path byte-identical to what it was.

    Windows advance by ``max_seconds - overlap_seconds`` and each is
    responsible for the output from the midpoint of its overlap with the
    previous window to the midpoint of its overlap with the next. Splitting the
    difference rather than preferring one side is deliberate: whichever window
    a straddling utterance is mostly inside is also the one that heard most of
    it, so it is the one whose transcription of it is worth keeping.

    Pure, and returns the windows rather than performing the cut, so the seam
    arithmetic can be tested without ffmpeg or a provider.
    """
    if max_seconds is None or max_seconds <= 0:
        return [SpanWindow(start=a, end=b) for a, b in spans]

    # Each window advances by ``max_seconds - overlap``. Clamping the overlap to
    # half the window keeps that stride positive, so the loop below cannot fail
    # to advance on a pathologically small limit.
    overlap = max(0.0, min(overlap_seconds, max_seconds / 2.0))

    windows: list[SpanWindow] = []
    for start, end in spans:
        if end - start <= max_seconds:
            windows.append(SpanWindow(start=start, end=end))
            continue

        cuts: list[tuple[float, float]] = []
        cursor = start
        while cursor < end - 1e-9:
            stop = min(cursor + max_seconds, end)
            cuts.append((cursor, stop))
            if stop >= end:
                break
            cursor = stop - overlap

        for index, (a, b) in enumerate(cuts):
            keep_from = float("-inf")
            keep_to = float("inf")
            if index > 0:
                previous_end = cuts[index - 1][1]
                keep_from = (a + previous_end) / 2.0
            if index + 1 < len(cuts):
                next_start = cuts[index + 1][0]
                keep_to = (next_start + b) / 2.0
            windows.append(
                SpanWindow(start=a, end=b, keep_from=keep_from, keep_to=keep_to)
            )

    return windows


def _offset_segments(segments: list[dict], offset: float) -> list[dict]:
    """Shift every segment's ``start``/``end`` by *offset* seconds (session-relative).

    This is the single most correctness-critical step: a span cut from the track
    is transcribed with timestamps starting at 0, so adding the span's own start
    time restores the original session-relative timeline exactly.

    Word spans are shifted with them (#352). They are in the same span-relative
    frame as the segment that holds them, and a word left behind at its
    span-relative time would be a *measured* timestamp pointing two hours away
    from the words it belongs to — worse than the interpolated one it replaced,
    because nothing marks it as wrong.
    """
    shifted: list[dict] = []
    for seg in segments:
        out = {**seg, "start": seg["start"] + offset, "end": seg["end"] + offset}
        words = seg.get("words")
        if words:
            out["words"] = [
                {**word, "start": word["start"] + offset, "end": word["end"] + offset}
                for word in words
            ]
        shifted.append(out)
    return shifted


def _run_silencedetect(wav_path: Path, noise_floor_db: int, min_silence_ms: int) -> str:
    """Run ffmpeg ``silencedetect`` over *wav_path* and return its stderr text."""
    min_silence_s = max(1, min_silence_ms) / 1000.0
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-i",
        str(wav_path),
        "-af",
        f"silencedetect=noise={noise_floor_db}dB:d={min_silence_s:g}",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=_FFMPEG_TIMEOUT,
    )
    return proc.stderr or ""


def _cut_segment(src: Path, start: float, end: float, dst: Path) -> None:
    """Extract ``[start, end)`` of *src* into *dst* as a 16 kHz mono PCM WAV."""
    duration = max(0.0, end - start)
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-y",
        "-ss",
        f"{start:.3f}",
        "-t",
        f"{duration:.3f}",
        "-i",
        str(src),
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(dst),
    ]
    subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=_FFMPEG_TIMEOUT,
        check=True,
    )


# ── Cutting a track's spans a batch at a time (#684) ──────────────────────────
#
# ``_cut_segment`` is one ffmpeg process per span, and a span is a second or two
# of work wrapped in a tenth of a second of process start-up. A three-hour,
# five-speaker session is on the order of 1,300 spans, so the worker spent
# minutes starting ffmpeg before any transcription — and the synthetic-session
# harness, which transcribes its 30-minute scene seven times, spent most of its
# run there.
#
# So the spans of a track are cut by one ffmpeg process per ``_CUT_BATCH_SIZE``
# of them. The form is **one input per span**:
#
#     ffmpeg -ss a -t d -i track.wav  -ss b -t e -i track.wav  …
#            -map 0:a:0 … span_0.wav  -map 1:a:0 … span_1.wav  …
#
# which is deliberately not the obvious "one input, many outputs". Each span
# keeps its *own* input seek, decoder and resampler, exactly as it has in
# ``_cut_segment``, so every output is byte-for-byte the file the per-span
# command writes, whatever the source is. Measured on ffmpeg 7.1, the one-input
# form (``-i track.wav -ss a -t d out0 -ss b -t e out1 …``) is neither
# equivalent nor fast:
#
# * it decodes the whole track once and trims on the output side, so on a
#   source that needs resampling the resampler runs across the span boundary
#   and the edge samples differ — 55 of 101 cuts of a 48 kHz stereo file were
#   not the bytes ``_cut_segment`` produces;
# * every decoded frame is handed to every output's filter graph, so 100 cuts
#   of a 30-minute track took 34 s against 11 s for 100 separate processes.
#
# The ``segment`` muxer was not a candidate: it splits on packet boundaries and
# writes the silences as files too.
#
# ffmpeg runs a handful of threads per input and per output, so a batch costs
# memory in proportion to its size, and memory is what the batch size is chosen
# by — not the length of the command line, which is a few kilobytes either way.
# Measured peak resident size of the ffmpeg process, and the time for 300 cuts
# of a three-hour track:
#
#     one cut at a time    56 MB                      27.8 s
#     batches of 25        63-66 MB  (81 MB)           5.4 s
#     batches of 50        74-81 MB  (103 MB)          3.2 s
#     batches of 100       99-108 MB (150 MB)          3.2 s
#
# (the 16 kHz mono the bot writes; in brackets, a 48 kHz stereo source, which
# also carries a resampler per span).
#
# 25, not 50. The worker runs under a 1 GB limit, a transcription can run
# beside other tasks, and the worker has died under memory pressure before
# (#841). Fifty buys about two seconds per 300 spans — per three-hour track —
# for 10 to 20 MB more at the peak; that is not a trade worth making against
# headroom. Almost all of the gain is in no longer starting a process per span,
# and 25 already has it.
_CUT_BATCH_SIZE = 25

# What one more span adds to a batch's time allowance. A single cut is allowed
# ``_FFMPEG_TIMEOUT``, which is generous by three orders of magnitude; a batch
# is allowed that plus this much per span, so a full batch gets half as long
# again as one cut rather than twenty-five times as long.
_CUT_BATCH_TIMEOUT_PER_SPAN = 12.0

# One cut: ``(start, end, dst)``, track-relative seconds and where to write it.
SpanCut = tuple[float, float, Path]


def _cut_batch_command(src: Path, cuts: Sequence[SpanCut]) -> list[str]:
    """The ffmpeg command that writes every one of *cuts* from *src*.

    Each cut's input and output options are the ones ``_cut_segment`` passes,
    formatted the same way, so the two commands cannot drift apart on rounding:
    the start and the duration are each rounded to the millisecond, separately.
    """
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-y"]
    for start, end, _dst in cuts:
        duration = max(0.0, end - start)
        cmd += ["-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(src)]
    for position, (_start, _end, dst) in enumerate(cuts):
        cmd += [
            "-map",
            f"{position}:a:0",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(dst),
        ]
    return cmd


def _cut_batch_timeout(span_count: int) -> float:
    """Seconds one batch of *span_count* cuts may take before it is killed."""
    return _FFMPEG_TIMEOUT + _CUT_BATCH_TIMEOUT_PER_SPAN * max(0, span_count)


def _cut_segments_batch(src: Path, cuts: Sequence[SpanCut]) -> None:
    """Write every one of *cuts* with a single ffmpeg process.

    Raises if ffmpeg could not be run, exited non-zero, ran out of time, or
    reported success without writing one of the files. It is all or nothing by
    design: the caller's answer to any failure is to cut these spans one at a
    time, which is the path that knows how to fail a single span.
    """
    if not cuts:
        return
    subprocess.run(
        _cut_batch_command(src, cuts),
        capture_output=True,
        text=True,
        timeout=_cut_batch_timeout(len(cuts)),
        check=True,
    )
    missing = [dst.name for _start, _end, dst in cuts if not dst.is_file()]
    if missing:
        raise FileNotFoundError(
            f"ffmpeg exited cleanly without writing {len(missing)} of "
            f"{len(cuts)} span file(s), first {missing[0]}"
        )


class _SpanCutter:
    """Cuts a track's spans on demand, a batch ahead of the one asked for.

    ``cut(index)`` returns that span's WAV, written. The first request for a
    span that has not been cut yet cuts it together with the spans that follow
    it, up to ``_CUT_BATCH_SIZE`` — so the caller still walks the spans in
    order and transcribes each as it goes, and nothing is cut further ahead
    than one batch.

    **A batch that fails changes nothing about what the caller sees.** Its
    spans are cut by ``_cut_segment`` instead, one at a time, each when it is
    asked for: a span ffmpeg really cannot cut raises from the same call, with
    the same exception, at the same point in the walk as it did before batches
    existed. The fallback is logged once per batch.

    The exception is a timeout, which is not retried one span at a time: a
    batch that hung would only hang again, span by span, and the run would
    wait out ``_FFMPEG_TIMEOUT`` twice to reach the failure it has already
    found. It propagates, as a timed-out single cut always has.
    """

    def __init__(self, src: Path, label: str, cuts: dict[int, SpanCut]) -> None:
        self._src = src
        self._label = label
        self._cuts = cuts
        # Span indices still to be cut, in the order they will be asked for.
        self._waiting = list(cuts)
        self._written: set[int] = set()
        self._one_at_a_time: set[int] = set()

    def cut(self, index: int) -> Path:
        start, end, dst = self._cuts[index]
        if index in self._written:
            return dst
        if index not in self._one_at_a_time:
            batch = self._take_batch(index)
            if len(batch) > 1 and self._cut_together(batch):
                self._written.update(batch)
                return dst
            # A batch of one is the single cut already; a failed batch falls
            # back to it. Either way these spans are now cut as they are
            # reached.
            self._one_at_a_time.update(batch)
        _cut_segment(self._src, start, end, dst)
        self._written.add(index)
        return dst

    def _take_batch(self, index: int) -> list[int]:
        """*index* and the spans waiting after it, up to one batch's worth."""
        at = self._waiting.index(index)
        batch = self._waiting[at : at + max(1, _CUT_BATCH_SIZE)]
        del self._waiting[at : at + len(batch)]
        return batch

    def _cut_together(self, batch: list[int]) -> bool:
        cuts = [self._cuts[i] for i in batch]
        try:
            _cut_segments_batch(self._src, cuts)
        except subprocess.TimeoutExpired:
            self._discard(cuts)
            raise
        except (subprocess.CalledProcessError, OSError) as exc:
            self._discard(cuts)
            log.warning(
                "Cutting %d span(s) of %r in one ffmpeg run failed (%s); "
                "cutting them one at a time instead",
                len(batch),
                self._label,
                _describe_cut_failure(exc),
            )
            return False
        return True

    @staticmethod
    def _discard(cuts: Sequence[SpanCut]) -> None:
        """Remove whatever a failed batch left behind.

        The temporary directory is removed with everything in it when the
        track is done, so this is not what keeps the disk clean. It is so a
        half-written file from the failed batch can never be mistaken for a
        span's audio: after this, a span's file exists only if a cut that
        succeeded wrote it.
        """
        for _start, _end, dst in cuts:
            try:
                dst.unlink(missing_ok=True)
            except OSError:
                pass


def _describe_cut_failure(exc: Exception) -> str:
    """A short reason for a failed batch: never the command, which is long."""
    if isinstance(exc, subprocess.CalledProcessError):
        lines = [ln.strip() for ln in (exc.stderr or "").splitlines() if ln.strip()]
        detail = f": {lines[-1][:200]}" if lines else ""
        return f"exit status {exc.returncode}{detail}"
    return f"{type(exc).__name__}: {exc}"[:240]


# How many times one speech span is offered to the transcription service before
# it is given up on. How many may be given up on is the session's question, not
# a track's: see ``transcription_losses``.
_SPAN_ATTEMPTS = 3
_SPAN_RETRY_BACKOFF_SECONDS = 1.0

# Failures that are the server's and not the clip's (#1609): busy, or not there.
# Skipping the clip would lose speech that a later try transcribes, so these end
# the attempt and the task waits and starts again.
_NOT_THE_CLIPS_FAULT = (ProviderRateLimitError, httpx.TransportError, AddressRefused)

# How many of a track's longest spans to try before giving up on detecting its
# language. More than one because the longest span may itself be unusable.
_LANGUAGE_DETECT_ATTEMPTS = 3


async def _detect_track_language(
    track: Track,
    endpoint_url: str,
    api_key: str,
    spans: list[tuple[float, float]],
    tmp: Path,
    *,
    asr_provider: str | None = None,
    asr_model: str = "",
    asr_campaign_address: bool = False,
    vocabulary: tuple[str, ...] = (),
) -> tuple[str | None, dict[int, list[dict]]]:
    """Detect the spoken language once, from the longest span of the track.

    VAD cuts a track into speech spans and transcribes each one alone, which
    quietly throws away the thing language detection depends on: context. A
    3-hour recording is unambiguous; a 1.4-second clip of someone saying "yeah,
    fair" is not, and the server will guess — differently for each clip.

    That is not a quality nicety. The transcription service runs forced
    alignment and loads an alignment model for whatever language it decided on,
    so a clip guessed as some language it has no aligner for is a hard 500. In
    production this cost an entire 77-minute session: three clips out of 77 on
    one track guessed wrong, and every one of them transcribes fine the moment
    the language is pinned.

    So detect once where detection is reliable — the longest span — and pin that
    answer for the rest of the track. Deliberately detected rather than
    configured: this must work for a group playing in any language, without
    anyone having to find a setting first.

    Returns ``(language, {span_index: segments})``; the result of the span used
    for detection is passed back so it is not transcribed twice.

    The probe carries the campaign vocabulary like any other span, precisely
    *because* its transcript is kept: skipping it here would leave one span per
    track unbiased for no gain. Detection itself is unaffected — Whisper decides
    the language from the audio, not from the prompt.
    """
    if not spans:
        return None, {}

    order = sorted(
        range(len(spans)), key=lambda i: spans[i][1] - spans[i][0], reverse=True
    )
    for rank, idx in enumerate(order[:_LANGUAGE_DETECT_ATTEMPTS]):
        start, end = spans[idx]
        probe = tmp / f"{track.path.stem}_lang{idx}.wav"
        try:
            _cut_segment(track.path, start, end, probe)
            probe_track = Track(path=probe, label=track.label, owner_id=track.owner_id)
            segments, language = await transcribe_track(
                probe_track,
                endpoint_url,
                api_key,
                return_language=True,
                asr_provider=asr_provider,
                asr_model=asr_model,
                asr_campaign_address=asr_campaign_address,
                vocabulary=vocabulary,
            )
        except Exception as exc:  # noqa: BLE001 — detection is best-effort
            log.warning(
                "Language detection on span %d of %r (%.1fs) failed: %s",
                idx,
                track.label,
                end - start,
                type(exc).__name__,
            )
            continue

        if language:
            log.info(
                "Detected language %r for %r from its longest span (%.1fs, "
                "attempt %d) — pinning it for all %d span(s)",
                language,
                track.label,
                end - start,
                rank + 1,
                len(spans),
            )
            return language, {idx: segments}
        return None, {idx: segments}

    log.warning(
        "Could not detect a language for %r — each span will be detected on its "
        "own, which is what makes short spans fail",
        track.label,
    )
    return None, {}


async def _transcribe_span_resiliently(
    span_track: Track,
    endpoint_url: str,
    api_key: str,
    *,
    span: tuple[float, float],
    index: int,
    total_spans: int,
    language: str | None = None,
    asr_provider: str | None = None,
    asr_model: str = "",
    asr_campaign_address: bool = False,
    vocabulary: tuple[str, ...] = (),
) -> list[dict] | None:
    """Transcribe one speech span, or return None if it cannot be transcribed.

    A single span used to be able to end a session. Whisper is called once per
    span, the call raised on any non-200, and nothing caught it — so one clip the
    server refused discarded every span already transcribed, aborted the run
    before the remaining speakers were touched at all, and left a 3-hour
    recording with nothing to show for it.

    That happened in production: three clips of 77 on one track of six returned
    500 deterministically — reproducibly, in isolation, on a server that was
    otherwise healthy and answering every other span. Whatever those clips
    contained, losing the session over them is not a defensible outcome for an
    unattended pipeline.

    So: retry (the same call may simply have been unlucky), then give up on that
    span alone and let the caller carry on. The loss is counted and reported by
    the caller rather than swallowed — a transcript quietly missing a passage is
    the failure mode this whole pipeline is built to avoid.

    A server that is busy or cannot be reached is not a bad clip (#1609). After
    the same short tries that error is raised, so the whole run waits its turn.
    """
    start, end = span
    last_error: Exception | None = None
    for attempt in range(1, _SPAN_ATTEMPTS + 1):
        try:
            return await transcribe_track(
                span_track,
                endpoint_url,
                api_key,
                language=language,
                asr_provider=asr_provider,
                asr_model=asr_model,
                asr_campaign_address=asr_campaign_address,
                # Every span, not just the first. A track is dozens to hundreds
                # of separate requests on this path, and the provider holds no
                # state between them — a vocabulary sent once would bias one
                # clip and leave the rest of the session exactly as it was.
                vocabulary=vocabulary,
            )
        except ProviderInputTooLargeError as exc:
            # The one failure retrying cannot fix: the next attempt sends the
            # identical too-large file to the identical limit. Reached when the
            # window sizing above and the provider's real cap disagree, which
            # is worth seeing as one clear error rather than as three.
            log.error(
                "VAD span %d/%d of %r (%.1f-%.1fs, %.2fs) exceeds the "
                "provider's per-request limit and cannot be retried: %s — "
                "skipping this span and continuing",
                index + 1,
                total_spans,
                span_track.label,
                start,
                end,
                end - start,
                exc,
            )
            return None
        except Exception as exc:  # noqa: BLE001 — any failure is retryable here
            last_error = exc
            if attempt < _SPAN_ATTEMPTS:
                log.warning(
                    "VAD span %d/%d of %r (%.1f-%.1fs) failed on attempt %d/%d: "
                    "%s — retrying",
                    index + 1,
                    total_spans,
                    span_track.label,
                    start,
                    end,
                    attempt,
                    _SPAN_ATTEMPTS,
                    type(exc).__name__,
                )
                await asyncio.sleep(_SPAN_RETRY_BACKOFF_SECONDS * attempt)

    if isinstance(last_error, _NOT_THE_CLIPS_FAULT):
        raise last_error

    log.error(
        "VAD span %d/%d of %r (%.1f-%.1fs, %.2fs) could not be transcribed after "
        "%d attempts: %s — skipping this span and continuing",
        index + 1,
        total_spans,
        span_track.label,
        start,
        end,
        end - start,
        _SPAN_ATTEMPTS,
        last_error,
    )
    return None


async def transcribe_track_vad(
    track: Track,
    endpoint_url: str,
    api_key: str = "",
    *,
    min_silence_ms: int | None,
    noise_floor_db: int = 0,
    padding_ms: int = _VAD_PADDING_MS,
    language: str | None = None,
    language_probe_seconds: float = 0.0,
    on_language_detected=None,
    asr_provider: str | None = None,
    asr_model: str = "",
    asr_campaign_address: bool = False,
    max_span_seconds: float | None = None,
    vocabulary: tuple[str, ...] = (),
    losses: TranscriptionLosses | None = None,
) -> tuple[list[dict], float, float]:
    """Transcribe only the speech spans of one track, returned session-relative.

    Returns ``(segments, original_seconds, kept_seconds)`` where *segments* are
    already offset to the session timeline, *original_seconds* is the full track
    length, and *kept_seconds* is the total audio actually sent to Whisper.

    Each speech span is cut to a temporary WAV and transcribed on its own via the
    per-file ``/transcribe`` endpoint; the returned (0-based) segments are offset
    by the span's start time so the merged result is indistinguishable from
    transcribing the untrimmed track.

    *max_span_seconds* caps how much audio one request may carry. It is derived
    from the resolved provider's declared limits by the caller, so this function
    never learns which provider it is talking to — a span longer than the cap is
    cut again into overlapping windows and each window keeps only the output
    nearer to it (:func:`split_oversized_spans`). ``None``, which is what the
    bundled server produces, leaves the spans exactly as VAD computed them.

    *min_silence_ms* of ``None`` looks for no silence and sends the whole track,
    cut only by *max_span_seconds* (#1628).

    *losses* counts the clips given up on across a session, and its owner judges
    them once every track is in. Without one this track is judged on its own.
    """
    judged_here = losses is None
    losses = TranscriptionLosses() if losses is None else losses
    total = _wav_duration_seconds(track.path)
    if min_silence_ms is None:
        spans = [(0.0, total)]
    else:
        stderr = _run_silencedetect(track.path, noise_floor_db, min_silence_ms)
        silences = parse_silencedetect(stderr, total)
        spans = compute_speech_spans(silences, total, padding_ms)

    kept = sum(b - a for a, b in spans)
    ratio = (kept / total) if total else 0.0
    log.info(
        "VAD track %r: %.1fs -> %.1fs (%.1f%% kept) across %d span(s)",
        track.label,
        total,
        kept,
        ratio * 100,
        len(spans),
    )
    # Trimming is silent by nature: cut audio is simply never transcribed, so a
    # noise floor set too high loses real speech with no other trace. Roughly
    # 5-35% kept is normal for one speaker in a group session; a track that
    # keeps almost nothing while the file is not actually empty is the signature
    # of a floor that is clipping quiet speech (#323). Keeping nothing at all is
    # the worst case of it, not an exception to it (#1679).
    if total > 60 and ratio < 0.01:
        log.warning(
            "VAD track %r kept only %.2f%% of %.1fs — check the noise floor "
            "(noise_floor_db=%d); quiet speech may be being cut",
            track.label,
            ratio * 100,
            total,
            noise_floor_db,
        )

    if not spans:
        return [], total, 0.0

    # Anything the provider will not take in one request is cut again. Almost
    # always a no-op: a session's speech spans are minutes, the cap is a
    # quarter of an hour, and the bundled server declares no cap at all.
    windows = split_oversized_spans(spans, max_span_seconds)
    if len(windows) != len(spans):
        log.info(
            "VAD track %r: %d span(s) exceeded the provider's %.0fs per-request "
            "limit and were cut into %d overlapping window(s)",
            track.label,
            len(spans),
            max_span_seconds or 0.0,
            len(windows),
        )

    all_segments: list[dict] = []
    losses.sending([(w.start, w.end) for w in windows])
    with tempfile.TemporaryDirectory(prefix="qb-vad-") as tmpdir:
        tmp = Path(tmpdir)
        # Detect once, from the longest span, and reuse it for the rest — see
        # _detect_track_language for why per-span detection is actively harmful.
        # A language already established elsewhere in the session is preferred:
        # everyone at the table is speaking the same language, and it was
        # detected from whichever span gave the best evidence so far.
        already_done: dict[int, list[dict]] = {}
        window_spans = [(w.start, w.end) for w in windows]
        own_best = max(w.seconds for w in windows)
        # Use a language established elsewhere in the session only when it rests
        # on better evidence than this track can offer. Detection is a function
        # of how much speech it had to look at, so the longest probe anywhere in
        # the session is the most trustworthy answer available — and everyone at
        # the table is speaking the same language.
        if not (language and language_probe_seconds >= own_best):
            detected, already_done = await _detect_track_language(
                track,
                endpoint_url,
                api_key,
                window_spans,
                tmp,
                asr_provider=asr_provider,
                asr_model=asr_model,
                asr_campaign_address=asr_campaign_address,
                vocabulary=vocabulary,
            )
            if detected:
                language = detected
                if on_language_detected is not None:
                    on_language_detected(detected, own_best)
            elif not language:
                log.warning(
                    "No language established for %r; its spans will be detected "
                    "individually, which is what short spans get wrong",
                    track.label,
                )
        # Every span still to be transcribed, cut a batch at a time as the walk
        # below reaches it (#684). The span the language probe already
        # transcribed is left out: it is never cut a second time.
        cutter = _SpanCutter(
            track.path,
            track.label,
            {
                idx: (window.start, window.end, tmp / f"{track.path.stem}_{idx}.wav")
                for idx, window in enumerate(windows)
                if idx not in already_done
            },
        )
        for idx, window in enumerate(windows):
            raw_segments = already_done.get(idx)
            if raw_segments is None:
                segment_wav = cutter.cut(idx)
                # The span carries the owning track's identity, so a segment cut
                # out of it is attributed to the same person as the whole (#342).
                span_track = Track(
                    path=segment_wav, label=track.label, owner_id=track.owner_id
                )
                raw_segments = await _transcribe_span_resiliently(
                    span_track,
                    endpoint_url,
                    api_key,
                    span=(window.start, window.end),
                    index=idx,
                    total_spans=len(windows),
                    language=language,
                    asr_provider=asr_provider,
                    asr_model=asr_model,
                    asr_campaign_address=asr_campaign_address,
                    vocabulary=vocabulary,
                )
                if raw_segments is None:
                    losses.lost(track.label, window.start, window.end)
                    continue
            losses.heard()
            # Offset first, then decide: ``keeps`` is expressed on the session
            # timeline, which is the only frame in which two windows of the same
            # split span are comparable at all.
            placed = _offset_segments(raw_segments, window.start)
            all_segments.extend(seg for seg in placed if window.keeps(seg))

    if judged_here:
        losses.judge()
    return all_segments, total, kept


async def transcribe_session_vad(
    tracks: list[Track],
    endpoint_url: str,
    api_key: str = "",
    *,
    min_silence_ms: int,
    noise_floor_db: int,
    padding_ms: int = _VAD_PADDING_MS,
    language: str | None = None,
    asr_provider: str | None = None,
    asr_model: str = "",
    asr_campaign_address: bool = False,
    max_span_seconds: float | None = None,
    vocabulary: tuple[str, ...] = (),
    losses: TranscriptionLosses | None = None,
) -> tuple[list[dict], float, float]:
    """VAD-trimmed counterpart to :func:`transcribe_session`.

    *language*, when given, is treated as certain and no detection is attempted
    — it is the operator telling us what the table speaks, which is always
    better evidence than a guess from an audio clip.

    Trims each per-speaker track to its speech spans, transcribes the spans
    individually, and returns ``(segments, original_seconds, kept_seconds)`` with
    every segment already on the session timeline.  *segments* are returned
    unsorted; :func:`merge_attributed_transcript` sorts them by start time, so
    the merged transcript matches the untrimmed path exactly.

    *losses* collects the clips that could not be transcribed. They are judged
    here, over every track together: raises when too much is missing.
    """
    losses = TranscriptionLosses() if losses is None else losses
    all_segments: list[dict] = []
    original_seconds = 0.0
    kept_seconds = 0.0
    # Everyone at the table speaks the same language, so whichever track has the
    # most speech to go on settles it for the rest. This matters for the quiet
    # player whose longest span is three seconds: on their own they would be
    # guessed at, which is what produced "Icelandic" and a lost session (#347).
    session_language: str | None = language
    session_probe_seconds = float("inf") if language else 0.0
    speech_by_owner: dict[str, float] = {}

    def _remember(detected: str, probe_seconds: float) -> None:
        nonlocal session_language, session_probe_seconds
        if probe_seconds > session_probe_seconds:
            session_language, session_probe_seconds = detected, probe_seconds

    for track in tracks:
        segments, original, kept = await transcribe_track_vad(
            track,
            endpoint_url,
            api_key,
            min_silence_ms=min_silence_ms,
            noise_floor_db=noise_floor_db,
            padding_ms=padding_ms,
            language=session_language,
            language_probe_seconds=session_probe_seconds,
            on_language_detected=_remember,
            asr_provider=asr_provider,
            asr_model=asr_model,
            asr_campaign_address=asr_campaign_address,
            max_span_seconds=max_span_seconds,
            vocabulary=vocabulary,
            losses=losses,
        )
        all_segments.extend(segments)
        original_seconds += original
        kept_seconds += kept
        speech_by_owner[track.owner_id] = kept

    log.info(
        "Session VAD transcription complete: %d segments, %.1fs -> %.1fs kept",
        len(all_segments),
        original_seconds,
        kept_seconds,
    )
    losses.judge()
    # Checked here rather than in the caller because this is where per-track
    # speech duration is known, and that is what separates "the server dropped
    # a track" from "this player barely spoke" (#343).
    check_every_speaker_was_transcribed(tracks, all_segments, speech_by_owner)
    return all_segments, original_seconds, kept_seconds


async def transcribe_with_optional_vad(
    tracks: list[Track],
    endpoint_url: str,
    api_key: str,
    vad_cfg,
    language: str | None = None,
    *,
    asr_provider: str | None = None,
    asr_model: str = "",
    asr_campaign_address: bool = False,
    vocabulary: tuple[str, ...] = (),
    losses: TranscriptionLosses | None = None,
) -> tuple[list[dict], float | None, float | None]:
    """Select the transcribe path based on the VAD config.

    When *vad_cfg* is ``None`` or disabled it calls :func:`transcribe_session`
    and returns its segments with ``(segments, None, None)`` — no trimming, no
    reduction metrics, and no cutting unless a track is very long. When enabled it delegates to
    :func:`transcribe_session_vad` and returns
    ``(segments, original_seconds, kept_seconds)``.

    Both branches now send one file per request. They used to differ: the
    untrimmed branch sent every track in a single ``/transcribe/session`` call
    and recovered attribution from the server's echoed labels, which is the
    unverifiable join #342 is about. See :func:`transcribe_session`.

    *asr_provider*, *asr_model* and *vocabulary* are settled once by the caller
    — the configured adapter, its model, and the campaign's proper nouns (#355)
    — and reach every request either branch makes, down to each individual VAD
    span. *losses* is filled in with the clips that had to be left out (#1609);
    without voice detection only a track long enough to be cut has any.

    ## Why a provider limit can force the trimmed path on

    This used to be purely the operator's choice. It cannot be, once a provider
    declares a per-request limit: OpenAI and Groq accept 25 MB, which is about
    13.6 minutes of the 16 kHz mono 16-bit WAV the bot writes, and a
    per-speaker track from a 3-hour session is an order of magnitude past that.
    With trimming off, *every* track would be refused by
    ``enforce_input_limits`` before a byte was sent, and a self-hoster who
    switched to a managed provider would find transcription simply stopped.

    Cutting is what makes it work, and the cutting machinery is the VAD path —
    ``compute_speech_spans`` plus ``_transcribe_span_resiliently``, which
    already offsets every span back onto the session timeline. So when the
    resolved provider needs chunking and a track would not fit, that path is
    taken regardless of the toggle, and said so in the log rather than done
    quietly. It is not the same thing the toggle asks for: silence trimming is
    a cost optimisation, this is a hard requirement of the endpoint, and
    conflating them would leave an operator unable to turn off something they
    never turned on. **It does mean ffmpeg is required on this path**
    — see OPERATIONS.md.
    """
    provider = resolve_asr_provider(
        endpoint_url,
        provider=asr_provider,
        api_key=api_key,
        model=asr_model,
        campaign_address=asr_campaign_address,
    )
    capabilities = provider.capabilities
    max_span_seconds = provider_max_span_seconds(capabilities)

    if vad_cfg is not None and getattr(vad_cfg, "enabled", False):
        return await transcribe_session_vad(
            tracks,
            endpoint_url,
            api_key,
            min_silence_ms=vad_cfg.min_silence_ms,
            noise_floor_db=vad_cfg.noise_floor_db,
            language=language,
            asr_provider=asr_provider,
            asr_model=asr_model,
            asr_campaign_address=asr_campaign_address,
            max_span_seconds=max_span_seconds,
            vocabulary=vocabulary,
            losses=losses,
        )

    oversized = [
        track
        for track in tracks
        if track_exceeds_provider_limits(track.path, capabilities)
    ]
    if capabilities.needs_chunking and oversized:
        # Imported here rather than at module scope purely to keep this change
        # to the ASR routing; the defaults are the same ones a fresh
        # installation gets, so a forced cut behaves like the shipping config.
        from app.services import settings_service

        log.warning(
            "Silence trimming is off, but %d of %d track(s) exceed what %s "
            "accepts in one request (%s bytes). Cutting them into speech spans "
            "anyway — otherwise every one of them would be refused unsent. "
            "Turn trimming on in Admin -> Bot Settings to choose the "
            "thresholds yourself; this run uses the defaults.",
            len(oversized),
            len(tracks),
            capabilities.name,
            capabilities.max_bytes,
        )
        return await transcribe_session_vad(
            tracks,
            endpoint_url,
            api_key,
            min_silence_ms=settings_service.VAD_DEFAULT_MIN_SILENCE_MS,
            noise_floor_db=settings_service.VAD_DEFAULT_NOISE_FLOOR_DB,
            language=language,
            asr_provider=asr_provider,
            asr_model=asr_model,
            asr_campaign_address=asr_campaign_address,
            max_span_seconds=max_span_seconds,
            vocabulary=vocabulary,
            losses=losses,
        )
    # *language* now reaches this path too. It could not before: the single
    # multi-file request took no language, so a campaign that had pinned one
    # (#419) had it honoured on the VAD path and silently ignored here. One file
    # per request makes it the same call the VAD path already makes.
    segments = await transcribe_session(
        tracks,
        endpoint_url,
        api_key,
        language=language,
        asr_provider=asr_provider,
        asr_model=asr_model,
        asr_campaign_address=asr_campaign_address,
        vocabulary=vocabulary,
        losses=losses,
    )
    return segments, None, None


# ── Hallucination filtering (#569) ────────────────────────────────────────────
#
# Whisper writes text for audio that has no speech in it. VAD trimming reduces
# how often that happens but cannot remove it: a span bounded by silence at
# -45 dB still contains breath, keyboard noise and room tone, and the decoder is
# obliged to emit *something* for whatever it is handed. What it emits is
# recognisable — it is the training set showing through. A real six-speaker
# session stored 1,778 segments of which 143 were not speech: 41 caption credits
# ("Sous-titrage ST' 501", "Closed Captioning by …", "Red Bee Media"), 78 bare
# "Thank you.", 24 lone dots, and single terms echoed straight back out of the
# vocabulary prompt.
#
# They are not free. Each costs tokens in a context this pipeline already has to
# window (#331, #423), the beat extractor cites them as evidence, and a
# summariser reading "Thank you." eighty times will write about how polite
# everyone was.
#
# ## Why a deterministic filter and not a model
#
# Because the failure is deterministic. These phrases are a small closed set that
# comes out of Whisper verbatim, and matching them exactly is a claim that can be
# read, reviewed and tested. A classifier would be a second thing to be wrong —
# unreviewably, about text that is already gone.
#
# ## The bias, stated once
#
# Every rule is whole-segment: a line goes only when the *entire* utterance is
# the artefact. "Thank you." goes; "Thank you, Kira, that was genuinely heroic"
# stays, because that is not the shape Whisper produces on silence. So the cost
# of a false positive is one contentless line, which is what lets the rules be
# exact rather than clever.
#
# The one rule with a real edge is the prompt echo: the vocabulary list handed to
# the ASR (#355) comes back out of it on quiet audio, so a segment that is
# exactly one campaign term is almost always the prompt talking. Almost — a
# *person's* name alone is plausible speech ("Wilhelmina?"), where "Office of
# Prophetic Fulfillment" alone is not. Hence the *people* allow-list, and hence a
# caller that cannot resolve one disabling the rule instead of running it blind.
#
# Nothing here is ever logged with its text. Counts only — the module docstring's
# rule, and why :class:`DroppedSegment` carries a reason code and not a message.

#: Reason codes. Stable strings: they are counted per run and stored (see
#: ``SummarisationRecord.hallucination_drops``), so renaming one silently
#: rewrites what an older run is understood to have said.
DROP_ARTEFACT = "artefact"
DROP_REPETITION = "repetition"
DROP_PROMPT_ECHO = "prompt_echo"
DROP_SCRIPT_MISMATCH = "script_mismatch"
DROP_NO_SPEECH = "no_speech"

#: Whole-segment matches, on the punctuation-free key (see :func:`_drop_key`).
#: "S.T." and "S.T.T." are Whisper's abbreviation of the caption-house credits
#: below; "Outro" is a video chapter marker. All three arrived as complete
#: segments, on several speakers, in the session that motivated this.
#: The Japanese sign-off is here too, and needs no pinned language to catch it.
#: It is the single most reported Whisper hallucination there is, it appears on
#: English audio, and the script rule below cannot help a campaign that has not
#: told us what it speaks — which is the default.
_ARTEFACT_KEYS = frozenset(
    {
        "st",
        "stt",
        "outro",
        "ご視聴ありがとうございました",
        "ご視聴ありがとうございます",
    }
)

#: Prefixes of the same key. A caption credit carries a varying tail — a number,
#: a broadcaster, a volunteer's name — so the family is matched by its head.
#:
#: Only entries no sentence could *begin* with belong here. "Thanks for watching"
#: is deliberately not one of them: "Thanks for watching my back there" is a real
#: thing to say at a table, so it is an anchored pattern below instead.
_ARTEFACT_PREFIXES = (
    "soustitrage",  # "Sous-titrage ST' 501"
    "soustitres",
    "closedcaption",  # "Closed Captioning by …", "Closed Captions", bare
    "subtitlesby",
    "subtitlingby",
    "subtitledby",
    "redbeemedia",
    "societeradiocanada",
    "sociétéradiocanada",  # casefolding keeps accents; both spellings occur
)

#: The families that need more than a prefix.
_ARTEFACT_PATTERNS = (
    # "Thank you." and any run of it — the commonest artefact there is. A bare
    # thank-you is dropped even though a person could have said one: it carries
    # no session information either way, and it was 78 of 1,778 segments.
    re.compile(r"^(?:thankyou|thanks)+$"),
    re.compile(r"^thankyou(?:verymuch|somuch)$"),
    # Anchored, with only the tails Whisper actually emits — see the note above
    # ``_ARTEFACT_PREFIXES``.
    re.compile(r"^thanksforwatching(?:everyone|this|thevideo|thisvideo)?$"),
    # "Subtitles by the Amara.org community" — the substring is the signature.
    re.compile(r"amaraorg"),
)

#: Repeats of one token before a segment reads as a decoder loop rather than as
#: speech. Six, so "Bark, bark, bark." — a GM voicing a dog — is nowhere near it.
_REPETITION_MIN_TOKENS = 6

#: Languages written in Latin script, from ``language_service.ALIGNABLE_LANGUAGES``.
#:
#: An allow-list, not "everything except the non-Latin ones", because the two
#: fail in opposite directions. A language missing from this set turns the script
#: rule *off* for that campaign; a language wrongly *in* it would drop every
#: segment of a session recorded in its own script. The second is unrecoverable,
#: so the set is enumerated and a code this build does not know is left alone.
_LATIN_SCRIPT_LANGUAGES = frozenset(
    "en fr de es it nl pt cs pl hu fi tr da vi ca no nn sk sl hr ro eu gl lv tl".split()
)

#: Share of a segment's letters that must be Latin to survive the script rule.
#: A half is deliberately generous: a Latin-script line quoting a foreign word
#: keeps its majority, while the artefact shape — a segment that is *only* CJK,
#: Cyrillic or Arabic — has no Latin letters at all.
_MIN_LATIN_LETTER_SHARE = 0.5

#: Thresholds for the optional confidence signal. Both scores must be present,
#: both past their threshold, and the segment short, before scores alone drop
#: anything: a genuinely quiet utterance also scores badly, and this must not
#: become the rule that eats the shy player (#343).
#:
#: Nothing populates these keys today — :func:`transcribe_track` deliberately
#: drops per-segment confidence on the way into the dict, because no reader could
#: compare a local alignment score against a managed API's logprob. The rule is
#: here because #569 asks for it as an optional signal, and so a provider that
#: does carry them (OpenAI's ``verbose_json``) needs no change here to be used.
_NO_SPEECH_PROB_MIN = 0.9
_AVG_LOGPROB_MAX = -1.0
_NO_SPEECH_MAX_TOKENS = 4

_NON_WORD_RE = re.compile(r"[\W_]+", re.UNICODE)


@dataclass(frozen=True)
class DroppedSegment:
    """One segment the filter removed, and which rule removed it.

    The segment is carried unmodified — the same dict the transcriber produced —
    so a caller can count, group or (in a test) inspect it without the filter
    deciding in advance what a caller will want. *reason* is one of the ``DROP_*``
    codes and never a sentence: the counts in the log line and on the run record
    are derived from these, and neither may contain transcript text.
    """

    segment: dict
    reason: str


def _drop_key(text: str) -> str:
    """*text* reduced to the form the artefact list is written in.

    Case-folded with every non-alphanumeric character removed, so one entry covers
    every way Whisper punctuates the same credit: "Sous-titrage ST' 501", "sous
    titrage ST 501" and "Sous-Titrage: ST 501" are one key. Letters outside ASCII
    survive — ``\\w`` is Unicode-aware — which is what lets "Société Radio-Canada"
    be matched as itself and leaves the script rule as the only thing that judges
    a segment by its alphabet.
    """
    return _NON_WORD_RE.sub("", text.casefold())


def _drop_tokens(text: str) -> list[str]:
    """*text* as case-folded, punctuation-free words.

    The rules that count repeats need the word boundaries the key throws away.
    Punctuation becomes a space rather than nothing, so "Thank you.Thank you" is
    four words and not one.
    """
    return _NON_WORD_RE.sub(" ", text.casefold()).split()


def _is_known_artefact(key: str) -> bool:
    """True for the caption credits, the thank-yous and the chapter markers."""
    if key in _ARTEFACT_KEYS or key.startswith(_ARTEFACT_PREFIXES):
        return True
    return any(pattern.search(key) for pattern in _ARTEFACT_PATTERNS)


def _is_repetition_loop(tokens: list[str]) -> bool:
    """True when the segment is one token, repeated, and nothing else."""
    return len(tokens) >= _REPETITION_MIN_TOKENS and len(set(tokens)) == 1


def _repeated_units(tokens: list[str]) -> list[str]:
    """Every phrase *tokens* is a whole number of repetitions of.

    ``["the", "miller", "the", "miller"]`` yields ``"the miller"`` and ``"the
    miller the miller"`` — the unit and the whole. Derived from the segment rather
    than by scanning the vocabulary for each candidate, so the cost does not grow
    with the term list, and so "The Miller, The Miller" is recognised as the same
    echo as "The Miller".
    """
    total = len(tokens)
    units = []
    for size in range(1, total + 1):
        if total % size:
            continue
        if tokens == tokens[:size] * (total // size):
            units.append(" ".join(tokens[:size]))
    return units


#: Longest piece of a term that still reads as an echo rather than as speech.
#: Two, because "Prophetic Fulfillment" alone is not something anybody says and
#: a three-word run is most of a short term anyway — the whole-term rule has it.
_ECHO_FRAGMENT_MAX_TOKENS = 2

#: How much of a word has to be there before a fragment counts. A long word is
#: distinctive on its own; a short one has to have been capitalised in the term
#: to qualify, which is what separates "Office" from "of".
_ECHO_FRAGMENT_MIN_LETTERS = 5
_ECHO_FRAGMENT_MIN_CAPITALISED = 4


def _echo_fragments(terms: Iterable[str]) -> set[str]:
    """One- and two-word pieces of *terms* distinctive enough to be an echo (#576).

    The whole-term rule missed most of what the prompt actually gives back.
    Whisper regurgitates a *piece*: on the session that motivated this, the
    survivors were "Fulfillment" (the last word of *Office of Prophetic
    Fulfillment*), "Mimic" and "Mimic's" (the head of *Mimic's Slime*) — each
    alone on a line, several times, across different speakers, on near-silent
    audio.

    A token qualifies on length, or on having been capitalised in the term if it
    is at least ``_ECHO_FRAGMENT_MIN_CAPITALISED`` long. Both bars exist to keep
    the function words out: "of" is neither, so no fragment containing it is
    ever built, and "s" — what normalisation leaves of a possessive — is short
    enough to fail even though *Mimic's* is capitalised.

    **The accepted cost.** A fragment that is also an ordinary word ("Office")
    is dropped when it is the entire segment, so a player who says just that
    loses a one-word line. That is the module's standing trade, stated at the
    top of this section: a false positive costs one contentless line, which is
    what lets the rules be exact instead of clever. Keeping it would mean
    shipping a dictionary to ask whether a word is ordinary, and being wrong
    about that in a way nobody could review.
    """
    fragments: set[str] = set()
    for term in terms:
        marked: list[tuple[str, bool]] = []
        for raw_word in term.split():
            capitalised = raw_word[:1].isupper()
            for token in _drop_tokens(raw_word):
                significant = len(token) >= _ECHO_FRAGMENT_MIN_LETTERS or (
                    capitalised and len(token) >= _ECHO_FRAGMENT_MIN_CAPITALISED
                )
                marked.append((token, significant))

        for start in range(len(marked)):
            run: list[str] = []
            for token, significant in marked[start : start + _ECHO_FRAGMENT_MAX_TOKENS]:
                if not significant:
                    break
                run.append(token)
                fragments.add(" ".join(run))
    return fragments


def _echo_core(tokens: list[str]) -> list[str]:
    """*tokens* without the single-letter remnants normalisation leaves behind.

    "Mimic's" arrives as ``["mimic", "s"]``; the "s" is punctuation's ghost, not
    a word, and matching would fail on it. Dropping single-letter tokens is
    safe here because the result is only ever compared against a fragment set.
    """
    return [token for token in tokens if len(token) > 1]


def _is_echo_fragment(tokens: list[str], fragments: set[str]) -> bool:
    """True when the whole segment is a distinctive piece of a vocabulary term."""
    core = _echo_core(tokens)
    if not core or len(core) > _ECHO_FRAGMENT_MAX_TOKENS:
        return False
    return " ".join(core) in fragments


#: Words that end a list item but never a name: "Office of" is not a term.
_LIST_STOPWORDS = frozenset(
    {"of", "the", "a", "an", "and", "to", "in", "on", "at", "for", "s"}
)

_LIST_SPLIT_RE = re.compile(r"[,;]|&|\band\b", re.IGNORECASE)


def _term_index(terms: Iterable[str]) -> dict[tuple, list[str]]:
    """Terms by (word count, every word but the last) -> their last words.

    So a list item can match a term whose last word it bends ("Camp
    Timberwolves" for *Camp Timberwolf*, "Skraggs" for *Skragg*) without the
    cost growing with the term list.
    """
    index: dict[tuple, list[str]] = {}
    for term in terms:
        tokens = _echo_core(_drop_tokens(term))
        if tokens:
            index.setdefault((len(tokens), tuple(tokens[:-1])), []).append(tokens[-1])
    return index


def _matches_term(tokens: list[str], index: dict[tuple, list[str]]) -> bool:
    """True when *tokens* are a term, allowing the last word a plural ending."""
    for last in index.get((len(tokens), tuple(tokens[:-1])), ()):
        word = tokens[-1]
        shared = 0
        for a, b in zip(word, last):
            if a != b:
                break
            shared += 1
        if word == last or (shared >= 4 and shared >= len(last) - 1):
            return True
    return False


def _term_prefixes(terms: Iterable[str]) -> set[str]:
    """Leading runs of two or more words of each term, ending on a real word.

    The echo cut off mid-term: "Office of Prophetic" for *Office of Prophetic
    Fulfillment*, "Dying Tree" for *Charcoal Drawing of a Dying Tree*'s
    neighbour *Dying tree symbol*. "Office of" is not one: a run ending on a
    function word is not a name.
    """
    prefixes: set[str] = set()
    for term in terms:
        tokens = _echo_core(_drop_tokens(term))
        for end in range(2, len(tokens)):
            if tokens[end - 1] not in _LIST_STOPWORDS:
                prefixes.add(" ".join(tokens[:end]))
    return prefixes


def _is_list_echo(
    text: str,
    all_terms: dict[tuple, list[str]],
    non_person_terms: dict[tuple, list[str]],
    term_prefixes: set[str],
    fragments: set[str],
) -> bool:
    """True when the segment is nothing but campaign terms, listed (#1383).

    The prompt comes back as a *list*: "Dying tree symbol, Camp Timberwolves,"
    or "The Miller, Skragg." or "and Coming of Page, Office of Prophetic" —
    several different terms, or pieces of them, joined by commas or "and", on
    a second or two of crosstalk. Every rule above judges one term at a time,
    so none fired; the owner found nine such lines in one session (2026-11-11).

    The segment is cut on commas, semicolons, "&" and the word "and". It is an
    echo when every piece is a term (any term, a person's name included, with
    a plural allowed on its last word), a leading run of two or more words of
    a non-person term, or one of the fragments above, *and* it reads as a
    list: two or more pieces, or a dangling "and" or comma, or a single piece
    of two or more words that is a non-person term or its leading run ("Dying
    Tree."). A person's name alone is still speech, as the allow-list says;
    two names and nothing else is the prompt.
    """
    raw_pieces = _LIST_SPLIT_RE.split(text)
    pieces = [core for raw in raw_pieces if (core := _echo_core(_drop_tokens(raw)))]
    if not pieces:
        return False
    stripped = text.strip()
    dangling = bool(re.match(r"(?i)and\b", stripped)) or stripped.endswith(",")
    for core in pieces:
        key = " ".join(core)
        if not (
            _matches_term(core, all_terms) or key in term_prefixes or key in fragments
        ):
            return False
    if len(pieces) >= 2 or dangling:
        return True
    only = pieces[0]
    if len(only) < 2:
        return False
    # Alone, only a non-person term (or its leading run) is the prompt: "The
    # Miller." by itself is a name somebody can say.
    return " ".join(only) in term_prefixes or _matches_term(only, non_person_terms)


def _is_repeated_person(tokens: list[str], people_keys: set[str]) -> bool:
    """True when the segment is one person's name, said twice or more, alone (#576).

    A person's name alone is plausible speech, which is the whole point of the
    allow-list — but "The Miller, The Miller" is the prompt talking. A real
    speaker repeating a name is possible and rare; the doubled form with nothing
    else around it is the echo's signature, so the repeat is what is judged and
    the single form is left alone.
    """
    if not people_keys:
        return False
    for unit in _repeated_units(tokens):
        if len(unit.split()) < len(tokens) and unit in people_keys:
            return True
    return False


def _latin_letter_share(text: str) -> float | None:
    """Fraction of *text*'s letters written in Latin script, or None if it has none.

    None is "this segment has no letters", which is not "its letters are foreign"
    — a segment of digits or punctuation is judged by the other rules. The test is
    the character's Unicode name rather than a codepoint range, so every
    Latin-extended letter counts as Latin: Icelandic "á", "é" and "þ" are the same
    script as "a", and a rule that read them as foreign would delete somebody's
    language.
    """
    letters = [ch for ch in text if ch.isalpha()]
    if not letters:
        return None
    latin = sum(1 for ch in letters if unicodedata.name(ch, "").startswith("LATIN "))
    return latin / len(letters)


def _confidence_says_silence(segment: dict, tokens: list[str]) -> bool:
    """True when the provider's own scores say this short segment is silence.

    Abstains unless both scores are present, both are past their threshold, and
    the segment is short. Corroboration for the shapes above, never the sole
    reason a line is removed.
    """
    prob = segment.get("no_speech_prob")
    logprob = segment.get("avg_logprob")
    if prob is None or logprob is None:
        return False
    if len(tokens) > _NO_SPEECH_MAX_TOKENS:
        return False
    return float(prob) >= _NO_SPEECH_PROB_MIN and float(logprob) <= _AVG_LOGPROB_MAX


def drop_hallucinations(
    segments: list[dict],
    *,
    language: str | None = None,
    vocabulary: Sequence[str] = (),
    people: Collection[str] = (),
) -> tuple[list[dict], list[DroppedSegment]]:
    """Split *segments* into the ones that are speech and the ones that are not.

    Pure: no model, no network, no database, no clock, and *segments* is not
    mutated — both returned lists hold the dicts that came in. Applied to the flat
    segment list after transcription and before the duration guard and the merge,
    so everything downstream (the merged transcript, the stored segment rows, beat
    evidence, highlights) sees one filtered set rather than each deciding for
    itself.

    Segment dicts are the shape :func:`merge_attributed_transcript` documents:
    ``start``, ``end``, ``text``, ``speaker``, optionally ``track_owner_id`` and
    ``words``, and optionally a provider's ``no_speech_prob`` / ``avg_logprob``.

    *language* is the campaign's pinned transcription language (#419), never a
    detected one. The script rule needs a language somebody *asserted*: guessing
    from the audio is what produced "Icelandic" from three seconds of English
    (#347), and acting on that guess here would delete the session.

    *vocabulary* is the exact term list this run sent to the ASR (#355), and
    *people* the character and NPC names among the campaign's nouns. A term is
    only read as a prompt echo when it is not a person's name; pass an empty
    *vocabulary* to disable that rule, which is what a caller that cannot resolve
    *people* should do.

    Returns ``(kept, dropped)``, each in the order it arrived. ``dropped`` carries
    the rule that fired, for the counts on the run record — see
    :func:`hallucination_drop_counts`.
    """
    latin_expected = (language or "").strip().lower() in _LATIN_SCRIPT_LANGUAGES
    people_keys = {" ".join(_drop_tokens(name)) for name in people}
    people_keys.discard("")
    non_person_terms = [
        term
        for term in vocabulary
        if (key := " ".join(_drop_tokens(term))) and key not in people_keys
    ]
    echoes = {" ".join(_drop_tokens(term)) for term in non_person_terms}
    # Pieces of those same terms (#576). Built from the non-person list for the
    # same reason the whole-term set is: a fragment of a person's name ("Viq")
    # is plausible speech, and the allow-list is what says so.
    fragments = _echo_fragments(non_person_terms) if echoes else set()
    # Every term, a person's name included, for the list rule (#1383): two
    # names and nothing else is the prompt even though one name alone is not.
    all_terms = _term_index(vocabulary) if vocabulary else {}
    term_prefixes = _term_prefixes(non_person_terms) if echoes else set()
    non_person_index = _term_index(non_person_terms) if echoes else {}

    kept: list[dict] = []
    dropped: list[DroppedSegment] = []
    for segment in segments:
        text = str(segment.get("text") or "")
        key = _drop_key(text)
        tokens = _drop_tokens(text)

        reason = None
        if not key:
            # Nothing but punctuation or whitespace: the lone "." case, and the
            # empty segment a provider can emit for a span of pure silence.
            reason = DROP_ARTEFACT
        elif _is_known_artefact(key):
            reason = DROP_ARTEFACT
        elif _is_repetition_loop(tokens):
            reason = DROP_REPETITION
        elif echoes and any(unit in echoes for unit in _repeated_units(tokens)):
            reason = DROP_PROMPT_ECHO
        elif fragments and _is_echo_fragment(tokens, fragments):
            reason = DROP_PROMPT_ECHO
        elif _is_repeated_person(tokens, people_keys):
            reason = DROP_PROMPT_ECHO
        elif all_terms and _is_list_echo(
            text, all_terms, non_person_index, term_prefixes, fragments
        ):
            reason = DROP_PROMPT_ECHO
        elif latin_expected:
            share = _latin_letter_share(text)
            if share is not None and share < _MIN_LATIN_LETTER_SHARE:
                reason = DROP_SCRIPT_MISMATCH
        if reason is None and _confidence_says_silence(segment, tokens):
            reason = DROP_NO_SPEECH

        if reason is None:
            kept.append(segment)
        else:
            dropped.append(DroppedSegment(segment=segment, reason=reason))
    return kept, dropped


def hallucination_drop_counts(dropped: list[DroppedSegment]) -> dict[str, int]:
    """``{reason: count}`` for *dropped* — what is stored on the run.

    A rule that dropped nothing is absent rather than zero, so the stored dict
    says which rules actually fired. An empty dict is the meaningful claim that
    the filter ran and removed nothing, which is not the ``NULL`` carried by a run
    made before the filter existed.
    """
    counts: dict[str, int] = {}
    for drop in dropped:
        counts[drop.reason] = counts.get(drop.reason, 0) + 1
    return counts


def hallucination_drops_by_speaker(dropped: list[DroppedSegment]) -> dict[str, int]:
    """``{speaker label: count}`` for *dropped* — what is logged.

    Per track as well as in total because the two answer different questions: a
    handful spread evenly is Whisper on room tone, while forty on one track is a
    microphone or a client that wants looking at.
    """
    counts: dict[str, int] = {}
    for drop in dropped:
        label = str(drop.segment.get("speaker") or "?")
        counts[label] = counts.get(label, 0) + 1
    return counts


# ── Names the transcriber gets wrong (#579) ───────────────────────────────────
#
# A GM lists what a character's name is heard as, and whole-word matches are
# snapped to the real name. Deterministic and stated by a person, because the
# alternative was tried: the campaign's vocabulary went to Whisper as an
# initial_prompt *and* as hotwords (#355, #577) and "Viq" still came back as
# Vic/Vick/Nick in all 22 mentions of one session. A decoder will not overturn a
# common English word the audio genuinely matches, and no amount of biasing asks
# it to.
#
# It matters twice over. The transcript reads wrong — and
# ``beat_service.validate_beats`` checks a beat's actor against the speaker
# labels and character names, so a line that says "Vic" cannot support a beat
# about Viq, and the beat is discarded as unsupported.


def snap_names(
    segments: list[dict],
    aliases: dict[str, str],
) -> tuple[list[dict], dict[str, int]]:
    """Rewrite *segments* so misheard names read as the real ones.

    *aliases* maps one misspelling to the canonical name it stands for —
    ``{"Vic": "Viq", "Vick": "Viq", "Adani": "Idani"}``. Built by
    ``vocabulary_service.build_alias_map`` from the campaign's characters, which
    is also where an alias that would collide with a real name is thrown out.

    Pure: no model, no network, no database, no clock, and *segments* is not
    mutated — every returned dict is a new one, in the order it arrived. Applied
    to the flat segment list after the hallucination filter and before the
    merge, so the transcript, the stored segment rows, beat evidence and
    highlights all see one corrected set. Deliberately *after* the filter: a
    snapped name can be a term this run sent to the ASR, and the filter's
    prompt-echo rule would then read a corrected one-word line as an echo of its
    own prompt and delete it.

    Every track is rewritten, not only the speaker's own: players say each
    other's characters' names constantly, and the mention that matters most for
    a beat is usually somebody else's.

    Matching is by whole word and ignores case. The word boundaries are
    ``(?<!\\w)`` / ``(?!\\w)`` rather than ``\\b`` so that they behave the same
    for an alias with punctuation in it, and so the possessive falls out for
    free: "Vic's" snaps to "Viq's" because an apostrophe is not a word
    character, while "Victor" is untouched because "t" is. Longer aliases are
    tried first, so an alias that contains another wins. Everything around the
    match — punctuation, spacing, the rest of the sentence — is preserved, and
    the replacement is the canonical spelling exactly, because a name has one
    correct spelling and inferring a different capitalisation from the position
    in the sentence is how "Viq" became "Vic" in the first place.

    ``words`` entries are rewritten too when a provider returned them, text
    only: their ``start``/``end`` are measured or estimated timings and a
    spelling correction says nothing about either. A multi-word alias will not
    match a single-word entry, which is accepted — the word list anchors
    highlights, and the segment text is what is read.

    Returns ``(snapped, counts)`` where *counts* is ``{canonical name: how many
    mentions were corrected}``, keyed by name because the question a reader has
    is "how wrong was this session about Viq". A name that needed no correction
    is absent rather than zero, and only a match that actually changed the text
    is counted, so the number never claims work that was not done. Words are not
    counted: they carry the same mentions as the segment text and would double
    every figure.
    """
    if not aliases or not segments:
        return [dict(segment) for segment in segments], {}

    # Longest first so "Vic Toria" wins over "Vic": Python's alternation takes
    # the first branch that matches at a position, not the longest, so the order
    # of this list *is* the rule. Ties broken by casefold for a stable pattern.
    ordered = sorted(aliases, key=lambda alias: (-len(alias), alias.casefold()))
    canonical = [aliases[alias] for alias in ordered]
    pattern = re.compile(
        r"(?<!\w)(?:"
        + "|".join(f"({re.escape(alias)})" for alias in ordered)
        + r")(?!\w)",
        re.IGNORECASE,
    )

    counts: dict[str, int] = {}

    def _replacement(match: re.Match, *, counted: bool) -> str:
        # Which alternative matched, rather than a lookup keyed on the matched
        # text: case-insensitive matching and casefold() do not agree for every
        # alphabet, and a name is not the place to find that out.
        name = canonical[(match.lastindex or 1) - 1]
        if match.group(0) == name:
            return name
        if counted:
            counts[name] = counts.get(name, 0) + 1
        return name

    def _snap(text: str, *, counted: bool) -> str:
        return pattern.sub(lambda m: _replacement(m, counted=counted), text)

    snapped: list[dict] = []
    for segment in segments:
        new = dict(segment)
        text = new.get("text")
        if isinstance(text, str) and text:
            new["text"] = _snap(text, counted=True)
        words = new.get("words")
        if isinstance(words, list) and words:
            new["words"] = [
                dict(word, text=_snap(word["text"], counted=False))
                if isinstance(word, dict) and isinstance(word.get("text"), str)
                else word
                for word in words
            ]
        snapped.append(new)
    return snapped, counts


# ── Duration invariants (#324) ────────────────────────────────────────────────
#
# Every per-speaker track is placed against one session wall clock and tail-
# padded to the recording's length, so each must span the whole session. When
# that stopped being true (#320), the merge combined mutually incomparable
# per-speaker clocks and produced a scrambled, misattributed transcript — for
# months, undetected, because nothing compared the audio against the duration
# the pipeline was already being handed.
#
# Checking timestamp monotonicity would not have caught it: the merge sorts by
# start time, so output is non-decreasing for *any* input. The detectable signal
# was always magnitude, not order.

DURATION_GUARD_MIN_SECONDS = 600  # below this, timing noise dominates
TRACK_COVERAGE_MIN = 0.9  # a track shorter than this fraction is broken
TRANSCRIPT_COVERAGE_MIN = 0.6  # merged timeline must span at least this much


# A track with at least this much detected speech that produced no segments at
# all was not transcribed — it was skipped. Below it, a speaker who only ever
# said "yeah" a few times can legitimately come back empty, and failing the
# whole session over them would be the quiet-player mistake again (#343).
SPEAKER_MISSING_MIN_SPEECH_SECONDS = 30.0


def check_every_speaker_was_transcribed(
    tracks: list[Track],
    segments: list[dict],
    speech_seconds: dict[str, float] | None = None,
) -> None:
    """Raise if a track we sent came back with no segments at all.

    The transcription server can skip a track it cannot read and still answer
    200 with everyone else's speech. Nothing downstream would notice: empty
    segments are filtered silently, and the merged transcript looks complete
    because it is complete for everybody who *is* in it.

    From the GM's side that reads as misattribution rather than absence. The
    missing player's actions survive only in other people's reactions to them,
    so the summary credits whoever reacted — which is exactly the complaint
    that started this milestone.

    *speech_seconds* maps a track owner to how much speech VAD actually found.
    Where it is known, a speaker who produced nothing is only an error if they
    had a substantial amount to transcribe; a player who said "yeah" twice can
    legitimately come back empty, and failing a whole session over them is the
    same quiet-player mistake #348 had to avoid. Without it, any absence is
    treated as an error, because the whole track was sent and should have
    yielded something.
    """
    produced = {str(s.get("track_owner_id") or "") for s in segments}
    missing = [t for t in tracks if t.owner_id not in produced]
    if not missing:
        return

    speech = speech_seconds or {}
    dropped: list[Track] = []
    for track in missing:
        seconds = speech.get(track.owner_id)
        if seconds is None or seconds >= SPEAKER_MISSING_MIN_SPEECH_SECONDS:
            dropped.append(track)
        else:
            log.warning(
                "Speaker %r produced no transcript from %.1fs of speech — too "
                "little to call a failure, but their words are missing",
                track.label,
                seconds,
            )

    if dropped:
        names = ", ".join(
            f"{t.label!r} ({speech.get(t.owner_id, 0):.0f}s of speech)" for t in dropped
        )
        raise RuntimeError(
            f"Transcription returned nothing for {len(dropped)} speaker(s) who "
            f"were sent: {names}. Refusing to build a transcript that silently "
            "omits a participant — their actions would be credited to whoever "
            "reacted to them."
        )


def drop_silent_tracks(tracks: list[Track]) -> tuple[list[Track], list[Track]]:
    """Split *tracks* into those worth transcribing and those that are silent.

    The bot already declines to upload a track with no speech (#348), but it
    cannot be the only line of defence: a track can also reach here from an
    older recording, a hand-placed directory, or a bot running a version behind
    the backend.

    It matters because of what silence does downstream. Whisper hallucinates
    repeated phantom text on silence — it is one of its best-documented failure
    modes — and attribution here is per track, so those invented lines would be
    published under the name of whoever owned the file. Someone who sat quietly
    through a session would be credited with things they never said.

    Detection scans for the first audible sample rather than decoding: a track
    that never rises above the floor *anywhere* contains nothing a transcriber
    could find, and finding that out is far cheaper than sending 77 minutes of
    nothing to a GPU.

    The scan is exhaustive, not sampled (#425). Sampling made the guard weaker
    the longer the session ran, and a guard against losing a quiet player that
    loses quiet players is worse than no guard at all.
    """
    speaking: list[Track] = []
    silent: list[Track] = []
    for track in tracks:
        try:
            audible = has_audible_speech(track.path, _SILENT_TRACK_PEAK)
        except EOFError:
            # The file ends inside its own header, so it holds no audio. One
            # such track must not stop everyone else's from being transcribed.
            log.warning("The file for %r is empty; leaving it out", track.label)
            silent.append(track)
            continue
        except UNREADABLE_WAV as exc:
            # Unreadable is not the same as silent — let transcription decide,
            # rather than quietly dropping a speaker over a stat() failure.
            log.warning(
                "Could not measure %r for silence; keeping it: %s", track.label, exc
            )
            speaking.append(track)
            continue
        (speaking if audible else silent).append(track)
    return speaking, silent


def merge_uncaptured_members(
    presence_ids: list[str] | None, silent_tracks: list[Track] | None
) -> list[str]:
    """Add the owners of backend-dropped tracks to the uncaptured list (#425).

    Dropping a silent track and telling nobody is half a guard. The bot already
    reports the people *it* declined to upload, and the GM sees them as attendance
    source ``in_channel_silent`` — but a track dropped here reached the same state
    by a different route and said nothing beyond a log line. The person vanished
    from the transcript, the summary was written without them, and the pipeline
    reported success.

    That route is not hypothetical: :func:`drop_silent_tracks` exists precisely
    for recordings the current bot did not produce — an older session, a
    hand-placed directory, a bot one version behind — which are exactly the cases
    where the bot's own report is absent.

    Merged rather than assigned, mirroring the bot's own merge: the two paths can
    each find someone the other did not, and the snapshot taken at stop already
    holds members who produced no packets at all.

    Returns a sorted list so the stored value does not depend on set ordering.
    """
    ids = set(presence_ids or [])
    ids |= {track.owner_id for track in (silent_tracks or []) if track.owner_id}
    return sorted(ids)


def narrow_speakers_to_captured(
    speakers: dict[str, str], silent_tracks: list[Track] | None
) -> dict[str, str]:
    """Drop the owners of silent tracks from *speakers* (#432).

    The necessary other half of :func:`merge_uncaptured_members`, and the reason
    that function did nothing for a release. ``speakers`` is built from every
    discovered WAV, before the silent ones are dropped, and it describes
    *captured speakers* — which a dropped owner is no longer.

    Both values are handed to ``generate_attendance_proposals``, which assigns
    ``spoke`` to every id in ``speakers`` first and then assigns
    ``in_channel_silent`` only to uncaptured ids **not already proposed**. So
    leaving a dropped owner in ``speakers`` meant ``spoke`` always won, and the
    person who never made a sound was reported to the GM as having spoken — the
    precise opposite of what #425 set out to fix.

    #425 tested ``merge_uncaptured_members`` on its own, where it is correct.
    The defect lived only in the pairing, so nothing saw it. Keep these two
    functions adjacent, and change them together.
    """
    dropped = {track.owner_id for track in (silent_tracks or []) if track.owner_id}
    if not dropped:
        return speakers
    return {owner: name for owner, name in speakers.items() if owner not in dropped}


# Frames read per iteration when scanning for speech. One second at 16 kHz —
# large enough that the loop overhead is irrelevant, small enough that a track
# whose speaker talks early stops almost immediately.
_SCAN_CHUNK_FRAMES = 16_000


def has_audible_speech(path: Path, threshold: int = 0) -> bool:
    """Does *path* contain any sample at or above *threshold*?

    Reads the file sequentially and **stops at the first sample loud enough**,
    rather than probing a fixed number of positions (#425). Sampling was the
    original approach and it silently degraded with file length: reads were
    capped at one second while their spacing scaled with the file, so a
    77-minute session got 32 seconds inspected out of 4,639 — 0.69% — with
    145-second gaps. It could only guarantee finding a speaker whose audio
    contained one contiguous block longer than that gap.

    That is exactly the wrong guarantee. A quiet player does not speak in one
    long block; they say a few words every several minutes, so their speech
    fell between the probes and their whole track was dropped before
    transcription, with the pipeline reporting success. Sol_Invictus spoke 163
    seconds of a 4,639-second session.

    Scanning is also *faster* in the case that matters. Anyone who speaks at
    all ends the loop as soon as they do; only a genuinely silent track is read
    to the end, and being certain about that one is the entire point.
    """
    with wave.open(str(path), "rb") as wf:
        if not wf.getnframes() or wf.getsampwidth() != 2:
            return False
        channels = wf.getnchannels()
        while True:
            chunk = wf.readframes(_SCAN_CHUNK_FRAMES)
            if not chunk:
                return False
            if audioop_max(chunk, 2 * channels) >= threshold:
                return True


def audioop_max(fragment: bytes, _width: int) -> int:
    """Largest absolute 16-bit sample in *fragment*.

    Hand-rolled because ``audioop`` was removed in Python 3.13 and this is the
    only thing the codebase wanted from it.
    """
    peak = 0
    for value in array.array("h", fragment[: len(fragment) - (len(fragment) % 2)]):
        magnitude = -value if value < 0 else value
        if magnitude > peak:
            peak = magnitude
    return peak


def _last_loud_frame(fragment: bytes, channels: int, threshold: int) -> int | None:
    """Index of the last frame in *fragment* at or above *threshold*, or None."""
    samples = array.array("h", fragment[: len(fragment) - (len(fragment) % 2)])
    for i in range(len(samples) - 1, -1, -1):
        value = samples[i]
        if (-value if value < 0 else value) >= threshold:
            return i // max(1, channels)
    return None


def last_audible_second(path: Path, threshold: int = 0) -> float | None:
    """When *path* last contains a sample at or above *threshold*.

    The mirror image of :func:`has_audible_speech`, and scanned from the end for
    the same reason that one scans from the start: the answer is usually found
    immediately. A track whose speaker was still talking near the end resolves
    on the first chunk read; only a track with a long silent tail is walked back
    through, and walking back through silence is exactly the measurement being
    asked for.

    Returns ``None`` for a track that is audible nowhere, or one this cannot
    read — callers must treat that as "unknown", never as zero.
    """
    with wave.open(str(path), "rb") as wf:
        frames = wf.getnframes()
        if not frames or wf.getsampwidth() != 2:
            return None
        rate = wf.getframerate() or 0
        if rate <= 0:
            return None
        channels = wf.getnchannels() or 1

        pos = frames
        while pos > 0:
            start = max(0, pos - _SCAN_CHUNK_FRAMES)
            wf.setpos(start)
            chunk = wf.readframes(pos - start)
            if not chunk:
                return None
            offset = _last_loud_frame(chunk, channels, threshold)
            if offset is not None:
                return (start + offset + 1) / rate
            pos = start
    return None


def audible_extent_seconds(tracks: list[Track], threshold: int = 0) -> float | None:
    """How far into the session any track still had something to transcribe.

    The latest audible moment across *tracks*. ``None`` when no track could be
    measured, which callers must treat as unknown rather than assuming silence.
    """
    latest: float | None = None
    for track in tracks:
        try:
            end = last_audible_second(track.path, threshold)
        except UNREADABLE_WAV as exc:
            log.warning(
                "Could not measure the audible extent of %r: %s", track.label, exc
            )
            continue
        if end is not None and (latest is None or end > latest):
            latest = end
    return latest


def derive_session_duration(audio_dir: Path) -> int:
    """Recover a session's length from the tracks on disk, or 0 if it cannot.

    A reprocess used to pass ``0`` for the duration, on the reasoning that a
    manual retry of an already-suspect recording should not be blocked by the
    guards. But ``0`` does not mean "proceed anyway" — it means *both* guards
    silently return, including the transcript-coverage one, which checks
    something a retry has no reason to skip. And nothing told the GM that the
    checks had been skipped at all (#421).

    The duration was never actually unknown: every track spans the whole session
    by construction since #320, so the longest one is the session. Deriving it
    lets the invariants run on a retry the same as on a first pass — and when a
    recording genuinely is mis-clocked, a retry that fails with "this track
    covers 8% of the session" is a far better outcome than one that quietly
    rebuilds the same scrambled transcript.

    Returns 0 when there is nothing readable to measure, which restores the old
    skip — the caller logs that rather than passing over it in silence.
    """
    longest = 0.0
    for wav in sorted(audio_dir.glob("*.wav")):
        try:
            longest = max(longest, _wav_duration_seconds(wav))
        except UNREADABLE_WAV as exc:
            log.warning("Could not read %s while sizing the session: %s", wav.name, exc)
    return int(longest)


def check_tracks_cover_session(tracks: list[Track], duration_seconds: int) -> None:
    """Raise if any track is materially shorter than the recorded session.

    The cheapest available check, and it runs before a byte reaches the GPU.
    Skipped when *duration_seconds* is trivially small, where timing noise
    dominates. It used to be skipped on every reprocess too, because the retry
    endpoints passed 0 — nominally so an admin could re-run a suspect recording
    without being blocked. In practice that disabled the transcript-coverage
    check as well, silently, and a retry that quietly rebuilds a scrambled
    transcript is not a service to anyone. Reprocess now derives the real
    duration (#421); see :func:`derive_session_duration`.
    """
    if duration_seconds <= DURATION_GUARD_MIN_SECONDS:
        return
    for track in tracks:
        try:
            track_seconds = _wav_duration_seconds(track.path)
        except UNREADABLE_WAV as exc:
            # One damaged file says nothing about the others' timeline.
            log.warning("Could not measure %r for coverage: %s", track.label, exc)
            continue
        if track_seconds < TRACK_COVERAGE_MIN * duration_seconds:
            raise RuntimeError(
                f"Track for {track.label!r} covers {track_seconds:.0f}s of a "
                f"{duration_seconds}s recording "
                f"({track_seconds / duration_seconds:.0%}). Per-speaker tracks "
                "must span the whole session — this recording would produce a "
                "scrambled, misattributed transcript. Check the bot's capture "
                "timeline before reprocessing."
            )


def check_transcript_covers_session(
    all_segments: list[dict], duration_seconds: int, tracks: list[Track]
) -> None:
    """Raise if the merged timeline covers only a fraction of the *audible* audio.

    Belt and braces behind :func:`check_tracks_cover_session`: catches the case
    where tracks are the right length but transcription came back covering only
    part of them.

    ## Why the denominator is not the wall clock (#431)

    It used to be, and that made the ratio *speech-end ÷ wall-clock*, which is
    not a coverage measure of anything. Every track is tail-padded with silence
    to the recording's full length, and nothing stops a recording when the
    channel empties — there is no ``voice_state_update`` listener, only the
    six-hour cap. So a table that played for two hours and forgot to stop for
    another fifty minutes produced a complete, correctly attributed transcript
    ending at 58% of the clock, and this guard destroyed it.

    Destroyed, not merely rejected: the check runs after transcription and
    before the merge, so the GPU work was already paid for and the segments
    were already correct. The duration is re-derived from the same padded tracks
    on every retry, so it failed identically each time, and the message blamed
    the capture clock — sending whoever read it into code that was working.

    The audible extent is the honest denominator. If the tracks fall silent
    forty minutes before the recording stops, a transcript that also stops there
    has covered everything there was to cover.

    *tracks* is required rather than optional on purpose. Defaulting it would
    leave a caller silently measuring against the wall clock again, which is the
    bug this exists to remove.
    """
    if duration_seconds <= DURATION_GUARD_MIN_SECONDS or not all_segments:
        return

    reference = audible_extent_seconds(tracks, _SILENT_TRACK_PEAK)
    if reference is None:
        # Unmeasurable is not zero. Falling back to the wall clock here would
        # reintroduce #431 through the back door, and this guard is not worth a
        # false positive: the shape it uniquely catches — full-length tracks on
        # mutually incomparable clocks — cannot be produced by capture since
        # #320 placed every track against a single t0.
        log.warning(
            "Could not measure the audible extent of any track; skipping the "
            "transcript coverage check rather than guessing at it"
        )
        return
    if reference <= DURATION_GUARD_MIN_SECONDS:
        return

    last_end = max(s["end"] for s in all_segments)
    if last_end < TRANSCRIPT_COVERAGE_MIN * reference:
        raise RuntimeError(
            f"Transcript timeline ends at {last_end:.0f}s, but the tracks carry "
            f"audible speech up to {reference:.0f}s "
            f"({last_end / reference:.0%} covered) of a {duration_seconds}s "
            "recording. Transcription returned only part of what was sent; "
            "refusing to merge."
        )


def order_segments(all_segments: list[dict]) -> list[dict]:
    """Return *all_segments* in stable, deterministic transcript order.

    Sorting by start time alone left the order of two segments sharing a start
    dependent on which path produced them — the VAD path feeds them in filename
    order, the session endpoint in whatever order the server returned. Adding
    the track owner as a tie-break makes the rendered transcript reproducible
    across runs, which matters now that beat evidence cites timestamps: the same
    input must always render the same lines (part of #345).
    """
    return sorted(
        all_segments,
        key=lambda s: (
            s["start"],
            str(s.get("track_owner_id") or ""),
            s.get("speaker") or "",
        ),
    )


def _overlap_owner(segment: dict) -> str:
    """The identity used to decide whether two segments are "the same track".

    ``track_owner_id`` when present; otherwise the speaker label. Two segments
    from the same track are the same person and never "overlap" in the sense
    that matters here, even if their timings touch or nest.
    """
    owner = segment.get("track_owner_id")
    return str(owner) if owner else str(segment.get("speaker") or "")


def mark_overlapping(segments: list[dict]) -> set[int]:
    """Index set of *segments* that intersect a segment from a different track (#345).

    Each segment needs ``"start"``, ``"end"``, and either ``"track_owner_id"``
    or ``"speaker"``. Returned indices refer to *segments* as given.

    Order-independent on purpose. The sweep below needs start order to be able
    to stop early, so it sorts internally rather than trusting the caller: a
    caller that passed an unsorted list would otherwise get a confidently wrong
    answer — some overlaps silently unmarked — rather than a slow one.
    ``render_transcript_from_rows`` renders in stored ``seq`` order and
    deliberately does not re-derive the sort, so that precondition is exactly
    the kind that holds today and quietly stops holding later.

    Two people talking over each other is invisible in a transcript rendered as
    one line per utterance in start order: if A speaks for 25 seconds and B
    interjects partway through, A's whole line prints before B's, so a reader
    (human or model) sees B's interjection as following A's reaction to it
    rather than causing it. Flagging the overlap lets the renderer show both
    lines as a range instead of a single instant, without touching any line
    that does not need it.

    The inner loop breaks on the first segment that starts at or after the
    outer segment's end, since nothing later in start-sorted order can
    intersect it either — so this stays close to linear on real transcripts,
    where overlapping speech is the exception rather than the rule.
    """
    # A line somebody typed in Foundry (#1382) is an instant, not speech: it
    # neither overlaps what was being said nor makes it a range.
    order = sorted(
        (
            i
            for i, s in enumerate(segments)
            if not str(s.get("speaker") or "").startswith(play_evidence.TYPED_PREFIX)
        ),
        key=lambda i: segments[i]["start"],
    )
    overlapping: set[int] = set()
    for a, i in enumerate(order):
        end_i = segments[i]["end"]
        owner_i = _overlap_owner(segments[i])
        for j in order[a + 1 :]:
            if segments[j]["start"] >= end_i:
                break
            if _overlap_owner(segments[j]) != owner_i:
                overlapping.add(i)
                overlapping.add(j)
    return overlapping


def merge_attributed_transcript(all_segments: list[dict]) -> str:
    """Merge per-speaker segment lists into a single attributed transcript.

    Output format::

        [00:00:12] Alice: Hello everyone.
        [00:00:15] Bob: Good to see you all.

    A line that overlapped a line from a *different* track renders a range
    instead of a single stamp — ``[00:00:12-00:00:18] Alice: ...`` — so a reader
    does not mistake simultaneous speech for sequential speech (#345). Every
    other line is rendered exactly as before: a universal range on every line
    was rejected because the second stamp costs more tokens than compaction
    (#341) saves, so the cost is paid only where the information is.

    *all_segments* is a flat list of segment dicts, each with ``"start"``,
    ``"end"``, ``"text"``, and ``"speaker"`` keys, optionally
    ``"track_owner_id"``.

    The single-timestamp form — and the leading *start* of a range form — is
    load-bearing: beat evidence cites these stamps, and ``beat_service`` parses
    lines back out of it to verify a claimed actor actually spoke a cited line.
    Changing the format means changing that parser in lockstep.

    Returns an empty string if *all_segments* is empty.
    """
    if not all_segments:
        return ""

    ordered = order_segments(all_segments)
    overlapping = mark_overlapping(ordered)
    lines = [
        render_transcript_line(
            seg["start"],
            seg["speaker"],
            seg["text"],
            end=seg["end"] if i in overlapping else None,
        )
        for i, seg in enumerate(ordered)
    ]
    return "\n".join(lines)


def render_transcript_line(
    start: float, speaker: str, text: str, end: float | None = None
) -> str:
    """Render one transcript line.

    The single definition of the load-bearing line format. Everything that
    writes a transcript line goes through here, and everything that reads one
    back — ``beat_service`` verifying cited evidence, member erasure scrubbing a
    speaker — is matched against this shape, so the format lives in one place.

    *end*, when given, renders ``[start-end]`` instead of ``[start]`` — used
    only for a line that overlapped a line from a different track (#345). A
    reader must accept both forms; where a reader needs a single timestamp
    (an index key, a window label) it uses *start*.
    """
    stamp = _format_timestamp(start)
    if end is not None:
        stamp = f"{stamp}-{_format_timestamp(end)}"
    return f"[{stamp}] {speaker}: {text}"


def compact_transcript(transcript: str) -> str:
    """Merge consecutive lines from the same speaker into one (#341).

    ``[HH:MM:SS] Name: `` costs 10-14 tokens per line — about seven for the
    bracketed stamp, a few for the name, one newline — and a transcript runs to
    1,000-2,500 lines, in the place where prompt size decides whether a session
    has to be chunked at all.

    Speech clusters: a person says three or four things in a row far more often
    than they alternate. Merging those runs removes both the repeated stamp and
    the repeated name, and keeps the run's **first** timestamp — so every stamp
    in the output is still a real line start that beat evidence can cite.

    Measured across seven real production transcripts (672k chars): 24-30%
    fewer lines and **10.9%** fewer characters, ~1,900-5,100 tokens per session.
    Less than the ~35% the issue estimated — speech clusters, but not as heavily
    as that assumed. The run cap below costs about one point of that and is
    worth it.

    Deliberately *not* coarsening timestamps into per-block headers, which the
    issue also proposed. Under block stamps a citation can only say "somewhere
    in this 30 seconds", and a block holds several speakers — so "this actor
    spoke this line" degrades to "this actor spoke near this line", which is
    the exact verification #332-#334 exist to provide. Tokens are worth less
    than that.

    A run is closed after ``_COMPACT_MAX_RUN_SECONDS`` regardless of who is
    speaking. Without that, a GM monologue spanning five minutes collapses to a
    single line at one timestamp — every beat drawn from it then shares a start
    time, so ordering *within* the monologue is lost, and a beat's cited
    evidence can be minutes away from the moment it describes. Capping the span
    keeps the timestamp honest to within half a minute, which is finer than the
    ranges beats work in, while still catching the common case of someone
    saying three things a few seconds apart.

    A line carrying a ``[start-end]`` range (#345) merges the same way, keyed
    off its *start* for the run-window decision below. The merged line keeps a
    range too if any line in the run had one — ``[first_start-last_end]``,
    where ``last_end`` is the largest end seen among the run's ranged lines —
    and otherwise emits the single first stamp, unchanged.

    Lines that do not parse pass through untouched and break the run, so a
    hand-edited transcript is never mangled.
    """
    if not transcript:
        return ""

    out: list[str] = []
    run_speaker: str | None = None
    run_start_stamp: str | None = None
    run_start_seconds: int = 0
    run_end_stamp: str | None = None
    run_end_seconds: int | None = None
    run_texts: list[str] = []

    def _flush() -> None:
        if run_speaker is None or run_start_stamp is None:
            return
        stamp = (
            f"{run_start_stamp}-{run_end_stamp}"
            if run_end_stamp is not None
            else run_start_stamp
        )
        out.append(f"[{stamp}] {run_speaker}: {' '.join(run_texts)}".rstrip())

    for line in transcript.split("\n"):
        match = beat_service.LINE_RE.match(line.strip())
        if not match:
            _flush()
            run_speaker = run_start_stamp = run_end_stamp = None
            run_end_seconds = None
            run_texts = []
            out.append(line)
            continue

        stamp_field, speaker, text = (g.strip() for g in match.groups())
        start_stamp, _, end_stamp = stamp_field.partition("-")
        end_stamp = end_stamp or None
        start_seconds = beat_service.parse_timestamp(start_stamp) or 0
        end_seconds = beat_service.parse_timestamp(end_stamp) if end_stamp else None

        if (
            speaker == run_speaker
            and start_seconds - run_start_seconds <= _COMPACT_MAX_RUN_SECONDS
        ):
            if text:
                run_texts.append(text)
            if end_seconds is not None and (
                run_end_seconds is None or end_seconds > run_end_seconds
            ):
                run_end_seconds, run_end_stamp = end_seconds, end_stamp
            continue

        _flush()
        run_speaker, run_start_stamp, run_start_seconds = (
            speaker,
            start_stamp,
            start_seconds,
        )
        run_end_seconds, run_end_stamp = end_seconds, end_stamp
        run_texts = [text] if text else []
    _flush()

    return "\n".join(out)


def render_transcript_from_rows(rows) -> str:
    """Render persisted ``TranscriptSegment`` rows as a transcript.

    Rendered in stored ``seq`` order rather than re-deriving the sort, so the
    text stays a faithful view of the rows: if the ordering key ever changes,
    an existing session still renders the way it was written rather than
    silently re-shuffling under citations that already point at it.

    Overlap ranges are marked with the same rule :func:`merge_attributed_transcript`
    uses (:func:`mark_overlapping`), so a re-render from rows is identical to
    the original render — ``reminder_tasks`` compares the two byte-for-byte to
    detect a hand-edited transcript, and that equality must hold for a freshly
    processed session.
    """
    ordered = sorted(rows, key=lambda r: r.seq)
    overlapping = mark_overlapping(
        [
            {
                "start": row.start_seconds,
                "end": row.end_seconds,
                "track_owner_id": row.track_owner_id,
                "speaker": row.speaker_label,
            }
            for row in ordered
        ]
    )
    return "\n".join(
        render_transcript_line(
            row.start_seconds,
            row.speaker_label,
            row.text,
            end=row.end_seconds if i in overlapping else None,
        )
        for i, row in enumerate(ordered)
    )


def _format_timestamp(seconds: float) -> str:
    """Format *seconds* as HH:MM:SS."""
    total = int(seconds)
    h, remainder = divmod(total, 3600)
    m, s = divmod(remainder, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


# ── Summarisation ─────────────────────────────────────────────────────────────


_WINDOW_SYSTEM_PROMPT = (
    "You are a campaign scribe for a tabletop RPG group. "
    "You are given ONE CONSECUTIVE EXCERPT from a longer session transcript, in "
    "the format '[HH:MM:SS] Speaker: text'. The leading timestamp is when the "
    "line was spoken and the name before the colon is who spoke it. "
    "A line showing two timestamps spans that range and overlapped another "
    "speaker — treat the two as simultaneous, not sequential. "
    "List what happens in this excerpt, in the order it happens, as 4-8 short "
    "bullet points. Name who does what. Note any NPC introduced, location "
    "reached, item found, or decision made. "
    "Do not speculate about what happened before or after the excerpt, and do "
    "not write an introduction or a conclusion — these notes will be combined "
    "with others."
)

_REDUCE_SYSTEM_PROMPT = (
    "You are a campaign scribe for a tabletop RPG group. "
    "You are given notes from consecutive excerpts of ONE session, each labelled "
    "with the time range it covers. They are already in chronological order. "
    "Write the session summary (3-6 paragraphs) from them, following that order "
    "— do not reorganise the session by theme or importance. "
    "Cover: key events and encounters, important NPC introductions or "
    "revelations, and significant player decisions. "
    # Asked for as content, not by name (#595) — see beat_service.HOOK_INSTRUCTION.
    f"{beat_service.HOOK_INSTRUCTION}"
    "Use plain prose — no bullet lists, and do not mention the excerpts, the "
    "notes, or the time ranges. "
    "Do not introduce events, people or places that do not appear in the notes."
)


@dataclass(frozen=True)
class TranscriptWindow:
    """One consecutive slice of a transcript, small enough to summarise alone."""

    index: int
    total: int
    text: str
    start_label: str | None = None
    end_label: str | None = None
    dice: tuple[str, ...] = ()
    """The window's public Foundry events, one line each (D359). Empty for a
    session with no play record, which then prompts exactly as it always did."""

    @property
    def range_label(self) -> str:
        if self.start_label and self.end_label:
            return f"{self.start_label}-{self.end_label}"
        return f"part {self.index + 1} of {self.total}"


# Matches both the plain ``[HH:MM:SS]`` stamp and the ``[HH:MM:SS-HH:MM:SS]``
# overlap range (#345); group 1 is always the leading *start* stamp, which is
# all a window label needs.
_TIMESTAMP_RE = re.compile(r"^\[(\d{2}:\d{2}:\d{2})(?:-\d{2}:\d{2}:\d{2})?\]")


def split_transcript_windows(
    transcript: str, max_prompt_tokens: int, overlap_lines: int | None = None
) -> list[TranscriptWindow]:
    """Split *transcript* into consecutive windows that each fit the budget.

    Splits on line boundaries only — never mid-line, which would hand a model an
    unattributed fragment. Timestamps are read from the line prefix purely to
    label each window's range; a transcript a GM has hand-edited into a different
    shape still chunks correctly, just without range labels.

    *overlap_lines* is how many trailing lines repeat at the head of the next
    window, so an exchange split across a boundary is visible from both sides.
    Defaults to ``_WINDOW_OVERLAP_LINES``; 0 disables it.

    Chunking here is a **context-management device, not an ordering device**.
    Windows are consecutive and are recombined in order, so nothing about the
    session's chronology depends on the model. That distinction matters: naive
    chunking — summarise pieces to prose, then ask a model to stitch them — genuinely
    does scramble a timeline, which is the objection this design has to answer.
    """
    overlap = _WINDOW_OVERLAP_LINES if overlap_lines is None else max(0, overlap_lines)
    lines = [line for line in transcript.splitlines() if line.strip()]
    if not lines:
        return []

    budget = max(1, max_prompt_tokens)
    chunks: list[list[str]] = []
    current: list[str] = []
    current_tokens = 0

    for line in lines:
        line_tokens = estimate_tokens(line) + 1
        if current and current_tokens + line_tokens > budget:
            chunks.append(current)
            # Carry a couple of lines forward so an exchange spanning the
            # boundary is visible from both sides.
            current = current[-overlap:] if overlap else []
            current_tokens = sum(estimate_tokens(x) + 1 for x in current)
        current.append(line)
        current_tokens += line_tokens

    if current:
        chunks.append(current)

    def _stamp(line: str) -> str | None:
        match = _TIMESTAMP_RE.match(line)
        return match.group(1) if match else None

    total = len(chunks)
    return [
        TranscriptWindow(
            index=idx,
            total=total,
            text="\n".join(chunk),
            start_label=_stamp(chunk[0]),
            end_label=_stamp(chunk[-1]),
        )
        for idx, chunk in enumerate(chunks)
    ]


async def _dispatch_prose(
    prompt: str,
    *,
    target: LLMConfig,
    system_prompt: str,
    record: "SummarisationRecord | None" = None,
) -> str:
    """Send one prose generation to the provider *target* names.

    *record*, when given, is marked if the provider cut the response off at its
    output cap (#338). Every prose call in a run shares one record: a summary is
    truncated if *any* of its parts was, and a GM asking "is what I am reading
    cut short" does not care which call it happened in.

    The provider is *resolved*, not sniffed. This function used to branch on
    ``"anthropic.com" in endpoint_url`` and friends even after #351 gave the
    config an explicit provider field, so an operator who pinned ``anthropic``
    on a gateway of their own got structured generation and ``/ask`` routed
    correctly and their session summaries sent — with an Anthropic key in a
    Bearer header — to the llama.cpp transport (#484). One resolve, the same one
    ``answer_question`` and ``generate_structured_text`` do, and the explicit
    setting wins everywhere or nowhere.
    """
    provider = llm_provider_for(target)
    name = provider.capabilities.name
    # The provider's declared window, as everywhere else: an explicit setting
    # wins, and a config that declares nothing gets the provider's own rather
    # than one universal guess (#336, #337). The prose paths carry the largest
    # prompts in the product, so an undeclared window matters most here.
    window = provider.capabilities.context_tokens

    preflight_prompt(
        prompt=prompt,
        context_tokens=window,
        provider=name,
        system_prompt=system_prompt,
    )

    async def _send() -> str:
        if name == "anthropic":
            return await _summarise_anthropic(
                prompt,
                target,
                system_prompt=system_prompt,
                record=record,
            )
        if name == "openai":
            return await _summarise_openai(
                prompt,
                target,
                system_prompt=system_prompt,
                record=record,
            )
        if name == "ollama":
            return await _summarise_ollama(
                prompt,
                target,
                system_prompt=system_prompt,
                record=record,
            )
        return await _summarise_llamacpp(
            prompt,
            target,
            system_prompt=system_prompt,
            record=record,
        )

    # The other half of the pair with ``generate_structured_text`` (#356): these
    # two functions are where every LLM path in the product resolves its
    # provider, so a cap here is a cap everywhere.
    #
    # This one waits in place rather than handing the task back to the queue.
    # By the time prose is being written the transcription is already paid for,
    # and re-running the task to get a slot would repeat the expensive half to
    # save the cheap one.
    return await provider_slots.run_with_slot(
        _send,
        kind=provider_slots.KIND_LLM,
        provider=name,
        host=provider_slots.endpoint_host(target.endpoint_url),
        limit=provider_slots.resolve_limit(
            provider_slots.KIND_LLM, provider.capabilities.concurrency_limit
        ),
        ttl=provider_slots.call_lease_ttl(ai_timeouts().prose_seconds),
        wait_seconds=provider_slots.LLM_WAIT_CEILING_SECONDS,
    )


# Extraction windows are capped here rather than sized by the provider's whole
# context (#423).
#
# Window size used to follow the declared context, so a 131k model was handed an
# entire 77-minute session — 21,346 tokens of transcript — and asked to find
# every event in it. Nothing else tried in #423 moved the floor; this did.
#
# Swept on a real session, four runs per point, qwen3.5-9B:
#
#   windows  coverage floor  coverage mean  attribution  beat validation
#      1          0.455          0.568         0.533          0.747
#      2          0.545          0.614         0.810          0.729
#      3          0.455          0.523         0.425          0.736
#      4          0.727          0.818         0.804          0.795
#      7          0.727          0.773         0.615          0.723
#
# Four windows — a ~7,000-token budget — is best or tied-best on everything. The
# floor goes from 5 of 11 events to 8 of 11 worst-case.
#
# The tail is the interesting part. Going finer than four does *not* cost
# coverage: seven windows holds the same floor. What it costs is **attribution**
# (0.804 to 0.615) and validation rate (0.795 to 0.723). Each window carries less
# surrounding dialogue, so the model has less to ground "who did this" in and
# cites less reliably. Window size trades finding events against attributing
# them, which is not the boundary-loss effect predicted here before the sweep.
#
# The dip at three is unexplained and is probably where the boundaries happen to
# fall in this one transcript; four runs cannot separate that from noise. It does
# not change where the optimum is, and it is recorded rather than smoothed over.
#
# It costs no extra tokens — the same transcript is read either way, in more and
# smaller pieces. #340 and #341 were right to fit more into a window for *cost*;
# the opposite holds for extraction *quality*, and they do not conflict because
# they concern different calls.
#
# Only extraction is capped. Compose is handed a beat list, not a transcript,
# and wants all the context it can get to write across the whole session.
#
# A token budget rather than a window count, so a three-hour session gets more
# windows of the same size rather than four huge ones. Overridable because this
# is one model on one session, and the useful size will move with the model —
# tune it with the #349 harness rather than by argument.
_EXTRACTION_CONTEXT_CAP = int(os.environ.get("QB_EXTRACTION_CONTEXT_CAP") or 11264)


def extraction_windows(transcript: str, header: str, context_tokens: int) -> list:
    """Split *transcript* into windows small enough to be read attentively.

    Shared with the #349 eval harness so both size windows identically — the
    harness having its own copy of this arithmetic is how an earlier fix
    measured as doing nothing.
    """
    effective = min(context_tokens, _EXTRACTION_CONTEXT_CAP)
    budget = max(1, prompt_budget_tokens(effective) - estimate_tokens(header) - 512)
    return split_transcript_windows(transcript, budget)


# Calls per window, per pass (#572). One retry, not a policy: the failures this
# exists for are intermittent — on the session that motivated it, window 4 of 5
# failed on every pass while its neighbours went through against the same
# endpoint, the same model and the same prompt shape — so a second call recovers
# the window that was about to be lost, and a window that fails twice in a row
# is a different problem, which a third call would not fix either.
_WINDOW_ATTEMPTS = 2

#: What one window did in one pass. ``"beats"`` is the only outcome that put
#: anything into the session's favour; ``"empty"`` is a parseable answer saying
#: this excerpt held no events, which is a legitimate thing for a quiet stretch
#: of a session to say; ``"error"`` is every attempt raising.
_WINDOW_BEATS = "beats"
_WINDOW_EMPTY = "empty"
_WINDOW_ERROR = "error"


def _beats_prompt(header: str, window) -> str:
    """The user prompt for one beats-extraction excerpt (shared with the retry below)."""
    return (
        f"{header}"
        f"Transcript excerpt {window.index + 1} of {window.total} "
        f"({window.range_label}):\n{window.text}\n\n"
        f"{play_evidence.dice_block(window.dice)}"
        f"Extract the beats from this excerpt now."
    )


async def _extract_one_pass(
    windows,
    header: str,
    *,
    extract,
    attempt: int,
    context_tokens: int | None = None,
    endpoint_url: str | None = None,
) -> tuple[list, dict[int, str]]:
    """One extraction pass over every window.

    Returns ``(raw_beats, outcomes)``, where *outcomes* maps a window index to
    what that window did this pass — see the ``_WINDOW_*`` constants. The caller
    needs that distinction to tell a stretch of session that was *lost* from one
    that genuinely held no events.

    A failed window is logged and skipped rather than fatal: one bad window must
    not lose a session, and the caller decides whether enough survived. But
    "logged" was doing very little (#572). The line ended in ``%s`` of the
    exception, which for a provider error carrying no message — llama.cpp's,
    routinely — printed ``Beat extraction failed for window 4/5 (pass 1): `` and
    stopped. The type and the repr always say something, and "the model returned
    nothing parseable" is now said in different words from "the call raised".

    Each window gets ``_WINDOW_ATTEMPTS`` calls before it is given up on, since
    the failures are intermittent per window rather than a property of the
    excerpt.

    **A** :class:`~app.services.llm_service.ContextWindowExceededError` **is not
    one of those intermittent failures** (#613, #614): the endpoint rejected
    this exact prompt as too large, and asking again with the same prompt would
    reject it again for the same reason, spending a call to learn nothing.
    Instead, this window's excerpt is re-split at the ratio the endpoint just
    demonstrated (``llm_service.record_context_ratio`` /
    ``effective_prompt_budget_tokens``) and each resulting piece is tried
    **once** — not looped, matching the "one retry" rule everywhere else this
    error is handled — before the window is given up on for this pass. Only
    happens when *context_tokens* and *endpoint_url* are given; callers that
    omit them (the #349 eval harness, today) get the pre-#614 behaviour: the
    rejection falls through to the generic ``except Exception`` below and is
    retried against the unchanged prompt like any other failure.
    """
    raw_beats: list = []
    outcomes: dict[int, str] = {}
    for window in windows:
        prompt = _beats_prompt(header, window)
        outcomes[window.index] = _WINDOW_ERROR
        for call in range(1, _WINDOW_ATTEMPTS + 1):
            try:
                found = await extract(
                    prompt,
                    window_index=window.index,
                    total_windows=window.total,
                )
            except ContextWindowExceededError as exc:
                if context_tokens is None or endpoint_url is None:
                    log.warning(
                        "Beat extraction: window %d/%d rejected as too large "
                        "for the endpoint's context window, but no endpoint "
                        "was given to calibrate against — falling back to a "
                        "plain retry (pass %d, attempt %d/%d)",
                        window.index + 1,
                        window.total,
                        attempt + 1,
                        call,
                        _WINDOW_ATTEMPTS,
                    )
                    continue
                log.warning(
                    "Beat extraction: window %d/%d rejected as too large for "
                    "the endpoint's context window (estimated %d tokens; the "
                    "endpoint counted %d against a %d-token window) — "
                    "recording the ratio and retrying once with a smaller "
                    "split (pass %d)",
                    window.index + 1,
                    window.total,
                    exc.estimated_tokens,
                    exc.n_prompt_tokens,
                    exc.n_ctx,
                    attempt + 1,
                )
                record_context_ratio(
                    endpoint_url,
                    n_prompt_tokens=exc.n_prompt_tokens,
                    estimated_tokens=exc.estimated_tokens,
                )
                corrected_budget = max(
                    1,
                    effective_prompt_budget_tokens(
                        min(context_tokens, _EXTRACTION_CONTEXT_CAP), endpoint_url
                    )
                    - estimate_tokens(header)
                    - 512,
                )
                sub_windows = split_transcript_windows(window.text, corrected_budget)
                if window.dice:
                    # The parent's events, shared out among the pieces by time
                    # (D359), so a re-split prompt keeps the block.
                    sub_windows = play_evidence.attach_dice(
                        sub_windows, _dice_pairs(window.dice)
                    )
                sub_found: list = []
                sub_ok = bool(sub_windows)
                for sub in sub_windows:
                    sub_prompt = _beats_prompt(
                        header, replace(sub, index=window.index, total=window.total)
                    )
                    try:
                        sub_result = await extract(
                            sub_prompt,
                            window_index=window.index,
                            total_windows=window.total,
                        )
                    except Exception as retry_exc:  # noqa: BLE001
                        log.warning(
                            "Beat extraction: retry after re-split still "
                            "failed for window %d/%d: %s: %r",
                            window.index + 1,
                            window.total,
                            type(retry_exc).__name__,
                            retry_exc,
                        )
                        sub_ok = False
                        continue
                    if sub_result:
                        sub_found.extend(sub_result)
                if sub_found:
                    outcomes[window.index] = _WINDOW_BEATS
                    raw_beats.extend(sub_found)
                elif sub_ok:
                    # Every piece answered, and every answer was "nothing
                    # here" — a legitimate quiet excerpt, not a loss.
                    outcomes[window.index] = _WINDOW_EMPTY
                # else: outcomes[window.index] stays _WINDOW_ERROR — at least
                # one piece of this window is genuinely unaccounted for.
                break
            except Exception as exc:  # noqa: BLE001 — one window is not a session
                log.warning(
                    "Beat extraction failed for window %d/%d (pass %d, attempt "
                    "%d/%d): %s: %r",
                    window.index + 1,
                    window.total,
                    attempt + 1,
                    call,
                    _WINDOW_ATTEMPTS,
                    type(exc).__name__,
                    exc,
                )
                continue
            if found:
                outcomes[window.index] = _WINDOW_BEATS
                raw_beats.extend(found)
            else:
                # Not a failure. The extractor answered, and the answer was "no
                # events in this excerpt", which the prompt explicitly allows.
                # Logged in its own words so that a session full of these is not
                # read as a session full of provider errors, or the reverse.
                outcomes[window.index] = _WINDOW_EMPTY
                log.info(
                    "Beat extraction returned no beats for window %d/%d "
                    "(pass %d, attempt %d) — an answer, not a failure",
                    window.index + 1,
                    window.total,
                    attempt + 1,
                    call,
                )
            break
    return raw_beats, outcomes


async def gather_validated_beats(
    windows,
    header: str,
    *,
    extract,
    transcript: str,
    identities: list,
    record: "SummarisationRecord | None" = None,
    failed_windows: list | None = None,
    context_tokens: int | None = None,
    endpoint_url: str | None = None,
) -> list:
    """Extract, validate and merge beats, taking more passes while they pay off.

    *extract* is injected so this one implementation serves both the pipeline
    and the #349 eval harness. The harness previously kept its own copy of this
    loop, which is how a compose fix once measured as changing nothing — it was
    never running the code under test. Anything the pipeline does to gather
    beats belongs here, not in two places free to drift apart.

    *context_tokens* and *endpoint_url*, both optional, are forwarded to
    :func:`_extract_one_pass` so a window rejected as too large for the
    endpoint's context window can be re-split and retried once against the
    endpoint it was actually rejected by (#613, #614). Omitted by the #349 eval
    harness, which has no live endpoint to calibrate against — a rejection
    there falls back to the pre-#614 plain retry, unchanged.

    Passes continue until one adds no new validated beat, bounded by
    ``MIN_``/``MAX_BEAT_EXTRACTION_PASSES``. A fixed two passes raised the mean
    and left the floor untouched, because the worst run is the one where both
    draws were poor and no fixed count rescues it. Stopping on the first dry
    pass instead spends the extra calls only on the sessions going badly, which
    are exactly the sessions setting the floor.

    Validation happens per pass, before merging, on purpose: "did this pass find
    anything new" has to mean anything new *that survives checking*, or a pass
    returning fresh hallucinations would look like progress and keep the loop
    running.

    A window that never once came back is reported rather than absorbed (#572).
    *failed_windows*, when given, is extended with the indices of windows whose
    every attempt in every pass raised — a stretch of the session about which
    nothing is known, as opposed to one the extractor read and found quiet. The
    same list lands on *record* as ``windows_failed``; the out-parameter exists
    because the #349 harness calls this without a record and the caller that
    writes the summary needs the indices to name the missing range to the GM.

    A window that errored in one pass and returned an empty answer in another is
    counted as failed too: the empty answer says nothing about the excerpt when
    the extractor has already demonstrated it cannot read it. A window that
    produced beats even once is never counted, however badly its other passes
    went — that stretch of session did reach the summary.
    """
    validations: list = []
    produced: set[int] = set()
    errored: set[int] = set()
    # What dedupe removed, per rule, summed over every pass (#588).
    removed: dict[str, int] = {}
    for attempt in range(max(1, beat_service.MAX_BEAT_EXTRACTION_PASSES)):
        raw, outcomes = await _extract_one_pass(
            windows,
            header,
            extract=extract,
            attempt=attempt,
            context_tokens=context_tokens,
            endpoint_url=endpoint_url,
        )
        for index, outcome in outcomes.items():
            if outcome == _WINDOW_BEATS:
                produced.add(index)
            elif outcome == _WINDOW_ERROR:
                errored.add(index)
        # Sorted on every merge, not only inside a pass (#566). `validate_beats`
        # orders what one pass returned and `dedupe_beats` preserves list order,
        # so the merged list was pass one's beats followed by pass two's — and
        # every run takes at least two passes. `render_beats_for_compose` sorts
        # again at the door, which is the guarantee; this keeps the list here in
        # the order everything else reading it (the record, the logs, the
        # recovery reminder) assumes it is in.
        merged = beat_service.in_time_order(
            beat_service.dedupe_beats(
                validations + beat_service.validate_beats(raw, transcript, identities),
                removed=removed,
            )
        )
        # Only beats that *survived checking* count as progress — which is what
        # the docstring above has always claimed and what the code did not do
        # (#333). `len(merged) - len(validations)` counted flagged beats too, so
        # a pass returning fresh, distinct hallucinations looked exactly like a
        # pass finding real events and kept the loop running to the cap. Each
        # extra pass is a full re-extraction over every window, so that is real
        # money spent on being told nothing.
        gained = sum(1 for r in merged if r.ok) - sum(1 for r in validations if r.ok)
        validations = merged
        log.info(
            "Beat extraction pass %d: %d new beat(s), %d total",
            attempt + 1,
            gained,
            len(validations),
        )
        if record is not None:
            record.extraction_passes = attempt + 1
        # `<= 0`, not `== 0`: dedupe now prefers a verified beat over an
        # unverified duplicate, so a pass can legitimately leave the verified
        # count unchanged or lower it while improving the set.
        if attempt + 1 >= beat_service.MIN_BEAT_EXTRACTION_PASSES and gained <= 0:
            break

    lost = sorted(errored - produced)
    if lost:
        # The failure #572 is about: on the replayed session this was window 4
        # of 5 — the payoff — and the only trace was one warning per pass with
        # an empty message on the end of it.
        log.warning(
            "Beat extraction never returned anything for %d of %d window(s) "
            "(%s) — that stretch of the session is not represented in the "
            "summary",
            len(lost),
            len(windows),
            ", ".join(f"{index + 1}" for index in lost),
        )
    if failed_windows is not None:
        failed_windows.extend(lost)

    # Every beat any pass validated, less the ones still standing: most of it is
    # normally a later pass re-finding what an earlier one did. The exact
    # duplicate rule's share is logged apart, because it is the new one (#588)
    # and the one whose effect is worth watching.
    collapsed = sum(removed.values())
    if collapsed:
        log.info(
            "Dedupe removed %d beat(s) across the passes: %d by shared citation "
            "and actor, %d exact duplicate(s) — same words, same second (#588)",
            collapsed,
            removed.get(beat_service.DEDUPE_SAME_EVENT, 0),
            removed.get(beat_service.DEDUPE_EXACT_DUPLICATE, 0),
        )
    if record is not None:
        # A list either way, never None: this run measured it, and `[]` is the
        # stronger claim that every window was read — the same convention
        # `hallucination_drops` set.
        record.windows_failed = list(lost)
        # A number whenever dedupe ran, 0 included; None stays for the runs
        # that never got here.
        record.beats_collapsed = collapsed
    return validations


# A window nobody could read, said out loud (#572).
#
# The pipeline's whole argument is that a GM can trust a summary because the
# things it cannot do are visible. A window that returned nothing in every pass
# is a stretch of the session the summary silently does not cover, and on the
# run that motivated this it was the payoff — the last twenty minutes, missing,
# with nothing on the page to say so.
#
# Plain prose at the end of the summary rather than a field on the record,
# because the person who needs to know is reading the summary. The record
# carries it too (`windows_failed`), for the run history.
#
# Timestamps to the minute: the range comes from a window boundary, which lands
# wherever a line happened to fall, and printing seconds would claim a precision
# that is not there.
_WINDOW_RANGE_RE = re.compile(r"^(\d{2}:\d{2}):\d{2}\s*-\s*(\d{2}:\d{2}):\d{2}$")

# "What's next?" — the hook COMPOSE_SYSTEM_PROMPT asks for, with the apostrophe
# the model actually typed, straight or curly, or absent.
_WHATS_NEXT_RE = re.compile(r"what.{0,1}s\s+next", re.IGNORECASE)

# A line that is the hook and nothing else: the phrase, with only punctuation,
# markup or whitespace either side of it — "What's next?", "**What’s next?**",
# "## Whats next". Anchored at both ends, so a sentence that merely contains the
# phrase ("Nobody knows what's next.") can never match.
_BARE_HOOK_RE = re.compile(rf"[\W_]*{_WHATS_NEXT_RE.pattern}[\W_]*", re.IGNORECASE)


def drop_empty_hook(summary: str) -> tuple[str, bool]:
    """Remove a closing "What's next?" heading that has nothing after it (#595).

    Every summary prompt asked for "a short 'What's next?' hook", and Gemma 4 26B
    printed the quoted phrase as a heading and stopped. The prompts now ask for
    what the paragraph must say; this is for the model that does it anyway,
    because a summary ending on an unanswered heading reads as cut off.

    Only the **last non-empty line** is considered, and only when that line is
    the phrase alone. A hook followed by content — on the same line or the next
    — is untouched, as is "what's next" anywhere mid-text. Everything before the
    removed line is returned unchanged apart from trailing whitespace.

    Returns ``(summary, dropped)``. Pure, so the caller decides what to record.
    """
    if not summary or not summary.strip():
        return summary, False
    lines = summary.rstrip().split("\n")
    if not _BARE_HOOK_RE.fullmatch(lines[-1].strip()):
        return summary, False
    return "\n".join(lines[:-1]).rstrip(), True


def _guard_empty_hook(summary: str, record: "SummarisationRecord | None") -> str:
    """:func:`drop_empty_hook`, recorded on *record* and in the log when it fires."""
    cleaned, dropped = drop_empty_hook(summary)
    if dropped:
        log.info(
            'The summary ended on a bare "What\'s next?" heading with nothing '
            "after it — removed (#595)"
        )
        if record is not None:
            record.hook_dropped = True
    return cleaned


def _unsummarised_window_sentence(range_label: str) -> str:
    """One sentence naming a stretch of session the summariser did not read."""
    match = _WINDOW_RANGE_RE.match((range_label or "").strip())
    where = f" (from {match.group(1)} to {match.group(2)})" if match else ""
    return (
        f"Part of the session{where} could not be summarised because the "
        "summariser returned nothing for it; the transcript is complete."
    )


def note_unsummarised_windows(summary: str, range_labels: list[str]) -> str:
    """Append the missing-window sentences to *summary*.

    Placed before the "What's next?" hook when one can be found, because the
    hook is the summary's closing line and a note tacked after it reads as part
    of the fiction. Otherwise at the end, which is still better than nowhere.

    Never rewrites a word of the composed prose: the note is inserted at a
    paragraph boundary and everything either side of it is left byte-identical.
    """
    if not summary or not summary.strip() or not range_labels:
        return summary

    note = " ".join(_unsummarised_window_sentence(label) for label in range_labels)

    breaks = list(re.finditer(r"\n[ \t]*\n", summary))
    starts = [0] + [match.end() for match in breaks]
    ends = [match.start() for match in breaks] + [len(summary)]
    for position, (start, end) in enumerate(zip(starts, ends)):
        # Never the first paragraph: a summary that opens by looking ahead would
        # otherwise put the note above everything it is a note about.
        if position and _WHATS_NEXT_RE.search(summary[start:end]):
            return f"{summary[:start]}{note}\n\n{summary[start:]}"
    return f"{summary.rstrip()}\n\n{note}"


def _prose_fallback(record: "SummarisationRecord | None") -> None:
    """Give up on beats, and unsay what the beats attempt measured (#572).

    ``windows_failed`` describes the summary the GM ends up with. When this
    path declines, the caller summarises the *whole* transcript as prose, so
    nothing is missing from what they read — and a window index left on the
    record would say the opposite, on a run whose ``used_beats`` is already
    ``false``. The same reason a window the extractor read and found quiet is
    not counted: a false alarm here is what stops the true one being believed.

    Returns None, so the two call sites read as the ``return None`` they were.
    """
    if record is not None:
        record.windows_failed = None
        record.windows_read = None
    return None


def _dice_pairs(lines: tuple[str, ...]) -> list[tuple[float, str]]:
    """Read ``[HH:MM:SS] ...`` dice lines back into ``(offset, line)``."""
    pairs = []
    for line in lines:
        m = _TIMESTAMP_RE.match(line)
        at = play_evidence._seconds_of(m.group(1)) if m else None
        if at is not None:
            pairs.append((float(at), line))
    return pairs


def mark_bookmarked_beats(validations: list, bookmarks_s: list[float]) -> list:
    """Mark beats within a minute of a bookmark essential (D353, #607).

    The same mechanism as a GM's emphasis: ``Beat.emphasised`` puts the beat on
    top of the compose cap, marks it in the compose input and makes it required.
    Only in this run: nothing is stored as the GM's own emphasis.
    """
    out = []
    for result in validations:
        beat = result.beat
        if not beat.emphasised and play_evidence.near_a_bookmark(
            beat.t_start,
            beat.t_end,
            bookmarks_s,
            play_evidence.BOOKMARK_BEAT_WINDOW_S,
        ):
            result = replace(result, beat=replace(beat, emphasised=True))
        out.append(result)
    return out


async def _summarise_from_beats(
    transcript: str,
    *,
    header: str,
    identities: list,
    target: LLMConfig,
    record: "SummarisationRecord | None" = None,
    raw_transcript: str | None = None,
    play: "play_evidence.PlayEvidence | None" = None,
) -> str | None:
    """Extract structured beats, validate them in code, then compose prose.

    *play* is the session's public Foundry record (D359, D353): its non-chat
    events ride in each window's prompt as "What the dice said", and a beat
    within a minute of a bookmark is marked essential before compose.

    *transcript* is the compacted view every prompt and every citation works
    from. *raw_transcript* is the same session before compaction, carried down
    only for the answer-shaped check (#584), which asks how a line was *said* —
    a question a merged run of lines cannot answer.

    Returns None when nothing usable survives, so the caller can fall back to
    prose summarisation rather than failing the session. A provider that cannot
    hold a JSON shape, or a model that cites nothing, should degrade to a worse
    summary — not to no summary.

    What this buys over prose chunking is that both reported failure modes stop
    being matters of trust. Chronology is a ``sorted()`` over beat start times,
    and every claimed actor is checked against the lines the model cited.
    """
    # The caller used to resolve this and pass it down; the target carries it
    # now, and ``resolve_window`` applies the same conservative fallback for a
    # config that declares nothing.
    context_tokens = resolve_window(target.context_tokens)
    windows = extraction_windows(transcript, header, context_tokens)
    if not windows:
        return None
    if play:
        windows = play_evidence.attach_dice(windows, play.dice)
    log.info(
        "Extracting beats from %d window(s) of a %d-token context",
        len(windows),
        context_tokens,
    )
    if record is not None:
        record.windows_read = len(windows)

    def _note_schema_not_enforced() -> None:
        if record is not None:
            record.schema_degraded = True

    async def _extract(prompt: str, *, window_index: int, total_windows: int) -> list:
        return await beat_service.extract_beats(
            prompt,
            target=target,
            on_repair=_note_schema_not_enforced,
        )

    # Filled by `gather_validated_beats` with the windows nothing was ever
    # returned for. Read here rather than from the record because the record is
    # optional and the GM-facing note is not (#572).
    failed_windows: list[int] = []
    validations = await gather_validated_beats(
        windows,
        header,
        extract=_extract,
        transcript=transcript,
        identities=identities,
        record=record,
        failed_windows=failed_windows,
        context_tokens=context_tokens,
        endpoint_url=target.endpoint_url,
    )
    missing_ranges = [
        windows[index].range_label
        for index in failed_windows
        if 0 <= index < len(windows)
    ]
    if play and play.bookmarks_s:
        validations = mark_bookmarked_beats(validations, play.bookmarks_s)

    if record is not None:
        # Recorded before the survival check below, so a run where nothing
        # validated still leaves evidence of what was extracted and why every
        # beat was rejected — that is the run a GM most needs to see, and the
        # one that used to leave nothing behind but a fallback summary.
        record.validations = list(validations)

    if not validations:
        log.warning(
            "Beat extraction produced nothing across %d window(s)", len(windows)
        )
        return _prose_fallback(record)

    valid = [result for result in validations if result.ok]
    log.info(
        "Beat validation: %s across %d window(s)",
        beat_service.summarise_validation(validations),
        len(windows),
    )
    for result in validations:
        if not result.ok:
            # Flagged, not silently dropped — a real event with a bad citation
            # would otherwise vanish with nothing to show for it.
            log.info(
                "Unverified beat [%s]: %s (%s)",
                result.beat.range_label,
                result.beat.summary,
                "; ".join(result.problems),
            )

    if not valid:
        log.warning("No beat survived validation — falling back to prose summarisation")
        return _prose_fallback(record)

    _log_answer_shaped_beats(
        validations,
        transcript=transcript,
        identities=identities,
        raw_transcript=raw_transcript,
    )
    _log_unlabelled_table_admin(validations, identities=identities)

    return await compose_from_validations(
        validations,
        header=header,
        identities=identities,
        target=target,
        record=record,
        missing_ranges=missing_ranges,
    )


async def compose_from_validations(
    validations: list,
    *,
    header: str,
    identities: list,
    target: LLMConfig,
    record: "SummarisationRecord | None" = None,
    missing_ranges: list[str] | None = None,
) -> str:
    """Write the summary prose from already-validated beats (#424).

    Everything the beats path does *after* extraction and validation: select
    what gets narrated, compose, condense first if the list will not fit, guard
    the empty hook, ask again for dropped events, run the critic, and note any
    stretch of session the summariser never read.

    Two callers, one step. ``_summarise_from_beats`` hands over what it just
    extracted; ``summary_recompose_service`` hands over a stored run's beats
    with a GM's corrections applied. Split out of the former rather than copied
    for the latter because a copy is exactly how #349's harness came to measure
    a compose step the product was no longer running (see
    ``recover_dropped_events``) — and a GM's correction that produced different
    prose from a different compose would be a second, unmeasured summariser.

    *missing_ranges* are the ``range_label``s of windows nothing was returned
    for; they become the plain sentence :func:`note_unsummarised_windows` adds.
    Only ``ok`` entries in *validations* are ever narrated — the caller decides
    what ``ok`` means, which is how a GM-rewritten beat that failed validation
    reaches the prose: its caller clears the problems it vouched past.
    """
    context_tokens = resolve_window(target.context_tokens)
    valid = [result for result in validations if result.ok]
    missing_ranges = list(missing_ranges or [])

    # What the *summary* is written from, which on a long session is a subset of
    # what the run verified (#568). Everything else keeps the full list: the
    # record stores every beat, and the event log under the summary renders every
    # verified one, so capping here narrows the prose and loses nothing.
    for_compose = beat_service.select_beats_for_compose(validations)
    # Counted on the verified beats either side, because below the cap
    # `for_compose` is the whole list — flagged beats included — and comparing
    # lengths would read that as a selection having happened. Table admin is
    # never narrated at any size (#596), so it is not counted as left out.
    selected = sum(1 for result in for_compose if result.ok)
    narratable = sum(
        1 for result in valid if result.beat.kind != beat_service.TABLE_ADMIN
    )
    if selected < narratable:
        log.info(
            "Summarising from %d of %d verified event(s) — the rest are in the "
            "session's event log, which renders all of them",
            selected,
            narratable,
        )

    rendered = beat_service.render_beats_for_compose(for_compose)
    compose_prompt = (
        f"{header}Verified events, in order:\n{rendered}\n\n"
        f"Write the session summary now."
    )
    if not fits_in_context(compose_prompt, context_tokens):
        log.info("Beat list exceeds the compose budget — condensing it first")
        rendered = await _summarise_chunked(
            rendered,
            header=header,
            target=target,
            record=record,
            # This is a beat list, not a transcript, and saying so matters:
            # the default prompts describe '[HH:MM:SS] Speaker: text' excerpts
            # and would have the model read a rendered beat list as dialogue
            # (#334). Both passes get prompts that name what they are actually
            # holding, and both are told nothing may be dropped — the list has
            # already been filtered twice.
            window_system_prompt=beat_service.CONDENSE_BEATS_SYSTEM_PROMPT,
            reduce_system_prompt=beat_service.CONDENSE_BEATS_SYSTEM_PROMPT,
        )
        compose_prompt = (
            f"{header}Verified events, in order:\n{rendered}\n\n"
            f"Write the session summary now."
        )

    summary = await _dispatch_prose(
        compose_prompt,
        target=target,
        system_prompt=beat_service.COMPOSE_SYSTEM_PROMPT,
        record=record,
    )

    async def _compose(prompt: str) -> str:
        return await _dispatch_prose(
            prompt,
            target=target,
            system_prompt=beat_service.COMPOSE_SYSTEM_PROMPT,
            record=record,
        )

    composed = await recover_dropped_events(
        summary,
        # The selected list, not the full one (#568). This step asks the model
        # again for events the first draft left out; handing it events the prompt
        # deliberately never mentioned would re-request the whole session on the
        # retry and undo the cap.
        validations=for_compose,
        compose_prompt=compose_prompt,
        compose=_compose,
    )
    # Before the missing-window note, deliberately (#595). The note is placed
    # relative to the hook, so a bare heading still present at that point would
    # decide where the note goes and then be removed from under it — or, if the
    # guard ran later and missed it, survive because the note was placed above.
    composed = _guard_empty_hook(composed, record)
    _log_unsupported_sentences(
        # The full list here, on the other hand. This asks "does the prose name
        # anyone no verified beat accounts for", and a name from a beat the
        # selection left out is a real person from this session, not an
        # invention — so the wider set is the correct allowed set, and the
        # narrower one would cry wolf.
        composed,
        validations=validations,
        identities=identities,
        record=record,
    )
    # After the critic, deliberately: the note is this pipeline's own prose, and
    # running a hallucination check over a sentence the pipeline wrote about
    # itself would be checking our work against our work.
    return note_unsummarised_windows(composed, missing_ranges)


def _log_answer_shaped_beats(
    validations: list,
    *,
    transcript: str,
    identities: list,
    raw_transcript: str | None = None,
) -> None:
    """Count verified beats that may be answers to questions rather than events.

    The failure #584 records: a GM line answering "where were we before?" in the
    present tense, extracted as a reveal, and repeated faithfully by every
    summariser because it passed every check the validator can make. The fix is
    the extraction prompt; this is the measurement that says whether it worked.
    See ``beat_service.answer_shaped_beats`` for why it reports rather than
    rejects.

    Log only, like the critic below. Nothing is dropped, nothing is rewritten,
    and the count is deliberately all that is logged: the beat's own text is the
    GM answering a question in a real session, and the beats are already
    persisted with their citations for anyone who needs to look one up.
    """
    findings = beat_service.answer_shaped_beats(
        validations, transcript, identities, raw_transcript=raw_transcript
    )
    if not findings:
        return
    log.info(
        "%d verified beat(s) cite only a short %s reply that follows a player's "
        "question — those may be context rather than events (#584)",
        len(findings),
        beat_service.GM_LABEL,
    )


def _log_unlabelled_table_admin(validations: list, *, identities: list) -> None:
    """Say how many verified beats look like table admin but were labelled
    ``other`` (#596).

    The extraction prompt asks for ``table_admin`` on the table running the
    game, and whether a given model complies is not something a test can tell
    us. One line per run, zero included, because zero is the answer we are
    hoping to read. Changes nothing: see ``beat_service.looks_like_table_admin``
    for why a regex over a model's sentence may count but not relabel.

    The count only — never a beat's text, which is a sentence about a real
    session, for the same reason ``_log_answer_shaped_beats`` logs none.
    """
    count = len(beat_service.unlabelled_table_admin(validations, identities))
    log.info("%d beats look like table admin but were labelled other (#596)", count)


def _log_unsupported_sentences(
    summary: str,
    *,
    validations: list,
    identities: list,
    record: "SummarisationRecord | None",
) -> None:
    """Log any composed sentence the critic pass (#334) cannot ground.

    ``recover_dropped_events`` checks the opposite failure — a verified event
    missing from the prose. This is its complement: a name in the prose that
    no verified beat or speaker accounts for, which is the hallucination
    direction the prompt alone used to be trusted to prevent. See
    ``beat_service.unsupported_sentences`` for what "unsupported" means and
    why it is deliberately conservative.

    Log only, on purpose. Never raises, never rewrites *summary*, and the
    caller's return value is untouched either way — a summary the GM can read
    beats one withheld because a heuristic was unsure.
    """
    findings = beat_service.unsupported_sentences(validations, identities, summary)
    if record is not None:
        record.unsupported_sentences = len(findings)
    if not findings:
        return
    # The reason, never the sentence. This module's own invariant is that
    # neither the transcript nor the summary is ever written to logs (see the
    # module docstring), and a flagged sentence is a fragment of the summary —
    # which for a session of real people talking is exactly the content that
    # invariant exists to keep out of log aggregators and support tickets.
    #
    # Nothing is lost by it: the reason already names the ungrounded name, which
    # is the actionable half. Anyone who needs the sentence has the summary.
    log.warning(
        "Composed summary has %d sentence(s) naming someone no verified beat "
        "accounts for: %s",
        len(findings),
        "; ".join(sorted({reason for _, reason in findings})),
    )


async def recover_dropped_events(
    summary: str,
    *,
    validations: list,
    compose_prompt: str,
    compose,
) -> str:
    """Ask once more for any verified event the first draft left out (#423).

    Everything else in this pipeline checks the model's work in code rather than
    trusting it, and compose was the last step that did not. Measured on a real
    session, it discarded roughly a quarter of the events extraction had found
    and the validator had confirmed — one of them in three runs out of three,
    so a stricter prompt alone is a hope, not a guarantee.

    Deliberately bounded and non-fatal. One retry, and the result is kept only
    if it actually covers more; a worse second draft is discarded. The check is
    a heuristic (see ``unrepresented_beats``) so it will sometimes re-request an
    event that was already there — which costs one extra call, against the
    alternative of a GM silently never learning their session had more in it.

    *compose* is injected rather than called directly so the #349 eval harness
    runs this exact code instead of its own copy of it. It had a copy, which is
    how the first version of this fix measured as doing nothing at all: the
    harness mirrored the compose sequence, so a change to the real one was
    invisible to the thing built to measure changes to it.

    **A GM-emphasised event counts first** (#607). "Covers more" is judged on
    emphasised events missing, then on all events missing, so a retry that
    brings back an event the GM marked as essential is kept even if it loses an
    ordinary one — the GM said which of the two the summary must have.
    """
    if not summary:
        return summary

    missing = beat_service.unrepresented_beats(validations, summary)
    if not missing:
        return summary

    def _shortfall(beats: list) -> tuple[int, int]:
        return (sum(1 for beat in beats if beat.emphasised), len(beats))

    log.info(
        "Compose left out %d of %d verified event(s), %d of them emphasised by "
        "the GM; asking again",
        len(missing),
        sum(1 for v in validations if v.ok),
        _shortfall(missing)[0],
    )
    try:
        retry = await compose(
            f"{compose_prompt}\n\n"
            f"{beat_service.render_missing_beats_reminder(missing)}"
        )
    except Exception as exc:  # noqa: BLE001 — the first draft is still good
        log.warning("Retry for dropped events failed, keeping first draft: %s", exc)
        return summary

    if not retry:
        return summary

    still_missing = beat_service.unrepresented_beats(validations, retry)
    if _shortfall(still_missing) >= _shortfall(missing):
        # No better. Keeping the first draft rather than a second one that
        # covers no more but may have drifted in other ways.
        log.info(
            "Retry recovered nothing (%d still missing) — keeping the first draft",
            len(still_missing),
        )
        return summary

    log.info(
        "Retry recovered %d event(s); %d still unrepresented, %d of them "
        "emphasised by the GM",
        len(missing) - len(still_missing),
        len(still_missing),
        _shortfall(still_missing)[0],
    )
    if still_missing:
        # Surfaced rather than swallowed: these are events the transcript
        # supports that the summary does not mention, which is exactly the kind
        # of quiet loss this milestone exists to make visible.
        log.warning(
            "Summary does not represent %d verified event(s): %s",
            len(still_missing),
            "; ".join(f"[{b.range_label}] {b.summary[:60]}" for b in still_missing),
        )
    return retry


async def _summarise_chunked(
    transcript: str,
    *,
    header: str,
    target: LLMConfig,
    record: "SummarisationRecord | None" = None,
    window_system_prompt: str | None = None,
    reduce_system_prompt: str | None = None,
    depth: int = 0,
) -> str:
    """Summarise a transcript too large for one prompt, in order.

    The two system prompts are overridable because this function is also used to
    condense an over-long *beat list* (#334), which is not a transcript and must
    not be described to the model as one — the default prompts tell it it is
    reading ``'[HH:MM:SS] Speaker: text'`` excerpts, and a rendered beat list is
    ``[hh:mm:ss-hh:mm:ss] (kind) actors: summary``.

    Map each consecutive window to short notes, then reduce the ordered notes
    into prose. Chronology is carried by the *ordering of the windows*, which is
    fixed in code — the model never sees the whole session at once and so is
    never in a position to reorder it.

    Windows are summarised sequentially rather than concurrently. A local
    llama.cpp server has a small fixed slot count, and firing every window at
    once would queue behind it anyway or trip a hosted provider's rate limit.
    Each window's call now takes a declared provider slot on its way out
    (#356), so widening this loop is a real option on an endpoint that declares
    the capacity — but it is a separate change, and sequential is still what a
    one-slot box wants.
    """
    context_tokens = resolve_window(target.context_tokens)
    budget = prompt_budget_tokens(context_tokens)
    # Leave room for the header, which is repeated on every window.
    window_budget = max(1, budget - estimate_tokens(header) - 256)
    windows = split_transcript_windows(transcript, window_budget)
    if not windows:
        return ""
    if record is not None:
        record.windows_read = len(windows)

    log.info(
        "Transcript exceeds the prompt budget — summarising in %d window(s) of "
        "~%d tokens against a %d-token window",
        len(windows),
        window_budget,
        context_tokens,
    )

    notes: list[str] = []
    for window in windows:
        prompt = (
            f"{header}"
            f"Excerpt {window.index + 1} of {window.total} "
            f"({window.range_label}):\n{window.text}\n\n"
            f"List what happens in this excerpt now."
        )
        note = await _dispatch_prose(
            prompt,
            target=target,
            system_prompt=window_system_prompt or _WINDOW_SYSTEM_PROMPT,
            record=record,
        )
        if note.strip():
            notes.append(f"--- {window.range_label} ---\n{note.strip()}")

    if not notes:
        raise RuntimeError(
            "No excerpt produced any notes — the transcript may be empty or the "
            "model returned nothing for every window."
        )

    joined = "\n\n".join(notes)
    reduce_prompt = (
        f"{header}Session notes, in order:\n{joined}\n\nWrite the session summary now."
    )

    # The reduce input is normally far smaller than one window, but a very long
    # session with many windows can grow it. Fold the notes down a level rather
    # than sending an over-long prompt — the same failure this exists to avoid.
    #
    # Bounded, because folding only terminates if each pass actually shrinks the
    # text, and nothing guarantees a model does that. A model that answers a
    # condense request with something the same length — or longer — recursed
    # here forever: the process climbs until the OOM killer takes the worker,
    # and a GM sees a session stuck processing with no error anywhere. Found by
    # writing the first test for this branch, which killed the runner.
    if not fits_in_context(reduce_prompt, context_tokens) and depth >= _MAX_FOLD_DEPTH:
        log.warning(
            "Notes still exceed the budget after %d condensing pass(es) — sampling "
            "them to fit rather than folding again. The model is not shortening "
            "what it is given.",
            depth,
        )
        # sample_evenly rather than truncate: no contiguous slice of a session's
        # notes is the right answer, and the end of the session is exactly what
        # head-truncation would drop (#340).
        joined = sample_evenly(joined, int(prompt_budget_tokens(context_tokens) * 3))
        reduce_prompt = (
            f"{header}Session notes, in order:\n{joined}\n\n"
            f"Write the session summary now."
        )
    elif not fits_in_context(reduce_prompt, context_tokens):
        log.info(
            "Reduce prompt still exceeds the budget across %d windows — "
            "condensing the notes once more",
            len(notes),
        )
        return await _summarise_chunked(
            joined,
            header=header,
            target=target,
            record=record,
            # The recursion is over *notes* now, not the original input, so the
            # caller's override no longer describes what the model is reading —
            # but neither does the transcript-shaped default. Notes are what the
            # window prompt produces, so the defaults are right from here down.
            window_system_prompt=None,
            reduce_system_prompt=None,
            depth=depth + 1,
        )

    return await _dispatch_prose(
        reduce_prompt,
        target=target,
        system_prompt=reduce_system_prompt or _REDUCE_SYSTEM_PROMPT,
        record=record,
    )


@dataclass
class SummarisationRecord:
    """What a summarisation run did, for the caller to persist (#332, #333).

    Filled in as the run proceeds and left alone on the prose fallback, where
    there are no beats to record. Passing a mutable record rather than changing
    ``summarise``'s return type keeps its two dozen call sites untouched — and
    a caller that does not care about the detail simply does not pass one.

    The beats used to exist only inside this module for the length of one task.
    Everything that wanted them — showing a GM the events behind their summary,
    tracking validation rate over time, anything built on the structure — needed
    them to outlive it.
    """

    validations: list = dataclass_field(default_factory=list)
    extraction_passes: int = 0
    used_beats: bool = False
    """False when the run fell back to prose, which is itself worth recording:
    it means chronology and attribution were trusted rather than checked."""

    unsupported_sentences: int = 0
    """How many composed sentences the critic pass could not ground in a
    verified beat or speaker identity (#334) — a count, not the sentences
    themselves, so this record does not become a second place the prose
    summary gets stored. The critic is log-only: this is provenance, not a
    gate, and a nonzero count here never means the summary was changed or
    withheld."""

    schema_degraded: bool = False
    """The schema was not enforced for this run.

    On llama.cpp and Ollama the beat schema compiles to a decoding grammar: a
    conforming server *cannot* emit malformed JSON. Two things set this, and
    the order is the point:

    * **Up front** (#358), when :func:`llm_provider_for` resolves a provider
      that *declares* ``ADVISORY`` or ``NONE`` schema enforcement. No output has
      been seen yet; none needs to be. This is the honest reading of #332's
      "providers without schema enforcement are flagged as degraded".
    * **At repair time** (#332), when the tolerant parser had to fix what came
      back. Kept, because it also catches a provider that claims enforcement and
      does not deliver it — precisely #281, where a documented llama.cpp request
      shape was silently ignored while unit tests stayed green.

    Repair alone was the original criterion and is too weak on its own: it fires
    only on the runs where unenforced output happened to be *visibly* broken,
    and stays False for the runs where it was plausible and wrong.
    """

    capability_gaps: list[dict] | None = None
    """What the configured providers could not do, at the time of this run (#358).

    Populated before generation starts, so it describes the configuration rather
    than the outcome. ``process_audio`` seeds it with both sides (ASR and LLM);
    :func:`summarise` fills in the LLM side for any other caller, so a record
    passed in from anywhere carries at least the gaps that could affect the
    prose. ``None`` means nothing was resolved — never "no gaps", which is
    ``[]``.
    """

    hallucination_drops: dict[str, int] | None = None
    """What the hallucination filter removed before this run read the transcript,
    as ``{reason: count}`` (#569).

    Seeded by ``process_audio``, which is the only caller that runs the filter —
    every other caller of :func:`summarise` is handed a transcript that was
    filtered on the run that produced it, and leaves this ``None``. ``None``
    therefore means "not measured on this run", where ``{}`` is the stronger claim
    that the filter ran and found nothing. Counts, never the text: the dropped
    lines are gone deliberately, and this record must not become the place they
    come back.
    """

    transcription_losses: dict | None = None
    """The speech this run's transcript is missing (#1609), as
    ``TranscriptionLosses.as_record`` gives it. ``None`` when nothing was lost."""

    windows_failed: list[int] | None = None
    """Extraction windows nothing was ever returned for, by index (#572).

    Set by :func:`gather_validated_beats`, which is the only place that knows,
    and unset again by :func:`_prose_fallback` if the beats path then declines —
    so it is a list exactly when the summary was written from beats, including
    the empty list when every window was read. The same convention
    :attr:`hallucination_drops` uses: ``None`` is "not measured", ``[]`` is
    "measured, nothing lost".

    Indices rather than time ranges, because a window's index is the thing the
    logs and the pass loop talk about. The range the GM is told about is
    resolved from the window itself where the summary is written, which is the
    only place that still has the windows.
    """

    name_snaps: dict[str, int] | None = None
    """Character names this run's transcript had to be corrected to, and how
    often, as ``{canonical name: count}`` (#579).

    Seeded by ``process_audio``, the only caller that runs the snap — every
    other caller of :func:`summarise` is handed a transcript that was corrected
    on the run that produced it, and leaves this ``None``. ``None`` is therefore
    "not measured on this run", where ``{}`` is the stronger claim that the step
    ran and found nothing to fix, the same convention
    :attr:`hallucination_drops` uses.

    Names here, unlike everywhere else in this record. They are the campaign's
    own content and the record is where campaign content already lives (the
    speaker legend is right beside it); what must not carry them is the *log
    line*, which says how many and how many names and nothing else.
    """

    vocabulary_style: str | None = None
    """Which mechanism the campaign's proper nouns were sent to the ASR in
    (#577) — ``initial_prompt``, ``hotwords``, or ``none``.

    Seeded by ``process_audio``, the only caller that transcribes; every other
    caller of :func:`summarise` reads a transcript somebody else produced and
    leaves this ``None``, which is "not recorded" rather than "no bias".

    A plain string, not the :class:`~app.providers.asr.VocabularyStyle` enum,
    because it is on its way to a text column and a JSON response: a build that
    grows a fourth style must not make an older reader of a stored value fail.

    What it does **not** carry is how many terms went with it. A run whose
    campaign wiki was empty records the style it would have used, and reads the
    same as one that sent a hundred names. The count is in the worker log; this
    column answers "which mechanism", which is the axis the switch moves.
    """

    windows_read: int | None = None
    """How many windows the transcript was read in (#1187): 1 when it went in
    whole, more when it was chunked. ``None`` is "not measured"."""

    prompt_truncated: bool | None = None
    """Truncation of the prompt's start was detected on this run (#1187): a
    provider reported consuming far fewer prompt tokens than were sent.
    ``None`` is "not measured"; False is "checked, not detected"."""

    truncated: bool = False
    """The model ran out of output budget somewhere in this run (#338).

    Prose cut off at ``max_tokens`` is returned rather than raised — half a
    summary a GM can read and correct beats no summary at all — and that stays
    defensible only while the GM can *tell*. Until this, the sole trace was a
    worker log line, so a summary that stopped mid-sentence was indistinguishable
    from one that ended there.

    Set by any prose call in the run: the single-shot summary, a window note, the
    reduce step, or the compose step. It is deliberately not per-call, because
    what a GM needs to know is "is what I am reading cut short", and any one of
    those being clipped makes the answer yes.
    """

    hook_dropped: bool = False
    """The summary ended on a bare "What's next?" heading, removed by
    :func:`drop_empty_hook` (#595).

    Set on either path — the composed summary before its missing-window note,
    or the prose fallback — and never for a hook with something after it. True
    means the reworded prompt did not hold for this run's model; the summary
    itself is complete.
    """

    beats_collapsed: int | None = None
    """How many beats dedupe removed across this run's passes (#588).

    Both rules together — one event cited twice, and the same words at the same
    second — so ``len(validations) + beats_collapsed`` is every beat any pass
    validated. The per-rule split is logged by :func:`gather_validated_beats`,
    which sets this. ``None`` is "not measured", for a run that never extracted
    beats; ``0`` is the stronger claim that dedupe ran and removed nothing, the
    :attr:`hallucination_drops` convention. Deliberately *not* unset by
    :func:`_prose_fallback`, unlike ``windows_failed``: the beats of a run that
    fell back are still stored, and this describes them, not the prose.
    """


def declare_capability_gaps(
    record: "SummarisationRecord | None", target: LLMConfig
) -> None:
    """Stamp *record* with what *target*'s provider cannot do, before it runs.

    Two things happen here, both from the *declaration* rather than from any
    output:

    * ``schema_degraded`` is set when the resolved provider does not enforce a
      schema. #351 built that declaration and nothing read it, so the only way a
      run got flagged was for the tolerant parser to trip over visibly broken
      JSON — which is a symptom of the same cause and misses every run where the
      unenforced output was plausible and wrong.
    * ``capability_gaps`` gains any LLM-side gap not already recorded.
      ``process_audio`` seeds the record with both sides first, so in production
      this adds nothing; for every other caller of :func:`summarise` it is the
      only thing that records anything at all.

    Never raises. A stored provider name this build does not know
    (``UnknownProvider``) is a real misconfiguration, but failing a summary over
    a provenance stamp would be exactly the inversion
    ``_persist_summarisation_run`` already guards against.
    """
    if record is None:
        return
    try:
        from app.services.capability_service import (
            derive_capability_gaps,
            gaps_as_dicts,
        )

        capabilities = llm_provider_for(target).capabilities
        if not capabilities.enforces_schema:
            record.schema_degraded = True

        known = {gap.get("code") for gap in (record.capability_gaps or [])}
        fresh = [
            gap
            for gap in gaps_as_dicts(
                derive_capability_gaps(llm=capabilities, llm_config=target)
            )
            if gap["code"] not in known
        ]
        if fresh or record.capability_gaps is None:
            record.capability_gaps = list(record.capability_gaps or []) + fresh
    except Exception as exc:  # noqa: BLE001 — provenance must not cost a summary
        log.warning("Could not resolve capability gaps for this run: %s", exc)


def summary_header(
    campaign_name: str,
    game_system: str | None,
    canonical_names: list[dict] | None,
    speaker_legend: str,
    pronoun_notes: str = "",
) -> str:
    """The context every summarisation prompt opens with.

    One function because two callers must produce the same bytes: ``summarise``
    for a session being summarised from its transcript, and a recompose (#424)
    writing the same session's summary again from corrected beats. A header that
    differed between them would make "the GM's corrections changed the summary"
    and "the prompt changed" indistinguishable.

    *pronoun_notes* is ``pronoun_context.notes``: the pronouns of the players,
    their characters and the wiki's people the transcript names, each kind
    labelled, with the instruction not to guess anyone else's (#999). After
    the legend, because the legend says who the labels are and this says what
    to call them. Empty when nobody has given any.
    """
    context = campaign_name + (f" ({game_system})" if game_system else "")
    return (
        f"Campaign: {context}\n\n"
        f"{_format_canonical_names_context(canonical_names)}"
        f"{speaker_legend}"
        f"{pronoun_notes}"
    )


async def summarise(
    transcript: str,
    campaign_name: str,
    game_system: str | None,
    target: LLMConfig,
    canonical_names: list[dict] | None = None,
    speaker_legend: str = "",
    identities: list | None = None,
    record: "SummarisationRecord | None" = None,
    use_beats: bool = True,
    pronoun_notes: str = "",
    play: "play_evidence.PlayEvidence | None" = None,
) -> str:
    """Return a summary string for *transcript*.

    *play* is the session's public Foundry record (#1382): see
    :func:`_summarise_from_beats`. Only the beats path uses it.

    *target* names the endpoint, model, window and provider to summarise with —
    one object, passed on unchanged to every call this makes (#484).

    *speaker_legend* comes from ``speaker_service.format_legend`` and describes
    who each transcript label is. It replaces the old ``character_map`` /
    ``gm_names`` pair, which asked the model to rename players to characters
    itself and to guess which GM lines were NPCs speaking (#329). Labels in the
    transcript are now already correct, so the legend is descriptive rather than
    instructive.

    *pronoun_notes* comes from ``pronoun_context.notes`` and rides in the
    header beside the legend, so every prompt this makes — each window's event
    extraction, the compose, the prose fallback — is told the same pronouns
    (#999).

    Raises RuntimeError on failure.
    """
    if not transcript.strip():
        # The pipeline guards this upstream, but reaching a provider with an
        # empty transcript would spend a call to be told nothing came back.
        raise RuntimeError("Cannot summarise an empty transcript.")

    # Before anything is generated, not after something goes wrong (#358).
    declare_capability_gaps(record, target)

    # Everything downstream of here — window splitting, beat extraction, beat
    # validation, prose chunking — works from the compacted form (#341). It must
    # be the *same* text throughout: the validator resolves cited timestamps
    # against this transcript, so indexing a different rendering than the model
    # was shown would fail every citation. The stored transcript is untouched;
    # this is a view built for the prompt.
    original_chars = len(transcript)
    # Kept, not just shadowed: one check downstream is about how a line was said
    # rather than what it says, and compaction is exactly what destroys that
    # (#584). Nothing else may use it — a prompt built from this text would cite
    # stamps the validator cannot resolve.
    raw_transcript = transcript
    transcript = compact_transcript(transcript)
    if original_chars:
        log.info(
            "Transcript compacted for prompting: %d → %d chars (%.0f%% smaller)",
            original_chars,
            len(transcript),
            100 * (1 - len(transcript) / original_chars),
        )

    context = campaign_name + (f" ({game_system})" if game_system else "")

    # Everything that precedes the transcript. Repeated on every window in the
    # chunked path, so each excerpt is read with the same campaign context and
    # the same speaker legend as the whole.
    header = summary_header(
        campaign_name, game_system, canonical_names, speaker_legend, pronoun_notes
    )

    prompt = (
        f"{header}" f"Transcript:\n{transcript}\n\n" f"Write the session summary now."
    )

    estimated = estimate_tokens(prompt)
    log.info(
        "Summarising %d chars (~%d tokens) for %r against a %s-token window",
        len(transcript),
        estimated,
        context,
        target.context_tokens or "unknown",
    )

    summary = None
    window = target.context_tokens

    if not use_beats:
        # The pre-v4.0.0 path, kept behind an admin setting for one release
        # (#334). Distinct from the automatic fallback below, which handles a
        # provider that cannot hold a JSON shape: this is an operator choosing
        # last release's behaviour deliberately. Logged every time, because a
        # session summarised this way has no verified beats behind it and the
        # reason should not have to be guessed at later.
        log.warning(
            "Summarisation mode is 'prose' — chronology and attribution are not "
            "being checked against the transcript for this session (#334)."
        )

    if identities and use_beats:
        # Preferred path: structured beats, validated in code, then composed
        # (#332, #333, #334). Requires resolved speaker identities, because the
        # validator checks a claimed actor against the speakers of the lines the
        # model cited — without them there is nothing to check against.
        summary = await _summarise_from_beats(
            transcript,
            header=header,
            identities=identities,
            target=target,
            record=record,
            raw_transcript=raw_transcript,
            play=play,
        )
        if summary is not None and record is not None:
            record.used_beats = True

    if summary is None:
        # Fallback: prose. Worse — chronology and attribution go back to being
        # trusted rather than checked — but a provider that cannot hold a JSON
        # shape should still get a summary. The beats path logs why it declined.
        if record is not None:
            record.windows_read = 1
        if window and not fits_in_context(prompt, window):
            summary = await _summarise_chunked(
                transcript,
                header=header,
                target=target,
                record=record,
            )
        else:
            summary = await _dispatch_prose(
                prompt,
                target=target,
                system_prompt=_SUMMARISE_SYSTEM_PROMPT,
                record=record,
            )
        # The beats path guards its own output, before its missing-window note;
        # this is the same guard for the prose paths (#595).
        summary = _guard_empty_hook(summary, record)

    if not summary:
        raise RuntimeError(
            "LLM returned an empty summary — check the model and endpoint configuration."
        )
    log.info("Summary complete: %d chars", len(summary))
    return summary


# ── Highlights / quote board extraction (#116) ────────────────────────────────

_HIGHLIGHTS_SYSTEM_PROMPT = (
    "You extract memorable quotes and key moments from a tabletop RPG session "
    "transcript. The transcript is a list of lines in the exact format "
    "'[HH:MM:SS] Speaker: text'. A line showing two timestamps spans that range "
    "and overlapped another speaker — treat the two as simultaneous, not "
    "sequential. Respond with JSON ONLY (no prose, no markdown "
    "fences), matching this schema:\n"
    '{"quotes": [{"speaker": "<name>", "quote": "<verbatim line text>", '
    '"timestamp_ref": "[HH:MM:SS]"}], "moments": ["<one-line description>"]}\n'
    "Rules:\n"
    "- Each quote MUST be lifted VERBATIM from a single transcript line: copy the "
    "spoken text exactly, character for character, with no paraphrasing, "
    "rewording, or added punctuation. If you cannot copy it exactly, omit it.\n"
    "- 'speaker' is the attributed name shown before the colon on that line.\n"
    "- 'timestamp_ref' is that line's leading [HH:MM:SS] stamp — for a line "
    "showing a range, use only the first (start) stamp.\n"
    "- Pick the funniest, most dramatic, or most memorable lines.\n"
    "- Return at most the requested number of quotes and 2-3 short 'moments'.\n"
    "- 'moments' are your own brief descriptions of key events (these need not be "
    "verbatim).\n"
    "- If nothing is memorable, return empty lists."
)


# The shape _HIGHLIGHTS_SYSTEM_PROMPT describes, in the form providers enforce.
# Every property required and additionalProperties false throughout: Anthropic
# mandates the latter, OpenAI's strict mode mandates both.
_HIGHLIGHTS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["quotes", "moments"],
    "properties": {
        "quotes": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["speaker", "quote", "timestamp_ref"],
                "properties": {
                    "speaker": {"type": "string"},
                    "quote": {"type": "string"},
                    "timestamp_ref": {"type": "string"},
                },
            },
        },
        "moments": {"type": "array", "items": {"type": "string"}},
    },
}


def _normalize_for_match(s: str) -> str:
    """Lowercase and collapse all runs of whitespace to a single space.

    Used to compare an LLM-returned quote against the transcript so trivial
    whitespace/case differences don't cause a real quote to be dropped, while a
    hallucinated line still fails the substring check.
    """
    return " ".join(s.split()).lower()


class _UnreadableHighlights(ValueError):
    """The model answered a window with something that is not JSON."""


def _parse_highlights_json(raw: str) -> dict:
    """Parse the model's highlights response defensively.

    Delegates to the shared tolerant parser (``llm_service.repair_json_object``),
    which handles markdown fences, surrounding prose, and structural damage such
    as a truncated tail or an extra closing brace. Raises
    ``_UnreadableHighlights`` when nothing can be read, so that window counts as
    failed instead of as one with nothing memorable in it (#1628).

    A truncated response is *accepted* here (repaired), because a partial list of
    quotes is still useful and every quote is independently substring-validated
    against the transcript downstream. That is why this caller does not use
    ``strict=True``.

    Both outcomes are logged at WARNING (#279): before this, a parse failure was
    indistinguishable from "the model found nothing memorable", which is how an
    endpoint that silently ignores its JSON grammar went unnoticed for a full
    release cycle. The response itself is never logged — only its size.
    """
    parsed, repaired = repair_json_object(raw) if raw else (None, False)
    if parsed is None:
        log.warning(
            "extract_highlights: response was not parseable as JSON (%d chars) — "
            "this is a parse failure, NOT an empty result",
            len(raw or ""),
        )
        raise _UnreadableHighlights("the response was not JSON")
    if repaired:
        log.warning(
            "extract_highlights: response was structurally invalid (%d chars) and "
            "was recovered by repair; some highlights may have been truncated away",
            len(raw),
        )
    return parsed


# How many "moments" one session's quote board may carry (#575).
#
# The model is asked for two or three per call, which was two or three per
# session while there was one call. Windowing makes it two or three per window,
# so a long session would arrive with fifteen of them — the highlights stop
# being highlights. Capped for the session rather than per call, and generously
# enough that nothing changes for a transcript that still fits in one window.
def _moments_cap(max_quotes: int) -> int:
    return max(3, max_quotes)


def _highlights_prompt(header: str, window, total: int) -> str:
    """The user prompt for one excerpt of a transcript."""
    if total == 1:
        return (
            f"{header}Transcript:\n{window.text}\n\n"
            "Extract the quotes and moments now as JSON."
        )
    return (
        f"{header}Transcript excerpt {window.index + 1} of {total} "
        f"({window.range_label}):\n{window.text}\n\n"
        "Extract the quotes and moments now as JSON."
    )


def _interleave(per_window: list[list], limit: int) -> list:
    """Take from each window in turn, up to *limit* items.

    Round-robin rather than in order, because taking the first *limit* items
    means taking them all from the opening of the session — the same failure
    head-truncation has, arriving by a different route (#340). A quote board
    that is five lines from the first twenty minutes of a four-hour session is
    not a quote board.
    """
    taken: list = []
    for rank in range(max((len(items) for items in per_window), default=0)):
        for items in per_window:
            if len(taken) >= limit:
                return taken
            if rank < len(items):
                taken.append(items[rank])
    return taken


@dataclass(frozen=True)
class HighlightsExtraction:
    """What :func:`extract_highlights` produced, and how much of it is missing.

    ``highlights`` alone was the whole return value before #614, and that was
    the bug: a caller receiving a nonempty list had no way to tell "this is
    the session's quote board" from "this is the quote board minus the window
    that got rejected" — and ``tasks.reminder_tasks.process_audio`` persisted
    both cases identically, by delete-then-reinsert. On the session that
    motivated the fix, window 1 of 2 was rejected as too large for the
    endpoint's context window, the retry (see ``ContextWindowExceededError``
    in ``llm_service``) also failed, and the board that got written held only
    the last twenty minutes of the session — after the delete had already
    destroyed the good one from an earlier run.

    ``failed_windows`` counts windows whose LLM call never returned something
    usable, even after the one #614 retry — never windows that answered "no
    memorable lines here", which is a legitimate and silent outcome recorded
    nowhere, same as it always was. A caller that persists ``highlights`` by
    replacing what is already stored must treat any nonzero count as "this is
    not the whole board" and skip the replace — see ``process_audio``.
    """

    highlights: list[dict]
    failed_windows: int = 0


def _highlights_from_response(
    data: dict, *, max_quotes: int, normalized_transcript: str
) -> tuple[list[dict], list[dict]]:
    """Turn one parsed highlights response into ``(quotes, moments)``.

    Split out of ``extract_highlights`` so the #614 retry path — which calls
    this once per re-split sub-excerpt — validates a retried response exactly
    as the first attempt would have, rather than by a second, drifting copy of
    the same filtering.
    """
    quotes: list[dict] = []
    raw_quotes = data.get("quotes")
    if isinstance(raw_quotes, list):
        for item in raw_quotes:
            if len(quotes) >= max_quotes:
                break
            if not isinstance(item, dict):
                continue
            quote_text = item.get("quote")
            if not isinstance(quote_text, str) or not quote_text.strip():
                continue
            # Hallucination filter: the quote must appear verbatim (modulo
            # whitespace/case) in the transcript. Checked against the whole
            # transcript rather than the excerpt, because the excerpts
            # overlap and a quote from the seam is still a real quote.
            if _normalize_for_match(quote_text) not in normalized_transcript:
                continue
            speaker = item.get("speaker")
            timestamp_ref = item.get("timestamp_ref")
            quotes.append(
                {
                    "kind": "quote",
                    "speaker": speaker
                    if isinstance(speaker, str) and speaker
                    else None,
                    "text": quote_text.strip(),
                    "timestamp_ref": (
                        timestamp_ref
                        if isinstance(timestamp_ref, str) and timestamp_ref
                        else None
                    ),
                }
            )

    moments: list[dict] = []
    raw_moments = data.get("moments")
    if isinstance(raw_moments, list):
        for moment in raw_moments:
            if isinstance(moment, str) and moment.strip():
                moments.append(
                    {
                        "kind": "moment",
                        "speaker": None,
                        "text": moment.strip(),
                        "timestamp_ref": None,
                    }
                )
    return quotes, moments


async def extract_highlights(
    transcript: str,
    campaign_name: str,
    game_system: str | None,
    target: LLMConfig,
    *,
    max_quotes: int = 5,
    pronoun_notes: str = "",
    bookmarks_s: list[float] | None = None,
) -> HighlightsExtraction:
    """Extract validated quotes + key moments from a diarized *transcript*.

    Returns a :class:`HighlightsExtraction` — see its docstring for why a bare
    list stopped being enough (#614). ``.highlights`` is a list of dicts::

        {"kind": "quote"|"moment", "speaker": str|None,
         "text": str, "timestamp_ref": str|None}

    Quotes are validated against the transcript: a quote is dropped unless its
    text (whitespace-normalised, lowercased) is a substring of the transcript
    (whitespace-normalised, lowercased) — this filters LLM hallucinations.
    Moments are free-form and are not substring-checked.

    **Windowed, like every other call in this module that reads a whole
    transcript** (#575). This one sent the compacted transcript in a single
    prompt whatever its size, so a real session produced

        llamacpp prompt is ~31348 tokens against a 22937-token budget
        (32768-token window at 70%) — it will be sent anyway

    and a backend that front-truncates then answered from whatever fitted, with
    the system prompt and the front of the session dropped and no error
    anywhere. "Send it anyway" is a reasonable default for a *warning* — the
    token count is an estimate and refusing to summarise beats summarising a
    tenth of a session — but it is not a reasonable design for the one caller
    that knows how to split its own input. So the transcript is split into
    windows that fit, each window is asked separately, and the results are
    merged with the session-wide cap applied here rather than trusted to the
    model.

    **A window the endpoint itself rejects as too large gets one retry**
    (#613, #614). ``estimate_tokens`` under-counts a merged transcript — every
    line carries a ``[HH:MM:SS] Speaker: `` stamp plus short disfluent
    fragments its char/token ratio was never tuned against — so a window sized
    to fit the estimate can still overrun what the endpoint actually counts.
    On a :class:`ContextWindowExceededError`, the ratio the endpoint just
    demonstrated is recorded (``llm_service.record_context_ratio``) and this
    window's own text is re-split at the corrected budget and asked again,
    once. A window that fails twice running is not retried a third time — see
    ``llm_service.ContextWindowExceededError`` and #572 for the same "one
    retry, not a policy" reasoning applied to a different failure.

    Sequential, not concurrent, for the same reason ``_summarise_chunked`` is: a
    local llama.cpp server has a small fixed slot count and firing every window
    at once queues behind it anyway.

    Never raises: a window whose call fails (initial call, and retry if one was
    attempted) is logged, counted in ``failed_windows``, and skipped — this
    returns whatever was validated (possibly ``[]``) even when every window
    failed. The transcript itself is never logged.

    *pronoun_notes* (``pronoun_context.notes``, #999) is for the key moments,
    which are sentences about people; a quote is copied, not written. It sits
    in the header, so it is counted in the budget each window is sized by.
    """
    if max_quotes < 0:
        max_quotes = 0
    context = campaign_name + (f" ({game_system})" if game_system else "")
    header = (
        f"Campaign: {context}\nReturn at most {max_quotes} quotes.\n\n"
        f"{pronoun_notes}"
    )

    # The window this call is actually budgeted against, resolved the same way
    # every other path here resolves it (#336, #337): an explicit setting wins,
    # and a config that declares nothing gets the conservative default rather
    # than no budgeting at all.
    context_tokens = resolve_window(target.context_tokens)
    # Overhead outside the excerpt itself — header, system prompt, and room for
    # the response — subtracted from whichever prompt budget is in effect.
    # Kept as one number so the #614 retry below asks for exactly the same
    # shape of budget the first attempt did, just against a corrected total.
    overhead = (
        estimate_tokens(header) + estimate_tokens(_HIGHLIGHTS_SYSTEM_PROMPT) + 512
    )
    budget = max(1, prompt_budget_tokens(context_tokens) - overhead)
    windows = split_transcript_windows(transcript, budget)
    if not windows:
        return HighlightsExtraction(highlights=[])
    if len(windows) > 1:
        log.info(
            "Extracting highlights from %d window(s) of a %d-token context",
            len(windows),
            context_tokens,
        )

    normalized_transcript = _normalize_for_match(transcript)
    quotes_by_window: list[list[dict]] = []
    moments_by_window: list[list[dict]] = []
    failed_windows = 0

    async def _call(prompt: str) -> tuple[list[dict], list[dict]] | None:
        """One LLM call for one excerpt. ``None`` when the model found nothing;
        an answer that can't be read raises, and so counts as a failed window
        (#1628). ``ContextWindowExceededError`` propagates so the caller can
        retry."""
        raw = await generate_structured_text(
            prompt,
            target,
            system_prompt=_HIGHLIGHTS_SYSTEM_PROMPT,
            json_mode=True,
            json_schema=_HIGHLIGHTS_SCHEMA,
        )
        data = _parse_highlights_json(raw)
        if not data:
            return None
        return _highlights_from_response(
            data,
            # A wider intake when there are bookmarks, so a bookmarked quote the
            # model listed late is not cut before it can lead; the session's cap
            # is applied below (D353).
            max_quotes=max_quotes * 4 if bookmarks_s else max_quotes,
            normalized_transcript=normalized_transcript,
        )

    for window in windows:
        prompt = _highlights_prompt(header, window, len(windows))
        if not fits_in_context(prompt + _HIGHLIGHTS_SYSTEM_PROMPT, context_tokens):
            # The explicit decision this call used to leave to a log line
            # (#575). A window can still overrun its budget when a single line
            # is longer than the whole allowance, and there is no smaller
            # boundary to split on — so the excerpt is sampled across its whole
            # span rather than sent to be front-truncated by the server, which
            # would drop the system prompt first and answer from the tail.
            log.warning(
                "Highlights excerpt %d/%d exceeds the prompt budget even as one "
                "window — sampling it to fit rather than sending it anyway",
                window.index + 1,
                len(windows),
            )
            sampled = replace(window, text=sample_evenly(window.text, budget * 3))
            prompt = _highlights_prompt(header, sampled, len(windows))

        try:
            outcome = await _call(prompt)
        except ContextWindowExceededError as exc:
            log.warning(
                "extract_highlights: window %d/%d rejected as too large for "
                "the endpoint's context window (estimated %d tokens; the "
                "endpoint counted %d against a %d-token window) — recording "
                "the ratio and retrying once with a smaller split",
                window.index + 1,
                len(windows),
                exc.estimated_tokens,
                exc.n_prompt_tokens,
                exc.n_ctx,
            )
            record_context_ratio(
                target.endpoint_url,
                n_prompt_tokens=exc.n_prompt_tokens,
                estimated_tokens=exc.estimated_tokens,
            )
            corrected_budget = max(
                1,
                effective_prompt_budget_tokens(context_tokens, target.endpoint_url)
                - overhead,
            )
            sub_windows = split_transcript_windows(window.text, corrected_budget)
            all_sub_ok = bool(sub_windows)
            for sub in sub_windows:
                # Labelled as the original window's position, not the
                # sub-split's own — otherwise the model is told "excerpt 2 of
                # 3" using the resplit's numbering while every other prompt in
                # this call uses the outer windows', which is not a label
                # anything downstream reads but would be a confusing thing to
                # show a model mid-session.
                sub = replace(sub, index=window.index, total=window.total)
                sub_prompt = _highlights_prompt(header, sub, len(windows))
                try:
                    sub_outcome = await _call(sub_prompt)
                except Exception as retry_exc:
                    # One retry, not a loop (#572's reasoning, applied here):
                    # a sub-excerpt that fails after the re-split is given up
                    # on rather than split again.
                    log.warning(
                        "extract_highlights: retry for window %d/%d still "
                        "failed (%s) — giving up on this window",
                        window.index + 1,
                        len(windows),
                        type(retry_exc).__name__,
                    )
                    all_sub_ok = False
                    continue
                if sub_outcome is not None:
                    quotes_by_window.append(sub_outcome[0])
                    moments_by_window.append(sub_outcome[1])
            if not all_sub_ok:
                # However much of the re-split came back, at least one piece
                # of this window's text is unaccounted for — the caller must
                # not trust this as a complete board (see HighlightsExtraction).
                failed_windows += 1
            continue
        except Exception as exc:
            # One window is not the session: the rest of the quote board is
            # still worth having. The type, never the message, which a provider
            # can echo the prompt into.
            log.warning(
                "extract_highlights: LLM call failed for window %d/%d: %s",
                window.index + 1,
                len(windows),
                type(exc).__name__,
            )
            failed_windows += 1
            continue

        if outcome is None:
            continue
        quotes_by_window.append(outcome[0])
        moments_by_window.append(outcome[1])

    # The caps are the session's, not each call's. Taken round-robin so a long
    # session's quotes come from all of it rather than from its first window.
    #
    # A quote within ten seconds of a bookmark goes first (D353): the table
    # said that moment mattered, so it is taken before the round-robin.
    if bookmarks_s:
        led = [
            q
            for quotes in quotes_by_window
            for q in quotes
            if play_evidence.is_bookmarked_quote(q, bookmarks_s)
        ][:max_quotes]
        others = [[q for q in quotes if q not in led] for quotes in quotes_by_window]
        results = led + _interleave(others, max_quotes - len(led))
    else:
        results = _interleave(quotes_by_window, max_quotes)
    results.extend(_interleave(moments_by_window, _moments_cap(max_quotes)))
    return HighlightsExtraction(highlights=results, failed_windows=failed_windows)


# ── Anchoring highlights to real utterances (#346) ────────────────────────────


@dataclass(frozen=True)
class HighlightAnchoring:
    """What anchoring had to change, as a model-quality signal."""

    total: int = 0
    """Quotes considered."""
    speaker_corrected: int = 0
    """Quotes the model attributed to the wrong person."""
    timestamp_corrected: int = 0
    """Quotes whose cited timestamp was not where the words actually are."""
    ambiguous: int = 0
    """Quotes matching more than one utterance; resolved, but worth knowing."""
    dropped: int = 0
    """Quotes not found in any single utterance — usually stitched from two."""

    @property
    def summary(self) -> str:
        return (
            f"{self.total} quote(s): {self.speaker_corrected} speaker "
            f"correction(s), {self.timestamp_corrected} timestamp correction(s), "
            f"{self.ambiguous} ambiguous, {self.dropped} dropped"
        )


def _word_anchor(segment: dict, needle: str) -> float | None:
    """Where in *segment* the phrase *needle* actually starts, in seconds (#352).

    ``None`` when the segment carries no words, when the phrase cannot be
    located in them, or when the word it starts on was **interpolated** — an
    invented position is not a better answer than the segment start, which was
    at least measured, and presenting one as if it were would be exactly the
    dishonesty the ``interpolated`` flag exists to prevent.

    Matched against the words joined back together rather than against
    ``segment["text"]``, so the character offset maps onto a word index without
    assuming the two agree about whitespace. A provider whose words do not
    reconstruct its own text simply does not match, and the caller falls back.
    """
    words = segment.get("words") or []
    if not needle or not words:
        return None

    texts = [_normalize_for_match(str(word.get("word") or "")) for word in words]
    if not all(texts):
        return None

    joined = " ".join(texts)
    offset = 0
    for index, text in enumerate(texts):
        # Only at a word boundary: a phrase starting mid-token is a coincidence
        # of substrings, not the utterance the quote came from.
        if joined.startswith(needle, offset):
            word = words[index]
            if word.get("interpolated"):
                return None
            try:
                return float(word["start"])
            except (KeyError, TypeError, ValueError):
                return None
        offset += len(text) + 1
    return None


def _same_track_runs(ordered: list[dict]) -> list[dict]:
    """Consecutive segments from one track, joined into synthetic utterances.

    The transcript the model reads is *compacted* (#341): consecutive lines from
    the same speaker are merged into one, their texts joined with a space. So a
    quote lifted from it can genuinely span two segments, and dropping it as a
    cross-speaker stitch would discard a real quote from one identifiable
    person.

    Only same-track and only consecutive, which is what makes this safe. Two
    segments with somebody else's line between them are not one utterance, and
    two segments from different tracks have no single speaker to credit — that
    case stays dropped, which is #346's rule and the reason it exists.

    Runs are capped at ``_COMPACT_MAX_RUN_SECONDS`` for the same reason
    ``compact_transcript`` caps them: past that the compacted transcript starts
    a new line too, so a longer join would match text the model never saw.
    """
    runs: list[dict] = []
    current: list[dict] = []

    def _flush() -> None:
        if len(current) < 2:
            return
        words: list[dict] = []
        for seg in current:
            words.extend(seg.get("words") or [])
        runs.append(
            {
                "start": current[0]["start"],
                "end": current[-1]["end"],
                "text": " ".join(str(seg.get("text") or "") for seg in current),
                "speaker": current[0].get("speaker"),
                "track_owner_id": current[0].get("track_owner_id"),
                "words": words,
            }
        )

    for seg in ordered:
        if (
            current
            and _overlap_owner(seg) == _overlap_owner(current[0])
            and seg["start"] - current[0]["start"] <= _COMPACT_MAX_RUN_SECONDS
        ):
            current.append(seg)
            continue
        _flush()
        current = [seg]
    _flush()
    return runs


def anchor_highlights(
    highlights: list[dict], segments: list[dict]
) -> tuple[list[dict], HighlightAnchoring]:
    """Re-attribute each quote to the utterance it was actually lifted from.

    ``extract_highlights`` proves a quote is *real* — its text appears verbatim
    in the transcript — but the ``speaker`` and ``timestamp_ref`` beside it stay
    LLM-asserted. So a quote could be genuine, verbatim, and captioned with the
    wrong player's name, then published to the whole group on the quote board.

    The quote text is the part already verified, so it is used as the key: find
    the segment whose text contains it and take the speaker and timestamp from
    *that*, discarding what the model claimed. Attribution comes from the track
    the audio came from, the same rule the rest of the pipeline follows (#342).

    ## The timestamp is the first word of the quote, when that was measured

    A segment is an utterance, not a sentence: "and then — hold on, I want to
    check something first — I cast fireball" is one segment, and captioning the
    fireball line with the segment's start sends a reader twenty seconds early.
    Since #352 the segments carry per-word timings, so the anchor is the start
    of the word the quote begins on.

    Only when that word was *measured*. An interpolated span is a guess at a
    position within a segment whose bounds were measured, so preferring it to
    the segment start would trade a real number for an invented one — see
    :func:`_word_anchor`. Everything without measured words therefore behaves
    exactly as it did before: the segment start, unchanged.

    A quote matching no single segment is looked for across consecutive
    segments **from one track**, because the transcript the model reads is
    compacted and a same-speaker run renders as one line (#341). One spanning
    two *speakers* is still dropped: there is no single person to credit, and
    publishing it under either name would be a misattribution by construction.

    *segments* is the merged segment list. When it is empty — a session recorded
    before rows existed, or any caller without them — the highlights are
    returned untouched rather than being dropped wholesale.

    Moments carry no attribution and pass through unchanged.
    """
    if not segments:
        return highlights, HighlightAnchoring()

    ordered = order_segments(segments)
    indexed = [
        (_normalize_for_match(str(seg.get("text") or "")), seg) for seg in ordered
    ]
    # Built once, and only consulted when a quote matches no single segment.
    runs = [
        (_normalize_for_match(str(run["text"])), run)
        for run in _same_track_runs(ordered)
    ]

    anchored: list[dict] = []
    total = speaker_fixed = stamp_fixed = ambiguous = dropped = 0

    for item in highlights:
        if item.get("kind") != "quote":
            anchored.append(item)
            continue

        total += 1
        needle = _normalize_for_match(str(item.get("text") or ""))
        matches = [seg for text, seg in indexed if needle and needle in text]

        if not matches:
            matches = [run for text, run in runs if needle and needle in text]
            if not matches:
                dropped += 1
                continue

        chosen = matches[0]
        if len(matches) > 1:
            ambiguous += 1
            # Several people said the same words. Nothing here is authoritative,
            # so prefer the one the model pointed at — it is at least evidence —
            # and fall back to the earliest, which `order_segments` makes stable.
            claimed = str(item.get("timestamp_ref") or "").strip().strip("[]")
            preferred = [
                seg for seg in matches if _format_timestamp(seg["start"]) == claimed
            ] or [seg for seg in matches if seg.get("speaker") == item.get("speaker")]
            if preferred:
                chosen = preferred[0]

        true_speaker = chosen.get("speaker") or None
        anchor = _word_anchor(chosen, needle)
        true_stamp = (
            f"[{_format_timestamp(chosen['start'] if anchor is None else anchor)}]"
        )
        if item.get("speaker") != true_speaker:
            speaker_fixed += 1
        if item.get("timestamp_ref") != true_stamp:
            stamp_fixed += 1

        anchored.append({**item, "speaker": true_speaker, "timestamp_ref": true_stamp})

    return anchored, HighlightAnchoring(
        total=total,
        speaker_corrected=speaker_fixed,
        timestamp_corrected=stamp_fixed,
        ambiguous=ambiguous,
        dropped=dropped,
    )


def _format_canonical_names_context(canonical_names: list[dict] | None) -> str:
    """Return canonical-name guidance for the summary prompt."""
    if not canonical_names:
        return ""

    lines = []
    for entry in canonical_names:
        if not isinstance(entry, dict):
            continue
        category = str(entry.get("category") or "other").strip() or "other"
        prompt = str(entry.get("prompt") or "").strip()
        selected_name = str(entry.get("selected_name") or "").strip()
        if not selected_name:
            continue
        line = f"- {category}: use '{selected_name}'"
        if prompt:
            line += f" for {prompt}"
        lines.append(line)

    if not lines:
        return ""

    return (
        "Canonical names already established for this session:\n"
        + "\n".join(lines)
        + "\n\n"
        + "Use these names exactly when the transcript refers to the same people, places, groups, or things.\n\n"
    )


async def extract_lore_from_chunk(
    chunk: str,
    target: LLMConfig,
    *,
    pronoun_notes: str = "",
) -> list[dict]:
    """Phase 1 — extract candidate lore entities from one transcript chunk.

    Returns a list of dicts with 'title', 'entry_type', 'description' keys.

    *pronoun_notes* (``pronoun_context.notes``, #999): a description is a
    sentence about somebody, and it becomes a wiki page.
    """
    raw = await generate_structured_text(
        f"{pronoun_notes}Session chunk:\n{chunk}",
        target,
        system_prompt=_LORE_EXTRACT_SYSTEM_PROMPT,
        max_tokens=None,
    )
    payload = extract_json_object(raw)
    items = payload.get("extracts")
    if not isinstance(items, list):
        return []
    result = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = _reply_text(item.get("title"))
        entry_type = _reply_text(item.get("entry_type")) or "concept"
        description = _reply_text(item.get("description"))
        if title:
            result.append(
                {"title": title, "entry_type": entry_type, "description": description}
            )
    return result[:_MAX_LORE_EXTRACTS_PER_CHUNK]


async def deduplicate_extracts(
    extracts: list[dict],
    target: LLMConfig,
) -> list[dict]:
    """Phase 3 — merge duplicate extracts across chunks.

    Returns a deduplicated list of dicts with 'title', 'entry_type', 'description'.
    Falls back to simple title-based dedup if the LLM call fails.
    """
    if not extracts:
        return []

    prompt = "Candidate extracts:\n" + json.dumps(extracts, ensure_ascii=False)
    try:
        raw = await generate_structured_text(
            prompt,
            target,
            system_prompt=_LORE_DEDUP_SYSTEM_PROMPT,
            max_tokens=None,
        )
        payload = extract_json_object(raw)
        items = payload.get("extracts")
        if isinstance(items, list):
            result = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                title = _reply_text(item.get("title"))
                entry_type = _reply_text(item.get("entry_type")) or "concept"
                description = _reply_text(item.get("description"))
                if title:
                    result.append(
                        {
                            "title": title,
                            "entry_type": entry_type,
                            "description": description,
                        }
                    )
            return result[:_MAX_LORE_DEDUPED_EXTRACTS]
    except Exception:
        pass
    # Fallback: simple case-insensitive title dedup.
    seen: set[str] = set()
    result = []
    for item in extracts:
        key = " ".join((item.get("title") or "").lower().split())
        if key and key not in seen:
            seen.add(key)
            result.append(item)
    return result[:_MAX_LORE_DEDUPED_EXTRACTS]


async def match_extracts_to_lore(
    candidates: list[dict],
    existing_entries: list[dict],
    target: LLMConfig,
    *,
    pronoun_notes: str = "",
) -> list[dict]:
    """Phase 4 — match candidates for one category against existing lore.

    *candidates*: list of {title, entry_type, description}
    *existing_entries*: list of {id, title, body} for existing approved
    entries, each with a ``pronouns`` key when its page gives some (#999)
    *pronoun_notes*: the campaign's characters' pronouns
    (``pronoun_context.notes``); the bodies written here are wiki text.

    Returns a list of proposal dicts with entry_type, title, body,
    proposed_for_entry_id (uuid str or None).
    """
    if not candidates:
        return []

    prompt = (
        pronoun_notes
        + "Candidates:\n"
        + json.dumps(candidates, ensure_ascii=False)
        + "\n\nExisting wiki entries:\n"
        + json.dumps(existing_entries, ensure_ascii=False)
    )
    raw = await generate_structured_text(
        prompt,
        target,
        system_prompt=_LORE_MATCH_SYSTEM_PROMPT,
        max_tokens=None,
    )
    payload = extract_json_object(raw)
    items = payload.get("proposals")
    if not isinstance(items, list):
        return []
    result = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = _reply_text(item.get("title"))
        body = _reply_text(item.get("body"))
        if not title or not body:
            continue
        result.append(
            {
                "entry_type": _reply_text(item.get("entry_type")) or "concept",
                "title": title,
                "body": body,
                "proposed_for_entry_id": item.get("proposed_for_entry_id"),
            }
        )
    return result[:_MAX_LORE_MATCH_PROPOSALS_PER_TYPE]


async def merge_lore_entry_body(
    existing_body: str,
    new_content: str,
    entry_title: str,
    target: LLMConfig,
    *,
    pronouns: str | None = None,
    fallback_append: bool = True,
) -> str:
    """Merge new session-extracted content into an existing wiki entry body.

    Calls the LLM to incorporate genuinely new information, skip duplicates,
    and produce a coherent result in the same voice as the existing entry.

    If the call fails or returns nothing, *fallback_append* decides: True
    returns a plain append (the direct proposal approval, #287, which logs
    it); False raises RuntimeError, for the draft a GM reviews, where an
    append presented as a merge is the bug of #1195.

    *pronouns* are the page's own, when it gives any (#999).
    """
    sections = [
        f"Entry title: {entry_title}",
        pronoun_context.of_page(entry_title, pronouns),
        f"Existing entry:\n{existing_body}",
        f"New addition from latest session:\n{new_content}",
    ]
    prompt = "\n\n".join(section for section in sections if section)
    try:
        merged = await generate_structured_text(
            prompt,
            target,
            system_prompt=_LORE_MERGE_SYSTEM_PROMPT,
            json_mode=False,
            # Uncapped, like every other wiki rewrite here (#1195). A cap of
            # 2048 let a thinking model spend all of it before answering, and
            # the empty answer became a silent append.
            max_tokens=None,
            whole=True,
        )
        merged = merged.strip()
        if merged:
            return merged
    except Exception:
        if not fallback_append:
            raise
        log.warning(
            "merge_lore_entry_body LLM call failed for %r; falling back to append",
            entry_title,
        )
    if not fallback_append:
        raise RuntimeError("The AI returned no merged text.")
    # Fallback: plain append.
    return existing_body + "\n\n" + new_content


async def rephrase_lore_entry_body(
    current_body: str,
    entry_title: str,
    target: LLMConfig,
    *,
    directives: str | None = None,
    feedback: str | None = None,
    pronouns: str | None = None,
) -> str:
    """Rephrase / clean up a wiki entry body without changing its meaning.

    `directives` is the GM's intent for the first pass ("tighten the prose").
    `feedback` is the GM's response to the previous draft on iteration turns.
    Raises RuntimeError if the LLM returns an empty result — unlike the merge
    function there is no sensible silent fallback for a rephrase pass.
    """
    sections = [
        f"Entry title: {entry_title}",
        pronoun_context.of_page(entry_title, pronouns),
        f"Current body:\n{current_body}",
    ]
    sections = [section for section in sections if section]
    if directives and directives.strip():
        sections.append(f"Directives:\n{directives.strip()}")
    if feedback and feedback.strip():
        sections.append(f"Reviewer feedback on previous draft:\n{feedback.strip()}")
    prompt = "\n\n".join(sections)

    rewritten = await generate_structured_text(
        prompt,
        target,
        system_prompt=_LORE_REPHRASE_SYSTEM_PROMPT,
        json_mode=False,
        # No cap: local reasoning models may consume the budget on
        # chain-of-thought before producing visible output, which surfaces as
        # finish_reason='length' with empty content.
        max_tokens=None,
        whole=True,
    )
    rewritten = rewritten.strip()
    if not rewritten:
        raise RuntimeError("LLM returned an empty rephrase result")
    return rewritten


async def expand_lore_entry_backstory(
    current_body: str,
    title: str,
    entry_type: str,
    game_system: str | None,
    directives: str | None,
    target: LLMConfig,
    *,
    pronouns: str | None = None,
) -> str:
    """Return a fuller backstory for an NPC/creature entry (append-only prose).

    The returned string is the FULL new body: the existing body reproduced
    unchanged, followed by a clearly-delineated new backstory section. Because
    the whole body is returned, the existing ``current_body``-replacement
    approval path works while the effect is append-only. Raises RuntimeError if
    the LLM returns an empty result.
    """
    context = f"{entry_type} entry" + (f" for {game_system}" if game_system else "")
    sections = [
        f"Entry title: {title}",
        f"Context: {context}",
        pronoun_context.of_page(title, pronouns),
        f"Current body:\n{current_body}",
    ]
    sections = [section for section in sections if section]
    if directives and directives.strip():
        sections.append(f"Directives:\n{directives.strip()}")
    prompt = "\n\n".join(sections)

    expanded = await generate_structured_text(
        prompt,
        target,
        system_prompt=_BACKSTORY_EXPAND_SYSTEM_PROMPT,
        json_mode=False,
        # No cap — reasoning models may burn budget before visible output.
        max_tokens=None,
        whole=True,
    )
    expanded = expanded.strip()
    if not expanded:
        raise RuntimeError("LLM returned an empty backstory result")
    return expanded


async def promote_lore_entry_body(
    existing_body: str,
    new_material: str,
    title: str,
    entry_type: str,
    system_context: str | None,
    target: LLMConfig,
    *,
    pronouns: str | None = None,
) -> str:
    """Turn a shelf card's scratch content into a clean wiki entry body (#247).

    ``existing_body`` is the target entry's current body (which for a freshly
    created stub is the card's derived text). ``new_material`` is the card's
    derived text captured this session when merging into an existing entry (empty
    when there is nothing new to merge — a pure clean-up pass). The result is the
    FULL new body: the existing content merged with the new material and
    re-structured, so the ordinary ``current_body``-replacement approval path
    works. Raises RuntimeError if the LLM returns an empty result (mirrors
    ``rephrase_lore_entry_body`` / ``expand_lore_entry_backstory`` — there is no
    sensible silent fallback for a promote pass).
    """
    context = f"{entry_type} entry" + (
        f" for {system_context}" if system_context else ""
    )
    sections = [
        f"Entry title: {title}",
        f"Context: {context}",
        pronoun_context.of_page(title, pronouns),
        f"Existing entry body:\n{existing_body or '(empty)'}",
    ]
    sections = [section for section in sections if section]
    if new_material and new_material.strip():
        sections.append(f"New material captured this session:\n{new_material.strip()}")
    prompt = "\n\n".join(sections)

    promoted = await generate_structured_text(
        prompt,
        target,
        system_prompt=_LORE_PROMOTE_SYSTEM_PROMPT,
        json_mode=False,
        # No cap — reasoning models may burn budget before visible output.
        max_tokens=None,
        whole=True,
    )
    promoted = promoted.strip()
    if not promoted:
        raise RuntimeError("LLM returned an empty promote result")
    return promoted


async def generate_lore_entry_statblock(
    current_body: str,
    title: str,
    entry_type: str,
    game_system: str | None,
    directives: str | None,
    target: LLMConfig,
) -> dict:
    """Return a stat block for an NPC/creature as markdown + structured rows.

    Returns ``{"markdown": str, "sidebar_fields": [{"label", "value"}, ...]}``.
    The prompt consumes the current backstory + game system + directives so the
    stats are coherent with the character. Raises RuntimeError on an
    unparseable or empty result so the draft rail flips the draft to 'failed'.
    """
    context_lines = [
        f"Entry title: {title}",
        f"Type: {entry_type}",
        f"Game system: {game_system or 'unspecified'}",
    ]
    if directives and directives.strip():
        context_lines.append(
            f"GM directives (level / role / CR etc.):\n{directives.strip()}"
        )
    context_lines.append(f"Current backstory / body:\n{current_body or '(empty)'}")
    prompt = "\n\n".join(context_lines) + "\n\nProduce the stat block now as JSON."

    raw = await generate_structured_text(
        prompt,
        target,
        system_prompt=_STATBLOCK_SYSTEM_PROMPT,
        json_mode=True,
        max_tokens=None,
    )

    # Defensive parse — extract_json_object raises ValueError on unparseable
    # output; both that and the checks below propagate so the draft rail records
    # a failure via its try/except.
    data = extract_json_object(raw)

    markdown = data.get("markdown")
    if not isinstance(markdown, str) or not markdown.strip():
        raise RuntimeError("LLM did not return a stat block (missing markdown)")

    rows: list[dict] = []
    raw_rows = data.get("sidebar_fields")
    if isinstance(raw_rows, list):
        for item in raw_rows:
            if not isinstance(item, dict):
                continue
            label = item.get("label")
            if not isinstance(label, str) or not label.strip():
                continue
            value = item.get("value")
            rows.append(
                {
                    "label": label.strip(),
                    "value": "" if value is None else str(value).strip(),
                }
            )

    return {"markdown": markdown.strip(), "sidebar_fields": rows}


async def generate_lore_entry_statblock_targeted(
    current_body: str,
    title: str,
    entry_type: str,
    fields,
    system_context: str | None,
    directives: str | None,
    target: LLMConfig,
) -> dict:
    """Sheet-targeted stat-block generation (#142; lane 11 PR 7, IS-432).

    *fields* is the campaign's creature definition's draft fields
    (``sheet_drafts.DraftTarget``): ask the LLM for a JSON ``values`` object
    keyed by their paths, check it by the sheet's own rules, and retry ONCE
    with the problems appended as guidance. On persistent failure —
    validation still fails after the retry, an unparseable response, or a
    transport error — fall back to #130's free-form
    :func:`generate_lore_entry_statblock` unchanged.

    Returns one of:

    * targeted success: ``{"values": {...}}`` — the caller stages them for
      the page's sheet; approving the draft writes the sheet. Nothing is
      appended to the page's text: the block lives on the sheet.
    * fallback (free-form, #130): ``{"markdown": str, "sidebar_fields": [...]}``
      with NO ``values`` key.
    """
    if fields is None:
        # Caller should have confirmed a target; be defensive and fall back.
        return await generate_lore_entry_statblock(
            current_body,
            title,
            entry_type,
            system_context,
            directives,
            target,
        )

    base_lines = [
        f"Entry title: {title}",
        f"Type: {entry_type}",
        f"Game system context: {system_context or 'unspecified'}",
    ]
    if directives and directives.strip():
        base_lines.append(
            f"GM directives (level / role / CR etc.):\n{directives.strip()}"
        )
    base_lines.append(f"Current backstory / body:\n{current_body or '(empty)'}")
    base_lines.append(
        "Stat fields to fill (use these keys exactly):\n" + fields.describe()
    )
    base_prompt = "\n\n".join(base_lines)

    values: dict | None = None
    guidance = ""
    for _attempt in range(2):
        prompt = base_prompt
        if guidance:
            prompt += (
                "\n\nYour previous response was rejected: "
                + guidance
                + "\nReturn corrected JSON that fixes this."
            )
        prompt += "\n\nProduce the values object now as JSON."
        try:
            raw = await generate_structured_text(
                prompt,
                target,
                system_prompt=_STATBLOCK_SCHEMA_SYSTEM_PROMPT,
                json_mode=True,
                max_tokens=None,
            )
            data = extract_json_object(raw)
            candidate = data.get("values")
            if not isinstance(candidate, dict) or not candidate:
                raise ValueError("Response must contain a non-empty 'values' object")
            # Raises ValueError on any type/constraint/unknown-field violation.
            candidate = fields.validate(candidate)
            if not candidate:
                raise ValueError("Response must contain a non-empty 'values' object")
        except ValueError as exc:
            # Bad shape / failed validation / unparseable JSON — retry once with
            # the error as guidance, then fall through to the free-form fallback.
            guidance = str(exc)
            values = None
            continue
        except Exception as exc:  # transport / provider error
            log.warning(
                "generate_lore_entry_statblock_targeted: LLM call failed (%s); "
                "falling back to free-form",
                type(exc).__name__,
            )
            values = None
            break
        else:
            values = candidate
            break

    if values is None:
        # Retry exhausted or a hard error — fall back to #130's free-form path.
        return await generate_lore_entry_statblock(
            current_body,
            title,
            entry_type,
            system_context,
            directives,
            target,
        )

    return {"values": values}


def _describe_existing_sidebar_fields(rows: list[dict] | None) -> str:
    """Render an entry's loose sidebar rows into ``label: value`` lines for a prompt."""
    lines: list[str] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        label = row.get("label")
        if not isinstance(label, str) or not label.strip():
            continue
        value = row.get("value")
        lines.append(f"- {label.strip()}: {'' if value is None else value}")
    return "\n".join(lines)


def _clean_stat_notes(raw_notes, values: dict) -> list[dict]:
    """Normalise the LLM's per-field provenance into ``{key, confidence, source}``.

    Review-only metadata: kept only for keys that are actually present in the
    validated *values* (so it can never reference an invented field), deduped by
    key, with confidence clamped to the allowed set (else None) and source coerced
    to a trimmed string (else None).
    """
    cleaned: list[dict] = []
    seen: set[str] = set()
    for note in raw_notes or []:
        if not isinstance(note, dict):
            continue
        key = note.get("key")
        if not isinstance(key, str) or key not in values or key in seen:
            continue
        confidence = note.get("confidence")
        if confidence not in _STAT_CONFIDENCE_LEVELS:
            confidence = None
        source = note.get("source")
        source = str(source).strip() if source not in (None, "") else None
        cleaned.append({"key": key, "confidence": confidence, "source": source})
        seen.add(key)
    return cleaned


async def convert_lore_entry_stats(
    current_body: str,
    sidebar_fields: list[dict] | None,
    title: str,
    entry_type: str,
    fields,
    system_context: str | None,
    directives: str | None,
    target: LLMConfig,
) -> dict:
    """MAP an entry's existing free-form data into sheet ``values`` (#145;
    lane 11 PR 7: the creature definition's draft fields, *fields* a
    ``sheet_drafts.DraftTarget``).

    Unlike :func:`generate_lore_entry_statblock_targeted`, this never invents a
    character and never falls back to free-form generation — it translates only
    what is already present in *current_body* + *sidebar_fields* into the target
    fields, checks them by the sheet's rules, and retries ONCE with the
    problems as guidance. On a persistent bad shape / validation failure
    it raises ``ValueError`` (the caller fails the draft); transport errors from
    the LLM propagate unchanged (also failing the draft).

    Returns ``{"values": {...}, "notes": [{"key", "confidence", "source"}, ...]}``
    where ``notes`` is review-only per-field provenance. Raises ``ValueError`` if
    there is no target or nothing in the source maps to any field.
    """
    if fields is None:
        raise ValueError(
            f"The linked game system has no stat block fields for '{entry_type}' "
            "entries"
        )

    base_lines = [
        f"Entry title: {title}",
        f"Type: {entry_type}",
        f"Game system context: {system_context or 'unspecified'}",
    ]
    if directives and directives.strip():
        base_lines.append(f"GM mapping hints:\n{directives.strip()}")
    base_lines.append(f"Existing free-form description:\n{current_body or '(empty)'}")
    base_lines.append(
        "Existing sidebar facts (label: value):\n"
        + (_describe_existing_sidebar_fields(sidebar_fields) or "(none)")
    )
    base_lines.append(
        "Target stat fields — fill these ONLY from the source above (use these keys "
        "exactly):\n" + fields.describe()
    )
    base_prompt = "\n\n".join(base_lines)

    values: dict | None = None
    notes: list[dict] = []
    guidance = ""
    for _attempt in range(2):
        prompt = base_prompt
        if guidance:
            prompt += (
                "\n\nYour previous response was rejected: "
                + guidance
                + "\nReturn corrected JSON that fixes this, still mapping ONLY from "
                "the source material."
            )
        prompt += "\n\nProduce the JSON object now."
        # Transport errors propagate — there is no free-form fallback for a
        # map-only conversion, so a failed call must fail the draft.
        raw = await generate_structured_text(
            prompt,
            target,
            system_prompt=_CONVERT_STATS_SYSTEM_PROMPT,
            json_mode=True,
            max_tokens=None,
        )
        try:
            data = extract_json_object(raw)
            candidate = data.get("values")
            if not isinstance(candidate, dict):
                raise ValueError("Response must contain a 'values' object")
            # Raises ValueError on any type/constraint/unknown-field violation.
            candidate = fields.validate(candidate)
        except ValueError as exc:
            guidance = str(exc)
            values = None
            continue
        values = candidate
        notes = _clean_stat_notes(data.get("notes"), candidate)
        break

    if values is None:
        raise ValueError(
            "Could not map this entry into valid "
            f"{entry_type} stats: {guidance or 'no valid JSON returned'}"
        )
    if not values:
        # A well-formed but empty mapping means the source had nothing to convert.
        # Do NOT retry (that would invite invention) — surface it as a failure.
        raise ValueError(
            "The source material did not contain any stats that map to this game "
            "system's schema."
        )
    return {"values": values, "notes": notes}


# ── Session title suggestions (#23) ───────────────────────────────────────────
#
# Context-agnostic: the caller assembles whatever "story so far" context is
# relevant (campaign-wide for #23; a single previous session for the future
# per-occurrence flow in #191) and passes it in as a plain string. This
# function only turns that context into candidate titles — it never gathers
# campaign/session data itself, so it is reusable by both callers.

_SESSION_TITLE_SYSTEM_PROMPT = (
    "You suggest thematic titles for the next session of an ongoing tabletop RPG "
    "campaign. Respond with JSON ONLY (no prose, no markdown fences), matching this "
    "schema:\n"
    '{"suggestions": [{"title": "<short evocative title>", '
    '"description": "<one-line description>"}]}\n'
    "Rules:\n"
    "- Titles must be short (2-6 words), evocative, and specifically on-theme for "
    "the campaign's current events, tone, and setting — not generic fantasy filler "
    "like 'A New Adventure' or 'The Journey Continues'.\n"
    "- Each title needs a one-line description explaining why it fits.\n"
    "- Return the requested number of distinct, non-repetitive options.\n"
    "- Do not include numbering or commentary outside the JSON."
)


async def generate_session_titles(
    context: str,
    target: LLMConfig,
    *,
    count: int = 3,
    pronoun_notes: str = "",
) -> list[dict]:
    """Generate candidate next-session titles with descriptions from *context*.

    ``context`` is a pre-built plain-text string describing whatever "story so
    far" is relevant to the caller (e.g. campaign summary + storyline + recent
    session summaries for #23; a single previous session's summary for the
    future per-occurrence flow in #191). This function does not gather or
    shape that context itself — callers own that.

    Returns a list of ``{"title": ..., "description": ...}`` dicts, deduped by
    title (case-insensitive) and capped at ``count``. Accepts both
    plain-string and ``{title, description}`` items from the model.

    *pronoun_notes* is ``pronoun_context.notes`` (#1378): who the context
    names and the pronouns they gave, so a description does not misgender.

    Defensive by design: returns ``[]`` on any LLM call failure, malformed
    JSON, or empty result — never raises. Both the #23 background task and
    #191's future endpoint want graceful degradation rather than a crash.
    Neither the context nor the generated titles are logged — only counts.
    """
    if count < 1:
        count = 1

    prompt = (
        f"Campaign context:\n{context}\n\n"
        + (pronoun_notes.strip() + "\n\n" if pronoun_notes.strip() else "")
        + f"Suggest {count} distinct next-session titles as JSON now."
    )

    try:
        raw = await generate_structured_text(
            prompt,
            target,
            system_prompt=_SESSION_TITLE_SYSTEM_PROMPT,
            json_mode=True,
        )
    except Exception as exc:
        log.warning("generate_session_titles: LLM call failed: %s", type(exc).__name__)
        return []

    try:
        payload = extract_json_object(raw)
    except ValueError:
        return []

    raw_suggestions = payload.get("suggestions")
    if not isinstance(raw_suggestions, list):
        return []

    unique: list[dict] = []
    seen: set[str] = set()
    for value in raw_suggestions:
        if isinstance(value, str):
            title = value.strip()
            description = ""
        elif isinstance(value, dict):
            title = _reply_text(value.get("title"))
            description = _reply_text(value.get("description"))
        else:
            continue
        key = title.lower()
        if not title or key in seen:
            continue
        unique.append({"title": title, "description": description})
        seen.add(key)
        if len(unique) >= count:
            break

    return unique


def _mark_truncated(record: "SummarisationRecord | None") -> None:
    """Record that a prose call in this run was cut off at the output cap.

    A tiny helper rather than four copies of the same ``if record is not None``,
    because the flag is only worth having if *every* prose path sets it — a
    provider that quietly forgets to is indistinguishable from a run that was
    never truncated, which is the state #338 exists to end.
    """
    if record is not None:
        record.truncated = True


def _prose_usage(
    *,
    provider_name: str,
    target: LLMConfig,
    payload: dict,
    prompt: str,
    record: "SummarisationRecord | None",
) -> None:
    """Run the shared response checks for one ``_summarise_*`` transport.

    These four functions each open-coded ``_reject_if_truncated`` plus (on two
    of them) ``_warn_if_prompt_truncated``, with the provider spelled as a
    display string. That is the arrangement #338 and #351 both had to repair,
    once per provider, because a fix applied to one near-duplicate transport is
    not applied to the other three — and it left the *largest* LLM calls in the
    product, the session summaries themselves, outside the one funnel every
    other transport goes through.

    So they come through ``_check_usage`` like everything else. Behaviour is
    unchanged for truncation: the same two checks run, in the same order, on the
    same fields — the provider parses them now instead of a hand-written
    ``payload.get`` per transport. What it adds is that a summarisation call is
    finally *counted* for cost telemetry (#357), which is the one LLM call every
    session makes and by far the largest.

    The adapter is pinned to the transport rather than resolved from the config:
    ``_summarise_ollama`` speaks Ollama whatever the endpoint URL looks like, so
    its response must be read with Ollama's usage spelling. Mirrors the fallback
    in the matching ``_structured_*`` function.
    """
    usage = _check_usage(
        provider=resolve_llm_provider(
            target.endpoint_url,
            provider=provider_name,
            model=target.model,
            context_tokens=target.context_tokens,
        ),
        payload=payload,
        prompt=prompt,
        json_mode=False,
        target=target,
    )
    if usage.truncated:
        _mark_truncated(record)


async def _summarise_ollama(
    prompt: str,
    target: LLMConfig,
    *,
    system_prompt: str = _SUMMARISE_SYSTEM_PROMPT,
    max_tokens: int = _PROSE_MAX_TOKENS,
    record: "SummarisationRecord | None" = None,
) -> str:
    url = f"{target.endpoint_url.rstrip('/')}/api/generate"
    body = {
        "model": target.model or "llama3",
        "system": system_prompt,
        "prompt": prompt,
        "stream": False,
        # Previously absent, so this path took whatever Ollama's default
        # num_predict happens to be on the operator's version — and, with no
        # truncation check below either, a clipped summary was returned with
        # nothing recording it anywhere (#338). The same bound the other three
        # prose paths use; a 3-6 paragraph summary needs 400-900 tokens.
        "options": {"num_predict": int(max_tokens)},
    }
    # See _structured_ollama: unset, Ollama silently truncates to a 2-4k
    # default, which on this path means summarising a fraction of a session and
    # presenting it as the whole (#337). Unconditional for the reason given
    # there — an undeclared window resolves to the conservative default rather
    # than switching the protection off.
    #
    # Merged, not assigned: `options` already carries num_predict above, and a
    # plain assignment would drop it. That is the same mistake
    # test_ollama_greedy_decoding_does_not_clobber_num_ctx pins down on the
    # structured path.
    body["options"] = {
        **body["options"],
        "num_ctx": resolve_window(target.context_tokens),
    }
    async with ai_client(
        timeout=ai_timeouts().prose_seconds, campaign_address=target.campaign_address
    ) as client:
        resp = await client.post(url, json=body)
    raise_for_rate_limit(resp, provider="ollama")
    if resp.status_code != 200:
        raise RuntimeError(f"Ollama returned {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    # This path checked nothing at all before #338 — the other three prose
    # providers rejected/flagged a response cut off at the output cap and Ollama
    # simply returned it. On a self-hosted-first product that was the provider
    # most likely to be doing it.
    _prose_usage(
        provider_name="ollama",
        target=target,
        payload=data,
        prompt=prompt,
        record=record,
    )
    return _reply_text(data.get("response"))


async def _summarise_llamacpp(
    prompt: str,
    target: LLMConfig,
    *,
    system_prompt: str = _SUMMARISE_SYSTEM_PROMPT,
    max_tokens: int = _PROSE_MAX_TOKENS,
    record: "SummarisationRecord | None" = None,
) -> str:
    if not target.model:
        raise RuntimeError(
            "LLM model name is required for llama.cpp — set it in Admin → Bot Settings."
        )
    url = f"{target.endpoint_url.rstrip('/')}/v1/chat/completions"
    headers = {"Authorization": f"Bearer {target.api_key}"} if target.api_key else {}
    body = {
        "model": target.model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
        # Previously unset, so generation was unbounded within the slot — and on
        # this deployment the slot is shared with the prompt (#338).
        "max_tokens": max_tokens,
        # A reasoning model spends thinking tokens out of that same slot. The
        # v3.10 fix set this only for json_mode calls, so the prose paths — the
        # ones with the largest prompts — still let the model think until the
        # ceiling and then return clipped prose as the session summary.
        "chat_template_kwargs": {"enable_thinking": False},
    }
    async with ai_client(
        timeout=ai_timeouts().prose_seconds, campaign_address=target.campaign_address
    ) as client:
        resp = await client.post(url, headers=headers, json=body)
    raise_for_rate_limit(resp, provider="llamacpp")
    if resp.status_code != 200:
        raise RuntimeError(f"llama.cpp returned {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    choices = data.get("choices", [])
    if not choices:
        raise RuntimeError("llama.cpp returned no choices")
    content = choices[0].get("message", {}).get("content") or ""
    finish_reason = choices[0].get("finish_reason", "unknown")
    log.info(
        "llama.cpp response: finish_reason=%s content_len=%d",
        finish_reason,
        len(content),
    )
    _prose_usage(
        provider_name="llamacpp",
        target=target,
        payload=data,
        prompt=prompt,
        record=record,
    )
    return content.strip()


async def _summarise_anthropic(
    prompt: str,
    target: LLMConfig,
    *,
    system_prompt: str = _SUMMARISE_SYSTEM_PROMPT,
    max_tokens: int = _PROSE_MAX_TOKENS,
    record: "SummarisationRecord | None" = None,
) -> str:
    headers = {
        "x-api-key": target.api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body = {
        "model": target.model or "claude-haiku-4-5-20251001",
        # Was a flat 1024 with no check on stop_reason. A 3-6 paragraph summary
        # is 400-900 tokens, so this clipped occasionally and silently (#338).
        "max_tokens": max_tokens,
        "system": system_prompt,
        "messages": [{"role": "user", "content": prompt}],
    }
    async with ai_client(
        timeout=ai_timeouts().prose_seconds, campaign_address=target.campaign_address
    ) as client:
        resp = await client.post(target.endpoint_url, headers=headers, json=body)
    raise_for_rate_limit(resp, provider="anthropic")
    if resp.status_code != 200:
        raise RuntimeError(
            f"Anthropic API returned {resp.status_code}: {resp.text[:200]}"
        )
    data = resp.json()
    _prose_usage(
        provider_name="anthropic",
        target=target,
        payload=data,
        prompt=prompt,
        record=record,
    )
    content = data.get("content", [])
    return "".join(
        block.get("text", "") for block in content if block.get("type") == "text"
    ).strip()


async def _summarise_openai(
    prompt: str,
    target: LLMConfig,
    *,
    system_prompt: str = _SUMMARISE_SYSTEM_PROMPT,
    max_tokens: int = _PROSE_MAX_TOKENS,
    record: "SummarisationRecord | None" = None,
) -> str:
    headers = {"Authorization": f"Bearer {target.api_key}"}
    body = {
        **openai_model_fields(target.model),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
        # Was a flat 1024 with no finish_reason check (#338).
        **openai_output_cap(target.endpoint_url, max_tokens),
    }
    async with ai_client(
        timeout=ai_timeouts().prose_seconds, campaign_address=target.campaign_address
    ) as client:
        resp = await client.post(target.endpoint_url, headers=headers, json=body)
    raise_for_rate_limit(resp, provider="openai")
    if resp.status_code != 200:
        raise RuntimeError(f"OpenAI API returned {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    choices = data.get("choices", [])
    if not choices:
        raise RuntimeError("OpenAI returned no choices")
    _prose_usage(
        provider_name="openai",
        target=target,
        payload=data,
        prompt=prompt,
        record=record,
    )
    return _reply_text((choices[0].get("message") or {}).get("content"))


# ── Campaign Q&A ──────────────────────────────────────────────────────────────


# ── /ask context budget (#340) ────────────────────────────────────────────────
#
# This prompt used to be built from ten complete session summaries plus *every*
# approved lore entry at full body length — a context that grew with the wiki,
# forever, until it silently overflowed whatever window the endpoint had. On a
# campaign a year in that is tens of thousands of tokens for a one-line question.
#
# Budgets follow the #271 pattern: bounded per item and in count, summaries
# truncated from the middle so the end of the session survives.
_ASK_SUMMARY_CHARS = 1200
_ASK_MAX_LORE_ENTRIES = 40
_ASK_LORE_BODY_CHARS = 400


@dataclass(frozen=True)
class QaAnswer:
    """One ``/ask`` answer, and whether the model ran out of room saying it.

    A tuple would do, but the flag is the whole point of #426 and a bare
    ``[1]`` at the call site is exactly how it would get dropped again.
    """

    text: str
    truncated: bool = False


async def answer_question(
    question: str,
    session_summaries: list[dict],
    campaign_name: str,
    target: LLMConfig,
    lore_entries: list[dict] | None = None,
    *,
    pronoun_notes: str = "",
) -> QaAnswer:
    """Answer *question* using session summaries and optionally lore entries as context.

    Each item in session_summaries must have "title" and "summary" keys.
    Each item in lore_entries must have "type", "title", and "body" keys, and
    may have "pronouns": the page's own, printed beside its title (#999).
    *pronoun_notes* is ``pronoun_context.notes`` for the campaign's characters.

    The context is bounded (#340) — see the budget constants above. Callers may
    pass everything they have; what does not fit is dropped here, and the count
    of what was dropped is logged.

    ## Why this returns a flag (#426)

    #340 bounded what goes *into* the prompt. Nothing checked what came back:
    every ``_qa_*`` path skipped ``_reject_if_truncated``, so an answer cut off
    at the output cap was indistinguishable from a complete one — it is prose,
    so it simply stops. On Ollama it was worse, because no ``options`` dict was
    sent at all and the *prompt* was silently cut to a 2-4k default, so the
    model answered a question it had only been shown part of.

    Truncation **flags rather than raises**, per Ryan's call on #338: half an
    answer a GM can read beats none at all. That leniency is only defensible
    while the truncation is visible, which is what this return value is for —
    unlike the summary path there is no ``SummarisationRun`` to hang it on, so
    it travels in the response body and the bot renders it.

    Raises RuntimeError on LLM failure.
    """
    context_lines = []
    for i, s in enumerate(session_summaries, 1):
        title = s.get("title") or f"Session {i}"
        summary = truncate_keeping_ends(s.get("summary"), _ASK_SUMMARY_CHARS)
        context_lines.append(f"--- {title} ---\n{summary}")
    context = "\n\n".join(context_lines)

    prompt_parts = [f"Campaign: {campaign_name}\n\nSession summaries:\n{context}"]

    all_lore = lore_entries or []
    used_lore = rank_by_word_overlap(question, all_lore, _ASK_MAX_LORE_ENTRIES)
    if used_lore:
        lore_lines = []
        for e in used_lore:
            body = truncate(e.get("body"), _ASK_LORE_BODY_CHARS)
            pronouns = pronoun_context.pronoun_text(e.get("pronouns"))
            lore_lines.append(
                f"[{e['type'].upper()}] {e['title']}"
                + (f" ({pronouns})" if pronouns else "")
                + f"\n{body}"
            )
        prompt_parts.append("Campaign wiki:\n" + "\n\n".join(lore_lines))

    if pronoun_notes.strip():
        prompt_parts.append(pronoun_notes.strip())

    prompt_parts.append(f"Question: {question}\n\nAnswer:")
    prompt = "\n\n".join(prompt_parts)

    log.info(
        "Answering question for %r using %d sessions and %d of %d lore entries "
        "(%d chars of prompt)",
        campaign_name,
        len(session_summaries),
        len(used_lore),
        len(all_lore),
        len(prompt),
    )

    # Registry rather than the URL sniff these four paths each used to repeat
    # (#351). The provider is what supplies the window below and the truncation
    # semantics inside each transport.
    provider = llm_provider_for(target)
    window = provider.capabilities.context_tokens

    # /ask was one of the fifteen call sites #336 never reached. The prompt is
    # bounded by the constants above, but "bounded" and "fits" are different
    # claims — a 40-entry wiki slice against a 4k local window does not.
    preflight_prompt(
        prompt=prompt,
        context_tokens=window,
        provider=provider.capabilities.name,
        system_prompt=_QA_SYSTEM_PROMPT,
    )

    name = provider.capabilities.name

    async def _send() -> tuple[str, bool]:
        if name == "anthropic":
            return await _qa_anthropic(prompt, target, provider=provider)
        if name == "openai":
            return await _qa_openai(prompt, target, provider=provider)
        if name == "ollama":
            return await _qa_ollama(prompt, target, provider=provider)
        return await _qa_llamacpp(prompt, target, provider=provider)

    # A slot, but no wait (#356). /ask is somebody typing in Discord and
    # watching for a reply; fifteen minutes of silence while a summarisation
    # backlog drains is worse than being told the queue is full, and unlike the
    # pipeline there is nothing expensive already spent that a retry would
    # repeat. The slot is still *taken* when one is free, so a question asked
    # during a burst still counts against the endpoint's real capacity rather
    # than sneaking past the cap.
    answer, truncated = await provider_slots.run_with_slot(
        _send,
        kind=provider_slots.KIND_LLM,
        provider=name,
        host=provider_slots.endpoint_host(target.endpoint_url),
        limit=provider_slots.resolve_limit(
            provider_slots.KIND_LLM, provider.capabilities.concurrency_limit
        ),
        ttl=provider_slots.call_lease_ttl(ai_timeouts().llm_seconds),
        wait_seconds=0.0,
    )

    return QaAnswer(text=answer, truncated=truncated)


# Every ``_qa_*`` below returns ``(text, truncated)`` and runs its response
# through ``_check_usage``, which is the same helper the structured paths use.
# That is the point: these four transports are near-duplicates, and the way this
# bug happened was one of them getting a fix the other three did not. Sharing
# the *checks* means they cannot drift apart again even while the transports
# stay separate. All four now take the same ``target`` object (#484); folding
# the four bodies into one is still outstanding.


async def _qa_ollama(
    prompt: str,
    target: LLMConfig,
    *,
    provider: LlmProvider,
    max_tokens: int = _PROSE_MAX_TOKENS,
) -> tuple[str, bool]:
    url = f"{target.endpoint_url.rstrip('/')}/api/generate"
    body = {
        "model": target.model or "llama3",
        "system": _QA_SYSTEM_PROMPT,
        "prompt": prompt,
        "stream": False,
        # This function sent no ``options`` dict whatsoever (#426), so Ollama
        # applied its own defaults: the prompt was cut to a 2-4k window and the
        # answer to whatever num_predict the operator's build ships. A GM asking
        # about ten sessions got an answer to a fraction of the question, with
        # no error and nothing in the logs.
        #
        # Merged in one literal rather than assigned twice — the structured path
        # has a test (test_ollama_greedy_decoding_does_not_clobber_num_ctx)
        # because a plain reassignment silently dropped one of these once.
        "options": {
            # The provider's declared window — the target's own when it declares
            # one, the class default when it does not, and the same number
            # ``preflight_prompt`` budgeted against in ``answer_question``.
            "num_ctx": provider.capabilities.context_tokens,
            "num_predict": int(max_tokens),
        },
    }
    async with ai_client(
        timeout=ai_timeouts().llm_seconds, campaign_address=target.campaign_address
    ) as client:
        resp = await client.post(url, json=body)
    raise_for_rate_limit(resp, provider="ollama")
    if resp.status_code != 200:
        raise RuntimeError(f"Ollama returned {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    usage = _check_usage(
        provider=provider,
        payload=data,
        prompt=prompt,
        json_mode=False,
        target=target,
    )
    return _reply_text(data.get("response")), usage.truncated


async def _qa_llamacpp(
    prompt: str,
    target: LLMConfig,
    *,
    provider: LlmProvider,
    max_tokens: int = _PROSE_MAX_TOKENS,
) -> tuple[str, bool]:
    if not target.model:
        raise RuntimeError(
            "LLM model name is required for llama.cpp — set it in Admin → Bot Settings."
        )
    url = f"{target.endpoint_url.rstrip('/')}/v1/chat/completions"
    headers = {"Authorization": f"Bearer {target.api_key}"} if target.api_key else {}
    body = {
        "model": target.model,
        "messages": [
            {"role": "system", "content": _QA_SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        # Was absent entirely, so the cap was the server's — unknowable from
        # here and not the same on two deployments.
        "max_tokens": max_tokens,
    }
    async with ai_client(
        timeout=ai_timeouts().llm_seconds, campaign_address=target.campaign_address
    ) as client:
        resp = await client.post(url, headers=headers, json=body)
    raise_for_rate_limit(resp, provider="llamacpp")
    if resp.status_code != 200:
        raise RuntimeError(f"llama.cpp returned {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    choices = data.get("choices", [])
    if not choices:
        raise RuntimeError("llama.cpp returned no choices")
    usage = _check_usage(
        provider=provider,
        payload=data,
        prompt=prompt,
        json_mode=False,
        target=target,
    )
    return _reply_text(
        (choices[0].get("message") or {}).get("content")
    ), usage.truncated


async def _qa_anthropic(
    prompt: str,
    target: LLMConfig,
    *,
    provider: LlmProvider,
    max_tokens: int = _PROSE_MAX_TOKENS,
) -> tuple[str, bool]:
    headers = {
        "x-api-key": target.api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body = {
        "model": target.model or "claude-haiku-4-5-20251001",
        # Was a flat 1024, which is small for a prose answer drawn from ten
        # sessions and a wiki slice — and with no truncation check below, the
        # cut was invisible. #338 named this function in scope and did not
        # reach it.
        "max_tokens": max_tokens,
        "system": _QA_SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": prompt}],
    }
    async with ai_client(
        timeout=ai_timeouts().llm_seconds, campaign_address=target.campaign_address
    ) as client:
        resp = await client.post(target.endpoint_url, headers=headers, json=body)
    raise_for_rate_limit(resp, provider="anthropic")
    if resp.status_code != 200:
        raise RuntimeError(
            f"Anthropic API returned {resp.status_code}: {resp.text[:200]}"
        )
    data = resp.json()
    usage = _check_usage(
        provider=provider,
        payload=data,
        prompt=prompt,
        json_mode=False,
        target=target,
    )
    content = data.get("content", [])
    text = "".join(
        block.get("text", "") for block in content if block.get("type") == "text"
    ).strip()
    return text, usage.truncated


async def _qa_openai(
    prompt: str,
    target: LLMConfig,
    *,
    provider: LlmProvider,
    max_tokens: int = _PROSE_MAX_TOKENS,
) -> tuple[str, bool]:
    headers = {"Authorization": f"Bearer {target.api_key}"}
    body = {
        **openai_model_fields(target.model),
        "messages": [
            {"role": "system", "content": _QA_SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        # Was a flat 1024, as on the Anthropic path, and unchecked for the same
        # reason.
        **openai_output_cap(target.endpoint_url, max_tokens),
    }
    async with ai_client(
        timeout=ai_timeouts().llm_seconds, campaign_address=target.campaign_address
    ) as client:
        resp = await client.post(target.endpoint_url, headers=headers, json=body)
    raise_for_rate_limit(resp, provider="openai")
    if resp.status_code != 200:
        raise RuntimeError(f"OpenAI API returned {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    choices = data.get("choices", [])
    if not choices:
        raise RuntimeError("OpenAI returned no choices")
    usage = _check_usage(
        provider=provider,
        payload=data,
        prompt=prompt,
        json_mode=False,
        target=target,
    )
    return _reply_text(
        (choices[0].get("message") or {}).get("content")
    ), usage.truncated


# ── Connection tests ───────────────────────────────────────────────────────────
#
# A probe, not a generation call — it exists only to tell an admin "this
# endpoint is reachable and configured correctly". 16 tokens was plenty for a
# non-reasoning model's "OK", but a reasoning model spends that whole budget
# on hidden thinking and comes back with nothing visible, which reads as a
# dead endpoint on a perfectly healthy one (#232). Raised for headroom and
# paired with the same thinking-disable each provider's structured call uses,
# where that provider actually exposes a toggle for it.

_TEST_LLM_MAX_TOKENS = 64

# Shown instead of an empty string when the probe can tell reasoning consumed
# the budget rather than the endpoint being broken — still confirms the round
# trip worked, which is the only thing this call promises.
_TEST_LLM_REASONING_ONLY_REPLY = (
    "(model responded with reasoning only — connection OK, no visible text)"
)


async def test_llm(target: LLMConfig) -> str:
    """Send a minimal prompt to the LLM and return the response text.

    Resolves the provider the same way generation does, which is the whole
    value of the button: it probes the adapter a real request would use. It used
    to branch on the endpoint URL and ignore the configured provider outright,
    so a gateway on a custom domain with ``anthropic`` pinned was probed as
    llama.cpp — reporting a healthy connection against a transport nothing else
    in the product would have chosen, or a failure against one the operator had
    never selected (#484).

    Raises RuntimeError on failure.
    """
    prompt = "Reply with the single word: OK"
    llm = llm_provider_for(target)
    name = llm.capabilities.name

    async def _send() -> str:
        if name == "anthropic":
            return await _test_llm_anthropic(prompt, target)
        if name == "openai":
            return await _test_llm_openai(prompt, target)
        if name == "ollama":
            return await _test_llm_ollama(prompt, target)
        return await _test_llm_llamacpp(prompt, target)

    # Slotted like everything else, and like /ask it does not wait (#356). The
    # button probes what generation would really do, and generation now goes
    # through a cap — so a probe that ignored the cap would be reporting on a
    # request the product would not have made. When the queue is full the
    # operator gets ProviderBusy's message, which says in as many words that
    # nothing was sent and the endpoint is not the problem.
    return await provider_slots.run_with_slot(
        _send,
        kind=provider_slots.KIND_LLM,
        provider=name,
        host=provider_slots.endpoint_host(target.endpoint_url),
        limit=provider_slots.resolve_limit(
            provider_slots.KIND_LLM, llm.capabilities.concurrency_limit
        ),
        ttl=provider_slots.call_lease_ttl(ai_timeouts().scaled(_TEST_LLM_TIMEOUT)),
        wait_seconds=0.0,
    )


async def _test_llm_ollama(prompt: str, target: LLMConfig) -> str:
    url = f"{target.endpoint_url.rstrip('/')}/api/generate"
    body = {
        "model": target.model or "llama3",
        "prompt": prompt,
        "stream": False,
        # Mirrors the json_mode guard in _structured_ollama: without this a
        # reasoning model spends the probe's whole budget in the separate
        # "thinking" field and "response" comes back empty. Ignored by models
        # that don't support it.
        "think": False,
        "options": {"num_predict": _TEST_LLM_MAX_TOKENS},
    }
    async with ai_client(
        timeout=ai_timeouts().scaled(_TEST_LLM_TIMEOUT),
        campaign_address=target.campaign_address,
    ) as client:
        resp = await client.post(url, json=body)
    raise_for_rate_limit(resp, provider="ollama")
    if resp.status_code != 200:
        raise RuntimeError(f"Ollama returned {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    text = _reply_text(data.get("response"))
    if not text and data.get("thinking"):
        return _TEST_LLM_REASONING_ONLY_REPLY
    return text


async def _test_llm_llamacpp(prompt: str, target: LLMConfig) -> str:
    if not target.model:
        raise RuntimeError(
            "LLM model name is required for llama.cpp — set it in Admin → Bot Settings."
        )
    url = f"{target.endpoint_url.rstrip('/')}/v1/chat/completions"
    headers = {"Authorization": f"Bearer {target.api_key}"} if target.api_key else {}
    body = {
        "model": target.model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": _TEST_LLM_MAX_TOKENS,
        # Same fix as _structured_llamacpp's json_mode path (v3.10, #232):
        # without it a reasoning model burns the whole probe budget on hidden
        # reasoning_content before emitting a visible character.
        "chat_template_kwargs": {"enable_thinking": False},
    }
    async with ai_client(
        timeout=ai_timeouts().scaled(_TEST_LLM_TIMEOUT),
        campaign_address=target.campaign_address,
    ) as client:
        resp = await client.post(url, headers=headers, json=body)
    raise_for_rate_limit(resp, provider="llamacpp")
    if resp.status_code != 200:
        raise RuntimeError(f"llama.cpp returned {resp.status_code}: {resp.text[:200]}")
    choices = resp.json().get("choices", [])
    if not choices:
        raise RuntimeError("llama.cpp returned no choices")
    message = choices[0].get("message", {})
    content = (message.get("content") or "").strip()
    if not content and message.get("reasoning_content"):
        # Backends that don't honour enable_thinking still burn the budget on
        # hidden reasoning — the endpoint answered, it just has nothing
        # visible to show for this probe.
        return _TEST_LLM_REASONING_ONLY_REPLY
    return content


async def _test_llm_anthropic(prompt: str, target: LLMConfig) -> str:
    headers = {
        "x-api-key": target.api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body = {
        "model": target.model or "claude-haiku-4-5-20251001",
        # Same budget as the other three probes for consistency (#232). No
        # thinking toggle to send here: extended thinking on the Messages API
        # is opt-in via a "thinking" block this call never sends, so there is
        # no hidden reasoning to starve the reply.
        "max_tokens": _TEST_LLM_MAX_TOKENS,
        "messages": [{"role": "user", "content": prompt}],
    }
    async with ai_client(
        timeout=ai_timeouts().scaled(_TEST_LLM_TIMEOUT),
        campaign_address=target.campaign_address,
    ) as client:
        resp = await client.post(target.endpoint_url, headers=headers, json=body)
    raise_for_rate_limit(resp, provider="anthropic")
    if resp.status_code != 200:
        raise RuntimeError(
            f"Anthropic API returned {resp.status_code}: {resp.text[:200]}"
        )
    content = resp.json().get("content", [])
    return "".join(
        block.get("text", "") for block in content if block.get("type") == "text"
    ).strip()


async def _test_llm_openai(prompt: str, target: LLMConfig) -> str:
    headers = {"Authorization": f"Bearer {target.api_key}"}
    body = {
        **openai_model_fields(target.model),
        "messages": [{"role": "user", "content": prompt}],
        **openai_output_cap(target.endpoint_url, _TEST_LLM_MAX_TOKENS),
    }
    async with ai_client(
        timeout=ai_timeouts().scaled(_TEST_LLM_TIMEOUT),
        campaign_address=target.campaign_address,
    ) as client:
        resp = await client.post(target.endpoint_url, headers=headers, json=body)
    raise_for_rate_limit(resp, provider="openai")
    if resp.status_code != 200:
        raise RuntimeError(f"OpenAI API returned {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    choices = data.get("choices", [])
    if not choices:
        raise RuntimeError("OpenAI returned no choices")
    content = (choices[0]["message"].get("content") or "").strip()
    if not content:
        # o-series reasoning models bill hidden reasoning tokens but never
        # return the text itself — usage is the only signal that the probe
        # reached a live model rather than an empty endpoint.
        reasoning_tokens = (
            (data.get("usage") or {}).get("completion_tokens_details") or {}
        ).get("reasoning_tokens")
        if reasoning_tokens:
            return _TEST_LLM_REASONING_ONLY_REPLY
    return content
