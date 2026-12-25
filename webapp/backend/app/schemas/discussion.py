"""Pydantic schemas for a campaign's discussions (lane 7, #733)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, field_validator

from app.services.audience_service import AudienceIn

#: A thread's title: a question fits on a line.
TITLE_MAX = 200
#: A post: long enough for a GM's ruling, short of a wiki article.
BODY_MAX = 20000

ThreadKind = Literal["question", "discussion", "rumour"]
AboutKind = Literal["session", "wiki", "quest"]


def _title(value: str) -> str:
    title = " ".join(value.split())
    if not title:
        raise ValueError("A thread needs a title.")
    if len(title) > TITLE_MAX:
        raise ValueError(f"A title can be at most {TITLE_MAX} characters.")
    return title


def _body(value: str) -> str:
    body = value.strip()
    if not body:
        raise ValueError("A post needs something in it.")
    if len(body) > BODY_MAX:
        raise ValueError(f"A post can be at most {BODY_MAX} characters.")
    return body


# ── In ───────────────────────────────────────────────────────────────────────


class AboutIn(BaseModel):
    """What a thread is about: a session, a wiki article, or (a rumour's) quest."""

    kind: AboutKind
    id: uuid.UUID


class ThreadCreate(BaseModel):
    """Start a thread. With no ``audience``, a player's is "just you and the
    GMs" and a GM's is the table (the picker's defaults)."""

    kind: ThreadKind
    title: str
    body: str
    audience: AudienceIn | None = None
    about: AboutIn | None = None

    @field_validator("title")
    @classmethod
    def _checked_title(cls, value: str) -> str:
        return _title(value)

    @field_validator("body")
    @classmethod
    def _checked_body(cls, value: str) -> str:
        return _body(value)


class ThreadUpdate(BaseModel):
    """Retitle a thread, or change who can see it. ``None`` leaves it alone."""

    title: str | None = None
    audience: AudienceIn | None = None

    @field_validator("title")
    @classmethod
    def _checked(cls, value: str | None) -> str | None:
        return None if value is None else _title(value)


class PostCreate(BaseModel):
    """Reply. ``audience`` is a GM's note for fewer people (IS-144)."""

    body: str
    audience: AudienceIn | None = None

    @field_validator("body")
    @classmethod
    def _checked_body(cls, value: str) -> str:
        return _body(value)


class PostUpdate(BaseModel):
    body: str

    @field_validator("body")
    @classmethod
    def _checked_body(cls, value: str) -> str:
        return _body(value)


class AudienceBody(BaseModel):
    audience: AudienceIn


class AnswerIn(BaseModel):
    """The post that answers the question, or ``None`` to reopen it."""

    post_id: uuid.UUID | None


class VerdictIn(BaseModel):
    """A rumour's verdict, or ``None`` to take it back."""

    verdict: Literal["confirmed", "denied"] | None
    make_quest_title: str | None = None
    """D196/W10: confirming a rumour about no quest yet may make one, titled
    this. Ignored otherwise (denying, taking a verdict back, or a rumour
    that already names a quest)."""


class FollowIn(BaseModel):
    following: bool


# ── Out ──────────────────────────────────────────────────────────────────────


class PersonOut(BaseModel):
    user_id: uuid.UUID
    name: str


class AudiencePersonOut(BaseModel):
    """A chosen player (``user_id``), or a character and who plays it now."""

    user_id: uuid.UUID | None = None
    character_id: uuid.UUID | None = None
    name: str
    played_by: PersonOut | None = None


class AudienceOut(BaseModel):
    """An audience with names. ``gms`` are always included (T10)."""

    kind: str
    user: PersonOut | None = None
    people: list[AudiencePersonOut] = []
    by: Literal["players", "characters"]
    gms: list[PersonOut]


class AboutOut(BaseModel):
    """``label`` is how a chip names it ("Session 13"); ``title`` its title."""

    kind: AboutKind
    id: uuid.UUID
    label: str
    title: str | None = None


class CharacterOut(BaseModel):
    name: str
    pronouns: str | None = None


class AuthorOut(BaseModel):
    """``user_id`` is None for a writer an import named, who has no account."""

    user_id: uuid.UUID | None = None
    name: str
    pronouns: str | None = None
    character: CharacterOut | None = None
    is_gm: bool


class MarkOut(BaseModel):
    """When, and by whom. ``by`` is None on an edit the writer made."""

    at: datetime
    by: PersonOut | None = None


class CanonOut(BaseModel):
    """The article an answer was made canon in, when the reader can see it."""

    lore_entry_id: uuid.UUID
    title: str
    at: datetime | None = None


class CanonIn(BaseModel):
    """Make it canon (IS-146): a new article, or a section of one.

    ``target: "new"`` takes ``title`` and ``entry_type``; ``target:
    "section"`` takes ``lore_entry_id`` and ``heading``.

    ``audience`` (D219, lane 8 PR 2b): who reads it in the page. Defaults to
    the answer's own audience (the post's, if it has one narrower than the
    thread's; else the thread's) — pre-filled, and a GM may choose a
    different one here. Anything narrower than everyone at the table is
    written as a block (``:::party``, ``:::for``, or ``:::gm``).
    """

    target: Literal["new", "section"]
    title: str | None = None
    entry_type: str | None = None
    lore_entry_id: uuid.UUID | None = None
    heading: str | None = None
    audience: AudienceIn | None = None

    @field_validator("title", "heading")
    @classmethod
    def _checked(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("It needs a name.")
        if len(cleaned) > TITLE_MAX:
            raise ValueError(f"At most {TITLE_MAX} characters.")
        return cleaned


class CanonMade(BaseModel):
    lore_entry_id: uuid.UUID


class VerdictOut(BaseModel):
    verdict: Literal["confirmed", "denied"]
    at: datetime | None = None
    by: PersonOut | None = None


class PostOut(BaseModel):
    """One post. ``author`` is None once the account is gone ("Deleted
    user"); ``body`` is None on a hidden post for anyone but a GM."""

    id: uuid.UUID
    author: AuthorOut | None
    body: str | None
    created_at: datetime
    is_opening: bool
    is_answer: bool
    audience: AudienceOut | None = None
    hidden: MarkOut | None = None
    edited: MarkOut | None = None
    canon: CanonOut | None = None
    can_edit: bool
    # New to this reader as they opened the thread (#1020): after their read
    # position, not their own, not hidden from them. Only a read of the thread
    # carries it; a write's response has already moved the position.
    is_new: bool = False


class ThreadSummary(BaseModel):
    """A thread as the board lists it, for one reader."""

    id: uuid.UUID
    kind: ThreadKind
    state: Literal["open", "answered", "confirmed", "denied"]
    title: str
    started_by: AuthorOut | None
    started_by_you: bool
    created_at: datetime
    last_post_at: datetime
    reply_count: int
    about: AboutOut | None
    audience: AudienceOut
    following: bool
    locked: MarkOut | None = None


class ThreadRow(ThreadSummary):
    unread: int


class ThreadList(BaseModel):
    threads: list[ThreadRow]
    next_cursor: str | None = None


class ThreadRead(BaseModel):
    """How far the reader has read: the ``created_at`` of the newest post the
    page showed them."""

    up_to: AwareDatetime | None = None


class ThreadOut(ThreadSummary):
    """A thread with the posts this reader can see, oldest first."""

    campaign_id: uuid.UUID
    answer_post_id: uuid.UUID | None = None
    verdict: VerdictOut | None = None
    seen_by: list[PersonOut]
    you_are_gm: bool
    # The reader's read position when this was built, before reading it moved
    # it on (#1020); None when they had never opened the thread.
    read_through: datetime | None = None
    posts: list[PostOut]


class ThreadDeleted(BaseModel):
    id: uuid.UUID
    deleted_at: datetime


class AudienceCheckOut(BaseModel):
    ok: bool
    reason: str | None = None


class AudienceChangeOut(BaseModel):
    """Who a change lets in, and who it shuts out (the GMs never change)."""

    gains: list[PersonOut]
    loses: list[PersonOut]


class FollowOut(BaseModel):
    following: bool


class AboutCounts(BaseModel):
    threads: int
    open: int


class TalkCounts(BaseModel):
    """``discussions_unread``: threads with something this reader hasn't read.
    ``about``: with ``session_id`` or ``lore_entry_id``, that thing's Talk tab."""

    discussions_unread: int
    about: AboutCounts | None = None
    safety_waiting: int | None = None
