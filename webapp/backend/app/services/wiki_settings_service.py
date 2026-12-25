"""Settings → Wiki (lane 8 PR 2a, CAMP-14, lane 2b's drawing): who may edit,
what a new page starts with (IS-046), and the reputation levels (IS-088).
"""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.lore_entry import LoreType
from app.models.wiki_settings import ReputationLevel, WikiTemplate

#: Pathfinder's seven, best first: every campaign's until it says otherwise.
DEFAULT_REPUTATION_LEVELS: tuple[str, ...] = (
    "Revered",
    "Admired",
    "Liked",
    "Ignored",
    "Disliked",
    "Hated",
    "Hunted",
)
MAX_LEVELS = 20
MAX_LEVEL_NAME = 40

_SECRETS = ":::gm\n## Secrets\n\n:::"

#: Wayside Table's own starting text for each kind (IS-046: "a new NPC starts
#: with Appearance, Personality, Wants and a Secrets GM block").
DEFAULT_TEMPLATES: dict[str, str] = {
    "npc": f"## Appearance\n\n## Personality\n\n## Wants\n\n{_SECRETS}",
    "player_character": "## Appearance\n\n## Background\n\n## What they want",
    "settlement": f"## At a glance\n\n## Places\n\n## People\n\n{_SECRETS}",
    "country": "## At a glance\n\n## Who rules\n\n## Places",
    "geography": f"## What it is like\n\n## Getting there\n\n{_SECRETS}",
    "organization": (
        "## What they do\n\n## Who is in it\n\n## Where they are\n\n"
        ":::gm\n## What they really want\n\n:::"
    ),
    "deity": "## Domains\n\n## Worship\n\n## Signs",
    "business": f"## What they sell\n\n## Who runs it\n\n{_SECRETS}",
    "historical_event": "## What happened\n\n## Who was there\n\n## What came of it",
    "artifact": (
        "## What it looks like\n\n## Where it has been\n\n"
        ":::gm\n## What it really does\n\n:::"
    ),
    "creature": "## What it looks like\n\n## Where it lives\n\n## How it fights",
    "concept": "## What it means\n\n## Where it comes up",
    "document": "## What it says\n\n## Where it was found",
}


def known_kind(entry_type: str) -> bool:
    try:
        LoreType(entry_type)
    except ValueError:
        return False
    return True


def default_template(entry_type: str) -> str:
    return DEFAULT_TEMPLATES.get(entry_type, "")


async def templates(db: AsyncSession, campaign_id: uuid.UUID) -> dict[str, str]:
    """``{entry_type: text}`` of the campaign's own templates."""
    rows = (
        await db.execute(
            select(WikiTemplate.entry_type, WikiTemplate.text).where(
                WikiTemplate.campaign_id == campaign_id
            )
        )
    ).all()
    return {row.entry_type: row.text for row in rows}


async def set_template(
    db: AsyncSession, campaign_id: uuid.UUID, entry_type: str, text: str | None
) -> None:
    """Store a kind's template, or (``None``) go back to Wayside Table's. The
    caller commits."""
    await db.execute(
        delete(WikiTemplate).where(
            WikiTemplate.campaign_id == campaign_id,
            WikiTemplate.entry_type == entry_type,
        )
    )
    if text is not None:
        db.add(WikiTemplate(campaign_id=campaign_id, entry_type=entry_type, text=text))


async def reputation_levels(
    db: AsyncSession, campaign_id: uuid.UUID
) -> list[ReputationLevel]:
    return list(
        (
            await db.execute(
                select(ReputationLevel)
                .where(ReputationLevel.campaign_id == campaign_id)
                .order_by(ReputationLevel.position)
            )
        )
        .scalars()
        .all()
    )


class LevelsError(ValueError):
    """A list of levels that can't be saved (422)."""


def clean_levels(items: list[dict]) -> list[tuple[uuid.UUID | None, str]]:
    """``[(id or None, name)]``, best first, or :class:`LevelsError`."""
    if not items:
        raise LevelsError("Keep at least one level.")
    if len(items) > MAX_LEVELS:
        raise LevelsError(f"A campaign can have up to {MAX_LEVELS} levels.")
    out: list[tuple[uuid.UUID | None, str]] = []
    seen: set[str] = set()
    for item in items:
        name = " ".join(str(item.get("name") or "").split())
        if not name:
            raise LevelsError("Every level needs a name.")
        if len(name) > MAX_LEVEL_NAME:
            raise LevelsError(
                f"A level's name can be up to {MAX_LEVEL_NAME} characters."
            )
        if name.casefold() in seen:
            raise LevelsError(f"Two levels are called {name}.")
        seen.add(name.casefold())
        out.append((item.get("id"), name))
    return out


async def set_reputation_levels(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    levels: list[tuple[uuid.UUID | None, str]] | None,
) -> None:
    """Replace the levels, keeping each named id (a renamed level stays the
    same level, for the changes recorded against it later), or (``None``)
    go back to Pathfinder's seven. The caller commits."""
    existing = {level.id: level for level in await reputation_levels(db, campaign_id)}
    if levels is None:
        await db.execute(
            delete(ReputationLevel).where(ReputationLevel.campaign_id == campaign_id)
        )
        return
    kept: set[uuid.UUID] = set()
    for position, (level_id, name) in enumerate(levels, start=1):
        level = existing.get(level_id) if level_id else None
        if level is None:
            db.add(
                ReputationLevel(campaign_id=campaign_id, position=position, name=name)
            )
        else:
            level.position = position
            level.name = name
            kept.add(level.id)
    gone = [level_id for level_id in existing if level_id not in kept]
    if gone:
        await db.execute(delete(ReputationLevel).where(ReputationLevel.id.in_(gone)))
