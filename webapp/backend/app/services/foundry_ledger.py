"""The party ledger, a linked character and Foundry (#1464, D373, D374).

Contract: ``docs/design/foundry-sync.md`` §0 and §3. **Foundry is the source of
truth** for what a character actually has: Wayside Table sends *changes*, never
totals or whole inventories, and it removes only the items it added itself.

Three flows, all for a character whose Foundry link is chosen (not pending):

* **Wayside Table → Foundry.** A ledger change is noted in the same transaction
  as the change (:func:`note_gold`, :func:`note_loot`, called by
  ``loot_service``): gold as a signed amount in copper added to the link's
  outbox, loot as "this character's ledger items changed". After the commit a
  worker task (:func:`flush`) turns the outbox into one ``set_play`` command
  at :data:`LEDGER_INDEX`, coalesced while it waits for the world. The module
  adjusts the coins by the difference and reconciles only the items that carry
  Wayside Table's ledger flag.
* **Coins changed in Foundry → the ledger.** Every ``character_build`` report
  carries the coins (``ledger_items.coins_of``). The link remembers the total
  the ledger expects Foundry to hold (``expected_cp``); a report that differs,
  while no ledger command is with Foundry, is written as a
  :class:`GoldLedgerEntry` "Changed in Foundry" (``foundry_origin='change'``),
  which is never sent back. The first report after the link is chosen writes
  the difference between Foundry's coins and the ledger's as
  :data:`DESC_OPENING` (``'opening'``), so nothing is counted twice and nothing Foundry had
  is lost.
* **Items changed in Foundry → suggested updates.** The same report's carried
  items are compared with the ledger (:func:`recompute`). What differs becomes
  a :class:`FoundrySuggestion` the GM accepts (:func:`accept`, the one path a
  later "apply automatically" campaign setting would also call) or dismisses
  (remembered: the row is kept).

``foundry_links.ledger`` (JSONB) holds, per link::

    {"coins": {"gp": 12, ...},  # what Foundry last reported
     "coins_cp": 1200,           # the same, in copper
     "expected_cp": 1200,        # what the ledger expects Foundry to hold
     "outbox_cp": 0,             # gold waiting to be sent, signed copper
     "outbox_entries": {id: cp}, # the same, per ledger line
     "refused": {id: cp},        # what Foundry refused, per ledger line: it
                                 # was never applied, so removing that line
                                 # later sends nothing (rc2 live check)
     "prefer": "gp",             # the coin the last movement was in
     "loot_dirty": false,        # this character's ledger items changed
     "loot_sent": {entry id: qty},
     "loot_failures": 0,
     "carried": [...],           # what Foundry last reported carrying
     "left_out": 3,              # items past the 100 a send can carry
     "opened_at": "...",        # when the opening entry was worked out
     "late": [key, ...],        # notes made on a second try, already counted
     "problem": "..."}           # why the last ledger command failed
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, NamedTuple

from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session as OrmSession

from app.foundry.adapters import ledger_items as L
from app.models.campaign_character import CampaignCharacter
from app.models.content_pack import utcnow
from app.models.foundry import FoundryCommand, FoundryLink, FoundrySuggestion
from app.models.loot import GoldLedgerEntry, LootEntry
from app.models.party import HOLDER_CHARACTER, HOLDER_POOL
from app.models.user import User
from app.services import foundry_autosend

logger = logging.getLogger(__name__)

#: The queue slot of a character's ledger command (0 the build, 1 the hero
#: point reset, 2 the portrait).
LEDGER_INDEX = 3
#: The first Wayside Table module that applies a ledger command.
LEDGER_MIN_MODULE = "5.1.0-rc1"

DESC_CHANGE = "Changed in Foundry"
DESC_OPENING = "Matched to Foundry's coins when linked"

#: The most ledger items one command carries: the module refuses more
#: (``LOOT_MAX`` in its ``ledger.js``). The rest stay out of Foundry and the GM
#: is told how many.
MAX_LOOT = 100
MAX_LOOT_FAILURES = 3
MAX_REFUSED = 200
MAX_SUGGESTIONS = 200

MSG_NOT_FOUND = "That suggestion isn't there anymore."
MSG_DECIDED = "Someone has already decided that suggestion."
MSG_MOVED_ON = "Someone else holds that item now, so the suggestion is gone."
MSG_BAD_ACTION = "That isn't something this suggestion can do."

_FLUSH = "qb_foundry_ledger_flush"
_LATE = "qb_foundry_ledger_late"
#: How many late notes a link remembers, so one delivered twice counts once.
MAX_LATE = 50

#: A ledger line's currency → the coin it is, by its first word.
_COIN_WORDS = {
    "pp": "pp",
    "platinum": "pp",
    "gp": "gp",
    "gold": "gp",
    "ep": "ep",
    "electrum": "ep",
    "sp": "sp",
    "silver": "sp",
    "cp": "cp",
    "copper": "cp",
}


class _Late(NamedTuple):
    """A note that failed the first time: its own key, and when it was made."""

    key: str
    at: str


class LedgerSyncError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


# ── Coins ────────────────────────────────────────────────────────────────────


def coin_of(currency: str | None) -> str | None:
    """The coin a ledger line is in: ``None`` or ``""`` is gold; a currency
    that isn't a coin ("credits", "favours") is None, and is never synced."""
    if currency is None or not currency.strip():
        return "gp"
    word = currency.strip().lower().replace(".", " ").split()[0]
    return _COIN_WORDS.get(word)


def entry_cp(system: str, amount: Any, currency: str | None) -> int | None:
    """A ledger amount in copper, or None when it isn't in coins."""
    coin = coin_of(currency)
    rates = L.COIN_RATES.get(system) or {}
    if coin is None or coin not in rates:
        return None
    try:
        value = Decimal(str(amount)) * rates[coin]
    except (ArithmeticError, ValueError):
        return None
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _gp(cp: int) -> Decimal:
    return (Decimal(cp) / 100).quantize(Decimal("0.01"))


# ── The link's state ─────────────────────────────────────────────────────────


def _state(link: FoundryLink) -> dict[str, Any]:
    return dict(link.ledger or {})


def _save(link: FoundryLink, state: dict[str, Any]) -> None:
    link.ledger = dict(state)  # a new object, so the JSONB change is seen


def _version_ok(version: str | None) -> bool:
    from app.services.foundry_sheets import _version_key

    return _version_key(version or "") >= _version_key(LEDGER_MIN_MODULE)


async def _locked(db: AsyncSession, link_id: uuid.UUID) -> FoundryLink | None:
    """The link as it is now, held until the transaction ends. Its ledger state
    is read, changed and written whole, so two at once would lose one of the
    changes (#1769). A caller that also takes the command takes that first."""
    return await db.scalar(
        select(FoundryLink)
        .where(FoundryLink.id == link_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def _chosen(
    db: AsyncSession, campaign_id: uuid.UUID, character_id: uuid.UUID | None
):
    """``(ready, character, link)`` for a character linked and chosen in this
    campaign's paired world, the link locked, or None."""
    from app.services import foundry_sheets as FS

    if character_id is None:
        return None
    character = await db.get(CampaignCharacter, character_id)
    if (
        character is None
        or character.campaign_id != campaign_id
        or character.foundry_document_id is None
    ):
        return None
    try:
        ready = await FS._ready(db, campaign_id, need_module=False)
    except FS.SheetFoundryError:
        return None
    link = await FS.link_for(db, ready.world.id, character.id)
    link = await _locked(db, link.id) if link is not None else None
    if link is None or FS._pending(link):
        return None
    return ready, character, link


def _mark(db, character_id: uuid.UUID) -> None:
    session = getattr(db, "sync_session", db)
    session.info.setdefault(_FLUSH, set()).add(character_id)


@event.listens_for(OrmSession, "after_commit")
def _after_commit(session) -> None:
    # A released SAVEPOINT calls this too, before the change is saved (#1820).
    if session.in_nested_transaction():
        return
    ids = session.info.pop(_FLUSH, None) or ()
    late = session.info.pop(_LATE, None) or ()
    if not ids and not late:
        return
    try:
        from app.tasks import foundry_tasks

        for note in late:
            foundry_autosend.queue_autosend_task(foundry_tasks.ledger_note, *note)
        for character_id in ids:
            # Off the event loop, so a slow broker can't stall it (#841).
            foundry_autosend.queue_autosend_task(
                foundry_tasks.ledger_flush, str(character_id)
            )
    except Exception:  # noqa: BLE001 - the next report from Foundry retries
        logger.warning("Foundry ledger sync could not be queued")


@event.listens_for(OrmSession, "after_soft_rollback")
def _after_rollback(session, previous_transaction=None) -> None:
    # Only the outermost transaction's rollback forgets what was noted: a
    # SAVEPOINT rolled back inside it (begin_nested) leaves the rest of the
    # transaction, and what it noted, to commit.
    if previous_transaction is not None and previous_transaction.parent is not None:
        return
    session.info.pop(_FLUSH, None)
    session.info.pop(_LATE, None)


# ── Noting a ledger change (the caller's transaction) ────────────────────────


async def note_gold(db: AsyncSession, entry: GoldLedgerEntry, sign: int) -> None:
    """A gold movement for a character was made (+1), removed (-1) or brought
    back (+1): its amount goes to Foundry as a change. A movement Foundry made
    is never sent back; before the first report after linking, the opening
    entry reconciles instead, so nothing is sent twice."""
    if entry.character_id is None or entry.foundry_origin is not None:
        return
    # The ledger's own write first: if that fails, it is the caller's to say.
    await db.flush()
    entry_id = entry.id
    try:
        async with db.begin_nested():
            await _note_gold(db, entry, sign)
    except Exception:  # noqa: BLE001 - the ledger write never fails for Foundry
        logger.warning(
            "Foundry ledger: a gold change could not be noted; trying again",
            exc_info=True,
        )
        _later(db, "gold", entry_id, sign)


async def _note_gold(
    db: AsyncSession, entry: GoldLedgerEntry, sign: int, late: _Late | None = None
) -> None:
    found = await _chosen(db, entry.campaign_id, entry.character_id)
    if found is None:
        return
    ready, character, link = found
    cp = entry_cp(ready.system_key, entry.amount, entry.currency)
    state = _state(link)
    if not cp or state.get("expected_cp") is None:
        return
    if late is not None:
        done = list(state.get("late") or [])
        opened = state.get("opened_at")
        # Delivered twice, or the opening entry has counted this line already.
        if late.key in done or (opened and opened > late.at):
            return
        state["late"] = [*done, late.key][-MAX_LATE:]
    delta = sign * cp
    key = str(entry.id)
    refused = dict(state.get("refused") or {})
    if key in refused:
        # Foundry never took this line's change: removing (or bringing
        # back) the line settles against that, and nothing is sent for it.
        rest = int(refused[key]) + delta
        if rest:
            refused[key] = rest
        else:
            refused.pop(key)
        state["refused"] = refused
        _save(link, state)
        return
    state["outbox_cp"] = int(state.get("outbox_cp") or 0) + delta
    entries = dict(state.get("outbox_entries") or {})
    entries[key] = int(entries.get(key) or 0) + delta
    if not entries[key]:
        entries.pop(key)
    state["outbox_entries"] = entries
    state["prefer"] = coin_of(entry.currency) or "gp"
    _save(link, state)
    _mark(db, character.id)


async def note_loot(db: AsyncSession, campaign_id: uuid.UUID, character_ids) -> None:
    """These characters' ledger items changed (a line given, taken, removed,
    brought back or edited): their Foundry items follow on the next flush."""
    # In one order, so two moves between the same people can't deadlock.
    ids = sorted({c for c in character_ids if c is not None})
    if not ids:
        return
    await db.flush()
    try:
        async with db.begin_nested():
            for character_id in ids:
                await _note_loot(db, campaign_id, character_id)
    except Exception:  # noqa: BLE001 - the ledger write never fails for Foundry
        logger.warning(
            "Foundry ledger: a loot change could not be noted; trying again",
            exc_info=True,
        )
        for character_id in ids:
            _later(db, "loot", character_id)


async def _note_loot(
    db: AsyncSession, campaign_id: uuid.UUID, character_id: uuid.UUID
) -> None:
    found = await _chosen(db, campaign_id, character_id)
    if found is None:
        return
    _ready, character, link = found
    state = _state(link)
    state["loot_dirty"] = True
    state["loot_failures"] = 0
    _save(link, state)
    _mark(db, character.id)


def _later(db, kind: str, subject_id: uuid.UUID, sign: int = 0) -> None:
    """A change that couldn't be noted: once the ledger's own write is saved, a
    worker task notes it (:func:`note_late`, #1820)."""
    session = getattr(db, "sync_session", db)
    session.info.setdefault(_LATE, []).append(
        (kind, str(subject_id), sign, uuid.uuid4().hex, utcnow().isoformat())
    )


async def note_late(
    db: AsyncSession, kind: str, subject_id: uuid.UUID, sign: int, key: str, at: str
) -> None:
    """Note a change that failed the first time. Commits; raises if it fails
    again, and the task tries once more. Safe to run twice."""
    if kind == "gold":
        entry = await db.get(GoldLedgerEntry, subject_id)
        if entry is not None:
            await _note_gold(db, entry, sign, _Late(key, at))
    else:
        character = await db.get(CampaignCharacter, subject_id)
        if character is not None:
            await _note_loot(db, character.campaign_id, character.id)
    await db.commit()


# ── Sending ──────────────────────────────────────────────────────────────────


def _with_foundry(cmd: FoundryCommand) -> bool:
    """Whether Foundry may have made this change already. One that was sent and
    went back to the queue may have been: the module answers it by its id, so
    it must go again exactly as it was (#1769)."""
    return cmd.status == "sent" or (cmd.attempts or 0) > 0


async def _held_lines(
    db: AsyncSession, campaign_id: uuid.UUID, character_id: uuid.UUID
) -> list[LootEntry]:
    return list(
        (
            await db.execute(
                select(LootEntry)
                .where(
                    LootEntry.campaign_id == campaign_id,
                    LootEntry.holder_kind == HOLDER_CHARACTER,
                    LootEntry.holder_character_id == character_id,
                    LootEntry.deleted_at.is_(None),
                )
                .order_by(LootEntry.created_at)
            )
        )
        .scalars()
        .all()
    )


def _rules(campaign: Any) -> str:
    value = getattr(campaign, "dnd5e_rules", None)
    return value if value in ("2014", "2024") else "2024"


async def _loot_payload(
    db: AsyncSession, character: CampaignCharacter, system: str, state: dict
) -> dict[str, Any]:
    from app.models.campaign import Campaign

    campaign = await db.get(Campaign, character.campaign_id)
    sent = state.get("loot_sent") or {}
    entries = []
    held = await _held_lines(db, character.campaign_id, character.id)
    for line in held[:MAX_LOOT]:
        key = str(line.id)
        qty = max(1, int(line.qty or 1))
        prior = sent.get(key)
        entries.append(
            {
                "entry": key,
                "name": " ".join(line.name.split())[: L.NAME_MAX],
                "qty": qty,
                "item_id": line.foundry_item_id,
                "qty_delta": qty - prior if isinstance(prior, int) else 0,
            }
        )
    packs = L.LOOT_PACKS.get(system, {})
    return {
        # Not read by the module: what the answer tells the GM (``on_result``).
        "left_out": max(0, len(held) - MAX_LOOT),
        "entries": entries,
        "packs": packs.get(_rules(campaign) if system == "dnd5e" else "", []),
        "fallback_type": L.FALLBACK_TYPE.get(system, "loot"),
    }


async def flush(
    db: AsyncSession, redis, character_id: uuid.UUID, *, now: datetime | None = None
) -> str:
    """Turn a character's outbox into its ledger command: ``queued``,
    ``coalesced`` (into one still waiting for the world), ``busy`` (one is
    with Foundry now; its result flushes again), ``nothing``, or why not."""
    from app.services import foundry_push
    from app.services.foundry_sheets import SOURCE_TYPE

    now = now or utcnow()
    character = await db.get(CampaignCharacter, character_id)
    if character is None:
        return "no_character"
    # The command first and then the link: the order an answer takes them in.
    existing = await foundry_push._active_command(
        db, character.campaign_id, SOURCE_TYPE, character.id, LEDGER_INDEX, lock=True
    )
    found = await _chosen(db, character.campaign_id, character.id)
    if found is None:
        return "not_linked"
    ready, character, link = found
    if not _version_ok(ready.world.module_version):
        return "old_module"
    state = _state(link)
    outbox = int(state.get("outbox_cp") or 0)
    dirty = bool(state.get("loot_dirty"))
    if not outbox and not dirty:
        return "nothing"
    if existing is not None and _with_foundry(existing):
        return "busy"
    payload = (
        dict(existing.payload)
        if existing is not None
        else {
            "document_id": character.foundry_document_id,
            "values": [],
            "ledger": {"system": ready.system_key},
        }
    )
    ledger = dict(payload.get("ledger") or {"system": ready.system_key})
    if outbox or state.get("outbox_entries"):
        total = int(ledger.get("coins_cp") or 0) + outbox
        prefer = state.get("prefer") or "gp"
        ledger.pop("coins", None)
        ledger.pop("coins_cp", None)
        if total:
            ledger["coins_cp"] = total
            ledger["coins"] = L.split_cp(ready.system_key, total, prefer)
        # Which ledger lines the coins came from, so a refusal is kept per
        # line (``on_result``). Not read by the module.
        carried = dict(ledger.get("gold_entries") or {})
        for key, cp in (state.get("outbox_entries") or {}).items():
            carried[key] = int(carried.get(key) or 0) + int(cp)
            if not carried[key]:
                carried.pop(key)
        ledger.pop("gold_entries", None)
        if carried and total:
            ledger["gold_entries"] = carried
        state["outbox_cp"] = 0
        state["outbox_entries"] = {}
    if dirty:
        loot = await _loot_payload(db, character, ready.system_key, state)
        # Nothing held and nothing ever applied: there is nothing for Foundry
        # to add or take away (a failed add whose line was then removed).
        if loot["entries"] or state.get("loot_sent"):
            ledger["loot"] = loot
        else:
            ledger.pop("loot", None)
        state["loot_dirty"] = False
    _save(link, state)
    if "coins" not in ledger and "loot" not in ledger:
        if existing is not None:
            await db.delete(existing)  # gold given and taken back: nothing to do
        await db.commit()
        return "nothing"
    payload["ledger"] = ledger
    if existing is not None:
        existing.payload = payload
        await db.commit()
        # A claim made while this held the command passed it over.
        await foundry_push.publish_nudge(redis, character.campaign_id)
        return "coalesced"
    db.add(
        FoundryCommand(
            campaign_id=character.campaign_id,
            kind="set_play",
            payload=payload,
            source_type=SOURCE_TYPE,
            source_id=character.id,
            source_index=LEDGER_INDEX,
            link_id=link.id,
            label=character.name[:200],
            status="queued",
            created_at=now,
            expires_at=now + foundry_push.COMMAND_LIFETIME,
        )
    )
    from sqlalchemy.exc import IntegrityError

    try:
        await db.commit()
    except IntegrityError:
        # Another flush got there first (one active command per slot): it
        # carried this outbox too, or the next flush will.
        await db.rollback()
        return "busy"
    await foundry_push.publish_nudge(redis, character.campaign_id)
    return "queued"


async def on_result(
    db: AsyncSession,
    cmd: FoundryCommand,
    ok: bool,
    result: dict[str, Any] | None,
    now: datetime,
    *,
    retry: bool = True,
) -> None:
    """A ledger command's answer (the caller's transaction). On success the
    coins it moved join the total the ledger expects, and the items it made are
    remembered on their lines. On failure the reason is kept for the GM, and
    the items are tried again a few times (not without *retry*)."""
    if cmd.source_index != LEDGER_INDEX or cmd.link_id is None:
        return
    link = await _locked(db, cmd.link_id)
    if link is None:
        return
    ledger = (cmd.payload or {}).get("ledger") or {}
    state = _state(link)
    carried = ledger.get("gold_entries")
    carried = carried if isinstance(carried, dict) else {}
    if ok:
        coins_cp = ledger.get("coins_cp")
        if isinstance(coins_cp, int) and state.get("expected_cp") is not None:
            state["expected_cp"] = int(state["expected_cp"]) + coins_cp
        if carried and state.get("refused"):
            # A result that arrives after its command was failed (a late
            # answer): what was counted as refused was applied after all.
            refused = dict(state["refused"])
            for key, cp in carried.items():
                if key in refused and isinstance(cp, int):
                    rest = int(refused[key]) - cp
                    if rest:
                        refused[key] = rest
                    else:
                        refused.pop(key)
            state["refused"] = refused
        loot = ledger.get("loot")
        answer = (result or {}).get("loot")
        answer = answer if isinstance(answer, dict) else {}
        state.pop("problem", None)
        if isinstance(loot, dict) and answer.get("error") is True:
            # The coins moved; some of the items didn't: those are tried again.
            # What the answer names was done, so only the rest goes again.
            made = answer.get("items")
            if isinstance(made, dict):
                sent = dict(state.get("loot_sent") or {})
                for e in loot.get("entries") or []:
                    if not isinstance(e, dict) or e.get("entry") not in made:
                        continue
                    if isinstance(e.get("qty"), int):
                        sent[e["entry"]] = e["qty"]
                state["loot_sent"] = sent
                await _remember_items(db, cmd, made)
            failures = int(state.get("loot_failures") or 0) + 1
            state["loot_failures"] = failures
            state["loot_dirty"] = failures < MAX_LOOT_FAILURES
            state["problem"] = "Foundry could not change this character's items."
        elif isinstance(loot, dict):
            state["loot_sent"] = {
                e["entry"]: e["qty"]
                for e in loot.get("entries") or []
                if isinstance(e, dict) and isinstance(e.get("qty"), int)
            }
            made = answer.get("items")
            if isinstance(made, dict):
                await _remember_items(db, cmd, made)
            state["loot_failures"] = 0
            if loot.get("left_out"):
                state["left_out"] = int(loot["left_out"])
            else:
                state.pop("left_out", None)
    else:
        state["problem"] = (cmd.error or "Foundry could not make that change.")[:300]
        if isinstance(ledger.get("coins_cp"), int) and carried:
            # Foundry took none of these coins: remember them per line, so the
            # next change is worked out from what Foundry really holds.
            refused = dict(state.get("refused") or {})
            for key, cp in carried.items():
                if not isinstance(cp, int) or not cp:
                    continue
                rest = int(refused.get(key) or 0) + cp
                if rest:
                    refused[key] = rest
                else:
                    refused.pop(key, None)
            state["refused"] = dict(list(refused.items())[-MAX_REFUSED:])
        if "loot" in ledger and retry:
            failures = int(state.get("loot_failures") or 0) + 1
            state["loot_failures"] = failures
            state["loot_dirty"] = failures < MAX_LOOT_FAILURES
    _save(link, state)
    if state.get("outbox_cp") or state.get("loot_dirty"):
        _mark(db, cmd.source_id)


async def ended(db: AsyncSession, command_ids: list[uuid.UUID], now: datetime) -> None:
    """Commands that ended without an answer (the caller's transaction): no
    answer after every try, waited too long, or cancelled by the GM. A ledger
    command's change must not vanish with it (#1769). One that waited too long
    and never left goes back to be sent; any other is shown to the GM as one
    Foundry didn't make, and a late answer still settles it."""
    if not command_ids:
        return
    from app.services.foundry_sheets import SOURCE_TYPE

    commands = await db.scalars(
        select(FoundryCommand)
        .where(
            FoundryCommand.id.in_(command_ids),
            FoundryCommand.kind == "set_play",
            FoundryCommand.source_type == SOURCE_TYPE,
            FoundryCommand.source_index == LEDGER_INDEX,
        )
        .order_by(FoundryCommand.link_id)
        .execution_options(populate_existing=True)
    )
    for cmd in commands.all():
        if cmd.error_code == "expired" and not cmd.attempts:
            await _put_back(db, cmd)
        else:
            await on_result(db, cmd, False, None, now, retry=False)


async def _put_back(db: AsyncSession, cmd: FoundryCommand) -> None:
    link = await _locked(db, cmd.link_id) if cmd.link_id is not None else None
    if link is None:
        return
    ledger = (cmd.payload or {}).get("ledger") or {}
    state = _state(link)
    state["outbox_cp"] = int(state.get("outbox_cp") or 0) + int(
        ledger.get("coins_cp") or 0
    )
    entries = dict(state.get("outbox_entries") or {})
    for key, cp in (ledger.get("gold_entries") or {}).items():
        entries[key] = int(entries.get(key) or 0) + int(cp)
        if not entries[key]:
            entries.pop(key)
    state["outbox_entries"] = entries
    if "loot" in ledger:
        state["loot_dirty"] = True
    _save(link, state)
    _mark(db, cmd.source_id)


async def _remember_items(db: AsyncSession, cmd: FoundryCommand, made: dict) -> None:
    for key, item_id in list(made.items())[:MAX_LOOT]:
        if not (isinstance(item_id, str) and L._ID.match(item_id)):
            continue
        try:
            entry_id = uuid.UUID(str(key))
        except ValueError:
            continue
        line = await db.get(LootEntry, entry_id)
        if (
            line is not None
            and line.campaign_id == cmd.campaign_id
            and line.holder_character_id == cmd.source_id
        ):
            line.foundry_item_id = item_id


# ── What Foundry reports ─────────────────────────────────────────────────────


async def _session_now(db: AsyncSession, campaign_id: uuid.UUID) -> uuid.UUID | None:
    from app.models.session import Session, SessionStatus

    return await db.scalar(
        select(Session.id)
        .where(
            Session.campaign_id == campaign_id,
            Session.status == SessionStatus.in_progress,
        )
        .limit(1)
    )


async def _ledger_cp(
    db: AsyncSession, system: str, campaign_id: uuid.UUID, character_id: uuid.UUID
) -> int:
    rows = (
        await db.execute(
            select(GoldLedgerEntry.amount, GoldLedgerEntry.currency).where(
                GoldLedgerEntry.campaign_id == campaign_id,
                GoldLedgerEntry.character_id == character_id,
                GoldLedgerEntry.deleted_at.is_(None),
            )
        )
    ).all()
    return sum(entry_cp(system, amount, currency) or 0 for amount, currency in rows)


async def _write_movement(
    db: AsyncSession,
    character: CampaignCharacter,
    cp: int,
    origin: str,
    description: str,
) -> GoldLedgerEntry:
    entry = GoldLedgerEntry(
        campaign_id=character.campaign_id,
        session_id=await _session_now(db, character.campaign_id),
        amount=_gp(cp),
        currency="gp",
        description=description,
        member_user_id=character.user_id,
        character_id=character.id,
        foundry_origin=origin,
    )
    db.add(entry)
    await db.flush()
    return entry


async def observe(
    db: AsyncSession,
    character: CampaignCharacter,
    link: FoundryLink,
    actor: dict[str, Any],
    system: str,
    now: datetime,
) -> None:
    """A ``character_build`` report of a chosen character (the caller's
    transaction): coins Foundry changed become a ledger entry, and what it
    carries is compared with the ledger. Then anything waiting is sent."""
    from app.services import foundry_push
    from app.services.foundry_sheets import SOURCE_TYPE

    link = await _locked(db, link.id) or link
    state = _state(link)
    coins = L.coins_of(system, actor)
    if coins is not None:
        observed = L.value_cp(system, coins)
        state["coins"] = coins
        state["coins_cp"] = observed
        command = await foundry_push._active_command(
            db, character.campaign_id, SOURCE_TYPE, character.id, LEDGER_INDEX
        )
        in_flight = (
            command is not None
            and _with_foundry(command)
            and "coins" in ((command.payload or {}).get("ledger") or {})
        )
        expected = state.get("expected_cp")
        if expected is None:
            # The first report since the link was chosen: the ledger takes
            # Foundry's coins as they are (D374), as one opening movement.
            diff = observed - await _ledger_cp(
                db, system, character.campaign_id, character.id
            )
            if diff:
                await _write_movement(db, character, diff, "opening", DESC_OPENING)
            state["expected_cp"] = observed
            state["opened_at"] = utcnow().isoformat()
        elif observed != int(expected) and not in_flight:
            await _write_movement(
                db, character, observed - int(expected), "change", DESC_CHANGE
            )
            state["expected_cp"] = observed
    carried = L.carried_of(system, actor)
    if carried is not None:
        state["carried"] = carried
        _save(link, state)
        await recompute(db, character, link, carried, now)
    _save(link, state)
    if state.get("outbox_cp") or state.get("loot_dirty"):
        _mark(db, character.id)


# ── Suggested updates ────────────────────────────────────────────────────────


async def _campaign_lines(db: AsyncSession, campaign_id: uuid.UUID) -> list[LootEntry]:
    return list(
        (
            await db.execute(
                select(LootEntry).where(
                    LootEntry.campaign_id == campaign_id,
                    LootEntry.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )


async def _carried_elsewhere(
    db: AsyncSession, link: FoundryLink
) -> tuple[set[str], set[str]]:
    """The item ids and ledger flags the world's other linked characters
    carry, as last reported."""
    from app.services.foundry_sheets import BUILD_INDEX, SOURCE_TYPE

    rows = (
        await db.execute(
            select(FoundryLink.ledger).where(
                FoundryLink.world_id == link.world_id,
                FoundryLink.source_type == SOURCE_TYPE,
                FoundryLink.source_index == BUILD_INDEX,
                FoundryLink.id != link.id,
            )
        )
    ).scalars()
    ids: set[str] = set()
    flags: set[str] = set()
    for ledger in rows:
        for item in (ledger or {}).get("carried") or []:
            if isinstance(item, dict):
                if item.get("id"):
                    ids.add(str(item["id"]))
                if item.get("loot"):
                    flags.add(str(item["loot"]))
    return ids, flags


def _norm(name: Any) -> str:
    if not isinstance(name, str):
        return ""
    out = name.replace("\u2019", "'").replace("\u2018", "'")
    return " ".join(out.casefold().split())


async def _sheet_row_names(db: AsyncSession, character: CampaignCharacter) -> set[str]:
    """The names of the character's build rows (inventory, weapons, armour,
    consumables, and the rest of the sheet's entries): never treasure, whether
    or not Foundry's item carries Wayside Table's row flag (rc4 live check: after
    "Use Foundry's character" or Update from Foundry, the rows read in from
    Foundry are unflagged, and each became a "gained" suggestion)."""
    from app.models.reference_entry import ReferenceEntry
    from app.models.sheet import CharacterSheet

    if character.lore_entry_id is None:
        return set()
    sheet = await db.scalar(
        select(CharacterSheet).where(
            CharacterSheet.lore_entry_id == character.lore_entry_id,
            CharacterSheet.entity_kind == "character",
            CharacterSheet.status == "active",
        )
    )
    if sheet is None:
        return set()
    names: set[str] = set()
    ref_ids: list[uuid.UUID] = []
    for entry in sheet.entries or []:
        if not isinstance(entry, dict):
            continue
        name = _norm(entry.get("name"))
        if name:
            names.add(name)
        ref = entry.get("ref") if isinstance(entry.get("ref"), dict) else {}
        try:
            if ref.get("entry_id"):
                ref_ids.append(uuid.UUID(str(ref["entry_id"])))
        except ValueError:
            continue
    if ref_ids:
        rows = await db.scalars(
            select(ReferenceEntry.name).where(ReferenceEntry.id.in_(ref_ids))
        )
        names |= {_norm(n) for n in rows if _norm(n)}
    return names


async def recompute(
    db: AsyncSession,
    character: CampaignCharacter,
    link: FoundryLink,
    carried: list[dict[str, Any]],
    now: datetime,
) -> None:
    """What this character carries in Foundry, against the ledger: the
    pending suggestions are made to match. A decided suggestion (accepted or
    dismissed) is kept and never offered again for the same item."""
    lines = await _campaign_lines(db, character.campaign_id)
    by_id = {str(e.id): e for e in lines}
    by_item = {e.foundry_item_id: e for e in lines if e.foundry_item_id}
    here_ids = {str(i["id"]) for i in carried}
    here_flags = {str(i["loot"]) for i in carried if i.get("loot")}
    elsewhere_ids, elsewhere_flags = await _carried_elsewhere(db, link)
    build_names = await _sheet_row_names(db, character)
    want: dict[tuple[str, str], dict[str, Any]] = {}

    def held_here(line: LootEntry) -> bool:
        return (
            line.holder_kind == HOLDER_CHARACTER
            and line.holder_character_id == character.id
        )

    for item in carried:
        line = by_id.get(str(item["loot"])) if item.get("loot") else None
        line = line or by_item.get(item["id"])
        if line is not None:
            if held_here(line):
                if line.foundry_item_id != item["id"]:
                    line.foundry_item_id = item["id"]  # found it: remember it
                continue
            want[("moved", item["id"])] = {
                "foundry_item_id": item["id"],
                "loot_entry_id": line.id,
                "from_character_id": line.holder_character_id
                if line.holder_kind == HOLDER_CHARACTER
                else None,
                "name": item["name"],
                "qty": item["qty"],
            }
            continue
        if item.get("loot") or item.get("row"):
            # Wayside Table's own: a ledger line since removed (the next send
            # takes it away), or one of the sheet's build rows. Not treasure.
            continue
        if _norm(item["name"]) in build_names:
            # A build row the sheet already has, unflagged because it was read
            # in from Foundry: the character's gear, not treasure (rc4).
            continue
        want[("gained", item["id"])] = {
            "foundry_item_id": item["id"],
            "name": item["name"],
            "qty": item["qty"],
        }
    for line in lines:
        if not held_here(line) or not line.foundry_item_id:
            continue
        key = str(line.id)
        if line.foundry_item_id in here_ids or key in here_flags:
            continue
        if line.foundry_item_id in elsewhere_ids or key in elsewhere_flags:
            continue  # another character has it: theirs says "moved"
        want[("removed", key)] = {
            "loot_entry_id": line.id,
            "foundry_item_id": line.foundry_item_id,
            "name": line.name[: L.NAME_MAX],
            "qty": max(1, int(line.qty or 1)),
        }

    rows = list(
        (
            await db.execute(
                select(FoundrySuggestion).where(
                    FoundrySuggestion.character_id == character.id
                )
            )
        )
        .scalars()
        .all()
    )
    existing = {(r.kind, r.item_key): r for r in rows}
    for key, row in existing.items():
        if row.status == "pending" and key not in want:
            await db.delete(row)  # Foundry and the ledger agree again
    added = 0
    for (kind, item_key), fields in want.items():
        row = existing.get((kind, item_key))
        if row is not None:
            if row.status == "pending":
                for name, value in fields.items():
                    setattr(row, name, value)
            continue
        if len(rows) + added >= MAX_SUGGESTIONS:
            break
        db.add(
            FoundrySuggestion(
                id=uuid.uuid4(),
                campaign_id=character.campaign_id,
                character_id=character.id,
                kind=kind,
                item_key=item_key,
                created_at=now,
                **fields,
            )
        )
        added += 1
    await db.flush()


def suggestion_view(row: FoundrySuggestion, names: dict) -> dict[str, Any]:
    return {
        "id": row.id,
        "kind": row.kind,
        "character_id": row.character_id,
        "character_name": names.get(row.character_id),
        "from_character_id": row.from_character_id,
        "from_character_name": names.get(row.from_character_id),
        "loot_entry_id": row.loot_entry_id,
        "name": row.name,
        "qty": row.qty,
        "created_at": row.created_at,
    }


async def pending(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    character_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    """The GM's pending suggestions for a campaign, or one character."""
    stmt = select(FoundrySuggestion).where(
        FoundrySuggestion.campaign_id == campaign_id,
        FoundrySuggestion.status == "pending",
    )
    if character_id is not None:
        stmt = stmt.where(FoundrySuggestion.character_id == character_id)
    rows = list(
        (
            await db.execute(
                stmt.order_by(FoundrySuggestion.created_at).limit(MAX_SUGGESTIONS)
            )
        )
        .scalars()
        .all()
    )
    ids = {r.character_id for r in rows} | {
        r.from_character_id for r in rows if r.from_character_id
    }
    names = {}
    if ids:
        names = dict(
            (
                await db.execute(
                    select(CampaignCharacter.id, CampaignCharacter.name).where(
                        CampaignCharacter.id.in_(ids),
                        CampaignCharacter.campaign_id == campaign_id,
                    )
                )
            ).all()
        )
    return [suggestion_view(r, names) for r in rows]


async def problem_for(
    db: AsyncSession, campaign_id: uuid.UUID, character_id: uuid.UUID
) -> str | None:
    found = await _chosen(db, campaign_id, character_id)
    if found is None:
        return None
    state = _state(found[2])
    if state.get("problem"):
        return state["problem"]
    left_out = state.get("left_out")
    if not left_out:
        return None
    rest = "1 more isn't" if left_out == 1 else f"{left_out} more aren't"
    return (
        f"Foundry holds the first {MAX_LOOT} of this character's ledger items. "
        f"{rest} in Foundry."
    )


async def _suggestion(
    db: AsyncSession, campaign_id: uuid.UUID, suggestion_id: uuid.UUID
) -> FoundrySuggestion:
    row = await db.scalar(
        select(FoundrySuggestion)
        .where(
            FoundrySuggestion.id == suggestion_id,
            FoundrySuggestion.campaign_id == campaign_id,
        )
        .with_for_update()
    )
    if row is None:
        raise LedgerSyncError(404, MSG_NOT_FOUND)
    if row.status != "pending":
        raise LedgerSyncError(409, MSG_DECIDED)
    return row


#: What each kind of suggestion can do. The first is what Accept does.
ACTIONS = {"gained": ("add",), "removed": ("remove", "pool"), "moved": ("move",)}


async def accept(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    user: User,
    action: str | None = None,
) -> dict[str, Any]:
    """The GM takes a suggestion: the ledger changes as it says. This is the
    one path that changes the ledger from Foundry's items, so a later
    "apply suggestions automatically" setting calls it too."""
    from app.schemas.loot import HolderIn, LootCreate, LootTransfer
    from app.services import loot_service

    row = await _suggestion(db, campaign_id, suggestion_id)
    action = action or ACTIONS[row.kind][0]
    if action not in ACTIONS[row.kind]:
        raise LedgerSyncError(422, MSG_BAD_ACTION)
    session_id = await _session_now(db, campaign_id)
    if row.kind == "gained":
        # One transaction: the line knows its Foundry item before anything is
        # sent, so the module marks that item as the ledger's instead of making
        # a second one.
        data = LootCreate(
            name=row.name[:300],
            qty=max(1, row.qty),
            holder=HolderIn(kind="character", character_id=row.character_id),
            session_id=session_id,
        )
        holder = await loot_service.resolve_holder(
            db,
            campaign_id,
            holder=data.holder,
            holder_user_id=None,
            session_id=session_id,
        )
        line = LootEntry(
            campaign_id=campaign_id,
            session_id=session_id,
            name=data.name,
            qty=data.qty,
            foundry_item_id=row.foundry_item_id,
            created_by_id=user.id,
        )
        loot_service._set_holder(line, holder)
        db.add(line)
        await db.flush()
        db.add(
            loot_service._custody(
                line,
                "found",
                before=None,
                after=holder,
                session_id=session_id,
                note=None,
                actor_id=user.id,
            )
        )
        row.status = "accepted"
        row.decided_at = utcnow()
        row.decided_by_id = user.id
        await note_loot(db, campaign_id, [row.character_id])
        await db.commit()
        return {"status": "accepted", "loot_entry_id": line.id}
    line = await db.get(LootEntry, row.loot_entry_id) if row.loot_entry_id else None
    if line is None or line.campaign_id != campaign_id or line.deleted_at is not None:
        await db.delete(row)
        await db.commit()
        raise LedgerSyncError(404, MSG_NOT_FOUND)
    # The suggestion is about the item as this character held it. Given to
    # someone else since, it is not theirs to lose (#1776).
    holder = row.from_character_id if row.kind == "moved" else row.character_id
    if line.holder_kind != HOLDER_CHARACTER or line.holder_character_id != holder:
        await db.delete(row)
        await db.commit()
        raise LedgerSyncError(409, MSG_MOVED_ON)
    row.status = "accepted"
    row.decided_at = utcnow()
    row.decided_by_id = user.id
    await db.flush()
    if action == "remove":
        line.deleted_at = utcnow()
        await note_loot(db, campaign_id, [line.holder_character_id])
        await db.commit()
    elif action == "pool":
        await loot_service.transfer_loot(
            db,
            line,
            LootTransfer(holder=HolderIn(kind=HOLDER_POOL), session_id=session_id),
            actor_id=user.id,
        )
    else:  # move
        line.foundry_item_id = row.foundry_item_id
        await loot_service.transfer_loot(
            db,
            line,
            LootTransfer(
                holder=HolderIn(kind="character", character_id=row.character_id),
                session_id=session_id,
            ),
            actor_id=user.id,
        )
    return {"status": "accepted", "loot_entry_id": line.id}


async def dismiss(
    db: AsyncSession, campaign_id: uuid.UUID, suggestion_id: uuid.UUID, user: User
) -> dict[str, Any]:
    """ "Not treasure": kept as dismissed, so the same item isn't offered again."""
    row = await _suggestion(db, campaign_id, suggestion_id)
    row.status = "dismissed"
    row.decided_at = utcnow()
    row.decided_by_id = user.id
    await db.commit()
    return {"status": "dismissed"}


# ── The ledger lines a character holds, for the sheet ────────────────────────


async def held_views(
    db: AsyncSession, campaign_id: uuid.UUID, character_id: uuid.UUID, user: User
) -> list[dict[str, Any]]:
    """The party ledger's lines this character holds, as *user* may read them.
    Read from the ledger every time, never copied onto the sheet, so the two
    can't drift: the ledger is where they are edited."""
    from app.services import loot_service

    lines = await _held_lines(db, campaign_id, character_id)
    views = await loot_service.loot_views(db, campaign_id, user.id, lines)
    return [
        {"id": v["id"], "name": v["name"], "qty": v["qty"], "page": v["page"]}
        for v in views
    ]
