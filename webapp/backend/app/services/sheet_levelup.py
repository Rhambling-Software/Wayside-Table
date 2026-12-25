"""Level up (lane 11 PR 16, #737; contract §3.8 routes #26–28; D78, D85,
D204, D210; IS-418, IS-437, IS-461, IS-462).

**XP comes from the ledger (D204).** ``@ext.xp_awarded`` is every award
since the sheet was made — to a character whose page this is, or to a party
that character is in now (an award with no party is the main party's; a
character who has never been in any party still gets it, so a table that
never sorted out its parties is not left behind — but one who was in a party
and has left it, retired or dead, gets no party's awards any more). The
definition turns it into ``xp.current``
and ``xp.next``; **Level n is waiting** when the one reaches the other, the
campaign levels by XP (Settings → General, IS-461), and the sheet is below
its last level. A GM can always level a character.

**A campaign that levels by milestones** has no XP waiting: its GM says when.
The GM either levels the character, or marks its next level as waiting
(routes #29 and #30, D255) and the player does it — the same "Level n is
waiting", the same Level up, through the same :func:`waiting`. The mark is
the sheet's ``level_waiting_to``: table state, not sheet content, so setting
it and taking it back write no version. It names the level it hands over and
counts only while that is the level after the sheet's own; reaching the level
(the player's doing or the GM's) clears it. A lock on Level stops the player
all the same (D256).

**The steps** are the definition's ``levels[n]`` with the class's own
``fields.levels[n]`` over it (§3.2: the class's list of choices, where it
has one, is the one it plays by; its ``grants`` are the class features), in
order: Hit points, Class features, then each choice — a feat by category, a
skill increase within the rank the level allows, attribute boosts, an
improvement or a feat — and last What changes. A step with nothing to
choose is done as it stands.

**Hit points.** A formula (PF2e) is only shown: the sheet works hit points
out from the level. A generator (5e) is rolled or taken fixed, per the
system (IS-418); a roll is the server's and is kept in ``rolls_log`` with
every die (D85), and once the die is rolled for a level, the roll stands.
What the step says the level brings (``gain``, ``before``, ``after``) is
What changes' own Hit Points row, so the two can't disagree.

**What changes** is worked out by evaluating the sheet as each part of the
level is added, so each number that moves says what moved it ("the level",
"Fleet", "skill increase: master"). Nothing is applied until Reach level n
(route #28): the sheet as it was is kept as a ``level_before`` version first,
then the level, the definition's ``advancement.on_level`` ops (PF2e spends
the 1,000 XP), a ``level_up`` version, and a milestone "Ossian Vale reached
level 7" on the campaign's last played session (D210).
"""

from __future__ import annotations

import copy
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign_character import CampaignCharacter
from app.models.content_pack import ContentPack, utcnow
from app.models.loot import XpAward, XpAwardScope
from app.models.milestone import Milestone
from app.models.notification import Notification, NotificationKind
from app.models.party import Party, PartyMember
from app.models.reference_entry import ReferenceEntry
from app.models.session import Session, SessionStatus
from app.reference.slugs import slugify
from app.services import sheet_projection, sheet_values, wiki_audience
from app.services import sheet_service as S
from app.sheets.evaluator import evaluate
from app.sheets.expr import ExprError, evaluate_in_context
from app.sheets.validator import row_columns

NOT_A_CHARACTER = "Only a character levels up."
NOT_YET = "This character isn't ready to level up yet."
BY_MILESTONE = "In this campaign the GM says when a character reaches a level."
GM_SAYS_WHEN = "Only a GM says when a character can level up."
BY_XP = "In this campaign a level is waiting when the XP reaches it."
NO_PLAYER = "Nobody plays this character yet."
NO_LEVELS = "This sheet has no levels."
LAST_LEVEL = "This character is at the last level there is."
ONE_LEVEL = "A character goes up one level at a time."
ROLL_STANDS = "The die is rolled for this level: the roll stands."

#: Choices a level's ``choose`` may name that this flow walks.
FEAT, SKILL, ASI, BOOST, SPELL = (
    "feat",
    "skill_increase",
    "asi_or_feat",
    "boost",
    "spell",
)
#: How many of the steps' ``options`` a feat search may return.
OPTIONS_LIMIT = 60
#: The most candidates `options` reads to fill OPTIONS_LIMIT with takeable
#: feats (ten pages of 100). Level, owner, category and "already on the sheet"
#: are in the query, so only unmet prerequisites are left to skip; this bounds
#: what one request can make the server read, whatever the content holds.
OPTIONS_SCAN = 1000
OPTIONS_PAGE = 100


# ── XP from the ledger (D204) ────────────────────────────────────────────────


async def xp_awarded(db: AsyncSession, sheet, entry) -> int:
    """Σ the campaign's XP awards to this page's character since the sheet
    was made (see the module docstring for which party awards count)."""
    if entry is None:
        return 0
    chars = list(
        (
            await db.scalars(
                select(CampaignCharacter.id).where(
                    CampaignCharacter.campaign_id == sheet.campaign_id,
                    CampaignCharacter.lore_entry_id == entry.id,
                )
            )
        ).all()
    )
    who = [PartyMember.lore_entry_id == entry.id]
    if chars:
        who.append(PartyMember.character_id.in_(chars))
    parties = set(
        (
            await db.scalars(
                select(PartyMember.party_id).where(
                    PartyMember.left_at.is_(None), or_(*who)
                )
            )
        ).all()
    )
    main = await db.scalar(
        select(Party.id).where(Party.campaign_id == sheet.campaign_id, Party.is_main)
    )
    party_terms = [XpAward.party_id.in_(parties)] if parties else []
    if parties:
        if main is None or main in parties:
            party_terms.append(XpAward.party_id.is_(None))
    else:
        # In no party now. One who never was in any is a table that never
        # sorted its parties out, and still gets the party's awards; one who
        # was and has left (retired, died, moved on) gets no party's — or a
        # retired character's sheet would go on saying a level is waiting.
        ever = await db.scalar(
            select(func.count()).select_from(PartyMember).where(or_(*who))
        )
        if not ever:
            party_terms.append(XpAward.party_id.is_(None))
    to = []
    if party_terms:
        to.append(and_(XpAward.scope == XpAwardScope.party, or_(*party_terms)))
    if chars:
        to.append(XpAward.character_id.in_(chars))
    if not to:
        return 0
    total = await db.scalar(
        select(func.coalesce(func.sum(XpAward.amount), 0)).where(
            XpAward.campaign_id == sheet.campaign_id,
            XpAward.deleted_at.is_(None),
            XpAward.created_at >= sheet.created_at,
            or_(*to),
        )
    )
    return int(total or 0)


async def load_ext(db: AsyncSession, ctx: S.Ctx) -> dict[str, Any]:
    """``@ext.*`` for a sheet: ``xp_awarded`` and ``milestone`` (the
    campaign levels by milestones). ``level_waiting`` needs the sheet's own
    XP, so it is worked out after evaluating (:func:`waiting`) and is not an
    input to the definition's expressions."""
    options = options_ext(ctx.definition, getattr(ctx.campaign, "sheet_options", None))
    if ctx.sheet.entity_kind != "character":
        return options
    return {
        "xp_awarded": await xp_awarded(db, ctx.sheet, ctx.entry),
        "milestone": getattr(ctx.campaign, "advancement", "xp") == "milestone",
        **options,
    }


def options_ext(definition: Mapping[str, Any], chosen: Any) -> dict[str, bool]:
    """``option_<key>`` for each optional rule the definition declares
    (#1513): the GM's choice for the campaign, else the option's default."""
    declared = definition.get("options")
    if not isinstance(declared, Mapping):
        return {}
    chosen = chosen if isinstance(chosen, Mapping) else {}
    out: dict[str, bool] = {}
    for key, spec in declared.items():
        default = bool(spec.get("default")) if isinstance(spec, Mapping) else False
        value = chosen.get(key, default)
        out[f"option_{key}"] = value is True
    return out


# ── Who may level, and when ──────────────────────────────────────────────────


def _adv(ctx: S.Ctx) -> Mapping[str, Any]:
    adv = ctx.definition.get("advancement")
    return adv if isinstance(adv, Mapping) else {}


def level_path(ctx: S.Ctx) -> str:
    return str(_adv(ctx).get("level") or "level")


def _num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def current_level(ctx: S.Ctx, values: Mapping[str, Any]) -> int:
    path = level_path(ctx)
    value = values.get(path, (ctx.sheet.data or {}).get(path))
    return int(value) if _num(value) else 1


def max_level(ctx: S.Ctx) -> int:
    spec = ctx.fields.get(level_path(ctx)) or {}
    if _num(spec.get("max")):
        return int(spec["max"])
    keys = [int(k) for k in (ctx.definition.get("levels") or {}) if str(k).isdigit()]
    return max(keys) if keys else 20


def by_milestone(ctx: S.Ctx) -> bool:
    return getattr(ctx.campaign, "advancement", "xp") == "milestone"


def has_levels(ctx: S.Ctx) -> bool:
    return bool(_adv(ctx) or ctx.definition.get("levels"))


def offered(ctx: S.Ctx, values: Mapping[str, Any]) -> bool:
    """A milestone campaign's GM has marked the next level as waiting (D255):
    the mark names the level after the sheet's own, and there is one."""
    to = getattr(ctx.sheet, "level_waiting_to", None)
    if to is None or not by_milestone(ctx) or not has_levels(ctx):
        return False
    return to == current_level(ctx, values) + 1 and to <= max_level(ctx)


def waiting(ctx: S.Ctx, values: Mapping[str, Any]) -> bool:
    """Level n is waiting (IS-437). An XP campaign: XP at the threshold, a
    level left to reach. A milestone campaign: its GM said so (D255)."""
    if ctx.sheet.entity_kind != "character" or ctx.sheet.status != "active":
        return False
    if by_milestone(ctx):
        return offered(ctx, values)
    adv = _adv(ctx)
    if (
        not adv
        or adv.get("kind", "xp") != "xp"
        or getattr(ctx.campaign, "advancement", "xp") != "xp"
    ):
        return False
    now = values.get(adv.get("current")) if adv.get("current") else None
    nxt = values.get(adv.get("next")) if adv.get("next") else None
    if not (_num(now) and _num(nxt)):
        return False
    return now >= nxt and current_level(ctx, values) < max_level(ctx)


def why_not(ctx: S.Ctx, values: Mapping[str, Any]) -> str | None:
    """Why this reader can't level this sheet now; ``None`` when they can."""
    if ctx.sheet.entity_kind != "character" or ctx.sheet.status != "active":
        return NOT_A_CHARACTER
    if not has_levels(ctx):
        return NO_LEVELS
    if current_level(ctx, values) >= max_level(ctx):
        return LAST_LEVEL
    if ctx.viewer.is_gm:
        return None
    if not (ctx.is_owner and ctx.access.role == "owner"):
        return S.NOT_YOURS
    # A lock on Level is the GM's "not by you", mark or no mark (D256).
    lock = S._locked_by(ctx, level_path(ctx), ctx.sheet.locked_paths or [])
    if lock:
        return S._refuse_lock(lock).detail
    if not waiting(ctx, values):
        return BY_MILESTONE if by_milestone(ctx) else NOT_YET
    return None


def can_level(ctx: S.Ctx, values: Mapping[str, Any]) -> bool:
    return why_not(ctx, values) is None


def _refuse(why: str) -> S.SheetError:
    conflicts = (LAST_LEVEL, NOT_A_CHARACTER, NO_LEVELS, BY_XP, NO_PLAYER)
    status = 409 if why in conflicts else 403
    return S.SheetError(why, status)


# ── A milestone campaign's GM hands the level over (D255, #1007) ─────────────


def players(ctx: S.Ctx) -> list[uuid.UUID]:
    """Who the level would be handed to: the character's players who are not
    GMs (a GM levels a character anyway)."""
    if ctx.entry is None:
        return []
    gms = ctx.roster.gm_ids
    found = {
        c.user_id
        for c in ctx.roster.characters.values()
        if c.lore_entry_id == ctx.entry.id and c.user_id not in gms
    }
    return sorted(found, key=str)


def offer_why_not(ctx: S.Ctx, values: Mapping[str, Any]) -> str | None:
    """Why this reader can't mark this sheet's next level as waiting;
    ``None`` when they can."""
    if not ctx.viewer.is_gm:
        return GM_SAYS_WHEN
    if ctx.sheet.entity_kind != "character" or ctx.sheet.status != "active":
        return NOT_A_CHARACTER
    if not by_milestone(ctx):
        return BY_XP
    if not has_levels(ctx):
        return NO_LEVELS
    if current_level(ctx, values) >= max_level(ctx):
        return LAST_LEVEL
    if not players(ctx):
        return NO_PLAYER
    return None


def can_offer(ctx: S.Ctx, values: Mapping[str, Any]) -> bool:
    return offer_why_not(ctx, values) is None


async def _settle_the_bell(db: AsyncSession, ctx: S.Ctx) -> None:
    """Once the level is not waiting, "Level n is waiting" is no longer news:
    the unread rows about this page are marked read, so the bell stops
    badging for it."""
    if ctx.entry is None:
        return
    rows = await db.scalars(
        select(Notification).where(
            Notification.campaign_id == ctx.campaign.id,
            Notification.kind == NotificationKind.level_waiting.value,
            Notification.subject_id == ctx.entry.id,
            Notification.read_at.is_(None),
        )
    )
    now = utcnow()
    for row in rows.all():
        row.read_at = now
    await db.flush()


async def clear_mark(db: AsyncSession, ctx: S.Ctx) -> bool:
    """Take the mark off, whoever set it; whether there was one."""
    sheet = ctx.sheet
    had = sheet.level_waiting_to is not None
    sheet.level_waiting_to = None
    sheet.level_waiting_at = None
    sheet.level_waiting_by = None
    if had:
        await db.flush()
        await _settle_the_bell(db, ctx)
    return had


async def offer(db: AsyncSession, ctx: S.Ctx) -> dict:
    """Route #29, Let them level up: the next level is waiting, and its
    player is told in the bell. No version: it is not sheet content. Said
    twice it is said once — the mark and the bell stay as they were."""
    resolved = await S.resolve_entries(db, ctx.campaign.id, ctx.sheet.entries or [])
    evaluation = S.run(ctx, S._state(ctx.sheet), resolved)
    values = evaluation.get("values") or {}
    why = offer_why_not(ctx, values)
    if why:
        raise _refuse(why)
    if not offered(ctx, values):
        sheet = ctx.sheet
        sheet.level_waiting_to = current_level(ctx, values) + 1
        sheet.level_waiting_at = utcnow()
        sheet.level_waiting_by = ctx.user.id
        await db.flush()
        await _tell(db, ctx)
    return await S.sheet_out(db, ctx, resolved=resolved, evaluation=evaluation)


async def _tell(db: AsyncSession, ctx: S.Ctx) -> None:
    """The bell, for the character's players: **one row a player and a page**,
    however many times the GM says so and takes it back.

    A player who already has a row about this page has that row made news
    again — unread, dated now, so it rises to the top — rather than a second
    one beside it. That is also what keeps the sentence honest: it is read off
    the sheet's mark as it stands (``notification_service``), so two rows
    about one page would always say the same thing, and a row settled by an
    earlier take-back would read "Level n is waiting" again the moment a later
    mark was set. With one row there is no earlier row to flip. Rows an older
    build left piled up are folded into the newest here.

    The sheet's row is locked by the route, so two marks cannot race to
    insert a row each."""
    from app.services import notification_service

    now = utcnow()
    unheard: list[uuid.UUID] = []
    for player in players(ctx):
        if player == ctx.user.id:
            continue  # nobody is told about their own action
        rows = (
            await db.scalars(
                select(Notification)
                .where(
                    Notification.user_id == player,
                    Notification.campaign_id == ctx.campaign.id,
                    Notification.kind == NotificationKind.level_waiting.value,
                    Notification.subject_type == "lore_entry",
                    Notification.subject_id == ctx.entry.id,
                )
                .order_by(Notification.created_at.desc(), Notification.id)
            )
        ).all()
        if not rows:
            unheard.append(player)
            continue
        kept, *older = rows
        kept.read_at = None
        kept.created_at = now
        kept.in_bell = True
        for row in older:
            await db.delete(row)
    await db.flush()
    if unheard:
        await notification_service.notify_campaign(
            db,
            kind=NotificationKind.level_waiting,
            campaign_id=ctx.campaign.id,
            subject_type="lore_entry",
            subject_id=ctx.entry.id,
            actor_id=ctx.user.id,
            recipients=unheard,
        )


async def take_back(db: AsyncSession, ctx: S.Ctx) -> dict:
    """Route #30, Take it back: nothing is waiting. A GM's, in any campaign
    (one that went back to XP may still carry a mark to clear)."""
    if not ctx.viewer.is_gm:
        raise _refuse(GM_SAYS_WHEN)
    if ctx.sheet.entity_kind != "character":
        raise _refuse(NOT_A_CHARACTER)
    await clear_mark(db, ctx)
    return await S.sheet_out(db, ctx)


def check_roll(ctx: S.Ctx, level: int, generator: str, values: Mapping) -> None:
    """Route #23 on a finished sheet (D85): only the level being reached,
    only by someone who may level it, only a level's own hit-point die."""
    why = why_not(ctx, values)
    if why:
        raise _refuse(why)
    if level != current_level(ctx, values) + 1:
        raise S.SheetError(ONE_LEVEL, 409)
    hp = (level_spec(ctx, level, None).get("hp")) or {}
    if not (isinstance(hp, Mapping) and hp.get("generator") == generator):
        raise S.SheetError(
            "Nothing is rolled for that at this level.",
            422,
            [{"path": "generator", "message": "is not rolled at this level"}],
        )


# ── The level's steps ────────────────────────────────────────────────────────


def _levels(obj: Any) -> Mapping[str, Any]:
    found = obj.get("levels") if isinstance(obj, Mapping) else None
    return found if isinstance(found, Mapping) else {}


def level_spec(ctx: S.Ctx, n: int, cls: Mapping[str, Any] | None) -> dict[str, Any]:
    """``levels[n]`` with the class entry's ``fields.levels[n]`` over it."""
    base = dict(_levels(ctx.definition).get(str(n)) or {})
    own = dict(_levels(cls or {}).get(str(n)) or {})
    out = {
        "hp": base.get("hp"),
        "grants": list(own.get("grants") or base.get("grants") or []),
        "boosts": own.get("boosts", base.get("boosts")),
        "choose": [dict(c) for c in (base.get("choose") or [])],
    }
    if "choose" in own:
        # The class's own list is the one it plays by; a skill increase it
        # names keeps the rank the definition allows at this level.
        caps = {
            c.get("kind"): c.get("max_rank")
            for c in out["choose"]
            if c.get("max_rank") is not None
        }
        out["choose"] = [
            {**dict(c), "max_rank": c.get("max_rank") or caps.get(c.get("kind"))}
            for c in own.get("choose") or []
            if isinstance(c, Mapping)
        ]
    return out


async def class_record(
    db: AsyncSession, ctx: S.Ctx, resolved: S.Resolved, kind: str = "class"
) -> dict[str, Any] | None:
    """The character's class (or, with *kind*, ancestry), as the loaded
    content has it: an ``entries`` row of that kind (5e), or one named on the
    sheet (PF2e's enum), found by the entry it was chosen from or by its
    name."""
    for row in ctx.sheet.entries or []:
        if isinstance(row, Mapping) and row.get("kind") == kind:
            view = S._entry_view(row, resolved)
            if view is not None:
                return view
    for path, spec in ctx.fields.items():
        if spec.get("type") != "enum" or spec.get("from") != kind:
            continue
        name = (ctx.sheet.data or {}).get(path)
        if not isinstance(name, str) or not name.strip():
            continue
        picked = ((S.creation_of(ctx.sheet).get("picked") or {}).get(path)) or {}
        if picked.get("entry_id") and str(picked.get("name", "")).casefold() == (
            name.strip().casefold()
        ):
            found = await S.visible_record(db, ctx, S._as_uuid(picked["entry_id"]))
            if found is not None:
                return found
        return await find_by_name(db, ctx, kind, name)
    return None


async def find_by_name(
    db: AsyncSession, ctx: S.Ctx, kind: str, name: str
) -> dict[str, Any] | None:
    """A record of *kind* named *name* (its slug, or its name) in content
    this campaign may use, for its system."""
    clean = name.strip()
    if not clean:
        return None
    rows = await db.execute(
        select(ReferenceEntry, ContentPack)
        .join(ContentPack, ContentPack.id == ReferenceEntry.pack_id)
        .where(
            ReferenceEntry.kind == kind,
            ReferenceEntry.system_id == ctx.ref.system_id,
            or_(
                ReferenceEntry.slug == slugify(clean),
                func.lower(ReferenceEntry.name) == clean.lower(),
            ),
            ContentPack.status == "active",
        )
        .order_by(ReferenceEntry.created_at)
    )
    for entry, pack in rows:
        if not S._usable(pack, ctx.campaign.id):
            continue
        if entry.visibility == "gm" and not ctx.viewer.is_gm:
            continue
        return S._record(entry, pack)
    return None


async def class_rule(
    db: AsyncSession,
    ctx: S.Ctx,
    cls: Mapping[str, Any] | None,
    kind: str = "class",
) -> dict[str, Any] | None:
    """Whose feat a class feat may be (D261). A feat's class is a trait named
    for it (PF2e: ``rogue``), so a trait that matches the name or slug of
    any class in the loaded content is a class the feat belongs to. ``None``
    when the character has no class record (a class typed by hand): nothing
    can be said to be another class's then.

    ``{"own": {keys}, "all": {key: lower-case class name}}``, keys being each
    class's slug and its casefolded name."""
    if not cls:
        return None
    rows = await db.execute(
        select(ReferenceEntry, ContentPack)
        .join(ContentPack, ContentPack.id == ReferenceEntry.pack_id)
        .where(
            ReferenceEntry.kind == kind,
            ReferenceEntry.system_id == ctx.ref.system_id,
            ContentPack.status == "active",
        )
    )
    every: dict[str, str] = {}
    for entry, pack in rows:
        if not S._usable(pack, ctx.campaign.id):
            continue
        if entry.visibility == "gm" and not ctx.viewer.is_gm:
            continue
        lower = str(entry.name).strip().lower()
        for key in (str(entry.slug or "").strip().lower(), lower):
            if key:
                every[key] = lower
    own = {
        k
        for k in (
            str(cls.get("slug") or "").strip().lower(),
            str(cls.get("name") or "").strip().lower(),
        )
        if k
    }
    if not own:
        return None
    return {"own": own, "all": every}


def _other_class_why(rule: Mapping[str, Any] | None, record: Mapping) -> str | None:
    """ "A rogue feat." for a feat whose class (or ancestry) traits don't
    include the character's, or ``None`` (no such trait, or the character's
    among them)."""
    if not rule:
        return None
    traits = record.get("traits") or (record.get("fields") or {}).get("traits")
    if not isinstance(traits, list):
        return None
    named: list[str] = []
    for t in traits:
        key = str(t).strip().lower()
        if key in rule["own"]:
            return None
        label = rule["all"].get(key)
        if label and label not in named:
            named.append(label)
    if not named:
        return None
    article = "an" if named[0][:1] in "aeiou" else "a"
    return f"{article.capitalize()} {' or '.join(named)} feat."


def _category_words(category: str | None) -> str:
    return str(category or "").replace("_", " ").strip()


def _feat_label(category: str | None) -> str:
    words = _category_words(category)
    return f"{words.capitalize()} feat" if words else "Feat"


def _accepts(kind: str, category: str | None) -> list[str] | None:
    """The feat categories a step takes. A general feat slot takes a skill
    feat too (PF2e: skill feats are general feats); an improvement-or-feat
    at a category (5e's epic boon) also takes a general feat."""
    if not category:
        return ["general"] if kind == ASI else None
    if category == "general":
        return ["general", "skill"]
    if kind == ASI:
        return [category, "general"]
    return [category]


def _scale(ctx: S.Ctx, path: str) -> list[str]:
    spec = ctx.fields.get(path) or {}
    scale = (ctx.cd.scales or {}).get(spec.get("scale")) or {}
    return list(scale.get("names") or [])


def _repeat_keys(ctx: S.Ctx, pattern: str) -> list[tuple[str, str]]:
    """``[(key, path)]`` for a ``repeat`` glob (``skills.*.rank``)."""
    from app.services import sheet_creation

    return [
        (sheet_creation._key_of(pattern, p), p)
        for p in sheet_creation.targets(ctx, pattern)
    ]


def _label_of(ctx: S.Ctx, group: str, key: str) -> str:
    rep = (ctx.definition.get("repeat") or {}).get(group) or {}
    return str((rep.get("labels") or {}).get(key) or key.replace("_", " ").title())


def _rank_cap(ctx: S.Ctx, choose: Mapping[str, Any], n: int, names: list[str]) -> int:
    """The highest rank (ordinal) a skill increase may reach at level *n*."""
    lower = [x.casefold() for x in names]
    wanted = choose.get("max_rank")
    if isinstance(wanted, str) and wanted.casefold() in lower:
        return lower.index(wanted.casefold())
    table = (ctx.definition.get("tables") or {}).get("skill_rank_max")
    if isinstance(table, Mapping):
        best = None
        for k, v in table.items():
            if str(k).isdigit() and int(k) <= n and _num(v):
                if best is None or int(k) > best[0]:
                    best = (int(k), int(v))
        if best is not None:
            return best[1]
    return len(names) - 1


def _rank_from_level(ctx: S.Ctx, rank: int, names: list[str], after: int) -> int | None:
    """The first level after *after* at which a skill may reach *rank*."""
    for level in range(after + 1, max_level(ctx) + 1):
        spec = level_spec(ctx, level, None)
        for c in spec["choose"]:
            if c.get("kind") == SKILL and _rank_cap(ctx, c, level, names) >= rank:
                return level
        if not spec["choose"]:
            table = (ctx.definition.get("tables") or {}).get("skill_rank_max")
            if isinstance(table, Mapping) and str(level) in table:
                if _num(table[str(level)]) and int(table[str(level)]) >= rank:
                    return level
    return None


# ── The plan: what the level does, and What changes ──────────────────────────


@dataclass
class Plan:
    to_level: int
    before_level: int
    steps: list[dict] = field(default_factory=list)
    data: dict = field(default_factory=dict)
    entries: list = field(default_factory=list)
    reference: dict = field(default_factory=dict)
    #: ``(reason, data, entries)`` after each part of the level, in order.
    stages: list[tuple[str, dict, list]] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    hp_why: str | None = None
    written: set[str] = field(default_factory=set)
    written_entries: set[str] = field(default_factory=set)
    problems: list[tuple[str, str]] = field(default_factory=list)
    summary: list[str] = field(default_factory=list)
    #: Whose feat a class feat may be (D261): see :func:`class_rule`.
    by_class: dict | None = None
    #: The same for an ancestry feat (D291).
    by_ancestry: dict | None = None

    @property
    def missing(self) -> list[str]:
        return [s["id"] for s in self.steps if not s.get("done")]


def _stage(plan: Plan, reason: str) -> None:
    plan.stages.append((reason, copy.deepcopy(plan.data), copy.deepcopy(plan.entries)))


def _values_ctx(ctx: S.Ctx, values: Mapping[str, Any], data: Mapping) -> dict:
    return {
        "data": {**dict(data), **dict(values)},
        "tables": ctx.definition.get("tables") or {},
    }


def _expr_value(ctx: S.Ctx, src: Any, values: Mapping, data: Mapping) -> Any:
    try:
        return evaluate_in_context(str(src), _values_ctx(ctx, values, data))
    except ExprError:
        return None


def _entries_field(ctx: S.Ctx, kind: str, prefer: tuple[str, ...]) -> str | None:
    for name in prefer:
        spec = ctx.fields.get(name) or {}
        if spec.get("type") == "entries" and (
            not spec.get("kinds") or kind in spec["kinds"]
        ):
            return name
    for path, spec in ctx.fields.items():
        if spec.get("type") == "entries" and kind in (spec.get("kinds") or []):
            return path
    return None


def _row_fields(ctx: S.Ctx, field_path: str, kind: str, wanted: Mapping) -> dict:
    spec = dict(
        ((ctx.definition.get("entries") or {}).get(kind) or {}).get("row") or {}
    )
    spec.update((ctx.fields.get(field_path) or {}).get("row") or {})
    out = {}
    for k, v in wanted.items():
        col = spec.get(k)
        if col is None or v is None:
            continue
        if col.get("type") == "enum" and col.get("choices") and v not in col["choices"]:
            continue
        out[k] = v
    return out


def _new_row(
    ctx: S.Ctx,
    field_path: str,
    kind: str,
    name: str,
    live: Mapping | None,
    fields: dict,
) -> dict:
    now = utcnow()
    row = {
        "id": str(uuid.uuid4()),
        "field": field_path,
        "kind": kind,
        "ref": None,
        "name": name.strip()[:200],
        "snapshot": None,
        "fields": fields,
        "overrides": {},
        "added_at": now.isoformat(),
        "added_by": str(ctx.user.id) if ctx.user is not None else None,
    }
    if live is not None:
        row["ref"] = {
            "pack_id": live["pack_id"],
            "entry_id": live["entry_id"],
            "slug": live["slug"],
            "name": live["name"],
            "kind": live["kind"],
            "pack_name": live["pack_name"],
            "licence_id": live["licence_id"],
        }
        row["snapshot"] = S._snapshot(live, now)
    return row


def _add_row(plan: Plan, ctx: S.Ctx, field_path, kind, name, live, fields) -> None:
    row = _new_row(ctx, field_path, kind, name, live, fields)
    plan.entries.append(row)
    plan.written_entries.add(field_path)
    plan.added.append(row["name"])
    if live is not None:
        plan.reference[str(live["entry_id"])] = {
            "kind": live["kind"],
            "slug": live["slug"],
            "name": live["name"],
            "fields": live["fields"],
        }


def _on_sheet(plan: Plan, kind: str, live: Mapping | None, name: str) -> bool:
    for row in plan.entries:
        if not isinstance(row, Mapping) or row.get("kind") != kind:
            continue
        ref = row.get("ref") or {}
        if live is not None and (
            (ref.get("entry_id") and ref.get("entry_id") == live.get("entry_id"))
            or (ref.get("slug") and ref.get("slug") == live.get("slug"))
        ):
            return True
        if str(row.get("name") or "").casefold() == name.strip().casefold():
            return True
    return False


# Prerequisites a sheet can check. Anything else is taken on trust.
_LEVEL_RE = re.compile(r"^\s*level\s+(\d+)\s*\+?\s*$", re.I)
_RANK_RE = re.compile(r"^\s*(\w+)\s+in\s+(.+?)\s*$", re.I)
_SCORE_RE = re.compile(r"^\s*([A-Za-z ]+?)\s+(\d+)\s*\+\s*$")


def _prereq_why(
    ctx: S.Ctx, text: str, level: int, values: Mapping[str, Any], data: Mapping
) -> str | None:
    m = _LEVEL_RE.match(text)
    if m:
        need = int(m.group(1))
        return None if level >= need else f"Needs level {need}."
    m = _RANK_RE.match(text)
    if m:
        rank, skill = m.group(1).casefold(), m.group(2).strip().casefold()
        for key, path in _repeat_keys(ctx, "skills.*.rank"):
            if _label_of(ctx, "skills", key).casefold() != skill and key != skill:
                continue
            names = [x.casefold() for x in _scale(ctx, path)]
            if rank not in names:
                return None
            have = data.get(path, values.get(path))
            have = int(have) if _num(have) else 0
            if have >= names.index(rank):
                return None
            return f"Needs {m.group(1).lower()} in {_label_of(ctx, 'skills', key)}."
        return None
    m = _SCORE_RE.match(text)
    if m:
        need = int(m.group(2))
        words = [w.strip().casefold() for w in m.group(1).split(" or ")]
        found = False
        for key, path in _repeat_keys(ctx, "abilities.*.score"):
            label = _label_of(ctx, "abilities", key).casefold()
            if label in words:
                found = True
                have = data.get(path, values.get(path))
                if _num(have) and have >= need:
                    return None
        return f"Needs {m.group(1)} {need}." if found else None
    return None


def feat_why(
    ctx: S.Ctx,
    record: Mapping[str, Any],
    *,
    level: int,
    accepts: list[str] | None,
    values: Mapping[str, Any],
    data: Mapping,
    entries: list,
    by_class: Mapping[str, Any] | None = None,
    by_ancestry: Mapping[str, Any] | None = None,
) -> str | None:
    """Why a feat can't be taken at this step, or ``None``."""
    if record.get("kind") != "feat":
        return "That isn't a feat."
    fields = record.get("fields") or {}
    category = fields.get("category")
    if accepts and category not in (None, *accepts):
        words = _category_words(category)
        article = "an" if words[:1].lower() in "aeiou" else "a"
        return f"It is {article} {words} feat."
    if accepts and "class" in accepts and category == "class":
        other = _other_class_why(by_class, record)
        if other:
            return other
    if accepts and "ancestry" in accepts and category == "ancestry":
        other = _other_class_why(by_ancestry, record)
        if other:
            return other
    own = record.get("level")
    if _num(own) and own > level:
        return f"From level {int(own)}."
    probe = Plan(to_level=level, before_level=level - 1, entries=list(entries))
    if _on_sheet(probe, "feat", record, str(record.get("name") or "")):
        return "Already on the sheet."
    for pre in fields.get("prerequisites") or []:
        if isinstance(pre, str):
            why = _prereq_why(ctx, pre, level, values, data)
            if why:
                return why
    return None


def _cheap_refusals(level: int, entries: list) -> list:
    """`feat_why`'s level and "already on the sheet" refusals as SQL, so a page
    of candidates is mostly takeable. A feat with no level is takeable, as in
    `feat_why`; on the sheet is by entry id, slug or name, as in `_on_sheet`."""
    from sqlalchemy import func, or_

    out = [or_(ReferenceEntry.level.is_(None), ReferenceEntry.level <= level)]
    ids, slugs, names = [], set(), set()
    for row in entries:
        if not isinstance(row, Mapping) or row.get("kind") != FEAT:
            continue
        ref = row.get("ref") or {}
        if ref.get("entry_id"):
            try:
                ids.append(S._as_uuid(ref["entry_id"]))
            except Exception:
                pass
        if ref.get("slug"):
            slugs.add(ref["slug"])
        if row.get("name"):
            names.add(str(row["name"]).strip().casefold())
    if ids:
        out.append(ReferenceEntry.id.not_in(ids))
    if slugs:
        out.append(ReferenceEntry.slug.not_in(sorted(slugs)))
    if names:
        out.append(func.lower(func.btrim(ReferenceEntry.name)).not_in(sorted(names)))
    return out


def _step_id(kind: str, category: str | None, seen: set[str]) -> str:
    base = kind if kind != FEAT else f"feat_{category or 'any'}"
    sid, n = base, 2
    while sid in seen:
        sid, n = f"{base}_{n}", n + 1
    seen.add(sid)
    return sid


async def _chosen_record(
    db: AsyncSession, ctx: S.Ctx, value: Any
) -> tuple[dict | None, str | None]:
    """A chosen feat: ``({record}, name)`` from content, ``(None, name)``
    typed by hand (owner answer Q8), ``(None, None)`` for nothing."""
    if not isinstance(value, Mapping):
        return None, None
    if value.get("entry_id"):
        live = await S.visible_record(db, ctx, S._as_uuid(value["entry_id"]))
        return live, (live["name"] if live else None)
    name = value.get("name")
    if isinstance(name, str) and name.strip():
        return None, name.strip()[:200]
    return None, None


async def build(
    db: AsyncSession, ctx: S.Ctx, body: Mapping[str, Any]
) -> tuple[Plan, S.Resolved, dict]:
    """Route #27's working: the level's steps with what is chosen, and the
    sheet as the level would leave it."""
    sheet = ctx.sheet
    resolved = await S.resolve_entries(db, ctx.campaign.id, sheet.entries or [])
    before_eval = S.run(ctx, S._state(sheet), resolved)
    values = before_eval.get("values") or {}
    why = why_not(ctx, values)
    if why:
        raise _refuse(why)
    now_level = current_level(ctx, values)
    n = int(body.get("to_level") or now_level + 1)
    if n != now_level + 1:
        raise S.SheetError(ONE_LEVEL, 409)
    choices = body.get("choices") or {}
    if not isinstance(choices, Mapping):
        choices = {}
    cls = await class_record(db, ctx, resolved)
    spec = level_spec(ctx, n, (cls or {}).get("fields"))
    plan = Plan(
        to_level=n,
        before_level=now_level,
        data=copy.deepcopy(sheet.data or {}),
        entries=copy.deepcopy(sheet.entries or []),
        by_class=await class_rule(db, ctx, cls),
        by_ancestry=await class_rule(
            db, ctx, await class_record(db, ctx, resolved, "ancestry"), "ancestry"
        ),
    )
    lp = level_path(ctx)

    # The level itself, and what the definition does on every level.
    for op in _adv(ctx).get("on_level") or []:
        path = str(op.get("path") or "")
        amount = _expr_value(ctx, op.get("value"), values, plan.data)
        if not path or not _num(amount):
            continue
        if op.get("op") == "add":
            have = plan.data.get(path, values.get(path))
            plan.data[path] = sheet_values._normal((have if _num(have) else 0) + amount)
        else:
            plan.data[path] = sheet_values._normal(amount)
        plan.written.add(path)
    plan.data[lp] = n
    plan.written.add(lp)
    _stage(plan, "the level")

    seen: set[str] = set()
    await _hp_step(db, ctx, plan, spec, body.get("hp"), values, before_eval)
    seen.add("hp")
    if spec["grants"]:
        await _grants_step(db, ctx, plan, spec, cls)
        seen.add("features")
    boosts = spec.get("boosts")
    for c in spec["choose"]:
        kind = c.get("kind")
        sid = _step_id(str(kind), c.get("category"), seen)
        value = choices.get(sid)
        if kind == FEAT:
            await _feat_step(db, ctx, plan, sid, c, value, values)
        elif kind == SKILL:
            _skill_step(ctx, plan, sid, c, value, values)
        elif kind == ASI:
            await _asi_step(db, ctx, plan, sid, c, value, values)
        elif kind == BOOST:
            _boost_step(ctx, plan, sid, int(c.get("count") or 1), value, values)
        else:
            plan.steps.append(
                {
                    "id": sid,
                    "kind": str(kind),
                    "label": "Spells" if kind == SPELL else str(kind).capitalize(),
                    "hint": "Add them on the sheet afterwards.",
                    "done": True,
                }
            )
    if _num(boosts) and boosts > 0:
        sid = _step_id(BOOST, None, seen)
        _boost_step(ctx, plan, sid, int(boosts), choices.get(sid), values)
    return plan, resolved, before_eval


# Hit points ------------------------------------------------------------------


def _hp_rows_field(ctx: S.Ctx, generator: str) -> str | None:
    for path, spec in ctx.fields.items():
        if spec.get("type") == "rows" and spec.get("generator") == generator:
            return path
    return None


def _con(ctx: S.Ctx, values: Mapping) -> Any:
    return values.get("abilities.con.mod")


def _hp_note(evaluation: Mapping) -> str | None:
    """PF2e's own words for a level's hit points (D253): the note of the
    levels term of its Hit Points sum, "Class 8 + Con 2 each"."""
    for key in ("hp.max", "hp"):
        found = (evaluation.get("derivations") or {}).get(key) or {}
        for term in found.get("terms") or []:
            note = term.get("note") if isinstance(term, Mapping) else None
            if isinstance(note, str) and note.endswith(" each"):
                return note[: -len(" each")]
    return None


def _sum_text(derivation: Any) -> str | None:
    """A sum as the sheet prints it (D253): "Ancestry 8 + 7 levels 70 (Class
    8 + Con 2 each)". ``None`` for a total set by hand, which its terms
    would not add up to."""
    if not isinstance(derivation, Mapping) or derivation.get("override"):
        return None
    parts = []
    for term in derivation.get("terms") or []:
        if not isinstance(term, Mapping) or not term.get("value"):
            continue
        number = sheet_projection._fmt(term["value"], None, {})
        label = str(term.get("label") or "").strip()
        text = f"{label} {number}" if label and label != number else number
        note = term.get("note")
        parts.append(f"{text} ({note})" if isinstance(note, str) and note else text)
    for mod in derivation.get("modifiers") or []:
        if isinstance(mod, Mapping) and mod.get("applied") and mod.get("value"):
            number = sheet_projection._fmt(mod["value"], None, {})
            parts.append(f"{mod.get('label') or ''} {number}".strip())
    return " + ".join(parts) or None


def _hp_figures(plan: Plan, runs: list[Mapping[str, Any]]) -> None:
    """What the Hit points step says the level brings, from the same
    working as What changes: the sheet's Hit Points before the level and
    after all of it. A boost to Constitution taken at this level counts for
    every level, so the figure is not the level's own formula alone."""
    step = next((s for s in plan.steps if s.get("kind") == "hp"), None)
    if step is None or not step.get("done") or step.get("mode") == "none":
        return
    before = (runs[0].get("values") or {}).get("hp.max")
    after = (runs[-1].get("values") or {}).get("hp.max")
    if not (_num(before) and _num(after)):
        return
    step.update(
        before=sheet_values._normal(before),
        after=sheet_values._normal(after),
        gain=sheet_values._normal(after - before),
    )
    if step.get("mode") == "formula":
        step.pop("why", None)
        whole = _sum_text((runs[-1].get("derivations") or {}).get("hp.max"))
        if whole:
            step["why"] = whole


async def _hp_step(db, ctx, plan: Plan, spec, chosen, values, before_eval) -> None:
    from app.services import sheet_creation

    hp = spec.get("hp")
    step: dict[str, Any] = {"id": "hp", "kind": "hp", "label": "Hit points"}
    if hp is None:
        step.update(done=True, mode="none")
        plan.steps.append(step)
        return
    if not isinstance(hp, Mapping):
        gain = _expr_value(ctx, hp, values, plan.data)
        plan.hp_why = _hp_note(before_eval)
        step.update(done=True, mode="formula", gain=gain if _num(gain) else None)
        if plan.hp_why:
            step["why"] = plan.hp_why
        plan.steps.append(step)
        return
    generator = str(hp.get("generator"))
    methods = sheet_creation.generators(ctx.definition).get(generator) or []
    out_methods = []
    for m in methods:
        item = {
            "id": sheet_creation._method_id(m),
            "kind": m.get("kind"),
            "label": m.get("label"),
        }
        if m.get("kind") == "fixed":
            v = _expr_value(ctx, m.get("expr"), values, plan.data)
            item["value"] = int(v) if _num(v) else None
        elif m.get("kind") == "roll":
            item["expr"] = m.get("expr")
            sides = values.get("hit_die")
            item["die"] = int(sides) if _num(sides) else None
        out_methods.append(item)
    step.update(mode="generator", generator=generator, methods=out_methods)
    rolls = [
        r
        for r in ctx.sheet.rolls_log or []
        if isinstance(r, Mapping)
        and r.get("generator") == generator
        and r.get("level") == plan.to_level
        and r.get("kind") == "roll"
    ]
    chosen = chosen if isinstance(chosen, Mapping) else {}
    method_id = chosen.get("method")
    if rolls:
        # D85: once the die is rolled for a level, that roll is the level's.
        roll = next(
            (r for r in rolls if r.get("id") == chosen.get("roll_id")), rolls[-1]
        )
        step["rolled"] = roll
        if method_id and method_id != roll.get("method"):
            plan.problems.append(("hp.method", ROLL_STANDS))
        method_id = roll.get("method")
    method = sheet_creation.method_of(ctx.definition, generator, method_id)
    value = None
    how = None
    if method is not None and method.get("kind") == "roll":
        if rolls:
            totals = [r.get("total") for r in step["rolled"].get("results") or []]
            value = totals[0] if totals and _num(totals[0]) else None
            how = "Rolled"
    elif method is not None and method.get("kind") == "fixed":
        v = _expr_value(ctx, method.get("expr"), values, plan.data)
        value = int(v) if _num(v) else None
        how = "Fixed"
    if value is None:
        step["done"] = False
        step["blocking"] = (
            "Roll the die first."
            if method is not None and method.get("kind") == "roll"
            else "Roll the die or take the fixed value first."
        )
        plan.steps.append(step)
        return
    step.update(done=True, method=sheet_creation._method_id(method), value=int(value))
    con = _con(ctx, values)
    plan.hp_why = f"{how} {int(value)}" + (
        f" + Con {sheet_projection._fmt(con, None, {})}" if _num(con) else ""
    )
    step["why"] = plan.hp_why
    rows_path = _hp_rows_field(ctx, generator)
    if rows_path is not None:
        rows = [
            r
            for r in plan.data.get(rows_path) or []
            if not (isinstance(r, Mapping) and r.get("level") == plan.to_level)
        ]
        row_spec = (ctx.fields.get(rows_path) or {}).get("row") or {}
        row = {
            k: v
            for k, v in {
                "level": plan.to_level,
                "method": sheet_creation._method_id(method),
                "value": int(value),
            }.items()
            if k in row_spec
        }
        rows.append(row)
        plan.data[rows_path] = sorted(
            rows, key=lambda r: r.get("level", 0) if isinstance(r, Mapping) else 0
        )
        plan.written.add(rows_path)
    plan.summary.append(f"hit points: {how.lower()} {int(value)}")
    plan.steps.append(step)
    _stage(plan, plan.hp_why)


# The class's own ---------------------------------------------------------------


async def _grants_step(db, ctx, plan: Plan, spec, cls) -> None:
    source = str((cls or {}).get("name") or "")
    names = [str(g) for g in spec["grants"] if isinstance(g, str) and g.strip()]
    # Where a class's features go: PF2e's list of them (entries, so one from
    # the loaded content keeps its text and modifiers), else 5e's rows.
    entries_field = (
        "class_features"
        if (ctx.fields.get("class_features") or {}).get("type") == "entries"
        else None
    )
    rows_field = (
        "features"
        if entries_field is None
        and (ctx.fields.get("features") or {}).get("type") == "rows"
        else None
    )
    listed = []
    for name in names:
        live = await find_by_name(db, ctx, "feat", name)
        shown = live["name"] if live else name
        listed.append({"name": shown, "from_content": live is not None})
        if entries_field:
            if _on_sheet(plan, "feat", live, shown):
                continue
            fields = _row_fields(
                ctx, entries_field, "feat", {"level": plan.to_level, "slot": "feature"}
            )
            _add_row(plan, ctx, entries_field, "feat", shown, live, fields)
        elif rows_field:
            rows = list(plan.data.get(rows_field) or [])
            if any(
                isinstance(r, Mapping)
                and str(r.get("name") or "").casefold() == shown.casefold()
                for r in rows
            ):
                continue
            row_spec = (ctx.fields.get(rows_field) or {}).get("row") or {}
            row = {
                k: v
                for k, v in {"name": shown, "source": source, "text": ""}.items()
                if k in row_spec
            }
            rows.append(row)
            plan.data[rows_field] = rows
            plan.written.add(rows_field)
            plan.added.append(shown)
        _stage(plan, shown)
    plan.steps.append(
        {
            "id": "features",
            "kind": "grants",
            "label": "Class features",
            "grants": listed,
            "source": source or None,
            "done": True,
        }
    )
    if listed:
        plan.summary.append("class features: " + ", ".join(g["name"] for g in listed))


# Feats -------------------------------------------------------------------------


async def _feat_step(db, ctx, plan: Plan, sid, choose, value, values) -> None:
    category = choose.get("category")
    step: dict[str, Any] = {
        "id": sid,
        "kind": FEAT,
        "label": _feat_label(category),
        "category": category,
        "accepts": _accepts(FEAT, category),
    }
    await _take_feat(db, ctx, plan, step, value, values, category)
    plan.steps.append(step)


async def _take_feat(db, ctx, plan: Plan, step, value, values, category) -> bool:
    live, name = await _chosen_record(db, ctx, value)
    if name is None:
        step["done"] = False
        step["blocking"] = "Choose a feat first."
        return False
    if live is not None:
        why = feat_why(
            ctx,
            live,
            level=plan.to_level,
            accepts=step.get("accepts"),
            values=values,
            data=plan.data,
            entries=plan.entries,
            by_class=plan.by_class,
            by_ancestry=plan.by_ancestry,
        )
        if why:
            step["done"] = False
            step["blocking"] = why
            step["chosen"] = {"entry_id": live["entry_id"], "name": live["name"]}
            return False
    elif _on_sheet(plan, "feat", None, name):
        step["done"] = False
        step["blocking"] = "Already on the sheet."
        step["chosen"] = {"name": name}
        return False
    field_path = _entries_field(ctx, "feat", ("feats",))
    if field_path is None:
        step["done"] = False
        step["blocking"] = "This sheet has nowhere to put a feat."
        return False
    step["chosen"] = (
        {"entry_id": live["entry_id"], "name": live["name"]} if live else {"name": name}
    )
    step["done"] = True
    fields = _row_fields(
        ctx, field_path, "feat", {"level": plan.to_level, "slot": category}
    )
    _add_row(plan, ctx, field_path, "feat", name, live, fields)
    plan.summary.append(f"feat: {name}")
    _stage(plan, name)
    return True


# Skill increase ------------------------------------------------------------------


def _skill_step(ctx, plan: Plan, sid, choose, value, values) -> None:
    options = []
    names: list[str] = []
    for key, path in _repeat_keys(ctx, "skills.*.rank"):
        names = names or _scale(ctx, path)
        if not names:
            continue
        have = plan.data.get(path, values.get(path))
        have = int(have) if _num(have) else 0
        cap = _rank_cap(ctx, choose, plan.to_level, names)
        item: dict[str, Any] = {
            "key": key,
            "label": _label_of(ctx, "skills", key),
            "from": names[have] if have < len(names) else None,
            "to": names[have + 1] if have + 1 < len(names) else None,
            "eligible": have + 1 <= cap and have + 1 < len(names),
        }
        if not item["eligible"]:
            if have + 1 >= len(names):
                item["why"] = f"Already {names[-1].lower()}."
            else:
                at = _rank_from_level(ctx, have + 1, names, plan.to_level)
                item["why"] = f"at level {at}" if at else "not at this level"
        options.append(item)
    cap = _rank_cap(ctx, choose, plan.to_level, names) if names else 0
    step: dict[str, Any] = {
        "id": sid,
        "kind": SKILL,
        "label": "Skill increase",
        "max_rank": names[cap] if names and cap < len(names) else None,
        "options": options,
    }
    chosen = next((o for o in options if o["key"] == value), None)
    if chosen is None:
        step.update(done=False, blocking="Choose a skill first.")
    elif not chosen["eligible"]:
        step.update(done=False, blocking=f"{chosen['label']} can't go up now.")
        step["chosen"] = value
    else:
        path = f"skills.{value}.rank"
        have = plan.data.get(path, values.get(path))
        plan.data[path] = (int(have) if _num(have) else 0) + 1
        plan.written.add(path)
        step.update(done=True, chosen=value)
        plan.summary.append(f"{chosen['label']}: {str(chosen['to']).lower()}")
        _stage(plan, f"skill increase: {str(chosen['to']).lower()}")
    plan.steps.append(step)


# Attribute boosts (PF2e) -----------------------------------------------------------


def _boost_method(ctx: S.Ctx) -> Mapping[str, Any]:
    from app.services import sheet_creation

    for methods in sheet_creation.generators(ctx.definition).values():
        for m in methods:
            if m.get("kind") == "boosts":
                return m
    return {}


def _boost_step(ctx, plan: Plan, sid, count, value, values) -> None:
    method = _boost_method(ctx)
    above = method.get("partial_above")
    options = []
    for key, path in _repeat_keys(ctx, "abilities.*.mod"):
        have = plan.data.get(path, values.get(path))
        have = int(have) if _num(have) else 0
        partial_path = f"abilities.{key}.partial"
        partial = bool(plan.data.get(partial_path)) and partial_path in ctx.fields
        half = above is not None and have >= above and partial_path in ctx.fields
        options.append(
            {
                "key": key,
                "label": _label_of(ctx, "abilities", key),
                "from": have,
                "to": have + 1 if (not half or partial) else have,
                "partial": half and not partial,
                "eligible": True,
            }
        )
    picked = [k for k in value if isinstance(k, str)] if isinstance(value, list) else []
    step: dict[str, Any] = {
        "id": sid,
        "kind": BOOST,
        "label": "Attribute boosts",
        "count": count,
        "options": options,
        "chosen": picked,
    }
    keys = {o["key"] for o in options}
    if len(set(picked)) != len(picked) or any(k not in keys for k in picked):
        step.update(done=False, blocking="Boost a different attribute each time.")
    elif len(picked) < count:
        left = count - len(picked)
        step.update(
            done=False,
            blocking="Choose the last boost first."
            if left == 1
            else f"Choose {left} more boosts first.",
        )
    elif len(picked) > count:
        step.update(done=False, blocking=f"Choose {count} boosts.")
    else:
        step["done"] = True
        for key in picked:
            opt = next(o for o in options if o["key"] == key)
            path = f"abilities.{key}.mod"
            partial_path = f"abilities.{key}.partial"
            if opt["partial"]:
                plan.data[partial_path] = True
                plan.written.add(partial_path)
            else:
                plan.data[path] = opt["to"]
                plan.written.add(path)
                if partial_path in plan.data:
                    plan.data.pop(partial_path)
                    plan.written.add(partial_path)
        plan.summary.append(
            "boosts: " + ", ".join(_label_of(ctx, "abilities", k) for k in picked)
        )
        _stage(plan, "attribute boosts")
    plan.steps.append(step)


# An improvement, or a feat (5e) ------------------------------------------------------


SCORE_CAP = 20


async def _asi_step(db, ctx, plan: Plan, sid, choose, value, values) -> None:
    category = choose.get("category")
    options = []
    for key, path in _repeat_keys(ctx, "abilities.*.score"):
        have = plan.data.get(path, values.get(path))
        options.append(
            {
                "key": key,
                "label": _label_of(ctx, "abilities", key),
                "score": int(have) if _num(have) else None,
                "max": SCORE_CAP,
            }
        )
    step: dict[str, Any] = {
        "id": sid,
        "kind": ASI,
        "label": "Improvement or feat",
        "category": category,
        "accepts": _accepts(ASI, category),
        "options": options,
    }
    value = value if isinstance(value, Mapping) else {}
    mode = value.get("mode")
    step["mode"] = mode
    if mode == "feat":
        await _take_feat(db, ctx, plan, step, value, values, category or "general")
        plan.steps.append(step)
        return
    if mode != "asi":
        step.update(done=False, blocking="Choose an improvement or a feat first.")
        plan.steps.append(step)
        return
    plus = value.get("plus") if isinstance(value.get("plus"), Mapping) else {}
    by_key = {o["key"]: o for o in options}
    clean = {
        k: int(v) for k, v in plus.items() if k in by_key and _num(v) and int(v) > 0
    }
    step["chosen"] = clean
    total = sum(clean.values())
    why = None
    if any(k not in by_key for k in plus) or any(
        not _num(v) or int(v) < 0 or int(v) != v for v in plus.values()
    ):
        why = "Raise the scores by whole points."
    elif total < 2:
        why = (
            "Place +2 to one score, or +1 to two."
            if total == 0
            else "Place the last +1 first."
        )
    elif total > 2 or any(v > 2 for v in clean.values()):
        why = "+2 to one score, or +1 to two."
    else:
        for k, v in clean.items():
            score = by_key[k]["score"] or 0
            if score + v > SCORE_CAP:
                why = f"No score may pass {SCORE_CAP}: {by_key[k]['label']} is {score}."
                break
    if why:
        step.update(done=False, blocking=why)
        plan.steps.append(step)
        return
    step["done"] = True
    words = []
    for k, v in clean.items():
        path = f"abilities.{k}.score"
        plan.data[path] = (by_key[k]["score"] or 0) + v
        plan.written.add(path)
        words.append(f"+{v} {by_key[k]['label']}")
    reason = "improvement: " + ", ".join(words)
    plan.summary.append(reason)
    _stage(plan, reason)
    plan.steps.append(step)


# ── What changes ──────────────────────────────────────────────────────────────────


def _shown_paths(ctx: S.Ctx) -> list[tuple[str, str | None, str]]:
    """``[(path, glob, group title)]``: what the sheet's pages show, in
    their order; a glob's paths remember it (a group of them may be one
    row), a resource is read at its max."""
    out: list[tuple[str, str | None, str]] = []
    seen: set[str] = set()
    views = ctx.definition.get("views") or {}
    pages = [
        *(views.get("sheet") or []),
        *(p for ps in (views.get("sheet_editions") or {}).values() for p in ps or []),
    ]
    for page in pages:
        for group in page.get("groups") or []:
            title = str(group.get("title") or "")
            for block in group.get("blocks") or []:
                path = block.get("field") if isinstance(block, Mapping) else None
                if not isinstance(path, str):
                    continue
                glob = path if "*" in path and "[" not in path else None
                for p in sheet_projection._expand([path], ctx.fields):
                    if p in seen:
                        continue
                    seen.add(p)
                    out.append((p, glob, title))
    return out


_SKIP_TYPES = ("rank", "bool", "str", "text", "richtext", "enum", "tags", "entries")


def _compare_path(ctx: S.Ctx, path: str) -> str | None:
    spec = ctx.fields.get(path) or {}
    t = spec.get("type")
    if t in _SKIP_TYPES or t is None:
        return None
    if path == level_path(ctx) or path.startswith("xp.") or path == "xp":
        return None
    if t == "resource":
        return f"{path}.max"
    if t == "rows" and spec.get("generator"):
        return None
    return path


def _text(ctx: S.Ctx, path: str, value: Any) -> str:
    return sheet_projection._fmt(value, path, ctx.fields)


def _row_label(row: Mapping[str, Any]) -> str:
    return str(row.get("name") or row.get("label") or "")


def _singular(title: str) -> str:
    word = title.strip().lower()
    return word[:-1] if word.endswith("s") and len(word) > 3 else word


def stage_runs(
    ctx: S.Ctx, plan: Plan, before: Mapping[str, Any], resolved: S.Resolved
) -> list[Mapping[str, Any]]:
    """The sheet evaluated as it was, then after each part of the level."""
    reference = {**resolved.reference, **plan.reference}
    base = {
        "resources": dict(ctx.sheet.resources or {}),
        "overrides": dict(ctx.sheet.overrides or {}),
    }
    runs: list[Mapping[str, Any]] = [before]
    for _reason, data, entries in plan.stages:
        runs.append(
            evaluate(
                ctx.cd, {**base, "data": data, "entries": entries}, reference, ctx.ext
            )
        )
    return runs


def what_changes(
    ctx: S.Ctx, plan: Plan, runs: list[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Every number the sheet shows that the level moves, and why."""
    evaluated = [run.get("values") or {} for run in runs]
    first, last = evaluated[0], evaluated[-1]
    rows: list[dict[str, Any]] = []
    groups: dict[tuple, list[dict]] = {}
    of_glob: dict[str, list[dict]] = {}
    in_glob: dict[str, int] = {}
    for path, glob, title in _shown_paths(ctx):
        key = _compare_path(ctx, path)
        if key is None:
            continue
        a, b = first.get(key), last.get(key)
        spec = ctx.fields.get(path) or {}
        if spec.get("type") in ("derived_rows", "rows") and isinstance(b, list):
            rows.extend(_row_changes(ctx, path, a, b, evaluated, plan))
            continue
        if glob and _num(b):
            in_glob[glob] = in_glob.get(glob, 0) + 1
        if a == b or not (_num(a) or _num(b)):
            continue
        reasons = []
        for i in range(1, len(evaluated)):
            if evaluated[i].get(key) != evaluated[i - 1].get(key):
                reason = plan.stages[i - 1][0]
                if key == "hp.max" and reason == "the level" and plan.hp_why:
                    reason = plan.hp_why
                if reason not in reasons:
                    reasons.append(reason)
        why = "; ".join(reasons)
        row = {
            "path": key,
            "label": ctx.label(path),
            "before": _text(ctx, key, a),
            "after": _text(ctx, key, b),
            "why": why,
        }
        if glob and _num(a) and _num(b):
            groups.setdefault((glob, title, b - a, why), []).append(row)
            of_glob.setdefault(glob, []).append(row)
        rows.append(row)
    # Many of one kind moving alike ("every other skill +1") are one row. It
    # says "every" only when every one of the kind moved. Where some stayed as
    # they were (four of six attributes boosted; only the trained skills
    # rising with the level), it names the ones that moved, or counts them
    # when they are too many to name ("8 other skills").
    for (glob, title, delta, why), members in groups.items():
        if len(members) < 4:
            continue
        index = rows.index(members[0])
        for m in members:
            rows.remove(m)
        kind = _singular(title) if title else "one"
        if len(members) == in_glob.get(glob):
            label = f"Every {kind}"
        elif len(of_glob[glob]) == in_glob.get(glob):
            label = f"Every other {kind}"
        elif len(members) <= 4 or not title:
            label = " · ".join(m["label"] for m in members)
        else:
            other = " other" if len(of_glob[glob]) > len(members) else ""
            label = f"{len(members)}{other} {title.lower()}"
        amount = sheet_projection._fmt(delta, None, {})
        rows.insert(
            index,
            {
                "path": glob,
                "label": label,
                "before": "",
                "after": amount if delta < 0 else f"+{amount}",
                "why": why,
                "count": len(members),
            },
        )
    if plan.added:
        rows.append(
            {
                "path": None,
                "label": "New",
                "before": "",
                "after": " · ".join(plan.added),
                "why": f"level {plan.to_level}",
            }
        )
    return rows


def _row_changes(ctx, path, before, after, evaluated, plan) -> list[dict]:
    cols = row_columns(ctx.definition, ctx.fields.get(path) or {})
    out = []
    before = before if isinstance(before, list) else []
    for i, row in enumerate(after):
        if not isinstance(row, Mapping):
            continue
        name = _row_label(row)
        old = next(
            (
                r
                for r in before
                if isinstance(r, Mapping) and name and _row_label(r) == name
            ),
            before[i] if i < len(before) and isinstance(before[i], Mapping) else None,
        )
        if old is None:
            continue
        new_cells = sheet_projection.row_cells(row, cols)
        old_cells = sheet_projection.row_cells(old, cols)
        changed = [
            k
            for k in new_cells
            if new_cells.get(k) != old_cells.get(k) and k not in ("name", "label")
        ]
        if not changed:
            continue
        reasons = []
        for s in range(1, len(evaluated)):
            now_rows = evaluated[s].get(path) or []
            was_rows = evaluated[s - 1].get(path) or []
            now_row = now_rows[i] if i < len(now_rows) else None
            was_row = was_rows[i] if i < len(was_rows) else None
            if now_row != was_row:
                reason = plan.stages[s - 1][0]
                if reason not in reasons:
                    reasons.append(reason)
        out.append(
            {
                "path": f"{path}[{i}]",
                "label": name or ctx.label(path),
                "before": ", ".join(old_cells[k] for k in changed if old_cells.get(k)),
                "after": ", ".join(new_cells[k] for k in changed if new_cells.get(k)),
                "why": "; ".join(reasons),
            }
        )
    return out


# ── Route #27: preview ───────────────────────────────────────────────────────────


def _steps_out(plan: Plan) -> list[dict]:
    return [*plan.steps, {"id": "review", "kind": "review", "label": "What changes"}]


async def preview(db: AsyncSession, ctx: S.Ctx, body: Mapping[str, Any]) -> dict:
    plan, resolved, before = await build(db, ctx, body)
    runs = stage_runs(ctx, plan, before, resolved)
    changes = what_changes(ctx, plan, runs)
    _hp_figures(plan, runs)
    missing = plan.missing
    return {
        "from_level": plan.before_level,
        "to_level": plan.to_level,
        "steps": _steps_out(plan),
        "changes": changes,
        "valid": not missing and not plan.problems,
        "missing": missing,
        "problems": S._problems(plan.problems),
    }


# ── Route #28: apply ──────────────────────────────────────────────────────────────


async def last_played_session(db: AsyncSession, campaign_id: uuid.UUID):
    """The session being played, else the last one played (D210)."""
    playing = await db.scalar(
        select(Session)
        .where(
            Session.campaign_id == campaign_id,
            Session.status == SessionStatus.in_progress,
        )
        .order_by(Session.created_at.desc())
        .limit(1)
    )
    if playing is not None:
        return playing
    return await db.scalar(
        select(Session)
        .where(
            Session.campaign_id == campaign_id,
            Session.status == SessionStatus.completed,
        )
        .order_by(Session.confirmed_time.desc().nulls_last(), Session.created_at.desc())
        .limit(1)
    )


def _check_written(ctx: S.Ctx, plan: Plan) -> None:
    """The level's writes are checked as a save's are, and a player's are
    refused where the GM locked the field."""
    for path in sorted(plan.written):
        if path not in plan.data:
            continue
        spec = ctx.fields.get(path)
        if spec is None:
            plan.problems.append((path, "is not a field of this sheet"))
            continue
        lock = S._locked_by(ctx, path, ctx.sheet.locked_paths or [])
        if lock:
            raise S._refuse_lock(lock)
        clean, found = sheet_values.check(
            spec, plan.data[path], path, scales=ctx.cd.scales
        )
        if found:
            plan.problems.extend(found)
        else:
            plan.data[path] = clean
    for path in sorted(plan.written_entries):
        lock = S._locked_by(ctx, path, ctx.sheet.locked_paths or [])
        if lock:
            raise S._refuse_lock(lock)


async def apply(db: AsyncSession, ctx: S.Ctx, body: Mapping[str, Any]) -> dict:
    S._editor(ctx)
    if body.get("expected_version") != ctx.sheet.version:
        raise S.SheetChanged()
    plan, resolved, before = await build(db, ctx, body)
    missing = plan.missing
    if missing:
        labels = ", ".join(str(s["label"]) for s in plan.steps if not s.get("done"))
        raise S.SheetError(
            f"Some steps aren't finished yet: {labels}.",
            422,
            [
                {"path": str(s["id"]), "message": str(s.get("blocking") or "")}
                for s in plan.steps
                if not s.get("done")
            ],
        )
    _check_written(ctx, plan)
    if plan.problems:
        raise S.SheetError(
            "Some of that doesn't fit the sheet.", 422, S._problems(plan.problems)
        )
    sheet = ctx.sheet
    now = utcnow()
    n = plan.to_level
    # The sheet as it was, first, so a level taken early can be put back.
    await S.record_version(
        db,
        sheet,
        "level_before",
        ctx.user.id,
        f"Level {plan.before_level}, before reaching level {n}",
        now=now,
    )
    await db.flush()
    hp_before = (before.get("values") or {}).get("hp.max")
    change = S.Change(ctx)
    change.data = plan.data
    change.entries = plan.entries
    history = dict(change.source_ref.get("levels") or {})
    history[str(n)] = {
        "at": now.isoformat(),
        "by": str(ctx.user.id),
        "choices": copy.deepcopy(body.get("choices") or {}),
        "hp": copy.deepcopy(body.get("hp") or None),
    }
    change.source_ref["levels"] = history
    summary = f"Reached level {n}" + (
        f": {'; '.join(plan.summary)}" if plan.summary else ""
    )
    resolved, evaluation = await S._save(
        db, ctx, change, kind="level_up", summary=summary
    )
    # Hit points gained are hit points had: the current rises with the max.
    evaluation = await S.hp_follows_max(db, ctx, hp_before, resolved, evaluation)
    milestone = await _milestone(db, ctx, n, now)
    # The level is reached, by its player or by the GM: nothing is waiting.
    await clear_mark(db, ctx)
    out = await S.sheet_out(db, ctx, resolved=resolved, evaluation=evaluation)
    return {**out, "milestone": milestone}


#: ``source_ref``: the history entry each level put on the campaign's timeline.
#: Never exported (``sheet_archive._source_ref_out`` lists what is).
MILESTONES = "milestones"


async def _kept_milestone(
    db: AsyncSession, ctx: S.Ctx, milestone_id: Any
) -> Milestone | None:
    row = await db.get(Milestone, S._as_uuid(milestone_id)) if milestone_id else None
    return row if row is not None and row.campaign_id == ctx.campaign.id else None


async def drop_milestones_above(
    db: AsyncSession, ctx: S.Ctx, values: Mapping[str, Any]
) -> None:
    """After a Put back: "reached level 4" leaves the campaign's history when
    the character is level 3 again. One somebody has since changed stays."""
    ours = dict((ctx.sheet.source_ref or {}).get(MILESTONES) or {})
    level = current_level(ctx, values)
    above = [n for n in ours if n.isdigit() and int(n) > level]
    if not above:
        return
    for n in above:
        row = await _kept_milestone(db, ctx, ours.pop(n))
        if (
            row is not None
            and not row.description
            and row.title.endswith(f" reached level {n}")
        ):
            await db.delete(row)
    ctx.sheet.source_ref = {**ctx.sheet.source_ref, MILESTONES: ours}
    await db.flush()


async def _milestone(db: AsyncSession, ctx: S.Ctx, n: int, now) -> dict[str, Any]:
    """D210: "Ossian Vale reached level 7", on the last played session."""
    # A milestone is on the campaign's timeline for everyone: the page by
    # the name the table reads (#877).
    name = (
        wiki_audience.table_title(ctx.entry)
        if ctx.entry is not None
        else str((ctx.sheet.data or {}).get("name") or "A character")
    )
    # The one this level already has, after a level typed back down (#1710).
    ours = dict((ctx.sheet.source_ref or {}).get(MILESTONES) or {})
    had = await _kept_milestone(db, ctx, ours.get(str(n)))
    if had is not None:
        session = await db.get(Session, had.session_id) if had.session_id else None
        return {
            "id": had.id,
            "title": had.title,
            "session_id": had.session_id,
            "session_title": session.title if session is not None else None,
        }
    session = await last_played_session(db, ctx.campaign.id)
    row = Milestone(
        campaign_id=ctx.campaign.id,
        created_by=ctx.user.id,
        title=f"{name} reached level {n}",
        session_id=session.id if session is not None else None,
        milestone_date=now,
    )
    db.add(row)
    await db.flush()
    ctx.sheet.source_ref = {
        **(ctx.sheet.source_ref or {}),
        MILESTONES: {**ours, str(n): str(row.id)},
    }
    await db.flush()
    return {
        "id": row.id,
        "title": row.title,
        "session_id": row.session_id,
        "session_title": session.title if session is not None else None,
    }


# ── Route #26: options ────────────────────────────────────────────────────────────


async def options(
    db: AsyncSession,
    ctx: S.Ctx,
    *,
    kind: str | None,
    category: str | None,
    level: int | None,
    step: str | None,
    q: str | None,
    f_params: Mapping[str, str] | None = None,
    sort: str | None = None,
    show_all: bool = False,
    page: int = 1,
    per_page: int = 20,
) -> dict[str, Any]:
    """The feats a level's step may take, each with ``eligible`` and, when
    not, ``why`` (its level, its prerequisites, already on the sheet).

    ``results`` is that list; ``fits``, ``fits_label``, ``filters`` and
    ``total`` come with it (#1243, D314). With *widen* (an ``f_*`` or
    ``all=1``) the step's own narrowing is skipped and the request's
    *selection* applies, one page of it: every row says whether it can be
    taken, and the apply still refuses one that cannot (D291)."""
    S._editor(ctx)
    resolved = await S.resolve_entries(db, ctx.campaign.id, ctx.sheet.entries or [])
    evaluation = S.run(ctx, S._state(ctx.sheet), resolved)
    values = evaluation.get("values") or {}
    n = level or current_level(ctx, values) + 1
    accepts = _accepts(FEAT, category) if category else None
    cls = await class_record(db, ctx, resolved)
    by_class = await class_rule(db, ctx, cls)
    by_ancestry = await class_rule(
        db, ctx, await class_record(db, ctx, resolved, "ancestry"), "ancestry"
    )
    if step:
        spec = level_spec(ctx, n, (cls or {}).get("fields"))
        seen = {"hp", "features"} if spec["grants"] else {"hp"}
        for c in spec["choose"]:
            sid = _step_id(str(c.get("kind")), c.get("category"), seen)
            if sid == step:
                kind = FEAT if c.get("kind") in (FEAT, ASI) else c.get("kind")
                accepts = _accepts(str(c.get("kind")), c.get("category"))
                break
    if (kind or FEAT) != FEAT:
        raise S.SheetError(
            "Only feats are chosen from the loaded content here.",
            422,
            [{"path": "kind", "message": "is feat"}],
        )
    if bool(f_params) or show_all:
        found = await S.picker(
            db,
            ctx,
            q=q,
            kind=FEAT,
            field=None,
            level_max=None,
            limit=per_page,
            offset=(page - 1) * per_page,
            f_params=dict(f_params or {}),
            sort=sort,
            show_all=show_all,
            step_category=accepts,
            step_level=n,
            owner_rules=None,
        )
        results = []
        for r in found["results"]:
            fields = r.get("fields") or {}
            record = {
                "entry_id": str(r["entry_id"]),
                "name": r["name"],
                "kind": r["kind"],
                "level": r["level"],
                "fields": fields,
                "traits": r.get("traits") or [],
                "slug": None,
            }
            why = feat_why(
                ctx,
                record,
                level=n,
                accepts=accepts,
                values=values,
                data=ctx.sheet.data or {},
                entries=list(ctx.sheet.entries or []),
                by_class=by_class,
                by_ancestry=by_ancestry,
            )
            results.append(
                {
                    "entry_id": r["entry_id"],
                    "name": r["name"],
                    "kind": r["kind"],
                    "level": r["level"],
                    "summary": r["summary"],
                    "fields": fields,
                    "source": r["source"],
                    "eligible": why is None,
                    **({"why": why} if why else {}),
                }
            )
        extras = {k: v for k, v in found.items() if k not in ("accepts", "results")}
        return {"results": results, "page": page, "per_page": per_page, **extras}
    # Only what can be taken now is listed (D291, Q167). The owner and
    # category narrowing is in the query; level, prerequisites and "already on
    # the sheet" are decided here, so pages are read until the list is full or
    # the content runs out, never one capped page.
    out: list[dict[str, Any]] = []
    page_size = OPTIONS_PAGE
    offset = 0
    cheap = _cheap_refusals(n, ctx.sheet.entries or [])
    # With a search term the ranked candidates are read once, never paged.
    scan = page_size if (q or "").strip() else OPTIONS_SCAN
    while len(out) < OPTIONS_LIMIT and offset < scan:
        found = await S.picker(
            db,
            ctx,
            q=q,
            kind=FEAT,
            field=None,
            level_max=None,
            limit=page_size,
            categories=accepts,
            owner_rules={"ancestry": by_ancestry, "class": by_class},
            offset=offset,
            extra=cheap,
        )
        results = found["results"]
        for r in results:
            record = {
                "entry_id": str(r["entry_id"]),
                "name": r["name"],
                "kind": r["kind"],
                "level": r["level"],
                "fields": r["fields"],
                "traits": r.get("traits") or [],
                "slug": None,
            }
            fields = r.get("fields") or {}
            if accepts and fields.get("category") not in (None, *accepts):
                continue
            if str(r["name"]).casefold() == "ability score improvement":
                # 5e's improvement is the step's own first choice.
                continue
            why = feat_why(
                ctx,
                record,
                level=n,
                accepts=accepts,
                values=values,
                data=ctx.sheet.data or {},
                entries=list(ctx.sheet.entries or []),
                by_class=by_class,
                by_ancestry=by_ancestry,
            )
            if why:
                continue
            out.append(
                {
                    "entry_id": r["entry_id"],
                    "name": r["name"],
                    "kind": r["kind"],
                    "level": r["level"],
                    "summary": r["summary"],
                    "fields": fields,
                    "source": r["source"],
                    "eligible": True,
                }
            )
            if len(out) >= OPTIONS_LIMIT:
                break
        if len(results) < page_size:
            break
        offset += page_size
    out.sort(key=lambda o: (not o["eligible"], str(o["name"]).casefold()))
    # What fits, and the filters and count for it; the list above is unchanged.
    system_key = await S.system_key_of(db, ctx)
    extras = await S._browse_extras(
        db,
        ctx,
        system_key=system_key,
        kind=FEAT,
        q=q,
        selection=None,
        level_min=None,
        level_max=None,
        extra=[*S._picker_narrowing(accepts, None, by_ancestry, by_class), *cheap],
        category=accepts,
        field_spec=None,
        level=n,
    )
    return {"results": out, **extras}
