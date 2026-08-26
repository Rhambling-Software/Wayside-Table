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
  LLM config is read from app_settings (key: llm_config).
  provider is detected from endpoint_url:
    contains "anthropic.com" → Anthropic Messages API
    contains "openai.com"    → OpenAI Chat Completions API
    contains ":11434" or "ollama" → Ollama /api/generate
    anything else            → llama.cpp (OpenAI-compatible /v1/chat/completions)

Neither the transcript nor the summary is ever written to logs.
Only metadata (char counts, word count, session_id) appears in log lines.
"""

import asyncio
import json
import logging
import re
import subprocess
import tempfile
import wave
from pathlib import Path

import httpx

from app.services.llm_service import (  # noqa: F401 — re-exported for backward compat (#134)
    _LLM_TIMEOUT,
    _is_ollama_url,
    extract_json_object,
    generate_structured_text,
    repair_json_object,
)

log = logging.getLogger(__name__)

_TRANSCRIBE_TIMEOUT = 600.0  # 10 minutes — large files take a while
_FFMPEG_TIMEOUT = 600.0  # 10 minutes — silencedetect scans the whole track

# Padding kept on each side of a detected speech span so word onsets/offsets are
# not clipped when the track is cut for transcription.
_VAD_PADDING_MS = 300
_PROSE_TIMEOUT = 600.0  # 10 minutes — narrative prose can be much longer than JSON

_SUMMARISE_SYSTEM_PROMPT = (
    "You are a campaign scribe for a tabletop RPG group. "
    "Write a concise session summary (3–6 paragraphs) from the transcript below. "
    "Cover: key events and encounters, important NPC introductions or revelations, "
    "significant player decisions, and end with a short 'What's next?' hook. "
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
    "- Use ONLY the field keys listed below. Never invent new keys or nest objects.\n"
    "- Each value MUST match its field's type: 'int' -> a bare JSON number within any "
    "stated min/max (never a quoted string); 'str'/'text' -> a JSON string; 'bool' -> "
    "true or false; 'enum' -> exactly one of the listed choices, verbatim; "
    "'list[str]'/'list[text]' -> a JSON array of strings.\n"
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
    "- Use ONLY the field keys listed below. Never invent new keys or nest objects.\n"
    "- Each value MUST match its field's type: 'int' -> a bare JSON number within any "
    "stated min/max (never a quoted string); 'str'/'text' -> a JSON string; 'bool' -> "
    "true or false; 'enum' -> exactly one of the listed choices, verbatim; "
    "'list[str]'/'list[text]' -> a JSON array of strings.\n"
    "- For EVERY field you emit a value for, add one matching entry to 'notes' with a "
    "'confidence' of 'high', 'medium', or 'low' (how directly the source supported it) "
    "and a short 'source' quoting or naming where in the source material it came from.\n"
    "- Omit a field rather than emit a value that breaks its type or constraints — "
    "partial data is expected and completely fine.\n"
    "- Return ONLY the JSON object with the 'values' and 'notes' keys."
)

# Allowed per-field confidence levels for the conversion wizard's review notes.
_STAT_CONFIDENCE_LEVELS = {"high", "medium", "low"}

# Per-category description instructions for the name generator.
_NAME_CATEGORY_DESCRIPTION_HINTS: dict[str, str] = {
    "npc": (
        "Include: pronouns (use a diverse mix — he/him, she/her, they/them, etc.), "
        "occupation, and one sentence of physical characteristics and personality."
    ),
    "player_character": (
        "Include: pronouns (use a diverse mix), class or role, and one sentence of "
        "physical characteristics and backstory hint."
    ),
    "settlement": (
        "Include: settlement size (village/town/city), a one-sentence description of its "
        "character, a brief main-street layout (2-3 notable features), 2-3 types of shops "
        "or services available, and 1-2 notable residents by name and role."
    ),
    "country": (
        "Include: form of government, a one-sentence description of culture or reputation, "
        "capital city name, and 1-2 notable features (geography, exports, conflicts)."
    ),
    "geography": (
        "Include: type of feature (mountain, river, forest, etc.), a one-sentence evocative "
        "description, and 1-2 notable facts (dangers, legends, resources)."
    ),
    "organization": (
        "Include: type of organization (guild, government body, cult, noble house, etc.), "
        "stated purpose or agenda, approximate size, and a notable leader or figurehead."
    ),
    "deity": (
        "Include: domain(s) of worship, alignment or moral character, favoured symbol or "
        "holy item, and how they are typically venerated."
    ),
    "business": (
        "Include: type of business, owner's name and pronouns (use a diverse mix), whether "
        "it is independent or part of a chain, and one sentence of descriptive flavor "
        "(atmosphere, specialty, or reputation)."
    ),
    "historical_event": (
        "Include: approximate era or timeframe, one sentence on what happened, who was "
        "involved, and what lasting impact it had."
    ),
    "artifact": (
        "Include: type of object, apparent origin or creator, any known magical or "
        "historical properties, and current whereabouts if known."
    ),
    "creature": (
        "Include: creature type, habitat, notable behaviours or abilities, and how local "
        "people typically regard or interact with them."
    ),
    "concept": (
        "Include: what this concept is (magic system, language, cultural practice, law, "
        "etc.), one sentence on how it works, and who it affects."
    ),
    "document": (
        "Include: type of document (letter, book, prophecy, inscription, etc.), apparent "
        "author and intended audience, and one sentence summarising its contents."
    ),
}

# Per-system overrides of the generic category hints above, keyed by the
# linked GameSystem's `key` (see game_system_service.BUILTIN_SYSTEMS). Only
# categories that benefit from system-specific terminology need an entry —
# any category/system combination not listed here falls back to the generic
# hint in `_NAME_CATEGORY_DESCRIPTION_HINTS`. Unlinked (free-form) campaigns
# never consult this map (`system_key` is None), so their prompts are
# unaffected.
_NAME_CATEGORY_DESCRIPTION_HINTS_BY_SYSTEM: dict[str, dict[str, str]] = {
    "pf2e": {
        "player_character": (
            "Include: pronouns (use a diverse mix), ancestry and heritage, background, "
            "class, and one sentence of physical characteristics and backstory hint."
        ),
        "npc": (
            "Include: pronouns (use a diverse mix — he/him, she/her, they/them, etc.), "
            "ancestry (if notable), occupation, and one sentence of physical "
            "characteristics and personality."
        ),
    },
}

_NAME_GENERATOR_SYSTEM_PROMPT = (
    "You generate evocative tabletop RPG names with brief descriptions. "
    "Return only JSON shaped like "
    '{"options":[{"name":"Name One","description":"..."},...]}. '
    "Keep names distinct, pronounceable, and appropriate to the requested category and tone. "
    "Descriptions should be concise (1-2 sentences). "
    "Do not include numbering, commentary, or duplicate names. "
    "This is a queer-friendly setting: use diverse pronouns across characters."
)


# ── Transcription ─────────────────────────────────────────────────────────────


async def transcribe(wav_path: Path, endpoint_url: str, api_key: str = "") -> str:
    """Return the transcript of *wav_path* as a plain string.

    Sends a multipart POST to POST {endpoint_url}/transcribe.
    Raises RuntimeError on any unrecoverable failure.
    """
    url = f"{endpoint_url.rstrip('/')}/transcribe"
    headers = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    log.info("Transcribing %s via %s", wav_path.name, endpoint_url)

    async with httpx.AsyncClient(timeout=_TRANSCRIBE_TIMEOUT) as client:
        with wav_path.open("rb") as fh:
            resp = await client.post(
                url,
                headers=headers,
                files={"audio": (wav_path.name, fh, "audio/wav")},
            )

    if resp.status_code != 200:
        raise RuntimeError(
            f"Whisper service returned {resp.status_code}: {resp.text[:200]}"
        )

    data = resp.json()
    text = " ".join(
        s["text"].strip() for s in data.get("segments", []) if s.get("text", "").strip()
    )
    log.info("Transcription complete: %d chars", len(text))
    return text


async def transcribe_track(
    wav_path: Path,
    display_name: str,
    endpoint_url: str,
    api_key: str = "",
    *,
    language: str | None = None,
    return_language: bool = False,
) -> list[dict] | tuple[list[dict], str | None]:
    """Transcribe a single 16 kHz mono WAV track, returning timestamped segments.

    POSTs to ``{endpoint_url}/transcribe`` with the speaker name so the server
    labels each segment.  Each returned segment dict has ``"start"`` (float
    seconds), ``"end"`` (float seconds), ``"text"`` (str), and ``"speaker"``
    (display_name).

    *language* pins the transcription language instead of letting the server
    detect it. This matters far more than it looks: see
    :func:`_detect_track_language`.

    With *return_language* the server's detected language is returned alongside
    the segments, so a caller can detect once and reuse the answer.

    Raises RuntimeError on Whisper errors or empty audio.
    """
    url = f"{endpoint_url.rstrip('/')}/transcribe"
    headers = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    log.info("Transcribing track for %r via %s", display_name, endpoint_url)

    form = {"speaker": display_name}
    if language:
        form["language"] = language

    async with httpx.AsyncClient(timeout=_TRANSCRIBE_TIMEOUT) as client:
        with wav_path.open("rb") as fh:
            resp = await client.post(
                url,
                headers=headers,
                files={"audio": (wav_path.name, fh, "audio/wav")},
                data=form,
            )

    if resp.status_code != 200:
        raise RuntimeError(
            f"Whisper service returned {resp.status_code}: {resp.text[:200]}"
        )

    data = resp.json()
    segments = [
        {
            "start": seg["start"],
            "end": seg["end"],
            "text": seg["text"].strip(),
            "speaker": seg.get("speaker") or display_name,
        }
        for seg in data.get("segments", [])
        if seg.get("text", "").strip()
    ]

    log.info(
        "Track transcription complete: speaker=%r segments=%d",
        display_name,
        len(segments),
    )
    if return_language:
        detected = data.get("language") or data.get("detected_language")
        return segments, (str(detected) if detected else None)
    return segments


async def transcribe_session(
    tracks: list[tuple[Path, str]],
    endpoint_url: str,
    api_key: str = "",
) -> list[dict]:
    """Transcribe all per-speaker tracks in one request via ``/transcribe/session``.

    *tracks* is a list of ``(wav_path, display_name)`` pairs.  The server
    receives all WAV files alongside a JSON speaker-names array and returns
    segments already merged and sorted chronologically.

    Each returned segment dict has ``"start"``, ``"end"``, ``"text"``, and
    ``"speaker"`` keys.

    Raises RuntimeError on Whisper errors.
    """
    import json as _json

    url = f"{endpoint_url.rstrip('/')}/transcribe/session"
    headers = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    speaker_names = [display_name for _, display_name in tracks]
    log.info("Transcribing session via %s: %d speaker(s)", endpoint_url, len(tracks))

    file_handles = []
    try:
        files = []
        for wav_path, _ in tracks:
            fh = wav_path.open("rb")
            file_handles.append(fh)
            files.append(("audio", (wav_path.name, fh, "audio/wav")))

        async with httpx.AsyncClient(timeout=_TRANSCRIBE_TIMEOUT) as client:
            resp = await client.post(
                url,
                headers=headers,
                files=files,
                data={"speakers": _json.dumps(speaker_names)},
            )
    finally:
        for fh in file_handles:
            fh.close()

    if resp.status_code != 200:
        raise RuntimeError(
            f"Whisper service returned {resp.status_code}: {resp.text[:200]}"
        )

    data = resp.json()
    # Metadata only. This line previously logged str(data)[:500], whose repr
    # opens with the segments array — so it emitted several utterances of real
    # dialogue together with the speakers' display names, in direct violation of
    # this module's own invariant above. For a hosted product that is customer
    # conversation content sitting in operator logs (#325).
    _raw_segments = data.get("segments", []) if isinstance(data, dict) else []
    log.info(
        "Session transcription response: keys=%s segments=%d chars=%d",
        sorted(data.keys()) if isinstance(data, dict) else type(data).__name__,
        len(_raw_segments),
        sum(len(s.get("text", "")) for s in _raw_segments if isinstance(s, dict)),
    )
    segments = [
        {
            "start": seg["start"],
            "end": seg["end"],
            "text": seg["text"].strip(),
            "speaker": seg.get("speaker", "Unknown"),
        }
        for seg in data.get("segments", [])
        if seg.get("text", "").strip()
    ]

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


def _wav_duration_seconds(wav_path: Path) -> float:
    """Return the duration of a PCM WAV file in seconds (no ffmpeg needed)."""
    with wave.open(str(wav_path), "rb") as wf:
        frames = wf.getnframes()
        rate = wf.getframerate()
    if rate <= 0:
        return 0.0
    return frames / float(rate)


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


def _offset_segments(segments: list[dict], offset: float) -> list[dict]:
    """Shift every segment's ``start``/``end`` by *offset* seconds (session-relative).

    This is the single most correctness-critical step: a span cut from the track
    is transcribed with timestamps starting at 0, so adding the span's own start
    time restores the original session-relative timeline exactly.
    """
    return [
        {**seg, "start": seg["start"] + offset, "end": seg["end"] + offset}
        for seg in segments
    ]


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


# How many times one speech span is offered to the transcription service before
# it is given up on, and how large a share of a track's spans may fail before the
# whole run is treated as an outage rather than a handful of bad clips.
_SPAN_ATTEMPTS = 3
_SPAN_RETRY_BACKOFF_SECONDS = 1.0
_SPAN_MAX_FAILURE_SHARE = 0.25

# How many of a track's longest spans to try before giving up on detecting its
# language. More than one because the longest span may itself be unusable.
_LANGUAGE_DETECT_ATTEMPTS = 3


async def _detect_track_language(
    wav_path: Path,
    display_name: str,
    endpoint_url: str,
    api_key: str,
    spans: list[tuple[float, float]],
    tmp: Path,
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
    """
    if not spans:
        return None, {}

    order = sorted(
        range(len(spans)), key=lambda i: spans[i][1] - spans[i][0], reverse=True
    )
    for rank, idx in enumerate(order[:_LANGUAGE_DETECT_ATTEMPTS]):
        start, end = spans[idx]
        probe = tmp / f"{wav_path.stem}_lang{idx}.wav"
        try:
            _cut_segment(wav_path, start, end, probe)
            segments, language = await transcribe_track(
                probe, display_name, endpoint_url, api_key, return_language=True
            )
        except Exception as exc:  # noqa: BLE001 — detection is best-effort
            log.warning(
                "Language detection on span %d of %r (%.1fs) failed: %s",
                idx,
                display_name,
                end - start,
                type(exc).__name__,
            )
            continue

        if language:
            log.info(
                "Detected language %r for %r from its longest span (%.1fs, "
                "attempt %d) — pinning it for all %d span(s)",
                language,
                display_name,
                end - start,
                rank + 1,
                len(spans),
            )
            return language, {idx: segments}
        return None, {idx: segments}

    log.warning(
        "Could not detect a language for %r — each span will be detected on its "
        "own, which is what makes short spans fail",
        display_name,
    )
    return None, {}


async def _transcribe_span_resiliently(
    segment_wav: Path,
    display_name: str,
    endpoint_url: str,
    api_key: str,
    *,
    span: tuple[float, float],
    index: int,
    total_spans: int,
    language: str | None = None,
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
    """
    start, end = span
    last_error: Exception | None = None
    for attempt in range(1, _SPAN_ATTEMPTS + 1):
        try:
            return await transcribe_track(
                segment_wav, display_name, endpoint_url, api_key, language=language
            )
        except Exception as exc:  # noqa: BLE001 — any failure is retryable here
            last_error = exc
            if attempt < _SPAN_ATTEMPTS:
                log.warning(
                    "VAD span %d/%d of %r (%.1f-%.1fs) failed on attempt %d/%d: "
                    "%s — retrying",
                    index + 1,
                    total_spans,
                    display_name,
                    start,
                    end,
                    attempt,
                    _SPAN_ATTEMPTS,
                    type(exc).__name__,
                )
                await asyncio.sleep(_SPAN_RETRY_BACKOFF_SECONDS * attempt)

    log.error(
        "VAD span %d/%d of %r (%.1f-%.1fs, %.2fs) could not be transcribed after "
        "%d attempts: %s — skipping this span and continuing",
        index + 1,
        total_spans,
        display_name,
        start,
        end,
        end - start,
        _SPAN_ATTEMPTS,
        last_error,
    )
    return None


async def transcribe_track_vad(
    wav_path: Path,
    display_name: str,
    endpoint_url: str,
    api_key: str = "",
    *,
    min_silence_ms: int,
    noise_floor_db: int,
    padding_ms: int = _VAD_PADDING_MS,
    language: str | None = None,
    language_probe_seconds: float = 0.0,
    on_language_detected=None,
) -> tuple[list[dict], float, float]:
    """Transcribe only the speech spans of one track, returned session-relative.

    Returns ``(segments, original_seconds, kept_seconds)`` where *segments* are
    already offset to the session timeline, *original_seconds* is the full track
    length, and *kept_seconds* is the total audio actually sent to Whisper.

    Each speech span is cut to a temporary WAV and transcribed on its own via the
    per-file ``/transcribe`` endpoint; the returned (0-based) segments are offset
    by the span's start time so the merged result is indistinguishable from
    transcribing the untrimmed track.
    """
    total = _wav_duration_seconds(wav_path)
    stderr = _run_silencedetect(wav_path, noise_floor_db, min_silence_ms)
    silences = parse_silencedetect(stderr, total)
    spans = compute_speech_spans(silences, total, padding_ms)

    kept = sum(b - a for a, b in spans)
    ratio = (kept / total) if total else 0.0
    log.info(
        "VAD track %r: %.1fs -> %.1fs (%.1f%% kept) across %d span(s)",
        display_name,
        total,
        kept,
        ratio * 100,
        len(spans),
    )
    # Trimming is silent by nature: cut audio is simply never transcribed, so a
    # noise floor set too high loses real speech with no other trace. Roughly
    # 5-35% kept is normal for one speaker in a group session; a track that
    # keeps almost nothing while the file is not actually empty is the signature
    # of a floor that is clipping quiet speech (#323).
    if total > 60 and 0.0 < ratio < 0.01:
        log.warning(
            "VAD track %r kept only %.2f%% of %.1fs — check the noise floor "
            "(noise_floor_db=%d); quiet speech may be being cut",
            display_name,
            ratio * 100,
            total,
            noise_floor_db,
        )

    if not spans:
        return [], total, 0.0

    all_segments: list[dict] = []
    skipped: list[tuple[float, float]] = []
    with tempfile.TemporaryDirectory(prefix="qb-vad-") as tmpdir:
        tmp = Path(tmpdir)
        # Detect once, from the longest span, and reuse it for the rest — see
        # _detect_track_language for why per-span detection is actively harmful.
        # A language already established elsewhere in the session is preferred:
        # everyone at the table is speaking the same language, and it was
        # detected from whichever span gave the best evidence so far.
        already_done: dict[int, list[dict]] = {}
        own_best = max(b - a for a, b in spans)
        # Use a language established elsewhere in the session only when it rests
        # on better evidence than this track can offer. Detection is a function
        # of how much speech it had to look at, so the longest probe anywhere in
        # the session is the most trustworthy answer available — and everyone at
        # the table is speaking the same language.
        if not (language and language_probe_seconds >= own_best):
            detected, already_done = await _detect_track_language(
                wav_path, display_name, endpoint_url, api_key, spans, tmp
            )
            if detected:
                language = detected
                if on_language_detected is not None:
                    on_language_detected(detected, own_best)
            elif not language:
                log.warning(
                    "No language established for %r; its spans will be detected "
                    "individually, which is what short spans get wrong",
                    display_name,
                )
        for idx, (start, end) in enumerate(spans):
            if idx in already_done:
                all_segments.extend(_offset_segments(already_done[idx], start))
                continue
            segment_wav = tmp / f"{wav_path.stem}_{idx}.wav"
            _cut_segment(wav_path, start, end, segment_wav)
            raw_segments = await _transcribe_span_resiliently(
                segment_wav,
                display_name,
                endpoint_url,
                api_key,
                span=(start, end),
                index=idx,
                total_spans=len(spans),
                language=language,
            )
            if raw_segments is None:
                skipped.append((start, end))
                continue
            all_segments.extend(_offset_segments(raw_segments, start))

    if skipped:
        lost = sum(b - a for a, b in skipped)
        share = len(skipped) / len(spans)
        # A couple of spans the server chokes on is a bad clip; a quarter of them
        # is the server being down, and quietly returning three-quarters of a
        # session as if it were whole is the silent-loss failure this pipeline
        # exists to avoid. Fail loudly there and let the GM reprocess.
        if share > _SPAN_MAX_FAILURE_SHARE:
            raise RuntimeError(
                f"Transcription failed for {len(skipped)} of {len(spans)} speech "
                f"spans on {display_name!r} ({share:.0%}) after {_SPAN_ATTEMPTS} "
                f"attempts each. Refusing to build a transcript that is missing "
                f"{lost:.0f}s of speech — check the Whisper service."
            )
        log.warning(
            "VAD track %r: %d of %d span(s) could not be transcribed after "
            "%d attempts — %.1fs of speech is missing from this track "
            "(%.1f%% of the %.1fs selected). Spans: %s",
            display_name,
            len(skipped),
            len(spans),
            _SPAN_ATTEMPTS,
            lost,
            (100 * lost / kept) if kept else 0.0,
            kept,
            ", ".join(f"{a:.1f}-{b:.1f}" for a, b in skipped[:20]),
        )

    return all_segments, total, kept


async def transcribe_session_vad(
    tracks: list[tuple[Path, str]],
    endpoint_url: str,
    api_key: str = "",
    *,
    min_silence_ms: int,
    noise_floor_db: int,
    padding_ms: int = _VAD_PADDING_MS,
    language: str | None = None,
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
    """
    all_segments: list[dict] = []
    original_seconds = 0.0
    kept_seconds = 0.0
    # Everyone at the table speaks the same language, so the first track to
    # establish one settles it for the rest. This matters for the quiet player
    # whose longest span is three seconds: on their own they would be guessed
    # at, which is what produced "Icelandic" and a lost session (#347).
    session_language: str | None = language
    session_probe_seconds = float("inf") if language else 0.0

    def _remember(detected: str, probe_seconds: float) -> None:
        nonlocal session_language, session_probe_seconds
        if probe_seconds > session_probe_seconds:
            session_language, session_probe_seconds = detected, probe_seconds

    for wav_path, display_name in tracks:
        segments, original, kept = await transcribe_track_vad(
            wav_path,
            display_name,
            endpoint_url,
            api_key,
            min_silence_ms=min_silence_ms,
            noise_floor_db=noise_floor_db,
            padding_ms=padding_ms,
            language=session_language,
            language_probe_seconds=session_probe_seconds,
            on_language_detected=_remember,
        )
        all_segments.extend(segments)
        original_seconds += original
        kept_seconds += kept

    log.info(
        "Session VAD transcription complete: %d segments, %.1fs -> %.1fs kept",
        len(all_segments),
        original_seconds,
        kept_seconds,
    )
    return all_segments, original_seconds, kept_seconds


async def transcribe_with_optional_vad(
    tracks: list[tuple[Path, str]],
    endpoint_url: str,
    api_key: str,
    vad_cfg,
    language: str | None = None,
) -> tuple[list[dict], float | None, float | None]:
    """Select the transcribe path based on the VAD config.

    When *vad_cfg* is ``None`` or disabled this is byte-identical to the
    untrimmed behaviour: it calls :func:`transcribe_session` and returns its
    segments unchanged with ``(segments, None, None)`` — no ffmpeg, no cutting,
    no reduction metrics.  When enabled it delegates to
    :func:`transcribe_session_vad` and returns
    ``(segments, original_seconds, kept_seconds)``.
    """
    if vad_cfg is not None and getattr(vad_cfg, "enabled", False):
        return await transcribe_session_vad(
            tracks,
            endpoint_url,
            api_key,
            min_silence_ms=vad_cfg.min_silence_ms,
            noise_floor_db=vad_cfg.noise_floor_db,
            language=language,
        )
    segments = await transcribe_session(tracks, endpoint_url, api_key)
    return segments, None, None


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


def check_tracks_cover_session(
    tracks: list[tuple[Path, str]], duration_seconds: int
) -> None:
    """Raise if any track is materially shorter than the recorded session.

    The cheapest available check, and it runs before a byte reaches the GPU.
    Skipped when *duration_seconds* is unknown or trivially small: manual
    reprocess endpoints pass 0, so re-running an already-suspect recording is
    deliberately allowed as an explicit admin action.
    """
    if duration_seconds <= DURATION_GUARD_MIN_SECONDS:
        return
    for wav, name in tracks:
        track_seconds = _wav_duration_seconds(wav)
        if track_seconds < TRACK_COVERAGE_MIN * duration_seconds:
            raise RuntimeError(
                f"Track for {name!r} covers {track_seconds:.0f}s of a "
                f"{duration_seconds}s recording "
                f"({track_seconds / duration_seconds:.0%}). Per-speaker tracks "
                "must span the whole session — this recording would produce a "
                "scrambled, misattributed transcript. Check the bot's capture "
                "timeline before reprocessing."
            )


def check_transcript_covers_session(
    all_segments: list[dict], duration_seconds: int
) -> None:
    """Raise if the merged timeline covers only a fraction of the session.

    Belt and braces behind :func:`check_tracks_cover_session`: catches the case
    where tracks are the right length but transcription came back covering only
    part of them.
    """
    if duration_seconds <= DURATION_GUARD_MIN_SECONDS or not all_segments:
        return
    last_end = max(s["end"] for s in all_segments)
    if last_end < TRANSCRIPT_COVERAGE_MIN * duration_seconds:
        raise RuntimeError(
            f"Transcript timeline ends at {last_end:.0f}s of a "
            f"{duration_seconds}s recording "
            f"({last_end / duration_seconds:.0%} covered). The per-speaker "
            "tracks are likely not on a shared session clock; refusing to merge."
        )


def merge_attributed_transcript(all_segments: list[dict]) -> str:
    """Merge per-speaker segment lists into a single attributed transcript.

    Segments are sorted by start time.  Output format::

        [00:00:12] Alice: Hello everyone.
        [00:00:15] Bob: Good to see you all.

    *all_segments* is a flat list of segment dicts, each with ``"start"``,
    ``"end"``, ``"text"``, and ``"speaker"`` keys.

    Returns an empty string if *all_segments* is empty.
    """
    if not all_segments:
        return ""

    sorted_segments = sorted(all_segments, key=lambda s: s["start"])
    lines = [
        f"[{_format_timestamp(seg['start'])}] {seg['speaker']}: {seg['text']}"
        for seg in sorted_segments
    ]
    return "\n".join(lines)


def _format_timestamp(seconds: float) -> str:
    """Format *seconds* as HH:MM:SS."""
    total = int(seconds)
    h, remainder = divmod(total, 3600)
    m, s = divmod(remainder, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


# ── Summarisation ─────────────────────────────────────────────────────────────


async def summarise(
    transcript: str,
    campaign_name: str,
    game_system: str | None,
    endpoint_url: str,
    api_key: str = "",
    model: str = "",
    canonical_names: list[dict] | None = None,
    character_map: dict[str, str] | None = None,
    gm_names: list[str] | None = None,
) -> str:
    """Return a summary string for *transcript*.

    Provider is inferred from endpoint_url.
    *character_map* maps player display name → character name.
    *gm_names* is a list of display names belonging to the GM.
    Raises RuntimeError on failure.
    """
    context = campaign_name + (f" ({game_system})" if game_system else "")
    log.info("Summarising %d chars for %r", len(transcript), context)

    prompt = (
        f"Campaign: {context}\n\n"
        f"{_format_canonical_names_context(canonical_names)}"
        f"{_format_character_map_context(character_map)}"
        f"{_format_gm_context(gm_names)}"
        f"Transcript:\n{transcript}\n\n"
        f"Write the session summary now."
    )

    if "anthropic.com" in endpoint_url:
        summary = await _summarise_anthropic(prompt, endpoint_url, api_key, model)
    elif "openai.com" in endpoint_url:
        summary = await _summarise_openai(prompt, endpoint_url, api_key, model)
    elif _is_ollama_url(endpoint_url):
        summary = await _summarise_ollama(prompt, endpoint_url, model)
    else:
        summary = await _summarise_llamacpp(prompt, endpoint_url, api_key, model)

    if not summary:
        raise RuntimeError(
            "LLM returned an empty summary — check the model and endpoint configuration."
        )
    log.info("Summary complete: %d chars", len(summary))
    return summary


def _format_character_map_context(character_map: dict[str, str] | None) -> str:
    """Return player→character name guidance for the summary prompt."""
    if not character_map:
        return ""
    lines = [
        f"- {player} is playing {character}"
        for player, character in character_map.items()
        if player and character
    ]
    if not lines:
        return ""
    return (
        "Player characters in this session:\n"
        + "\n".join(lines)
        + "\n\n"
        + "Use character names (not player names) when referring to player actions in the summary.\n\n"
    )


# ── Highlights / quote board extraction (#116) ────────────────────────────────

_HIGHLIGHTS_SYSTEM_PROMPT = (
    "You extract memorable quotes and key moments from a tabletop RPG session "
    "transcript. The transcript is a list of lines in the exact format "
    "'[HH:MM:SS] Speaker: text'. Respond with JSON ONLY (no prose, no markdown "
    "fences), matching this schema:\n"
    '{"quotes": [{"speaker": "<name>", "quote": "<verbatim line text>", '
    '"timestamp_ref": "[HH:MM:SS]"}], "moments": ["<one-line description>"]}\n'
    "Rules:\n"
    "- Each quote MUST be lifted VERBATIM from a single transcript line: copy the "
    "spoken text exactly, character for character, with no paraphrasing, "
    "rewording, or added punctuation. If you cannot copy it exactly, omit it.\n"
    "- 'speaker' is the attributed name shown before the colon on that line.\n"
    "- 'timestamp_ref' is that line's leading [HH:MM:SS] marker.\n"
    "- Pick the funniest, most dramatic, or most memorable lines.\n"
    "- Return at most the requested number of quotes and 2-3 short 'moments'.\n"
    "- 'moments' are your own brief descriptions of key events (these need not be "
    "verbatim).\n"
    "- If nothing is memorable, return empty lists."
)


def _normalize_for_match(s: str) -> str:
    """Lowercase and collapse all runs of whitespace to a single space.

    Used to compare an LLM-returned quote against the transcript so trivial
    whitespace/case differences don't cause a real quote to be dropped, while a
    hallucinated line still fails the substring check.
    """
    return " ".join(s.split()).lower()


def _parse_highlights_json(raw: str) -> dict:
    """Parse the model's highlights response defensively.

    Delegates to the shared tolerant parser (``llm_service.repair_json_object``),
    which handles markdown fences, surrounding prose, and structural damage such
    as a truncated tail or an extra closing brace. Returns ``{}`` on total parse
    failure — never raises.

    A truncated response is *accepted* here (repaired), because a partial list of
    quotes is still useful and every quote is independently substring-validated
    against the transcript downstream. That is why this caller does not use
    ``strict=True``.

    Both outcomes are logged at WARNING (#279): before this, a parse failure was
    indistinguishable from "the model found nothing memorable", which is how an
    endpoint that silently ignores its JSON grammar went unnoticed for a full
    release cycle. The response itself is never logged — only its size.
    """
    if not raw:
        return {}
    parsed, repaired = repair_json_object(raw)
    if parsed is None:
        log.warning(
            "extract_highlights: response was not parseable as JSON (%d chars) — "
            "this is a parse failure, NOT an empty result",
            len(raw),
        )
        return {}
    if repaired:
        log.warning(
            "extract_highlights: response was structurally invalid (%d chars) and "
            "was recovered by repair; some highlights may have been truncated away",
            len(raw),
        )
    return parsed


async def extract_highlights(
    transcript: str,
    campaign_name: str,
    game_system: str | None,
    endpoint_url: str,
    api_key: str = "",
    model: str = "",
    *,
    max_quotes: int = 5,
) -> list[dict]:
    """Extract validated quotes + key moments from a diarized *transcript*.

    Returns a list of dicts::

        {"kind": "quote"|"moment", "speaker": str|None,
         "text": str, "timestamp_ref": str|None}

    Quotes are validated against the transcript: a quote is dropped unless its
    text (whitespace-normalised, lowercased) is a substring of the transcript
    (whitespace-normalised, lowercased) — this filters LLM hallucinations.
    Moments are free-form and are not substring-checked.

    Never raises: on any LLM or JSON-parse error, returns whatever was validated
    so far (possibly ``[]``). The transcript itself is never logged.
    """
    if max_quotes < 0:
        max_quotes = 0
    context = campaign_name + (f" ({game_system})" if game_system else "")
    prompt = (
        f"Campaign: {context}\n"
        f"Return at most {max_quotes} quotes.\n\n"
        f"Transcript:\n{transcript}\n\n"
        "Extract the quotes and moments now as JSON."
    )

    try:
        raw = await generate_structured_text(
            prompt,
            endpoint_url,
            api_key,
            model,
            system_prompt=_HIGHLIGHTS_SYSTEM_PROMPT,
            json_mode=True,
        )
    except Exception as exc:
        log.warning("extract_highlights: LLM call failed: %s", type(exc).__name__)
        return []

    data = _parse_highlights_json(raw)
    if not data:
        return []

    normalized_transcript = _normalize_for_match(transcript)
    results: list[dict] = []

    raw_quotes = data.get("quotes")
    if isinstance(raw_quotes, list):
        for item in raw_quotes:
            if len(results) >= max_quotes:
                break
            if not isinstance(item, dict):
                continue
            quote_text = item.get("quote")
            if not isinstance(quote_text, str) or not quote_text.strip():
                continue
            # Hallucination filter: the quote must appear verbatim (modulo
            # whitespace/case) in the transcript.
            if _normalize_for_match(quote_text) not in normalized_transcript:
                continue
            speaker = item.get("speaker")
            timestamp_ref = item.get("timestamp_ref")
            results.append(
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

    raw_moments = data.get("moments")
    if isinstance(raw_moments, list):
        for moment in raw_moments:
            if isinstance(moment, str) and moment.strip():
                results.append(
                    {
                        "kind": "moment",
                        "speaker": None,
                        "text": moment.strip(),
                        "timestamp_ref": None,
                    }
                )

    return results


def _format_gm_context(gm_names: list[str] | None) -> str:
    """Return GM speaker guidance for the summary prompt."""
    if not gm_names:
        return ""
    names = ", ".join(gm_names)
    return (
        f"Game Master: {names}\n"
        "When the GM speaks at length (multiple consecutive lines), they are likely describing "
        "the world, an NPC, a location, or revealing lore — treat this as important worldbuilding "
        "and give it prominent coverage in the summary. "
        "The GM may also voice NPCs, so use context to distinguish narration from roleplay.\n\n"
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
    endpoint_url: str,
    api_key: str = "",
    model: str = "",
) -> list[dict]:
    """Phase 1 — extract candidate lore entities from one transcript chunk.

    Returns a list of dicts with 'title', 'entry_type', 'description' keys.
    """
    raw = await generate_structured_text(
        f"Session chunk:\n{chunk}",
        endpoint_url,
        api_key,
        model,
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
        title = (item.get("title") or "").strip()
        entry_type = (item.get("entry_type") or "concept").strip()
        description = (item.get("description") or "").strip()
        if title:
            result.append(
                {"title": title, "entry_type": entry_type, "description": description}
            )
    return result[:_MAX_LORE_EXTRACTS_PER_CHUNK]


async def deduplicate_extracts(
    extracts: list[dict],
    endpoint_url: str,
    api_key: str = "",
    model: str = "",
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
            endpoint_url,
            api_key,
            model,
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
                title = (item.get("title") or "").strip()
                entry_type = (item.get("entry_type") or "concept").strip()
                description = (item.get("description") or "").strip()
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
    endpoint_url: str,
    api_key: str = "",
    model: str = "",
) -> list[dict]:
    """Phase 4 — match candidates for one category against existing lore.

    *candidates*: list of {title, entry_type, description}
    *existing_entries*: list of {id, title, body} for existing approved entries

    Returns a list of proposal dicts with entry_type, title, body,
    proposed_for_entry_id (uuid str or None).
    """
    if not candidates:
        return []

    prompt = (
        "Candidates:\n"
        + json.dumps(candidates, ensure_ascii=False)
        + "\n\nExisting wiki entries:\n"
        + json.dumps(existing_entries, ensure_ascii=False)
    )
    raw = await generate_structured_text(
        prompt,
        endpoint_url,
        api_key,
        model,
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
        title = (item.get("title") or "").strip()
        body = (item.get("body") or "").strip()
        if not title or not body:
            continue
        result.append(
            {
                "entry_type": (item.get("entry_type") or "concept").strip(),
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
    endpoint_url: str,
    api_key: str = "",
    model: str = "",
) -> str:
    """Merge new session-extracted content into an existing wiki entry body.

    Calls the LLM to incorporate genuinely new information, skip duplicates,
    and produce a coherent result in the same voice as the existing entry.
    Falls back to a simple append if the LLM call fails.
    """
    prompt = (
        f"Entry title: {entry_title}\n\n"
        f"Existing entry:\n{existing_body}\n\n"
        f"New addition from latest session:\n{new_content}"
    )
    try:
        merged = await generate_structured_text(
            prompt,
            endpoint_url,
            api_key,
            model,
            system_prompt=_LORE_MERGE_SYSTEM_PROMPT,
            json_mode=False,
            max_tokens=2048,
        )
        merged = merged.strip()
        if merged:
            return merged
    except Exception:
        log.warning(
            "merge_lore_entry_body LLM call failed for %r; falling back to append",
            entry_title,
        )
    # Fallback: plain append.
    return existing_body + "\n\n" + new_content


async def rephrase_lore_entry_body(
    current_body: str,
    entry_title: str,
    endpoint_url: str,
    api_key: str = "",
    model: str = "",
    *,
    directives: str | None = None,
    feedback: str | None = None,
) -> str:
    """Rephrase / clean up a wiki entry body without changing its meaning.

    `directives` is the GM's intent for the first pass ("tighten the prose").
    `feedback` is the GM's response to the previous draft on iteration turns.
    Raises RuntimeError if the LLM returns an empty result — unlike the merge
    function there is no sensible silent fallback for a rephrase pass.
    """
    sections = [f"Entry title: {entry_title}", f"Current body:\n{current_body}"]
    if directives and directives.strip():
        sections.append(f"Directives:\n{directives.strip()}")
    if feedback and feedback.strip():
        sections.append(f"Reviewer feedback on previous draft:\n{feedback.strip()}")
    prompt = "\n\n".join(sections)

    rewritten = await generate_structured_text(
        prompt,
        endpoint_url,
        api_key,
        model,
        system_prompt=_LORE_REPHRASE_SYSTEM_PROMPT,
        json_mode=False,
        # No cap: local reasoning models may consume the budget on
        # chain-of-thought before producing visible output, which surfaces as
        # finish_reason='length' with empty content.
        max_tokens=None,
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
    endpoint_url: str,
    api_key: str = "",
    model: str = "",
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
        f"Current body:\n{current_body}",
    ]
    if directives and directives.strip():
        sections.append(f"Directives:\n{directives.strip()}")
    prompt = "\n\n".join(sections)

    expanded = await generate_structured_text(
        prompt,
        endpoint_url,
        api_key,
        model,
        system_prompt=_BACKSTORY_EXPAND_SYSTEM_PROMPT,
        json_mode=False,
        # No cap — reasoning models may burn budget before visible output.
        max_tokens=None,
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
    endpoint_url: str,
    api_key: str = "",
    model: str = "",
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
        f"Existing entry body:\n{existing_body or '(empty)'}",
    ]
    if new_material and new_material.strip():
        sections.append(f"New material captured this session:\n{new_material.strip()}")
    prompt = "\n\n".join(sections)

    promoted = await generate_structured_text(
        prompt,
        endpoint_url,
        api_key,
        model,
        system_prompt=_LORE_PROMOTE_SYSTEM_PROMPT,
        json_mode=False,
        # No cap — reasoning models may burn budget before visible output.
        max_tokens=None,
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
    endpoint_url: str,
    api_key: str = "",
    model: str = "",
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
        endpoint_url,
        api_key,
        model,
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


def _render_stat_value(value) -> str:
    """Render a validated stat value as a display string for markdown / infobox."""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return str(value)


def _describe_schema_fields(section: dict) -> str:
    """Render a schema section's fields into a prompt-friendly bullet list.

    Emits one line per field — ``key — Label [type] (constraints)`` — grouped
    under each group's label, so the model knows exactly which keys, types, and
    constraints are allowed.
    """
    lines: list[str] = []
    for group in section.get("groups", []):
        group_label = group.get("label") or group.get("key") or ""
        if group_label:
            lines.append(f"{group_label}:")
        for field in group.get("fields", []):
            key = field.get("key")
            if not key:
                continue
            label = field.get("label") or key
            ftype = field.get("type") or "str"
            constraints: list[str] = []
            if ftype == "int":
                if field.get("min") is not None:
                    constraints.append(f"min {field['min']}")
                if field.get("max") is not None:
                    constraints.append(f"max {field['max']}")
            elif ftype == "enum":
                choices = field.get("choices") or []
                if choices:
                    constraints.append("one of: " + ", ".join(str(c) for c in choices))
            suffix = f" ({'; '.join(constraints)})" if constraints else ""
            lines.append(f"  - {key} — {label} [{ftype}]{suffix}")
    return "\n".join(lines)


def _sidebar_rows_from_values(section: dict, values: dict) -> list[dict]:
    """Derive human-readable {label, value} infobox rows from validated values.

    Walks the schema section in declared field order so the infobox reads
    naturally, using the schema's own labels. Skips omitted/None fields. This is
    the single source that keeps the infobox coherent with the structured
    ``values`` (the caller stamps per-row visibility).
    """
    rows: list[dict] = []
    for group in section.get("groups", []):
        for field in group.get("fields", []):
            key = field.get("key")
            if key not in values or values[key] is None:
                continue
            rows.append(
                {
                    "label": field.get("label") or key,
                    "value": _render_stat_value(values[key]),
                }
            )
    return rows


def _markdown_statblock_from_values(section: dict, values: dict) -> str:
    """Render a deterministic markdown stat block from validated values.

    Groups rows under their schema group labels. Derived from the same validated
    ``values`` as the infobox rows, so the body and the structured data agree.
    """
    parts: list[str] = ["## Stat Block"]
    for group in section.get("groups", []):
        rendered: list[str] = []
        for field in group.get("fields", []):
            key = field.get("key")
            if key not in values or values[key] is None:
                continue
            label = field.get("label") or key
            rendered.append(f"- **{label}:** {_render_stat_value(values[key])}")
        if not rendered:
            continue
        parts.append(f"### {group.get('label') or group.get('key') or 'Stats'}")
        parts.extend(rendered)
    return "\n".join(parts)


async def generate_lore_entry_statblock_targeted(
    current_body: str,
    title: str,
    entry_type: str,
    definition: dict,
    system_context: str | None,
    directives: str | None,
    endpoint_url: str,
    api_key: str = "",
    model: str = "",
) -> dict:
    """Schema-targeted stat-block generation (#142).

    Given the linked game system's schema ``definition`` (which must cover
    ``entry_type``), ask the LLM for a JSON ``values`` object keyed by the
    schema's field keys, validate it against the schema, and retry ONCE with the
    validation error appended as guidance. On persistent failure — validation
    still fails after the retry, an unparseable response, or a transport error —
    fall back to #130's free-form :func:`generate_lore_entry_statblock`
    unchanged.

    Returns one of:

    * schema-targeted success::

        {"values": {...}, "sidebar_fields": [{"label", "value"}, ...], "markdown": str}

      where ``sidebar_fields`` and ``markdown`` are DERIVED from the validated
      ``values`` (using the schema's labels), so the infobox, the body, and the
      structured envelope all agree.

    * fallback (free-form, #130): ``{"markdown": str, "sidebar_fields": [...]}``
      with NO ``values`` key — the caller uses the presence of ``values`` to
      decide whether to stage a structured ``stats`` envelope.
    """
    from app.services import game_system_service

    section = definition.get(entry_type) if isinstance(definition, dict) else None
    if section is None:
        # Caller should have confirmed coverage; be defensive and fall back.
        return await generate_lore_entry_statblock(
            current_body,
            title,
            entry_type,
            system_context,
            directives,
            endpoint_url,
            api_key,
            model,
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
        "Stat fields to fill (use these keys exactly):\n"
        + _describe_schema_fields(section)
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
                endpoint_url,
                api_key,
                model,
                system_prompt=_STATBLOCK_SCHEMA_SYSTEM_PROMPT,
                json_mode=True,
                max_tokens=None,
            )
            data = extract_json_object(raw)
            candidate = data.get("values")
            if not isinstance(candidate, dict) or not candidate:
                raise ValueError("Response must contain a non-empty 'values' object")
            # Raises ValueError on any type/constraint/unknown-field violation.
            game_system_service.validate_stats_values(definition, entry_type, candidate)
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
            endpoint_url,
            api_key,
            model,
        )

    return {
        "values": values,
        "sidebar_fields": _sidebar_rows_from_values(section, values),
        "markdown": _markdown_statblock_from_values(section, values),
    }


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
    definition: dict,
    system_context: str | None,
    directives: str | None,
    endpoint_url: str,
    api_key: str = "",
    model: str = "",
) -> dict:
    """MAP an entry's existing free-form data into schema-valid stat ``values`` (#145).

    Unlike :func:`generate_lore_entry_statblock_targeted`, this never invents a
    character and never falls back to free-form generation — it translates only
    what is already present in *current_body* + *sidebar_fields* into the target
    schema's fields, validates against the schema, and retries ONCE with the
    validation error as guidance. On a persistent bad shape / validation failure
    it raises ``ValueError`` (the caller fails the draft); transport errors from
    the LLM propagate unchanged (also failing the draft).

    Returns ``{"values": {...}, "notes": [{"key", "confidence", "source"}, ...]}``
    where ``notes`` is review-only per-field provenance. Raises ``ValueError`` if
    *definition* does not cover *entry_type* or nothing in the source maps to any
    schema field.
    """
    from app.services import game_system_service

    section = definition.get(entry_type) if isinstance(definition, dict) else None
    if section is None:
        raise ValueError(
            f"The linked stat schema has no fields for '{entry_type}' entries"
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
        "exactly):\n" + _describe_schema_fields(section)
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
            endpoint_url,
            api_key,
            model,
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
            game_system_service.validate_stats_values(definition, entry_type, candidate)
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


async def generate_name_options(
    *,
    category: str,
    prompt: str | None,
    campaign_name: str,
    game_system: str | None,
    endpoint_url: str,
    api_key: str = "",
    model: str = "",
    count: int = 6,
    system_key: str | None = None,
) -> list[dict]:
    """Generate candidate names with descriptions for a session-scoped concept.

    Returns a list of dicts with 'name' and 'description' keys.
    If prompt is empty/None, the LLM generates random appropriate names.

    *system_key* is the linked GameSystem's `key` (e.g. "pf2e") when the
    campaign is linked to a registry system, else None. When set and an
    override exists in `_NAME_CATEGORY_DESCRIPTION_HINTS_BY_SYSTEM` for the
    requested category, that system-specific hint is used instead of the
    generic one. Defaults to None, preserving today's generic behaviour for
    free-form campaigns.
    """
    category_key = category.strip().lower()
    system_hints = _NAME_CATEGORY_DESCRIPTION_HINTS_BY_SYSTEM.get(system_key or "", {})
    description_hint = system_hints.get(
        category_key
    ) or _NAME_CATEGORY_DESCRIPTION_HINTS.get(
        category_key,
        "Include a 1-2 sentence flavour description appropriate to the category.",
    )
    context = campaign_name + (f" ({game_system})" if game_system else "")
    prompt_line = (
        f"Describe what needs a name: {prompt.strip()}\n"
        if prompt and prompt.strip()
        else "Generate random, evocative fantasy names appropriate for this category.\n"
    )
    raw = await generate_structured_text(
        (
            f"Campaign: {context}\n"
            f"Category: {category_key}\n"
            + prompt_line
            + f"Description guidance: {description_hint}\n"
            f"Return {count} distinct options."
        ),
        endpoint_url,
        api_key,
        model,
        system_prompt=_NAME_GENERATOR_SYSTEM_PROMPT,
        max_tokens=None,
    )
    payload = extract_json_object(raw)
    raw_options = payload.get("options")
    if not isinstance(raw_options, list):
        raise RuntimeError("LLM did not return a valid options list.")

    unique_options: list[dict] = []
    seen: set[str] = set()
    for value in raw_options:
        # Accept both legacy plain strings and new {name, description} dicts.
        if isinstance(value, str):
            name = value.strip()
            description = ""
        elif isinstance(value, dict):
            name = (value.get("name") or "").strip()
            description = (value.get("description") or "").strip()
        else:
            continue
        key = name.lower()
        if not name or key in seen:
            continue
        unique_options.append({"name": name, "description": description})
        seen.add(key)
        if len(unique_options) >= count:
            break

    if len(unique_options) < 2:
        raise RuntimeError("LLM returned too few usable name options.")
    return unique_options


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
    endpoint_url: str,
    api_key: str = "",
    model: str = "",
    *,
    count: int = 3,
) -> list[dict]:
    """Generate candidate next-session titles with descriptions from *context*.

    ``context`` is a pre-built plain-text string describing whatever "story so
    far" is relevant to the caller (e.g. campaign summary + storyline + recent
    session summaries for #23; a single previous session's summary for the
    future per-occurrence flow in #191). This function does not gather or
    shape that context itself — callers own that.

    Returns a list of ``{"title": ..., "description": ...}`` dicts, deduped by
    title (case-insensitive) and capped at ``count``. Accepts both
    plain-string and ``{title, description}`` items from the model, like
    ``generate_name_options``.

    Defensive by design: returns ``[]`` on any LLM call failure, malformed
    JSON, or empty result — never raises. Both the #23 background task and
    #191's future endpoint want graceful degradation rather than a crash.
    Neither the context nor the generated titles are logged — only counts.
    """
    if count < 1:
        count = 1

    prompt = (
        f"Campaign context:\n{context}\n\n"
        f"Suggest {count} distinct next-session titles as JSON now."
    )

    try:
        raw = await generate_structured_text(
            prompt,
            endpoint_url,
            api_key,
            model,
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
            title = (value.get("title") or "").strip()
            description = (value.get("description") or "").strip()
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


async def _summarise_llamacpp(
    prompt: str, base_url: str, api_key: str, model: str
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
            {"role": "system", "content": _SUMMARISE_SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
    }
    async with httpx.AsyncClient(timeout=_LLM_TIMEOUT) as client:
        resp = await client.post(url, headers=headers, json=body)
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
    return content.strip()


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
        raise RuntimeError(
            f"Anthropic API returned {resp.status_code}: {resp.text[:200]}"
        )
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
    lore_entries: list[dict] | None = None,
) -> str:
    """Answer *question* using session summaries and optionally lore entries as context.

    Each item in session_summaries must have "title" and "summary" keys.
    Each item in lore_entries must have "type", "title", and "body" keys.
    Raises RuntimeError on LLM failure.
    """
    context_lines = []
    for i, s in enumerate(session_summaries, 1):
        title = s.get("title") or f"Session {i}"
        context_lines.append(f"--- {title} ---\n{s['summary']}")
    context = "\n\n".join(context_lines)

    prompt_parts = [f"Campaign: {campaign_name}\n\nSession summaries:\n{context}"]

    if lore_entries:
        lore_lines = []
        for e in lore_entries:
            lore_lines.append(f"[{e['type'].upper()}] {e['title']}\n{e['body']}")
        prompt_parts.append("Campaign wiki:\n" + "\n\n".join(lore_lines))

    prompt_parts.append(f"Question: {question}\n\nAnswer:")
    prompt = "\n\n".join(prompt_parts)

    log.info(
        "Answering question for %r using %d sessions and %d lore entries",
        campaign_name,
        len(session_summaries),
        len(lore_entries) if lore_entries else 0,
    )

    if "anthropic.com" in endpoint_url:
        answer = await _qa_anthropic(prompt, endpoint_url, api_key, model)
    elif "openai.com" in endpoint_url:
        answer = await _qa_openai(prompt, endpoint_url, api_key, model)
    elif _is_ollama_url(endpoint_url):
        answer = await _qa_ollama(prompt, endpoint_url, model)
    else:
        answer = await _qa_llamacpp(prompt, endpoint_url, api_key, model)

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


async def _qa_llamacpp(prompt: str, base_url: str, api_key: str, model: str) -> str:
    if not model:
        raise RuntimeError(
            "LLM model name is required for llama.cpp — set it in Admin → Bot Settings."
        )
    url = f"{base_url.rstrip('/')}/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": _QA_SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
    }
    async with httpx.AsyncClient(timeout=_LLM_TIMEOUT) as client:
        resp = await client.post(url, headers=headers, json=body)
    if resp.status_code != 200:
        raise RuntimeError(f"llama.cpp returned {resp.status_code}: {resp.text[:200]}")
    choices = resp.json().get("choices", [])
    if not choices:
        raise RuntimeError("llama.cpp returned no choices")
    return choices[0]["message"]["content"].strip()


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
        raise RuntimeError(
            f"Anthropic API returned {resp.status_code}: {resp.text[:200]}"
        )
    content = resp.json().get("content", [])
    return "".join(
        block.get("text", "") for block in content if block.get("type") == "text"
    ).strip()


async def _qa_openai(prompt: str, endpoint_url: str, api_key: str, model: str) -> str:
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


# ── Connection tests ───────────────────────────────────────────────────────────


async def test_llm(endpoint_url: str, api_key: str = "", model: str = "") -> str:
    """Send a minimal prompt to the LLM and return the response text.

    Uses the same provider detection logic as summarise().
    Raises RuntimeError on failure.
    """
    prompt = "Reply with the single word: OK"
    if "anthropic.com" in endpoint_url:
        return await _test_llm_anthropic(prompt, endpoint_url, api_key, model)
    elif "openai.com" in endpoint_url:
        return await _test_llm_openai(prompt, endpoint_url, api_key, model)
    elif _is_ollama_url(endpoint_url):
        return await _test_llm_ollama(prompt, endpoint_url, model)
    else:
        return await _test_llm_llamacpp(prompt, endpoint_url, api_key, model)


async def _test_llm_ollama(prompt: str, base_url: str, model: str) -> str:
    url = f"{base_url.rstrip('/')}/api/generate"
    body = {"model": model or "llama3", "prompt": prompt, "stream": False}
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(url, json=body)
    if resp.status_code != 200:
        raise RuntimeError(f"Ollama returned {resp.status_code}: {resp.text[:200]}")
    return resp.json().get("response", "").strip()


async def _test_llm_llamacpp(
    prompt: str, base_url: str, api_key: str, model: str
) -> str:
    if not model:
        raise RuntimeError(
            "LLM model name is required for llama.cpp — set it in Admin → Bot Settings."
        )
    url = f"{base_url.rstrip('/')}/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 16,
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(url, headers=headers, json=body)
    if resp.status_code != 200:
        raise RuntimeError(f"llama.cpp returned {resp.status_code}: {resp.text[:200]}")
    choices = resp.json().get("choices", [])
    if not choices:
        raise RuntimeError("llama.cpp returned no choices")
    return choices[0]["message"]["content"].strip()


async def _test_llm_anthropic(
    prompt: str, endpoint_url: str, api_key: str, model: str
) -> str:
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body = {
        "model": model or "claude-haiku-4-5-20251001",
        "max_tokens": 16,
        "messages": [{"role": "user", "content": prompt}],
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(endpoint_url, headers=headers, json=body)
    if resp.status_code != 200:
        raise RuntimeError(
            f"Anthropic API returned {resp.status_code}: {resp.text[:200]}"
        )
    content = resp.json().get("content", [])
    return "".join(
        block.get("text", "") for block in content if block.get("type") == "text"
    ).strip()


async def _test_llm_openai(
    prompt: str, endpoint_url: str, api_key: str, model: str
) -> str:
    headers = {"Authorization": f"Bearer {api_key}"}
    body = {
        "model": model or "gpt-4o-mini",
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 16,
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(endpoint_url, headers=headers, json=body)
    if resp.status_code != 200:
        raise RuntimeError(f"OpenAI API returned {resp.status_code}: {resp.text[:200]}")
    choices = resp.json().get("choices", [])
    if not choices:
        raise RuntimeError("OpenAI returned no choices")
    return choices[0]["message"]["content"].strip()
