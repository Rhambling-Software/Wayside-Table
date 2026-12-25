"""A Wayside Table scene and its Foundry map (#689, D383, D386).

Four things, none of which moves a player:

* **The world's maps.** The holder's module reports the world's Scene list
  (``scenes`` event, id and name only) on connect and when a Scene is made,
  renamed or deleted. It is stored on ``foundry_worlds.scenes``: a snapshot, as
  ``foundry_actors`` is, but small enough to live in one JSONB cell.
* **The pairing.** ``scenes.foundry_scene_id`` / ``.foundry_scene_name``. A map
  pairs with at most one live scene of a campaign: choosing one that is paired
  elsewhere moves it, in one transaction under a per-campaign advisory lock,
  with the partial unique index behind it.
* **Showing the map to the GM** (``view_scene``). Opening a paired scene at the
  table queues one command; the module calls ``Scene#view()`` on the GM's
  client and never ``activate()``.
* **The offer.** The module's ``scene_activated`` event is kept on the world
  (``active_scene``). When it names a paired scene the GM's table offers it. The
  table never switches by itself.

Only the holder's frames are trusted, and the campaign is always the socket
token's or the route's own, so one campaign's command never reaches another's
world.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.foundry import FoundryCommand, FoundryWorld
from app.models.scene import Scene
from app.services import foundry_push
from app.foundry.text import clean_text

ID_RE = re.compile(r"^[A-Za-z0-9]{1,64}$")
NAME_MAX = 200
MAX_SCENES = 500

#: A scene Foundry activated more than this long ago is not offered: the GM has
#: had the table open since, or the world has been used for something else.
OFFER_LIFETIME = timedelta(hours=6)
#: A "show this map" that waited longer than this is dropped, not applied: it
#: is only worth doing for the scene the GM just opened.
VIEW_LIFETIME = timedelta(minutes=2)

SOURCE_TYPE = "scene"
KIND_VIEW = "view_scene"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _name(value: Any) -> str:
    return clean_text(value if isinstance(value, str) else "").strip()[:NAME_MAX]


# ── What the module reports ─────────────────────────────────────────────────


def validate_scenes(data: Any) -> list[dict] | None:
    """The world's maps from a ``scenes`` event, ``[{id, name}]``, or None when
    the frame is not that shape. An entry with a bad id is dropped; a nameless
    one keeps its id and reads as "Untitled map"."""
    if not isinstance(data, dict) or not isinstance(data.get("scenes"), list):
        return None
    out: list[dict] = []
    seen: set[str] = set()
    for item in data["scenes"][:MAX_SCENES]:
        if not isinstance(item, dict):
            continue
        sid = item.get("id")
        if not isinstance(sid, str) or not ID_RE.match(sid) or sid in seen:
            continue
        seen.add(sid)
        out.append({"id": sid, "name": _name(item.get("name")) or "Untitled map"})
    return out


async def store_scenes(
    db: AsyncSession, world: FoundryWorld, scenes: list[dict]
) -> int:
    """Keep the world's maps, and bring the last-seen name of every paired scene
    up to date (a rename in Foundry). The caller commits. Returns how many."""
    world.scenes = scenes
    for entry in scenes:
        await db.execute(
            update(Scene)
            .where(
                Scene.campaign_id == world.campaign_id,
                Scene.foundry_scene_id == entry["id"],
                Scene.foundry_scene_name.is_distinct_from(entry["name"]),
            )
            .values(foundry_scene_name=entry["name"])
            .execution_options(synchronize_session=False)
        )
    return len(scenes)


def validate_activated(data: Any) -> dict | None:
    """``{id, name}`` from a ``scene_activated`` event, or None."""
    if not isinstance(data, dict):
        return None
    sid = data.get("id")
    if not isinstance(sid, str) or not ID_RE.match(sid):
        return None
    return {"id": sid, "name": _name(data.get("name")) or "Untitled map"}


def store_activated(world: FoundryWorld, active: dict, now: datetime) -> None:
    """Remember the map Foundry just activated. The caller commits."""
    world.active_scene = {**active, "at": now.isoformat()}


# ── What the GM's page reads ────────────────────────────────────────────────


async def _live_scenes(db: AsyncSession, campaign_id: uuid.UUID) -> list[Scene]:
    return list(
        (
            await db.execute(
                select(Scene)
                .where(Scene.campaign_id == campaign_id, Scene.deleted_at.is_(None))
                .order_by(Scene.sort, Scene.created_at, Scene.id)
            )
        ).scalars()
    )


async def connected_world(
    db: AsyncSession, redis, campaign_id: uuid.UUID
) -> FoundryWorld | None:
    """The campaign's world when it is open right now (a holder is connected)
    and has reported its maps; otherwise None. D36: with None, nothing about
    maps is offered."""
    world = await foundry_push.world_of(db, campaign_id)
    if world is None or world.scenes is None:
        return None
    if not await foundry_push.holder_connected(redis, campaign_id):
        return None
    return world


async def maps_view(db: AsyncSession, redis, campaign_id: uuid.UUID) -> dict:
    """What the chooser and the panel read: ``{connected, world, maps}`` where
    each map says which live scene it is paired with."""
    world = await connected_world(db, redis, campaign_id)
    if world is None:
        return {"connected": False, "world": None, "maps": []}
    paired = {
        s.foundry_scene_id: s
        for s in await _live_scenes(db, campaign_id)
        if s.foundry_scene_id
    }
    return {
        "connected": True,
        "world": world.world_title,
        "maps": [
            {
                "id": m["id"],
                "name": m["name"],
                "scene_id": str(paired[m["id"]].id) if m["id"] in paired else None,
                "scene_name": paired[m["id"]].name if m["id"] in paired else None,
            }
            for m in world.scenes
        ],
    }


async def offer(db: AsyncSession, redis, campaign_id: uuid.UUID, now: datetime):
    """The scene Foundry just showed the players, when it is paired with one of
    the campaign's scenes; else None. ``at`` identifies the activation, so a
    page can remember a "Not now" for it."""
    world = await connected_world(db, redis, campaign_id)
    active = world.active_scene if world is not None else None
    if not isinstance(active, dict):
        return None
    try:
        at = datetime.fromisoformat(str(active.get("at")))
    except ValueError:
        return None
    if now - at > OFFER_LIFETIME:
        return None
    scene = (
        await db.execute(
            select(Scene).where(
                Scene.campaign_id == campaign_id,
                Scene.deleted_at.is_(None),
                Scene.foundry_scene_id == active.get("id"),
            )
        )
    ).scalar_one_or_none()
    if scene is None:
        return None
    return {
        "map_id": active["id"],
        "map_name": active.get("name") or scene.foundry_scene_name or "",
        "scene_id": str(scene.id),
        "scene_name": scene.name,
        "at": active["at"],
    }


# ── The pairing ─────────────────────────────────────────────────────────────


async def _lock(db: AsyncSession, campaign_id: uuid.UUID) -> None:
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"qb:foundry:scene-map:{campaign_id}"},
    )


async def pair(db: AsyncSession, scene: Scene, map_id: str, map_name: str) -> None:
    """Pair *scene* with a map. A scene that held the map moves off it in the
    same transaction (one map, one scene). Commits."""
    await _lock(db, scene.campaign_id)
    await db.execute(
        update(Scene)
        .where(
            Scene.campaign_id == scene.campaign_id,
            Scene.foundry_scene_id == map_id,
            Scene.deleted_at.is_(None),
            Scene.id != scene.id,
        )
        .values(foundry_scene_id=None, foundry_scene_name=None)
        .execution_options(synchronize_session=False)
    )
    scene.foundry_scene_id = map_id
    scene.foundry_scene_name = map_name
    await db.commit()
    await db.refresh(scene)


async def unpair(db: AsyncSession, scene: Scene) -> None:
    if scene.foundry_scene_id is None and scene.foundry_scene_name is None:
        return
    scene.foundry_scene_id = None
    scene.foundry_scene_name = None
    await db.commit()
    await db.refresh(scene)


async def clear_pairings(db: AsyncSession, campaign_id: uuid.UUID) -> None:
    """The world is unpaired: no scene, in the trash or out of it, stands for
    one of its maps any longer. The caller commits."""
    await db.execute(
        update(Scene)
        .where(Scene.campaign_id == campaign_id, Scene.foundry_scene_id.is_not(None))
        .values(foundry_scene_id=None, foundry_scene_name=None)
        .execution_options(synchronize_session="fetch")
    )


# ── Showing the map to the GM ───────────────────────────────────────────────


async def queue_view(
    db: AsyncSession,
    redis,
    campaign_id: uuid.UUID,
    scene: Scene,
    user_id: uuid.UUID | None,
    now: datetime | None = None,
) -> bool:
    """Ask the GM's Foundry to show *scene*'s map (``Scene#view()``). True when
    a command is waiting for it; False, quietly, when the scene is not paired or
    no world is open. A newer ask replaces one still waiting."""
    now = now or _utcnow()
    if not scene.foundry_scene_id or scene.campaign_id != campaign_id:
        return False
    if await connected_world(db, redis, campaign_id) is None:
        return False
    await db.execute(
        update(FoundryCommand)
        .where(
            FoundryCommand.campaign_id == campaign_id,
            FoundryCommand.kind == KIND_VIEW,
            FoundryCommand.status == "queued",
        )
        .values(status="cancelled", done_at=now)
        .execution_options(synchronize_session=False)
    )
    if (
        await foundry_push._active_command(db, campaign_id, SOURCE_TYPE, scene.id, 0)
        is not None
    ):
        await db.commit()
        return True  # the same map is already on its way
    db.add(
        FoundryCommand(
            campaign_id=campaign_id,
            kind=KIND_VIEW,
            payload={"scene_id": scene.foundry_scene_id},
            source_type=SOURCE_TYPE,
            source_id=scene.id,
            source_index=0,
            label=scene.name[:200],
            status="queued",
            created_by_user_id=user_id,
            created_at=now,
            expires_at=now + VIEW_LIFETIME,
        )
    )
    try:
        await db.commit()
    except IntegrityError:
        # Another GM opened the scene in the same moment: theirs is on its way.
        await db.rollback()
        return True
    await foundry_push.publish_nudge(redis, campaign_id)
    return True
