"""A campaign's scenes (#689, D33, lane 5).

Scenes file the cards on a session's shelf. They belong to the campaign, not to
a session, so "The coast road" is one scene whichever night its cards are on.
See ``app.models.scene`` for the shape.

Names are unique among a campaign's live scenes, ignoring case and spacing
(D114). Every comparison here is made **in SQL**, by the same expression as the
unique index (``SCENE_NAME_KEY_SQL``), so Python's idea of "lower case" can
never disagree with the index about whether two names are the same. The check
before a write gives the friendly 409; the index is what actually holds when
two tabs make the same scene at once, and a savepoint turns its refusal into
the same 409.
"""

import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from sqlalchemy import func, literal, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.scene import Scene
from app.models.shelf_card import ShelfCard
from app.schemas.scene import clean_scene_name


class SceneNameTaken(Exception):
    """A live scene of this campaign already has the name (D114)."""

    def __init__(self, scene: Scene):
        super().__init__(f"There is already a scene called “{scene.name}”.")
        self.scene = scene


def _key(expr):
    """``SCENE_NAME_KEY_SQL`` over any SQL expression."""
    return func.lower(func.btrim(func.regexp_replace(expr, r"\s+", " ", "g")))


async def find_live_by_name(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    name: str,
    *,
    excluding: uuid.UUID | None = None,
) -> Scene | None:
    """The campaign's live scene with this name, ignoring case and spacing."""
    query = select(Scene).where(
        Scene.campaign_id == campaign_id,
        Scene.deleted_at.is_(None),
        _key(Scene.name) == _key(literal(name)),
    )
    if excluding is not None:
        query = query.where(Scene.id != excluding)
    return await db.scalar(query)


async def get_scene(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    scene_id: uuid.UUID,
    *,
    include_deleted: bool = False,
) -> Scene | None:
    """A scene of this campaign; ``None`` for another campaign's, or a deleted
    one unless *include_deleted*."""
    scene = await db.get(Scene, scene_id)
    if scene is None or scene.campaign_id != campaign_id:
        return None
    if scene.deleted_at is not None and not include_deleted:
        return None
    return scene


async def list_scenes(
    db: AsyncSession, campaign_id: uuid.UUID, *, session_id: uuid.UUID | None = None
) -> list[dict]:
    """The campaign's live scenes in bar order, each with how many of
    *session_id*'s cards are filed in it (``None`` without a session).

    The count is of the cards on the shelf now. It does not materialise
    carried cards first: that is ``GET /shelf``'s job, and two requests doing it
    at once could each add the same carried card.
    """
    scenes = list(
        (
            await db.execute(
                select(Scene)
                .where(Scene.campaign_id == campaign_id, Scene.deleted_at.is_(None))
                .order_by(Scene.sort, Scene.created_at, Scene.id)
            )
        )
        .scalars()
        .all()
    )
    counts: dict[uuid.UUID, int] = {}
    if session_id is not None and scenes:
        rows = await db.execute(
            select(ShelfCard.scene_id, func.count())
            .where(
                ShelfCard.session_id == session_id,
                ShelfCard.scene_id.in_([s.id for s in scenes]),
                ShelfCard.removed_at.is_(None),
            )
            .group_by(ShelfCard.scene_id)
        )
        counts = {scene_id: count for scene_id, count in rows.all()}
    return [
        view(s, card_count=counts.get(s.id, 0) if session_id is not None else None)
        for s in scenes
    ]


def view(scene: Scene, *, card_count: int | None = None) -> dict:
    return {
        "id": scene.id,
        "campaign_id": scene.campaign_id,
        "name": scene.name,
        "sort": scene.sort,
        "card_count": card_count,
        "made_for_session_id": scene.session_id,
        "foundry_scene_id": scene.foundry_scene_id,
        "foundry_scene_name": scene.foundry_scene_name,
        "deleted_at": scene.deleted_at,
        "created_at": scene.created_at,
        "updated_at": scene.updated_at,
    }


async def _next_sort(db: AsyncSession, campaign_id: uuid.UUID) -> int:
    highest = await db.scalar(
        select(func.max(Scene.sort)).where(
            Scene.campaign_id == campaign_id, Scene.deleted_at.is_(None)
        )
    )
    return 0 if highest is None else highest + 1


@asynccontextmanager
async def _taking_the_name(
    db: AsyncSession, campaign_id: uuid.UUID, name: str, scene_id: uuid.UUID
):
    """Make the change that gives scene *scene_id* its *name* inside this block.
    If the index refuses the name (another request took it in the meantime),
    raises :class:`SceneNameTaken`.

    The change has to be made in here: a pending one is written before the
    savepoint starts, and its refusal then ends the whole transaction (#1703).
    """
    try:
        async with db.begin_nested():
            yield
            await db.flush()
    except IntegrityError:
        taken = await find_live_by_name(db, campaign_id, name, excluding=scene_id)
        if taken is None:  # not the name after all; don't disguise it
            raise
        raise SceneNameTaken(taken)


async def create_scene(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    name: str,
    user_id: uuid.UUID | None,
    *,
    sort: int | None = None,
    session_id: uuid.UUID | None = None,
) -> Scene:
    """Make a scene at the end of the bar (or at *sort*), made for
    *session_id* if it is made from that session's prep sheet (the caller
    checks the session is this campaign's). Raises :class:`SceneNameTaken` if
    a live scene already has the name."""
    name = clean_scene_name(name)
    taken = await find_live_by_name(db, campaign_id, name)
    if taken is not None:
        raise SceneNameTaken(taken)
    scene = Scene(
        id=uuid.uuid4(),
        campaign_id=campaign_id,
        name=name,
        sort=sort if sort is not None else await _next_sort(db, campaign_id),
        session_id=session_id,
        created_by=user_id,
    )
    async with _taking_the_name(db, campaign_id, name, scene.id):
        db.add(scene)
    await db.commit()
    await db.refresh(scene)
    return scene


async def find_or_create(
    db: AsyncSession, campaign_id: uuid.UUID, name: str, user_id: uuid.UUID | None
) -> Scene:
    """The live scene with this name, made if there is none.

    The old page files a card by typing a name (``PATCH /shelf/{card}
    {scene: "…"}``); this keeps that working until the page goes.
    """
    existing = await find_live_by_name(db, campaign_id, name)
    if existing is not None:
        return existing
    try:
        return await create_scene(db, campaign_id, name, user_id)
    except SceneNameTaken as exc:  # made by another request just now
        return exc.scene


async def update_scene(
    db: AsyncSession, scene: Scene, *, name: str | None, sort: int | None
) -> Scene:
    """Rename or move a scene. Raises :class:`SceneNameTaken` for a name
    another live scene has; the scene's own name in another case is fine."""
    if name is not None:
        name = clean_scene_name(name)
        taken = await find_live_by_name(db, scene.campaign_id, name, excluding=scene.id)
        if taken is not None:
            raise SceneNameTaken(taken)
    async with _taking_the_name(db, scene.campaign_id, name or scene.name, scene.id):
        if name is not None:
            scene.name = name
        if sort is not None:
            scene.sort = sort
    await db.commit()
    await db.refresh(scene)
    return scene


async def delete_scene(db: AsyncSession, scene: Scene) -> Scene:
    """Soft-delete a scene (IS-318). Its cards keep pointing at it and read as
    Unfiled, so :func:`restore_scene` files every one of them back. Deleting a
    deleted scene changes nothing."""
    if scene.deleted_at is None:
        scene.deleted_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(scene)
    return scene


async def release_foundry_map_if_taken(db: AsyncSession, scene: Scene) -> None:
    """A deleted scene held its map until it was restored, and another scene may
    have taken the map since: the restored scene comes back unpaired rather
    than breaking the one-map-one-scene rule. The caller commits."""
    if scene.foundry_scene_id is None:
        return
    taken = await db.scalar(
        select(Scene.id).where(
            Scene.campaign_id == scene.campaign_id,
            Scene.foundry_scene_id == scene.foundry_scene_id,
            Scene.deleted_at.is_(None),
            Scene.id != scene.id,
        )
    )
    if taken is not None:
        scene.foundry_scene_id = None
        scene.foundry_scene_name = None


async def restore_scene(db: AsyncSession, scene: Scene) -> Scene:
    """Undo a delete. Raises :class:`SceneNameTaken` when a live scene has
    taken the name since, because two live scenes can't share one."""
    if scene.deleted_at is None:
        return scene
    taken = await find_live_by_name(
        db, scene.campaign_id, scene.name, excluding=scene.id
    )
    if taken is not None:
        raise SceneNameTaken(taken)
    # Another scene may have taken its map while it was deleted. Before it is
    # live again, so the unique index never sees two.
    await release_foundry_map_if_taken(db, scene)
    async with _taking_the_name(db, scene.campaign_id, scene.name, scene.id):
        scene.deleted_at = None
    await db.commit()
    await db.refresh(scene)
    return scene
