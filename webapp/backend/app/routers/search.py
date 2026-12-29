"""One search box over a whole campaign — ``GET /api/campaigns/{id}/search-all`` (SH-9, #667).

Four sources, one shape. Sessions, the people at the table and their
characters, the wiki, and the rules the campaign has loaded all answer the same
question — "where have I seen this?" — and a person asking it does not know
which of the four holds the answer.

**Permissions are the search, not a filter on it.** Every source is queried
through the same code that serves its own page: the wiki through
``lore_service.list_lore_entries`` with the caller as ``viewer`` (lane 8: the
page's audience and the text rendered for them),
the rules through ``reference.search_service`` with the caller as ``user``. A
search that reimplemented those rules would be the place they drift, and the
direction they drift is always "a player sees a GM's note".

**Matching is ``ILIKE``.** Deliberately simple for this PR: Postgres full-text
is a later improvement, and the sessions table already carries tsvector columns
for it. A campaign's wiki is hundreds of rows, not millions, and the honest
version of "we match substrings" is easier to reason about than a half-tuned
ranking.

**The order inside a kind is the name match first** (#1020): the thing called
what was typed, then a name that starts with it, then a name with a word that
starts with it, then the same three for its other names, then everything that
only mentions it — each of those in the kind's own order (a session's date, a
person's name, the wiki's kinds, the rules' relevance). The rule is written
once, in ``app.services.search_rank``; the wiki and the rules arrive here
already in it, from the same helpers their own pages use, and the sessions and
the people are put in it below. It is applied to what the reader may see, by
the names they know, and before the per-kind cap.

**Transcripts are opt-in and GM-only** (``transcripts=1``). A transcript is the
one place at the table where somebody says something they did not write down on
purpose, so it is never searched unless asked for, and never by a player.
"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import defer
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_campaign_member
from app.auth.limits import SEARCHES
from app.database import get_db
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.game_system import GameSystem
from app.models.lore_entry import LoreEntryAlias
from app.models.session import Session
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User
from app.services import (
    lore_service,
    search_rank,
    sheet_projection,
    wiki_audience,
    wiki_links,
    wiki_text,
)
from app.services.audience_service import Roster, load_roster
from app.services.session_label import display_title

router = APIRouter()

SearchKind = Literal["session", "person", "wiki", "rule"]

#: The order results are grouped in, and the order the kinds are searched.
KIND_ORDER: tuple[str, ...] = ("session", "person", "wiki", "rule")

#: Per kind, in the returned list. The counts in ``by_kind`` are the true ones —
#: a person who searched "dragon" wants to know there are forty sessions before
#: they decide to open the sessions page, and a truncated count would tell them
#: there are ten.
PER_KIND_CAP = 10

#: Per kind, when the caller asks for everything (``full=1``, #1033): the
#: results page, which is where "All 14 in Wiki" leads. A bound rather than no
#: limit, because one common word can match most of a long campaign and the
#: page is one response; past it the page says "the first 200 of N", and
#: ``by_kind`` is still the N.
FULL_KIND_CAP = 200

MIN_QUERY = 2
EXCERPT_RADIUS = 48


class SearchItem(BaseModel):
    """One hit, whatever it was found in."""

    id: uuid.UUID
    kind: SearchKind
    title: str
    # "Session 14" (#760, D86) on a session hit; null for every other kind.
    session_number: int | None = None
    line: str
    # A client-side route. Null for a rules entry: the app has no page for
    # one. The client opens it in place instead, from its id (#1033).
    href: str | None = None
    # This hit is only visible because the caller is a GM.
    gm: bool = False
    # This hit came out of a transcript — something somebody said, not wrote.
    spoken: bool = False


class SearchResponse(BaseModel):
    q: str
    items: list[SearchItem] = Field(default_factory=list)
    total: int = 0
    by_kind: dict[str, int] = Field(default_factory=dict)


# ── Text helpers ──────────────────────────────────────────────────────────────


def _excerpt(text: str | None, needle: str) -> str:
    """The first matching phrase, with a little either side.

    Trimmed at whitespace so a hit never starts mid-word, which reads as a
    typo rather than an excerpt.
    """
    if not text:
        return ""
    # Wiki markup comes out before the cut, so no excerpt starts or ends in
    # half a ``[[`` (#1135).
    text = wiki_links.plain_text(text)
    lowered = text.casefold()
    at = lowered.find(needle.casefold())
    if at < 0:
        return text[: EXCERPT_RADIUS * 2].strip()
    start = max(0, at - EXCERPT_RADIUS)
    end = min(len(text), at + len(needle) + EXCERPT_RADIUS)
    fragment = text[start:end].strip()
    if start > 0:
        fragment = fragment.split(" ", 1)[-1] if " " in fragment else fragment
        fragment = "…" + fragment
    if end < len(text):
        fragment = fragment.rsplit(" ", 1)[0] if " " in fragment else fragment
        fragment = fragment + "…"
    return " ".join(fragment.split())


def _lead(text: str | None, *, unless: str | None) -> str:
    """How *text* starts, cut to an excerpt's length: the line under a hit
    that was found by its own name (#1020).

    An excerpt of the name there says the title twice ("Odile Marsh" over
    "npc · Odile Marsh"). What the thing *is* reads better, so the line is
    the start of its text — the text the caller already has for this reader
    — and nothing at all when there is none, or when it would only say
    *unless* (the title) again.
    """
    words = " ".join(wiki_links.plain_text(text).split())
    if not words:
        return ""
    limit = EXCERPT_RADIUS * 2
    lead = words
    if len(words) > limit:
        cut = words[:limit]
        lead = (cut.rsplit(" ", 1)[0] if " " in cut else cut) + "…"
    said = search_rank.fold(lead.rstrip("…").strip(" .!?:;,"))
    if said == search_rank.fold((unless or "").strip(" .!?:;,")):
        return ""
    return lead


def _matches(needle: str, *parts: str | None) -> bool:
    """Folded as the wiki's own search folds (case, accents, spacing), so
    this never disagrees with it about whether a page matched."""
    folded = search_rank.fold(needle)
    return any(folded in search_rank.fold(part) for part in parts)


def _session_date(session: Session) -> str:
    when = session.confirmed_time
    if when is None:
        return "No date yet"
    return when.date().isoformat()


def _timestamp(seconds: float) -> str:
    total = int(seconds)
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _join(*parts: str | None) -> str:
    return " · ".join(part for part in parts if part)


def _rule_kind_text(kind: str | None, level: float | None) -> str | None:
    """A rule's kind, with its level when it has one — "creature 2", not
    "creature" (the owner's "add the level everywhere", lane 5, #731).

    Matches what the shelf card itself says (``cardKinds.js``'s ``kindOf``),
    so a Find hit reads the same word as the card it opens into. 0 and −1 are
    real levels, so only a missing one is left off.
    """
    if not kind or level is None:
        return kind
    return f"{kind} {level:g}"


# ── The sources ───────────────────────────────────────────────────────────────


async def _sessions(
    db: AsyncSession, campaign_id: uuid.UUID, q: str
) -> list[SearchItem]:
    rows = await db.execute(
        select(Session)
        .where(
            Session.campaign_id == campaign_id,
            or_(
                Session.title.icontains(q, autoescape=True),
                Session.summary.icontains(q, autoescape=True),
            ),
        )
        .options(defer(Session.transcript))
        .order_by(Session.confirmed_time.desc().nullslast(), Session.created_at.desc())
    )
    items: list[SearchItem] = []
    # A session called what was typed, before the ones that mention it.
    sessions = search_rank.rank(
        rows.scalars().all(), q, name=lambda session: session.title
    )
    for session in sessions:
        # Found by its title: the line says how the summary starts rather
        # than the title again.
        phrase = (
            _lead(session.summary, unless=session.title)
            if _matches(q, session.title)
            else _excerpt(session.summary, q)
        )
        items.append(
            SearchItem(
                id=session.id,
                kind="session",
                title=display_title(session),
                session_number=session.number,
                line=_join(_session_date(session), phrase),
                href=f"/sessions/{session.id}",
            )
        )
    return items


async def _spoken(db: AsyncSession, campaign_id: uuid.UUID, q: str) -> list[SearchItem]:
    """Transcript hits. GM-only, and only when asked for.

    Never from a transcript in the bin (#680): its lines are still stored,
    so that a restore is whole, and must not be found meanwhile.
    """
    rows = await db.execute(
        select(TranscriptSegment, Session)
        .join(Session, Session.id == TranscriptSegment.session_id)
        # One row per matching line: not the whole transcript on each.
        .options(defer(Session.transcript), defer(Session.summary))
        .where(
            Session.campaign_id == campaign_id,
            Session.transcript_trashed_at.is_(None),
            TranscriptSegment.text.icontains(q, autoescape=True),
        )
        .order_by(Session.confirmed_time.desc().nullslast(), TranscriptSegment.seq)
    )
    items: list[SearchItem] = []
    for segment, session in rows.all():
        items.append(
            SearchItem(
                id=session.id,
                kind="session",
                title=display_title(session),
                session_number=session.number,
                line=_join(
                    _excerpt(segment.text, q),
                    segment.speaker_label,
                    _timestamp(segment.start_seconds),
                ),
                href=f"/sessions/{session.id}#t={int(segment.start_seconds)}",
                gm=True,
                spoken=True,
            )
        )
    return items


async def _people(
    db: AsyncSession, campaign_id: uuid.UUID, q: str, roster: Roster, user: User
) -> list[SearchItem]:
    """Members and their characters, matched on any name either goes by.

    A character's page lends its aliases and its link only when the reader
    may see that page (lane 8).
    """
    rows = await db.execute(
        select(CampaignMember, User)
        .join(User, User.id == CampaignMember.user_id)
        .where(CampaignMember.campaign_id == campaign_id)
        .order_by(User.display_name)
    )
    members = rows.all()

    entry_ids = {
        character.lore_entry_id
        for member, _user in members
        for character in member.characters
        if character.lore_entry_id
    }
    entry_ids = await wiki_audience.visible_page_ids(
        db, roster.viewer(user.id), entry_ids
    )
    aliases: dict[uuid.UUID, list[str]] = {}
    if entry_ids:
        viewer = roster.viewer(user.id)
        alias_rows = await db.execute(
            select(LoreEntryAlias).where(LoreEntryAlias.lore_entry_id.in_(entry_ids))
        )
        for row in alias_rows.scalars():
            # A former name is found only by who may read it (#1377).
            if wiki_audience.alias_visible(viewer, row, None):
                aliases.setdefault(row.lore_entry_id, []).append(row.alias)

    items: list[SearchItem] = []
    # Every name each hit goes by, for the ranking: its title is the one
    # shown, the rest count as its aliases.
    known_as: dict[uuid.UUID, tuple[str, list[str]]] = {}
    for member, user in members:
        person_name = user.effective_display_name
        matched_character: CampaignCharacter | None = None
        hit = _matches(q, person_name, user.pronouns)
        for character in member.characters:
            heard = " ".join(character.heard_as or [])
            known = " ".join(aliases.get(character.lore_entry_id, []))
            if _matches(q, character.name, heard, known):
                matched_character = character
                hit = True
                break
        if not hit:
            continue
        character = matched_character or next(
            (c for c in member.characters if c.is_active), None
        )
        if character is not None:
            title = matched_character.name if matched_character else person_name
            line = _join(character.name, character.pronouns, f"played by {person_name}")
            href = (
                f"/campaigns/{campaign_id}/wiki/{character.lore_entry_id}"
                if character.lore_entry_id in entry_ids
                else f"/campaigns/{campaign_id}"
            )
        else:
            title = person_name
            line = _join(
                user.pronouns,
                "GM" if member.role == MemberRole.gm else "Player",
            )
            href = f"/campaigns/{campaign_id}"
        items.append(
            SearchItem(id=user.id, kind="person", title=title, line=line, href=href)
        )
        others = [person_name]
        if matched_character is not None:
            others += [
                *(matched_character.heard_as or []),
                *aliases.get(matched_character.lore_entry_id, []),
            ]
        known_as[user.id] = (title, others)
    return search_rank.rank(
        items,
        q,
        name=lambda item: known_as[item.id][0],
        aliases=lambda item: known_as[item.id][1],
    )


async def _wiki(
    db: AsyncSession, campaign_id: uuid.UUID, q: str, user: User, roster: Roster
) -> list[SearchItem]:
    """The wiki, searched through the same helper its own page uses: only
    pages the reader may see, and in each only the text rendered for them
    (lane 8) — a player can't find a page by a word in a GM's block, and
    the excerpt is cut from what they can read."""
    viewer = roster.viewer(user.id)
    is_gm = viewer.is_gm
    entries = await lore_service.list_lore_entries(
        db, campaign_id, search=q, viewer=viewer, roster=roster
    )
    items: list[SearchItem] = []
    for entry in entries:
        # An unidentified item is found, and named, by what the party calls it
        # (lane 8 PR 3, IS-122): never by its true name or its aliases.
        title = wiki_audience.title_for(entry, viewer)
        # What everyone could match by: a former name is not one (#1377);
        # ``list_lore_entries`` already matched it for who may read it.
        public_alias_text = " ".join(
            alias.alias for alias in entry.aliases if alias.kind == "alias"
        )
        readable = wiki_text.strip_markers(wiki_audience.render(entry, viewer, roster))
        # What everyone at the table could have matched: a GM's hit anywhere
        # else (a block, a narrower page) is marked as theirs.
        public_hit = wiki_audience.page_audience(entry).kind == "table" and _matches(
            q,
            wiki_audience.table_title(entry),
            wiki_audience.table_text(entry),
            "" if wiki_audience.is_unidentified(entry) else public_alias_text,
        )
        # A page found by its own name says how its text starts, not its
        # name a second time (#1020). ``readable`` is the text rendered for
        # this reader, the same the excerpt is cut from: a player's line
        # never comes from a GM's block, and an unidentified item's is under
        # the party's name for it. No text, no line.
        phrase = (
            _lead(readable, unless=title)
            if _matches(q, title)
            else _excerpt(readable, q)
        )
        # "NPC · has a block" (lane 11 PR 12, IS-422): Find says which pages
        # the table card will draw a block for — the GMs', whose block it is.
        block = (
            "has a block"
            if is_gm
            and sheet_projection.is_projection(entry.stats)
            and entry.stats.get("entity_kind") == "creature"
            else None
        )
        items.append(
            SearchItem(
                id=entry.id,
                kind="wiki",
                title=title,
                line=_join(entry.entry_type.value.replace("_", " "), block, phrase),
                href=f"/campaigns/{campaign_id}/wiki/{entry.id}",
                # The entry is visible to everyone; this *hit* is not, because
                # the words matched sit in material only a GM can read.
                gm=is_gm and not public_hit,
            )
        )
    return items


async def _rules(
    db: AsyncSession, campaign: Campaign, q: str, user: User, cap: int
) -> tuple[list[SearchItem], int]:
    """Content-pack entries the campaign has loaded, if it has a game system:
    the first *cap* of them, and how many there are.

    Reuses the reference search (#553) rather than querying the tables: pack
    visibility, GM-only records and the campaign-overrides-instance grouping
    all live there, and a second implementation would get one of them wrong.

    The other kinds are read whole and cut by the endpoint; the rules are cut
    by their own search, which is what ranks them. So the count is asked for
    separately, and only when the list came back full — a list shorter than
    its cap is its own count (#1033: "All 37 in Rules" was "10" before).
    """
    if campaign.game_system_id is None:
        return [], 0
    system_key = await db.scalar(
        select(GameSystem.key).where(GameSystem.id == campaign.game_system_id)
    )
    if not system_key:
        return [], 0

    from app.reference import search_service

    results = await search_service.search(
        db,
        system_key=system_key,
        q=q,
        campaign_id=campaign.id,
        user=user,
        limit=cap,
        ceiling=cap,
    )
    total = len(results)
    if total >= cap:
        total = max(
            total,
            await search_service.count(
                db, system_key=system_key, q=q, campaign_id=campaign.id, user=user
            ),
        )
    items = [
        SearchItem(
            id=row["id"],
            kind="rule",
            title=row["name"],
            line=_join(
                _rule_kind_text(row.get("kind"), row.get("level")),
                _excerpt(row.get("summary"), q),
            ),
            href=None,
            gm=row.get("visibility") == "gm",
        )
        for row in results
    ]
    return items, total


# ── The endpoint ──────────────────────────────────────────────────────────────


@router.get(
    "/{campaign_id}/search-all", response_model=SearchResponse, dependencies=[SEARCHES]
)
async def search_campaign(
    campaign_id: uuid.UUID,
    q: str = Query(default="", max_length=200),
    kinds: str | None = Query(
        default=None, description="Comma-separated: session,person,wiki,rule"
    ),
    transcripts: int = Query(default=0, ge=0, le=1),
    full: int = Query(
        default=0,
        ge=0,
        le=1,
        description=(
            "1 for every match of each kind, up to 200 a kind, instead of the "
            "panel's ten; `limit` is then not applied"
        ),
    ),
    limit: int = Query(default=20, ge=1, le=50),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> SearchResponse:
    """Search one campaign. Members only; transcripts GM-only.

    **``full=1`` is the results page's** (#1033). It is the same search — the
    same sources through the same permissions, the same order, the same
    transcript rule — with the per-kind cap lifted from ``PER_KIND_CAP`` to
    ``FULL_KIND_CAP`` and the overall ``limit`` left off, so the panel's list
    is always the start of the page's. ``by_kind`` is the true count either
    way, which is how the page says "the first 200 of 340" when a kind has
    more than the bound.

    **Why ``search-all`` and not ``search``.** ``GET /api/campaigns/{id}/search``
    is taken: it is the session-memory search
    (``campaigns.search_session_memory``), a full-text search over summaries and
    transcripts that returns a bare JSON array. This endpoint supersedes it — its ``session`` kind plus
    ``transcripts=1`` is everything that one does — but the two response shapes
    cannot share a path.

    So the name is transitional: the web app no longer calls the old one, and
    once it is removed this can move to ``/search``.
    """
    query = q.strip()
    if len(query) < MIN_QUERY:
        # CA-095. The shortest true thing to say, and it says what to do next.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Type at least 1 more letter.",
        )

    wanted = KIND_ORDER
    if kinds:
        asked = {k.strip() for k in kinds.split(",") if k.strip()}
        unknown = asked - set(KIND_ORDER)
        if unknown:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"“{sorted(unknown)[0]}” isn't a kind of thing you can search.",
            )
        wanted = tuple(k for k in KIND_ORDER if k in asked)

    is_gm = (
        await db.scalar(
            select(CampaignMember.user_id).where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.user_id == current_user.id,
                CampaignMember.role == MemberRole.gm,
            )
        )
    ) is not None

    if transcripts and not is_gm:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a GM of this campaign can search transcripts.",
        )

    campaign = await db.get(Campaign, campaign_id)

    found: dict[str, list[SearchItem]] = {}
    if "session" in wanted:
        sessions = await _sessions(db, campaign_id, query)
        if transcripts:
            sessions = sessions + await _spoken(db, campaign_id, query)
        found["session"] = sessions
    roster = await load_roster(db, campaign_id)
    if "person" in wanted:
        found["person"] = await _people(db, campaign_id, query, roster, current_user)
    if "wiki" in wanted:
        found["wiki"] = await _wiki(db, campaign_id, query, current_user, roster)
    cap = FULL_KIND_CAP if full else PER_KIND_CAP
    by_kind = {kind: len(rows) for kind, rows in found.items()}
    if "rule" in wanted and campaign is not None:
        found["rule"], by_kind["rule"] = await _rules(
            db, campaign, query, current_user, cap
        )

    items: list[SearchItem] = []
    for kind in KIND_ORDER:
        items.extend(found.get(kind, [])[:cap])
    return SearchResponse(
        q=query,
        items=items if full else items[:limit],
        total=sum(by_kind.values()),
        by_kind=by_kind,
    )
