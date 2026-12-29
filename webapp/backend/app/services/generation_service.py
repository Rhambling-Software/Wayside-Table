"""GM Workbench tool registry + generic generation engine (#136).

The single extension point for the GM Workbench. Every workbench tool is one
``ToolDef`` entry in :data:`GENERATOR_TOOLS`. The HTTP endpoint
(``POST /api/campaigns/{campaign_id}/workbench/{tool_id}/generate``) and the
async Celery worker (``wiki_tasks.run_workbench_generation``) both drive
tools through :func:`run_tool` without knowing *which* tool they are running —
so **adding a tool = adding one registry entry** (its input model, system
prompt, context builders, and prompt/parse callables), never touching the
endpoint.

A ``ToolDef`` is executed one of two ways:

* **generic** — the default. :func:`run_tool` builds the declared context
  blocks, calls ``build_prompt(params, context)`` for the user prompt, sends it
  through :func:`llm_service.generate_structured_text` (with ``json_mode`` from
  the tool), then shapes the raw model output via ``parse_output(raw)``. This is
  the path the six follow-on tools (#141/#144/#147/#149/#155/#158) use.
* **custom runner** — a tool may set ``runner`` to an ``async`` callable that
  takes ``(db, campaign, params, llm_cfg)`` and returns a :class:`ToolResult`.
  The ``names`` tool uses this to draw from the built-in generator
  (:mod:`app.names`), which calls no model.

The registry is handed a *resolved* LLM config per request (``llm_cfg``) rather
than reading it itself, which localises the future move to per-campaign config /
quotas to the callers. Token usage is captured into :class:`ToolResult` when the
transport surfaces it (it does not today), so it can flow into
``GenerationResult.token_usage`` without further plumbing.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, replace
from typing import Awaitable, Callable

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import inspect as sa_inspect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.campaign import Campaign
from app.services import (
    ai_use,
    game_system_service,
    lore_writer,
    pronoun_context,
    usage_service,
)
from app.services.llm_service import (
    extract_json_object,
    generate_structured_text,
)
from app.services.llm_service import truncate as llm_truncate
from app.services.llm_service import truncate_keeping_ends as llm_truncate_keeping_ends
from app.services.session_label import display_title

# Defaults for the context builders — how much campaign material to fold into a
# prompt before it gets unwieldy for a local model. Tuned conservatively; a tool
# can pass its own limit.
_DEFAULT_LORE_LIMIT = 40
_DEFAULT_LORE_BODY_CHARS = 400
_DEFAULT_RECENT_SESSIONS = 3

# Recent-session summaries are budgeted per position, not with one flat cap
# (#271). A single 800-char cap meant the prep sheet saw roughly the first
# paragraph of the previous session — real summaries on a live instance run
# 1700-2900 chars — so it drafted prep from the opening scene and never saw
# where the party actually ended up.
#
# The most recent session gets a near-full budget because "what happened last
# time" is the whole point of a prep sheet; older sessions only need to supply
# the gist. Kept bounded rather than unlimited because prompt size is not free:
# oversized prompts are what drive the endpoint to emit malformed JSON (#279).
# Worst case here is 3000 + 2×1000 = 5000 chars (~1.2k tokens) of recent-session
# context, against the ~33k-token prompt that provoked #279.
_RECENT_SUMMARY_CHARS_LATEST = 3000
_RECENT_SUMMARY_CHARS_OLDER = 1000


# ── Context builders ──────────────────────────────────────────────────────────
#
# A context builder turns campaign state into a plain-text block for a prompt.
# The generic executor treats every declared builder uniformly as
# ``async (db, campaign, params) -> str`` and joins the non-empty blocks.
# ``campaign_context`` matches that shape directly (ignoring ``params``); the
# richer builders below take extra keyword options, so a tool that needs one
# wires it in with a tiny wrapper. Because the builder receives the validated
# ``params``, a wrapper can fold *request-specific* material into the prompt —
# e.g. the read-aloud tool (#141) renders only the picked lore entry::
#
#     context_builders=(campaign_context,
#                       lambda db, c, p: lore_context(db, c.id, category="npc"))


# Both helpers now live in llm_service, the lowest layer, because #340 needed
# them in ask_service too and importing upward from there would be circular.
_truncate = llm_truncate
_truncate_keeping_ends = llm_truncate_keeping_ends


async def campaign_context(
    db: AsyncSession, campaign: Campaign | None, params: dict | None = None
) -> str:
    """Campaign name + resolved game-system context.

    Incorporates #137: the game-system line comes from
    ``game_system_service.resolve_system_prompt_context`` — the linked system's
    ``prompt_hint``/``short_name`` for a linked campaign, or the raw free-text
    ``game_system`` column for an unlinked one (byte-identical to legacy).

    ``params`` is part of the uniform context-builder contract and unused here.
    """
    if campaign is None:
        return ""
    lines = [f"Campaign: {campaign.name}"]
    system_context = await game_system_service.resolve_system_prompt_context(
        db, campaign
    )
    if system_context:
        lines.append(f"Game system: {system_context}")
    return "\n".join(lines)


async def lore_context(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    entry_ids: list[uuid.UUID] | None = None,
    category: str | None = None,
    limit: int = _DEFAULT_LORE_LIMIT,
) -> str:
    """Return a text block of the campaign's approved wiki entries.

    Reuses ``lore_service.list_lore_entries`` (approved, non-proposed entries).
    ``entry_ids`` narrows to specific entries; ``category`` narrows to a single
    ``LoreType`` value; ``limit`` caps how many entries are rendered.
    """
    from app.services import lore_service

    entries = await lore_service.list_lore_entries(db, campaign_id, entry_type=category)
    if entry_ids is not None:
        wanted = set(entry_ids)
        entries = [e for e in entries if e.id in wanted]
    if not entries:
        return ""
    lines = []
    for entry in entries[:limit]:
        entry_type = (
            entry.entry_type.value
            if hasattr(entry.entry_type, "value")
            else str(entry.entry_type)
        )
        # The page's own pronouns beside its name (#999). These are the GM's
        # tools and read each page as the GM does, so every page's are given,
        # like its text; a page with none set adds nothing.
        pronouns = pronoun_context.pronoun_text(entry.pronouns)
        lines.append(
            f"- [{entry_type}] {entry.title}"
            + (f" ({pronouns})" if pronouns else "")
            + f": {_truncate(entry.body, _DEFAULT_LORE_BODY_CHARS)}"
        )
    return "Existing wiki entries:\n" + "\n".join(lines)


async def threads_context(db: AsyncSession, campaign_id: uuid.UUID) -> str:
    """Return a text block of the campaign's open quests (lane 8 PR 4: quests
    are pages now, not ``plot_threads`` rows). ``quest_service`` does the one
    raw read of a page's body this needs, rendered for the GM."""
    from app.services import quest_service

    return await quest_service.gm_open_quests_context(
        db, campaign_id, body_chars=_DEFAULT_LORE_BODY_CHARS
    )


async def arcs_context(db: AsyncSession, campaign_id: uuid.UUID) -> str:
    """Return a text block of the campaign's existing named story arcs (a
    deleted one is not an arc the campaign has)."""
    from app.models.campaign_arc import CampaignArc

    result = await db.execute(
        select(CampaignArc)
        .where(CampaignArc.campaign_id == campaign_id, CampaignArc.deleted_at.is_(None))
        .order_by(CampaignArc.sort_order, CampaignArc.created_at)
    )
    arcs = list(result.scalars().all())
    if not arcs:
        return ""
    lines = []
    for arc in arcs:
        status = arc.status.value if hasattr(arc.status, "value") else str(arc.status)
        line = f"- [{status}] {arc.title}"
        if arc.notes:
            line += f": {_truncate(arc.notes, _DEFAULT_LORE_BODY_CHARS)}"
        lines.append(line)
    return "Existing story arcs:\n" + "\n".join(lines)


async def recent_sessions_context(
    db: AsyncSession, campaign_id: uuid.UUID, *, n: int = _DEFAULT_RECENT_SESSIONS
) -> str:
    """Return a text block summarising the *n* most recent summarised sessions."""
    from app.models.session import Session

    result = await db.execute(
        select(Session)
        .where(
            Session.campaign_id == campaign_id,
            Session.summary.isnot(None),
        )
        .order_by(Session.confirmed_time.desc().nullslast(), Session.created_at.desc())
        .limit(max(1, n))
    )
    sessions = list(result.scalars().all())
    if not sessions:
        return ""
    lines = []
    for position, session in enumerate(sessions):
        title = display_title(session)
        # sessions is ordered newest-first, so position 0 is the session the
        # group just played — the one a prep sheet is actually reasoning from.
        if position == 0:
            body = _truncate_keeping_ends(session.summary, _RECENT_SUMMARY_CHARS_LATEST)
        else:
            body = _truncate(session.summary, _RECENT_SUMMARY_CHARS_OLDER)
        lines.append(f"- {title}: {body}")
    return "Recent sessions:\n" + "\n".join(lines)


# ── Tool registry types ───────────────────────────────────────────────────────

ContextBuilder = Callable[[AsyncSession, "Campaign | None", dict], Awaitable[str]]


@dataclass
class ToolResult:
    """The structured output of one tool run (plus optional provider usage)."""

    output: dict
    token_usage: dict | None = None


# A custom runner fully owns a tool's execution given the resolved context.
ToolRunner = Callable[
    [AsyncSession, "Campaign | None", dict, object], Awaitable[ToolResult]
]


@dataclass(frozen=True)
class ToolDef:
    """One GM Workbench generator, declared entirely in data.

    ``input_model``       Pydantic model validating the tool's params (the
                          endpoint 422s a body that fails it).
    ``system_prompt``     the system prompt — a plain string, or a callable
                          ``params -> str`` for prompts that vary by input.
    ``context_builders``  uniform ``async (db, campaign, params) -> str`` builders
                          whose non-empty blocks are joined into the prompt
                          context. ``params`` is the validated tool input, so a
                          builder can fold request-specific material in.
    ``build_prompt``      ``(params, context_text) -> str`` for the user prompt
                          (generic path only). Defaults to just the context.
    ``parse_output``      ``raw_text -> dict`` shaping the model output (generic
                          path only). Defaults to ``extract_json_object``.
    ``runner``            optional custom executor; when set, the generic
                          build/transport/parse path is bypassed entirely.
    ``sync_allowed``      True → safe to run inline in the request (fast,
                          small-JSON tools). False → must be queued to Celery
                          (anything that can exceed a few seconds on local Ollama).
    ``prefetchable``      True → eligible for background pre-generation caching.
    ``json_mode``         request JSON output from the transport.
    ``pool_field``        for prefetchable "instant" tools: the name of the list
                          field in the tool's output that holds individually
                          drawable items (e.g. ``"npcs"``). A background task
                          runs the tool and pushes each item into a Redis pool;
                          the draw endpoint pops one with no visible LLM wait.
    """

    tool_id: str
    input_model: type[BaseModel]
    system_prompt: str | Callable[[dict], str]
    context_builders: tuple[ContextBuilder, ...] = ()
    build_prompt: Callable[[dict, str], str] | None = None
    parse_output: Callable[[str], dict] | None = None
    runner: ToolRunner | None = None
    sync_allowed: bool = False
    prefetchable: bool = False
    json_mode: bool = True
    pool_field: str | None = None
    # The list a run is useless without (#1695). None: any words will do.
    result_field: str | None = None
    # False for a tool that never calls a model (names, #1257): its route does
    # not ask for an LLM endpoint.
    needs_llm: bool = True
    # The JSON the tool answers with (lane 6), passed to the transport as
    # ``json_schema``: a decoding grammar on llama.cpp and Ollama, so a small
    # local model can't answer with prose, and what the e2e fake AI answers
    # from. Strict-mode shaped (closed objects, every property required). The
    # parsers stay tolerant; a provider that ignores the schema still works.
    output_schema: dict | None = None


# ── Generic execution ─────────────────────────────────────────────────────────


async def build_context(
    db: AsyncSession, tool: ToolDef, campaign: Campaign | None, params: dict
) -> str:
    """Run the tool's declared context builders and join the non-empty blocks.

    ``params`` (the validated tool input) is passed to every builder so a
    builder can incorporate request-specific material — e.g. only the lore entry
    the caller picked.
    """
    blocks: list[str] = []
    for builder in tool.context_builders:
        block = await builder(db, campaign, params)
        if block:
            blocks.append(block)
    return "\n\n".join(blocks)


NOTHING_USABLE = "The AI's answer had nothing Wayside Table could use. Try again."

#: How a model says no in place of the JSON it was asked for.
_REFUSAL = re.compile(
    r"\s*(?:i['’]?m (?:sorry|unable)|i am (?:sorry|unable)|sorry\b|i can(?:no|['’])t\b"
    r"|as an ai\b)",
    re.IGNORECASE,
)


def _has_result(tool: ToolDef, output: dict) -> bool:
    """Whether *output* holds what the tool is for: its list, or any words."""
    if tool.result_field is not None:
        return bool(output.get(tool.result_field))
    return any(isinstance(v, (str, list)) and v for v in output.values())


def feature_of(tool_id: str) -> ai_use.Feature:
    """What a tool's use of the AI is called (#1147)."""
    from app.services.prep_service import PLAN_TOOL_ID

    return "workbench.plan" if tool_id == PLAN_TOOL_ID else "workbench"


async def run_tool(
    db: AsyncSession,
    tool: ToolDef,
    campaign: Campaign | None,
    params: dict,
    llm_cfg,
    *,
    feature: ai_use.Feature | None = None,
) -> ToolResult:
    """Execute *tool* against *params* using the resolved *llm_cfg*.

    Pure execution — no persistence. Reused by the sync endpoint, the async
    Celery worker, and the legacy name endpoints. A tool with a ``runner`` uses
    it; otherwise the generic build-context → prompt → transport → parse path
    runs. ``params`` is assumed already validated against ``tool.input_model``.
    """
    if tool.runner is not None:
        return await tool.runner(db, campaign, params, llm_cfg)

    context_text = await build_context(db, tool, campaign, params)
    # Whose pronouns the model is told (#1378): the campaign's characters and
    # players, and the wiki's people the context or the GM's own words name.
    # Table-wide pages only, as everywhere else; never the reason a run fails.
    asked = " ".join(str(v) for v in params.values() if isinstance(v, str))
    pronoun_notes = await pronoun_context.notes(
        db,
        getattr(campaign, "id", None),
        world_text=f"{context_text}\n{asked}",
        context=f"workbench tool={tool.tool_id}",
    )
    if pronoun_notes:
        context_text = pronoun_notes.rstrip() + ("\n\n" + context_text).rstrip()
    system_prompt = (
        tool.system_prompt(params)
        if callable(tool.system_prompt)
        else tool.system_prompt
    )
    user_prompt = (
        tool.build_prompt(params, context_text)
        if tool.build_prompt is not None
        else context_text
    )
    async with usage_service.recorded(
        getattr(campaign, "id", None), feature or feature_of(tool.tool_id), llm_cfg
    ):
        raw = await generate_structured_text(
            user_prompt,
            llm_cfg,
            system_prompt=system_prompt,
            json_mode=tool.json_mode,
            json_schema=tool.output_schema,
        )
    output = (
        tool.parse_output(raw)
        if tool.parse_output is not None
        else extract_json_object(raw)
    )
    if not _has_result(tool, output) or _REFUSAL.match(raw or ""):
        # A refusal or nonsense: a failed run offers another try, where an
        # empty table or parcel marked ready does not (#1695).
        raise RuntimeError(NOTHING_USABLE)
    return ToolResult(output=output, token_usage=None)


async def load_campaign(db: AsyncSession, campaign_id: uuid.UUID) -> Campaign | None:
    """Load a campaign with ``game_system_ref`` eager-loaded.

    Context builders and the names runner resolve the game system from this
    relationship; eager-loading it here keeps them from triggering a lazy load
    (``MissingGreenlet``) in async context.
    """
    result = await db.execute(
        select(Campaign)
        .options(selectinload(Campaign.game_system_ref))
        .where(Campaign.id == campaign_id)
    )
    return result.scalar_one_or_none()


def get_tool(tool_id: str) -> ToolDef | None:
    """Return the registered tool for *tool_id*, or None if unknown."""
    return GENERATOR_TOOLS.get(tool_id)


def _campaign_system_key(campaign: Campaign | None) -> str | None:
    """Return the linked game system's ``key`` (e.g. "pf2e"), or None.

    Guards against a lazy load: if ``game_system_ref`` is not already loaded the
    attribute is never read (that would raise ``MissingGreenlet`` in async
    context) — callers eager-load it via :func:`load_campaign`, so an unloaded
    ref only happens off the happy path and degrades to None.
    """
    if campaign is None or campaign.game_system_id is None:
        return None
    if "game_system_ref" in sa_inspect(campaign).unloaded:
        return None
    ref = campaign.game_system_ref
    return ref.key if ref is not None else None


# ── Tool: names (#1257) ────────────────────────────────────────────────────────
#
# A names run draws from the built-in generator (``app.names``): no model, no
# tokens, so it works in a campaign with no AI. The run is still a
# ``generation_results`` row, so Insert, the shelf and History treat it as they
# do any other tool's.


class NameStyleRef(BaseModel):
    """A kind of wiki page and one of the name styles (checked, not cross-matched)."""

    kind: str = Field(min_length=1, max_length=50)
    style: str = Field(min_length=1, max_length=50)

    @field_validator("kind")
    @classmethod
    def _known_kind(cls, v: str) -> str:
        from app.names import styles_for_kind

        v = v.strip().lower()
        if styles_for_kind(v) is None:
            raise ValueError("is not a kind of wiki page")
        return v

    @field_validator("style")
    @classmethod
    def _known_style(cls, v: str) -> str:
        from app.names import STYLES

        if v not in STYLES:
            raise ValueError("is not a name style")
        return v


class NamesParams(NameStyleRef):
    """Params for the ``names`` tool: a kind of page, a style, how many."""

    count: int = Field(default=10, ge=1, le=10)
    # A place the names that name one (a guild's town, a house's seat) should
    # use, in place of one made up (D330).
    place: str | None = Field(default=None, max_length=80)


async def _run_names(
    db: AsyncSession, campaign: Campaign | None, params: dict, llm_cfg
) -> ToolResult:
    from app.services import name_service

    if campaign is None:
        raise RuntimeError("Names are drawn for a campaign.")
    options = await name_service.draw(
        db,
        campaign.id,
        params["style"],
        params.get("count", 10),
        place=params.get("place"),
    )
    return ToolResult(output={"options": options})


# ── Tool: description (read-aloud boxed text, #141) ─────────────────────────────
#
# The first GM Workbench generator built on the generic path. Produces
# table-ready "boxed text" — the sensory, second-person passage a GM reads aloud
# on first encounter — as ``{one_liner, paragraph}``. The GM describes a subject
# (free text) and/or picks an existing lore entry to stay consistent with canon.

_DESCRIPTION_SYSTEM_PROMPT = (
    "You are a Game Master's descriptive-prose assistant for a tabletop RPG. "
    "You write vivid, table-ready read-aloud 'boxed text' — the passage a GM "
    "reads to the players the moment they first encounter a place, person, "
    "object, or scene. Write in the second person and present tense "
    '("You see…", "The air smells of…"). Be sensory and concrete — sight, '
    "sound, smell, texture, temperature, light — but stay concise and playable. "
    "Never narrate the players' feelings, thoughts, decisions, or actions, and "
    "never resolve outcomes; describe only what is there to be perceived. Honour "
    "any tone or genre cue you are given and stay consistent with the supplied "
    "campaign context and any existing wiki details. "
    "Return ONLY a JSON object shaped exactly like "
    '{"one_liner": "...", "paragraph": "..."}. '
    '"one_liner" is a single evocative sentence — a quick hook the GM can drop '
    'at the table. "paragraph" is one cohesive read-aloud paragraph of roughly '
    "three to six sentences. Do not include markdown, headings, or any keys "
    "other than these two."
)


class DescriptionParams(BaseModel):
    """Params for the ``description`` read-aloud generator (#141).

    Provide a free-text ``subject`` and/or an existing lore ``entry_id`` to
    describe — at least one is required (a 422 otherwise). ``tone`` is an
    optional free-text style cue (e.g. "ominous", "whimsical", "grim horror").

    ``entry_id`` is typed ``str`` (validated as a UUID) rather than
    ``uuid.UUID`` so the validated params round-trip cleanly through the JSONB
    ``GenerationResult.params`` column (the endpoint stores
    ``model_dump()`` verbatim, and a raw ``uuid.UUID`` is not JSON-serialisable).
    """

    subject: str | None = Field(default=None, max_length=500)
    entry_id: str | None = Field(default=None, max_length=64)
    tone: str | None = Field(default=None, max_length=100)

    @field_validator("subject", "tone")
    @classmethod
    def _blank_to_none(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None

    @field_validator("entry_id")
    @classmethod
    def _validate_entry_id(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        try:
            uuid.UUID(v.strip())
        except (ValueError, TypeError):
            raise ValueError("entry_id must be a valid UUID")
        return v.strip()

    @model_validator(mode="after")
    def _require_subject_or_entry(self) -> "DescriptionParams":
        if not self.subject and not self.entry_id:
            raise ValueError("Give a subject or a page to describe.")
        return self


async def _description_entry_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    """Fold the picked lore entry's text into the prompt (#141).

    When ``params`` carries an ``entry_id``, render that single approved entry
    via :func:`lore_context` so the read-aloud stays consistent with existing
    canon. A no-op (returns "") when the tool was given only a free-text subject,
    when the campaign is missing, or when the id matches no approved entry.
    """
    entry_id = params.get("entry_id")
    if not entry_id or campaign is None:
        return ""
    return await lore_context(db, campaign.id, entry_ids=[uuid.UUID(str(entry_id))])


def _build_description_prompt(params: dict, context_text: str) -> str:
    """Assemble the user prompt from subject/tone + the joined context (#141)."""
    subject = (params.get("subject") or "").strip()
    tone = (params.get("tone") or "").strip()
    lines: list[str] = []
    if subject:
        lines.append(f"Subject to describe: {subject}")
    else:
        lines.append(
            "Subject to describe: the wiki entry provided in the context below."
        )
    if tone:
        lines.append(f"Tone / style: {tone}")
    if context_text:
        lines.append("")
        lines.append("Campaign context:")
        lines.append(context_text)
    lines.append("")
    lines.append(
        "Write the read-aloud boxed text now as a JSON object "
        '{"one_liner": "...", "paragraph": "..."}.'
    )
    return "\n".join(lines)


def _first_sentence(text: str) -> str:
    match = re.search(r".+?[.!?](?:\s|$)", text)
    return match.group(0).strip() if match else text.strip()


def _parse_description_output(raw: str) -> dict:
    """Shape the model output into ``{one_liner, paragraph}`` (#141).

    Tolerant by design: extract the JSON object, then degrade gracefully rather
    than error if the model breaks the contract — a lone ``paragraph`` seeds the
    ``one_liner`` (its first sentence) and vice-versa, and a wholly unstructured
    reply is used as the ``paragraph``. Always returns both keys.
    """
    one_liner = ""
    paragraph = ""
    try:
        data = extract_json_object(raw)
    except ValueError:
        data = {}
    if isinstance(data, dict):
        one_liner = str(data.get("one_liner") or "").strip()
        paragraph = str(data.get("paragraph") or "").strip()
    if not paragraph and not one_liner:
        paragraph = (raw or "").strip()
    if paragraph and not one_liner:
        one_liner = _first_sentence(paragraph)
    if one_liner and not paragraph:
        paragraph = one_liner
    return {"one_liner": one_liner, "paragraph": paragraph}


def _clean_entry_ids(v: list[str] | None) -> list[str] | None:
    """Validate/normalise an ``entry_ids`` list: drop blanks, require UUIDs.

    Shared by every tool param model that accepts an optional list of lore
    entry ids to ground the prompt in (mirrors ``DescriptionParams.entry_id``'s
    str-typed, UUID-validated approach so params round-trip through the JSONB
    ``GenerationResult.params`` column).
    """
    if v is None:
        return None
    cleaned: list[str] = []
    for item in v:
        if item is None:
            continue
        item = str(item).strip()
        if not item:
            continue
        try:
            uuid.UUID(item)
        except (ValueError, TypeError):
            raise ValueError(f"entry_ids must be valid UUIDs (got {item!r})")
        cleaned.append(item)
    return cleaned or None


async def _entry_ids_lore_context(
    db: AsyncSession, campaign: Campaign | None, entry_ids: list[str] | None
) -> str:
    """Render the picked lore entries (if any) via :func:`lore_context`."""
    if campaign is None or not entry_ids:
        return ""
    return await lore_context(
        db, campaign.id, entry_ids=[uuid.UUID(str(e)) for e in entry_ids]
    )


# ── Tool: rumor (rumor mill, #144) ───────────────────────────────────────────
#
# Produces a batch of table-ready rumors/plot hooks, each tagged with a truth
# value (true/false/distorted) so the GM can seed the rumor mill with a mix of
# accurate leads, red herrings, and garbled half-truths — grounded in the
# campaign's open plot threads and approved wiki lore.

_RUMOR_SYSTEM_PROMPT = (
    "You are a Game Master's rumor-mill assistant for a tabletop RPG. You "
    "produce short, table-ready rumors and plot hooks the GM can drop into "
    "taverns, marketplaces, or informant conversations. Every rumor must be "
    "grounded in the supplied campaign context, open plot threads, and "
    "existing wiki entries — never generic fantasy filler disconnected from "
    "the campaign. Tag each rumor with a 'truth' value: \"true\" if it "
    'accurately describes something real in the campaign, "false" if it is a '
    'deliberate fabrication or red herring, or "distorted" if it describes '
    "something real but garbled, exaggerated, or missing key details in "
    "transit. Mix truth values across the batch rather than making every "
    "rumor true. Keep each rumor to one or two sentences, written the way an "
    "NPC would actually say it. "
    # #1376's data review: an identity is never gossip.
    "Someone being transgender or nonbinary is never a rumor, a twist or a "
    "joke. "
    "Return ONLY a JSON object shaped exactly like "
    '{"rumors":[{"text": "...", "truth": "true|false|distorted"}]}. '
    "Do not include markdown, headings, or any keys other than these."
)


class RumorParams(BaseModel):
    """Params for the ``rumor`` mill generator (#144).

    ``entry_ids`` optionally narrows the lore grounding to specific wiki
    entries (str-typed/UUID-validated for JSONB round-tripping — see
    ``DescriptionParams.entry_id``).
    """

    count: int = Field(default=5, ge=1, le=12)
    entry_ids: list[str] | None = Field(default=None)

    @field_validator("entry_ids")
    @classmethod
    def _validate_entry_ids(cls, v: list[str] | None) -> list[str] | None:
        return _clean_entry_ids(v)


async def _rumor_lore_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    return await _entry_ids_lore_context(db, campaign, params.get("entry_ids"))


async def _rumor_threads_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    if campaign is None:
        return ""
    return await threads_context(db, campaign.id)


def _build_rumor_prompt(params: dict, context_text: str) -> str:
    count = params.get("count", 5)
    lines = [f"Generate exactly {count} rumors for the GM's rumor mill."]
    if context_text:
        lines.append("")
        lines.append("Campaign context:")
        lines.append(context_text)
    lines.append("")
    lines.append(
        f"Write {count} rumors now as a JSON object "
        '{"rumors": [{"text": "...", "truth": "true|false|distorted"}]}.'
    )
    return "\n".join(lines)


_VALID_TRUTH_VALUES = {"true", "false", "distorted"}


def _parse_rumor_output(raw: str) -> dict:
    """Shape the model output into ``{"rumors": [{text, truth}]}`` (#144).

    Tolerant by design — never raises. Accepts the documented
    ``{"rumors": [...]}`` shape, but also degrades gracefully for a bare JSON
    list (some models drop the wrapper object) or malformed/missing fields.
    """
    data: object = None
    parsed_ok = False
    try:
        data = extract_json_object(raw)
        parsed_ok = True
    except ValueError:
        try:
            data = json.loads((raw or "").strip())
            parsed_ok = True
        except (ValueError, TypeError):
            data = None

    raw_rumors: list = []
    if isinstance(data, dict):
        candidate = data.get("rumors")
        if isinstance(candidate, list):
            raw_rumors = candidate
    elif isinstance(data, list):
        raw_rumors = data

    rumors: list[dict] = []
    for item in raw_rumors:
        if isinstance(item, dict):
            text = str(item.get("text") or item.get("rumor") or "").strip()
            truth = str(item.get("truth") or "true").strip().lower()
        else:
            text = str(item).strip()
            truth = "true"
        if not text:
            continue
        if truth not in _VALID_TRUTH_VALUES:
            truth = "true"
        rumors.append({"text": text, "truth": truth})

    # Only fall back to treating the raw reply as a single rumor when it could
    # not be parsed as JSON at all — a validly-parsed-but-empty structure
    # (e.g. "{}") degrades to zero rumors rather than dumping the raw JSON
    # text back as a "rumor".
    if not rumors and not parsed_ok:
        fallback = (raw or "").strip()
        if fallback:
            rumors = [{"text": fallback, "truth": "true"}]

    return {"rumors": rumors}


# ── Tool: random_table (#147) ────────────────────────────────────────────────
#
# Produces a dN random table (exactly ``die_size`` numbered entries) for
# whatever the GM prompts for — encounters, loot, weather, rumors, etc.

_RANDOM_TABLE_SYSTEM_PROMPT = (
    "You are a Game Master's random-table assistant for a tabletop RPG. Given "
    "a prompt describing what the table is for and a die size, you produce a "
    "complete random table with EXACTLY that many entries, numbered "
    "sequentially from 1 to the die size (a d6 table has entries 1-6, a d20 "
    "table has entries 1-20 — no gaps, no duplicates, no entries outside that "
    "range). Each entry should be a short, table-ready, evocative result the "
    "GM can read straight off a roll. Ground the table in the supplied "
    "campaign context when it is relevant to the prompt. "
    "Return ONLY a JSON object shaped exactly like "
    '{"die_size": N, "entries": [{"roll": 1, "text": "..."}]}. '
    "Do not include markdown, headings, or any keys other than these."
)


class RandomTableParams(BaseModel):
    """Params for the ``random_table`` generator (#147).

    ``die_size`` is restricted to the standard table dice (d6/d12/d20).
    ``entry_ids`` optionally narrows the lore grounding to specific wiki
    entries (same UUID-string handling as ``RumorParams.entry_ids``).
    """

    prompt: str = Field(min_length=1, max_length=500)
    die_size: int = Field(default=6)
    entry_ids: list[str] | None = Field(default=None)

    @field_validator("prompt")
    @classmethod
    def _strip_prompt(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("prompt must not be blank")
        return v

    @field_validator("die_size")
    @classmethod
    def _validate_die_size(cls, v: int) -> int:
        if v not in (6, 12, 20):
            raise ValueError("die_size must be one of 6, 12, or 20")
        return v

    @field_validator("entry_ids")
    @classmethod
    def _validate_entry_ids(cls, v: list[str] | None) -> list[str] | None:
        return _clean_entry_ids(v)


async def _table_lore_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    return await _entry_ids_lore_context(db, campaign, params.get("entry_ids"))


def _build_random_table_prompt(params: dict, context_text: str) -> str:
    prompt = (params.get("prompt") or "").strip()
    die_size = params.get("die_size", 6)
    lines = [
        f"Table prompt: {prompt}",
        f"Die size: d{die_size} — produce exactly {die_size} entries, "
        f"numbered 1 through {die_size}.",
    ]
    if context_text:
        lines.append("")
        lines.append("Campaign context:")
        lines.append(context_text)
    lines.append("")
    lines.append(
        f"Write the table now as a JSON object with exactly {die_size} "
        'entries: {"die_size": '
        f"{die_size}"
        ', "entries": [{"roll": 1, "text": "..."}]}.'
    )
    return "\n".join(lines)


def _parse_random_table_output(raw: str) -> dict:
    """Shape the model output into ``{die_size, entries}`` (#147).

    Tolerant by design — never raises. Coerces ``die_size`` to an int
    (falling back to the entry count, then 6), and renumbers rolls 1..n
    whenever a roll is missing, non-integer, or duplicated/out of range.
    """
    try:
        data = extract_json_object(raw)
    except ValueError:
        data = {}

    raw_entries: list = []
    die_size_raw = None
    if isinstance(data, dict):
        die_size_raw = data.get("die_size")
        candidate = data.get("entries")
        if isinstance(candidate, list):
            raw_entries = candidate
    elif isinstance(data, list):
        raw_entries = data

    texts: list[str] = []
    for item in raw_entries:
        if isinstance(item, dict):
            text = str(item.get("text") or item.get("result") or "").strip()
        else:
            text = str(item).strip()
        if text:
            texts.append(text)

    try:
        die_size = int(die_size_raw)
    except (TypeError, ValueError):
        die_size = len(texts) or 6
    if die_size <= 0:
        die_size = len(texts) or 6

    entries = [{"roll": i + 1, "text": text} for i, text in enumerate(texts[:die_size])]
    return {"die_size": die_size, "entries": entries}


# ── Tool: loot_parcel (#149) ─────────────────────────────────────────────────
#
# Produces an itemized treasure parcel scaled to the party/source, shaped to
# map directly onto the party loot ledger (#112) — item field names must
# match ``LootEntry`` exactly.

_LOOT_PARCEL_SYSTEM_PROMPT = (
    "You are a Game Master's treasure assistant for a tabletop RPG. Given a "
    "source (what was defeated, looted, or found) and an optional party "
    "level/strength hint, you produce an itemized loot parcel scaled "
    "appropriately for that source and party. Each item has a name, an "
    'integer quantity, an estimated value (as a short string, e.g. "50" or '
    '"2d6x10"), a currency (e.g. "gp"), and a short note (magical properties, '
    "condition, or flavor). Include a brief overall flavor line describing "
    "how the parcel was found. Stay grounded in the supplied campaign "
    "context when relevant. "
    "Return ONLY a JSON object shaped exactly like "
    '{"items": [{"name": "...", "qty": 1, "est_value": "...", '
    '"currency": "gp", "notes": "..."}], "flavor": "..."}. '
    "Do not include markdown, headings, or any keys other than these."
)


class LootParcelParams(BaseModel):
    """Params for the ``loot_parcel`` generator (#149)."""

    source: str = Field(min_length=1, max_length=300)
    party_level: str | None = Field(default=None, max_length=200)

    @field_validator("source")
    @classmethod
    def _strip_source(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("source must not be blank")
        return v

    @field_validator("party_level")
    @classmethod
    def _blank_party_level_to_none(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None


def _build_loot_parcel_prompt(params: dict, context_text: str) -> str:
    source = (params.get("source") or "").strip()
    party_level = (params.get("party_level") or "").strip()
    lines = [f"Loot source: {source}"]
    if party_level:
        lines.append(f"Party level/strength: {party_level}")
    if context_text:
        lines.append("")
        lines.append("Campaign context:")
        lines.append(context_text)
    lines.append("")
    lines.append(
        "Write the loot parcel now as a JSON object "
        '{"items": [{"name": "...", "qty": 1, "est_value": "...", '
        '"currency": "gp", "notes": "..."}], "flavor": "..."}.'
    )
    return "\n".join(lines)


def _parse_loot_parcel_output(raw: str) -> dict:
    """Shape the model output into ``{items, flavor}`` (#149).

    Tolerant by design — never raises. Item field names are normalised to
    exactly ``name``/``qty``/``est_value``/``currency``/``notes`` so the
    output maps directly onto ``LootEntry`` for a "save to ledger" action.
    """
    try:
        data = extract_json_object(raw)
    except ValueError:
        data = {}

    raw_items: list = []
    flavor = None
    if isinstance(data, dict):
        candidate = data.get("items")
        if isinstance(candidate, list):
            raw_items = candidate
        flavor_raw = data.get("flavor")
        if flavor_raw is not None:
            flavor = str(flavor_raw).strip() or None
    elif isinstance(data, list):
        raw_items = data

    items: list[dict] = []
    for item in raw_items:
        if not isinstance(item, dict):
            name = str(item).strip()
            if not name:
                continue
            items.append(
                {
                    "name": name,
                    "qty": 1,
                    "est_value": None,
                    "currency": None,
                    "notes": None,
                }
            )
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        try:
            qty = int(item.get("qty"))
        except (TypeError, ValueError):
            qty = 1
        if qty < 1:
            qty = 1
        est_value = item.get("est_value")
        est_value = str(est_value).strip() or None if est_value is not None else None
        currency = item.get("currency")
        currency = str(currency).strip() or None if currency is not None else None
        notes = item.get("notes")
        notes = str(notes).strip() or None if notes is not None else None
        items.append(
            {
                "name": name,
                "qty": qty,
                "est_value": est_value,
                "currency": currency,
                "notes": notes,
            }
        )

    return {"items": items, "flavor": flavor}


# ── Tool: session_prep (session prep sheet, #158) ─────────────────────────────
#
# The highest-differentiation Workbench tool: it reads *this* campaign's state —
# the upcoming session's beat notes, the last couple of session summaries, and
# open plot threads + the wiki — to draft a structured prep sheet no generic
# generator can replicate. Prose-heavy and multi-source, so it runs async
# (``sync_allowed=False``) via the #136 Celery path; the frontend polls the
# GenerationResult and lets the GM append/replace it into ``beat_notes`` after
# review (never auto-writes).

# The framing sentence (#305). Recent session summaries used to be the only
# substantial block in this prompt — beat notes were almost always empty (#302,
# #303) — so the model, given a pile of what already happened and told to write
# a prep sheet, wrote back what already happened. This names what the summaries
# are *for*, and it is asserted on in the tests: a mocked transport cannot tell
# a good prompt from a bad one, so the prompt text is the thing under test.
SESSION_PREP_FRAMING = (
    "Recent session summaries are supplied so you know what the group has "
    "already played: build on them and do not repeat them."
)

_SESSION_PREP_SYSTEM_PROMPT = (
    "You are a Game Master's session-prep assistant for a tabletop RPG. Using "
    "the supplied campaign context — the GM's notes for the upcoming session, "
    "what the GM says they want from it, recent session summaries, open plot "
    "threads, and the campaign wiki — you draft a concise, structured prep "
    "sheet for the session that has not happened yet. "
    f"{SESSION_PREP_FRAMING} "
    "Never propose a scene that re-runs something the summaries show the "
    "group has already done. If the GM has said what they want from this "
    "session, that is the strongest signal in the context: shape the whole "
    "sheet around it. "
    "Stay grounded in what the context establishes; do not contradict "
    "canon or invent major new facts. When you name NPCs who are likely to "
    "appear, prefer names that already exist in the supplied wiki entries so "
    "they can be linked. "
    "Return ONLY a JSON object shaped exactly like "
    '{"strong_start": "...", "scenes": ["..."], "secrets_and_clues": ["..."], '
    '"npcs": [{"name": "...", "note": "..."}], "loose_ends": ["..."]}. '
    '"strong_start" is one or two sentences to open the session with real '
    'momentum, from a situation the group has not been in before. "scenes" is '
    "3 to 5 potential scenes or encounters, every one of which must move the "
    "story past where the recent summaries leave it — new situations, not "
    'recaps. "secrets_and_clues" is information the players have NOT already '
    "uncovered, each item advancing a thread rather than restating what they "
    'know. "npcs" are the characters likely to appear, each with a one-line '
    'note on their role this session. "loose_ends" is the one backward-looking '
    "section: unresolved threads carried in from recent sessions that this "
    "session could pick up. Keep every entry short and playable. Do not "
    "include markdown, headings, or any keys other than these five."
)


class SessionPrepParams(BaseModel):
    """Params for the ``session_prep`` generator (#158).

    ``session_id`` names the upcoming session to prep for — required, and
    str-typed/UUID-validated so it round-trips through the JSONB params column
    and is available to the context builders when the async Celery worker runs
    the tool (the worker passes ``row.params`` to :func:`run_tool`).

    ``direction`` is the GM's steer for *this run only* (#305): "I want them to
    finally meet the Duchess", "keep it in the sewers", "no combat". It is
    deliberately not stored on the session — beat notes are the durable plan,
    this is a one-shot instruction — but it does travel in the run's params, so
    re-opening a run shows what steered it.
    """

    session_id: str = Field(min_length=1, max_length=64)
    direction: str | None = Field(default=None, max_length=2000)

    @field_validator("direction")
    @classmethod
    def _normalise_direction(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        return v or None

    @field_validator("session_id")
    @classmethod
    def _validate_session_id(cls, v: str) -> str:
        v = (v or "").strip()
        try:
            uuid.UUID(v)
        except (ValueError, TypeError):
            raise ValueError("session_id must be a valid UUID")
        return v


async def _session_prep_session(
    db: AsyncSession, campaign: Campaign | None, params: dict
):
    """Load the target session, guarded to the campaign. None off the happy path."""
    session_id = params.get("session_id")
    if not session_id or campaign is None:
        return None
    from app.models.session import Session

    session = await db.get(Session, uuid.UUID(str(session_id)))
    if session is None or session.campaign_id != campaign.id:
        return None
    return session


async def _session_prep_notes_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    """Fold the upcoming session's existing GM beat notes into the prompt."""
    session = await _session_prep_session(db, campaign, params)
    if session is None or not session.beat_notes:
        return ""
    title = session.title or "the upcoming session"
    return (
        f"GM's existing beat notes for {title}:\n"
        f"{_truncate(session.beat_notes, 2000)}"
    )


async def _session_prep_recent_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    if campaign is None:
        return ""
    return await recent_sessions_context(db, campaign.id, n=2)


async def _session_prep_threads_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    if campaign is None:
        return ""
    return await threads_context(db, campaign.id)


async def _session_prep_lore_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    if campaign is None:
        return ""
    return await lore_context(db, campaign.id)


async def _session_prep_direction_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    """The GM's one-shot steer for this run (#305).

    Registered last so it sits closest to the closing instruction, which is
    where a model weights hardest. It is also labelled as an instruction rather
    than as background: everything else in this prompt is material to reason
    over, and it is the one block that says what the answer should be like.
    """
    direction = (params.get("direction") or "").strip()
    if not direction:
        return ""
    return (
        "What the GM wants from this session (their instruction for this "
        "prep sheet — treat it as the strongest signal here):\n"
        f"{_truncate(direction, 2000)}"
    )


def _build_session_prep_prompt(params: dict, context_text: str) -> str:
    lines = [
        "Draft a prep sheet for the session the group has not played yet — "
        "what happens next, not a recap of what already happened."
    ]
    if context_text:
        lines.append("")
        lines.append("Campaign context:")
        lines.append(context_text)
    lines.append("")
    lines.append(
        "Write the prep sheet now as a JSON object "
        '{"strong_start": "...", "scenes": ["..."], '
        '"secrets_and_clues": ["..."], "npcs": [{"name": "...", "note": "..."}], '
        '"loose_ends": ["..."]}. Every scene and every secret must advance the '
        "story beyond the recent summaries; only loose_ends looks backwards."
    )
    return "\n".join(lines)


def _as_str_list(value: object) -> list[str]:
    """Coerce a model field into a list of non-empty strings (tolerant).

    Accepts a JSON list of strings, a list of ``{text|description|note|...}``
    dicts, or a single string — anything else yields an empty list.
    """
    items: list[str] = []
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                text = str(
                    item.get("text")
                    or item.get("description")
                    or item.get("note")
                    or item.get("scene")
                    or ""
                ).strip()
            else:
                text = str(item).strip()
            if text:
                items.append(text)
    elif isinstance(value, str) and value.strip():
        items.append(value.strip())
    return items


def _as_npc_list(value: object) -> list[dict]:
    """Coerce the ``npcs`` field into ``[{name, note}]`` (tolerant)."""
    npcs: list[dict] = []
    if not isinstance(value, list):
        return npcs
    for item in value:
        if isinstance(item, dict):
            name = str(item.get("name") or item.get("npc") or "").strip()
            note = str(item.get("note") or item.get("role") or "").strip()
        else:
            name = str(item).strip()
            note = ""
        if name:
            npcs.append({"name": name, "note": note})
    return npcs


def _parse_session_prep_output(raw: str) -> dict:
    """Shape the model output into the prep-sheet structure (#158).

    Tolerant by design — never raises; each section degrades to an empty
    list / string rather than erroring on a malformed reply.
    """
    try:
        data = extract_json_object(raw)
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    return {
        "strong_start": str(data.get("strong_start") or "").strip(),
        "scenes": _as_str_list(data.get("scenes")),
        "secrets_and_clues": _as_str_list(data.get("secrets_and_clues")),
        "npcs": _as_npc_list(data.get("npcs")),
        "loose_ends": _as_str_list(data.get("loose_ends")),
    }


# ── Tool: arc_suggester (story-arc suggester, #236) ───────────────────────────
#
# Reads the campaign's recent session summaries, existing named arcs, open
# plot threads, and wiki, then proposes candidate story arcs. Each candidate
# is reviewed in the Workbench result panel and "accepted" via a per-row
# button that calls the existing arc-board create endpoint — no new table,
# no migration, no runner. Prose-heavy and multi-source, so it runs async
# (``sync_allowed=False``) like ``session_prep``.

_ARC_SUGGESTER_SYSTEM_PROMPT = (
    "You are a Game Master's story-arc planning assistant for a tabletop RPG. "
    "Using the supplied campaign context — recent session summaries, the existing "
    "named story arcs, open plot threads, and the campaign wiki — you propose a "
    "handful of candidate story arcs the campaign could pursue next. Each arc is a "
    "multi-session throughline with a clear dramatic question. Do NOT duplicate arcs "
    "that already exist; build on open threads and what recent sessions set up. Stay "
    "grounded in established canon. Return ONLY a JSON object shaped exactly like "
    '{"arcs": [{"title": "...", "premise": "...", "hooks": ["..."], '
    '"related_threads": ["..."]}]}. Do not include markdown, headings, or any keys '
    "other than these."
)


class ArcSuggesterParams(BaseModel):
    """Params for the ``arc_suggester`` generator (#236)."""

    count: int = Field(default=3, ge=1, le=6)


async def _arc_suggester_recent_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    if campaign is None:
        return ""
    return await recent_sessions_context(db, campaign.id, n=3)


async def _arc_suggester_arcs_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    if campaign is None:
        return ""
    return await arcs_context(db, campaign.id)


async def _arc_suggester_threads_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    if campaign is None:
        return ""
    return await threads_context(db, campaign.id)


async def _arc_suggester_lore_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    if campaign is None:
        return ""
    return await lore_context(db, campaign.id)


def _build_arc_suggester_prompt(params: dict, context_text: str) -> str:
    count = params.get("count", 3)
    lines = [f"Propose {count} candidate story arcs for this campaign."]
    if context_text:
        lines.append("")
        lines.append("Campaign context:")
        lines.append(context_text)
    lines.append("")
    lines.append('Return the arcs now as a JSON object {"arcs": [...]}.')
    return "\n".join(lines)


def _parse_arc_suggester_output(raw: str) -> dict:
    """Shape the model output into ``{"arcs": [...]}`` (#236). Never raises."""
    try:
        data = extract_json_object(raw)
    except ValueError:
        data = {}
    candidate = data.get("arcs") if isinstance(data, dict) else data
    arcs: list[dict] = []
    for item in candidate if isinstance(candidate, list) else []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        arcs.append(
            {
                "title": title,
                "premise": str(item.get("premise") or item.get("notes") or "").strip(),
                "hooks": _as_str_list(item.get("hooks")),
                "related_threads": _as_str_list(item.get("related_threads")),
            }
        )
    return {"arcs": arcs}


# ── Tool: instant_npc (improv NPC pool, #155 C1) ──────────────────────────────
#
# At-the-table improv: a fully-formed NPC on demand with zero visible latency.
# ``prefetchable=True`` + ``pool_field="npcs"`` — a background task runs this
# tool and pushes each generated NPC into a Redis pool the draw endpoint pops
# from, so "conjure an NPC" never waits on the LLM.

_INSTANT_NPC_SYSTEM_PROMPT = (
    "You are a Game Master's improv-NPC assistant for a tabletop RPG. You "
    "invent fully-formed, ready-to-play NPCs a GM can drop into a scene the "
    "moment the players go somewhere unplanned. Each NPC needs a name, "
    "pronouns, an occupation, a want (what they are after right now), a secret "
    "(something they are hiding), and a voice cue (a one-line note on how to "
    "perform them at the table). Make them distinct from one another and "
    "consistent with the supplied campaign context. When the prompt gives "
    "pronouns for the NPCs, use exactly those, in order, and write them in "
    "the pronouns field as given. "
    # #1376's data review: an identity is never the hidden thing.
    "Being transgender or nonbinary is never an NPC's secret, a rumour, a "
    "twist or a joke. "
    "Return ONLY a JSON object shaped exactly like "
    '{"npcs": [{"name": "...", "pronouns": "...", "occupation": "...", '
    '"want": "...", "secret": "...", "voice_cue": "..."}]}. '
    "Do not include markdown, headings, or any keys other than these."
)


class InstantNpcParams(BaseModel):
    """Params for the ``instant_npc`` improv generator (#155).

    ``count`` is the batch size a single run produces — the prefetch task pushes
    each into the pool, so this doubles as the pool refill size.
    """

    count: int = Field(default=5, ge=1, le=10)


async def _instant_npc_pronouns_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    """The pronouns the NPCs of this run are given, rolled from the campaign's
    mix (#1378, D378), one per NPC, in order. The model never invents them."""
    import random

    from app.names.pronouns import parse_mix, roll

    # campaign_service.pronoun_mix_of, without needing a whole campaign row.
    mix = parse_mix(getattr(campaign, "pronoun_mix", None))
    rng = random.Random()
    count = params.get("count", 5)
    rolled = [roll(mix, rng).label for _ in range(count)]
    return "Pronouns for the NPCs, in order, one each:\n" + "\n".join(
        f"{i}. {label}" for i, label in enumerate(rolled, 1)
    )


def _build_instant_npc_prompt(params: dict, context_text: str) -> str:
    count = params.get("count", 5)
    lines = [f"Invent {count} distinct, ready-to-play NPCs."]
    if context_text:
        lines.append("")
        lines.append("Campaign context:")
        lines.append(context_text)
    lines.append("")
    lines.append(
        f"Return {count} NPCs now as a JSON object "
        '{"npcs": [{"name": "...", "pronouns": "...", "occupation": "...", '
        '"want": "...", "secret": "...", "voice_cue": "..."}]}.'
    )
    return "\n".join(lines)


_NPC_FIELDS = ("name", "pronouns", "occupation", "want", "secret", "voice_cue")


def _parse_instant_npc_output(raw: str) -> dict:
    """Shape the model output into ``{"npcs": [{...6 fields...}]}`` (#155).

    Tolerant by design — never raises; skips entries without a name and
    normalises every NPC to the six string fields.
    """
    try:
        data = extract_json_object(raw)
    except ValueError:
        data = {}
    raw_npcs: list = []
    if isinstance(data, dict) and isinstance(data.get("npcs"), list):
        raw_npcs = data["npcs"]
    elif isinstance(data, list):
        raw_npcs = data
    npcs: list[dict] = []
    for item in raw_npcs:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        npc = {field: str(item.get(field) or "").strip() for field in _NPC_FIELDS}
        npc["name"] = name
        npcs.append(npc)
    return {"npcs": npcs}


# ── Tool: npc_voice (voice & mannerism cues, #155 C2) ─────────────────────────
#
# Performable voice/mannerism cues for an *existing* npc lore entry. Scoped
# strictly to performance cues — backstory and statblocks stay owned by #130.

_NPC_VOICE_SYSTEM_PROMPT = (
    "You are a Game Master's performance coach for a tabletop RPG. Given an "
    "existing NPC from the campaign wiki, you produce a few short, performable "
    "voice and mannerism cues a GM can use to bring them to life at the table "
    "— a speech pattern, a verbal tic, a physical mannerism, a catchphrase. "
    "Keep each cue to a single actionable line. Stay consistent with who the "
    "NPC is in the supplied context. Do NOT write backstory, history, or game "
    "statistics — performance cues only. "
    'Return ONLY a JSON object shaped exactly like {"cues": ["...", "..."]}. '
    "Do not include markdown, headings, or any keys other than this."
)


class NpcVoiceParams(BaseModel):
    """Params for the ``npc_voice`` generator (#155): an existing npc entry."""

    entry_id: str = Field(min_length=1, max_length=64)

    @field_validator("entry_id")
    @classmethod
    def _validate_entry_id(cls, v: str) -> str:
        v = (v or "").strip()
        try:
            uuid.UUID(v)
        except (ValueError, TypeError):
            raise ValueError("entry_id must be a valid UUID")
        return v


async def _npc_voice_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    entry_id = params.get("entry_id")
    if not entry_id or campaign is None:
        return ""
    return await lore_context(db, campaign.id, entry_ids=[uuid.UUID(str(entry_id))])


def _build_npc_voice_prompt(params: dict, context_text: str) -> str:
    lines: list[str] = []
    if context_text:
        lines.append("The NPC to characterise:")
        lines.append(context_text)
    else:
        lines.append("Characterise the NPC described in the campaign context.")
    lines.append("")
    lines.append(
        "Write three or four performable voice and mannerism cues now as a JSON "
        'object {"cues": ["...", "..."]}.'
    )
    return "\n".join(lines)


def _parse_npc_voice_output(raw: str) -> dict:
    """Shape the model output into ``{"cues": [str]}`` (#155). Never raises."""
    try:
        data = extract_json_object(raw)
    except ValueError:
        data = {}
    cues: list[str] = []
    candidate = data.get("cues") if isinstance(data, dict) else data
    if isinstance(candidate, list):
        for item in candidate:
            if isinstance(item, dict):
                text = str(item.get("text") or item.get("cue") or "").strip()
            else:
                text = str(item).strip()
            if text:
                cues.append(text)
    return {"cues": cues}


# ── Tool: series_titles (per-occurrence recurring-series titles, #191) ─────────
#
# Suggests {title, description} pairs for the next occurrence of a recurring
# session series, grounded in the previous occurrence's summary + campaign
# context. The GM accepts one (writing it onto the occurrence) or types their
# own; with no prior summarised session the tool simply returns nothing and the
# UI falls back to manual entry.

_SERIES_TITLES_SYSTEM_PROMPT = (
    "You are a Game Master's session-titling assistant for a tabletop RPG. "
    "Given a recap of the group's previous session and the campaign context, "
    "you suggest evocative titles for the NEXT session — each a short, "
    "table-facing episode title with a one-line description teasing what may "
    "come. Draw a natural throughline from where the last session left off. "
    "Return ONLY a JSON object shaped exactly like "
    '{"suggestions": [{"title": "...", "description": "..."}]}. '
    "Do not include markdown, headings, or any keys other than these."
)


class SeriesTitlesParams(BaseModel):
    """Params for the ``series_titles`` generator (#191): the upcoming occurrence."""

    session_id: str = Field(min_length=1, max_length=64)

    @field_validator("session_id")
    @classmethod
    def _validate_session_id(cls, v: str) -> str:
        v = (v or "").strip()
        try:
            uuid.UUID(v)
        except (ValueError, TypeError):
            raise ValueError("session_id must be a valid UUID")
        return v


async def _series_prev_session_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    """Render the previous summarised occurrence in the same series, if any."""
    session_id = params.get("session_id")
    if not session_id or campaign is None:
        return ""
    from app.models.session import Session

    session = await db.get(Session, uuid.UUID(str(session_id)))
    if (
        session is None
        or session.campaign_id != campaign.id
        or session.series_id is None
    ):
        return ""
    conds = [
        Session.series_id == session.series_id,
        Session.id != session.id,
        Session.summary.isnot(None),
    ]
    if session.series_occurrence_date is not None:
        conds.append(Session.series_occurrence_date < session.series_occurrence_date)
    prev = await db.scalar(
        select(Session)
        .where(*conds)
        .order_by(
            Session.series_occurrence_date.desc().nullslast(),
            Session.confirmed_time.desc().nullslast(),
        )
        .limit(1)
    )
    if prev is None:
        return ""
    title = prev.title or "the previous session"
    return f"Previous session ('{title}') recap:\n{_truncate(prev.summary, 2000)}"


def _build_series_titles_prompt(params: dict, context_text: str) -> str:
    lines = ["Suggest titles for the group's next session."]
    if context_text:
        lines.append("")
        lines.append(context_text)
    lines.append("")
    lines.append(
        "Return the suggestions now as a JSON object "
        '{"suggestions": [{"title": "...", "description": "..."}]}.'
    )
    return "\n".join(lines)


def _parse_series_titles_output(raw: str) -> dict:
    """Shape into ``{"suggestions": [{title, description}]}`` (#191). Never raises."""
    try:
        data = extract_json_object(raw)
    except ValueError:
        data = {}
    candidate = data.get("suggestions") if isinstance(data, dict) else data
    suggestions: list[dict] = []
    if isinstance(candidate, list):
        for item in candidate:
            if isinstance(item, dict):
                title = str(item.get("title") or "").strip()
                description = str(item.get("description") or "").strip()
            else:
                title = str(item).strip()
                description = ""
            if title:
                suggestions.append({"title": title, "description": description})
    return {"suggestions": suggestions}


# ── Tool: next_beat ("Suggest the next beat", lane 6, P5) ────────────────────
#
# One small tool: from what the GM wants from the session, the beats so far,
# the end of the last recap, and the open arcs and quests, propose ONE beat
# with a reason. The page shows it under Beats with Add and Another; nothing
# is written into the beats until the GM presses Add (a sheet save).

_NEXT_BEAT_SYSTEM_PROMPT = (
    "You are a Game Master's prep assistant for a tabletop RPG. From the "
    "supplied context — what the GM wants from the coming session, the beats "
    "they have planned so far, where the last session ended, and the open "
    "story arcs and quests — propose exactly ONE next beat: the single most "
    "useful thing to plan next. It must move the story on from the beats "
    "already listed rather than repeat one, and stay grounded in what the "
    "context establishes. Return ONLY a JSON object shaped exactly like "
    '{"beat": "...", "why": "..."}. "beat" is one short, playable line in the '
    'GM\'s own voice. "why" is one sentence on what it sets up. No markdown, '
    "no other keys."
)


class NextBeatParams(BaseModel):
    """Params for ``next_beat`` (lane 6, P5): the session whose sheet it reads."""

    session_id: str = Field(min_length=1, max_length=64)

    @field_validator("session_id")
    @classmethod
    def _validate_session_id(cls, v: str) -> str:
        v = (v or "").strip()
        try:
            uuid.UUID(v)
        except (ValueError, TypeError):
            raise ValueError("session_id must be a valid UUID")
        return v


async def _next_beat_sheet_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    """What the GM wants and the beats so far, from the session's sheet."""
    from app.models.prep_sheet import PrepSheet

    session = await _session_prep_session(db, campaign, params)
    if session is None:
        return ""
    want = await db.scalar(
        select(PrepSheet.want).where(PrepSheet.session_id == session.id)
    )
    blocks = []
    if (want or "").strip():
        blocks.append(
            "What the GM wants from this session (the strongest signal here):\n"
            f"{_truncate(want, 2000)}"
        )
    if (session.beat_notes or "").strip():
        blocks.append(f"The beats so far:\n{_truncate(session.beat_notes, 2000)}")
    else:
        blocks.append("No beats are planned yet.")
    return "\n\n".join(blocks)


async def _next_beat_recap_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    """Where the last session ended: the end of its recap."""
    from app.services import shelf_service

    session = await _session_prep_session(db, campaign, params)
    if session is None:
        return ""
    recap = await shelf_service.previously_on(db, session)
    if not recap or not recap.get("closing_paragraphs"):
        return ""
    from app.services import wiki_links

    return "Where the last session ended:\n" + "\n\n".join(
        wiki_links.plain_text(p) for p in recap["closing_paragraphs"]
    )


async def _next_beat_arcs_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    return await arcs_context(db, campaign.id) if campaign is not None else ""


async def _next_beat_threads_context(
    db: AsyncSession, campaign: Campaign | None, params: dict
) -> str:
    return await threads_context(db, campaign.id) if campaign is not None else ""


def _build_next_beat_prompt(params: dict, context_text: str) -> str:
    lines = ["Propose the one next beat for the coming session."]
    if context_text:
        lines += ["", "Campaign context:", context_text]
    lines += ["", 'Return it now as {"beat": "...", "why": "..."}.']
    return "\n".join(lines)


def _parse_next_beat_output(raw: str) -> dict:
    """``{beat, why}``: one beat, however many the model offered. Never raises."""
    try:
        data = extract_json_object(raw)
    except ValueError:
        data = {}
    if isinstance(data, dict) and isinstance(data.get("beats"), list):
        data = next((b for b in data["beats"] if isinstance(b, dict)), {})
    elif isinstance(data, list):
        data = next((b for b in data if isinstance(b, dict)), {})
    if not isinstance(data, dict):
        data = {}
    return {
        "beat": str(data.get("beat") or "").strip(),
        "why": str(data.get("why") or "").strip(),
    }


# ── Output schemas (lane 6) ──────────────────────────────────────────────────
#
# Strict-mode shaped: every object closed and every property required, using
# only type/properties/required/additionalProperties/items/enum, which every
# provider here accepts (see ``LlmProvider.apply_schema``).


def _obj(**properties: dict) -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(properties),
        "properties": properties,
    }


def _list(items: dict) -> dict:
    return {"type": "array", "items": items}


_STR = {"type": "string"}
_INT = {"type": "integer"}

_OUTPUT_SCHEMAS: dict[str, dict] = {
    "names": lore_writer.NAME_OPTIONS_SCHEMA,
    "description": _obj(one_liner=_STR, paragraph=_STR),
    "rumor": _obj(
        rumors=_list(
            _obj(
                text=_STR,
                truth={"type": "string", "enum": ["true", "false", "distorted"]},
            )
        )
    ),
    "random_table": _obj(die_size=_INT, entries=_list(_obj(roll=_INT, text=_STR))),
    "loot_parcel": _obj(
        items=_list(
            _obj(name=_STR, qty=_INT, est_value=_STR, currency=_STR, notes=_STR)
        ),
        flavor=_STR,
    ),
    "session_prep": _obj(
        strong_start=_STR,
        scenes=_list(_STR),
        secrets_and_clues=_list(_STR),
        npcs=_list(_obj(name=_STR, note=_STR)),
        loose_ends=_list(_STR),
    ),
    "instant_npc": _obj(
        npcs=_list(
            _obj(
                name=_STR,
                pronouns=_STR,
                occupation=_STR,
                want=_STR,
                secret=_STR,
                voice_cue=_STR,
            )
        )
    ),
    "npc_voice": _obj(cues=_list(_STR)),
    "series_titles": _obj(suggestions=_list(_obj(title=_STR, description=_STR))),
    "arc_suggester": _obj(
        arcs=_list(
            _obj(
                title=_STR,
                premise=_STR,
                hooks=_list(_STR),
                related_threads=_list(_STR),
            )
        )
    ),
    "next_beat": _obj(beat=_STR, why=_STR),
}


GENERATOR_TOOLS: dict[str, ToolDef] = {
    "names": ToolDef(
        tool_id="names",
        input_model=NamesParams,
        # No model is asked (#1257): the prompt is unused.
        system_prompt="",
        runner=_run_names,
        sync_allowed=True,
        needs_llm=False,
        prefetchable=False,
        json_mode=True,
    ),
    "description": ToolDef(
        tool_id="description",
        input_model=DescriptionParams,
        system_prompt=_DESCRIPTION_SYSTEM_PROMPT,
        context_builders=(campaign_context, _description_entry_context),
        build_prompt=_build_description_prompt,
        parse_output=_parse_description_output,
        # Small single-JSON output — safe to run inline in the request.
        sync_allowed=True,
        prefetchable=False,
        json_mode=True,
    ),
    "rumor": ToolDef(
        tool_id="rumor",
        result_field="rumors",
        input_model=RumorParams,
        system_prompt=_RUMOR_SYSTEM_PROMPT,
        context_builders=(
            campaign_context,
            _rumor_lore_context,
            _rumor_threads_context,
        ),
        build_prompt=_build_rumor_prompt,
        parse_output=_parse_rumor_output,
        sync_allowed=True,
        prefetchable=False,
        json_mode=True,
    ),
    "random_table": ToolDef(
        tool_id="random_table",
        result_field="entries",
        input_model=RandomTableParams,
        system_prompt=_RANDOM_TABLE_SYSTEM_PROMPT,
        context_builders=(campaign_context, _table_lore_context),
        build_prompt=_build_random_table_prompt,
        parse_output=_parse_random_table_output,
        sync_allowed=True,
        prefetchable=False,
        json_mode=True,
    ),
    "loot_parcel": ToolDef(
        tool_id="loot_parcel",
        result_field="items",
        input_model=LootParcelParams,
        system_prompt=_LOOT_PARCEL_SYSTEM_PROMPT,
        context_builders=(campaign_context,),
        build_prompt=_build_loot_parcel_prompt,
        parse_output=_parse_loot_parcel_output,
        sync_allowed=True,
        prefetchable=False,
        json_mode=True,
    ),
    "session_prep": ToolDef(
        tool_id="session_prep",
        input_model=SessionPrepParams,
        system_prompt=_SESSION_PREP_SYSTEM_PROMPT,
        context_builders=(
            campaign_context,
            _session_prep_notes_context,
            _session_prep_recent_context,
            _session_prep_threads_context,
            _session_prep_lore_context,
            # Last, so the GM's steer is the final thing before the closing
            # instruction rather than buried behind the wiki dump (#305).
            _session_prep_direction_context,
        ),
        build_prompt=_build_session_prep_prompt,
        parse_output=_parse_session_prep_output,
        # Prose-heavy, multi-source context → queued to Celery, never inline.
        sync_allowed=False,
        prefetchable=False,
        json_mode=True,
    ),
    "instant_npc": ToolDef(
        tool_id="instant_npc",
        result_field="npcs",
        input_model=InstantNpcParams,
        system_prompt=_INSTANT_NPC_SYSTEM_PROMPT,
        context_builders=(campaign_context, _instant_npc_pronouns_context),
        build_prompt=_build_instant_npc_prompt,
        parse_output=_parse_instant_npc_output,
        # Small batch JSON — safe inline as the cold-pool fallback; the pool is
        # kept warm in the background so draws normally never hit the LLM.
        sync_allowed=True,
        prefetchable=True,
        json_mode=True,
        pool_field="npcs",
    ),
    "npc_voice": ToolDef(
        tool_id="npc_voice",
        result_field="cues",
        input_model=NpcVoiceParams,
        system_prompt=_NPC_VOICE_SYSTEM_PROMPT,
        context_builders=(campaign_context, _npc_voice_context),
        build_prompt=_build_npc_voice_prompt,
        parse_output=_parse_npc_voice_output,
        sync_allowed=True,
        prefetchable=False,
        json_mode=True,
    ),
    "series_titles": ToolDef(
        tool_id="series_titles",
        result_field="suggestions",
        input_model=SeriesTitlesParams,
        system_prompt=_SERIES_TITLES_SYSTEM_PROMPT,
        context_builders=(campaign_context, _series_prev_session_context),
        build_prompt=_build_series_titles_prompt,
        parse_output=_parse_series_titles_output,
        sync_allowed=True,
        prefetchable=False,
        json_mode=True,
    ),
    "arc_suggester": ToolDef(
        tool_id="arc_suggester",
        result_field="arcs",
        input_model=ArcSuggesterParams,
        system_prompt=_ARC_SUGGESTER_SYSTEM_PROMPT,
        context_builders=(
            campaign_context,
            _arc_suggester_recent_context,
            _arc_suggester_arcs_context,
            _arc_suggester_threads_context,
            _arc_suggester_lore_context,
        ),
        build_prompt=_build_arc_suggester_prompt,
        parse_output=_parse_arc_suggester_output,
        # Prose-heavy, multi-source context → queued to Celery, never inline.
        sync_allowed=False,
        prefetchable=False,
        json_mode=True,
    ),
    "next_beat": ToolDef(
        tool_id="next_beat",
        result_field="beat",
        input_model=NextBeatParams,
        system_prompt=_NEXT_BEAT_SYSTEM_PROMPT,
        context_builders=(
            campaign_context,
            _next_beat_recap_context,
            _next_beat_arcs_context,
            _next_beat_threads_context,
            # Last, so what the GM wants sits closest to the instruction (#305).
            _next_beat_sheet_context,
        ),
        build_prompt=_build_next_beat_prompt,
        parse_output=_parse_next_beat_output,
        # One short line out: inline, like the other small tools.
        sync_allowed=True,
        prefetchable=False,
        json_mode=True,
    ),
}

# Each tool's output schema, attached once here so the registry above reads as
# it always has.
for _tool_id, _tool in list(GENERATOR_TOOLS.items()):
    GENERATOR_TOOLS[_tool_id] = replace(_tool, output_schema=_OUTPUT_SCHEMAS[_tool_id])
del _tool_id, _tool
