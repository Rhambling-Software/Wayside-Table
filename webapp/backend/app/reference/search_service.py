"""Searching imported reference content (#553 §5).

Two rules do most of the work here, and both are about trust rather than
relevance.

**What a caller may see** is decided by the pack, not the record: active
instance packs for the game system are visible to everyone, and a campaign's
own active packs are visible to that campaign's members. A disabled pack
vanishes from results entirely and immediately — that is the property #555
depends on, because "we have taken it down" has to mean it stopped being
findable, not that a flag changed. Records marked ``gm`` are shown only to the
GM of the campaign in whose context the search was made. With no campaign in
hand (the rules library, #1241) they are shown to an admin and to anyone who is
a GM of a live campaign of that record's game system, and to nobody else
(D306); see :func:`library_gm`. An admin browsing one pack (``admin_pack_id``)
sees it whole: any status, any scope, GM records included.

**Which result comes first** is the name match, then full-text rank, then
name. Typing "gloom" should offer *Gloomfen Warden* before a creature whose
lore paragraph happens to mention gloom, however well that paragraph ranks: the
overwhelmingly common use is "I know what it is called". The name match has
tiers — the record called exactly that, then a name that starts with it, then a
name with a word that starts with it — and they are ``app.services.search_rank``'s,
the one rule every search in the app follows (#1020), not this module's own.

The one structural exception is a campaign pack that redefines something an
instance pack already has. Those two records are kept adjacent and the
campaign's is put first, whatever their individual ranks, because they are
answers to the same question and a GM's own version of a monster is the one
they meant. Both are returned rather than one replacing the other — the source
is on every row, and silently hiding an instance record would make "why can't I
find it" unanswerable.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import (
    Float,
    Integer,
    Numeric,
    and_,
    case,
    cast,
    func,
    literal,
    or_,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import CampaignMember, MemberRole
from app.models.content_pack import ContentPack
from app.models.game_system import GameSystem
from app.models.reference_entry import ReferenceEntry
from app.models.user import User
from app.reference import browse_defs
from app.services import search_rank

DEFAULT_LIMIT = 20
MAX_LIMIT = 100
#: How many matches are read to be ranked before the limit cuts them. A whole
#: bestiary can match a common word, and a search is run on every pause in
#: somebody's typing; the SQL's own order leads with the name matches, so the
#: rows this leaves out are text matches past the five-hundredth.
CANDIDATES = 500


async def resolve_system(db: AsyncSession, system_key: str) -> GameSystem | None:
    """Return the active game system with *system_key*, or None."""
    from app.services import game_system_service

    await game_system_service.ensure_builtin_systems(db)
    return (
        await db.execute(
            select(GameSystem).where(
                GameSystem.key == system_key.strip().lower(),
                GameSystem.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()


async def campaign_standing(
    db: AsyncSession, campaign_id: uuid.UUID | None, user: User | None
) -> tuple[bool, bool]:
    """Return ``(is_member, is_gm)`` for *user* in *campaign_id*."""
    if campaign_id is None or user is None:
        return False, False
    role = await db.scalar(
        select(CampaignMember.role).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user.id,
        )
    )
    if role is None:
        return False, False
    return True, role == MemberRole.gm


async def server_packs_gm(
    db: AsyncSession,
    campaign_id: uuid.UUID | None,
    user: User | None,
    system_id: uuid.UUID,
    *,
    runs_campaign: bool,
) -> bool:
    """May *user* read the GM-only records the server's own packs hold for
    *system_id*?

    Running a campaign (*runs_campaign*) opens them for the system it plays. For
    any other system, and outside a campaign, :func:`library_gm` decides (D306).
    Someone who plays in the campaign gets none of them there.
    """
    from app.models.campaign import Campaign

    if campaign_id is not None:
        if not runs_campaign:
            return False
        plays = await db.scalar(
            select(Campaign.game_system_id).where(Campaign.id == campaign_id)
        )
        if plays == system_id:
            return True
    return await library_gm(db, user, system_id)


async def library_gm(db: AsyncSession, user: User | None, system_id: uuid.UUID) -> bool:
    """May *user* see GM-only records of *system_id* outside a campaign? (D306)

    An admin, or a GM of at least one live (not trashed) campaign that plays
    this game system.
    """
    if user is None:
        return False
    if user.is_admin:
        return True
    from app.models.campaign import Campaign

    found = await db.scalar(
        select(CampaignMember.user_id)
        .join(Campaign, Campaign.id == CampaignMember.campaign_id)
        .where(
            CampaignMember.user_id == user.id,
            CampaignMember.role == MemberRole.gm,
            Campaign.deleted_at.is_(None),
            Campaign.game_system_id == system_id,
        )
        .limit(1)
    )
    return found is not None


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def facet_number(key: str):
    """A range facet as a number, for comparing and sorting. The key is bound
    as a parameter, never spliced into the SQL."""
    return cast(ReferenceEntry.facets[key].astext, Numeric)


def facet_conditions(
    selection: browse_defs.Selection | None, exclude: str | None = None
) -> list[Any]:
    """The ``WHERE`` terms of a request's filters (#1242), leaving out the
    filter *exclude* (standard faceting: a filter's own choices are counted
    without its own selection, D311).

    Multi: a record having any of the values (``facets @> {"k": [v]}``, OR-ed).
    Choice: any of the values. Flag: true. Range: between, in stored units.
    """
    if selection is None:
        return []
    out: list[Any] = []
    for chosen in selection.filters:
        flt = chosen.filter
        if flt.key == exclude:
            continue
        if flt.type == "multi":
            out.append(
                or_(
                    *(
                        ReferenceEntry.facets.contains({flt.key: [v]})
                        for v in chosen.values
                    )
                )
            )
        elif flt.type == "choice":
            out.append(
                or_(
                    *(
                        ReferenceEntry.facets.contains({flt.key: v})
                        for v in chosen.values
                    )
                )
            )
        elif flt.type == "flag":
            out.append(ReferenceEntry.facets.contains({flt.key: True}))
        else:
            number = facet_number(flt.key)
            if chosen.lo is not None:
                out.append(number >= chosen.lo)
            if chosen.hi is not None:
                out.append(number <= chosen.hi)
    return out


def sort_expression(selection: browse_defs.Selection | None):
    """The numeric column a non-A-Z sort orders by, or None."""
    if selection is None or selection.sort == browse_defs.NAME_SORT:
        return None
    if selection.sort == "level":
        return ReferenceEntry.level
    return facet_number(selection.sort)


async def _matching(
    db: AsyncSession,
    *,
    system_key: str,
    q: str | None,
    kind: str | None,
    level_min: float | None,
    level_max: float | None,
    campaign_id: uuid.UUID | None,
    user: User | None,
    extra: Sequence[Any] = (),
    pack_id: uuid.UUID | None = None,
    admin_pack_id: uuid.UUID | None = None,
    selection: browse_defs.Selection | None = None,
):
    """What *user* may see that matches: the ``WHERE`` that :func:`search` and
    :func:`count` both run, so the number and the list are never answers to
    two different questions. ``None`` when the game system is not one we have.

    With *admin_pack_id* the caller is an administrator browsing that one pack:
    the pack's own system, any status, any scope, GM records included.

    Returns ``(conditions, rank, prefix_rank, query_text)``.
    """
    admin_pack: ContentPack | None = None
    if admin_pack_id is not None:
        admin_pack = await db.get(ContentPack, admin_pack_id)
        if admin_pack is None:
            return None
        system_id = admin_pack.system_id
        is_member = runs_campaign = reads_gm = False
    else:
        system = await resolve_system(db, system_key)
        if system is None:
            return None
        system_id = system.id
        is_member, runs_campaign = await campaign_standing(db, campaign_id, user)
        reads_gm = await server_packs_gm(
            db, campaign_id, user, system.id, runs_campaign=runs_campaign
        )

    pack_visible = [ContentPack.scope == "instance"]
    if campaign_id is not None and is_member:
        pack_visible.append(
            and_(
                ContentPack.scope == "campaign",
                ContentPack.campaign_id == campaign_id,
            )
        )

    query_text = " ".join((q or "").split())
    if query_text:
        ts_query = func.websearch_to_tsquery("english", query_text)
        rank = func.ts_rank_cd(ReferenceEntry.search_vector, ts_query)
        escaped = _escape_like(query_text.lower())
        prefix = func.lower(ReferenceEntry.name).like(escaped + "%", escape="\\")
        # "ward" finds Gloomfen Warden: a word of the name starts with it.
        word = func.lower(ReferenceEntry.name).like("% " + escaped + "%", escape="\\")
        prefix_rank = case((prefix, 0), (word, 1), else_=2)
        text_filter = or_(prefix, word, ReferenceEntry.search_vector.op("@@")(ts_query))
    else:
        rank = literal(0.0)
        prefix_rank = literal(0)
        text_filter = literal(True)

    if admin_pack is not None:
        conditions = [
            ReferenceEntry.pack_id == admin_pack.id,
            ReferenceEntry.system_id == system_id,
            text_filter,
        ]
    else:
        conditions = [
            ContentPack.status == "active",
            ReferenceEntry.system_id == system_id,
            or_(*pack_visible),
            text_filter,
        ]
        # A campaign's own packs open to whoever runs it; the server's packs
        # follow the game system (#1737).
        if not reads_gm:
            open_to = [ReferenceEntry.visibility == "members"]
            if runs_campaign:
                open_to.append(ContentPack.scope == "campaign")
            conditions.append(or_(*open_to))
    if kind:
        conditions.append(ReferenceEntry.kind == kind)
    if level_min is not None:
        conditions.append(ReferenceEntry.level >= level_min)
    if level_max is not None:
        conditions.append(ReferenceEntry.level <= level_max)
    if pack_id is not None:
        conditions.append(ReferenceEntry.pack_id == pack_id)
    conditions.extend(extra)
    conditions.extend(facet_conditions(selection))
    return conditions, rank, prefix_rank, query_text


async def count(
    db: AsyncSession,
    *,
    system_key: str,
    q: str | None = None,
    kind: str | None = None,
    level_min: float | None = None,
    level_max: float | None = None,
    campaign_id: uuid.UUID | None = None,
    user: User | None = None,
    pack_id: uuid.UUID | None = None,
    admin_pack_id: uuid.UUID | None = None,
    selection: browse_defs.Selection | None = None,
    extra: Sequence[Any] = (),
) -> int:
    """How many records :func:`search` would return if nothing cut it (#1033).

    A list cut at its limit cannot say how long it would have been, and "the
    first 200 of 340" needs the 340. Same visibility, same match.
    """
    matching = await _matching(
        db,
        system_key=system_key,
        q=q,
        kind=kind,
        level_min=level_min,
        level_max=level_max,
        campaign_id=campaign_id,
        user=user,
        pack_id=pack_id,
        admin_pack_id=admin_pack_id,
        selection=selection,
        extra=extra,
    )
    if matching is None:
        return 0
    conditions = matching[0]
    total = await db.scalar(
        select(func.count())
        .select_from(ReferenceEntry)
        .join(ContentPack, ContentPack.id == ReferenceEntry.pack_id)
        .where(and_(*conditions))
    )
    return int(total or 0)


async def _edition_rank(
    db: AsyncSession, system_key: str, campaign_id: uuid.UUID | None
):
    """D371: inside a group, the campaign's D&D rules edition comes first.

    The 2024 and 2014 SRD starters both carry a ``tallowwood-club``; for a 5e
    campaign the one from its own edition (``extra.document_key``) leads the
    group. Anywhere else, and for every other system, it orders nothing.
    """
    if system_key != "dnd5e" or campaign_id is None:
        return literal(0, Integer)
    from app.models.campaign import Campaign
    from app.reference import editions

    rules = await db.scalar(
        select(Campaign.dnd5e_rules).where(Campaign.id == campaign_id)
    )
    document = editions.EDITION_DOCUMENTS.get(rules or "", "srd-2024")
    return case((ReferenceEntry.extra["document_key"].astext == document, 0), else_=1)


async def search(
    db: AsyncSession,
    *,
    system_key: str,
    q: str | None = None,
    kind: str | None = None,
    level_min: float | None = None,
    level_max: float | None = None,
    campaign_id: uuid.UUID | None = None,
    user: User | None = None,
    limit: int = DEFAULT_LIMIT,
    ceiling: int = MAX_LIMIT,
    extra: Sequence[Any] = (),
    offset: int = 0,
    pack_id: uuid.UUID | None = None,
    uncapped_offset: bool = False,
    admin_pack_id: uuid.UUID | None = None,
    selection: browse_defs.Selection | None = None,
) -> list[dict]:
    """Return matching reference entries, best first. See the module docstring.

    *ceiling* is the most *limit* may ask for: :data:`MAX_LIMIT` unless the
    caller says otherwise — the campaign search's results page lists every
    match up to a bound of its own (#1033) — and never past
    :data:`CANDIDATES`, which is all that is read to be ranked. *uncapped_offset*
    lifts the cap on *offset* for a no-query read (browsing, #1240), where the
    SQL's own offset reaches every record. *offset* pages
    on: a caller that filters what comes back asks for the next page until it
    has enough or a page comes back short. With a query the ranked candidates
    (at most :data:`CANDIDATES`) are read once and *offset* only slices them.
    """
    matching = await _matching(
        db,
        system_key=system_key,
        q=q,
        kind=kind,
        level_min=level_min,
        level_max=level_max,
        campaign_id=campaign_id,
        user=user,
        extra=extra,
        pack_id=pack_id,
        admin_pack_id=admin_pack_id,
        selection=selection,
    )
    if matching is None:
        return []
    conditions, rank, prefix_rank, query_text = matching
    sort_by = sort_expression(selection)
    edition_rank = await _edition_rank(db, system_key, campaign_id)
    offset = max(0, int(offset or 0))
    if query_text or not uncapped_offset:
        offset = min(offset, CANDIDATES)
    ceiling = max(1, min(int(ceiling or MAX_LIMIT), CANDIDATES))
    limit = max(1, min(int(limit or DEFAULT_LIMIT), ceiling))

    base = (
        select(
            ReferenceEntry.id.label("id"),
            ReferenceEntry.kind.label("kind"),
            ReferenceEntry.slug.label("slug"),
            ReferenceEntry.name.label("name"),
            ReferenceEntry.level.label("level"),
            ReferenceEntry.traits.label("traits"),
            ReferenceEntry.summary.label("summary"),
            ReferenceEntry.visibility.label("visibility"),
            (ReferenceEntry.stats.is_not(None)).label("has_stats"),
            ContentPack.id.label("pack_id"),
            ContentPack.name.label("pack_name"),
            ContentPack.publisher.label("publisher"),
            ContentPack.licence.label("licence"),
            ReferenceEntry.licence.label("own_licence"),
            ContentPack.scope.label("scope"),
            cast(prefix_rank, Integer).label("prefix_rank"),
            cast(rank, Float).label("rank"),
            case((ContentPack.scope == "campaign", 0), else_=1).label("scope_rank"),
            edition_rank.label("edition_rank"),
            (sort_by if sort_by is not None else literal(None, Numeric)).label(
                "sort_value"
            ),
        )
        .join(ContentPack, ContentPack.id == ReferenceEntry.pack_id)
        .where(and_(*conditions))
        .subquery()
    )

    # A campaign pack's version of a slug and the instance pack's version are
    # answers to the same question, so they are ranked as a group and kept
    # together; inside the group the campaign's comes first.
    group = select(
        base,
        func.min(base.c.prefix_rank)
        .over(partition_by=(base.c.kind, base.c.slug))
        .label("group_prefix"),
        func.max(base.c.rank)
        .over(partition_by=(base.c.kind, base.c.slug))
        .label("group_rank"),
        func.min(base.c.name)
        .over(partition_by=(base.c.kind, base.c.slug))
        .label("group_name"),
    ).subquery()

    # The name tiebreak is on the *group's* name, not the row's. Ordering by
    # the row's name would split a group whenever the campaign's version were
    # titled differently from the instance's — "Gloomfen Warden (our table)"
    # sorts after "Gloomfen Warden" — which is precisely the case the grouping
    # exists to handle.
    #
    # With a query, this order is the one *inside* a tier: which tier a record
    # is in is ``search_rank``'s to say (#1020), the same rule the wiki's
    # search follows, and it is applied below, before the limit. The SQL only
    # has to hand it enough rows that the limit can't have dropped a name
    # match, so it leads with the two name matches it can see for itself.
    #
    # A sort other than A-Z (#1242, D313) leads the order when there is no
    # query: the facet as a number, records without it last, then the A-Z
    # tail below. With a query the best candidates are chosen by relevance as
    # before and re-ordered by the sort afterwards, so a sort never pushes the
    # name matches out of the candidates.
    lead = (
        [group.c.sort_value.asc().nulls_last()]
        if sort_by is not None and not query_text
        else []
    )
    rows = (
        await db.execute(
            select(group)
            .order_by(
                *lead,
                group.c.group_prefix.asc(),
                group.c.group_rank.desc(),
                group.c.group_name.asc(),
                group.c.kind.asc(),
                group.c.slug.asc(),
                group.c.scope_rank.asc(),
                group.c.edition_rank.asc(),
                group.c.name.asc(),
                group.c.id.asc(),
            )
            .offset(0 if query_text else offset)
            .limit(CANDIDATES if query_text else limit)
        )
    ).all()
    if query_text:
        rows = search_rank.rank(
            rows,
            query_text,
            name=lambda row: row.name,
            group=lambda row: (row.kind, row.slug),
        )
        if sort_by is not None:
            rows = sorted(
                rows,
                key=lambda row: (
                    row.sort_value is None,
                    row.sort_value if row.sort_value is not None else 0,
                    row.name.lower(),
                ),
            )
        rows = rows[offset : offset + limit]

    return [
        {
            "id": row.id,
            "kind": row.kind,
            "slug": row.slug,
            "name": row.name,
            "level": float(row.level) if row.level is not None else None,
            "traits": row.traits or [],
            "summary": row.summary,
            "visibility": row.visibility,
            "has_stats": bool(row.has_stats),
            "source": {
                "pack_id": row.pack_id,
                "pack_name": row.pack_name,
                "publisher": row.publisher,
                "licence": row.own_licence or row.licence or {},
                "scope": row.scope,
            },
        }
        for row in rows
    ]


async def get_entry(
    db: AsyncSession,
    entry_id: uuid.UUID,
    *,
    user: User | None,
    campaign_id: uuid.UUID | None = None,
    admin_pack_id: uuid.UUID | None = None,
) -> dict | None:
    """Return one full record if *user* may see it, else None.

    With *admin_pack_id* only a record of that pack is returned, whatever its
    status, scope or visibility; the caller has already checked for an admin.

    Visibility is decided the same way as :func:`search`, with one addition: a
    ``gm`` record in a *campaign* pack is visible to that pack's own campaign
    GM without the caller having to name the campaign, because the record's
    pack already does.

    ``extra`` is what the source said that Wayside Table does not show, kept for
    export, so only someone who may see the pack's GM-only records gets it. The
    same goes for ``source_ref``'s ``path``: for a fetched pack that is the end
    of the address it came from.
    """
    row = (
        await db.execute(
            select(ReferenceEntry, ContentPack)
            .join(ContentPack, ContentPack.id == ReferenceEntry.pack_id)
            .where(ReferenceEntry.id == entry_id)
        )
    ).first()
    if row is None:
        return None
    entry, pack = row
    if admin_pack_id is not None:
        if pack.id != admin_pack_id:
            return None
        is_gm = True
    elif pack.status != "active":
        return None
    elif pack.scope == "campaign":
        is_member, is_gm = await campaign_standing(db, pack.campaign_id, user)
        if not is_member:
            return None
    else:
        _member, runs_campaign = await campaign_standing(db, campaign_id, user)
        is_gm = await server_packs_gm(
            db, campaign_id, user, entry.system_id, runs_campaign=runs_campaign
        )

    if entry.visibility == "gm" and not is_gm:
        return None

    source_ref = dict(entry.source_ref or {})
    if not is_gm:
        source_ref.pop("path", None)

    return {
        "id": entry.id,
        "kind": entry.kind,
        "slug": entry.slug,
        "name": entry.name,
        "level": float(entry.level) if entry.level is not None else None,
        "traits": entry.traits or [],
        "summary": entry.summary,
        "body_md": entry.body_md,
        "stats": entry.stats,
        "extra": (entry.extra or {}) if is_gm else {},
        "visibility": entry.visibility,
        "source_ref": source_ref,
        "licence": entry.licence or pack.licence or {},
        "source": {
            "pack_id": pack.id,
            "pack_name": pack.name,
            "publisher": pack.publisher,
            "licence": entry.licence or pack.licence or {},
            "scope": pack.scope,
        },
    }


async def kind_counts(
    db: AsyncSession,
    *,
    system_key: str,
    campaign_id: uuid.UUID | None = None,
    user: User | None = None,
    pack_id: uuid.UUID | None = None,
    admin_pack_id: uuid.UUID | None = None,
) -> list[tuple[str, int, int]]:
    """``(kind, count, gm_only)`` per kind, one grouped query (#1240).

    Same visibility as :func:`search`; ``gm_only`` is the GM-only records among
    the count, which is always 0 for a caller who may not see them.
    """
    matching = await _matching(
        db,
        system_key=system_key,
        q=None,
        kind=None,
        level_min=None,
        level_max=None,
        campaign_id=campaign_id,
        user=user,
        pack_id=pack_id,
        admin_pack_id=admin_pack_id,
    )
    if matching is None:
        return []
    rows = (
        await db.execute(
            select(
                ReferenceEntry.kind,
                func.count(),
                func.count().filter(ReferenceEntry.visibility == "gm"),
            )
            .select_from(ReferenceEntry)
            .join(ContentPack, ContentPack.id == ReferenceEntry.pack_id)
            .where(and_(*matching[0]))
            .group_by(ReferenceEntry.kind)
        )
    ).all()
    return [(r[0], int(r[1]), int(r[2])) for r in rows]


async def visible_packs(
    db: AsyncSession,
    *,
    system_key: str,
    campaign_id: uuid.UUID | None = None,
    user: User | None = None,
) -> list[dict]:
    """The visible active packs with at least one visible record (#1240)."""
    matching = await _matching(
        db,
        system_key=system_key,
        q=None,
        kind=None,
        level_min=None,
        level_max=None,
        campaign_id=campaign_id,
        user=user,
    )
    if matching is None:
        return []
    rows = (
        await db.execute(
            select(ContentPack.id, ContentPack.name, ContentPack.scope)
            .select_from(ReferenceEntry)
            .join(ContentPack, ContentPack.id == ReferenceEntry.pack_id)
            .where(and_(*matching[0]))
            .group_by(ContentPack.id, ContentPack.name, ContentPack.scope)
            .order_by(ContentPack.name.asc(), ContentPack.id.asc())
        )
    ).all()
    return [{"id": r[0], "name": r[1], "scope": r[2]} for r in rows]


async def level_range(
    db: AsyncSession,
    *,
    system_key: str,
    kind: str | None,
    campaign_id: uuid.UUID | None = None,
    user: User | None = None,
    pack_id: uuid.UUID | None = None,
    admin_pack_id: uuid.UUID | None = None,
) -> tuple[float | None, float | None]:
    """Lowest and highest level among the visible records of *kind*, ignoring
    any level filter and any query. ``(None, None)`` with no kind (#1240)."""
    if not kind:
        return None, None
    matching = await _matching(
        db,
        system_key=system_key,
        q=None,
        kind=kind,
        level_min=None,
        level_max=None,
        campaign_id=campaign_id,
        user=user,
        pack_id=pack_id,
        admin_pack_id=admin_pack_id,
    )
    if matching is None:
        return None, None
    row = (
        await db.execute(
            select(func.min(ReferenceEntry.level), func.max(ReferenceEntry.level))
            .select_from(ReferenceEntry)
            .join(ContentPack, ContentPack.id == ReferenceEntry.pack_id)
            .where(and_(*matching[0]))
        )
    ).one()
    lo = float(row[0]) if row[0] is not None else None
    hi = float(row[1]) if row[1] is not None else None
    return lo, hi
