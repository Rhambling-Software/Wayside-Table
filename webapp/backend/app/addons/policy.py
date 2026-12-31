"""What the app asks an add-on, and what happens with the answer.

    await policy.require(Question("campaign.join", campaign_id=..., ...))

:func:`require` raises :class:`AddonRefused` (a 409 the page already knows how
to show) or :class:`AddonUnavailable` (a 503). :func:`ask` returns the answer,
for a worker. With no add-on every answer is yes, and nothing is looked up.

An add-on is not given the caller's database session. Stopping a slow answer
half-way through a query would break the save it was asked about; it opens its
own (``app.addons.api.session``).

A question carries ids and plain facts, never names, text or audio
(docs/design/add-on-seam.md, section 1).
"""

from __future__ import annotations

import asyncio
import re
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

Kind = Literal[
    "campaign.activate",
    "campaign.join",
    "recording.start",
    "ai.run",
    "file.store",
    "account.create",
]

#: How long an add-on has to answer.
ANSWER_SECONDS = 2.0
REFUSED = "addon.refused"
MSG_UNAVAILABLE = "Wayside Table couldn't check this. Try again in a few minutes."


@dataclass(frozen=True)
class Question:
    kind: Kind
    campaign_id: uuid.UUID | None = None
    #: Whose campaign it is, or will be.
    owner_id: uuid.UUID | None = None
    #: Who is doing it. None for the server itself, and for the bot.
    actor_id: uuid.UUID | None = None
    #: ``campaign.join``: who would become a member.
    person_id: uuid.UUID | None = None
    #: ``ai.run``: which feature, and whether the campaign's own AI keys pay. Also
    #: for ``recording.start``: whether they pay for all of it.
    feature: str | None = None
    own_keys: bool | None = None
    #: ``recording.start``, and ``ai.run`` for a recording or its summary.
    session_id: uuid.UUID | None = None
    #: ``recording.start``: it is recorded now. False for a file that was recorded
    #: somewhere else.
    live: bool = True
    #: ``ai.run`` for a recording: how long it is. None if that isn't known yet.
    audio_seconds: int | None = None
    #: ``ai.run`` for a recording: it was made live, after ``recording.start``
    #: was a yes, and has no summary yet. A no would break a promise (D420).
    begun: bool = False
    #: ``ai.run``: an administrator started it from Admin, to help the campaign.
    by_administrator: bool = False
    #: ``file.store``: how many bytes.
    size: int | None = None


@dataclass(frozen=True)
class Action:
    """A link beside the refusal, to a page of this server."""

    label: str
    href: str


def is_path(href: str) -> bool:
    """An add-on's link never leaves the server. A browser drops tabs and line
    breaks and reads a backslash as a slash."""
    return bool(re.fullmatch(r"/(?!/)[^\s\\\x00-\x1f\x7f]*", href))


@dataclass(frozen=True)
class Refuse:
    #: A sentence for the person. The add-on writes it; the app adds nothing.
    detail: str
    action: Action | None = None

    def as_answer(self) -> dict:
        body: dict = {"detail": self.detail, "code": REFUSED}
        if self.action and is_path(self.action.href):
            body["action"] = {"label": self.action.label, "href": self.action.href}
        return body


@dataclass(frozen=True)
class Unavailable:
    """The add-on failed or was too slow. A worker waits and tries again."""


#: What an add-on's ``policy`` is. None is yes: also its answer to a question it
#: doesn't know.
Policy = Callable[[Question], Awaitable[Refuse | None]]


class AddonRefused(Exception):
    def __init__(self, refusal: Refuse):
        super().__init__(refusal.detail)
        self.refusal = refusal


class AddonUnavailable(ConnectionError):
    """A ``ConnectionError``, so that every job that waits and tries again when
    the speech or AI service is down does the same here."""

    def __init__(self) -> None:
        super().__init__(MSG_UNAVAILABLE)


async def ask(question: Question) -> Refuse | Unavailable | None:
    """None is yes. An add-on that fails is a yes for ``recording.start``: a
    session that wasn't recorded can't be played again (D420)."""
    from app.addons.loader import current

    addon = current()
    if addon is None or addon.policy is None:
        return None
    try:
        async with asyncio.timeout(ANSWER_SECONDS):
            answer = await addon.policy(question)
        if answer is not None and not isinstance(answer, Refuse):
            raise TypeError(f"answered {type(answer).__name__}")
        return answer
    except Exception as exc:  # noqa: BLE001 - whatever it is, it isn't an answer
        logger.error(
            "The add-on could not answer %s: %s", question.kind, type(exc).__name__
        )
        return None if question.kind == "recording.start" else Unavailable()


def _held(question: Question) -> str | None:
    """What two of the same question at once would both be counted against."""
    if question.kind == "campaign.activate":
        return f"qb:addon:owner:{question.owner_id}"
    if question.kind == "campaign.join":
        return f"qb:addon:campaign:{question.campaign_id}"
    return None


async def _hold(db: AsyncSession, key: str) -> None:
    """Let one such change through at a time, until *db* commits. Without it two
    at once are each told there is room for one more. Not waited for beyond the
    time an answer gets: an import holds it for as long as it takes."""
    take = text("SELECT pg_try_advisory_xact_lock(hashtextextended(:k, 0))")
    deadline = asyncio.get_running_loop().time() + ANSWER_SECONDS
    while not await db.scalar(take, {"k": key}):
        if asyncio.get_running_loop().time() >= deadline:
            raise AddonUnavailable()
        await asyncio.sleep(0.1)


async def require(question: Question, db: AsyncSession | None = None) -> None:
    """Raise unless the answer is yes. With *db*, the session that is about to
    make the change, a limit can't be passed by asking twice at once."""
    from app.addons.loader import current

    key = _held(question)
    if db is not None and key is not None and current() is not None:
        await _hold(db, key)
    answer = await ask(question)
    if isinstance(answer, Refuse):
        raise AddonRefused(answer)
    if isinstance(answer, Unavailable):
        raise AddonUnavailable()


async def require_for(db: AsyncSession, kind: Kind, campaign_id, **facts) -> None:
    """:func:`require`, for a campaign whose owner the caller hasn't at hand."""
    from app.addons.loader import current

    if current() is None:
        return
    from app.models.campaign import Campaign

    owner_id = await db.scalar(
        select(Campaign.owner_id).where(Campaign.id == campaign_id)
    )
    await require(
        Question(kind, campaign_id=campaign_id, owner_id=owner_id, **facts), db
    )


async def refused_handler(_request: Request, exc: AddonRefused) -> JSONResponse:
    return JSONResponse(status_code=409, content=exc.refusal.as_answer())


async def unavailable_handler(
    _request: Request, _exc: AddonUnavailable
) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": MSG_UNAVAILABLE})
