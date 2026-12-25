"""A campaign's discussions: reading, starting, replying and looking after them.

See :mod:`app.models.discussion` for the tables. **Who can see what is never
decided here**: every read asks :mod:`app.services.audience_service`, and a
post is seen only by a reader inside both its thread's audience and its own
(thread ∩ post).

The rules this module keeps, each in one place:

* **A thread or post the reader can't see is a 404, never a 403**, with the
  same body as one that doesn't exist (:func:`load_thread`, :func:`load_post`),
  so an id says nothing about whether it is real. A 403 is only for something
  the reader *can* see but may not change.
* **What a thread can be about** (:data:`ABOUT_FOR_KIND`): a question or a
  discussion is about a session or an article, or nothing; a rumour is about a
  quest — one of :class:`~app.models.lore_entry.LoreEntry`'s ``quest`` pages
  since lane 8 PR 4 (T6(a) originally meant a ``plot_threads`` row) — or,
  since D196/W10, about nothing yet. A session can be talked about unless it
  is cancelled (T1(a), :data:`NO_TALK_STATUSES`).
* **Anything named for a reader is named at their privilege.** The "on <thing>"
  chip (:func:`_about_view`) is ``None`` when the reader can't see the thing —
  a quest players can't see, a bot's proposal, an article in the trash.
* **Who changes what:**

  - anyone who can see a thread replies to it, unless it is locked (nobody
    does, a GM included);
  - a GM's reply may be a note for fewer people, refused when it would reach
    outside the thread (IS-145, :func:`refusal`);
  - the asker or a GM marks the answer; never the opening post, a note or a
    hidden post;
  - a GM gives a rumour its verdict (which never touches the quest);
  - a GM changes who can see a thread either way; its starter may only widen
    it (:data:`STARTER_MAY_NARROW`);
  - T9(a): a writer edits their own post and a GM edits anyone's
    (:data:`WRITERS_EDIT_OWN_POSTS`), marked "Edited" or "Edited by …", with no
    history; only a GM hides, deletes, locks or deletes a thread.

* **Deleting or hiding the answer reopens the question.**
"""

from __future__ import annotations

import base64
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import (
    DateTime,
    and_,
    delete,
    exists,
    func,
    literal,
    or_,
    select,
    true,
    tuple_,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models.campaign import Campaign
from app.models.discussion import (
    KIND_DISCUSSION,
    KIND_QUESTION,
    KIND_RUMOUR,
    VERDICT_CONFIRMED,
    DiscussionAudiencePerson,
    DiscussionFollow,
    DiscussionPost,
    DiscussionRead,
    DiscussionThread,
    utcnow,
)
from app.models.lore_entry import LoreEntry, LoreType
from app.models.session import Session, SessionStatus
from app.models.user import User
from app.schemas.discussion import (
    AboutIn,
    CanonIn,
    PostCreate,
    ThreadCreate,
    ThreadUpdate,
)
from app.services import audience_service as aud
from app.services import discussion_telling as telling
from app.services import safety_service, wiki_text
from app.services.audience_service import (
    AUDIENCE_MINE,
    AUDIENCE_TABLE,
    Audience,
    AudienceError,
    AudienceIn,
    Roster,
    Viewer,
)

# ── The rules, each a constant (the owner's T answers) ───────────────────────

#: T1(a): every session can be talked about, except a cancelled one.
NO_TALK_STATUSES = (SessionStatus.cancelled,)
#: T6(a): a rumour is about a quest; the others about a session or an
#: article. ``True`` in the second place means "required". Lane 8 PR 4
#: (D196/W10) drops the rumour's requirement: it may be about no quest yet,
#: and confirming one offers "Make it a quest" (:func:`set_verdict`).
ABOUT_FOR_KIND: dict[str, tuple[tuple[str, ...], bool]] = {
    KIND_QUESTION: (("session", "wiki"), False),
    KIND_DISCUSSION: (("session", "wiki"), False),
    KIND_RUMOUR: (("quest",), False),
}
#: T9(a): a writer may edit their own post (a GM may edit anyone's).
WRITERS_EDIT_OWN_POSTS = True
#: Its starter may widen a thread; only a GM narrows one.
STARTER_MAY_NARROW = False
#: T7(a): what needs **no block** to be made canon — the whole table already
#: reads a plain page. Lane 8 PR 2b (IS-148, D219) lifted the wider
#: restriction this used to hold (narrower answers were refused outright,
#: since the wiki had no audience-scoped blocks yet): every answer may now be
#: made canon, wrapped in the block its own audience needs
#: (:func:`_canon_block_header`).
CANON_AUDIENCES = (AUDIENCE_TABLE,)
#: The picker's defaults, when a new thread names no audience.
DEFAULT_AUDIENCE = {"player": AUDIENCE_MINE, "gm": AUDIENCE_TABLE}

PAGE_SIZE = 50
PAGE_MAX = 100

THREAD_NOT_FOUND = "Thread not found"
POST_NOT_FOUND = "Post not found"
LOCKED = "This thread is locked."

_THREAD_PEOPLE = aud.PeopleTable(DiscussionAudiencePerson, "thread_id")
_POST_PEOPLE = aud.PeopleTable(DiscussionAudiencePerson, "post_id")


class DiscussionError(Exception):
    """Something the caller turns into ``{"detail": …}`` with ``status``."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _not_found(detail: str = THREAD_NOT_FOUND) -> DiscussionError:
    return DiscussionError(404, detail)


def _forbidden(detail: str) -> DiscussionError:
    return DiscussionError(403, detail)


def _invalid(detail: str) -> DiscussionError:
    return DiscussionError(422, detail)


# ── Loading, at the reader's privilege ───────────────────────────────────────


@dataclass
class ThreadContext:
    """A thread, and the reader it was loaded for."""

    thread: DiscussionThread
    audience: Audience
    roster: Roster
    viewer: Viewer

    @property
    def is_gm(self) -> bool:
        return self.viewer.is_gm

    @property
    def is_starter(self) -> bool:
        return self.thread.started_by == self.viewer.user_id


async def _people_rows(
    db: AsyncSession,
    *,
    thread_ids: list[uuid.UUID] = (),
    post_ids: list[uuid.UUID] = (),
) -> list[DiscussionAudiencePerson]:
    clauses = []
    if thread_ids:
        clauses.append(DiscussionAudiencePerson.thread_id.in_(list(thread_ids)))
    if post_ids:
        clauses.append(DiscussionAudiencePerson.post_id.in_(list(post_ids)))
    if not clauses:
        return []
    return list(
        (await db.execute(select(DiscussionAudiencePerson).where(or_(*clauses))))
        .scalars()
        .all()
    )


def _thread_audience(
    thread: DiscussionThread, people: list[DiscussionAudiencePerson]
) -> Audience:
    return aud.audience_of(
        thread.audience_kind,
        thread.audience_user_id,
        [p for p in people if p.thread_id == thread.id],
        party_id=thread.audience_party_id,
    )


def _post_audience(
    post: DiscussionPost, people: list[DiscussionAudiencePerson]
) -> Audience | None:
    if post.audience_kind is None:
        return None
    return aud.audience_of(
        post.audience_kind,
        post.audience_user_id,
        [p for p in people if p.post_id == post.id],
        party_id=post.audience_party_id,
    )


async def _campaign_live(db: AsyncSession, campaign_id: uuid.UUID) -> bool:
    deleted_at = await db.scalar(
        select(Campaign.deleted_at).where(Campaign.id == campaign_id)
    )
    return deleted_at is None


async def load_thread(
    db: AsyncSession,
    thread_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    deleted: bool = False,
) -> ThreadContext:
    """The thread, if this reader can see it; else the 404 every missing
    thread gets. A deleted thread is missing to everyone, unless *deleted*
    (restoring it), when it is found for a GM only."""
    thread = await db.scalar(
        select(DiscussionThread)
        .where(DiscussionThread.id == thread_id)
        .execution_options(populate_existing=True)
    )
    if thread is None or not await _campaign_live(db, thread.campaign_id):
        raise _not_found()
    if thread.deleted_at is not None and not deleted:
        raise _not_found()
    roster = await aud.load_roster(db, thread.campaign_id)
    viewer = roster.viewer(user_id)
    audience = _thread_audience(thread, await _people_rows(db, thread_ids=[thread.id]))
    if not viewer.can_see(audience):
        raise _not_found()
    if thread.deleted_at is not None and not viewer.is_gm:
        raise _not_found()
    return ThreadContext(thread=thread, audience=audience, roster=roster, viewer=viewer)


async def load_post(
    db: AsyncSession, post_id: uuid.UUID, user_id: uuid.UUID
) -> tuple[ThreadContext, DiscussionPost]:
    """The post, if this reader can see it (thread ∩ post); else a 404."""
    post = await db.scalar(
        select(DiscussionPost)
        .where(DiscussionPost.id == post_id)
        .execution_options(populate_existing=True)
    )
    if post is None:
        raise _not_found(POST_NOT_FOUND)
    try:
        ctx = await load_thread(db, post.thread_id, user_id)
    except DiscussionError:
        raise _not_found(POST_NOT_FOUND) from None
    if not ctx.viewer.can_see(
        ctx.audience, _post_audience(post, await _people_rows(db, post_ids=[post.id]))
    ):
        raise _not_found(POST_NOT_FOUND)
    return ctx, post


# ── What a thread is about ───────────────────────────────────────────────────


def _lore_visible(entry, viewer: Viewer) -> bool:
    """A live article the reader may see: a bot's proposal only to a GM,
    and a page only inside its audience — the wiki's own rule (lane 8,
    ``wiki_audience``), read from the ``audience`` :func:`_load_things`
    attaches."""
    if entry is None or entry.deleted_at is not None:
        return False
    if entry.proposed_by_bot and not viewer.is_gm:
        return False
    return viewer.can_see(entry.audience)


@dataclass
class _Things:
    sessions: dict
    entries: dict


@dataclass(frozen=True)
class _Page:
    """What a thread needs of a wiki page: enough to name it, and to know
    who may know of it."""

    id: uuid.UUID
    title: str
    entry_type: object
    deleted_at: object
    proposed_by_bot: bool
    audience: object
    table_title: str = ""
    """What a player calls it: an unidentified item's name as the party
    knows it (lane 8 PR 3, IS-122), else the title."""

    def title_for(self, viewer: Viewer) -> str:
        return self.title if viewer.is_gm else (self.table_title or self.title)


async def _load_things(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    *,
    session_ids=(),
    lore_ids=(),
) -> _Things:
    """The rows threads are about, by id. Columns only: ``Session`` carries a
    ``column_property`` that must not be lazily loaded here.

    A quest (lane 8 PR 4) is a :class:`LoreEntry` of kind ``quest``, so it is
    loaded here too, exactly like an article — the same audience check, the
    same "not found" for one the reader can't see. ``_about_view`` tells the
    two apart only to label the chip.
    """
    sessions, entries = {}, {}
    if session_ids:
        rows = await db.execute(
            select(Session.id, Session.number, Session.title, Session.status).where(
                Session.id.in_(list(session_ids)), Session.campaign_id == campaign_id
            )
        )
        sessions = {row.id: row for row in rows}
    if lore_ids:
        from app.services import wiki_audience

        rows = await db.execute(
            select(
                LoreEntry.id,
                LoreEntry.entry_type,
                LoreEntry.title,
                LoreEntry.player_title,
                LoreEntry.identified_at,
                LoreEntry.deleted_at,
                LoreEntry.proposed_by_bot,
            ).where(
                LoreEntry.id.in_(list(lore_ids)), LoreEntry.campaign_id == campaign_id
            )
        )
        audiences = await wiki_audience.page_audiences(db, lore_ids)
        entries = {
            row.id: _Page(
                id=row.id,
                title=row.title,
                entry_type=row.entry_type,
                deleted_at=row.deleted_at,
                proposed_by_bot=row.proposed_by_bot,
                audience=audiences.get(row.id),
                table_title=wiki_audience.table_title(row),
            )
            for row in rows
        }
    return _Things(sessions=sessions, entries=entries)


def _about_view(
    thread: DiscussionThread, things: _Things, viewer: Viewer
) -> dict | None:
    """The "on <thing>" chip, or None when this reader may not know of it."""
    if thread.session_id is not None:
        s = things.sessions.get(thread.session_id)
        if s is None:
            return None
        label = (
            f"Session {s.number}" if s.number is not None else (s.title or "A session")
        )
        return {"kind": "session", "id": s.id, "label": label, "title": s.title}
    if thread.lore_entry_id is not None:
        e = things.entries.get(thread.lore_entry_id)
        if not _lore_visible(e, viewer):
            return None
        title = e.title_for(viewer)
        kind = "quest" if e.entry_type == LoreType.quest else "wiki"
        return {"kind": kind, "id": e.id, "label": title, "title": title}
    return None


async def _resolve_about(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    viewer: Viewer,
    kind: str,
    about: AboutIn | None,
) -> dict[str, uuid.UUID | None]:
    """The about columns for a new thread, or a 422. Something the writer
    can't see reads exactly like something that isn't there."""
    allowed, required = ABOUT_FOR_KIND[kind]
    if about is None:
        if required:
            raise _invalid("A rumour is about a quest. Choose one you can see.")
        return {}
    if about.kind not in allowed:
        if kind == KIND_RUMOUR:
            raise _invalid("A rumour is about a quest. Choose one you can see.")
        raise _invalid("Only a rumour is about a quest.")
    if about.kind == "session":
        things = await _load_things(db, campaign_id, session_ids=[about.id])
        s = things.sessions.get(about.id)
        if s is None or s.status in NO_TALK_STATUSES:
            raise _invalid("Choose a session of this campaign that isn't cancelled.")
        return {"session_id": about.id}
    if about.kind == "wiki":
        things = await _load_things(db, campaign_id, lore_ids=[about.id])
        e = things.entries.get(about.id)
        if not _lore_visible(e, viewer) or e.proposed_by_bot:
            raise _invalid("Choose an article of this campaign's wiki.")
        return {"lore_entry_id": about.id}
    # kind == "quest" (a rumour): the same page table, narrowed to quests —
    # lane 8 PR 4, D196.
    things = await _load_things(db, campaign_id, lore_ids=[about.id])
    e = things.entries.get(about.id)
    if e is None or e.entry_type != LoreType.quest or not _lore_visible(e, viewer):
        raise _invalid("A rumour is about a quest. Choose one you can see.")
    return {"lore_entry_id": about.id}


# ── Views ────────────────────────────────────────────────────────────────────


def state_of(thread: DiscussionThread) -> str:
    if thread.kind == KIND_QUESTION:
        return "answered" if thread.answer_post_id is not None else "open"
    if thread.kind == KIND_RUMOUR:
        return thread.verdict or "open"
    return "open"


def _state_clause(state: str):
    T = DiscussionThread
    if state == "open":
        return or_(
            and_(T.kind == KIND_QUESTION, T.answer_post_id.is_(None)),
            and_(T.kind == KIND_RUMOUR, T.verdict.is_(None)),
            T.kind == KIND_DISCUSSION,
        )
    if state == "answered":
        return and_(T.kind == KIND_QUESTION, T.answer_post_id.is_not(None))
    return and_(T.kind == KIND_RUMOUR, T.verdict == state)


async def _names(
    db: AsyncSession, roster: Roster, user_ids
) -> dict[uuid.UUID, tuple[str, str | None]]:
    """Names and pronouns for these users: members from the roster, anyone
    who has left from ``users``."""
    out = {
        uid: (roster.people[uid].name, roster.people[uid].pronouns)
        for uid in user_ids
        if uid in roster.people
    }
    missing = [uid for uid in user_ids if uid is not None and uid not in out]
    if missing:
        rows = await db.execute(
            select(
                User.id, User.display_name, User.display_name_override, User.pronouns
            ).where(User.id.in_(missing))
        )
        for row in rows:
            out[row.id] = (row.display_name_override or row.display_name, row.pronouns)
    return out


def _person(names: dict, user_id: uuid.UUID | None) -> dict | None:
    if user_id is None or user_id not in names:
        return None
    return {"user_id": user_id, "name": names[user_id][0]}


def _author(
    roster: Roster,
    names: dict,
    user_id: uuid.UUID | None,
    imported: str | None = None,
) -> dict | None:
    """Who wrote it, with the character they play now. An imported writer
    with no account here is named as the archive named them; ``None`` is
    "Deleted user"."""
    if user_id is None and imported:
        return {
            "user_id": None,
            "name": imported,
            "pronouns": None,
            "character": None,
            "is_gm": False,
        }
    if user_id is None or user_id not in names:
        return None
    member = roster.people.get(user_id)
    character = roster.active_character(user_id) if member else None
    return {
        "user_id": user_id,
        "name": names[user_id][0],
        "pronouns": names[user_id][1],
        "character": {"name": character.name, "pronouns": character.pronouns}
        if character
        else None,
        "is_gm": bool(member and member.is_gm),
    }


def _mark(names: dict, at: datetime | None, by: uuid.UUID | None) -> dict | None:
    return None if at is None else {"at": at, "by": _person(names, by)}


def _summary(
    thread: DiscussionThread,
    *,
    ctx_roster: Roster,
    viewer: Viewer,
    audience: Audience,
    names: dict,
    things: _Things,
    reply_count: int,
    following: bool,
) -> dict:
    return {
        "id": thread.id,
        "kind": thread.kind,
        "state": state_of(thread),
        "title": thread.title,
        "started_by": _author(
            ctx_roster, names, thread.started_by, thread.imported_starter
        ),
        "started_by_you": thread.started_by == viewer.user_id,
        "created_at": thread.created_at,
        "last_post_at": thread.last_post_at,
        "reply_count": reply_count,
        "about": _about_view(thread, things, viewer),
        "audience": aud.to_wire(audience, ctx_roster),
        "following": following,
        "locked": _mark(names, thread.locked_at, thread.locked_by),
    }


async def thread_view(db: AsyncSession, ctx: ThreadContext) -> dict:
    """The whole thread for this reader: the posts they can see, oldest first,
    a hidden post's body withheld from anyone but a GM."""
    thread, viewer, roster = ctx.thread, ctx.viewer, ctx.roster
    posts = list(
        (
            await db.execute(
                select(DiscussionPost)
                .where(DiscussionPost.thread_id == thread.id)
                .order_by(DiscussionPost.created_at, DiscussionPost.id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    opening_id = posts[0].id if posts else None
    people = await _post_people(db, posts)
    visible = [
        (p, _post_audience(p, people))
        for p in posts
        if viewer.can_see(ctx.audience, _post_audience(p, people))
    ]
    user_ids = {thread.started_by, thread.locked_by, thread.verdict_by}
    for p, _ in visible:
        user_ids |= {p.author_id, p.hidden_by, p.edited_by}
    user_ids.discard(None)
    names = await _names(db, roster, list(user_ids))
    lore_ids = {p.canon_lore_entry_id for p, _ in visible if p.canon_lore_entry_id}
    if thread.lore_entry_id:
        lore_ids.add(thread.lore_entry_id)
    things = await _load_things(
        db,
        thread.campaign_id,
        session_ids=[thread.session_id] if thread.session_id else (),
        lore_ids=list(lore_ids),
    )
    explicit = await db.scalar(
        select(DiscussionFollow.following).where(
            DiscussionFollow.user_id == viewer.user_id,
            DiscussionFollow.thread_id == thread.id,
        )
    )
    following = (
        explicit
        if explicit is not None
        else viewer.is_gm
        or ctx.is_starter
        or any(p.author_id == viewer.user_id for p in posts)
    )
    out = _summary(
        thread,
        ctx_roster=roster,
        viewer=viewer,
        audience=ctx.audience,
        names=names,
        things=things,
        reply_count=max(len(visible) - 1, 0),
        following=following,
    )
    # Where this reader's position was when the request arrived: the route
    # marks the thread read only after this view is built, so these are the
    # posts that were new to them as they opened it (#1020). Same rule as the
    # board's unread count (`_counts`): not their own, and not a post hidden
    # from them.
    read_through = await db.scalar(
        select(DiscussionRead.read_at).where(
            DiscussionRead.user_id == viewer.user_id,
            DiscussionRead.thread_id == thread.id,
        )
    )
    verdict = None
    if thread.verdict is not None:
        verdict = {
            "verdict": thread.verdict,
            "at": thread.verdict_at,
            "by": _person(names, thread.verdict_by),
        }
    out.update(
        campaign_id=thread.campaign_id,
        answer_post_id=thread.answer_post_id,
        verdict=verdict,
        seen_by=aud.names(roster, roster.members_of(ctx.audience)),
        you_are_gm=viewer.is_gm,
        read_through=read_through,
        posts=[
            _post_view(
                p,
                post_audience,
                ctx,
                names,
                opening_id=opening_id,
                things=things,
                is_new=_is_new(p, viewer, read_through),
            )
            for p, post_audience in visible
        ],
    )
    return out


def _is_new(
    post: DiscussionPost, viewer: Viewer, read_through: datetime | None
) -> bool:
    """Whether `post` is new to this reader at `read_through` (their position
    before this request), by the board's rule in `_counts`."""
    if post.author_id is not None and post.author_id == viewer.user_id:
        return False
    if post.hidden_at is not None and not viewer.is_gm:
        return False
    return read_through is None or post.created_at > read_through


async def _post_people(
    db: AsyncSession, posts: list[DiscussionPost]
) -> list[DiscussionAudiencePerson]:
    ids = [p.id for p in posts if p.audience_kind is not None]
    return await _people_rows(db, post_ids=ids)


def _post_view(
    post: DiscussionPost,
    post_audience: Audience | None,
    ctx: ThreadContext,
    names: dict,
    *,
    opening_id: uuid.UUID | None,
    things: _Things | None = None,
    is_new: bool = False,
) -> dict:
    viewer = ctx.viewer
    hidden_from_reader = post.hidden_at is not None and not viewer.is_gm
    canon = None
    entry = (
        things.entries.get(post.canon_lore_entry_id)
        if things and post.canon_lore_entry_id
        else None
    )
    if entry is not None and _lore_visible(entry, viewer):
        canon = {
            "lore_entry_id": entry.id,
            "title": entry.title_for(viewer),
            "at": post.canon_at,
        }
    edited = None
    if post.edited_at is not None and not hidden_from_reader:
        edited = {
            "at": post.edited_at,
            "by": None
            if post.edited_by == post.author_id
            else _person(names, post.edited_by),
        }
    return {
        "id": post.id,
        "author": _author(ctx.roster, names, post.author_id, post.imported_author),
        "body": None if hidden_from_reader else post.body,
        "created_at": post.created_at,
        "is_opening": post.id == opening_id,
        "is_answer": post.id == ctx.thread.answer_post_id,
        "audience": aud.to_wire(post_audience, ctx.roster) if post_audience else None,
        "hidden": _mark(names, post.hidden_at, post.hidden_by),
        "edited": edited,
        "canon": canon,
        "can_edit": _may_edit(ctx, post),
        "is_new": is_new,
    }


def _may_edit(ctx: ThreadContext, post: DiscussionPost) -> bool:
    if ctx.thread.locked_at is not None:
        return False
    if ctx.is_gm:
        return True
    return (
        WRITERS_EDIT_OWN_POSTS
        and post.author_id == ctx.viewer.user_id
        and post.hidden_at is None
    )


async def post_view(db: AsyncSession, ctx: ThreadContext, post: DiscussionPost) -> dict:
    opening_id = await db.scalar(
        select(DiscussionPost.id)
        .where(DiscussionPost.thread_id == ctx.thread.id)
        .order_by(DiscussionPost.created_at, DiscussionPost.id)
        .limit(1)
    )
    people = await _post_people(db, [post])
    names = await _names(
        db,
        ctx.roster,
        [u for u in (post.author_id, post.hidden_by, post.edited_by) if u],
    )
    things = await _load_things(
        db,
        ctx.thread.campaign_id,
        lore_ids=[post.canon_lore_entry_id] if post.canon_lore_entry_id else (),
    )
    return _post_view(
        post,
        _post_audience(post, people),
        ctx,
        names,
        opening_id=opening_id,
        things=things,
    )


# ── The board ────────────────────────────────────────────────────────────────


def _encode_cursor(at: datetime, thread_id: uuid.UUID) -> str:
    raw = f"{at.isoformat()}|{thread_id}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        at, tid = raw.split("|")
        return datetime.fromisoformat(at), uuid.UUID(tid)
    except (ValueError, UnicodeDecodeError) as exc:
        raise _invalid("That cursor isn't one this list gave out.") from exc


def _visible_threads(viewer: Viewer):
    T = DiscussionThread
    return and_(
        T.deleted_at.is_(None),
        aud.sql_can_see(
            viewer,
            kind=T.audience_kind,
            user_id=T.audience_user_id,
            party_id=T.audience_party_id,
            owner_id=T.id,
            people=_THREAD_PEOPLE,
        ),
    )


async def shown_to_party(db: AsyncSession, party_id: uuid.UUID) -> bool:
    """Whether any thread or post, deleted or not, is for *party_id* (lane 8
    PR 3: a party something is shown to can't be deleted)."""
    for model in (DiscussionThread, DiscussionPost):
        if await db.scalar(
            select(model.id).where(model.audience_party_id == party_id).limit(1)
        ):
            return True
    return False


async def open_thread_titles(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    viewer: Viewer,
    thread_ids: set[uuid.UUID],
) -> dict[uuid.UUID, str]:
    """``{thread_id: title}`` for those of these threads, in this campaign,
    the reader may open — for a wiki page's "decided in" footnotes (lane 8
    PR 2a), which show a thread only to someone who could follow it."""
    if not thread_ids:
        return {}
    T = DiscussionThread
    rows = (
        await db.execute(
            select(T.id, T.title).where(
                T.id.in_(list(thread_ids)),
                T.campaign_id == campaign_id,
                _visible_threads(viewer),
            )
        )
    ).all()
    return {row.id: row.title for row in rows}


async def open_post_threads(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    viewer: Viewer,
    post_ids: set[uuid.UUID],
) -> dict[uuid.UUID, tuple[uuid.UUID, str]]:
    """``{post_id: (thread_id, thread title)}`` for those of these posts the
    reader may read: inside the thread and the post's own audience, and not
    hidden (a GM reads a hidden post)."""
    if not post_ids:
        return {}
    P = DiscussionPost
    query = select(P.id, P.thread_id).where(
        P.id.in_(list(post_ids)),
        aud.sql_can_see(
            viewer,
            kind=P.audience_kind,
            user_id=P.audience_user_id,
            party_id=P.audience_party_id,
            owner_id=P.id,
            people=_POST_PEOPLE,
            null_inherits=True,
        ),
    )
    if not viewer.is_gm:
        query = query.where(P.hidden_at.is_(None))
    rows = (await db.execute(query)).all()
    threads = await open_thread_titles(
        db, campaign_id, viewer, {r.thread_id for r in rows}
    )
    return {
        r.id: (r.thread_id, threads[r.thread_id])
        for r in rows
        if r.thread_id in threads
    }


def _counts(viewer: Viewer, read_at):
    """Correlated counts for each thread row: the posts this reader can see,
    and those of them that are new to them."""
    T = DiscussionThread
    P = aliased(DiscussionPost)
    visible = aud.sql_can_see(
        viewer,
        kind=P.audience_kind,
        user_id=P.audience_user_id,
        party_id=P.audience_party_id,
        owner_id=P.id,
        people=_POST_PEOPLE,
        null_inherits=True,
    )
    seen = (
        select(func.count(P.id)).where(P.thread_id == T.id, visible).scalar_subquery()
    )
    unread = (
        select(func.count(P.id))
        .where(
            P.thread_id == T.id,
            visible,
            true() if viewer.is_gm else P.hidden_at.is_(None),
            or_(P.author_id.is_(None), P.author_id != viewer.user_id),
            or_(read_at.is_(None), P.created_at > read_at),
        )
        .scalar_subquery()
    )
    return seen, unread


def _following(viewer: Viewer, explicit):
    T = DiscussionThread
    P = aliased(DiscussionPost)
    posted = exists(select(1).where(P.thread_id == T.id, P.author_id == viewer.user_id))
    implicit = or_(
        literal(viewer.is_gm),
        T.started_by == viewer.user_id,
        posted,
    )
    return func.coalesce(explicit, implicit)


async def _filter_target_visible(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    viewer: Viewer,
    *,
    session_id=None,
    lore_entry_id=None,
    plot_thread_id=None,
) -> bool:
    """``plot_thread_id`` is the board filter's legacy name for "which quest"
    (lane 8 PR 4): the id it carries is now a quest page's, checked the same
    way any other ``lore_entry_id`` is."""
    lore_ids = [i for i in (lore_entry_id, plot_thread_id) if i]
    things = await _load_things(
        db,
        campaign_id,
        session_ids=[session_id] if session_id else (),
        lore_ids=lore_ids,
    )
    if session_id and session_id not in things.sessions:
        return False
    if lore_entry_id and not _lore_visible(things.entries.get(lore_entry_id), viewer):
        return False
    if plot_thread_id and not _lore_visible(things.entries.get(plot_thread_id), viewer):
        return False
    return True


async def list_threads(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    kind: str | None = None,
    state: str | None = None,
    session_id: uuid.UUID | None = None,
    lore_entry_id: uuid.UUID | None = None,
    plot_thread_id: uuid.UUID | None = None,
    cursor: str | None = None,
    limit: int = PAGE_SIZE,
) -> dict:
    """The board for one reader: newest activity first, one query for the
    page. A filter on something the reader can't see finds nothing."""
    roster = await aud.load_roster(db, campaign_id)
    viewer = roster.viewer(user_id)
    if not await _filter_target_visible(
        db,
        campaign_id,
        viewer,
        session_id=session_id,
        lore_entry_id=lore_entry_id,
        plot_thread_id=plot_thread_id,
    ):
        return {"threads": [], "next_cursor": None}

    T = DiscussionThread
    R = aliased(DiscussionRead)
    F = aliased(DiscussionFollow)
    seen, unread = _counts(viewer, R.read_at)
    query = (
        select(
            T,
            seen.label("seen"),
            unread.label("unread"),
            _following(viewer, F.following).label("following"),
        )
        .outerjoin(R, and_(R.thread_id == T.id, R.user_id == user_id))
        .outerjoin(F, and_(F.thread_id == T.id, F.user_id == user_id))
        .where(T.campaign_id == campaign_id, _visible_threads(viewer))
        .order_by(T.last_post_at.desc(), T.id.desc())
        .limit(limit + 1)
        .execution_options(populate_existing=True)
    )
    if kind:
        query = query.where(T.kind == kind)
    if state:
        query = query.where(_state_clause(state))
    if session_id:
        query = query.where(T.session_id == session_id)
    if lore_entry_id:
        query = query.where(T.lore_entry_id == lore_entry_id)
    if plot_thread_id:
        # The legacy name for "which quest" (lane 8 PR 4): quests are pages
        # now, so the id filters ``lore_entry_id`` like any other page's.
        query = query.where(T.lore_entry_id == plot_thread_id)
    if cursor:
        at, tid = _decode_cursor(cursor)
        query = query.where(
            tuple_(T.last_post_at, T.id)
            < tuple_(literal(at, DateTime(timezone=True)), literal(tid))
        )

    rows = list((await db.execute(query)).all())
    more = len(rows) > limit
    rows = rows[:limit]
    threads = [row[0] for row in rows]
    people = await _people_rows(db, thread_ids=[t.id for t in threads])
    names = await _names(
        db,
        roster,
        list({u for t in threads for u in (t.started_by, t.locked_by) if u}),
    )
    things = await _load_things(
        db,
        campaign_id,
        session_ids=[t.session_id for t in threads if t.session_id],
        lore_ids=[t.lore_entry_id for t in threads if t.lore_entry_id],
    )
    out = []
    for thread, seen_count, unread_count, following in rows:
        row = _summary(
            thread,
            ctx_roster=roster,
            viewer=viewer,
            audience=_thread_audience(thread, people),
            names=names,
            things=things,
            reply_count=max(seen_count - 1, 0),
            following=bool(following),
        )
        row["unread"] = unread_count
        out.append(row)
    next_cursor = (
        _encode_cursor(threads[-1].last_post_at, threads[-1].id) if more else None
    )
    return {"threads": out, "next_cursor": next_cursor}


async def talk_counts(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    session_id: uuid.UUID | None = None,
    lore_entry_id: uuid.UUID | None = None,
) -> dict:
    """The Contents count (threads with something new to this reader) and,
    for one session or article, its Talk tab's counts."""
    roster = await aud.load_roster(db, campaign_id)
    viewer = roster.viewer(user_id)
    T = DiscussionThread
    R = aliased(DiscussionRead)
    _, unread = _counts(viewer, R.read_at)
    new = await db.scalar(
        select(func.count())
        .select_from(T)
        .outerjoin(R, and_(R.thread_id == T.id, R.user_id == user_id))
        .where(T.campaign_id == campaign_id, _visible_threads(viewer), unread > 0)
    )
    about = None
    if session_id or lore_entry_id:
        about = {"threads": 0, "open": 0}
        if await _filter_target_visible(
            db, campaign_id, viewer, session_id=session_id, lore_entry_id=lore_entry_id
        ):
            where = [T.campaign_id == campaign_id, _visible_threads(viewer)]
            where.append(
                T.session_id == session_id
                if session_id
                else T.lore_entry_id == lore_entry_id
            )
            row = (
                await db.execute(
                    select(
                        func.count(),
                        func.count().filter(
                            and_(_state_clause("open"), T.locked_at.is_(None))
                        ),
                    ).where(*where)
                )
            ).one()
            about = {"threads": row[0], "open": row[1]}
    # Table rules & safety's waiting count, for the GMs' Contents only (#121).
    # A number: nothing of what was sent, or by whom.
    safety_waiting = (
        await safety_service.waiting_count(db, campaign_id) if viewer.is_gm else None
    )
    return {
        "discussions_unread": new or 0,
        "about": about,
        "safety_waiting": safety_waiting,
    }


# ── Writing ──────────────────────────────────────────────────────────────────


def _choose(
    wire: AudienceIn, roster: Roster, writer_id: uuid.UUID, **kwargs
) -> Audience:
    try:
        return aud.from_wire(wire, roster, writer_id=writer_id, **kwargs)
    except AudienceError as exc:
        raise DiscussionError(exc.status, exc.detail) from exc


def _people_for(audience: Audience, *, thread_id=None, post_id=None) -> list:
    return [
        DiscussionAudiencePerson(thread_id=thread_id, post_id=post_id, user_id=uid)
        for uid in sorted(audience.user_ids)
    ] + [
        DiscussionAudiencePerson(thread_id=thread_id, post_id=post_id, character_id=cid)
        for cid in sorted(audience.character_ids)
    ]


async def _mark_read(
    db: AsyncSession, user_id: uuid.UUID, thread_id: uuid.UUID, at: datetime
) -> None:
    await db.execute(
        pg_insert(DiscussionRead)
        .values(user_id=user_id, thread_id=thread_id, read_at=at)
        .on_conflict_do_update(
            index_elements=[DiscussionRead.user_id, DiscussionRead.thread_id],
            set_={"read_at": at},
        )
    )


async def mark_read(
    db: AsyncSession, ctx: ThreadContext, up_to: datetime | None = None
) -> None:
    """Read up to *up_to*, the newest post the page showed, so one that came
    after it stays unread (#1665); without it, up to now. Never less than was
    read before, and never the future."""
    now = utcnow()
    if up_to is not None:
        before = await db.scalar(
            select(DiscussionRead.read_at).where(
                DiscussionRead.user_id == ctx.viewer.user_id,
                DiscussionRead.thread_id == ctx.thread.id,
            )
        )
        now = min(now, max(up_to, before or up_to))
    await _mark_read(db, ctx.viewer.user_id, ctx.thread.id, now)
    await db.commit()


async def create_thread(
    db: AsyncSession, campaign_id: uuid.UUID, user_id: uuid.UUID, payload: ThreadCreate
) -> ThreadContext:
    roster = await aud.load_roster(db, campaign_id)
    viewer = roster.viewer(user_id)
    wire = payload.audience or AudienceIn(
        kind=DEFAULT_AUDIENCE["gm" if viewer.is_gm else "player"]
    )
    audience = _choose(wire, roster, user_id)
    about = await _resolve_about(db, campaign_id, viewer, payload.kind, payload.about)

    now = utcnow()
    thread = DiscussionThread(
        campaign_id=campaign_id,
        kind=payload.kind,
        title=payload.title,
        started_by=user_id,
        audience_kind=audience.kind,
        audience_user_id=audience.user_id,
        audience_party_id=audience.party_id,
        created_at=now,
        last_post_at=now,
        **about,
    )
    db.add(thread)
    await db.flush()
    db.add_all(_people_for(audience, thread_id=thread.id))
    db.add(
        DiscussionPost(
            thread_id=thread.id, author_id=user_id, body=payload.body, created_at=now
        )
    )
    await db.flush()
    await _mark_read(db, user_id, thread.id, now)
    await telling.thread_started(db, thread, audience, roster)
    await db.commit()
    return ThreadContext(thread=thread, audience=audience, roster=roster, viewer=viewer)


def _joined(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def refusal(ctx: ThreadContext) -> str:
    """IS-145's sentence: who the thread is, from where the reader stands."""
    roster, me = ctx.roster, ctx.viewer.user_id
    members = roster.members_of(ctx.audience) - {me}
    players = sorted((roster.name(u) or "" for u in members if u not in roster.gm_ids))
    gms = sorted(roster.name(u) or "" for u in members if u in roster.gm_ids)
    who = _joined(players + gms + ["you"])
    return (
        f"This thread is only {who}, so a post in it cannot reach further. "
        "Widen the thread first, or start a new one for the table."
    )


def check_note(ctx: ThreadContext, wire: AudienceIn) -> Audience:
    """A GM's note for fewer people, or the refusal (IS-145)."""
    if not ctx.is_gm:
        raise _forbidden("Only a GM can write a note for fewer people.")
    audience = _choose(wire, ctx.roster, ctx.viewer.user_id)
    if not ctx.roster.within(audience, ctx.audience):
        raise _invalid(refusal(ctx))
    return audience


async def reply(
    db: AsyncSession, ctx: ThreadContext, payload: PostCreate
) -> DiscussionPost:
    if ctx.thread.locked_at is not None:
        raise DiscussionError(409, LOCKED)
    note = check_note(ctx, payload.audience) if payload.audience else None
    now = utcnow()
    post = DiscussionPost(
        thread_id=ctx.thread.id,
        author_id=ctx.viewer.user_id,
        body=payload.body,
        audience_kind=note.kind if note else None,
        audience_user_id=note.user_id if note else None,
        audience_party_id=note.party_id if note else None,
        created_at=now,
    )
    db.add(post)
    await db.flush()
    if note:
        db.add_all(_people_for(note, post_id=post.id))
    if note is None:
        # A GM's note for fewer people doesn't move the thread: everyone else
        # would see it jump with nothing new in it (#1665).
        ctx.thread.last_post_at = now
    await db.flush()
    await _mark_read(db, ctx.viewer.user_id, ctx.thread.id, now)
    await telling.replied(db, ctx.thread, ctx.audience, post, note, ctx.roster)
    await db.commit()
    return post


async def _opening_id(db: AsyncSession, thread_id: uuid.UUID) -> uuid.UUID | None:
    return await db.scalar(
        select(DiscussionPost.id)
        .where(DiscussionPost.thread_id == thread_id)
        .order_by(DiscussionPost.created_at, DiscussionPost.id)
        .limit(1)
    )


async def mark_answer(
    db: AsyncSession, ctx: ThreadContext, post_id: uuid.UUID | None
) -> None:
    thread = ctx.thread
    if thread.kind != KIND_QUESTION:
        raise _invalid("Only a question has an answer.")
    if not (ctx.is_gm or ctx.is_starter):
        raise _forbidden("Only whoever asked, or a GM, marks the answer.")
    if post_id is not None:
        post = await db.scalar(
            select(DiscussionPost).where(
                DiscussionPost.id == post_id, DiscussionPost.thread_id == thread.id
            )
        )
        if post is None:
            raise _invalid("That post isn't in this thread.")
        if post.id == await _opening_id(db, thread.id):
            raise _invalid("The question itself can't be its answer.")
        if post.audience_kind is not None:
            raise _invalid("A note for fewer people can't be the answer.")
        if post.hidden_at is not None:
            raise _invalid("A hidden post can't be the answer.")
    thread.answer_post_id = post_id
    await db.commit()


async def set_verdict(
    db: AsyncSession,
    ctx: ThreadContext,
    verdict: str | None,
    *,
    make_quest_title: str | None = None,
) -> None:
    """Confirm or deny a rumour, or take the verdict back (``verdict=None``).

    D196/W10: a rumour may be about no quest yet. Confirming one offers
    "Make it a quest" — *make_quest_title* creates it, active and posted by
    whoever started the rumour, and points the thread at it. It is ignored
    unless this rumour is being confirmed and isn't about a quest already;
    denying, or a rumour that already names one, never makes a page.
    """
    if not ctx.is_gm:
        raise _forbidden("Only a GM confirms or denies a rumour.")
    if ctx.thread.kind != KIND_RUMOUR:
        raise _invalid("Only a rumour is confirmed or denied.")
    changed = ctx.thread.verdict != verdict
    ctx.thread.verdict = verdict
    ctx.thread.verdict_by = ctx.viewer.user_id if verdict else None
    ctx.thread.verdict_at = utcnow() if verdict else None
    if (
        verdict == VERDICT_CONFIRMED
        and ctx.thread.lore_entry_id is None
        and (make_quest_title or "").strip()
    ):
        from app.models.quest import QuestDetails

        quest_page = LoreEntry(
            campaign_id=ctx.thread.campaign_id,
            entry_type=LoreType.quest,
            title=make_quest_title.strip(),
            body="",
            audience_kind=AUDIENCE_TABLE,
        )
        db.add(quest_page)
        await db.flush()
        db.add(
            QuestDetails(
                lore_entry_id=quest_page.id,
                posted_by_user_id=ctx.thread.started_by,
            )
        )
        ctx.thread.lore_entry_id = quest_page.id
    await db.flush()
    if verdict and changed:
        await telling.decided(
            db, ctx.thread, ctx.audience, ctx.roster, ctx.viewer.user_id
        )
    await db.commit()


def _new_audience(ctx: ThreadContext, wire: AudienceIn) -> Audience:
    """The audience a change would give, if this reader may make it."""
    if ctx.is_gm:
        return _choose(wire, ctx.roster, ctx.viewer.user_id)
    if not ctx.is_starter:
        raise _forbidden("Only a GM, or whoever started it, changes who can see it.")
    audience = _choose(wire, ctx.roster, ctx.viewer.user_id)
    if not STARTER_MAY_NARROW and not ctx.roster.within(ctx.audience, audience):
        raise _forbidden("You can widen who sees this; only a GM can narrow it.")
    return audience


def audience_change(ctx: ThreadContext, wire: AudienceIn) -> dict:
    """Who a change lets in and who it shuts out (the widen and narrow
    dialogs). Nothing is changed."""
    new = _new_audience(ctx, wire)
    before = ctx.roster.members_of(ctx.audience)
    after = ctx.roster.members_of(new)
    return {
        "gains": aud.names(ctx.roster, after - before),
        "loses": aud.names(ctx.roster, before - after),
    }


def audience_check(ctx: ThreadContext, wire: AudienceIn) -> dict:
    """The page's "Refused", before posting (IS-145)."""
    if not ctx.is_gm:
        raise _forbidden("Only a GM can write a note for fewer people.")
    try:
        check_note(ctx, wire)
    except DiscussionError as exc:
        return {"ok": False, "reason": exc.detail}
    return {"ok": True, "reason": None}


async def update_thread(
    db: AsyncSession, ctx: ThreadContext, payload: ThreadUpdate
) -> None:
    thread = ctx.thread
    if payload.title is not None:
        if not (ctx.is_gm or ctx.is_starter):
            raise _forbidden("Only a GM, or whoever started it, retitles a thread.")
        thread.title = payload.title
    if payload.audience is not None:
        audience = _new_audience(ctx, payload.audience)
        thread.audience_kind = audience.kind
        thread.audience_user_id = audience.user_id
        thread.audience_party_id = audience.party_id
        await db.execute(
            delete(DiscussionAudiencePerson).where(
                DiscussionAudiencePerson.thread_id == thread.id
            )
        )
        db.add_all(_people_for(audience, thread_id=thread.id))
        await db.flush()
        await telling.widened(
            db, thread, ctx.audience, audience, ctx.roster, ctx.viewer.user_id
        )
        ctx.audience = audience
    await db.commit()


def _gm_only(ctx: ThreadContext, detail: str) -> None:
    if not ctx.is_gm:
        raise _forbidden(detail)


async def set_locked(db: AsyncSession, ctx: ThreadContext, locked: bool) -> None:
    _gm_only(ctx, "Only a GM locks or unlocks a thread.")
    ctx.thread.locked_at = utcnow() if locked else None
    ctx.thread.locked_by = ctx.viewer.user_id if locked else None
    await db.commit()


async def delete_thread(db: AsyncSession, ctx: ThreadContext) -> datetime:
    _gm_only(ctx, "Only a GM deletes a thread.")
    ctx.thread.deleted_at = utcnow()
    await db.commit()
    return ctx.thread.deleted_at


async def restore_thread(db: AsyncSession, ctx: ThreadContext) -> None:
    _gm_only(ctx, "Only a GM restores a thread.")
    ctx.thread.deleted_at = None
    await db.commit()


async def set_following(db: AsyncSession, ctx: ThreadContext, following: bool) -> None:
    await db.execute(
        pg_insert(DiscussionFollow)
        .values(
            user_id=ctx.viewer.user_id,
            thread_id=ctx.thread.id,
            following=following,
            updated_at=utcnow(),
        )
        .on_conflict_do_update(
            index_elements=[DiscussionFollow.user_id, DiscussionFollow.thread_id],
            set_={"following": following, "updated_at": utcnow()},
        )
    )
    await db.commit()


# ── Looking after a post ─────────────────────────────────────────────────────


async def edit_post(
    db: AsyncSession, ctx: ThreadContext, post: DiscussionPost, body: str
) -> None:
    own = post.author_id == ctx.viewer.user_id
    if not (ctx.is_gm or (WRITERS_EDIT_OWN_POSTS and own)):
        raise _forbidden("Only its writer, or a GM, edits a post.")
    if post.hidden_at is not None and not ctx.is_gm:
        raise _forbidden("A hidden post can't be edited.")
    if ctx.thread.locked_at is not None:
        raise DiscussionError(409, LOCKED)
    post.body = body
    post.edited_at = utcnow()
    post.edited_by = ctx.viewer.user_id
    await db.commit()


async def set_hidden(
    db: AsyncSession, ctx: ThreadContext, post: DiscussionPost, hidden: bool
) -> None:
    """Hide a post, or show it again. Hiding the answer reopens the question;
    showing it again doesn't mark it back."""
    _gm_only(ctx, "Only a GM hides a post.")
    post.hidden_at = utcnow() if hidden else None
    post.hidden_by = ctx.viewer.user_id if hidden else None
    if hidden and ctx.thread.answer_post_id == post.id:
        ctx.thread.answer_post_id = None
    await db.commit()


async def delete_post(
    db: AsyncSession, ctx: ThreadContext, post: DiscussionPost
) -> None:
    """For good: the D12 middle tier, confirmed on the page. Never the opening
    post (delete the thread instead). Deleting the answer reopens the question."""
    _gm_only(ctx, "Only a GM deletes a post.")
    if post.id == await _opening_id(db, ctx.thread.id):
        raise DiscussionError(
            409, "The first post can't be deleted. Delete the thread instead."
        )
    if ctx.thread.answer_post_id == post.id:
        ctx.thread.answer_post_id = None
        await db.flush()
    await db.delete(post)
    await db.flush()
    # The thread goes back to where its newest post puts it (#1665). A note for
    # fewer people never moved it.
    ctx.thread.last_post_at = await db.scalar(
        select(func.max(DiscussionPost.created_at)).where(
            DiscussionPost.thread_id == ctx.thread.id,
            DiscussionPost.audience_kind.is_(None),
        )
    )
    await db.commit()


# ── Making it canon (IS-146) ─────────────────────────────────────────────────


def _canon_block_header(audience: Audience, roster: Roster) -> str | None:
    """The block a canon answer of *audience* needs, or ``None`` for the
    table (prose, no block). D219: a private answer's block is pre-filled
    with the thread's people, naming a player as well as a character — a
    player's secret follows the player, a character's follows whoever plays
    it now."""
    if audience.kind == AUDIENCE_TABLE:
        return None
    if audience.kind == aud.AUDIENCE_GM:
        return ":::gm"
    if audience.kind == aud.AUDIENCE_PARTY:
        main = roster.main_party_id
        name = roster.party_name(audience.party_id)
        if audience.party_id and audience.party_id != main and name:
            return f":::party {name}"
        return ":::party"
    if audience.kind == AUDIENCE_MINE:
        person = roster.people.get(audience.user_id)
        return wiki_text.header_for(player_names=(person.name,)) if person else ":::gm"
    if audience.kind == aud.AUDIENCE_CHOSEN:
        character_names = tuple(
            sorted(
                {
                    roster.characters[c].name
                    for c in audience.character_ids
                    if c in roster.characters
                }
            )
        )
        player_names = tuple(
            sorted(
                {roster.people[u].name for u in audience.user_ids if u in roster.people}
            )
        )
        if character_names or player_names:
            return wiki_text.header_for(
                character_names=character_names, player_names=player_names
            )
        return ":::gm"
    return ":::gm"


async def make_canon(
    db: AsyncSession, ctx: ThreadContext, post: DiscussionPost, payload: CanonIn
) -> uuid.UUID:
    """Put a marked answer, or a confirmed rumour, into the wiki: as a new
    article, or as a new section of one (recorded as a version, through the
    wiki's own paths). Returns the article's id.

    D219: every answer may be made canon now, not only the table's
    (:data:`CANON_AUDIENCES` records only what needs no block). A narrower one
    goes in as a block of its own audience — the post's, if it has one
    narrower than the thread's, else the thread's — pre-filled, and a GM may
    choose a different one via ``payload.audience``. A brand-new page then
    starts at that same audience too (D166), so its title doesn't leak to
    someone who can't read the one block on it. A ``post:`` footnote is added
    automatically (IS-147, "decided in").
    """
    from app.models.lore_entry import LoreType
    from app.services import lore_service

    _gm_only(ctx, "Only a GM makes something canon.")
    thread = ctx.thread
    is_answer = thread.kind == KIND_QUESTION and thread.answer_post_id == post.id
    is_rumour = (
        thread.kind == KIND_RUMOUR
        and thread.verdict == VERDICT_CONFIRMED
        and post.id == await _opening_id(db, thread.id)
    )
    if not (is_answer or is_rumour):
        raise _invalid(
            "Only a marked answer, or a confirmed rumour, can be made canon."
        )
    # Held until the article and the post are saved together, so two GMs at once
    # don't add it twice (#1665).
    await db.refresh(
        post, attribute_names=["canon_lore_entry_id"], with_for_update=True
    )
    if post.canon_lore_entry_id is not None:
        raise DiscussionError(409, "This is canon already.")

    people = await _people_rows(db, post_ids=[post.id])
    default_audience = _post_audience(post, people) or ctx.audience
    if payload.audience is not None:
        try:
            audience = aud.from_wire(
                payload.audience,
                ctx.roster,
                writer_id=ctx.viewer.user_id,
                add_writer=False,
            )
        except AudienceError as exc:
            raise DiscussionError(exc.status, exc.detail) from None
    else:
        audience = default_audience
    header = _canon_block_header(audience, ctx.roster)
    label = f"decided-in-{post.id}"
    footnote = f"[^{label}]: post:{post.id}"

    if payload.target == "new":
        if not payload.title:
            raise _invalid("A new article needs a title.")
        try:
            entry_type = LoreType(payload.entry_type or "")
        except ValueError:
            raise _invalid("Choose what kind of article it is.") from None
        # An answer is prose: its ":::" lines are text, never a block
        # (lane 8's wiki_text). The "decided in" footnote sits inside the
        # same block, so it hides and shows with the answer.
        body = f"{wiki_text.escape_markers(post.body)}[^{label}]\n\n{footnote}"
        if header is not None:
            body = f"{header}\n{body}\n:::"
        entry = await lore_service.create_lore_entry_draft(
            db,
            thread.campaign_id,
            ctx.viewer.user_id,
            entry_type,
            payload.title,
            body,
            linked_session_id=thread.session_id,
            audience=audience,
        )
    else:
        if not payload.heading or payload.lore_entry_id is None:
            raise _invalid("Choose an article and a heading for the section.")
        entry = await lore_service.get_lore_entry(
            db, payload.lore_entry_id, thread.campaign_id
        )
        if entry is None or entry.proposed_by_bot:
            raise _invalid("Choose an article of this campaign's wiki.")
        # A new section at the end of what everyone at the table reads, put
        # into the page by the wiki's merge so every block stays where it is
        # (lane 8). The article's own audience is its own: canon can't widen
        # a narrower page.
        view = wiki_text.render_for(entry.body, wiki_text.TABLE_VIEWER).rstrip()
        section_body = f"{wiki_text.escape_markers(post.body)}[^{label}]\n\n{footnote}"
        section = f"## {wiki_text.escape_markers(payload.heading)}\n\n{section_body}"
        if header is not None:
            section = f"{header}\n{section}\n:::"
        try:
            new_body = wiki_text.merge_edit(
                entry.body,
                f"{view}\n\n{section}" if view else section,
                wiki_text.TABLE_VIEWER,
                ctx.roster,
                writer=ctx.viewer,
            )
        except wiki_text.WikiTextError as exc:
            raise DiscussionError(exc.status, exc.detail) from None
        entry = await lore_service.update_lore_entry(
            db,
            entry,
            {"body": new_body},
            editor_id=ctx.viewer.user_id,
            commit=False,
        )
    post.canon_lore_entry_id = entry.id
    post.canon_at = utcnow()
    post.canon_by = ctx.viewer.user_id
    await db.commit()
    await lore_service.enqueue_lore_entry_summary(entry)
    return entry.id


# ── For the Files page ───────────────────────────────────────────────────────


async def texts_naming(
    db: AsyncSession, campaign_id: uuid.UUID, needle: str
) -> list[tuple[uuid.UUID, str, list[str]]]:
    """``(thread id, title, post bodies)`` for each of the campaign's threads
    with a post that contains *needle*, so the Files page can say a discussion
    still uses a file (#1598). For a GM only: a GM is in every audience (D97).
    Hidden posts count, since one can be shown again."""
    rows = await db.execute(
        select(DiscussionThread.id, DiscussionThread.title, DiscussionPost.body)
        .join(DiscussionPost, DiscussionPost.thread_id == DiscussionThread.id)
        .where(
            DiscussionThread.campaign_id == campaign_id,
            DiscussionThread.deleted_at.is_(None),
            DiscussionPost.body.icontains(needle, autoescape=True),
        )
        .order_by(DiscussionThread.created_at, DiscussionPost.created_at)
    )
    found: dict[uuid.UUID, tuple[uuid.UUID, str, list[str]]] = {}
    for thread_id, title, body in rows:
        found.setdefault(thread_id, (thread_id, title, []))[2].append(body)
    return list(found.values())


__all__ = [
    "ABOUT_FOR_KIND",
    "CANON_AUDIENCES",
    "DEFAULT_AUDIENCE",
    "NO_TALK_STATUSES",
    "STARTER_MAY_NARROW",
    "WRITERS_EDIT_OWN_POSTS",
    "DiscussionError",
    "ThreadContext",
    "texts_naming",
]
