"""Schemas for versioned text (IS-379, D51).

:class:`TextVersionListItem` is every kind's list row; a kind extends it with
its own fields, as :class:`SummaryVersionListItem` does. The table note's
history (L4, a later PR) is meant to extend the same base.
"""

import uuid
from datetime import datetime

from pydantic import BaseModel


class PersonRef(BaseModel):
    """Who made something. ``name`` is the display name they have today."""

    id: uuid.UUID
    name: str


class TextVersionListItem(BaseModel):
    """One version of a versioned text, as a list shows it."""

    id: uuid.UUID
    source: str
    created_at: datetime
    created_by: PersonRef | None = None
    """Null for what the pipeline, an import's history or the upgrade wrote,
    and once the account that wrote it has gone."""

    restored_from_id: uuid.UUID | None = None
    """The version a ``put_back`` copied, when known."""

    showing: bool
    """True on the newest version only — the one the parent shows."""

    preview: str
    """The first ~160 characters, flattened to one line."""


class SummaryVersionListItem(TextVersionListItem):
    """``GET /sessions/{id}/summary-versions`` — one of a summary's versions.

    ``source`` is one of ``pipeline`` (the first write, or a reprocess),
    ``rewrite`` (composed again after corrections), ``gm_edit`` (a hand edit),
    ``put_back``, ``import``, or ``legacy`` (a text from before versions were
    kept)."""

    correction_count: int | None = None
    """How many corrections a ``rewrite`` was composed after; 0 is a plain
    regenerate. Null on every other source."""

    run_id: uuid.UUID | None = None
    """The run that composed a ``pipeline`` or ``rewrite`` version."""


class SummaryVersionResponse(SummaryVersionListItem):
    """``GET /sessions/{id}/summary-versions/{version_id}`` — with the text."""

    text: str


class SummaryPutBackRequest(BaseModel):
    """``POST .../summary-versions/{version_id}/put-back``.

    Required, unlike the optional #403 token on ``PATCH /sessions/{id}``: this
    endpoint is new, so there is no older client to stay compatible with, and a
    put-back replaces the whole summary.
    """

    expected_updated_at: datetime


class SummaryPutBackResponse(BaseModel):
    changed: bool
    """False when the version already read as the summary does: nothing was
    written and nothing fired."""

    version: SummaryVersionListItem | None = None
    """The new ``put_back`` version, now showing; null when nothing changed."""

    updated_at: datetime
    """The session's concurrency token after the call, for the next write."""


class TranscriptVersionListItem(TextVersionListItem):
    """``GET /sessions/{id}/transcript-versions`` — one of the last five texts
    of a session's transcript (#1491).

    ``source`` is one of ``pipeline`` (a run of the recording: the first, a
    retry or Process again), ``gm_edit``, ``put_back``, ``import``,
    ``erasure`` (a member's lines removed), or ``legacy`` (the transcript as it
    was when versions began to be kept)."""


class TranscriptVersionResponse(TranscriptVersionListItem):
    """``GET /sessions/{id}/transcript-versions/{version_id}`` — with the text."""

    text: str


class TranscriptPutBackRequest(BaseModel):
    """``POST .../transcript-versions/{version_id}/put-back``. Required, as on
    the summary's: a put-back replaces the whole transcript."""

    expected_updated_at: datetime


class TranscriptPutBackResponse(BaseModel):
    changed: bool
    """False when the version already read as the transcript does."""

    version: TranscriptVersionListItem | None = None
    """The new ``put_back`` version, now showing; null when nothing changed."""

    updated_at: datetime
    """The session's concurrency token after the call, for the next write."""
