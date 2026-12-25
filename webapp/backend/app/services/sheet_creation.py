"""Start a character (lane 11 PR 15, #737; contract §3.8 routes #22–25;
D202, D85, owner answer Q7).

A character is started as a sheet with ``status='creating'``. From Members it
has no page yet (D202: the sheet belongs to the page, and **Finish** makes
the page); started on a person's page that has an empty sheet, it is that
page's. While it is being started:

- it is its player's and the GMs' alone (:func:`sheet_service.open_sheet`
  refuses anybody else with the 404 a missing sheet gets);
- it saves through the ordinary autosave (route #5), keeping no versions —
  its first version is the ``creation`` one Finish makes;
- ``source_ref["creation"]`` keeps who it is for (``for_user_id``), the
  character it is for if there already is one (``character_id``), and what
  the steps chose: a generator's method (``methods``), PF2e's boosts by
  source (``boosts``), and the content a step named (``picked``, for the
  browser's own use when the page is opened again).

**Steps** come from the definition (``steps``). A step is done when its
required fields have a value and each generator it fills is satisfied by
the method chosen for it; ``blocking`` says what is still wanted, in the
words the drawing uses ("Place the last free boost first."). A step's
``choose`` (an ancestry feat) is offered, and counted, but never blocks: with
no content loaded (owner answer Q1/Q8) it could not be met.

**Dice** (D85): only here and in levelling. A roll is made by the server,
kept in ``rolls_log`` with every die, and a method that allows no re-roll
refuses a second (409). Nothing about a roll is a version.

**Q7**: an unfinished character waits on Members as "Carry on with …" and
is cleared after 30 days without a change.
"""

from __future__ import annotations

import copy
import json
import uuid
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.campaign_character import CampaignCharacter
from app.models.content_pack import utcnow
from app.models.lore_entry import LoreEntry, LoreType
from app.models.sheet import CharacterSheet, CharacterSheetVersion
from app.models.user import User
from app.services import campaign_character_service, sheet_values, wiki_feed
from app.services import sheet_definitions_service as defs
from app.services import sheet_service as S
from app.services import wiki_audience, wiki_links
from app.services.audience_service import load_roster
from app.sheets import dice
from app.sheets.expr import ExprError, evaluate_in_context

#: Q7: an unfinished character is cleared after this long untouched.
KEEP_FOR = timedelta(days=30)
#: The RNG rolls use; ``None`` is ``secrets.SystemRandom``. Tests set it.
RNG: dice.RNG | None = None

ONE_ROLL = "This method allows one roll."
ONE_REROLL = "This method allows one re-roll."
FINISHED = "This character is already finished."
PICKED_MAX_BYTES = 20_000
ROLLS_MAX = 200


# ── The definition's generators and steps ────────────────────────────────────


def _segments_match(pattern: str, path: str) -> bool:
    a = pattern.split(".")
    b = path.split(".")
    return len(a) == len(b) and all(x == "*" or x == y for x, y in zip(a, b))


def targets(ctx: S.Ctx, pattern: str) -> list[str]:
    """The field paths *pattern* names (``abilities.*.score`` → the six), in
    the definition's order."""
    if "*" not in pattern:
        return [pattern] if pattern in ctx.fields else []
    return [p for p in ctx.fields if _segments_match(pattern, p)]


def _key_of(pattern: str, path: str) -> str:
    """The part of *path* the ``*`` of *pattern* stands for (``dex``)."""
    for x, y in zip(pattern.split("."), path.split(".")):
        if x == "*":
            return y
    return path


def generators(definition: Mapping[str, Any]) -> dict[str, list[dict]]:
    found = definition.get("generators")
    if not isinstance(found, Mapping):
        return {}
    return {
        str(k): [dict(m) for m in (g or {}).get("methods") or []]
        for k, g in found.items()
    }


def method_of(
    definition: Mapping[str, Any], generator: str, method: str | None
) -> dict | None:
    """A generator's method by its ``id``, else by its ``kind`` when only
    one method is of that kind."""
    methods = generators(definition).get(generator) or []
    if method is None:
        return methods[0] if len(methods) == 1 else None
    for m in methods:
        if m.get("id") == method:
            return m
    same = [m for m in methods if m.get("kind") == method]
    return same[0] if len(same) == 1 else None


def _method_id(m: Mapping[str, Any]) -> str:
    return str(m.get("id") or m.get("kind"))


def steps_of_definition(ctx: S.Ctx) -> list[dict]:
    raw = ctx.definition.get("steps") or []
    if raw:
        return [dict(s) for s in raw]
    # The generic sheet has no steps of its own: a name is all it asks.
    if "name" in ctx.fields:
        return [{"id": "name", "label": "Name", "fields": ["name"]}]
    return []


def _blank(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _value(ctx: S.Ctx, path: str, values: Mapping[str, Any]) -> Any:
    spec = ctx.fields.get(path) or {}
    if spec.get("type") == "entries":
        return [
            r
            for r in ctx.sheet.entries or []
            if isinstance(r, Mapping) and r.get("field") == path
        ]
    data = ctx.sheet.data or {}
    return data[path] if path in data else values.get(path)


def _rolls_for(sheet: CharacterSheet, generator: str, method: str) -> list[dict]:
    return [
        r
        for r in sheet.rolls_log or []
        if isinstance(r, Mapping)
        and r.get("generator") == generator
        and r.get("method") == method
    ]


def _count_words(n: int, one: str, many: str) -> str:
    return one if n == 1 else many.format(n=n)


def boost_counts(
    method: Mapping[str, Any], grid: Mapping[str, Any], keys: list[str]
) -> dict[str, int]:
    """PF2e's boosts by source, as modifiers: every attribute starts at +0,
    a flaw is −1, a boost +1 — and above ``partial_above`` a boost is
    partial, two partials making one."""
    above = method.get("partial_above")
    out: dict[str, int] = {}
    for k in keys:
        mod = -sum(1 for f in grid.get("flaws") or [] if f == k)
        partial = False
        for source in method.get("steps") or []:
            for b in grid.get(source) or []:
                if b != k:
                    continue
                if above is None or mod < above:
                    mod += 1
                elif partial:
                    mod += 1
                    partial = False
                else:
                    partial = True
        out[k] = mod
    return out


def _generator_why(
    ctx: S.Ctx, generator: str, paths: list[str], values: Mapping[str, Any]
) -> str | None:
    """What a generator's step still wants, or ``None`` when it is met."""
    creation = S.creation_of(ctx.sheet)
    methods = generators(ctx.definition).get(generator) or []
    chosen = (creation.get("methods") or {}).get(generator)
    method = method_of(ctx.definition, generator, chosen)
    if method is None:
        return "Choose how to set them first." if methods else None
    kind = method.get("kind")
    data = ctx.sheet.data or {}
    if kind == "boosts":
        grid = (creation.get("boosts") or {}).get(generator) or {}
        keys = [_key_of(generator, p) for p in paths]
        for source in method.get("steps") or []:
            placed = len(grid.get(source) or [])
            if source == "free":
                left = int(method.get("free") or 0) - placed
                if left > 0:
                    return _count_words(
                        left,
                        "Place the last free boost first.",
                        "Place the last {n} free boosts first.",
                    )
            elif source == "class" and placed < 1:
                return "Choose the class's boost first."
            elif placed < 1:
                return f"Place the {source}'s boosts first."
        cap = method.get("cap")
        counts = boost_counts(method, grid, keys)
        if cap is not None and any(v > cap for v in counts.values()):
            return f"No attribute may pass +{cap}."
        return None
    current = [data.get(p) for p in paths]
    unset = sum(1 for v in current if v is None)
    if kind == "array":
        if unset:
            return _count_words(
                unset, "Place the last number first.", "{n} numbers left to place."
            )
        if sorted(current) != sorted(method.get("values") or []):
            return "Use each number of the array once."
        return None
    if kind == "point_buy":
        if unset:
            return "Set every score first."
        lo, hi = method.get("floor"), method.get("ceil")
        if any(not isinstance(v, int) or v < lo or v > hi for v in current):
            return f"Keep each score from {lo} to {hi}."
        spent = sum(int((method.get("cost") or {}).get(str(v), 0)) for v in current)
        budget = int(method.get("budget") or 0)
        if spent > budget:
            return f"That spends {spent} of {budget} points."
        return None
    if kind in ("roll", "fixed"):
        rolls = _rolls_for(ctx.sheet, generator, _method_id(method))
        if not rolls:
            return "Roll first." if kind == "roll" else "Take the value first."
        totals = [r.get("total") for r in rolls[-1].get("results") or []]
        scalar = all(
            (ctx.fields.get(p) or {}).get("type") in ("int", "number", "modifier")
            for p in paths
        )
        if not scalar or len(totals) != len(paths):
            return None
        if unset:
            return _count_words(
                unset, "Assign the last roll first.", "Assign the last {n} rolls first."
            )
        if sorted(current) != sorted(totals):
            return "Use each roll once."
        return None
    return None


def _field_why(ctx: S.Ctx, path: str, values: Mapping[str, Any]) -> str | None:
    spec = ctx.fields.get(path) or {}
    if spec.get("required") and _blank(_value(ctx, path, values)):
        return f"{spec.get('label') or path} is still empty."
    return None


def _chosen(
    ctx: S.Ctx, choose: Mapping[str, Any], entries: list | None = None
) -> int | None:
    """How many of a step's ``choose`` are on the sheet (``from`` a kind);
    ``None`` when it can't be counted (``from`` a list path)."""
    src = choose.get("from")
    if not isinstance(src, Mapping):
        return None
    n = 0
    for row in (ctx.sheet.entries if entries is None else entries) or []:
        if not isinstance(row, Mapping) or row.get("kind") != src.get("kind"):
            continue
        category = src.get("category")
        fields = {
            **((row.get("snapshot") or {}).get("fields") or {}),
            **(row.get("fields") or {}),
        }
        if category and fields.get("category") not in (None, category):
            continue
        n += 1
    return n


def steps(ctx: S.Ctx, values: Mapping[str, Any]) -> list[dict]:
    """Route #22's ``steps``: each with ``done`` and, when not, ``blocking``
    (why)."""
    gens = generators(ctx.definition)
    out = []
    for step in steps_of_definition(ctx):
        why: str | None = None
        for pattern in step.get("fields") or []:
            paths = targets(ctx, str(pattern))
            generator = str(pattern) if pattern in gens else None
            if generator is None:
                generator = next(
                    (
                        (ctx.fields.get(p) or {}).get("generator")
                        for p in paths
                        if (ctx.fields.get(p) or {}).get("generator") in gens
                    ),
                    None,
                )
            if generator is not None:
                why = why or _generator_why(ctx, generator, paths, values)
                continue
            for p in paths:
                why = why or _field_why(ctx, p, values)
        choose = [
            {**dict(c), "chosen": _chosen(ctx, c)} for c in step.get("choose") or []
        ]
        item = {
            "id": step.get("id"),
            "label": step.get("label"),
            "fields": list(step.get("fields") or []),
            "choose": choose,
            "done": why is None,
        }
        if step.get("hint"):
            item["hint"] = step["hint"]
        if why is not None:
            item["blocking"] = why
        out.append(item)
    return out


def creation_out(ctx: S.Ctx, values: Mapping[str, Any]) -> dict[str, Any]:
    creation = S.creation_of(ctx.sheet)
    return {
        "steps": steps(ctx, values),
        "for_user_id": creation.get("for_user_id"),
        "character_id": creation.get("character_id"),
        "methods": dict(creation.get("methods") or {}),
        "boosts": copy.deepcopy(creation.get("boosts") or {}),
        "picked": copy.deepcopy(creation.get("picked") or {}),
    }


# ── The steps' own choices (route #5's ``creation``) ─────────────────────────


def apply_choices(change: S.Change, body: Mapping[str, Any]) -> None:
    """Keep what a step chose: a generator's method, PF2e's boosts by source
    (the server works the modifiers out from them), content a step named.
    Only while the character is being started."""
    ctx = change.ctx
    if ctx.sheet.status != "creating":
        raise S.SheetError(FINISHED, 409)
    creation = dict(change.source_ref.get("creation") or {})
    before = copy.deepcopy(creation)
    gens = generators(ctx.definition)
    for generator, method_id in (body.get("methods") or {}).items():
        where = f"creation.methods.{generator}"
        if generator not in gens:
            change.problems.append((where, "is not a generator of this sheet"))
            continue
        if method_id is None:
            creation.setdefault("methods", {}).pop(generator, None)
            continue
        method = method_of(ctx.definition, generator, str(method_id))
        if method is None:
            change.problems.append((where, "is not one of its methods"))
            continue
        creation.setdefault("methods", {})[generator] = _method_id(method)
    for generator, grid in (body.get("boosts") or {}).items():
        where = f"creation.boosts.{generator}"
        method = next(
            (m for m in gens.get(generator) or [] if m.get("kind") == "boosts"), None
        )
        if method is None or not isinstance(grid, Mapping):
            change.problems.append((where, "is not a sheet's boosts"))
            continue
        paths = targets(ctx, generator)
        keys = [_key_of(generator, p) for p in paths]
        sources = [*(method.get("steps") or []), "flaws"]
        clean: dict[str, list[str]] = {}
        bad = False
        for source, picks in grid.items():
            if source not in sources or not isinstance(picks, list):
                change.problems.append((f"{where}.{source}", "is not a source"))
                bad = True
                continue
            if len(picks) > 10 or any(k not in keys for k in picks):
                change.problems.append(
                    (f"{where}.{source}", f"names one of: {', '.join(keys)}")
                )
                bad = True
                continue
            if len(set(picks)) != len(picks):
                change.problems.append(
                    (f"{where}.{source}", "boosts a different attribute each time")
                )
                bad = True
                continue
            clean[source] = [str(k) for k in picks]
        if source_free := clean.get("free"):
            if len(source_free) > int(method.get("free") or 0):
                change.problems.append(
                    (f"{where}.free", f"is at most {method.get('free')} boosts")
                )
                bad = True
        if bad:
            continue
        creation.setdefault("boosts", {})[generator] = clean
        creation.setdefault("methods", {})[generator] = _method_id(method)
        counts = boost_counts(method, clean, keys)
        change.set_data({p: counts[_key_of(generator, p)] for p in paths})
    picked = body.get("picked")
    if isinstance(picked, Mapping):
        merged = dict(creation.get("picked") or {})
        for path, what in picked.items():
            if path not in ctx.fields:
                change.problems.append(
                    (f"creation.picked.{path}", "is not a field of this sheet")
                )
                continue
            if what is None:
                merged.pop(path, None)
            elif isinstance(what, Mapping):
                merged[path] = dict(what)
        if len(json.dumps(merged, default=str)) > PICKED_MAX_BYTES:
            change.problems.append(("creation.picked", "is too long"))
        else:
            creation["picked"] = merged
    if creation != before:
        change.source_ref["creation"] = creation
        change.changed = True


# ── Q7: clearing what was left ───────────────────────────────────────────────


async def clear_stale(db: AsyncSession, campaign_id: uuid.UUID) -> None:
    """Delete this campaign's creations idle past ``KEEP_FOR``. Called by the
    write routes; a read does not call it (#1206)."""
    await db.execute(
        delete(CharacterSheet).where(
            CharacterSheet.campaign_id == campaign_id,
            CharacterSheet.status == "creating",
            CharacterSheet.updated_at < utcnow() - KEEP_FOR,
        )
    )


async def purge_all_stale(db: AsyncSession) -> int:
    """Delete every campaign's creations idle past ``KEEP_FOR``; the daily
    Beat task's work. Returns the number removed. Does not commit."""
    result = await db.execute(
        delete(CharacterSheet).where(
            CharacterSheet.status == "creating",
            CharacterSheet.updated_at < utcnow() - KEEP_FOR,
        )
    )
    return result.rowcount or 0


# ── Route #22: start ─────────────────────────────────────────────────────────


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value is not None else None
    except ValueError:
        return None


async def _empty(db: AsyncSession, sheet: CharacterSheet) -> bool:
    """A sheet made from a page and never filled in: its name, nothing else,
    now or in any version of it, and no lock of the GM's. Starting over
    deletes the sheet with all of those (#1710)."""

    def bare(data: Any, entries: Any) -> bool:
        return not entries and set(data or {}) <= {"name"}

    if sheet.locked_paths or not bare(sheet.data, sheet.entries):
        return False
    kept = await db.execute(
        select(CharacterSheetVersion.data, CharacterSheetVersion.entries).where(
            CharacterSheetVersion.sheet_id == sheet.id
        )
    )
    return all(bare(data, entries) for data, entries in kept)


async def who_for(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    roster,
    viewer,
    user: User,
    for_user_id: uuid.UUID | None,
    character_id: uuid.UUID | None,
) -> tuple[uuid.UUID, CampaignCharacter | None]:
    """Whose character is being started, and which of their characters it is,
    when one is named: the rules route #22 and a Pathbuilder import (#1388)
    share. A GM may start one for anyone at the table, a player only for
    themselves."""
    for_user = for_user_id or user.id
    if for_user != user.id and not viewer.is_gm:
        raise S.SheetError("Only a GM can start a character for someone else.", 403)
    if for_user not in roster.people:
        raise S.SheetError(
            "They aren't at this table.",
            422,
            [{"path": "for_user_id", "message": "is not a member of this campaign"}],
        )
    character = None
    if character_id is not None:
        character = await db.get(CampaignCharacter, character_id)
        if character is None or character.campaign_id != campaign_id:
            raise S.SheetError("Character not found.", 404)
        if for_user_id is None:
            for_user = character.user_id
        if character.user_id != for_user or (for_user != user.id and not viewer.is_gm):
            raise S.SheetError("That character isn't theirs.", 403)
    return for_user, character


async def made_by_request(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user: User,
    request_id: uuid.UUID | str | None,
    status: str,
) -> CharacterSheet | None:
    """The character *user* already made with *request_id*, if it is still
    *status*. A page asks again when an answer was lost, and must not get a
    second character for it (#1753). Two at once take turns, so the later one
    sees what the first made."""
    if request_id is None:
        return None
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"sheet-request:{user.id}:{request_id}"},
    )
    return await db.scalar(
        select(CharacterSheet).where(
            CharacterSheet.campaign_id == campaign_id,
            CharacterSheet.created_by == user.id,
            CharacterSheet.status == status,
            CharacterSheet.source_ref["request_id"].astext == str(request_id),
        )
    )


async def start(
    db: AsyncSession, campaign_id: uuid.UUID, user: User, body: Mapping[str, Any]
) -> tuple[dict, bool]:
    """Route #22. ``(answer, made)``: *made* is false when the page already
    had a character being started, which is then carried on."""
    await clear_stale(db, campaign_id)
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(user.id)
    if not viewer.is_member:
        raise S.SheetError("You aren't a member of this campaign.", 403)
    request_id = body.get("request_id")
    again = await made_by_request(db, campaign_id, user, request_id, "creating")
    if again is not None:
        ctx = await S.open_sheet(db, campaign_id, again.id, user)
        return await _answer(db, ctx), False
    for_user, character = await who_for(
        db,
        campaign_id,
        roster,
        viewer,
        user,
        body.get("for_user_id"),
        body.get("character_id"),
    )
    entry_id = body.get("lore_entry_id") or (character and character.lore_entry_id)
    entry = None
    if entry_id is not None:
        entry = await S._readable_page(db, campaign_id, entry_id, viewer)
        if entry is None:
            raise S.SheetError("Wayside Table can't find that page.", 404)
        if getattr(entry.entry_type, "value", entry.entry_type) != "player_character":
            raise S.SheetError("A character is started on a character's page.", 422)
        if not (viewer.is_gm or roster.plays_page(user.id, entry.id)):
            raise S.SheetError(
                "Only a GM or the character's player can start this character.", 403
            )
        existing = await db.scalar(
            select(CharacterSheet)
            .where(CharacterSheet.lore_entry_id == entry.id)
            .with_for_update()
        )
        if existing is not None:
            if existing.status == "creating":
                ctx = await S.open_sheet(db, campaign_id, existing.id, user)
                return await _answer(db, ctx), False
            if not await _empty(db, existing):
                raise S.SheetError("This page already has a sheet.", 409)
            # An empty sheet is started over, where it is.
            await db.delete(existing)
            await db.flush()
    campaign = await db.get(Campaign, campaign_id)
    ref = await defs.for_campaign(db, campaign, "character")
    cd = await defs.compiled(db, ref)
    fields = S.fields_of(cd)
    data: dict[str, Any] = {}
    # A required field with a default starts at it (level 1).
    for path, spec in fields.items():
        if spec.get("required") and spec.get("default") is not None:
            clean, found = sheet_values.check(
                spec, spec["default"], path, scales=cd.scales
            )
            if not found:
                data[path] = clean
    # The sheet's own name is read by everyone who reads the sheet, so it
    # starts at what the table calls the page (#877; ``sheet_service`` names
    # a block the same way).
    name = body.get("name") or (
        wiki_audience.table_title(entry) if entry is not None else None
    )
    name = name or (character.name if character is not None else None)
    name_spec = fields.get("name")
    if name and name_spec is not None and name_spec.get("type") == "str":
        limit = name_spec.get("max_length") or sheet_values.STR_MAX
        data["name"] = str(name).strip()[:limit]
    now = utcnow()
    sheet = CharacterSheet(
        id=uuid.uuid4(),
        campaign_id=campaign_id,
        lore_entry_id=entry.id if entry is not None else None,
        definition_id=ref.id,
        system_id=ref.system_id,
        entity_kind="character",
        definition_version=ref.version,
        status="creating",
        data=data,
        entries=[],
        resources={},
        overrides={},
        field_visibility={},
        locked_paths=[],
        rolls_log=[],
        source_ref={
            "creation": {
                "for_user_id": str(for_user),
                "character_id": str(character.id) if character is not None else None,
                "started_by": str(user.id),
                "methods": {},
                "boosts": {},
                "picked": {},
            },
            **({"request_id": str(request_id)} if request_id else {}),
        },
        version=1,
        resources_rev=0,
        created_by=user.id,
        updated_by=user.id,
        created_at=now,
        updated_at=now,
    )
    db.add(sheet)
    await db.flush()
    ctx = await S.open_sheet(db, campaign_id, sheet.id, user)
    return await _answer(db, ctx), True


async def _answer(db: AsyncSession, ctx: S.Ctx) -> dict:
    out = await S.sheet_out(db, ctx)
    return {"sheet": out, "steps": out["creation"]["steps"]}


async def read(db: AsyncSession, ctx: S.Ctx) -> dict:
    """The additive read of a character being started (its page reloads
    from here): route #22's answer."""
    if ctx.sheet.status != "creating":
        raise S.SheetError(FINISHED, 409)
    return await _answer(db, ctx)


async def waiting(
    db: AsyncSession, campaign_id: uuid.UUID, user: User
) -> list[dict[str, Any]]:
    """Members' "Carry on with …" (Q7): the characters still being started
    that this reader may carry on — their own, and every one for a GM.
    A read: creations past ``KEEP_FOR`` are left out of the list here and
    deleted by the daily sweep (#1206)."""
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(user.id)
    rows = (
        await db.scalars(
            select(CharacterSheet)
            .where(
                and_(
                    CharacterSheet.campaign_id == campaign_id,
                    CharacterSheet.status == "creating",
                    CharacterSheet.updated_at >= utcnow() - KEEP_FOR,
                )
            )
            .order_by(CharacterSheet.updated_at.desc())
        )
    ).all()
    out = []
    for sheet in rows:
        creation = S.creation_of(sheet)
        mine = creation.get("for_user_id") == str(user.id)
        if not (mine or viewer.is_gm):
            continue
        for_user = _uuid(creation.get("for_user_id"))
        name = (sheet.data or {}).get("name")
        out.append(
            {
                "sheet_id": sheet.id,
                "name": name if isinstance(name, str) and name.strip() else None,
                "for_user_id": for_user,
                "for_name": roster.name(for_user) if for_user else None,
                "character_id": _uuid(creation.get("character_id")),
                "lore_entry_id": sheet.lore_entry_id,
                "updated_at": sheet.updated_at,
                "clears_at": sheet.updated_at + KEEP_FOR,
            }
        )
    return out


# ── Route #23: roll ──────────────────────────────────────────────────────────


def _resolver(ctx: S.Ctx, values: Mapping[str, Any]):
    data = ctx.sheet.data or {}

    def resolve(path: str) -> Any:
        return values[path] if path in values else data.get(path)

    return resolve


async def roll(db: AsyncSession, ctx: S.Ctx, body: Mapping[str, Any]) -> dict[str, Any]:
    """Route #23: roll a generator's method on the server, keep it in
    ``rolls_log`` (every die, the dropped ones marked), and say whether
    another is allowed. D85: only while the character is being started, or
    for a level (levelling)."""
    S._editor(ctx)
    level = body.get("level")
    if ctx.sheet.status != "creating" and level is None:
        raise S.SheetError(
            "Dice are rolled when a character is started or levels up.", 409
        )
    generator = str(body.get("generator") or "")
    if generator not in generators(ctx.definition):
        raise S.SheetError(
            "This sheet rolls nothing for that.",
            422,
            [{"path": "generator", "message": "is not a generator of this sheet"}],
        )
    if ctx.sheet.status != "creating":
        # Levelling (lane 11 PR 16): the level being reached, by someone who
        # may level the character, its own hit-point die only.
        from app.services import sheet_levelup

        found = await S.resolve_entries(db, ctx.campaign.id, ctx.sheet.entries or [])
        now = S.run(ctx, S._state(ctx.sheet), found).get("values") or {}
        sheet_levelup.check_roll(ctx, int(level), generator, now)
    method = method_of(ctx.definition, generator, body.get("method"))
    if method is None:
        raise S.SheetError(
            "That isn't one of its methods.",
            422,
            [{"path": "method", "message": "is not one of the generator's methods"}],
        )
    kind = method.get("kind")
    if kind not in ("roll", "fixed"):
        raise S.SheetError(
            f"{method.get('label') or kind} isn't rolled.",
            422,
            [{"path": "method", "message": "is not rolled"}],
        )
    method_id = _method_id(method)
    earlier = [
        r
        for r in _rolls_for(ctx.sheet, generator, method_id)
        if r.get("level") == level
    ]
    reroll = method.get("reroll") or "none"
    if kind == "roll" and earlier:
        if reroll == "none":
            raise S.SheetError(ONE_ROLL, 409)
        if reroll == "once" and len(earlier) >= 2:
            raise S.SheetError(ONE_REROLL, 409)
    if len(ctx.sheet.rolls_log or []) >= ROLLS_MAX:
        raise S.SheetError("This sheet has kept as many rolls as it can.", 409)
    resolved = await S.resolve_entries(db, ctx.campaign.id, ctx.sheet.entries or [])
    evaluation = S.run(ctx, S._state(ctx.sheet), resolved)
    values = evaluation.get("values") or {}
    resolve = _resolver(ctx, values)
    expr = str(method.get("expr") or "")
    results = []
    if kind == "fixed":
        context = {
            "data": {**(ctx.sheet.data or {}), **values},
            "tables": ctx.definition.get("tables") or {},
        }
        try:
            total = evaluate_in_context(expr, context)
        except ExprError:
            total = None
        if not isinstance(total, (int, float)) or isinstance(total, bool):
            raise S.SheetError("That value can't be worked out yet.", 422)
        results.append({"dice": [], "total": int(total)})
    else:
        for _ in range(int(method.get("times") or 1)):
            try:
                rolled = dice.roll(expr, rng=RNG, resolve=resolve)
            except dice.DiceError as exc:
                raise S.SheetError(
                    f"Those dice can't be rolled: {exc.message}.", 422
                ) from None
            found = []
            for term in rolled["terms"]:
                if term["kind"] != "dice":
                    continue
                sides = _sides(term["notation"])
                found.extend(
                    {"sides": sides, "value": d["value"], "dropped": d["dropped"]}
                    for d in term["dice"]
                )
            results.append({"dice": found, "total": rolled["total"]})
    record: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "generator": generator,
        "method": method_id,
        "kind": kind,
        "expr": expr,
        "resolved": dice.substitute(expr, resolve) if kind == "roll" else expr,
        "results": results,
        "at": utcnow().isoformat(),
        "by": {"id": str(ctx.user.id), "name": ctx.roster.name(ctx.user.id)},
    }
    if body.get("step") is not None:
        record["step"] = str(body["step"])
    if level is not None:
        record["level"] = level
    ctx.sheet.rolls_log = [*(ctx.sheet.rolls_log or []), record]
    if ctx.sheet.status == "creating":
        creation = S.creation_of(ctx.sheet)
        methods = dict(creation.get("methods") or {})
        if methods.get(generator) != method_id:
            methods[generator] = method_id
            ctx.sheet.source_ref = {
                **(ctx.sheet.source_ref or {}),
                "creation": {**creation, "methods": methods},
            }
    ctx.sheet.updated_at = utcnow()
    await db.flush()
    after = len(earlier) + 1
    allowed = kind == "fixed" or reroll == "any" or (reroll == "once" and after < 2)
    return {"roll": record, "reroll_allowed": allowed}


def _sides(notation: str) -> int:
    """``4d6kh3`` → 6."""
    after = notation.split("d", 1)[1]
    digits = ""
    for ch in after:
        if not ch.isdigit():
            break
        digits += ch
    return int(digits or 0)


# ── Route #24: finish ────────────────────────────────────────────────────────


def _page_body(ctx: S.Ctx) -> str:
    """The prose sections the sheet reads from the page (D81), empty and
    named."""
    seen: list[str] = []
    views = ctx.definition.get("views") or {}
    editions = views.get("sheet_editions") or {}
    rules = getattr(ctx.campaign, "dnd5e_rules", None)
    pages = editions.get(str(rules)) if rules is not None else None
    if not pages:
        pages = views.get("sheet") or []

    def named(page_list) -> list[str]:
        return [
            str(block.get("field"))
            for page in page_list or []
            for group in page.get("groups") or []
            for block in group.get("blocks") or []
            if isinstance(block, Mapping) and block.get("field")
        ]

    # In the order the sheet shows them: a stored definition's maps have
    # lost their order (JSONB), its views' lists have not.
    mine = named(pages)
    # A field only another rules edition's sheet shows (the 2014 sheet's
    # Ideals, in a 2024 campaign) gets no empty heading on this page (#1513).
    elsewhere = {
        f
        for other in [views.get("sheet") or [], *editions.values()]
        for f in named(other)
    } - set(mine)
    shown = [ctx.fields.get(f) or {} for f in mine]
    rest = [spec for path, spec in ctx.fields.items() if path not in elsewhere]
    for spec in [*shown, *rest]:
        section = spec.get("wiki_section")
        if spec.get("type") == "richtext" and section and section not in seen:
            seen.append(str(section))
    return "\n".join(f"## {s}\n" for s in seen)


async def make_page(db: AsyncSession, ctx: S.Ctx, name: str) -> LoreEntry:
    """A new player character's page (D202), with the prose sections the
    sheet reads from it, indexed and announced like any page."""
    entry = LoreEntry(
        id=uuid.uuid4(),
        campaign_id=ctx.campaign.id,
        created_by=ctx.user.id,
        entry_type=LoreType.player_character,
        title=name,
        body=_page_body(ctx),
    )
    db.add(entry)
    await db.flush()
    await wiki_links.index_page(db, entry)
    await wiki_links.relink(db, ctx.campaign.id)
    await wiki_feed.record_event(db, entry, "created", actor_id=ctx.user.id)
    return entry


async def link_character(
    db: AsyncSession,
    ctx: S.Ctx,
    entry: LoreEntry,
    for_user: uuid.UUID,
    character_id: uuid.UUID | None,
    name: str,
) -> uuid.UUID | None:
    """Point the named character at *entry*, or make one for *for_user* when
    nobody plays the page yet. Answers the character's id (None when the page
    was already someone's)."""
    try:
        if character_id is not None:
            character = await db.get(CampaignCharacter, character_id)
            if character is None:
                raise S.SheetError("That character has gone.", 409)
            if character.lore_entry_id != entry.id:
                await campaign_character_service.update_character(
                    db,
                    character,
                    fields={"lore_entry_id": entry.id},
                    actor_id=ctx.user.id,
                )
        elif not ctx.roster.plays_page(for_user, entry.id):
            character = await campaign_character_service.create_character(
                db,
                ctx.campaign.id,
                for_user,
                name=name,
                lore_entry_id=entry.id,
                actor_id=ctx.user.id,
            )
            character_id = character.id
    except ValueError as exc:
        raise S.SheetError(str(exc), 422) from None
    return character_id


async def finish(db: AsyncSession, ctx: S.Ctx, expected_version: int) -> dict[str, Any]:
    """Route #24: the page (made now if there is none, D202), the character
    (linked, or made), status active, and the sheet's first version."""
    S._editor(ctx)
    sheet = ctx.sheet
    if sheet.status != "creating":
        raise S.SheetError(FINISHED, 409)
    if expected_version != sheet.version:
        raise S.SheetChanged()
    resolved = await S.resolve_entries(db, ctx.campaign.id, sheet.entries or [])
    evaluation = S.run(ctx, S._state(sheet), resolved)
    unfinished = [
        s for s in steps(ctx, evaluation.get("values") or {}) if not s["done"]
    ]
    if unfinished:
        names = ", ".join(str(s["label"]) for s in unfinished)
        raise S.SheetError(
            f"Some steps aren't finished yet: {names}.",
            422,
            [{"path": str(s["id"]), "message": s["blocking"]} for s in unfinished],
        )
    creation = S.creation_of(sheet)
    for_user = _uuid(creation.get("for_user_id")) or ctx.user.id
    name = str((sheet.data or {}).get("name") or "").strip() or "New character"
    entry = ctx.entry
    if entry is None:
        entry = await make_page(db, ctx, name)
    character_id = await link_character(
        db, ctx, entry, for_user, _uuid(creation.get("character_id")), name
    )
    now = utcnow()
    sheet.lore_entry_id = entry.id
    sheet.status = "active"
    sheet.version = (sheet.version or 0) + 1
    sheet.updated_by = ctx.user.id
    sheet.updated_at = now
    source_ref = dict(sheet.source_ref or {})
    source_ref["creation"] = {
        **creation,
        "character_id": str(character_id) if character_id else None,
        "finished_at": now.isoformat(),
    }
    sheet.source_ref = source_ref
    await S.record_version(
        db, sheet, "creation", ctx.user.id, "Started the character", now=now
    )
    await db.flush()
    fresh = await S.open_sheet(db, ctx.campaign.id, sheet.id, ctx.user)
    state = S._state(fresh.sheet)
    evaluation = S.run(fresh, state, resolved)
    await S.write_projection(db, fresh, state, evaluation)
    out = await S.sheet_out(db, fresh, resolved=resolved, evaluation=evaluation)
    return {**out, "lore_entry_id": entry.id, "character_id": character_id}


# ── Route #25: throw it away ─────────────────────────────────────────────────


async def discard(db: AsyncSession, ctx: S.Ctx) -> None:
    S._editor(ctx)
    if ctx.sheet.status != "creating":
        raise S.SheetError("Only a character still being started can be deleted.", 409)
    await db.delete(ctx.sheet)
    await db.flush()


def feat_choice(
    ctx: S.Ctx, category: Any, entries: list
) -> tuple[Mapping[str, Any], int] | None:
    """A step's ``choose`` of feats of *category*, with how many are chosen
    already, when this sheet is being started; else ``None`` (D291)."""
    if ctx.sheet.status != "creating" or not category:
        return None
    for step in steps_of_definition(ctx):
        for c in step.get("choose") or []:
            src = c.get("from")
            if (
                isinstance(src, Mapping)
                and src.get("kind") == "feat"
                and src.get("category") == category
            ):
                return c, _chosen(ctx, c, entries) or 0
    return None
