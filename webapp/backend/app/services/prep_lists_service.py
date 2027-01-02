"""What Prep makes without AI (#1858): an NPC, a voice, and random tables.

An NPC and a voice are drawn from :mod:`app.prep_lists` and kept as the same
kind of run the AI's are (``instant_npc``, ``npc_voice``), so History, the
shelf, a sheet and Foundry treat them alike. No route here calls a model, so
none asks whether AI is on.
"""

import random
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.campaign_table import CampaignTable
from app.models.generation_result import GENERATION_STATUS_READY, GenerationResult
from app.models.lore_entry import LoreEntry, LoreType
from app.names import generate
from app.names.kinds import people_styles
from app.names.pronouns import (
    FAE,
    HE,
    HE_THEY,
    SHE,
    SHE_THEY,
    THEY,
    XE,
    ZE,
    MixError,
    PronounSet,
    custom_set,
    family_of,
    parse_mix,
    reading_for,
    roll,
)
from app.prep_lists import draw
from app.prep_lists.tables import BY_ID, TABLES
from app.services import generation_result_service, name_service

NPC_TOOL = "instant_npc"
VOICE_TOOL = "npc_voice"
TABLE_TOOL = "random_table"

NAME_MAX = 120
RESULT_MAX = 300
RESULTS_MAX = 200
TABLES_MAX = 200

#: How often an NPC is given a human name; the rest share the other peoples.
_HUMANS = ("hearth", "sun", "north")
_HUMAN_SHARE = 0.6

_LABELS = {s.label: s for s in (SHE, HE, THEY, SHE_THEY, HE_THEY)}
_SUBJECTS = {s.subject: s for s in (SHE, HE, THEY, XE, ZE, FAE)}


class ListError(ValueError):
    """A request that can't be met, in words for the GM."""


def pronouns_of(label: str | None) -> PronounSet:
    """The set a page's Pronouns field names; they/them when it can't be read."""
    text = " ".join(str(label or "").lower().split())
    if text in _LABELS:
        return _LABELS[text]
    forms = [f.strip() for f in text.split("/")]
    if len(forms) == 5:
        try:
            return custom_set(forms)
        except MixError:
            return THEY
    known = _SUBJECTS.get(forms[0])
    return known if known and forms[1:2] == [known.object] else THEY


def _cues(voice: dict) -> list[str]:
    """A voice as the list of lines every other surface reads."""
    return [
        f"Speech: {voice['speech']}",
        f"Habit: {voice['habit']}",
        f"Says: “{voice['says']}”",
    ]


async def make_npc(
    db: AsyncSession,
    campaign: Campaign,
    *,
    session_id: uuid.UUID | None,
    user_id: uuid.UUID,
    rng: random.Random | None = None,
) -> GenerationResult:
    rng = rng or random.Random()
    who = roll(parse_mix(campaign.pronoun_mix), rng)
    from app.services.generation_service import _campaign_system_key

    others = [
        s for s in people_styles(_campaign_system_key(campaign)) if s not in _HUMANS
    ]
    human = rng.random() < _HUMAN_SHARE or not others
    style = rng.choice(_HUMANS if human else others)
    names = generate(
        style,
        1,
        rng=rng,
        exclude=await name_service.excluded_keys(db, campaign.id),
        reading=reading_for(who, rng),
        family=family_of(who),
    )
    if not names:
        raise ListError("Wayside Table couldn't find a new name. Try again.")
    await name_service.record_offers(db, campaign.id, names)
    npc = {"name": names[0], "pronouns": who.label, **draw.npc_lines(who, rng)}
    return await generation_result_service.create_result(
        db,
        campaign_id=campaign.id,
        tool_id=NPC_TOOL,
        params={"from": "lists"},
        status=GENERATION_STATUS_READY,
        output={"npcs": [npc]},
        session_id=session_id,
        created_by=user_id,
    )


async def make_voice(
    db: AsyncSession,
    campaign: Campaign,
    entry_id: uuid.UUID,
    *,
    session_id: uuid.UUID | None,
    user_id: uuid.UUID,
    rng: random.Random | None = None,
) -> GenerationResult:
    entry = await db.get(LoreEntry, entry_id)
    if (
        entry is None
        or entry.campaign_id != campaign.id
        or entry.deleted_at is not None
        or entry.entry_type != LoreType.npc
    ):
        raise ListError("Wayside Table can't find that NPC in this campaign.")
    who = pronouns_of(entry.pronouns)
    voice = draw.voice_lines(who, rng or random.Random())
    return await generation_result_service.create_result(
        db,
        campaign_id=campaign.id,
        tool_id=VOICE_TOOL,
        params={"from": "lists", "entry_id": str(entry.id), "pronouns": who.label},
        status=GENERATION_STATUS_READY,
        output={**voice, "cues": _cues(voice)},
        session_id=session_id,
        created_by=user_id,
    )


async def change_line(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    result_id: uuid.UUID,
    field: str,
    *,
    rng: random.Random | None = None,
) -> GenerationResult | None:
    """Replace 1 line of a made NPC or voice, in the run itself. None: no such run."""
    run = await db.scalar(
        select(GenerationResult)
        .where(
            GenerationResult.id == result_id,
            GenerationResult.campaign_id == campaign_id,
            GenerationResult.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if run is None:
        return None
    rng = rng or random.Random()
    output = dict(run.output or {})
    npcs = output.get("npcs")
    if run.tool_id == NPC_TOOL and isinstance(npcs, list) and len(npcs) == 1:
        held, lists = dict(npcs[0]), draw.NPC_LINES
        who = pronouns_of(held.get("pronouns"))
    elif run.tool_id == VOICE_TOOL and "speech" in output:
        held, lists = output, draw.VOICE_LINES
        who = pronouns_of((run.params or {}).get("pronouns"))
    else:
        raise ListError("Nothing in this result can be changed here.")
    if field not in lists:
        raise ListError("Wayside Table has no list for that line.")
    held[field] = draw.line(lists[field], who, rng, instead_of=held.get(field))
    # A new object, so the JSON column is seen to change.
    run.output = (
        {**output, "npcs": [held]}
        if run.tool_id == NPC_TOOL
        else {**held, "cues": _cues(held)}
    )
    await db.commit()
    await db.refresh(run)
    return run


# ── Random tables ────────────────────────────────────────────────────────────


def clean_table(name: object, results: object) -> tuple[str, list[str]]:
    """A table as it is kept: 1 line each, no blanks. Raises :class:`ListError`."""
    if not isinstance(name, str) or not isinstance(results, list):
        raise ListError("A table needs a name and its results.")
    name = " ".join(name.split())
    if not name:
        raise ListError("Name the table.")
    if len(name) > NAME_MAX:
        raise ListError(f"A table's name can be up to {NAME_MAX} characters.")
    kept = [" ".join(r.split()) for r in results if isinstance(r, str)]
    kept = [r for r in kept if r]
    if not kept:
        raise ListError("Add at least 1 result.")
    if len(kept) > RESULTS_MAX:
        raise ListError(f"A table can have up to {RESULTS_MAX} results.")
    if any(len(r) > RESULT_MAX for r in kept):
        raise ListError(f"Each result can be up to {RESULT_MAX} characters.")
    return name, kept


def table_wire(row: CampaignTable) -> dict:
    return {"id": str(row.id), "name": row.name, "results": row.results}


async def own_tables(db: AsyncSession, campaign_id: uuid.UUID) -> list[CampaignTable]:
    return list(
        await db.scalars(
            select(CampaignTable)
            .where(CampaignTable.campaign_id == campaign_id)
            .order_by(func.lower(CampaignTable.name), CampaignTable.created_at)
        )
    )


def written_tables() -> list[dict]:
    return [{"id": t.id, "name": t.name, "results": list(t.results)} for t in TABLES]


async def own_table(
    db: AsyncSession, campaign_id: uuid.UUID, table_id: uuid.UUID
) -> CampaignTable | None:
    row = await db.get(CampaignTable, table_id)
    return row if row is not None and row.campaign_id == campaign_id else None


async def create_table(
    db: AsyncSession, campaign_id: uuid.UUID, name: object, results: object
) -> CampaignTable:
    name, results = clean_table(name, results)
    held = await db.scalar(
        select(func.count())
        .select_from(CampaignTable)
        .where(CampaignTable.campaign_id == campaign_id)
    )
    if held >= TABLES_MAX:
        raise ListError(f"A campaign can have up to {TABLES_MAX} tables of its own.")
    row = CampaignTable(campaign_id=campaign_id, name=name, results=results)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def update_table(
    db: AsyncSession, row: CampaignTable, name: object, results: object
) -> CampaignTable:
    row.name, row.results = clean_table(name, results)
    await db.commit()
    await db.refresh(row)
    return row


async def keep_table(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    table_id: str,
    *,
    session_id: uuid.UUID | None,
    user_id: uuid.UUID,
) -> GenerationResult | None:
    """The table as a run, so a sheet or a shelf can hold it. None: no such table."""
    written = BY_ID.get(table_id)
    if written is not None:
        name, results = written.name, list(written.results)
    else:
        try:
            row = await own_table(db, campaign_id, uuid.UUID(table_id))
        except ValueError:
            row = None
        if row is None:
            return None
        name, results = row.name, row.results
    return await generation_result_service.create_result(
        db,
        campaign_id=campaign_id,
        tool_id=TABLE_TOOL,
        params={"from": "lists", "prompt": name, "die_size": len(results)},
        status=GENERATION_STATUS_READY,
        output={
            "die_size": len(results),
            "entries": [{"roll": i, "text": r} for i, r in enumerate(results, 1)],
        },
        session_id=session_id,
        created_by=user_id,
    )


# ── A campaign's file ────────────────────────────────────────────────────────


async def export_tables(db: AsyncSession, campaign_id: uuid.UUID) -> list[dict]:
    return [
        {"name": t.name, "results": t.results}
        for t in await own_tables(db, campaign_id)
    ]


def rows_from_file(campaign_id: uuid.UUID, tables: list) -> list[CampaignTable]:
    """The file's tables as rows. 1 that couldn't be saved here is left out."""
    rows = []
    for t in tables:
        if not isinstance(t, dict):
            continue
        try:
            name, results = clean_table(t.get("name"), t.get("results"))
        except ListError:
            continue
        rows.append(CampaignTable(campaign_id=campaign_id, name=name, results=results))
    return rows
