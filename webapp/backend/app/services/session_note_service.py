"""Session note business logic (per-user notes per session + campaign journal)."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import CampaignMember, MemberRole
from app.models.session import Session, SessionStatus
from app.models.session_note import NoteVisibility, SessionNote
from app.models.user import User
from app.schemas.session import CampaignNoteEntry, GmPublicNote


async def upsert_note(
    db: AsyncSession,
    session_id: uuid.UUID,
    user_id: uuid.UUID,
    content: str,
    visibility: NoteVisibility = NoteVisibility.private,
) -> SessionNote:
    """Create or update the note for this (session, user, visibility) triplet.

    Each user may have at most one private note and one public note per
    session.  Upserting with visibility='private' never touches their public
    note, and vice-versa.
    """
    result = await db.execute(
        select(SessionNote).where(
            SessionNote.session_id == session_id,
            SessionNote.user_id == user_id,
            SessionNote.visibility == visibility,
        )
    )
    note = result.scalar_one_or_none()
    if note is None:
        note = SessionNote(
            session_id=session_id,
            user_id=user_id,
            content=content,
            visibility=visibility,
        )
        db.add(note)
    else:
        note.content = content
        note.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(note)
    return note


async def get_note(
    db: AsyncSession,
    session_id: uuid.UUID,
    user_id: uuid.UUID,
    visibility: NoteVisibility,
) -> SessionNote | None:
    """Return the one note for this (session, user, visibility), or None.

    Split out for the conditional-write check (#403), which needs the current
    row's ``updated_at`` before ``upsert_note`` overwrites it.
    """
    return await db.scalar(
        select(SessionNote).where(
            SessionNote.session_id == session_id,
            SessionNote.user_id == user_id,
            SessionNote.visibility == visibility,
        )
    )


async def get_notes(
    db: AsyncSession,
    session_id: uuid.UUID,
    user_id: uuid.UUID,
) -> list[SessionNote]:
    """Return all notes (private and/or public) for this (session, user) pair."""
    result = await db.execute(
        select(SessionNote).where(
            SessionNote.session_id == session_id,
            SessionNote.user_id == user_id,
        )
    )
    return list(result.scalars().all())


async def get_campaign_notes(
    db: AsyncSession,
    user_id: uuid.UUID,
    campaign_id: uuid.UUID,
) -> list[CampaignNoteEntry]:
    """Return an aggregated journal for a user across all sessions in a campaign.

    Each entry contains:
      - All of the user's own notes for that session (private + public).
      - Every *other* GM's public note for that session, attributed (#411).
        Co-GM campaigns are supported everywhere else in the app, and this
        query assumed exactly one GM.

    Sessions are ordered by confirmed_time ascending (chronological journal).
    Sessions with no notes at all are omitted.
    """
    # Fetch all sessions in the campaign that are not cancelled
    sessions_result = await db.execute(
        select(Session)
        .where(
            Session.campaign_id == campaign_id,
            Session.status != SessionStatus.cancelled,
        )
        .order_by(Session.confirmed_time.asc().nullslast(), Session.created_at.asc())
    )
    sessions = list(sessions_result.scalars().all())
    if not sessions:
        return []

    session_ids = [s.id for s in sessions]

    # Every GM of this campaign, not "the" GM (#411). This used
    # scalar_one_or_none() against a query returning one row per GM, so a
    # campaign with co-GMs raised MultipleResultsFound and 500'd the journal
    # for every member of that campaign — a read-path crash surfacing as
    # "my notes are gone".
    gm_result = await db.execute(
        select(CampaignMember.user_id).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.role == MemberRole.gm,
        )
    )
    gm_ids: set[uuid.UUID] = set(gm_result.scalars().all())

    # Fetch ALL of the current user's notes for sessions in this campaign
    my_notes_result = await db.execute(
        select(SessionNote).where(
            SessionNote.session_id.in_(session_ids),
            SessionNote.user_id == user_id,
        )
    )
    # Group by session_id — a user can now have up to 2 notes per session
    my_notes_by_session: dict[uuid.UUID, list[SessionNote]] = {}
    for n in my_notes_result.scalars().all():
        my_notes_by_session.setdefault(n.session_id, []).append(n)

    # Every GM's public notes for these sessions, excluding the reader's own —
    # those already appear under `my_notes`, and repeating them would read as
    # the journal duplicating itself.
    gm_public_notes: dict[uuid.UUID, list[GmPublicNote]] = {}
    other_gm_ids = gm_ids - {user_id}
    if other_gm_ids:
        gm_notes_result = await db.execute(
            select(SessionNote, User)
            .join(User, User.id == SessionNote.user_id)
            .where(
                SessionNote.session_id.in_(session_ids),
                SessionNote.user_id.in_(other_gm_ids),
                SessionNote.visibility == NoteVisibility.public,
            )
            .order_by(SessionNote.created_at)
        )
        for note, author in gm_notes_result:
            gm_public_notes.setdefault(note.session_id, []).append(
                GmPublicNote(author=author.effective_display_name, content=note.content)
            )

    entries: list[CampaignNoteEntry] = []
    for session in sessions:
        my_notes = my_notes_by_session.get(session.id, [])
        gm_notes = gm_public_notes.get(session.id, [])
        if not my_notes and not gm_notes:
            continue
        entries.append(
            CampaignNoteEntry(
                session_id=session.id,
                session_title=session.title,
                confirmed_time=session.confirmed_time,
                my_notes=[
                    n.content for n in sorted(my_notes, key=lambda n: n.created_at)
                ],
                gm_public_notes=gm_notes,
            )
        )

    return entries
