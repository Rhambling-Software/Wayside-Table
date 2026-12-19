"""The Foundry play record: what happened in Foundry while a session was played (#1382).

Contract: ``docs/design/foundry-play-record.md`` (phase A: capture and storage).
The holder's module sends batches of compact facts read off chat messages and
combat; this module validates them again (the browser is not trusted), keeps
them only while the campaign has a session ``in_progress``, asks the campaign's
adapter for each event's kind and summary, and inserts them idempotently.

Rules that hold here:

* **Only while a session is being played.** No session in progress, nothing is
  stored.
* **Audience is kept.** An event not marked ``public`` is ``gm``.
* **Compact facts, never chat HTML.** Every string is stripped to plain text,
  cleaned of NULs and capped.
* **Nothing in here logs a name, a value or a line of chat:** only counts.
"""

from __future__ import annotations

import html
import json
import logging
import math
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.foundry.adapters import PlayEvent, PlayField, generic_play_event
from app.foundry.text import clean_text
from app.models.foundry import PLAY_KINDS, FoundryEvent, FoundryWorld
from app.models.session import Session, SessionStatus
from app.services import foundry_push

logger = logging.getLogger(__name__)

# ── Caps from the contract ───────────────────────────────────────────────────

MAX_EVENTS = 20
MAX_FIELDS = 20
MAX_ROLLS = 10
MAX_D20 = 10
ID_MAX = 100
NAME_MAX = 100
SUMMARY_MAX = 300
FLAVOR_MAX = 300
LABEL_MAX = 100
FORMULA_MAX = 100
VALUE_MAX = 200
DATA_MAX_BYTES = 4096
NUMBER_MAX = 1_000_000_000
WANT_TTL_SECONDS = 300
#: Bookmarks are rate limited in the module; the server holds the line too.
MAX_BOOKMARKS_PER_BATCH = 10
MAX_BOOKMARKS_PER_SESSION = 60
#: Each person's own allowance, so one player cannot use the pool up. A GM (as
#: the holder's module marks it, ``by_gm``) is exempt but counts toward the 60.
MAX_BOOKMARKS_PER_PERSON = 15
#: An event time this far past the moment it arrived is clock noise, not the future.
SKEW_GRACE = timedelta(seconds=5)

#: The module's core reading of an event.
HINTS = ("chat", "roll", "combat_start", "combat_end", "round", "turn", "bookmark")
#: Kinds an adapter may answer with: what a chat message can be.
CHAT_KINDS = frozenset(
    {"roll", "attack", "damage", "save", "skill", "spell", "initiative", "chat"}
)

#: What players and the summariser read in place of a name they can't see (D366):
#: capitalised where it starts the line (the speaker), lower case inside it.
PUBLIC_SPEAKER = "A creature"
PUBLIC_TARGET = "a creature"
# Names of creatures the players can't see that the module found in a line of
# typed text or a roll's flavor, each a name the players can't otherwise see.
MAX_HIDDEN_WORDS = 20
HIDDEN_WORD_MIN = 2

#: The shape of a path the module may read. The module checks it again.
PATH_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.]{0,99}$")
_TAGS = re.compile(r"<[^>]*>")


def play_key(campaign_id: uuid.UUID | str) -> str:
    """Redis DB 0: a session of this campaign started or stopped being played."""
    return f"qb:foundry:play:{campaign_id}"


# ── The request ──────────────────────────────────────────────────────────────


def fields_for(adapter: Any) -> list[PlayField]:
    return list(adapter.play_fields()) if hasattr(adapter, "play_fields") else []


def request_frame(adapter: Any, on: bool) -> dict:
    """The ``request`` frame for the holder: ``events`` (with the adapter's chat
    paths; none for a system with no adapter) or ``events_off``. A path that
    fails the shape check, or too many, is left out."""
    if not on:
        return {"type": "request", "name": "events_off"}
    fields = [f for f in fields_for(adapter) if PATH_RE.match(f.path)][:MAX_FIELDS]
    return {
        "type": "request",
        "name": "events",
        "chat": [{"key": f.key, "path": f.path} for f in fields],
    }


async def playing_session(db: AsyncSession, campaign_id: uuid.UUID) -> Session | None:
    """The campaign's session being played now (the latest started, if two)."""
    return (
        (
            await db.execute(
                select(Session)
                .where(
                    Session.campaign_id == campaign_id,
                    Session.status == SessionStatus.in_progress,
                )
                .order_by(Session.started_at.desc().nulls_last(), Session.id)
                .limit(1)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .first()
    )


async def nudge(db: AsyncSession, campaign_id: uuid.UUID) -> None:
    """A session of this campaign started or stopped being played: leave a note
    for whichever worker holds the socket, and wake it. Best effort, and a
    campaign with no paired world touches nothing. Never raises."""
    try:
        paired = (
            await db.execute(
                select(FoundryWorld.id).where(FoundryWorld.campaign_id == campaign_id)
            )
        ).first()
        if paired is None:
            return
        from app.services import foundry_link  # late: it imports this module

        redis = foundry_link.redis_client()
        await redis.set(play_key(campaign_id), "1", ex=WANT_TTL_SECONDS)
        await foundry_push.publish_nudge(redis, campaign_id)
        # Foundry's clock at this moment (D388), and "Previously on..." when a
        # session has just started with the world open (D390).
        from app.services import foundry_clock, foundry_handouts

        await foundry_clock.on_play_changed(db, campaign_id)
        await foundry_handouts.maybe_queue_recap(db, redis, campaign_id)
    except Exception:  # noqa: BLE001 - the session's own change must not fail
        logger.warning("Foundry play nudge could not be left")


async def take_nudge(redis, campaign_id: uuid.UUID) -> bool:
    """The holder's drain: did a session start or stop? Clears the note."""
    try:
        return await redis.getdel(play_key(campaign_id)) is not None
    except RedisError:
        logger.warning("Foundry play note could not be read")
        return False


# ── Validating what the module sent ──────────────────────────────────────────


def plain(value: Any, limit: int) -> str:
    """*value* as plain text: tags gone, entities decoded, whitespace collapsed,
    NULs gone, cut to *limit*. Not a string is empty."""
    if not isinstance(value, str):
        return ""
    text = clean_text(html.unescape(_TAGS.sub(" ", value)))
    # A decoded entity can bring back a "<"; once more drops what it formed.
    text = _TAGS.sub(" ", text)
    return " ".join(text.split())[:limit]


#: A time in ms since epoch, and a clock offset in ms, are far bigger than a roll.
TIME_MAX = 10**14


def _number(value: Any, high: float = NUMBER_MAX) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if abs(value) > high:
        return None
    return value


def _whole(value: Any, high: int = 9999) -> int | None:
    n = _number(value)
    if n is None or int(n) != n or not 0 <= n <= high:
        return None
    return int(n)


def _value(value: Any) -> tuple[bool, Any]:
    """(keep, value): a string (plain, cut), a finite number, a boolean or null."""
    if value is None or isinstance(value, bool):
        return True, value
    if isinstance(value, str):
        return True, plain(value, VALUE_MAX)
    n = _number(value)
    return (n is not None, n)


def _roll(item: Any) -> dict | None:
    if not isinstance(item, dict):
        return None
    total = _number(item.get("total"))
    if total is None:
        return None
    d20: list = []
    raw = item.get("d20")
    if isinstance(raw, list):
        d20 = [n for n in (_number(x) for x in raw[:MAX_D20]) if n is not None]
    return {
        "formula": plain(item.get("formula"), FORMULA_MAX),
        "total": total,
        "d20": d20,
    }


ACTOR_ID_RE = re.compile(r"^[A-Za-z0-9]{1,64}$")


def _actor_id(value: Any) -> str | None:
    """The speaking actor's Foundry id (a plain id, never a UUID), else None.
    It is how a typed line is tied to a member's character for erasure."""
    return value if isinstance(value, str) and ACTOR_ID_RE.match(value) else None


MAX_WHISPER_IDS = 20


def _whisper_ids(value: Any) -> list[str]:
    """A whisper's recipients: plain Foundry user ids, each once, at most 20."""
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for v in value[: MAX_WHISPER_IDS * 2]:
        if isinstance(v, str) and ACTOR_ID_RE.match(v) and v not in out:
            out.append(v)
    return out[:MAX_WHISPER_IDS]


def _hidden_names(value: Any, field_keys: set[str]) -> list[str]:
    """The names the module says the players can't see: ``actor`` or one of the
    adapter's field keys, each once. Anything else is ignored."""
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for name in value[: MAX_FIELDS + 1]:
        if isinstance(name, str) and (name == "actor" or name in field_keys):
            if name not in out:
                out.append(name)
    return out


def _hidden_words(value: Any) -> list[str]:
    """The creature names the module says appear in the line's text or flavor
    and that the players can't see, each once (ignoring case), at most 20."""
    if not isinstance(value, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for v in value[: MAX_HIDDEN_WORDS * 2]:
        name = plain(v, NAME_MAX).strip() if isinstance(v, str) else ""
        if len(name) < HIDDEN_WORD_MIN or name.casefold() in seen:
            continue
        seen.add(name.casefold())
        out.append(name)
    return out[:MAX_HIDDEN_WORDS]


def scrub_names(text: str, names: list[str]) -> str:
    """*text* with each of *names* (whole words, any case) replaced by "a
    creature" (D366). An article before the name goes with it, a possessive
    stays ("the Hooded Man's blade" reads "a creature's blade"), and the first
    word of a sentence is capitalised. Longer names first, so a name inside
    another is never left half replaced."""
    if not text or not names:
        return text
    alts = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    pattern = re.compile(
        rf"(?:\b(?:the|a|an)\s+)?(?<!\w)(?:{alts})(?!\w)", re.IGNORECASE
    )

    def swap(m: re.Match) -> str:
        before = text[: m.start()].rstrip()
        starts = not before or before[-1] in '.!?\n"“(:'
        return PUBLIC_SPEAKER if starts else PUBLIC_TARGET

    return pattern.sub(swap, text)


def validate_event(item: Any, field_keys: set[str]) -> dict | None:
    """One event, cleaned, or None if it is unusable (the rest of the batch is
    kept)."""
    if not isinstance(item, dict):
        return None
    raw_id = item.get("id")
    hint = item.get("kind_hint")
    if not isinstance(raw_id, str) or hint not in HINTS:
        return None
    event_id = clean_text(raw_id).strip()
    if not 0 < len(event_id) <= ID_MAX:
        return None
    values: dict[str, Any] = {}
    raw_values = item.get("values")
    if isinstance(raw_values, dict):
        for key in field_keys:
            if key in raw_values:
                keep, v = _value(raw_values[key])
                if keep:
                    values[key] = v
    rolls: list[dict] = []
    raw_rolls = item.get("rolls")
    if isinstance(raw_rolls, list):
        rolls = [r for r in (_roll(x) for x in raw_rolls[:MAX_ROLLS]) if r]
    at = _number(item.get("at"), TIME_MAX)
    return {
        "id": event_id,
        "kind_hint": hint,
        "at": at,
        # Anything but "public" is GM-only: the safe way to be wrong.
        "audience": "public" if item.get("audience") == "public" else "gm",
        "actor": plain(item.get("actor"), NAME_MAX) or None,
        "actor_id": _actor_id(item.get("actor_id")),
        # The Foundry user who wrote it and, for a whisper, who it went to (D368).
        "author_id": _actor_id(item.get("author_id")),
        "whisper_ids": _whisper_ids(item.get("whisper_ids")),
        "user": plain(item.get("user"), NAME_MAX) or None,
        "flavor": plain(item.get("flavor"), FLAVOR_MAX),
        "text": plain(item.get("text"), FLAVOR_MAX),
        "rolls": rolls,
        "values": values,
        # Set by the holder's module from the Foundry user; missing is False.
        "by_gm": item.get("by_gm") is True,
        # Which names the players can't see (D366): "actor" or a field key.
        "hidden_names": _hidden_names(item.get("hidden_names"), field_keys),
        # Hidden creatures' names inside the typed text or flavor.
        "hidden_words": _hidden_words(item.get("hidden_words")),
        "round": _whole(item.get("round")),
        "turn": _whole(item.get("turn")),
    }


def validate_batch(
    data: Any, field_keys: set[str]
) -> tuple[list[dict], float | None] | None:
    """(events, offset_ms) from a ``play`` event's data; None when the batch as
    a whole is malformed or too big (nothing is stored then)."""
    if not isinstance(data, dict):
        return None
    raw = data.get("events")
    if not isinstance(raw, list) or len(raw) > MAX_EVENTS:
        return None
    offset = _number(data.get("offset_ms"), TIME_MAX)
    events: list[dict] = []
    bookmarks = 0
    for item in raw:
        e = validate_event(item, field_keys)
        if e is None:
            continue
        if e["kind_hint"] == "bookmark":
            bookmarks += 1
            if bookmarks > MAX_BOOKMARKS_PER_BATCH:
                continue
        events.append(e)
    return events, offset


# ── Reading an event ─────────────────────────────────────────────────────────


def _core(raw: dict) -> PlayEvent | None:
    """The kinds the module itself recognises: combat and bookmarks."""
    hint = raw["kind_hint"]
    rnd, turn = raw["round"], raw["turn"]
    data: dict[str, Any] = {}
    if rnd is not None:
        data["round"] = rnd
    if hint == "combat_start":
        return PlayEvent("combat_start", "Combat began", data)
    if hint == "combat_end":
        return PlayEvent("combat_end", "Combat ended", data)
    if hint == "round":
        return PlayEvent(
            "round", f"Round {rnd} began" if rnd else "A new round began", data
        )
    if hint == "turn":
        if turn is not None:
            data["turn"] = turn
        who = raw["actor"]
        line = f"{who}'s turn" if who else "A new turn"
        return PlayEvent("turn", line + (f" (round {rnd})" if rnd else ""), data)
    if hint == "bookmark":
        label = (raw["text"] or raw["flavor"])[:LABEL_MAX]
        if label:
            data["text"] = label
        return PlayEvent(
            "bookmark", f"Bookmark: {label}" if label else "Bookmark", data
        )
    return None


def read_event(adapter: Any, raw: dict) -> PlayEvent | None:
    """The adapter's reading of a chat or roll event, else the generic one. A
    reading that fails, or answers with something that is not a chat kind, is
    the generic reading's."""
    if raw["kind_hint"] not in ("chat", "roll"):
        return _core(raw)
    found: PlayEvent | None = None
    if hasattr(adapter, "play_event"):
        try:
            found = adapter.play_event(raw)
        except Exception:  # noqa: BLE001 - an adapter bug costs one event's detail
            found = None
        if not (isinstance(found, PlayEvent) and found.kind in CHAT_KINDS):
            found = None
    if found is None:
        found = generic_play_event(raw)
    # A message the game system wrote is not something a person said (#1415).
    if found is not None and found.kind == "chat" and _is_system(adapter, raw):
        return None
    return found


def _is_system(adapter: Any, raw: dict) -> bool:
    if not hasattr(adapter, "is_system_message"):
        return False
    try:
        return adapter.is_system_message(raw) is True
    except Exception:  # noqa: BLE001 - an adapter bug must not hide a line
        return False


def public_raw(raw: dict) -> dict:
    """*raw* with each name the players can't see replaced (D366), for reading
    the public form. The speaker leads the line, so it takes the capitalised
    form."""
    hidden = raw["hidden_names"]
    out = dict(raw)
    values = dict(raw["values"])
    for key in hidden:
        if key == "actor":
            if raw["actor"]:
                out["actor"] = PUBLIC_SPEAKER
        elif key in values:
            values[key] = PUBLIC_TARGET
    out["values"] = values
    words = raw.get("hidden_words") or []
    if words:
        out["text"] = scrub_names(raw["text"], words)
        out["flavor"] = scrub_names(raw["flavor"], words)
    return out


def needs_public_form(raw: dict) -> bool:
    """Whether the players read *raw* in a form of its own: it names a
    creature they can't see, as a speaker, a target, or in its words."""
    if raw["hidden_names"]:
        return True
    words = raw.get("hidden_words") or []
    return bool(words) and (
        scrub_names(raw["text"], words) != raw["text"]
        or scrub_names(raw["flavor"], words) != raw["flavor"]
    )


def _data_json(data: Any) -> dict | None:
    if not isinstance(data, dict):
        return None
    try:
        text = json.dumps(data, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        return None
    if len(text.encode("utf-8")) > DATA_MAX_BYTES:
        return None
    # json escapes a NUL as \\u0000, which JSONB refuses: refuse it here instead.
    return None if "\\u0000" in text else data


def public_view(row: FoundryEvent) -> tuple[str, str | None, dict]:
    """``(summary, actor_name, data)`` as a player reads *row* (D366): the
    public form when the event names a creature they can't see, else the row as
    it is. A GM reads the row itself."""
    data = row.data if isinstance(row.data, dict) else {}
    if row.public_summary is None:
        return row.summary, row.actor_name, data
    pub = row.public_data if isinstance(row.public_data, dict) else {}
    return row.public_summary, row.public_actor_name, pub


# ── The clock ────────────────────────────────────────────────────────────────


def event_time(
    at_ms: float | int | None,
    offset_ms: float | int | None,
    received_at: datetime,
    span_start: datetime | None,
) -> datetime:
    """When it happened. The module's own ``at`` plus the clock offset it last
    measured, when that falls within the session's span (from its start to the
    moment the event arrived); otherwise the moment it arrived."""
    if at_ms is None or offset_ms is None:
        return received_at
    try:
        stamped = datetime.fromtimestamp((at_ms + offset_ms) / 1000.0, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return received_at
    if stamped > received_at + SKEW_GRACE:
        return received_at
    if span_start is not None and stamped < span_start:
        return received_at
    return min(stamped, received_at)


def span_start(session: Session) -> datetime | None:
    """The earliest moment of the session's span: its start, or its recording's
    t0 when that was earlier."""
    points = [p for p in (session.started_at, session.recording_t0) if p is not None]
    if not points:
        return None
    return min(p if p.tzinfo else p.replace(tzinfo=timezone.utc) for p in points)


def timeline_offset(event_at: datetime, session: Session) -> float | None:
    """Seconds into the recording: from ``recording_t0``, else from
    ``started_at``, else None."""
    base = session.recording_t0 or session.started_at
    if base is None:
        return None
    if base.tzinfo is None:
        base = base.replace(tzinfo=timezone.utc)
    return (event_at - base).total_seconds()


# ── Storing it ───────────────────────────────────────────────────────────────


@dataclass
class PlayResult:
    received: int
    stored: int


async def store_events(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    world_id: uuid.UUID,
    adapter: Any,
    data: Any,
    received_at: datetime,
) -> PlayResult | None:
    """Validate and insert a ``play`` event's batch. Does not commit. None when
    the batch as a whole is refused; a batch with no session in progress is a
    result with nothing stored."""
    fields = fields_for(adapter)
    batch = validate_batch(data, {f.key for f in fields})
    if batch is None:
        return None
    events, offset = batch
    session = await playing_session(db, campaign_id)
    if session is None or not events:
        return PlayResult(len(events), 0)
    start = span_start(session)
    from app.services import foundry_members

    identities = await foundry_members.ingest_identities(db, campaign_id)
    rows: dict[str, dict] = {}
    per_person: dict[str, int] = {
        (name or ""): n
        for name, n in (
            await db.execute(
                select(FoundryEvent.user_name, func.count())
                .where(
                    FoundryEvent.session_id == session.id,
                    FoundryEvent.kind == "bookmark",
                )
                .group_by(FoundryEvent.user_name)
            )
        ).all()
    }
    room = max(0, MAX_BOOKMARKS_PER_SESSION - sum(per_person.values()))
    for raw in events:
        if raw["kind_hint"] == "bookmark":
            who = raw["user"] or ""
            if room <= 0:
                continue
            if not raw["by_gm"] and per_person.get(who, 0) >= MAX_BOOKMARKS_PER_PERSON:
                continue
            room -= 1
            per_person[who] = per_person.get(who, 0) + 1
        read = read_event(adapter, raw)
        if read is None or read.kind not in PLAY_KINDS:
            continue
        summary = plain(read.summary, SUMMARY_MAX)
        facts = _data_json(read.data)
        if not summary or facts is None:
            continue
        audience = raw["audience"]
        # Who a whisper went to, for the members among them (D368). Only a `gm`
        # event with recipients is a whisper: a blind roll has none.
        whisper = list(raw["whisper_ids"]) if audience == "gm" else []
        public: dict[str, Any] = {}
        if needs_public_form(raw) and (audience == "public" or whisper):
            # The event stays public; its public form names no hidden creature.
            # Should that form not be readable, the event is the GMs' only (and
            # a whisper's recipients are dropped: the GMs' alone).
            pub = read_event(adapter, public_raw(raw))
            pub_summary = plain(pub.summary, SUMMARY_MAX) if pub else ""
            pub_data = _data_json(pub.data) if pub else None
            if pub and pub.kind == read.kind and pub_summary and pub_data is not None:
                public = {
                    "public_summary": pub_summary,
                    "public_actor_name": (
                        PUBLIC_SPEAKER
                        if "actor" in raw["hidden_names"] and raw["actor"]
                        else raw["actor"]
                    ),
                    "public_data": pub_data,
                }
            elif audience == "public":
                audience = "gm"
            else:
                whisper = []
        # Who they were as the event arrives (D368): the links valid now, never
        # re-read later. A Foundry GM's user never opens a whisper.
        author_member = None
        party: list[str] | None = None
        if read.kind in CHAT_KINDS:
            mine = identities.get(raw["author_id"] or "")
            author_member = mine[0] if mine else None
            if whisper:
                members = {
                    str(identities[u][0])
                    for u in {raw["author_id"], *whisper}
                    if u in identities and identities[u][1]
                }
                party = sorted(members) or None
        rows.setdefault(
            raw["id"],
            {
                "id": uuid.uuid4(),
                "campaign_id": campaign_id,
                "session_id": session.id,
                "world_id": world_id,
                "source_id": raw["id"],
                "at": event_time(raw["at"], offset, received_at, start),
                "kind": read.kind,
                "audience": audience,
                "actor_name": raw["actor"],
                "actor_document_id": raw["actor_id"] if read.kind == "chat" else None,
                "author_user_id": (
                    raw["author_id"] if read.kind in CHAT_KINDS else None
                ),
                "author_member_id": author_member,
                "party_member_ids": party,
                "user_name": raw["user"],
                "summary": summary,
                "data": facts,
                "public_summary": public.get("public_summary"),
                "public_actor_name": public.get("public_actor_name"),
                "public_data": public.get("public_data"),
            },
        )
    if not rows:
        return PlayResult(len(events), 0)
    stmt = (
        pg_insert(FoundryEvent)
        .values(list(rows.values()))
        .on_conflict_do_nothing(constraint="uq_foundry_events_session_source")
        .returning(FoundryEvent.id)
    )
    stored = len((await db.execute(stmt)).all())
    return PlayResult(len(events), stored)
