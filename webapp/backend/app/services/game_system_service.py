"""Game system registry business logic (#133).

A ``GameSystem`` is a TTRPG ruleset (D&D 5e, Pathfinder 2e, ...) a campaign
may optionally link to via ``Campaign.game_system_id``. Linking a system never
overwrites the campaign's existing free-text ``game_system`` column — the
helpers below are the single place that decides what to *display*, resolving
the linked system's name when present and falling back to the free text
otherwise.
"""

import json
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.game_system import GameSystem
from app.models.game_system_schema import GameSystemSchema

# Directory holding the built-in schema JSON files, resolved relative to this
# module (app/services/ -> app/game_systems/) so it works regardless of cwd.
_SCHEMA_DIR = Path(__file__).resolve().parent.parent / "game_systems"

# Allowed stat-envelope visibility levels (mirror the structured-item model).
_STATS_VISIBILITIES = {"public", "gm", "player_private"}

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
# Added by the e1513a1b2c3d migration (#1513); keep in sync with it.
HONEYHEIST_SYSTEM_ID = uuid.UUID("b3a2b3a2-1513-4b3a-8b3a-b3a2b3a21513")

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
    "honeyheist": {
        "id": HONEYHEIST_SYSTEM_ID,
        "key": "honeyheist",
        "name": "Honey Heist",
        "short_name": "Honey Heist",
        "publisher": "Grant Howitt",
        "aliases": ["honey heist", "honeyheist"],
        "prompt_hint": (
            "Honey Heist is a short comedy game in which the players are bears "
            "pulling off a heist. Each character is a kind of bear with a "
            "descriptor, a role in the heist and a hat, and has two stats, Bear "
            "and Criminal, that always add up to 6."
        ),
        "foundry_system_id": None,
        "is_builtin": True,
        "is_active": True,
    },
}


# Systems that ship a built-in stat schema (v1). Keep in sync with the seed
# migration and the JSON files under app/game_systems/<key>/schema_v1.json.
_SCHEMA_SYSTEM_IDS: dict[str, uuid.UUID] = {
    "dnd5e": DND5E_SYSTEM_ID,
    "pf2e": PF2E_SYSTEM_ID,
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


async def resolve_system_prompt_context(
    db: AsyncSession, campaign: Campaign
) -> str | None:
    """Return the game-system context string to interpolate into LLM prompts.

    Unlinked (free-form) campaigns get EXACTLY today's behaviour: the raw
    free-text `campaign.game_system` column, unchanged, so their prompts stay
    byte-identical. Linked campaigns get the registry system's `prompt_hint`
    (rich system-specific context for the LLM) when set, else its
    `short_name`. Prefers the eager-loaded `game_system_ref` relationship;
    falls back to a DB fetch (`get_active_system`, then a raw `db.get` for an
    inactive-but-still-linked system) when it is not loaded.

    Uses `sqlalchemy.inspect` to check whether `game_system_ref` is already
    loaded *before* touching the attribute — a plain `getattr`/lazy access on
    an unloaded relationship raises `MissingGreenlet` in async SQLAlchemy
    (see `resolve_effective_system_name`'s docstring), so this must never
    read the attribute directly unless it is confirmed loaded. Callers in
    Celery tasks pass their own session.
    """
    if campaign.game_system_id is None:
        return campaign.game_system

    state = sa_inspect(campaign)
    linked = (
        campaign.game_system_ref if "game_system_ref" not in state.unloaded else None
    )
    if linked is None:
        linked = await get_active_system(db, campaign.game_system_id)
    if linked is None:
        linked = await db.get(GameSystem, campaign.game_system_id)
    if linked is None:
        return campaign.game_system

    return linked.prompt_hint or linked.short_name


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


# ── Versioned stat schemas (#139) ───────────────────────────────────────────


def load_builtin_schemas() -> dict[str, dict]:
    """Load the built-in schema JSON files, keyed by system key.

    Returns ``{system_key: {"version": 1, "definition": {...}}}`` for the
    systems that ship a schema (dnd5e, pf2e). Files are read relative to this
    module via pathlib, so this works irrespective of the process cwd.
    """
    schemas: dict[str, dict] = {}
    for key in _SCHEMA_SYSTEM_IDS:
        path = _SCHEMA_DIR / key / "schema_v1.json"
        with path.open(encoding="utf-8") as fh:
            definition = json.load(fh)
        schemas[key] = {"version": 1, "definition": definition}
    return schemas


async def ensure_builtin_schemas(db: AsyncSession) -> dict[str, GameSystemSchema]:
    """Idempotently ensure the built-in v1 stat schemas exist.

    Production seeds these via migration; the test harness builds tables with
    `create_all` (no migrations), so the rows must self-heal on first use —
    the same pattern as `ensure_builtin_systems`. Calls `ensure_builtin_systems`
    first so the FK target rows exist before inserting schema rows. Returns the
    ensured schemas keyed by system key.
    """
    await ensure_builtin_systems(db)
    loaded = load_builtin_schemas()

    result = await db.execute(
        select(GameSystemSchema).where(
            GameSystemSchema.system_id.in_(_SCHEMA_SYSTEM_IDS.values())
        )
    )
    existing = {(s.system_id, s.version): s for s in result.scalars().all()}

    schemas: dict[str, GameSystemSchema] = {}
    missing = False
    for key, data in loaded.items():
        system_id = _SCHEMA_SYSTEM_IDS[key]
        version = data["version"]
        row = existing.get((system_id, version))
        if row is None:
            row = GameSystemSchema(
                system_id=system_id,
                version=version,
                status="active",
                definition=data["definition"],
            )
            db.add(row)
            missing = True
        schemas[key] = row
    if missing:
        await db.flush()
    return schemas


async def get_active_schema(
    db: AsyncSession, system_id: uuid.UUID
) -> GameSystemSchema | None:
    """Return the active stat schema for *system_id* (highest active version).

    Self-heals the built-in schema rows first (`ensure_builtin_schemas`), so a
    fresh test database returns the seeded schema. Returns None for a system
    with no active schema (e.g. the "generic" system).
    """
    await ensure_builtin_schemas(db)
    result = await db.execute(
        select(GameSystemSchema)
        .where(
            GameSystemSchema.system_id == system_id,
            GameSystemSchema.status == "active",
        )
        .order_by(GameSystemSchema.version.desc())
    )
    return result.scalars().first()


def _index_schema_fields(section: dict) -> dict[str, dict]:
    """Flatten a schema section's groups into ``{field_key: field_def}``."""
    field_defs: dict[str, dict] = {}
    for group in section.get("groups", []):
        for field in group.get("fields", []):
            field_defs[field["key"]] = field
    return field_defs


def _validate_field_value(field: dict, value) -> None:
    """Raise ValueError if *value* violates *field*'s type/constraints.

    A ``None`` value is treated as "field omitted" (partial data is allowed).
    """
    if value is None:
        return
    ftype = field.get("type")
    label = field.get("label") or field.get("key")
    if ftype == "int":
        # bool is a subclass of int in Python — reject it explicitly.
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"'{label}' must be an integer")
        lo = field.get("min")
        hi = field.get("max")
        if lo is not None and value < lo:
            raise ValueError(f"'{label}' must be at least {lo}")
        if hi is not None and value > hi:
            raise ValueError(f"'{label}' must be at most {hi}")
    elif ftype in ("str", "text"):
        if not isinstance(value, str):
            raise ValueError(f"'{label}' must be text")
    elif ftype == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"'{label}' must be true or false")
    elif ftype == "enum":
        choices = field.get("choices") or []
        if not isinstance(value, str) or value not in choices:
            raise ValueError(f"'{label}' must be one of: {', '.join(choices)}")
    elif ftype in ("list[str]", "list[text]"):
        if not isinstance(value, list) or not all(
            isinstance(item, str) for item in value
        ):
            raise ValueError(f"'{label}' must be a list of text values")
    else:
        raise ValueError(f"'{label}' has an unsupported field type")


def validate_stats_values(definition: dict, entry_type: str, values: dict) -> None:
    """Validate a stat *values* payload against *definition* for *entry_type*.

    Raises ValueError on: entry_type with no section, unknown field key, type
    mismatch, out-of-range int, or unknown enum choice. Missing fields are
    fine (partial data is allowed). Hand-rolled — no jsonschema dependency.
    """
    section = definition.get(entry_type)
    if section is None:
        raise ValueError(
            f"This game system has no stat fields for '{entry_type}' entries"
        )
    if not isinstance(values, dict):
        raise ValueError("stats values must be an object")
    field_defs = _index_schema_fields(section)
    for key, value in values.items():
        field = field_defs.get(key)
        if field is None:
            raise ValueError(f"Unknown stat field '{key}'")
        _validate_field_value(field, value)


async def validate_entry_stats(
    db: AsyncSession,
    campaign: Campaign,
    entry_type,
    stats: dict | None,
) -> dict | None:
    """Check a page's old-style stat block (``{values, visibility}`` in the
    legacy keys) — the compatibility shim's first half (lane 11 PR 7, D205;
    until PR 13 retires the old editor).

    Returns None when *stats* is None. Otherwise checks each value against
    the field it becomes on the campaign's **creature sheet definition**
    (through its ``legacy_map``; a pack's system gets its generated one), and
    returns the envelope with the server-stamped ``system`` and
    ``schema_version`` (client values are ignored). The caller writes it into
    the page's sheet (``sheet_service.write_legacy_stats``), never raw into
    ``stats``. Raises ValueError — the router's 400 — if the campaign has no
    linked system, the system has no stat block of its own (it reads the
    generic one), the page is not a person or a creature, or a value doesn't
    fit.
    """
    from app.services import sheet_definitions_service
    from app.services.sheet_values import check
    from app.sheets import legacy

    if stats is None:
        return None

    system_id = campaign.game_system_id
    if system_id is None:
        raise ValueError(
            "This campaign is not linked to a game system, so stats cannot be "
            "validated"
        )

    linked = getattr(campaign, "game_system_ref", None)
    if linked is not None and linked.id == system_id:
        system_key = linked.key
    else:
        system = await db.get(GameSystem, system_id)
        system_key = system.key if system is not None else None

    entry_type_str = (
        entry_type.value if hasattr(entry_type, "value") else str(entry_type)
    )
    if sheet_definitions_service.PAGE_KINDS.get(entry_type_str) != "creature":
        raise ValueError(
            f"The {system_key or 'linked'} stat block has no fields for "
            f"'{entry_type_str}' entries"
        )

    ref = await sheet_definitions_service.active_definition(db, system_id, "creature")
    if ref.system_id != system_id:
        raise ValueError("The linked game system has no stat schema")
    cd = await sheet_definitions_service.compiled(db, ref)
    legacy_map = cd.definition.get("legacy_map") or {}
    if not legacy_map:
        raise ValueError("The linked game system has no stat schema")
    fields = {path: f.spec for path, f in cd.fields.items()}

    values = stats.get("values") or {}
    if not isinstance(values, dict):
        raise ValueError("stats values must be an object")
    for key, value in values.items():
        path = legacy_map.get(key)
        spec = legacy.spec_for(fields, path) if path else None
        if spec is None:
            raise ValueError(f"Unknown stat field '{key}'")
        if value is None:
            continue
        label = spec.get("label") or key
        fits, clean = legacy.coerce(spec, value)
        if isinstance(value, bool) and spec.get("type") != "bool":
            fits = False
        if not fits:
            _, problems = check(spec, value, key, scales=cd.scales)
            why = problems[0][1] if problems else "doesn't fit"
            raise ValueError(f"'{label}' {why}")
        _, problems = check(spec, clean, key, scales=cd.scales)
        if problems:
            raise ValueError(f"'{label}' {problems[0][1]}")

    visibility = stats.get("visibility") or "gm"
    if visibility not in _STATS_VISIBILITIES:
        raise ValueError("stats visibility must be public, gm, or player_private")

    schema = await get_active_schema(db, system_id)
    return {
        "system": system_key,
        "schema_version": schema.version if schema is not None else ref.version,
        "values": values,
        "visibility": visibility,
    }
