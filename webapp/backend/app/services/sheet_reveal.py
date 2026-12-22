"""Show the table, Take it back, and Make a block (lane 11 PR 12, #737;
contract §3.8 routes #15–18; D206, IS-420, IS-421).

**Show the table is for good (D206).** The GM ticks the definition's
``reveal`` groups ("Name, level and traits", "Strikes: names only"…) and each
becomes the **party**'s: the group's audience is stored in the sheet's
``field_visibility`` under the group's id, and any audience set on one of its
fields by hand gives way to it, so what was ticked is what the party reads —
on the page, in search, and on the player side of the card — from then on. A
field that is the GMs' by its definition and in no group ("GM notes") is
never offered. The change is a saved version of the sheet, like any other.

**While a session is being played** it is also shown *now*: a live reveal of
the page (``handout_service.create_reveal``, piece "Stat block", audience the
party) whose ``player_text`` is the lines the party can read, frozen as
shown; it lands on the players' table and, if asked, in the campaign's
Discord channel. That reveal opens **nothing else** on the page — unlike a
handout's, it does not make the page readable (``handout_service``).

**Take it back** turns the groups (all of them, unless named) back to the
GMs' and takes every live stat-block reveal of the page down, the way a
handout's is taken down (D238: the other GMs are told; the bot deletes its
post).

**Make a block** (IS-421) copies a character's sheet into a new NPC page's
creature sheet: the creature definition's ``project_from.character``
expressions, evaluated over the character as it is now. It is a copy — the
block never reads the character again.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.lore_entry import LoreType
from app.models.notification import NotificationKind
from app.models.session import Session, SessionStatus
from app.models.shelf_reveal import (
    REVEAL_KIND_STAT_BLOCK,
    REVEAL_TARGET_DISCORD,
    REVEAL_TARGET_PLAYERS,
    REVEAL_TARGET_SCREEN,
    ShelfReveal,
)
from app.services import (
    handout_service,
    sheet_projection,
    sheet_values,
    table_screen_service,
    wiki_audience,
)
from app.services import sheet_definitions_service as defs
from app.services.audience_service import (
    AUDIENCE_GM,
    AUDIENCE_PARTY,
    AUDIENCE_TABLE,
    Audience,
    audience_from_json,
)
from app.services.sheet_service import (
    Change,
    Ctx,
    SheetError,
    _save,
    ext_for,
    fields_of,
    make_sheet,
    resolve_entries,
)
from app.sheets import legacy
from app.sheets.evaluator import evaluate_expr, scope
from app.sheets.validator import row_columns

GM_ONLY_REVEAL = "Only a GM can show the table."
NEVER_SHOWN = "never:"


def _gm(ctx: Ctx) -> None:
    if not ctx.access.can_reveal:
        raise SheetError(GM_ONLY_REVEAL, 403)


# ── What can be shown ────────────────────────────────────────────────────────


def _group_keys(ctx: Ctx, specs: list[str]) -> list[str]:
    """The paths a group's field specs name on this sheet (a ``*`` segment
    made the fields it matches); a column spec (``strikes[*].name``) as
    it is."""
    out: list[str] = []
    for spec in specs:
        found = [p for p in ctx.fields if sheet_projection._spec_matches(spec, p)]
        out.extend(found or [spec])
    return out


def _shown(ctx: Ctx, keys: list[str]) -> bool:
    visibility = ctx.visibility()
    for key in keys:
        try:
            kind = audience_from_json(visibility.audience_json(key)).kind
        except (ValueError, TypeError):
            return False
        if kind not in (AUDIENCE_TABLE, AUDIENCE_PARTY):
            return False
    return bool(keys)


def groups(ctx: Ctx) -> list[dict[str, Any]]:
    """The definition's ``reveal`` groups, each with whether the party reads
    it now; then each field that is the GMs' by definition and in no group,
    as a group that is never shown ("GM notes")."""
    out: list[dict[str, Any]] = []
    covered: set[str] = set()
    for group in ctx.definition.get("reveal") or []:
        if not isinstance(group, Mapping) or not group.get("id"):
            continue
        keys = _group_keys(ctx, [str(f) for f in group.get("fields") or []])
        covered.update(keys)
        out.append(
            {
                "id": str(group["id"]),
                "label": str(group.get("label") or group["id"]),
                "shown": _shown(ctx, keys),
                "gm_only": False,
            }
        )
    for path, spec in ctx.fields.items():
        if spec.get("audience") == AUDIENCE_GM and path not in covered:
            out.append(
                {
                    "id": f"{NEVER_SHOWN}{path}",
                    "label": str(spec.get("label") or path),
                    "shown": False,
                    "gm_only": True,
                }
            )
    return out


async def playing_session(db: AsyncSession, campaign_id: uuid.UUID) -> Session | None:
    """The campaign's session being played now, if any (the latest begun)."""
    return await db.scalar(
        select(Session)
        .where(
            Session.campaign_id == campaign_id,
            Session.status == SessionStatus.in_progress,
        )
        .order_by(Session.started_at.desc().nulls_last(), Session.updated_at.desc())
        .limit(1)
    )


def _can_discord(ctx: Ctx) -> bool:
    return bool(ctx.campaign.guild_id and ctx.campaign.notification_channel_id)


def targets(
    ctx: Ctx, session: Session | None, screen_paired: bool = False
) -> list[dict[str, Any]]:
    """Where a live showing goes (D36: the page draws only those that can
    work): the players' table always; Discord when the campaign has a
    channel and a session is being played; the shared screen (#1552) only
    while one is paired."""
    discord: dict[str, Any] = {"id": REVEAL_TARGET_DISCORD, "can": False}
    if not _can_discord(ctx):
        discord["why"] = "This campaign has no Discord channel."
    elif session is None:
        discord["why"] = "Discord hears of it only while a session is being played."
    else:
        discord["can"] = True
    out = [{"id": REVEAL_TARGET_PLAYERS, "can": True}, discord]
    if screen_paired:
        out.append({"id": REVEAL_TARGET_SCREEN, "can": True})
    return out


async def _live(db: AsyncSession, ctx: Ctx) -> list[ShelfReveal]:
    rows = await db.execute(
        select(ShelfReveal)
        .options(selectinload(ShelfReveal.audience_people))
        .where(
            ShelfReveal.lore_entry_id == ctx.entry.id,
            ShelfReveal.kind == REVEAL_KIND_STAT_BLOCK,
            ShelfReveal.revoked_at.is_(None),
        )
        .order_by(ShelfReveal.revealed_at)
    )
    return list(rows.scalars().all())


async def read(db: AsyncSession, ctx: Ctx) -> dict[str, Any]:
    """Route #15: the Show the table dialog."""
    _gm(ctx)
    session = await playing_session(db, ctx.campaign.id)
    paired = session is not None and await table_screen_service.has_paired_screen(
        db, session.id
    )
    return {
        "groups": groups(ctx),
        "targets": targets(ctx, session, paired),
        "playing_session_id": session.id if session else None,
        "live_reveal_ids": [r.id for r in await _live(db, ctx)],
    }


# ── Showing and taking back ──────────────────────────────────────────────────


def _checked(ctx: Ctx, wanted: list[str] | None) -> list[dict[str, Any]]:
    known = {g["id"]: g for g in groups(ctx)}
    if wanted is None:
        return [g for g in known.values() if not g["gm_only"]]
    problems = []
    chosen = []
    for i, gid in enumerate(wanted):
        group = known.get(gid)
        if group is None:
            problems.append({"path": f"groups[{i}]", "message": "is not on this sheet"})
        elif group["gm_only"]:
            problems.append(
                {"path": f"groups[{i}]", "message": f"{group['label']} is never shown"}
            )
        elif group not in chosen:
            chosen.append(group)
    if problems:
        raise SheetError("Some of that can't be shown.", 422, problems)
    return chosen


def _set_groups(ctx: Ctx, change: Change, chosen: list[dict], kind: str) -> None:
    """Each chosen group's audience to *kind*, stored under its id; an
    audience set by hand on a field inside it gives way (the whole group
    is what the GM ticked)."""
    specs = {
        str(g["id"]): [str(f) for f in g.get("fields") or []]
        for g in ctx.definition.get("reveal") or []
        if isinstance(g, Mapping) and g.get("id")
    }
    group_ids = set(specs)
    for group in chosen:
        gid = group["id"]
        mine = specs.get(gid) or []
        for key in list(change.visibility):
            if key in group_ids or key == "*":
                continue
            base = key.split("[", 1)[0]
            if any(
                sheet_projection._spec_matches(s, key)
                or sheet_projection._spec_matches(s, base)
                or s == key
                # An audience on the field a spec is part of ("hp" for
                # "hp.max") would win over the group's; it gives way too.
                or s.startswith(f"{key}.")
                or s.startswith(f"{key}[")
                for s in mine
            ):
                del change.visibility[key]
        change.visibility[gid] = {"kind": kind}
    change.changed = True


def _party_text(ctx: Ctx) -> str:
    return sheet_projection.lines_text(sheet_projection.table_lines(ctx.entry.stats))


async def show(
    db: AsyncSession, ctx: Ctx, wanted: list[str], wanted_targets: list[str]
) -> dict[str, Any]:
    """Route #16. The router commits (this may have committed already, to
    dispatch after the reveal is durable)."""
    _gm(ctx)
    if not wanted:
        raise SheetError("Choose what to show.", 422)
    chosen = _checked(ctx, wanted)
    session = await playing_session(db, ctx.campaign.id)
    if session is not None and not wanted_targets:
        raise SheetError("Choose where to show it.", 422)
    discord = REVEAL_TARGET_DISCORD in wanted_targets
    if discord and session is not None and not _can_discord(ctx):
        raise SheetError(
            "This campaign has no Discord channel configured, so it cannot be "
            "posted there.",
            422,
        )
    if (
        session is not None
        and REVEAL_TARGET_SCREEN in wanted_targets
        and not await table_screen_service.has_paired_screen(db, session.id)
    ):
        raise SheetError(table_screen_service.NO_SCREEN, 409)
    # Showing a stat block makes its parts the party's on the page, wherever
    # else it goes, so the screen is never instead of the players: a "screen
    # only" choice is the players and the screen (#1552 security review).
    if (
        REVEAL_TARGET_SCREEN in wanted_targets
        and REVEAL_TARGET_PLAYERS not in wanted_targets
    ):
        wanted_targets = [REVEAL_TARGET_PLAYERS, *wanted_targets]
    change = Change(ctx)
    _set_groups(ctx, change, chosen, AUDIENCE_PARTY)
    await _save(
        db,
        ctx,
        change,
        kind="save",
        summary="Shown to the table: " + ", ".join(g["label"] for g in chosen),
    )
    out: dict[str, Any] = {
        "shown_groups": [g["id"] for g in groups(ctx) if g["shown"]],
        "reveal_id": None,
    }
    text = _party_text(ctx)
    if session is None or not text:
        return out

    # A block shown again to the same audience in the same session updates the
    # showing it already has, rather than adding a second one beside it.
    earlier = next(
        (
            r
            for r in await _live(db, ctx)
            if r.session_id == session.id
            and r.audience_kind == AUDIENCE_PARTY
            and r.audience_party_id is None
        ),
        None,
    )
    already_posted = bool(earlier and REVEAL_TARGET_DISCORD in (earlier.targets or []))
    if earlier is not None:
        reveal = earlier
        reveal.revealed_at = datetime.now(timezone.utc)
        reveal.revealed_by = ctx.user.id
    else:
        reveal = await handout_service.create_reveal(
            db,
            ctx.entry,
            Audience(AUDIENCE_PARTY),
            revealed_by=ctx.user.id,
            session_id=session.id,
            piece_label=handout_service.STAT_BLOCK_PIECE,
            kind=REVEAL_KIND_STAT_BLOCK,
        )
    reveal.title = wiki_audience.table_title(ctx.entry)
    reveal.player_text = text
    reveal.targets = list(
        dict.fromkeys([*((earlier.targets or []) if earlier else []), *wanted_targets])
    )
    from app.services import notification_service

    # As a handout's (W8), to the party — only those who can open the page,
    # since this showing opens nothing (the bell would lead nowhere).
    party = ctx.roster.members_of(Audience(AUDIENCE_PARTY)) - ctx.roster.gm_ids
    if earlier is None:  # a showing brought up to date is not news again
        await notification_service.notify_campaign(
            db,
            kind=NotificationKind.handout_shown,
            campaign_id=ctx.campaign.id,
            subject_type="lore_entry",
            subject_id=ctx.entry.id,
            actor_id=ctx.user.id,
            recipients=[
                uid
                for uid in party
                if wiki_audience.can_see_page(ctx.roster.viewer(uid), ctx.entry)
            ],
        )
    # Committed before the bot hears of it: it reports its post back against
    # this reveal, which is how Take it back knows what to delete (D157).
    await db.commit()
    if discord and not already_posted:
        from app.services.shelf_service import _dispatch_discord

        try:
            await _dispatch_discord(db, session, reveal)
        except ValueError as exc:
            raise SheetError(str(exc), 422) from None
    out["reveal_id"] = reveal.id
    return out


async def take_back(
    db: AsyncSession, ctx: Ctx, wanted: list[str] | None
) -> dict[str, Any]:
    """Route #17: groups back to the GMs', live showings taken down."""
    _gm(ctx)
    chosen = _checked(ctx, wanted)
    if chosen:
        change = Change(ctx)
        _set_groups(ctx, change, chosen, AUDIENCE_GM)
        await _save(
            db,
            ctx,
            change,
            kind="save",
            summary="Taken back from the table: "
            + ", ".join(g["label"] for g in chosen),
        )
    live = await _live(db, ctx)
    from app.services.shelf_service import take_back as take_down

    for reveal in live:
        await take_down(
            db,
            ctx.campaign.id,
            reveal,
            subject_type="lore_entry",
            subject_id=ctx.entry.id,
            revoked_by=ctx.user.id,
        )
    return {
        "shown_groups": [g["id"] for g in groups(ctx) if g["shown"]],
        "revoked": [r.id for r in live],
    }


# ── Make a block (IS-421) ────────────────────────────────────────────────────


def _as_text(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(t for t in (_as_text(v) for v in value) if t)
    if isinstance(value, Mapping):
        return str(value.get("name") or value.get("label") or "")
    if isinstance(value, bool) or value is None:
        return ""
    if sheet_values._number(value):
        return str(sheet_values._normal(value))
    return str(value)


def _fit(spec: Mapping[str, Any], value: Any, path: str, scales) -> Any:
    """*value* made to fit the creature field *spec*, or None: a list of
    rows keeps the columns the block's rows have, row by row, column by
    column; a list read into text or tags becomes names."""
    t = spec.get("type")
    if value is None:
        return None
    if t == "rows":
        if not isinstance(value, list):
            return None
        cols = row_columns({}, spec)
        rows = []
        for raw in value:
            row = raw if isinstance(raw, Mapping) else {"name": _as_text(raw)}
            kept = {}
            for key, col in cols.items():
                if key not in row or row[key] is None:
                    continue
                clean, problems = sheet_values.check(
                    col, row[key], f"{path}.{key}", scales=scales, in_row=True
                )
                if not problems and clean is not None:
                    kept[key] = clean
            if kept:
                rows.append(kept)
        return rows or None
    if t == "tags" and isinstance(value, list):
        value = [_as_text(v) for v in value if _as_text(v)]
    elif t in ("str", "text") and not isinstance(value, str):
        value = _as_text(value)
    if value in ("", []):
        return None
    clean, problems = sheet_values.check(spec, value, path, scales=scales)
    return None if problems else clean


def _projected(
    character: Ctx, creature_cd, resolved
) -> tuple[dict[str, Any], list[str]]:
    """The creature's source values from the character: its definition's
    ``project_from.character``, else (a system with no mapping, the generic
    one) every source field the two definitions share by path."""
    env = scope(
        character.cd,
        {
            "data": dict(character.sheet.data or {}),
            "entries": list(character.sheet.entries or []),
            "resources": dict(character.sheet.resources or {}),
            "overrides": dict(character.sheet.overrides or {}),
        },
        resolved.reference,
        ext_for(character),
    )
    fields = fields_of(creature_cd)
    mapping = (creature_cd.definition.get("project_from") or {}).get("character")
    if not mapping:
        mapping = {
            path: f"@{path}"
            for path, spec in fields.items()
            if path in character.fields
            and spec.get("type") not in ("computed", "derived_rows", "richtext")
        }
    data: dict[str, Any] = {}
    skipped: list[str] = []
    for path, src in mapping.items():
        spec = legacy.spec_for(fields, path)
        if spec is None:
            skipped.append(path)
            continue
        value = evaluate_expr(env, src)
        fitted = _fit(spec, value, path, creature_cd.scales)
        if fitted is None:
            if value not in (None, "", []):
                skipped.append(path)
            continue
        data[path] = fitted
    return data, skipped


async def project(db: AsyncSession, ctx: Ctx, title: str | None) -> dict[str, Any]:
    """Route #18: a new NPC page, the GMs' alone, with a creature sheet
    copied from this character's. Returns ``{lore_entry_id, sheet_id,
    skipped}`` (``skipped``: block fields the character had a value for that
    did not fit, additive)."""
    if not ctx.viewer.is_gm:
        raise SheetError("Only a GM can make a block from a sheet.", 403)
    if ctx.sheet.entity_kind != "character":
        raise SheetError("A block is made from a character's sheet.", 422)
    ref = await defs.active_definition(db, ctx.ref.system_id, "creature")
    creature_cd = await defs.compiled(db, ref)
    resolved = await resolve_entries(db, ctx.campaign.id, ctx.sheet.entries or [])
    data, skipped = _projected(ctx, creature_cd, resolved)
    name = (title or "").strip() or wiki_audience.table_title(ctx.entry)
    from app.services import lore_service

    page = await lore_service.create_lore_entry(
        db,
        ctx.campaign.id,
        ctx.user.id,
        LoreType.npc,
        name[:200],
        "",
        None,
        audience=Audience(AUDIENCE_GM),
    )
    sheet = await make_sheet(
        db,
        page,
        ref,
        data=data,
        field_visibility={},
        source_ref={
            "projected_from": {
                "sheet_id": str(ctx.sheet.id),
                "lore_entry_id": str(ctx.entry.id),
                "version": ctx.sheet.version,
                "at": datetime.now(timezone.utc).isoformat(),
            }
        },
        author_id=ctx.user.id,
        summary=f"Made from {wiki_audience.table_title(ctx.entry)}'s sheet",
    )
    return {"lore_entry_id": page.id, "sheet_id": sheet.id, "skipped": skipped}


__all__ = ["groups", "playing_session", "project", "read", "show", "take_back"]
