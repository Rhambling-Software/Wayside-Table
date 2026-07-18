"""Game system registry business logic (#133).

A ``GameSystem`` is a TTRPG ruleset (D&D 5e, Pathfinder 2e, ...) a campaign
may optionally link to via ``Campaign.game_system_id``. Linking a system never
overwrites the campaign's existing free-text ``game_system`` column — the
helpers below are the single place that decides what to *display*, resolving
the linked system's name when present and falling back to the free text
otherwise.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.game_system import GameSystem

# ── Built-in seed data ──────────────────────────────────────────────────────
# Fixed, well-known ids for the three built-in systems. Production seeds these
# via the b5c6d7e8f9a0 migration; this module mirrors the same values so
# `ensure_builtin_systems` can self-heal the rows for the test harness, which
# builds tables with `create_all` and never runs migrations (same pattern as
# `app.services.account_deletion_service._ensure_tombstone` /
# `app.models.user.TOMBSTONE_USER_ID`). Keep these three ids and
# BUILTIN_SYSTEMS in sync with the migration's raw INSERTs.
DND5E_SYSTEM_ID = uuid.UUID("5e5e5e5e-5e5e-5e5e-5e5e-5e5e5e5e5e5e")
PF2E_SYSTEM_ID = uuid.UUID("2e2e2e2e-2e2e-2e2e-2e2e-2e2e2e2e2e2e")
GENERIC_SYSTEM_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")

BUILTIN_SYSTEMS: dict[str, dict] = {
    "dnd5e": {
        "id": DND5E_SYSTEM_ID,
        "key": "dnd5e",
        "name": "Dungeons & Dragons 5th Edition",
        "short_name": "D&D 5e",
        "publisher": "Wizards of the Coast",
        "aliases": [
            "5e",
            "dnd 5e",
            "d&d 5e",
            "dnd5e",
            "dungeons and dragons",
            "dnd",
        ],
        "prompt_hint": (
            "D&D 5th Edition characters are built from a class (e.g. Fighter, "
            "Wizard, Cleric) and level 1-20, with six ability scores (STR, "
            "DEX, CON, INT, WIS, CHA) driving checks and saves. Combat tracks "
            "Armor Class (AC) and Hit Points (HP); monsters are rated by "
            "Challenge Rating (CR) to gauge difficulty."
        ),
        "foundry_system_id": "dnd5e",
        "is_builtin": True,
        "is_active": True,
    },
    "pf2e": {
        "id": PF2E_SYSTEM_ID,
        "key": "pf2e",
        "name": "Pathfinder Second Edition",
        "short_name": "PF2e",
        "publisher": "Paizo",
        "aliases": [
            "pf2e",
            "pf2",
            "pathfinder 2e",
            "pathfinder second edition",
            "pathfinder2e",
        ],
        "prompt_hint": (
            "Pathfinder Second Edition characters combine an ancestry, "
            "heritage, background, and class, advancing through levels "
            "1-20. Actions resolve on a four-degree success scale (critical "
            "success, success, failure, critical failure). Combat tracks "
            "Armor Class (AC) and Hit Points (HP); monsters are rated by a "
            "numeric creature level."
        ),
        "foundry_system_id": "pf2e",
        "is_builtin": True,
        "is_active": True,
    },
    "generic": {
        "id": GENERIC_SYSTEM_ID,
        "key": "generic",
        "name": "Generic / System-Agnostic",
        "short_name": "Generic",
        "publisher": None,
        "aliases": [],
        "prompt_hint": None,
        "foundry_system_id": None,
        "is_builtin": True,
        "is_active": True,
    },
}


async def ensure_builtin_systems(db: AsyncSession) -> dict[str, GameSystem]:
    """Idempotently ensure the built-in systems exist; return them keyed by `key`.

    Production seeds these via migration; the test harness builds tables with
    `create_all` (no migrations run), so the rows must self-heal on first use.
    """
    result = await db.execute(
        select(GameSystem).where(GameSystem.key.in_(BUILTIN_SYSTEMS.keys()))
    )
    existing = {gs.key: gs for gs in result.scalars().all()}

    missing = False
    for key, data in BUILTIN_SYSTEMS.items():
        if key not in existing:
            gs = GameSystem(**data)
            db.add(gs)
            existing[key] = gs
            missing = True
    if missing:
        await db.flush()
    return existing


async def list_active_systems(db: AsyncSession) -> list[GameSystem]:
    """Return all active game systems, alphabetical by display name."""
    await ensure_builtin_systems(db)
    result = await db.execute(
        select(GameSystem)
        .where(GameSystem.is_active.is_(True))
        .order_by(GameSystem.name)
    )
    return list(result.scalars().all())


async def get_active_system(
    db: AsyncSession, game_system_id: uuid.UUID
) -> GameSystem | None:
    """Return the GameSystem for *game_system_id* if it exists and is active."""
    system = await db.get(GameSystem, game_system_id)
    if system is None or not system.is_active:
        return None
    return system


async def validate_game_system_id(
    db: AsyncSession, game_system_id: uuid.UUID | None
) -> GameSystem | None:
    """Resolve *game_system_id* to an active GameSystem, or None if unset.

    Raises ValueError if *game_system_id* is set but does not resolve to a
    known, active system — callers (the router layer, via campaign_service)
    translate this into an HTTP 400.
    """
    if game_system_id is None:
        return None
    system = await get_active_system(db, game_system_id)
    if system is None:
        raise ValueError("Unknown or inactive game system")
    return system


def resolve_effective_system_name(campaign: Campaign) -> str | None:
    """Return the display name for a campaign's game system.

    Prefers the linked registry system's `short_name` when
    `campaign.game_system_id` is set — this requires the `game_system_ref`
    relationship to already be loaded (eager-load it wherever a Campaign is
    fetched for a response; a lazy load here would fail in async context).
    Falls back to the free-text `game_system` column. Never mutates the
    campaign — this is a pure read.
    """
    linked = getattr(campaign, "game_system_ref", None)
    if linked is not None:
        return linked.short_name
    return campaign.game_system


def build_game_system_ref(campaign: Campaign) -> dict | None:
    """Return {id, key, name, short_name} for the linked system, or None.

    Same eager-load requirement as `resolve_effective_system_name`.
    """
    linked = getattr(campaign, "game_system_ref", None)
    if linked is None:
        return None
    return {
        "id": linked.id,
        "key": linked.key,
        "name": linked.name,
        "short_name": linked.short_name,
    }
