"""Record, list and put back versions of a text, for any kind (IS-379, D51).

Summaries are the first kind (:mod:`app.services.summary_versions`); the table
note is to be the second (L4). Everything here takes the version *model* — a
:class:`~app.models.text_version.TextVersionMixin` subclass — and a parent id,
so a second kind brings its table and its own writer-side wrapper and reuses the
rest unchanged:

* :func:`record` appends one row, in the caller's transaction. It never
  flushes or commits: a version is written with the text it records or not at
  all.
* :func:`list_versions`, :func:`get_version` and :func:`showing` read, newest
  first. The newest row is the one showing; there is no flag to keep in step.
* :func:`put_back` decides whether putting a version back changes anything, and
  appends the ``put_back`` row when it does. Writing the parent's own column,
  stamping its concurrency token and firing its follow-ups stay with the kind,
  because those are what differ.
* :func:`people` and :func:`preview` shape a response.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import TypeVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.text_version import SOURCE_PUT_BACK, TextVersionMixin
from app.models.user import User

V = TypeVar("V", bound=TextVersionMixin)

#: How much of a version a list shows before it is opened.
PREVIEW_CHARS = 160


def _parent(model: type[V]):
    column = model.VERSION_PARENT
    if not column:  # pragma: no cover — a programming error in a new kind
        raise TypeError(f"{model.__name__} does not name its VERSION_PARENT")
    return getattr(model, column)


def record(
    db: AsyncSession,
    model: type[V],
    *,
    parent_id: uuid.UUID,
    text: str | None,
    source: str,
    created_by_id: uuid.UUID | None = None,
    restored_from_id: uuid.UUID | None = None,
    **columns,
) -> V:
    """Append one version, in the caller's transaction.

    ``None`` is stored as the empty string: a text cleared by hand is still a
    state the parent was in, and one a GM may want to put something back over.
    *columns* are the kind's own (a summary's ``run_id``, say).
    """
    row = model(
        **{model.VERSION_PARENT: parent_id},
        text=text or "",
        source=source,
        created_by=created_by_id,
        restored_from_id=restored_from_id,
        **columns,
    )
    db.add(row)
    return row


def _newest_first(model: type[V]):
    # id breaks a tie, so two rows stamped in the same microsecond still come
    # out in one order every time rather than whichever the planner picks.
    return (model.created_at.desc(), model.id.desc())


async def list_versions(
    db: AsyncSession, model: type[V], parent_id: uuid.UUID
) -> list[V]:
    """Every version of one parent's text, newest (the one showing) first."""
    rows = await db.scalars(
        select(model).where(_parent(model) == parent_id).order_by(*_newest_first(model))
    )
    return list(rows.all())


async def get_version(
    db: AsyncSession, model: type[V], parent_id: uuid.UUID, version_id: uuid.UUID
) -> V | None:
    """One version, only if it is this parent's."""
    return await db.scalar(
        select(model).where(model.id == version_id, _parent(model) == parent_id)
    )


async def showing(db: AsyncSession, model: type[V], parent_id: uuid.UUID) -> V | None:
    """The newest version — what the parent is showing — or None if none."""
    return await db.scalar(
        select(model)
        .where(_parent(model) == parent_id)
        .order_by(*_newest_first(model))
        .limit(1)
    )


@dataclass(frozen=True)
class PutBack:
    """What :func:`put_back` did."""

    version: object
    """The version asked for."""

    written: object | None
    """The new ``put_back`` row, or None when nothing needed writing."""


async def put_back(
    db: AsyncSession,
    model: type[V],
    *,
    parent_id: uuid.UUID,
    version_id: uuid.UUID,
    current_text: str | None,
    created_by_id: uuid.UUID | None,
) -> PutBack | None:
    """Append a ``put_back`` copy of *version_id*, unless nothing would change.

    None when the version is not this parent's. *current_text* is the parent's
    own column — the canonical text, which the newest version mirrors. Nothing
    is written when the version asked for already reads exactly that: the one
    showing, or an older one with the same words. The parent would read as it
    does, and a history row saying otherwise — plus the kind's follow-ups
    firing — would be noise. Compared with the parent's column rather than with
    the newest row, so a parent that somehow drifted from its history is put
    right by putting back rather than told nothing changed.

    The caller writes the parent's own column only when :attr:`PutBack.written`
    is set.
    """
    version = await get_version(db, model, parent_id, version_id)
    if version is None:
        return None
    if version.text == (current_text or ""):
        return PutBack(version=version, written=None)
    row = record(
        db,
        model,
        parent_id=parent_id,
        text=version.text,
        source=SOURCE_PUT_BACK,
        created_by_id=created_by_id,
        restored_from_id=version.id,
    )
    return PutBack(version=version, written=row)


def preview(text: str | None, limit: int = PREVIEW_CHARS) -> str:
    """The start of a version, cut at a word where one is near, with an ellipsis."""
    flat = " ".join((text or "").split())
    if len(flat) <= limit:
        return flat
    cut = flat[:limit]
    space = cut.rfind(" ")
    if space >= limit * 3 // 4:
        cut = cut[:space]
    return cut.rstrip(" ,;:—-") + "…"


async def people(
    db: AsyncSession, user_ids
) -> dict[uuid.UUID, dict[str, uuid.UUID | str]]:
    """``{id: {"id", "name"}}`` for the people who wrote some versions."""
    wanted = {user_id for user_id in user_ids if user_id is not None}
    if not wanted:
        return {}
    users = await db.scalars(select(User).where(User.id.in_(wanted)))
    return {
        user.id: {"id": user.id, "name": user.effective_display_name}
        for user in users.all()
    }
