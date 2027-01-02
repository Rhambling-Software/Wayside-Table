"""The Foundry push: the command queue, document links and the sources (#9, #146, #7).

Contract: ``docs/design/foundry-push.md``. Read it before changing a state, a
Redis key or a frame here. The socket side (delivering to the holder) lives in
:class:`app.services.foundry_link.FoundrySession`; everything it asks of the
database is a function in this module.

Rules this module keeps:

* **The queue is Postgres.** Two uvicorn workers share it. A command moves
  ``queued -> sent`` in one ``UPDATE ... RETURNING`` over rows picked
  ``FOR UPDATE SKIP LOCKED``, so two sessions can never both claim it.
* **Everything is campaign-scoped.** Every query here names ``campaign_id``,
  and every source is checked against the campaign before anything is built.
* **Nothing about a command is logged** beyond its id and kind: not the
  payload, the label or the error.
* **Redis is DB 0**, through :mod:`app.redis_pool`; DB 1 and 2 are Celery's.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from redis.exceptions import RedisError
from sqlalchemy import and_, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app import redis_pool
from app.foundry.text import clean_text
from app.foundry.adapters import GENERIC, NpcSource, adapter_for, foundry_system_id
from app.foundry.adapters.pf2e import safe_img
from app.models.audience import AUDIENCE_GM, AUDIENCE_TABLE
from app.models.campaign import Campaign
from app.models.foundry import FoundryCommand, FoundryLink, FoundryWorld
from app.models.game_system import GameSystem
from app.models.generation_result import GenerationResult
from app.models.lore_entry import LoreEntry
from app.models.reference_entry import ReferenceEntry
from app.models.session import Session, SessionStatus
from app.models.user import User
from app.reference import search_service
from app.services import (
    foundry_images,
    foundry_journal,
    sheet_projection,
    wiki_audience,
    wiki_links,
)
from app.services.audience_service import Viewer

logger = logging.getLogger(__name__)

# ── Constants from the contract ──────────────────────────────────────────────

#: How long a command waits for a closed world before it fails (FV4: the one
#: place the owner's answer changes).
COMMAND_LIFETIME = timedelta(days=14)
#: A sent command with no result in this long goes back to the queue.
SENT_TIMEOUT_SECONDS = 60.0
MAX_ATTEMPTS = 5
MAX_IN_FLIGHT = 10
PAYLOAD_MAX_BYTES = 256 * 1024
LABEL_MAX = 200
ERROR_MAX = 500

NUDGE_CHANNEL = "qb:foundry:nudge"

SOURCE_TYPES = ("generation_result", "lore_entry", "reference_entry")
#: A wiki page of one of these types is sent as an actor (D343); every other
#: type is sent as a journal (D362).
ACTOR_PAGE_TYPES = ("npc", "creature")
DOC_ACTOR = "Actor"
DOC_JOURNAL = "JournalEntry"
#: What a page, a creature or a generated NPC is sent as.
SEND_KINDS = ("create_actor", "update_actor", "create_journal", "update_journal")
#: Failures that are only Wayside Table giving up waiting (#1443, #1776).
GAVE_UP = ("no_answer", "expired")
JOURNAL_KINDS = ("create_journal", "update_journal", "show_journal")
RESULT_ERROR_CODES = ("invalid", "not_allowed", "foundry_error")
ACTIVE = ("queued", "sent")

MSG_NO_WORLD = "Pair a Foundry world in Settings first."
MSG_CANT = "Foundry can't take this as an actor."
MSG_TOO_BIG = "This is too large to send to Foundry."
MSG_NOT_FOUND = "Wayside Table can't find that in this campaign."
MSG_ONLY_QUEUED = "You can cancel only something that's still waiting."
MSG_PAGE_GONE = "The page is gone, so it wasn't sent."
MSG_NEWER = "The page changed, so the newer one was sent."
MSG_NO_ID = "Foundry didn't say which actor it made."
MSG_NO_ANSWER = "Foundry didn't answer. Open the world and send it again."
MSG_STILL_ADDING = "Foundry is still adding this. Try again in a moment."
MSG_EXPIRED = "Foundry didn't take it in time."

# Where an actor goes (D384, #152): Foundry's actors list, or also onto the GM's
# open map while a session is being played.
TARGETS = ("directory", "active_scene")
SCENE_ID_MAX = 64
SCENE_NAME_MAX = 200


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class PushError(Exception):
    """An answer the route gives as ``{"detail": message}``."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


# ── The campaign's system and the world ──────────────────────────────────────


@dataclass
class Readiness:
    campaign: Campaign
    world: FoundryWorld | None
    system_key: str | None
    system_name: str | None
    adapter: Any

    @property
    def mismatch(self) -> dict | None:
        if self.world is None or self.adapter is None:
            return None
        # The generic fallback takes any world's NPC type (D357).
        if getattr(self.adapter, "system_key", None) == "generic":
            return None
        if self.world.system_id == foundry_system_id(self.system_key):
            return None
        return {"campaign": self.system_key, "world": self.world.system_id}


async def world_of(db: AsyncSession, campaign_id: uuid.UUID) -> FoundryWorld | None:
    """The Foundry world a campaign is paired with, if any."""
    return await db.scalar(
        select(FoundryWorld).where(FoundryWorld.campaign_id == campaign_id)
    )


async def readiness(db: AsyncSession, campaign_id: uuid.UUID) -> Readiness:
    campaign = await db.get(Campaign, campaign_id)
    world = (
        await db.execute(
            select(FoundryWorld).where(FoundryWorld.campaign_id == campaign_id)
        )
    ).scalar_one_or_none()
    key = name = None
    if campaign is not None and campaign.game_system_id is not None:
        system = await db.get(GameSystem, campaign.game_system_id)
        if system is not None:
            key, name = system.key, system.name
    adapter = adapter_for(key)
    # An adapter that says so (dnd5e) keeps the generic behaviour in a world
    # that runs another system, rather than refusing with a mismatch. pf2e
    # does not say so and still reports one.
    if (
        world is not None
        and getattr(adapter, "generic_fallback", False)
        and world.system_id != foundry_system_id(key)
    ):
        adapter = GENERIC
    return Readiness(campaign, world, key, name, adapter)


def _mismatch_message(ready: Readiness) -> str:
    return (
        f"This campaign plays {ready.system_name or ready.system_key}, "
        f"but its Foundry world runs {ready.world.system_id}."
    )


# ── Sources ──────────────────────────────────────────────────────────────────


def _s(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


_VALUE_KEYS = (
    "armor_class",
    "hit_points",
    "creature_level",
    "perception",
    "speed",
    "size",
    "challenge_rating",
    "creature_type",
    "strength",
    "dexterity",
    "constitution",
    "intelligence",
    "wisdom",
    "charisma",
)


def values_from_stats(stats: Any, system_key: str, viewer: Viewer) -> dict[str, Any]:
    """The schema-v1 values of a page's or a creature's stats, in either shape.

    A sheet projection is read as the GM reads it, through ``for_viewer``, and
    its ``legacy`` block is the old keys. A stat block marked player-private is
    not pushed at all.
    """
    if not isinstance(stats, dict):
        return {}
    if sheet_projection.is_projection(stats):
        seen = sheet_projection.for_viewer(stats, viewer)
        envelope = (seen or {}).get("legacy")
    else:
        envelope = stats
    if not isinstance(envelope, dict):
        return {}
    if envelope.get("system") not in (None, system_key):
        return {}
    if envelope.get("visibility") == "player_private":
        return {}
    values = envelope.get("values")
    if not isinstance(values, dict):
        return {}
    return {k: values[k] for k in _VALUE_KEYS if values.get(k) is not None}


def _sidebar_rows(rows: Any) -> list[dict[str, Any]]:
    """Facts for the notes, as ``public`` or ``gm``, by an allowlist: public
    only when the audience is the whole table, GM only when it is the GMs.
    Anything else (a party, a player's own, chosen people, or an audience this
    does not know) is left out, as with the page's text."""
    out: list[dict[str, Any]] = []
    for item in rows if isinstance(rows, list) else []:
        if not isinstance(item, dict):
            continue
        audience = item.get("audience")
        kind = audience.get("kind") if isinstance(audience, dict) else None
        visibility = item.get("visibility")
        if kind is not None:
            if kind == AUDIENCE_TABLE:
                gm = False
            elif kind == AUDIENCE_GM:
                gm = True
            else:
                continue
        elif visibility in (None, "public"):
            gm = False
        elif visibility == "gm":
            gm = True
        else:
            continue
        out.append(
            {
                "label": _s(item.get("label")),
                "value": item.get("value"),
                "visibility": "gm" if gm else "public",
            }
        )
    return out


async def _generation_source(
    db: AsyncSession, ready: Readiness, source_id: uuid.UUID, index: int
) -> NpcSource:
    row = (
        await db.execute(
            select(GenerationResult).where(
                GenerationResult.id == source_id,
                GenerationResult.campaign_id == ready.campaign.id,
                GenerationResult.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise PushError(404, MSG_NOT_FOUND)
    if row.tool_id != "instant_npc" or row.status != "ready":
        raise PushError(422, MSG_CANT)
    npcs = (row.output or {}).get("npcs") if isinstance(row.output, dict) else None
    if not isinstance(npcs, list) or not 0 <= index < len(npcs):
        raise PushError(404, MSG_NOT_FOUND)
    npc = npcs[index]
    if not isinstance(npc, dict):
        raise PushError(422, MSG_CANT)
    return NpcSource(
        name=_s(npc.get("name")),
        pronouns=_s(npc.get("pronouns")),
        occupation=_s(npc.get("occupation")),
        want=_s(npc.get("want")),
        secret=_s(npc.get("secret")),
        look=_s(npc.get("look")),
        voice_cue=_s(npc.get("voice_cue")),
    )


async def _lore_entry(
    db: AsyncSession, ready: Readiness, source_id: uuid.UUID
) -> LoreEntry:
    entry = (
        await db.execute(
            select(LoreEntry).where(
                LoreEntry.id == source_id,
                LoreEntry.campaign_id == ready.campaign.id,
                LoreEntry.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if entry is None:
        raise PushError(404, MSG_NOT_FOUND)
    return entry


def is_actor_page(entry: LoreEntry) -> bool:
    """Whether a wiki page goes to Foundry as an actor (else a journal)."""
    return getattr(entry.entry_type, "value", entry.entry_type) in ACTOR_PAGE_TYPES


def _page_picture(
    entry: LoreEntry, world: FoundryWorld | None
) -> tuple[str | None, bool]:
    """The page's picture for Foundry and whether the link is ours: a signed
    link for a stored picture; a GM-typed address as it is (the adapter keeps
    only an ``https:`` one); nothing else."""
    signed = foundry_images.signed_url(
        entry.campaign_id,
        entry.id,
        entry.image_url,
        world.picture_tag if world else None,
    )
    if signed is not None:
        return signed, True
    return entry.image_url, False


#: Who "everyone at the table" is for a link: a member in no party and no
#: chosen list, so only a page the whole table reads is theirs (D365).
_TABLE_READER = Viewer(user_id=uuid.UUID(int=0), is_member=True)
_GM_READER = Viewer(user_id=uuid.UUID(int=0), is_member=True, is_gm=True)

LinkMap = dict[str, tuple[str, str]]


async def link_maps(
    db: AsyncSession,
    ready: Readiness,
    public_texts: list[str],
    gm_texts: list[str],
) -> tuple[LinkMap, LinkMap]:
    """The wiki links in the texts that become Foundry links (D365), for the
    two readers a push has: ``(table, gm)``.

    A link becomes one only when the same world already holds the page it
    means (a ``foundry_links`` row for that world, a wiki page as source) and
    the *reader* may see that page: names, aliases and qualified names are
    resolved by :mod:`wiki_links`, and visibility is :mod:`wiki_audience`'s.
    The table's text never links a page narrower than the table, so a GM-only
    page's name is plain words there; GM-only text may link any page. Anything
    else is left out, and the converter writes the words."""
    campaign_id = ready.campaign.id
    result: list[LinkMap] = []
    names = None
    for texts, reader in ((public_texts, _TABLE_READER), (gm_texts, _GM_READER)):
        if not any(t and "[[" in t for t in texts):
            result.append({})
            continue
        if names is None:
            names = await wiki_links.load_names(db, campaign_id)
        rows = await wiki_links.visible_links(
            db, campaign_id, reader, *texts, names=names
        )
        sent = await _sent_documents(db, ready, {r["id"] for r in rows})
        result.append(
            {
                wiki_links.key(r["target"]): sent[r["id"]]
                for r in rows
                if r["id"] in sent
            }
        )
    return result[0], result[1]


async def _sent_documents(
    db: AsyncSession, ready: Readiness, entry_ids: set[uuid.UUID]
) -> dict[uuid.UUID, tuple[str, str]]:
    """``{page id: (document_type, document_id)}`` for the pages this world
    already holds."""
    if not entry_ids or ready.world is None:
        return {}
    rows = (
        await db.execute(
            select(
                FoundryLink.source_id,
                FoundryLink.document_type,
                FoundryLink.document_id,
            )
            .where(
                FoundryLink.world_id == ready.world.id,
                FoundryLink.source_type == "lore_entry",
                FoundryLink.source_id.in_(entry_ids),
            )
            .order_by(FoundryLink.document_type)
        )
    ).all()
    out: dict[uuid.UUID, tuple[str, str]] = {}
    for row in rows:
        out.setdefault(row.source_id, (row.document_type, row.document_id))
    return out


def _lore_source(
    entry: LoreEntry,
    ready: Readiness,
    viewer: Viewer,
    links: tuple[LinkMap, LinkMap] | None = None,
) -> NpcSource:
    # The push is the GM's and lands in a GM-only actor: the true title, not an
    # unidentified item's player title.
    name = entry.title
    # A page's text carries audience blocks (:::gm, :::for, :::party). Only what
    # the whole table reads goes to the actor's public notes; the
    # page's :::gm blocks go to its private (GM) notes. A page narrower
    # than the table has no public text at all, summary included.
    for_table = wiki_audience.page_audience(entry).kind == wiki_audience.AUDIENCE_TABLE
    public_text = wiki_audience.table_text(entry)
    # Only the :::gm blocks, never :::for or :::party: those are players'
    # text, and player-private values are never pushed.
    gm_extra = wiki_audience.gm_text(entry)
    summary = _s(entry.summary)
    gm_parts = [
        p for p in (_s(entry.gm_notes), "" if for_table else summary, gm_extra) if p
    ]
    img, own_img = _page_picture(entry, ready.world)
    return NpcSource(
        name=_s(name),
        pronouns=_s(entry.pronouns),
        summary_md=summary if for_table else "",
        body_md=_s(public_text),
        gm_notes_md="\n\n".join(gm_parts),
        values=values_from_stats(entry.stats, ready.system_key, viewer),
        sidebar=_sidebar_rows(entry.sidebar_fields),
        img=img,
        own_img=own_img,
        public_links=links[0] if links else {},
        gm_links=links[1] if links else {},
    )


async def _entry_links(
    db: AsyncSession, ready: Readiness, entry: LoreEntry
) -> tuple[LinkMap, LinkMap]:
    """:func:`link_maps` for one wiki page: the text the table reads and the
    text only GMs read, as the two builders split it."""
    for_table = wiki_audience.page_audience(entry).kind == wiki_audience.AUDIENCE_TABLE
    rows = _sidebar_rows(entry.sidebar_fields)
    summary = _s(entry.summary)
    public = [
        summary if for_table else "",
        _s(wiki_audience.table_text(entry)),
        *(str(r["value"]) for r in rows if r["visibility"] == "public" and r["value"]),
    ]
    gm = [
        _s(entry.gm_notes),
        "" if for_table else summary,
        wiki_audience.gm_text(entry),
        *(str(r["value"]) for r in rows if r["visibility"] == "gm" and r["value"]),
    ]
    return await link_maps(db, ready, public, gm)


def _journal_source(
    entry: LoreEntry,
    world: FoundryWorld | None,
    links: tuple[LinkMap, LinkMap] | None = None,
) -> foundry_journal.JournalSource:
    """A wiki page as the journal builder reads it (D362). Only the table's
    text and the GM's text are read: never ``:::for`` or ``:::party``, and
    nothing a single player owns."""
    for_table = wiki_audience.page_audience(entry).kind == wiki_audience.AUDIENCE_TABLE
    summary = _s(entry.summary)
    gm_parts = [
        p
        for p in (
            _s(entry.gm_notes),
            "" if for_table else summary,
            wiki_audience.gm_text(entry),
        )
        if p
    ]
    rows = _sidebar_rows(entry.sidebar_fields)
    image, _own = _page_picture(entry, world)
    return foundry_journal.JournalSource(
        title=_s(wiki_audience.table_title(entry)),
        table_md="\n\n".join(
            p
            for p in (summary if for_table else "", _s(wiki_audience.table_text(entry)))
            if p
        ),
        gm_md="\n\n".join(gm_parts),
        public_facts=[r for r in rows if r["visibility"] == "public"],
        gm_facts=[r for r in rows if r["visibility"] == "gm"],
        image=_journal_image(image, _own),
        observable=for_table,
        table_links=links[0] if links else {},
        gm_links=links[1] if links else {},
    )


def _journal_image(image: str | None, own: bool) -> str | None:
    return image if own else safe_img(image)


async def _reference_source(
    db: AsyncSession,
    ready: Readiness,
    user: User,
    source_id: uuid.UUID,
    viewer: Viewer,
) -> NpcSource:
    visible = await search_service.get_entry(
        db, source_id, user=user, campaign_id=ready.campaign.id
    )
    if visible is None:
        raise PushError(404, MSG_NOT_FOUND)
    system_id = await db.scalar(
        select(ReferenceEntry.system_id).where(ReferenceEntry.id == source_id)
    )
    # A creature of another game system is not this campaign's to send.
    if system_id != ready.campaign.game_system_id:
        raise PushError(404, MSG_NOT_FOUND)
    if visible["kind"] != "creature":
        raise PushError(422, MSG_CANT)
    extra = visible["extra"] if isinstance(visible["extra"], dict) else {}
    foundry_system = extra.get("system")
    compendium = None
    finder = getattr(ready.adapter, "compendium_ref", None)
    if finder is not None:
        compendium = finder(visible["source_ref"], extra)
    return NpcSource(
        name=_s(visible["name"]),
        summary_md=_s(visible["summary"]),
        body_md=_s(visible["body_md"]),
        values=values_from_stats(visible["stats"], ready.system_key, viewer),
        img=extra.get("img") if isinstance(extra.get("img"), str) else None,
        foundry_system=foundry_system if isinstance(foundry_system, dict) else None,
        compendium=compendium,
        lacks_attacks=True,
    )


async def load_source(
    db: AsyncSession,
    ready: Readiness,
    user: User,
    source_type: str,
    source_id: uuid.UUID,
    index: int,
) -> NpcSource:
    viewer = Viewer(user_id=user.id, is_member=True, is_gm=True)
    if source_type == "generation_result":
        return await _generation_source(db, ready, source_id, index)
    if source_type == "lore_entry":
        entry = await _lore_entry(db, ready, source_id)
        return _lore_source(entry, ready, viewer)
    if source_type == "reference_entry":
        return await _reference_source(db, ready, user, source_id, viewer)
    raise PushError(422, MSG_CANT)


# ── Pushing ──────────────────────────────────────────────────────────────────


def canonical_hash(document: dict) -> str:
    text = json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _placement(cmd: FoundryCommand) -> dict | None:
    """Where a "Send to the live scene" token went (D384): ``{placed, scene_id,
    scene_name}``, once the command is done. None for any other command."""
    if cmd.status != "done" or not isinstance(cmd.payload, dict):
        return None
    if cmd.payload.get("place_token") is not True:
        return None
    result = cmd.result if isinstance(cmd.result, dict) else {}
    if result.get("placed") is True:
        return {
            "placed": True,
            "scene_id": result.get("scene_id"),
            "scene_name": result.get("scene_name"),
        }
    return {"placed": False, "scene_id": None, "scene_name": None}


def command_out(cmd: FoundryCommand, *, brief: bool = False) -> dict:
    out = {
        "id": str(cmd.id),
        "kind": cmd.kind,
        "label": cmd.label,
        "status": cmd.status,
        "created_at": _iso(cmd.created_at),
    }
    if not brief:
        out.update(
            attempts=cmd.attempts,
            error_code=cmd.error_code,
            error=cmd.error,
            done_at=_iso(cmd.done_at),
        )
        placement = _placement(cmd)
        if placement is not None:
            out["placement"] = placement
    return out


@dataclass
class PushResult:
    command: FoundryCommand | None
    delivery: str  # now | waiting | unchanged
    created: bool  # a new command was queued (202), else 200
    warning: str | None = None


async def holder_connected(redis, campaign_id: uuid.UUID) -> bool:
    from app.services.foundry_link import holder_key

    try:
        return await redis.get(holder_key(campaign_id)) is not None
    except RedisError:
        return False


async def live_session(
    db: AsyncSession, redis, campaign_id: uuid.UUID
) -> Session | None:
    """The campaign's session in progress, when its world is paired and a GM's
    Foundry is connected right now (D384, #152); otherwise None. Both must hold
    for "Send to the live scene": the session says there is a table, the holder
    says there is a map to put a token on. The newest in-progress session
    wins."""
    world = (
        await db.execute(
            select(FoundryWorld.id).where(FoundryWorld.campaign_id == campaign_id)
        )
    ).scalar_one_or_none()
    if world is None or not await holder_connected(redis, campaign_id):
        return None
    return (
        await db.execute(
            select(Session)
            .where(
                Session.campaign_id == campaign_id,
                Session.status == SessionStatus.in_progress,
            )
            .order_by(Session.number.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def publish_nudge(redis, campaign_id: uuid.UUID) -> None:
    """Wake the campaign's holder on whichever worker has it. Best effort: the
    holder drains on its heartbeat anyway, so a lost nudge costs about 10 s."""
    try:
        await redis.publish(NUDGE_CHANNEL, str(campaign_id))
    except RedisError:
        logger.warning("Foundry nudge could not reach Redis")


async def end_holder(redis, campaign_id: uuid.UUID) -> None:
    """The owner is ending the link (unpair, remove a GM): drop the holder key
    outright (not compare-and-delete) and nudge, so every open session of the
    campaign re-checks its token now instead of within a heartbeat. Call after
    the change is committed."""
    from app.services.foundry_link import holder_key

    try:
        await redis.delete(holder_key(campaign_id))
    except RedisError:
        logger.warning("Foundry holder key could not be cleared")
    await publish_nudge(redis, campaign_id)


async def _active_command(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    source_type: str,
    source_id: uuid.UUID,
    index: int,
    *,
    lock: bool = False,
) -> FoundryCommand | None:
    """The source's one command still waiting or with Foundry. With *lock* it
    is held until the transaction ends, so a caller that finds it queued can
    change it knowing it hasn't just been sent."""
    query = (
        select(FoundryCommand)
        .where(
            FoundryCommand.campaign_id == campaign_id,
            FoundryCommand.source_type == source_type,
            FoundryCommand.source_id == source_id,
            FoundryCommand.source_index == index,
            FoundryCommand.status.in_(ACTIVE),
        )
        .order_by(FoundryCommand.created_at.desc())
        .limit(1)
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return (await db.execute(query)).scalar_one_or_none()


async def _link_for(
    db: AsyncSession,
    world_id: uuid.UUID,
    source_type: str,
    source_id: uuid.UUID,
    index: int,
    document_type: str = DOC_ACTOR,
) -> FoundryLink | None:
    return (
        await db.execute(
            select(FoundryLink).where(
                FoundryLink.world_id == world_id,
                FoundryLink.source_type == source_type,
                FoundryLink.source_id == source_id,
                FoundryLink.source_index == index,
                FoundryLink.document_type == document_type,
            )
        )
    ).scalar_one_or_none()


@dataclass
class Built:
    """What a send of one source carries, as the source reads now."""

    kind: str
    payload: dict[str, Any]
    label: str
    link: FoundryLink | None
    compendium: Any = None


def _check_takes_actors(ready: Readiness) -> None:
    if ready.adapter is None:
        raise PushError(422, MSG_CANT)
    if ready.mismatch:
        raise PushError(409, _mismatch_message(ready))


async def _build(
    db: AsyncSession,
    ready: Readiness,
    user: User | None,
    source_type: str,
    source_id: uuid.UUID,
    source_index: int,
    *,
    entry: LoreEntry | None,
    on_scene: bool,
    link_id: str | None = None,
) -> Built:
    """The command a source makes now. *entry* is the page of a ``lore_entry``;
    any other source needs the *user* who sends it. *link_id* is the link a
    waiting send already named, kept while the source has none in this world."""
    as_journal = entry is not None and not is_actor_page(entry)
    compendium = None
    if as_journal:
        document = foundry_journal.journal(
            _journal_source(entry, ready.world, await _entry_links(db, ready, entry))
        )
    else:
        _check_takes_actors(ready)
        if entry is not None:
            viewer = (
                Viewer(user_id=user.id, is_member=True, is_gm=True)
                if user is not None
                else _GM_READER
            )
            source = _lore_source(
                entry, ready, viewer, await _entry_links(db, ready, entry)
            )
        else:
            source = await load_source(
                db, ready, user, source_type, source_id, source_index
            )
        compendium = source.compendium
        document = ready.adapter.npc_actor(source)
        if document is None:
            raise PushError(422, MSG_CANT)

    doc_type = DOC_JOURNAL if as_journal else DOC_ACTOR
    link = await _link_for(
        db, ready.world.id, source_type, source_id, source_index, doc_type
    )
    document = dict(document)
    flags = dict(document.get("flags") or {})
    flags["quest-board"] = {
        "link": str(link.id) if link is not None else link_id or str(uuid.uuid4())
    }
    document["flags"] = flags

    payload: dict[str, Any] = {"document": document}
    if link is not None:
        kind = "update_journal" if as_journal else "update_actor"
        payload["document_id"] = link.document_id
    else:
        kind = "create_journal" if as_journal else "create_actor"
        if not as_journal:
            payload["compendium"] = compendium
    if on_scene:
        payload["place_token"] = True
    if as_journal:
        payload["document_type"] = DOC_JOURNAL
    size = len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    if size > PAYLOAD_MAX_BYTES:
        raise PushError(422, MSG_TOO_BIG)
    label = (document.get("name") or "Unnamed")[:LABEL_MAX]
    return Built(kind, payload, label, link, compendium)


async def _unanswered_link(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    source_type: str,
    source_id: uuid.UUID,
    index: int,
    *,
    as_journal: bool,
) -> str | None:
    """The link id the source's last send named, when that send went out and
    was never answered: Foundry may have made the document all the same, and
    knows it by this id (#1776). Only for the same kind of document: an actor's
    link is also on the GM-only journal made beside it, which a page sent as a
    journal must never be written into."""
    last = (
        await db.execute(
            select(FoundryCommand)
            .where(
                FoundryCommand.campaign_id == campaign_id,
                FoundryCommand.source_type == source_type,
                FoundryCommand.source_id == source_id,
                FoundryCommand.source_index == index,
                FoundryCommand.kind.in_(SEND_KINDS),
            )
            .order_by(FoundryCommand.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if last is None or not _gave_up(last):
        return None
    if (last.kind in JOURNAL_KINDS) != as_journal:
        return None
    document = (last.payload or {}).get("document") or {}
    flag = ((document.get("flags") or {}).get("quest-board") or {}).get("link")
    try:
        return str(uuid.UUID(flag))
    except (TypeError, ValueError):
        return None


def _gave_up(cmd: FoundryCommand) -> bool:
    """Whether *cmd* went to Foundry and failed only because Wayside Table
    stopped waiting for the answer."""
    return (
        cmd.status == "failed" and cmd.error_code in GAVE_UP and (cmd.attempts or 0) > 0
    )


def _as_update(built: Built) -> tuple[str, dict[str, Any]]:
    """*built* for a source that may be in Foundry without Wayside Table knowing.
    The module does nothing for a create whose link it holds; an update finds
    the document by its link, and makes it if there is none."""
    payload = dict(built.payload)
    payload.setdefault(
        "document_id", payload["document"]["flags"]["quest-board"]["link"]
    )
    return built.kind.replace("create_", "update_"), payload


async def push_source(
    db: AsyncSession,
    redis,
    campaign_id: uuid.UUID,
    user: User,
    *,
    source_type: str,
    source_id: uuid.UUID,
    source_index: int = 0,
    force: bool = False,
    target: str = "directory",
    now: datetime | None = None,
) -> PushResult:
    """Queue one source as an actor, or a wiki page that isn't an NPC or a
    creature as a journal (D362). ``target="active_scene"`` (D384, #152) asks
    for the actor's token on the GM's open map as well; it is refused (409)
    unless the source is an actor, a session is being played and the world is
    open. Raises :class:`PushError`."""
    now = now or _utcnow()
    if target not in TARGETS:
        raise PushError(422, MSG_CANT)
    on_scene = target == "active_scene"
    ready = await readiness(db, campaign_id)
    if ready.world is None:
        raise PushError(409, MSG_NO_WORLD)

    # The server chooses the document from the page's type. A journal is Foundry
    # core: it needs a paired world and nothing of the game system.
    entry: LoreEntry | None = None
    if source_type == "lore_entry":
        entry = await _lore_entry(db, ready, source_id)
    as_journal = entry is not None and not is_actor_page(entry)
    if on_scene:
        if as_journal:
            raise PushError(409, MSG_CANT)
        if await live_session(db, redis, campaign_id) is None:
            raise PushError(409, MSG_NO_ANSWER)

    if not as_journal:
        _check_takes_actors(ready)
        if entry is None:
            # Refused now, whether or not a send is already waiting.
            await load_source(db, ready, user, source_type, source_id, source_index)

    delivery = "now" if await holder_connected(redis, campaign_id) else "waiting"
    existing = await _active_command(
        db, campaign_id, source_type, source_id, source_index, lock=True
    )
    if existing is not None:
        # What it carries is read again when it goes out (freshen_claimed), so
        # asking again changes only how long it waits and where it goes. One
        # that has been out already is known to the module by its id, which
        # would answer without placing a token (#1776).
        out = existing.status == "sent" or (existing.attempts or 0) > 0
        if on_scene and out and existing.payload.get("place_token") is not True:
            raise PushError(409, MSG_STILL_ADDING)
        if existing.status == "queued":
            existing.expires_at = now + COMMAND_LIFETIME
            if on_scene:
                existing.payload = {**existing.payload, "place_token": True}
            await db.commit()
        return PushResult(existing, delivery, False)

    unanswered = await _unanswered_link(
        db, campaign_id, source_type, source_id, source_index, as_journal=as_journal
    )
    built = await _build(
        db,
        ready,
        user,
        source_type,
        source_id,
        source_index,
        entry=entry,
        on_scene=on_scene,
        link_id=unanswered,
    )
    link = built.link
    # A token is new every send (D384), so "nothing changed" never holds for it.
    if (
        link is not None
        and not force
        and not on_scene
        and link.last_push_hash == canonical_hash(built.payload["document"])
    ):
        return PushResult(None, "unchanged", False)

    kind, payload = built.kind, built.payload
    if link is None and unanswered is not None:
        kind, payload = _as_update(built)
    command = FoundryCommand(
        campaign_id=campaign_id,
        kind=kind,
        payload=payload,
        source_type=source_type,
        source_id=source_id,
        source_index=source_index,
        link_id=link.id if link is not None else None,
        label=built.label,
        status="queued",
        created_by_user_id=user.id,
        created_at=now,
        expires_at=now + COMMAND_LIFETIME,
    )
    db.add(command)
    try:
        await db.commit()
    except IntegrityError:
        # A second click got there first (the partial unique index).
        await db.rollback()
        again = await _active_command(
            db, campaign_id, source_type, source_id, source_index
        )
        if again is None:
            raise
        return PushResult(again, delivery, False)

    await publish_nudge(redis, campaign_id)
    warning = None
    if source_type == "reference_entry" and built.compendium is None:
        warning = "Sent without its attacks, actions or spells."
    return PushResult(command, delivery, True, warning)


# ── The queue ────────────────────────────────────────────────────────────────


async def claim_commands(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    now: datetime,
    *,
    limit: int = MAX_IN_FLIGHT,
    world_id: uuid.UUID | None = None,
) -> list[Any]:
    """``queued -> sent`` for the oldest commands, atomically.

    The picked rows are locked ``SKIP LOCKED`` and moved in the same statement,
    so two sessions (two workers) get disjoint sets and nobody gets one twice.
    The same UPDATE requires the campaign's world row (*world_id*, when given)
    to still exist, so an unpair racing a claim hands out nothing.
    At most *limit* are in flight (sent) for the campaign. Returns rows with
    ``id, kind, payload, label, created_at``, oldest first.
    """
    # The count and the claim must not interleave with another claim for the
    # same campaign, or two of them each see room for MAX_IN_FLIGHT (the live
    # check saw 24 in flight). A transaction-scoped advisory lock keyed on the
    # campaign serialises claims per campaign only; it ends with the commit.
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"qb:foundry:claim:{campaign_id}"},
    )
    in_flight = (
        await db.scalar(
            select(func.count())
            .select_from(FoundryCommand)
            .where(
                FoundryCommand.campaign_id == campaign_id,
                FoundryCommand.status == "sent",
            )
        )
        or 0
    )
    room = limit - in_flight
    if room <= 0:
        return []
    world_exists = select(FoundryWorld.id).where(
        FoundryWorld.campaign_id == campaign_id
    )
    if world_id is not None:
        world_exists = world_exists.where(FoundryWorld.id == world_id)
    picked = (
        select(FoundryCommand.id)
        .where(
            FoundryCommand.campaign_id == campaign_id,
            FoundryCommand.status == "queued",
            FoundryCommand.expires_at > now,
        )
        .order_by(FoundryCommand.created_at, FoundryCommand.id)
        .limit(room)
        .with_for_update(skip_locked=True)
    )
    # Two statements, one transaction. ``id IN (SELECT ... LIMIT n FOR UPDATE)``
    # inside the UPDATE lets Postgres run the subselect once per row it visits
    # and claim more than n (measured: 12 against a limit of 10), so the rows
    # are picked and locked first and the UPDATE names them.
    ids = list((await db.execute(picked)).scalars())
    if not ids:
        return []
    rows = (
        await db.execute(
            update(FoundryCommand)
            .where(
                FoundryCommand.id.in_(ids),
                FoundryCommand.campaign_id == campaign_id,
                FoundryCommand.status == "queued",
                world_exists.exists(),
            )
            .values(status="sent", attempts=FoundryCommand.attempts + 1, sent_at=now)
            .returning(
                FoundryCommand.id,
                FoundryCommand.kind,
                FoundryCommand.payload,
                FoundryCommand.label,
                FoundryCommand.created_at,
                # What the stale check tells a hero reset by (#1464).
                FoundryCommand.source_index,
            )
            .execution_options(synchronize_session=False)
        )
    ).all()
    return sorted(rows, key=lambda r: (r.created_at, str(r.id)))


@dataclass
class Claimed:
    """A claimed command whose content was read again before it went out."""

    id: uuid.UUID
    kind: str
    payload: dict[str, Any]
    label: str
    created_at: datetime
    source_index: int


async def freshen_claimed(
    db: AsyncSession, campaign_id: uuid.UUID, claimed: list, now: datetime
) -> list:
    """Before a claimed batch goes to the holder: a page, creature or generated
    NPC is sent as it is now, not as it was when the GM pressed Send, which may
    be days ago. A wiki page that is in the bin or gone is not sent at all.
    Returns what to send; the caller commits."""
    if not claimed:
        return claimed
    rows = {
        cmd.id: cmd
        for cmd in (
            await db.execute(
                select(FoundryCommand)
                .where(
                    FoundryCommand.id.in_([row.id for row in claimed]),
                    FoundryCommand.source_type.in_(SOURCE_TYPES),
                )
                .execution_options(populate_existing=True)
            )
        ).scalars()
    }
    if not rows:
        return claimed
    ready = await readiness(db, campaign_id)
    out = []
    for row in claimed:
        cmd = rows.get(row.id)
        if cmd is None:
            out.append(row)
            continue
        try:
            fresh = await _freshen(db, ready, cmd, now)
        except PushError as exc:
            cmd.status, cmd.done_at = "failed", now
            cmd.error_code, cmd.error = "invalid", exc.detail
            continue
        except Exception:  # one page that can't be built must not stop the rest
            logger.exception("Foundry command %s could not be built again", cmd.id)
            cmd.status, cmd.done_at = "failed", now
            cmd.error_code, cmd.error = "invalid", MSG_CANT
            continue
        if fresh is not None:
            out.append(
                Claimed(
                    fresh.id,
                    fresh.kind,
                    fresh.payload,
                    fresh.label,
                    fresh.created_at,
                    fresh.source_index,
                )
            )
    await db.flush()
    return out


async def _freshen(
    db: AsyncSession, ready: Readiness, cmd: FoundryCommand, now: datetime
) -> FoundryCommand | None:
    entry = user = None
    if cmd.source_type == "lore_entry":
        try:
            entry = await _lore_entry(db, ready, cmd.source_id)
        except PushError:
            cmd.status, cmd.done_at = "cancelled", now
            cmd.error = MSG_PAGE_GONE
            return None
    if cmd.created_by_user_id is not None:
        user = await db.get(User, cmd.created_by_user_id)
    old = cmd.payload if isinstance(cmd.payload, dict) else {}
    flags = (old.get("document") or {}).get("flags") or {}
    # A page whose type changed while it waited is another kind of document,
    # under a link of its own (``_unanswered_link``).
    as_journal = entry is not None and not is_actor_page(entry)
    same_kind = (cmd.kind in JOURNAL_KINDS) == as_journal
    try:
        if entry is None and user is None:
            return cmd
        built = await _build(
            db,
            ready,
            user,
            cmd.source_type,
            cmd.source_id,
            cmd.source_index,
            entry=entry,
            on_scene=old.get("place_token") is True,
            link_id=(flags.get("quest-board") or {}).get("link") if same_kind else None,
        )
    except PushError:
        if entry is None:
            return cmd  # the creature or the NPC is gone: what was sent stands
        raise
    if built.kind == cmd.kind and built.payload == old:
        return cmd
    if cmd.attempts <= 1:
        cmd.kind, cmd.payload, cmd.label = built.kind, built.payload, built.label
        cmd.link_id = built.link.id if built.link is not None else None
        return cmd
    # It went out before and may have landed without an answer. The module does
    # nothing for an id it has applied, nor for a create whose link it holds, so
    # the newer content goes as an update under a new id: it finds the document
    # by its link, and makes it if there is none.
    kind, payload = _as_update(built)
    cmd.status, cmd.done_at = "cancelled", now
    cmd.error = MSG_NEWER
    await db.flush()
    newer = FoundryCommand(
        campaign_id=cmd.campaign_id,
        kind=kind,
        payload=payload,
        source_type=cmd.source_type,
        source_id=cmd.source_id,
        source_index=cmd.source_index,
        link_id=built.link.id if built.link is not None else None,
        label=built.label,
        status="sent",
        attempts=cmd.attempts,
        sent_at=now,
        created_by_user_id=cmd.created_by_user_id,
        created_at=cmd.created_at,
        expires_at=cmd.expires_at,
    )
    db.add(newer)
    await db.flush()
    return newer


async def requeue_commands(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    now: datetime,
    *,
    ids: list[uuid.UUID] | None = None,
    stale_before: datetime | None = None,
) -> int:
    """Put ``sent`` commands back in the queue: those named in *ids* (their
    holder left), or sent at or before *stale_before* (no answer). One that has
    used its 5 attempts fails with ``no_answer`` instead. A handout with a newer
    command for the same source is dropped: sent again after the one that hid
    it, it would show it once more. Returns the number handled."""
    if ids is None and stale_before is None:
        return 0
    where = [FoundryCommand.campaign_id == campaign_id, FoundryCommand.status == "sent"]
    if ids is not None:
        if not ids:
            return 0
        where.append(FoundryCommand.id.in_(ids))
    if stale_before is not None:
        where.append(FoundryCommand.sent_at <= stale_before)
    newer = aliased(FoundryCommand)
    overtaken = await db.execute(
        update(FoundryCommand)
        .where(
            *where,
            FoundryCommand.kind == "show_journal",
            select(newer.id)
            .where(
                newer.campaign_id == FoundryCommand.campaign_id,
                newer.source_type == FoundryCommand.source_type,
                newer.source_id == FoundryCommand.source_id,
                newer.kind == "show_journal",
                newer.status != "cancelled",
                newer.created_at > FoundryCommand.created_at,
            )
            .exists(),
        )
        .values(status="cancelled", done_at=now)
        .execution_options(synchronize_session=False)
    )
    failed = await db.execute(
        update(FoundryCommand)
        .where(*where, FoundryCommand.attempts >= MAX_ATTEMPTS)
        .values(
            status="failed", error_code="no_answer", error=MSG_NO_ANSWER, done_at=now
        )
        .returning(FoundryCommand.id)
        .execution_options(synchronize_session=False)
    )
    failed_ids = list(failed.scalars())
    back = await db.execute(
        update(FoundryCommand)
        .where(*where, FoundryCommand.attempts < MAX_ATTEMPTS)
        .values(status="queued", sent_at=None)
        .execution_options(synchronize_session=False)
    )
    await _ledger_ended(db, failed_ids, now)
    return len(failed_ids) + (back.rowcount or 0) + (overtaken.rowcount or 0)


async def touch_command(
    db: AsyncSession, campaign_id: uuid.UUID, command_id: uuid.UUID, now: datetime
) -> bool:
    """A ``progress`` frame: the command is still being applied, so its wait
    for an answer starts again (#1443). Only a ``sent`` command of this
    campaign; its lifetime (``expires_at``) is untouched."""
    done = await db.execute(
        update(FoundryCommand)
        .where(
            FoundryCommand.id == command_id,
            FoundryCommand.campaign_id == campaign_id,
            FoundryCommand.status == "sent",
        )
        .values(sent_at=now)
        .execution_options(synchronize_session=False)
    )
    return bool(done.rowcount)


async def expire_commands(
    db: AsyncSession, now: datetime, campaign_id: uuid.UUID | None = None
) -> int:
    """Fail what has waited past its ``expires_at`` (D335 queues, not forever)."""
    stmt = (
        update(FoundryCommand)
        .where(FoundryCommand.status.in_(ACTIVE), FoundryCommand.expires_at <= now)
        .values(
            status="failed",
            error_code="expired",
            error=MSG_EXPIRED,
            done_at=now,
        )
        .returning(FoundryCommand.id)
        .execution_options(synchronize_session=False)
    )
    if campaign_id is not None:
        stmt = stmt.where(FoundryCommand.campaign_id == campaign_id)
    ids = list((await db.execute(stmt)).scalars())
    await _ledger_ended(db, ids, now)
    return len(ids)


async def _ledger_ended(db: AsyncSession, ids: list[uuid.UUID], now: datetime) -> None:
    from app.services import foundry_ledger

    await foundry_ledger.ended(db, ids, now)


async def cancel_command(
    db: AsyncSession, campaign_id: uuid.UUID, command_id: uuid.UUID, now: datetime
) -> None:
    """Cancel a ``queued`` command. 404 if it isn't this campaign's, 409 if it
    has left the queue."""
    cancelled = (
        await db.execute(
            update(FoundryCommand)
            .where(
                FoundryCommand.id == command_id,
                FoundryCommand.campaign_id == campaign_id,
                FoundryCommand.status == "queued",
            )
            .values(status="cancelled", done_at=now, error="That change was canceled.")
            .returning(FoundryCommand.id)
            .execution_options(synchronize_session=False)
        )
    ).first()
    if cancelled is not None:
        await _ledger_ended(db, [cancelled.id], now)
        return
    exists = await db.scalar(
        select(FoundryCommand.id).where(
            FoundryCommand.id == command_id, FoundryCommand.campaign_id == campaign_id
        )
    )
    if exists is None:
        raise PushError(404, "That isn't waiting for Foundry.")
    raise PushError(409, MSG_ONLY_QUEUED)


async def cancel_all_for_unpair(
    db: AsyncSession, campaign_id: uuid.UUID, now: datetime
) -> None:
    """A world that is unpaired takes nothing more: its waiting commands were
    meant for it. (Its links go with it, by cascade.)"""
    await db.execute(
        update(FoundryCommand)
        .where(
            FoundryCommand.campaign_id == campaign_id,
            FoundryCommand.status.in_(ACTIVE),
        )
        .values(
            status="cancelled",
            error_code="unpaired",
            error="The world was unpaired.",
            done_at=now,
        )
        .execution_options(synchronize_session=False)
    )


def _bool(value: Any) -> bool:
    return value is True


async def _ledger_result(db, cmd, ok: bool, result, now) -> None:
    """A character's ledger command (#1464): its answer moves the coins the
    ledger expects and remembers the items it made."""
    if cmd.kind != "set_play" or cmd.source_type != "character_sheet":
        return
    from app.services import foundry_ledger

    if cmd.source_index == foundry_ledger.LEDGER_INDEX:
        await foundry_ledger.on_result(db, cmd, ok, result, now)


async def apply_result(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    command_id: uuid.UUID,
    msg: dict,
    now: datetime,
) -> FoundryCommand | None:
    """Commit a module's ``result`` frame: the command and, on success, its link
    in one transaction (the caller commits). None when the command is not this
    campaign's, or is not waiting for an answer.

    A command failed for ``no_answer``, or that expired after it went out, still
    takes its answer: that failure is only Wayside Table giving up waiting, and
    the work may well have landed in Foundry (#1443: a character send that
    outlasted five waits; #1776)."""
    cmd = (
        await db.execute(
            select(FoundryCommand)
            .where(
                FoundryCommand.id == command_id,
                FoundryCommand.campaign_id == campaign_id,
                or_(
                    FoundryCommand.status.in_(ACTIVE),
                    and_(
                        FoundryCommand.status == "failed",
                        FoundryCommand.error_code.in_(GAVE_UP),
                        FoundryCommand.attempts > 0,
                    ),
                ),
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if cmd is None:
        return None
    gave_up = cmd.status == "failed"  # its ledger change is counted already

    result = msg.get("result") if isinstance(msg.get("result"), dict) else {}
    document_id = result.get("document_id")
    ok = msg.get("ok") is True
    if ok and not (isinstance(document_id, str) and 0 < len(document_id) <= 200):
        ok = False
        msg = {"error_code": "invalid", "error": MSG_NO_ID}

    cmd.done_at = now
    if not ok:
        code = msg.get("error_code")
        cmd.status = "failed"
        cmd.error_code = code if code in RESULT_ERROR_CODES else "foundry_error"
        error = msg.get("error")
        cmd.error = (
            clean_text(error if isinstance(error, str) else "")[:ERROR_MAX] or None
        )
        if not gave_up:
            await _ledger_result(db, cmd, False, None, now)
        return cmd

    cmd.status = "done"
    cmd.error_code = cmd.error = None
    cmd.result = {
        "document_id": document_id,
        "duplicate": _bool(result.get("duplicate")),
        "created": _bool(result.get("created")),
        "from_compendium": _bool(result.get("from_compendium")),
    }
    if isinstance(cmd.payload, dict) and cmd.payload.get("place_token") is True:
        scene_id = result.get("scene_id")
        scene_name = result.get("scene_name")
        if (
            _bool(result.get("placed"))
            and isinstance(scene_id, str)
            and 0 < len(scene_id) <= SCENE_ID_MAX
            and isinstance(scene_name, str)
        ):
            cmd.result["placed"] = True
            cmd.result["scene_id"] = scene_id
            cmd.result["scene_name"] = clean_text(scene_name)[:SCENE_NAME_MAX]
        else:
            cmd.result["placed"] = False
    if cmd.kind == "set_play":
        await _ledger_result(db, cmd, True, result, now)
        return cmd  # play state is not a document: it makes and moves no link
    if cmd.kind == "view_scene":
        return cmd  # showing a map to the GM makes no document and no link (#689)
    world = (
        await db.execute(
            select(FoundryWorld).where(FoundryWorld.campaign_id == campaign_id)
        )
    ).scalar_one_or_none()
    if world is not None:
        document = (
            cmd.payload.get("document") if isinstance(cmd.payload, dict) else None
        )
        doc_type = DOC_JOURNAL if cmd.kind in JOURNAL_KINDS else DOC_ACTOR
        # A handout queued behind one in flight has index 1+, but one journal
        # has one link: always the first.
        link_index = 0 if cmd.kind == "show_journal" else cmd.source_index
        link = await _link_for(
            db, world.id, cmd.source_type, cmd.source_id, link_index, doc_type
        )
        if link is None:
            flag = (
                ((document or {}).get("flags") or {}).get("quest-board", {}).get("link")
                if isinstance(document, dict)
                else None
            )
            try:
                link_id = uuid.UUID(flag)
            except (TypeError, ValueError):
                link_id = uuid.uuid4()
            link = FoundryLink(
                id=link_id,
                campaign_id=campaign_id,
                world_id=world.id,
                source_type=cmd.source_type,
                source_id=cmd.source_id,
                source_index=link_index,
                document_type=doc_type,
                document_id=document_id,
            )
            db.add(link)
        else:
            link.document_id = document_id
        link.last_pushed_at = now
        if isinstance(document, dict):
            link.last_push_hash = canonical_hash(document)
        await db.flush()
        cmd.link_id = link.id
        if cmd.source_type == "character_sheet":
            from app.services import foundry_sheets

            await foundry_sheets.on_result(db, cmd, link, result, now)
    return cmd


# ── Reading ──────────────────────────────────────────────────────────────────


async def waiting_count(db: AsyncSession, campaign_id: uuid.UUID) -> int:
    return (
        await db.scalar(
            select(func.count())
            .select_from(FoundryCommand)
            .where(
                FoundryCommand.campaign_id == campaign_id,
                FoundryCommand.status.in_(ACTIVE),
            )
        )
        or 0
    )


async def list_commands(
    db: AsyncSession, campaign_id: uuid.UUID, which: str
) -> list[FoundryCommand]:
    """What waits, or the 20 newest. The newest leave out what there is nothing
    to do about (#1776): a map that wasn't shown to the GM, and a failure whose
    source has been sent since."""
    stmt = select(FoundryCommand).where(FoundryCommand.campaign_id == campaign_id)
    if which == "waiting":
        stmt = stmt.where(FoundryCommand.status.in_(ACTIVE)).order_by(
            FoundryCommand.created_at, FoundryCommand.id
        )
    else:
        later = aliased(FoundryCommand)
        sent_since = (
            select(later.id)
            .where(
                later.campaign_id == FoundryCommand.campaign_id,
                later.source_type == FoundryCommand.source_type,
                later.source_id == FoundryCommand.source_id,
                # A handout's index is only its place behind one in flight.
                or_(
                    later.source_index == FoundryCommand.source_index,
                    later.kind == "show_journal",
                ),
                later.status == "done",
                later.created_at > FoundryCommand.created_at,
            )
            .exists()
        )
        stmt = (
            stmt.where(
                FoundryCommand.kind != "view_scene",
                or_(FoundryCommand.status != "failed", ~sent_since),
            )
            .order_by(FoundryCommand.created_at.desc(), FoundryCommand.id)
            .limit(20)
        )
    return list((await db.execute(stmt)).scalars())


async def push_status(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    source_type: str,
    source_id: uuid.UUID,
    index: int,
) -> dict:
    """For the button's state after a reload. Campaign-scoped throughout, so a
    source id from another campaign finds nothing."""
    link = (
        await db.execute(
            select(FoundryLink)
            .where(
                FoundryLink.campaign_id == campaign_id,
                FoundryLink.source_type == source_type,
                FoundryLink.source_id == source_id,
                FoundryLink.source_index == index,
            )
            .order_by(FoundryLink.last_pushed_at.desc().nulls_last(), FoundryLink.id)
            .limit(1)
        )
    ).scalar_one_or_none()
    cmd = (
        await db.execute(
            select(FoundryCommand)
            .where(
                FoundryCommand.campaign_id == campaign_id,
                FoundryCommand.source_type == source_type,
                FoundryCommand.source_id == source_id,
                FoundryCommand.source_index == index,
            )
            .order_by(FoundryCommand.created_at.desc(), FoundryCommand.id)
            .limit(1)
        )
    ).scalar_one_or_none()
    return {
        "linked": link is not None,
        "last_pushed_at": _iso(link.last_pushed_at) if link else None,
        "command": command_out(cmd) if cmd is not None else None,
    }


async def status_extras(db: AsyncSession, campaign_id: uuid.UUID) -> dict:
    """What ``GET /foundry`` gains: the waiting count, any system mismatch, and
    ``can_send``: a world is paired, the campaign's game system has an adapter,
    and the two match; ``can_send_journal``: a world is paired. The Send to
    Foundry buttons show only when the one that applies is true (D36: absent,
    not greyed)."""
    ready = await readiness(db, campaign_id)
    return {
        "waiting": await waiting_count(db, campaign_id),
        "world_system_mismatch": ready.mismatch,
        "adapter": getattr(ready.adapter, "system_key", None),
        "can_send": ready.world is not None
        and ready.adapter is not None
        and ready.mismatch is None,
        # A journal is Foundry core (#13, D362): it needs a paired world, not
        # an adapter or a matching game system.
        "can_send_journal": ready.world is not None,
    }


# ── Waking the holder (the nudge) ────────────────────────────────────────────


class NudgeHub:
    """The sessions open in this process, by campaign. The subscriber wakes the
    matching ones; each wakes its own delivery task. A session that is not the
    holder ignores the wake."""

    def __init__(self) -> None:
        self._sessions: dict[str, set[Any]] = {}

    def register(self, campaign_id: uuid.UUID | str, session: Any) -> None:
        self._sessions.setdefault(str(campaign_id), set()).add(session)

    def unregister(self, campaign_id: uuid.UUID | str, session: Any) -> None:
        sessions = self._sessions.get(str(campaign_id))
        if sessions is not None:
            sessions.discard(session)
            if not sessions:
                self._sessions.pop(str(campaign_id), None)

    def wake(self, campaign_id: str) -> int:
        woken = 0
        for session in list(self._sessions.get(str(campaign_id), ())):
            session.wake()
            woken += 1
        return woken


HUB = NudgeHub()


async def run_nudge_subscriber(
    *,
    client_factory: Callable[[], Any] = redis_pool.blocking_client,
    hub: NudgeHub = HUB,
    poll_seconds: float = 5.0,
    retry_seconds: float = 2.0,
) -> None:
    """One subscriber per worker process, for the life of the app. A lost
    connection is retried; a missed nudge costs one heartbeat, not a command."""
    while True:
        pubsub = None
        try:
            pubsub = client_factory().pubsub()
            await pubsub.subscribe(NUDGE_CHANNEL)
            while True:
                message = await pubsub.get_message(
                    ignore_subscribe_messages=True, timeout=poll_seconds
                )
                if message and message.get("type") == "message":
                    data = message.get("data")
                    if isinstance(data, bytes):
                        data = data.decode(errors="ignore")
                    hub.wake(str(data).strip())
        except asyncio.CancelledError:
            if pubsub is not None:
                try:
                    await pubsub.aclose()
                except Exception:
                    pass
            raise
        except Exception:
            logger.warning("Foundry nudge subscriber lost Redis; retrying")
            await asyncio.sleep(retry_seconds)
