"""Turns (#1553, D398, D399): the one fight a session is running.

``docs/design/turns-and-lines.md`` is the contract. The GM keeps the fight in
Wayside Table, or, while the session's connected Foundry world runs a combat,
Foundry does and this module only stores what the holder's module reports.

A player (and the shared screen) never sees an entry the GM marked ``hidden``
(D399), nor ``current`` when it points at one. An entry marked
``name_hidden`` (its name is kept from the players in Foundry) is there under
"A creature" (D366). Nothing here logs a name.
"""

from __future__ import annotations

import math
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.concurrency import unchanged_since
from app.services.foundry_play import PUBLIC_SPEAKER, plain
from app.models.campaign_character import CampaignCharacter
from app.models.foundry import FoundryWorld
from app.models.session import Session, SessionStatus
from app.models.session_fight import FIGHT_FOUNDRY, FIGHT_QUEST_BOARD, SessionFight

MAX_ENTRIES = 100
NAME_MAX = 100
ID_MAX = 64
INITIATIVE_MAX = 1_000_000
ROUND_MAX = 100_000
KINDS = ("character", "creature", "name")
#: How many names the shared screen is told are coming up.
NEXT_NAMES = 5

FOUNDRY_RUNS_IT = "Foundry is running this fight. Change it in Foundry."
WRONG_STATUS = "A fight can be run once the session is confirmed."
NO_FIGHT = "There is no fight running."
ALREADY = "A fight is already running."
CHANGED = "Someone else changed the turns just now. Try again."
NEEDS_ENTRIES = "Add someone to the fight first."


class TurnsError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


# ── Pure helpers ─────────────────────────────────────────────────────────────


def _initiative(value: Any) -> float | int | None:
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if abs(value) > INITIATIVE_MAX:
        return None
    return int(value) if float(value).is_integer() else round(float(value), 2)


def order(entries: list[dict]) -> list[dict]:
    """Highest initiative first; ties (and entries with none) keep their order."""
    return sorted(
        entries,
        key=lambda e: (e["initiative"] is None, -(e["initiative"] or 0)),
    )


def _uuid_text(value: Any) -> str | None:
    """*value* in the one spelling entry ids are kept in, or None."""
    try:
        return str(uuid.UUID(value)) if isinstance(value, str) else None
    except ValueError:
        return None


def clean_entry(raw: Any) -> dict | None:
    """One entry from a request, or None when it is not one."""
    if not isinstance(raw, dict):
        return None
    name = plain(raw.get("name"), NAME_MAX)
    if not name:
        return None
    # A client-made id is kept when it is a UUID; anything else is replaced.
    entry_id = _uuid_text(raw.get("id")) or str(uuid.uuid4())
    kind = raw.get("kind") if raw.get("kind") in KINDS else "name"
    entry: dict[str, Any] = {
        "id": entry_id,
        "name": name,
        "initiative": _initiative(raw.get("initiative")),
        "hidden": raw.get("hidden") is True,
        "kind": kind,
    }
    cid = raw.get("character_id")
    if kind == "character" and isinstance(cid, str):
        try:
            entry["character_id"] = str(uuid.UUID(cid))
        except ValueError:
            pass
    return entry


def visible(entries: list[dict]) -> list[dict]:
    return [e for e in entries if not e.get("hidden")]


def public_name(entry: dict) -> str:
    """The name a player or the shared screen reads."""
    return PUBLIC_SPEAKER if entry.get("name_hidden") else entry["name"]


def next_names(entries: list[dict], current: str | None) -> list[str]:
    """Names of who goes after *current*, hidden ones skipped, wrapping round
    the order and never naming the current entry. At most NEXT_NAMES."""
    ids = [e["id"] for e in entries]
    start = ids.index(current) + 1 if current in ids else 0
    out: list[str] = []
    for step in range(len(entries)):
        e = entries[(start + step) % len(entries)]
        if e["id"] == current or e.get("hidden"):
            continue
        out.append(public_name(e))
        if len(out) >= NEXT_NAMES:
            break
    return out


def fight_out(fight: SessionFight, *, gm: bool) -> dict:
    """The ``Fight`` of the contract. A player's has no hidden entry, no
    ``current`` that points at one (D399) and no name kept from the players."""
    entries = list(fight.entries or [])
    current = fight.current
    if not gm:
        hidden_ids = {e["id"] for e in entries if e.get("hidden")}
        if current in hidden_ids:
            current = None
        entries = [
            {k: v for k, v in e.items() if k not in ("character_id", "name_hidden")}
            | {"name": public_name(e)}
            for e in visible(entries)
        ]
    out = {
        "active": True,
        "source": fight.source,
        "round": fight.round,
        "current": current,
        "entries": entries,
    }
    if gm:
        # What a GM's page sends back, so a stale one can't undo someone's edit.
        out["updated_at"] = fight.updated_at.isoformat()
    return out


def screen_view(fight: SessionFight | None) -> dict | None:
    """What the shared screen is told: names only, hidden left out."""
    if fight is None:
        return None
    entries = list(fight.entries or [])
    by_id = {e["id"]: e for e in entries}
    cur = by_id.get(fight.current)
    return {
        "round": fight.round,
        "current": None if cur is None or cur.get("hidden") else public_name(cur),
        "next": next_names(entries, fight.current) if entries else [],
    }


# ── Reads and writes ─────────────────────────────────────────────────────────


async def get_fight(
    db: AsyncSession, session_id: uuid.UUID, *, lock: bool = False
) -> SessionFight | None:
    """The session's fight. *lock* holds the row until the commit, for a write
    that depends on what it reads."""
    stmt = (
        select(SessionFight)
        .where(SessionFight.session_id == session_id)
        .execution_options(populate_existing=True)
    )
    if lock:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


def _gate(session: Session, fight: SessionFight | None) -> None:
    if session.status not in (SessionStatus.confirmed, SessionStatus.in_progress):
        raise TurnsError(409, WRONG_STATUS)
    if fight is not None and fight.source == FIGHT_FOUNDRY:
        raise TurnsError(409, FOUNDRY_RUNS_IT)


async def _written(db: AsyncSession, fight: SessionFight) -> SessionFight:
    await db.flush()
    # Set by the database, so it has to be read back before it is shown.
    await db.refresh(fight, ["updated_at"])
    return fight


async def start(db: AsyncSession, session: Session) -> SessionFight:
    """A fight with the party's active characters, initiative empty."""
    fight = await get_fight(db, session.id)
    _gate(session, fight)
    if fight is not None:
        raise TurnsError(409, ALREADY)
    characters = (
        (
            await db.execute(
                select(CampaignCharacter)
                .where(
                    CampaignCharacter.campaign_id == session.campaign_id,
                    CampaignCharacter.is_active.is_(True),
                )
                .order_by(CampaignCharacter.position, CampaignCharacter.created_at)
                .limit(MAX_ENTRIES)
            )
        )
        .scalars()
        .all()
    )
    entries = [
        {
            "id": str(uuid.uuid4()),
            "name": c.name.strip()[:NAME_MAX] or "Character",
            "initiative": None,
            "hidden": False,
            "kind": "character",
            "character_id": str(c.id),
        }
        for c in characters
    ]
    fight = SessionFight(
        session_id=session.id, source=FIGHT_QUEST_BOARD, round=1, entries=entries
    )
    try:
        async with db.begin_nested():
            db.add(fight)
    except IntegrityError as exc:
        # Another GM started one between the read above and this write.
        raise TurnsError(409, ALREADY) from exc
    return await _written(db, fight)


async def replace(
    db: AsyncSession,
    session: Session,
    entries: list[Any],
    round_: int,
    current: str | None,
    expected_updated_at: datetime | None = None,
) -> SessionFight:
    """The whole fight, as the GM's page has it. *expected_updated_at* is the
    fight that page last saw: a write from an older one is refused, so it can't
    put back what someone else just changed (#1640)."""
    fight = await get_fight(db, session.id, lock=True)
    if fight is None:
        raise TurnsError(404, NO_FIGHT)
    _gate(session, fight)
    if not unchanged_since(fight.updated_at, expected_updated_at):
        raise TurnsError(409, CHANGED)
    if len(entries) > MAX_ENTRIES:
        raise TurnsError(422, f"A fight holds at most {MAX_ENTRIES} entries.")
    cleaned: list[dict] = []
    seen: set[str] = set()
    for raw in entries:
        e = clean_entry(raw)
        if e is None:
            raise TurnsError(422, "Every entry needs a name.")
        if e["id"] in seen:
            e["id"] = str(uuid.uuid4())
        seen.add(e["id"])
        cleaned.append(e)
    cleaned = order(cleaned)
    # Same spelling as the ids above: a fight started before #1640 names its
    # entries without dashes.
    current = _uuid_text(current) or current
    if current is not None and current not in seen:
        raise TurnsError(422, "The current turn must be one of the entries.")
    fight.entries = cleaned
    fight.round = max(1, min(round_, ROUND_MAX))
    fight.current = current
    return await _written(db, fight)


async def advance(db: AsyncSession, session: Session) -> SessionFight:
    fight = await get_fight(db, session.id, lock=True)
    if fight is None:
        raise TurnsError(404, NO_FIGHT)
    _gate(session, fight)
    entries = list(fight.entries or [])
    if not entries:
        raise TurnsError(409, NEEDS_ENTRIES)
    ids = [e["id"] for e in entries]
    if fight.current not in ids:
        fight.current = ids[0]
    else:
        i = ids.index(fight.current) + 1
        if i >= len(ids):
            fight.round = min(fight.round + 1, ROUND_MAX)
            i = 0
        fight.current = ids[i]
    return await _written(db, fight)


async def end(db: AsyncSession, session: Session) -> None:
    """End the fight, whatever became of the session: one left behind by a
    session that finished could never be cleared (#1640). Foundry's own fight
    ends in Foundry, unless no world is connected to end it."""
    fight = await get_fight(db, session.id, lock=True)
    if fight is not None and fight.source == FIGHT_FOUNDRY:
        connected = await db.scalar(
            select(FoundryWorld.id).where(
                FoundryWorld.campaign_id == session.campaign_id
            )
        )
        if connected is not None:
            raise TurnsError(409, FOUNDRY_RUNS_IT)
    await clear(db, session)


async def clear(db: AsyncSession, session: Session) -> None:
    """The session is over, or was called off: its fight goes with it."""
    await db.execute(delete(SessionFight).where(SessionFight.session_id == session.id))
    await db.flush()


# ── Foundry's combat (D398) ──────────────────────────────────────────────────

COMBAT_MAX = MAX_ENTRIES
FOUNDRY_ID_MAX = 64


def validate_combat(data: Any) -> dict | None:
    """The module's combat report, cleaned: ``{combat_id, round, turn,
    combatants}`` where combatants is a list in turn order, or
    ``{"ended": True}`` for a report of no combat. None when the frame is not
    that shape."""
    if not isinstance(data, dict):
        return None
    combat_id = data.get("combat_id")
    if combat_id is None and data.get("combatants") in (None, []):
        return {"ended": True}
    if (
        not isinstance(combat_id, str)
        or not combat_id.strip()
        or len(combat_id) > FOUNDRY_ID_MAX
    ):
        return None
    rows = data.get("combatants")
    if not isinstance(rows, list) or len(rows) > COMBAT_MAX:
        return None
    combatants: list[dict] = []
    for raw in rows:
        if not isinstance(raw, dict):
            return None
        cid = raw.get("id")
        name = raw.get("name")
        if not isinstance(cid, str) or not cid or len(cid) > FOUNDRY_ID_MAX:
            return None
        name = plain(name, NAME_MAX)
        combatants.append(
            {
                "id": cid,
                "name": name or "Unnamed",
                "initiative": _initiative(raw.get("initiative")),
                "hidden": raw.get("hidden") is True,
                "name_hidden": raw.get("name_hidden") is True,
                "defeated": raw.get("defeated") is True,
            }
        )
    if not combatants:
        return {"ended": True}
    rnd = data.get("round")
    turn = data.get("turn")
    rnd = rnd if isinstance(rnd, int) and not isinstance(rnd, bool) else 1
    turn = turn if isinstance(turn, int) and not isinstance(turn, bool) else None
    return {
        "combat_id": combat_id.strip(),
        "round": max(1, min(rnd, ROUND_MAX)),
        "turn": turn,
        "combatants": combatants,
    }


async def apply_foundry(db: AsyncSession, session: Session, report: dict) -> str:
    """Write a validated combat report into the session's fight with
    ``source = foundry``, replacing a Wayside Table fight; a report of no combat
    ends a Foundry fight. Returns ``applied`` or ``ended``. The caller commits."""
    fight = await get_fight(db, session.id)
    if report.get("ended"):
        if fight is not None and fight.source == FIGHT_FOUNDRY:
            await db.delete(fight)
            await db.flush()
        return "ended"
    rows = report["combatants"]
    turn = report["turn"]
    # Defeated combatants are out of the order shown. The turn is an index into
    # the full list; one that lands on a defeated combatant goes to the next
    # one still standing.
    current = None
    if turn is not None and 0 <= turn < len(rows):
        for step in range(len(rows)):
            row = rows[(turn + step) % len(rows)]
            if not row["defeated"]:
                current = row["id"]
                break
    entries = [
        {
            "id": r["id"],
            "name": r["name"],
            "initiative": r["initiative"],
            "hidden": r["hidden"],
            "name_hidden": r["name_hidden"],
            "kind": "creature",
        }
        for r in rows
        if not r["defeated"]
    ]
    if fight is None:
        fight = SessionFight(session_id=session.id, source=FIGHT_FOUNDRY)
        db.add(fight)
    elif (
        fight.source != FIGHT_FOUNDRY or fight.foundry_combat_id != report["combat_id"]
    ):
        # A different fight replaces this one: it starts now.
        fight.started_at = datetime.now(timezone.utc)
    fight.source = FIGHT_FOUNDRY
    fight.foundry_combat_id = report["combat_id"]
    fight.round = report["round"]
    fight.current = current
    fight.entries = entries
    await db.flush()
    return "applied"


async def end_foundry_fights(db: AsyncSession, campaign_id: uuid.UUID) -> None:
    """Foundry's combat ended with no session being played: any Foundry fight
    still held for the campaign's sessions goes (it cannot be changed here)."""
    ids = select(Session.id).where(Session.campaign_id == campaign_id)
    await db.execute(
        delete(SessionFight).where(
            SessionFight.source == FIGHT_FOUNDRY, SessionFight.session_id.in_(ids)
        )
    )
