"""The columns every kind of versioned text shares (IS-379, D51).

A session's summary is the first text to keep a history of every write, and the
table note is the second (L4, a later PR): "it keeps a history of every save and
can be put back, the same as summaries". Both are the same shape — an
append-only list of full texts, the newest of which is what the parent row is
showing — so the shape lives here once and each kind is a table of its own.

A table per kind rather than one polymorphic table, because each kind has a
real foreign key to its parent (a summary version dies with its session, a note
version with its note) and its own list of what can have written it; a
``parent_type`` column could give it neither.

What a concrete model adds:

* ``__tablename__``;
* ``VERSION_PARENT``, the name of its parent foreign-key column, which
  :mod:`app.services.text_versions` reads to scope every query;
* that column, the ``source`` CHECK spelling its own sources (which must
  include ``put_back``), and any columns of its own.
"""

import uuid
from datetime import datetime
from typing import ClassVar

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Text,
    text,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

# The one source every kind shares: the generic put-back writes it.
SOURCE_PUT_BACK = "put_back"


class TextVersionMixin:
    """One full text, as it was written, and who or what wrote it."""

    VERSION_PARENT: ClassVar[str] = ""

    # created_at is the server's (clock_timestamp()); RETURNING it on INSERT
    # means a version just written can be put in a response without a lazy
    # load, which an async session cannot do.
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)
    """The whole text, not a diff: putting a version back must not depend on
    every version between it and today still being there."""

    source: Mapped[str] = mapped_column(Text, nullable=False)
    """What wrote it. Each kind's CHECK spells its own list."""

    @declared_attr
    def restored_from_id(cls) -> Mapped[uuid.UUID | None]:
        """The version a ``put_back`` row copied. SET NULL, so the copy outlives
        its original — it is a whole text in its own right."""
        return mapped_column(
            UUID(as_uuid=True),
            ForeignKey(f"{cls.__tablename__}.id", ondelete="SET NULL"),
            nullable=True,
        )

    @declared_attr
    def created_by(cls) -> Mapped[uuid.UUID | None]:
        """The person who wrote it; NULL for the pipeline, an import's backfill,
        and anyone whose account has since gone."""
        return mapped_column(
            UUID(as_uuid=True),
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        # clock_timestamp(), not now(), for the reason SummarisationRun gives:
        # two versions written in one transaction (a restore straight after a
        # rewrite, or a test) must still come out in the order they were made,
        # because "the newest is the one showing" is the whole model.
        server_default=sql_text("clock_timestamp()"),
        nullable=False,
    )
