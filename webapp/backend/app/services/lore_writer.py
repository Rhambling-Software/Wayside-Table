"""What the language model writes for wiki pages, stat blocks and titles.

Part of what was one file, ``audio_service.py`` (#1669).
"""

import json
import logging

from app.providers.llm import LLMConfig
from app.services import pronoun_context
from app.services.llm_service import extract_json_object, generate_structured_text


log = logging.getLogger(__name__)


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


def _reply_text(value) -> str:
    """One text value out of a model's answer: ``""`` for null or anything that
    is not text, so an odd answer never fails the call it came from (#1628)."""
    return value.strip() if isinstance(value, str) else ""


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
    except Exception as exc:
        log.warning(
            "Lore dedup call failed (%s); merging by title only", type(exc).__name__
        )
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
