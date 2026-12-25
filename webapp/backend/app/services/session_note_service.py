"""A session's notes: one model, three audiences (D30, D97, D106).

See :mod:`app.models.session_note` for the model. This module is every write to
it and the reads the endpoints share:

* :func:`save` replaces a note's text — the page's editor, the old page's
  editors, ``PATCH /sessions/{id} {session_notes}`` and the Sessions list's
  "Move these notes". A shared note (``table``, ``gm``) records a version in
  the same transaction, with who saved it.
* :func:`append` adds a line — the bot's ``/note``.
* :func:`append_quick` adds Table mode's quick note (IS-381), stamped with the
  recording's time by the endpoint, versioned as ``quick_note``.
* :func:`put_back` shows an earlier version of a shared note again, through
  #808's generic :mod:`app.services.text_versions`.

Who may write which audience is decided here too (:func:`audience_error`), so
the new endpoints, the old ones and the bot cannot drift apart. The rule (D97):
a player writes ``mine`` or ``table``; a GM writes ``gm`` or ``table``; nothing
is hidden from the GMs, who can read every ``mine`` too.

The concurrency check differs from the old ``/my-note``'s: ``None`` there meant
"no claim, write anyway" (#403, for older clients). The new endpoint has no
older clients, and a shared note is exactly where two people write at once, so
there ``None`` means "I saw no note" — see :func:`is_stale`.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.models.campaign import CampaignMember, MemberRole
from app.models.session import Session, SessionStatus
from app.models.session_note import (
    NOTE_GM,
    NOTE_MINE,
    NOTE_TABLE,
    SHARED_AUDIENCES,
    SOURCE_EDIT,
    SOURCE_QUICK_NOTE,
    SessionNote,
    SessionNoteVersion,
)
from app.models.user import User
from app.schemas.session import CampaignNoteEntry, GmPublicNote
from app.services import text_versions

#: The 422 for a GM writing ``mine`` (D97).
GM_HAS_NO_MINE = "A GM's notes are for GMs only or the table."
#: The 403 for a player reading or writing ``gm``.
GM_ONLY = "Only the campaign's GMs can read or write the GMs' notes."


class NoteConflict(Exception):
    """Someone saved the note since the writer loaded it. Carries it."""

    def __init__(self, current: SessionNote | None):
        super().__init__("The note changed since it was loaded.")
        self.current = current


# ── Who and what ─────────────────────────────────────────────────────────────


async def is_gm(db: AsyncSession, campaign_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    return bool(
        await db.scalar(
            select(CampaignMember.user_id).where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.user_id == user_id,
                CampaignMember.role == MemberRole.gm,
            )
        )
    )


def audience_error(audience: str, *, gm: bool) -> tuple[int, str] | None:
    """``(status, detail)`` when this reader may not use *audience*, else None."""
    if audience == NOTE_GM and not gm:
        return 403, GM_ONLY
    if audience == NOTE_MINE and gm:
        return 422, GM_HAS_NO_MINE
    return None


async def get_note(
    db: AsyncSession, session_id: uuid.UUID, audience: str, user_id: uuid.UUID
) -> SessionNote | None:
    """The one note *audience* names: *user_id*'s own for ``mine``, else the
    session's."""
    query = select(SessionNote).where(
        SessionNote.session_id == session_id, SessionNote.visibility == audience
    )
    if audience == NOTE_MINE:
        query = query.where(SessionNote.user_id == user_id)
    return await db.scalar(query)


def is_stale(note: SessionNote | None, expected: datetime | None) -> bool:
    """Whether a save based on *expected* would overwrite something unseen.

    *expected* is the ``updated_at`` the writer loaded, or None for "there was
    no note". Compared exactly, as #403 does: both sides are microsecond
    timestamps that survive JSON intact.
    """
    if note is None:
        return expected is not None
    if expected is None:
        return True
    return _utc(note.updated_at) != _utc(expected)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


# ── Writes ───────────────────────────────────────────────────────────────────


async def _new_note(
    db: AsyncSession,
    session_id: uuid.UUID,
    audience: str,
    *,
    user_id: uuid.UUID,
    content: str,
    now: datetime,
) -> SessionNote:
    """Insert a note, or raise :class:`NoteConflict` if another writer's
    insert of the same shared note won the race."""
    note = SessionNote(
        session_id=session_id,
        user_id=user_id,
        visibility=audience,
        content=content,
        updated_by_id=user_id,
        created_at=now,
        updated_at=now,
    )
    try:
        async with db.begin_nested():
            db.add(note)
            await db.flush()
    except IntegrityError:
        raise NoteConflict(await get_note(db, session_id, audience, user_id))
    return note


def _record(
    db: AsyncSession, note: SessionNote, *, source: str, actor_id: uuid.UUID | None
) -> SessionNoteVersion | None:
    if note.visibility not in SHARED_AUDIENCES:
        return None  # ``mine`` keeps no history (D97)
    return text_versions.record(
        db,
        SessionNoteVersion,
        parent_id=note.id,
        text=note.content,
        source=source,
        created_by_id=actor_id,
    )


async def save(
    db: AsyncSession,
    session: Session,
    audience: str,
    content: str,
    *,
    actor_id: uuid.UUID,
    source: str = SOURCE_EDIT,
    check: bool = False,
    expected_updated_at: datetime | None = None,
    commit: bool = True,
) -> SessionNote:
    """Replace a note's text, creating the note on the first save.

    Empty *content* clears it: the row stays, so a shared note's history shows
    the clear, as #808's summaries record a hand-cleared text. With *check*,
    raises :class:`NoteConflict` when :func:`is_stale` says the writer missed a
    save. The caller has already decided the writer may use *audience*.
    """
    note = await _locked_note(db, session.id, audience, actor_id)
    if check and is_stale(note, expected_updated_at):
        raise NoteConflict(note)
    now = datetime.now(timezone.utc)
    if note is None:
        note = await _new_note(
            db, session.id, audience, user_id=actor_id, content=content, now=now
        )
    else:
        note.content = content
        note.updated_at = now
        note.updated_by_id = actor_id
    _record(db, note, source=source, actor_id=actor_id)
    if audience == NOTE_TABLE:
        # The session's read-only view of this note (Session.session_notes),
        # which an object already in this session would otherwise keep stale.
        set_committed_value(session, "session_notes", content)
    if commit:
        await db.commit()
    return note


async def append(
    db: AsyncSession,
    session: Session,
    audience: str,
    line: str,
    *,
    actor_id: uuid.UUID,
) -> SessionNote:
    """Add *line* to the end of a note, on its own line (the bot's ``/note``).

    Needs no concurrency token: the row is held from here to the save, and a
    note somebody else creates meanwhile is added to, so nothing already
    written is replaced (#1663).
    """
    note = await _locked_note(db, session.id, audience, actor_id)
    if note is None:
        try:
            return await save(
                db, session, audience, line, actor_id=actor_id, check=True
            )
        except NoteConflict:
            note = await _locked_note(db, session.id, audience, actor_id)
            if note is None:  # pragma: no cover — created, then deleted, at once
                raise
    content = f"{note.content}\n{line}" if note.content else line
    return await save(db, session, audience, content, actor_id=actor_id)


# ── The quick note (IS-381, D54 as amended by D97 — D112, lane 5, #731) ──────

#: A run of quick notes by one person shares one version while each follows the
#: last within this long. An evening of a line every few minutes is then one or
#: two versions of the GMs' note rather than forty.
QUICK_NOTE_COALESCE = timedelta(minutes=30)


def quick_note_audience(*, gm: bool) -> str:
    """Where a quick note goes (D112): a GM's into the GMs' note — a GM has no
    "just me" since D97, and the bot's ``/note`` already sends a GM there — and
    a player's, should one ever be given it, into their own."""
    return NOTE_GM if gm else NOTE_MINE


def format_stamp(seconds: int) -> str:
    """``h:mm:ss`` into the recording, hours always shown: ``0:12:40``."""
    seconds = max(0, int(seconds))
    return f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


async def recording_stamp(session: Session, guild_id: str | None) -> int | None:
    """Seconds into the recording of *session*, from the bot's status, or None.

    None unless the bot's cached status for the campaign's guild says it is
    recording this very session. The status is up to two seconds old, so its
    age is added. A Redis failure is None too: a note is never refused for want
    of a stamp.
    """
    if not guild_id:
        return None
    from app.services.bot_pubsub import get_cached_recording_status_with_age

    try:
        payload, age = await get_cached_recording_status_with_age(guild_id)
    except Exception:
        return None
    if not isinstance(payload, dict) or not payload.get("active"):
        return None
    if str(payload.get("session_id")) != str(session.id):
        return None
    elapsed = payload.get("elapsed_seconds")
    if not isinstance(elapsed, (int, float)) or isinstance(elapsed, bool):
        return None
    return max(0, int(elapsed + (age or 0.0)))


def _joined(content: str, line: str) -> str:
    return f"{content}\n{line}" if content else line


async def _locked_note(
    db: AsyncSession, session_id: uuid.UUID, audience: str, user_id: uuid.UUID
) -> SessionNote | None:
    """:func:`get_note`, holding the row until the transaction ends."""
    query = select(SessionNote).where(
        SessionNote.session_id == session_id, SessionNote.visibility == audience
    )
    if audience == NOTE_MINE:
        query = query.where(SessionNote.user_id == user_id)
    # populate_existing: a row already in this unit of work is re-read under
    # the lock, not served from the identity map as it was before someone else
    # appended.
    return await db.scalar(
        query.with_for_update().execution_options(populate_existing=True)
    )


async def append_quick(
    db: AsyncSession,
    session: Session,
    audience: str,
    line: str,
    *,
    actor_id: uuid.UUID,
) -> SessionNote:
    """Add a quick note's *line* to the end of a note, and commit.

    The note row is locked while it is read and written, so two GMs noting at
    the same moment both keep their line. A shared note
    records a ``quick_note`` version — or, when its newest version is this
    person's quick note from under :data:`QUICK_NOTE_COALESCE` ago, brings that
    one up to date instead. Any other save in between (an edit, a put-back,
    another GM's line) ends the run, so nothing is ever folded over someone
    else's text.
    """
    now = datetime.now(timezone.utc)
    note = await _locked_note(db, session.id, audience, actor_id)
    if note is None:
        try:
            note = await _new_note(
                db, session.id, audience, user_id=actor_id, content=line, now=now
            )
        except NoteConflict:
            # Another writer created it a moment ago: add to theirs.
            note = await _locked_note(db, session.id, audience, actor_id)
            if note is None:  # pragma: no cover — created, then deleted, at once
                raise
            note.content = _joined(note.content, line)
    else:
        note.content = _joined(note.content, line)
    note.updated_at = now
    note.updated_by_id = actor_id

    if note.visibility in SHARED_AUDIENCES:
        newest = await db.scalar(
            select(SessionNoteVersion)
            .where(SessionNoteVersion.note_id == note.id)
            .order_by(
                SessionNoteVersion.created_at.desc(), SessionNoteVersion.id.desc()
            )
            .limit(1)
        )
        if (
            newest is not None
            and newest.source == SOURCE_QUICK_NOTE
            and newest.created_by == actor_id
            and now - _utc(newest.created_at) <= QUICK_NOTE_COALESCE
        ):
            newest.text = note.content
            newest.created_at = now
        else:
            _record(db, note, source=SOURCE_QUICK_NOTE, actor_id=actor_id)
    await db.commit()
    return note


async def put_back(
    db: AsyncSession,
    note: SessionNote,
    version_id: uuid.UUID,
    *,
    actor_id: uuid.UUID,
    expected_updated_at: datetime | None,
) -> text_versions.PutBack | None:
    """Show an earlier version of a shared note again.

    None when the version is not this note's. A version that already reads as
    the note does writes nothing (#808's rule). Otherwise the note takes its
    text, a ``put_back`` version records who, and the note is committed.
    """
    await db.refresh(note, with_for_update=True)
    if is_stale(note, expected_updated_at):
        raise NoteConflict(note)
    result = await text_versions.put_back(
        db,
        SessionNoteVersion,
        parent_id=note.id,
        version_id=version_id,
        current_text=note.content,
        created_by_id=actor_id,
    )
    if result is None or result.written is None:
        return result
    note.content = result.version.text
    note.updated_at = datetime.now(timezone.utc)
    note.updated_by_id = actor_id
    await db.commit()
    return result


async def list_versions(
    db: AsyncSession, note: SessionNote | None
) -> list[SessionNoteVersion]:
    if note is None:
        return []
    return await text_versions.list_versions(db, SessionNoteVersion, note.id)


# ── Reads ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class NotesView:
    """What ``GET /sessions/{id}/notes`` returns, before shaping."""

    mine: SessionNote | None
    table: SessionNote | None
    gm: SessionNote | None
    players: list[tuple[SessionNote, User]]
    is_gm: bool


async def view(db: AsyncSession, session: Session, user_id: uuid.UUID) -> NotesView:
    """Every note *user_id* may read on *session* (D97, D106).

    A player: their own ``mine`` and the table's. A GM, besides: the GMs'
    note and every player's ``mine``. A GM's own ``mine`` is only ever one
    they wrote as a player before being made a GM; it is shown to them as
    theirs rather than hidden.
    """
    gm = await is_gm(db, session.campaign_id, user_id)
    rows = list(
        (
            await db.scalars(
                select(SessionNote).where(SessionNote.session_id == session.id)
            )
        ).all()
    )
    mine = next(
        (n for n in rows if n.visibility == NOTE_MINE and n.user_id == user_id), None
    )
    table = next((n for n in rows if n.visibility == NOTE_TABLE), None)
    gm_note = next((n for n in rows if n.visibility == NOTE_GM), None) if gm else None
    players: list[tuple[SessionNote, User]] = []
    if gm:
        others = [
            n
            for n in rows
            if n.visibility == NOTE_MINE and n.user_id != user_id and n.content.strip()
        ]
        if others:
            users = {
                u.id: u
                for u in (
                    await db.scalars(
                        select(User).where(User.id.in_({n.user_id for n in others}))
                    )
                ).all()
            }
            players = sorted(
                ((n, users[n.user_id]) for n in others if n.user_id in users),
                key=lambda pair: pair[1].effective_display_name.casefold(),
            )
    return NotesView(mine=mine, table=table, gm=gm_note, players=players, is_gm=gm)


async def get_campaign_notes(
    db: AsyncSession,
    user_id: uuid.UUID,
    campaign_id: uuid.UUID,
) -> list[CampaignNoteEntry]:
    """The old campaign journal (D47 retired it), answered from the new model.

    Kept until the old campaign page stops asking. Per session: the reader's
    own ``mine`` note as ``my_notes``, and the table note as the one entry of
    ``gm_public_notes``, credited to whoever saved it last (or created it).
    Sessions are in date order; a session with neither is left out, as before.
    """
    sessions = list(
        (
            await db.scalars(
                select(Session)
                .where(
                    Session.campaign_id == campaign_id,
                    Session.status != SessionStatus.cancelled,
                )
                .order_by(
                    Session.confirmed_time.asc().nullslast(), Session.created_at.asc()
                )
            )
        ).all()
    )
    if not sessions:
        return []
    notes = list(
        (
            await db.scalars(
                select(SessionNote).where(
                    SessionNote.session_id.in_([s.id for s in sessions]),
                    (
                        (SessionNote.visibility == NOTE_TABLE)
                        | (
                            (SessionNote.visibility == NOTE_MINE)
                            & (SessionNote.user_id == user_id)
                        )
                    ),
                )
            )
        ).all()
    )
    names = await text_versions.people(
        db, (n.updated_by_id or n.user_id for n in notes if n.visibility == NOTE_TABLE)
    )
    mine_by_session = {n.session_id: n for n in notes if n.visibility == NOTE_MINE}
    table_by_session = {n.session_id: n for n in notes if n.visibility == NOTE_TABLE}

    entries: list[CampaignNoteEntry] = []
    for session in sessions:
        mine = mine_by_session.get(session.id)
        table = table_by_session.get(session.id)
        my_notes = [mine.content] if mine and mine.content.strip() else []
        shared = []
        if table and table.content.strip():
            author = names.get(table.updated_by_id or table.user_id)
            shared = [
                GmPublicNote(
                    author=author["name"] if author else "Someone",
                    content=table.content,
                )
            ]
        if not my_notes and not shared:
            continue
        entries.append(
            CampaignNoteEntry(
                session_id=session.id,
                session_title=session.title,
                confirmed_time=session.confirmed_time,
                my_notes=my_notes,
                gm_public_notes=shared,
            )
        )
    return entries


# ── Combining texts (the upgrade's rule, for an import) ──────────────────────


def combine(parts: list[tuple[str | None, str, bool]]) -> str:
    """Join several notes into one, so nothing is lost and it is clear who
    wrote what — the rule migration ``e9a0b1c2d3f4`` applied.

    *parts* are ``(label, text, always_label)``. Blank texts are dropped. One
    part left reads as itself unless it asked to be labelled; otherwise each
    labelled part is headed by a line ``— {label}``.
    """
    kept = [(label, text, force) for label, text, force in parts if text.strip()]
    if not kept:
        return ""
    if len(kept) == 1 and not (kept[0][2] and kept[0][0]):
        return kept[0][1]
    return "\n\n".join(
        f"— {label}\n{text}" if label else text for label, text, _ in kept
    )
