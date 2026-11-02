"""The filter row of the rules browser, and keeping ``facets`` current (#1242).

:func:`filters_response` answers ``GET .../reference/filters``: for one kind,
each declared filter that some visible record can fill, with the choices and
their counts (D311), a range's bounds, or a flag's count. It asks the same
question the list does (``search_service._matching``), so a count and the list
it leads to are never answers to two different questions.

Counts are *standard faceting*: a choice's count is the records that match the
query, the level and every **other** filter, plus that value. A filter's own
selection never narrows its own choices, so ticking Occult leaves Arcane's
count where it was and the row does not jump. A choice that would leave none
reads 0 and stays.

The queries are grouped, not one per choice: a choice filter is one ``GROUP BY``
over the kind's records, a multi over a list uses
``jsonb_array_elements_text`` in a lateral join, and the range bounds of every
range filter come back in one row.

:func:`refill_facets` recomputes ``facets`` for the rows whose ``_v`` differs
from their system's browse definition, which is how an install fills the
column after the upgrade and how a changed definition reaches old rows.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import and_, bindparam, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.content_pack import ContentPack
from app.models.game_system import GameSystem
from app.models.reference_entry import ReferenceEntry
from app.models.user import User
from app.reference import browse_defs, search_service

#: Rows read and written per round trip by :func:`refill_facets`.
REFILL_BATCH = 500


def _from_entries(stmt):
    return stmt.select_from(ReferenceEntry).join(
        ContentPack, ContentPack.id == ReferenceEntry.pack_id
    )


async def filters_response(
    db: AsyncSession,
    *,
    system_key: str,
    kind: str,
    selection: browse_defs.Selection,
    q: str | None = None,
    level_min: float | None = None,
    level_max: float | None = None,
    campaign_id: uuid.UUID | None = None,
    user: User | None = None,
    pack_id: uuid.UUID | None = None,
    admin_pack_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """The body of ``ReferenceFiltersResponse`` as a dict."""
    sorts = [
        {"key": s.key, "label": s.label}
        for s in browse_defs.sorts_for(system_key, kind)
    ]
    empty = {"filters": [], "sorts": sorts[:1]}
    declared = browse_defs.filters_for(system_key, kind)
    if not declared:
        return empty

    common = dict(
        system_key=system_key,
        kind=kind,
        campaign_id=campaign_id,
        user=user,
        pack_id=pack_id,
        admin_pack_id=admin_pack_id,
    )
    # The scope: who may see what, in this kind, and nothing else.
    scope = await search_service._matching(
        db, q=None, level_min=None, level_max=None, **common
    )
    if scope is None:
        return empty
    scope_where = and_(*scope[0])
    # The same with the query and the level; each filter adds the others.
    narrowed = await search_service._matching(
        db, q=q, level_min=level_min, level_max=level_max, **common
    )
    narrowed_where = list(narrowed[0]) if narrowed else []

    def others(key: str):
        return and_(
            *narrowed_where, *search_service.facet_conditions(selection, exclude=key)
        )

    # Which facets any visible record has, ignoring every filter.
    keys = (
        func.jsonb_object_keys(ReferenceEntry.facets)
        .table_valued("key")
        .render_derived()
        .lateral()
    )
    present = {
        row[0]
        for row in (
            await db.execute(
                _from_entries(select(keys.c.key).distinct())
                .join(keys, true())
                .where(scope_where)
            )
        ).all()
    }

    # The bounds of every range filter, and of the level column, in one row.
    ranges = [f for f in declared if f.type == "range" and f.key in present]
    bounds_cols: list[Any] = [
        func.min(ReferenceEntry.level),
        func.max(ReferenceEntry.level),
    ]
    for flt in ranges:
        number = search_service.facet_number(flt.key)
        bounds_cols += [func.min(number), func.max(number)]
    bounds = (
        await db.execute(_from_entries(select(*bounds_cols)).where(scope_where))
    ).one()
    level_present = bounds[0] is not None

    out: list[dict[str, Any]] = []
    range_at = {f.key: 2 + 2 * i for i, f in enumerate(ranges)}
    for flt in declared:
        if flt.key not in present:
            continue
        item: dict[str, Any] = {
            "key": flt.key,
            "label": flt.label,
            "type": flt.type,
            "unit": flt.unit,
            "replaces": flt.replaces,
            "choices": None,
            "range": None,
            "count": None,
        }
        if flt.type == "range":
            at = range_at[flt.key]
            item["range"] = {
                "min": browse_defs.display(flt, bounds[at]),
                "max": browse_defs.display(flt, bounds[at + 1]),
            }
        elif flt.type == "flag":
            item["count"] = int(
                await db.scalar(
                    _from_entries(select(func.count())).where(
                        others(flt.key), ReferenceEntry.facets.contains({flt.key: True})
                    )
                )
                or 0
            )
        else:
            item["choices"] = await _choices(db, flt, scope_where, others(flt.key))
        out.append(item)

    kept_sorts = [
        s
        for s in sorts
        if s["key"] == browse_defs.NAME_SORT
        or (s["key"] == "level" and level_present)
        or s["key"] in present
    ]
    return {"filters": out, "sorts": kept_sorts}


async def _choices(
    db: AsyncSession, flt: browse_defs.FilterDef, scope_where, others
) -> list[dict[str, Any]]:
    """Every value of a choice or multi filter with its count."""
    if flt.type == "multi":
        elements = (
            func.jsonb_array_elements_text(ReferenceEntry.facets[flt.key])
            .table_valued("value")
            .render_derived()
            .lateral()
        )
        value = elements.c.value
        inner = (
            _from_entries(select(value.label("v"), others.label("m")))
            .join(elements, true())
            .where(scope_where)
            .subquery()
        )
    else:
        value = ReferenceEntry.facets[flt.key].astext
        inner = (
            _from_entries(select(value.label("v"), others.label("m")))
            .where(scope_where)
            .subquery()
        )
    rows = (
        await db.execute(
            select(inner.c.v, func.count().filter(inner.c.m))
            .where(inner.c.v.is_not(None))
            .group_by(inner.c.v)
        )
    ).all()
    counts = {str(v): int(n) for v, n in rows}

    declared = flt.choice_values()
    seen = {v for v, _ in declared}
    ordered = [(v, label) for v, label in declared]
    extra = sorted((v for v in counts if v not in seen), key=lambda v: (-counts[v], v))
    if declared:
        ordered += [(v, flt.label_of(v)) for v in extra]
    else:
        ordered = [(v, flt.label_of(v)) for v in extra]
    return [
        {"value": v, "label": label, "count": counts.get(v, 0)} for v, label in ordered
    ]


async def refill_facets(
    db: AsyncSession, system_key: str | None = None
) -> dict[str, int]:
    """Recompute ``facets`` where ``_v`` is not the system's definition version.

    Idempotent, and cheap when nothing is stale (one indexed-free scan of
    ``facets->>'_v'`` per system with a definition). Does not commit: the
    caller does. Returns ``{"checked_systems": n, "refilled": rows}``.
    """
    systems = (
        await db.execute(select(GameSystem.id, GameSystem.key))
        if system_key is None
        else await db.execute(
            select(GameSystem.id, GameSystem.key).where(GameSystem.key == system_key)
        )
    ).all()
    table = ReferenceEntry.__table__
    update = (
        table.update()
        .where(table.c.id == bindparam("b_id"))
        .values(facets=bindparam("b_facets"), updated_at=table.c.updated_at)
    )
    refilled = 0
    checked = 0
    for system_id, key in systems:
        definition = browse_defs.definition_for(key)
        if definition is None:
            continue
        checked += 1
        version = str(definition.version)
        stale = and_(
            ReferenceEntry.system_id == system_id,
            ReferenceEntry.facets["_v"].astext.is_distinct_from(version),
        )
        while True:
            rows = (
                await db.execute(
                    select(
                        ReferenceEntry.id,
                        ReferenceEntry.kind,
                        ReferenceEntry.level,
                        ReferenceEntry.traits,
                        ReferenceEntry.fields,
                        ReferenceEntry.stats,
                        ReferenceEntry.extra,
                    )
                    .where(stale)
                    .order_by(ReferenceEntry.id)
                    .limit(REFILL_BATCH)
                )
            ).all()
            if not rows:
                break
            await db.execute(
                update,
                [
                    {
                        "b_id": row.id,
                        "b_facets": browse_defs.facets_for(definition, row.kind, row),
                    }
                    for row in rows
                ],
            )
            refilled += len(rows)
    await db.flush()
    return {"checked_systems": checked, "refilled": refilled}
