"""A second departing member's content is preserved, not discarded (#412).

Account deletion repoints uniqueness-constrained history onto a single
"Deleted user" tombstone. A row that would collide with one the tombstone
already owns cannot be repointed — the constraint forbids two rows for one
user — and the collision was resolved by deleting the incoming row outright.

Within one deletion the tombstone owns nothing, so this never fires. It fires
across *repeated* deletions, which is exactly when nobody is watching: two
members leave the group months apart, and the second one's rows vanish rather
than being tombstoned like everyone else's.

Notes were the first case (a GM's public note). Since D97 a session has one
shared table note and one GMs' note, whoever wrote them, so they no longer
collide; their tests below say what a leaver's deletion does to them now.
"""

import uuid

from sqlalchemy import select

from app.models.campaign import CampaignMember, MemberRole
from app.models.session_attendance import SessionAttendance
from app.models.session_note import (
    NOTE_GM,
    NOTE_MINE,
    NOTE_TABLE,
    SessionNote,
    SessionNoteVersion,
)
from app.models.user import User
from app.services import account_deletion_service, session_note_service


async def _member(db, campaign, display_name: str, role=MemberRole.gm) -> User:
    suffix = uuid.uuid4()
    user = User(
        oidc_sub=f"leaver-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name=display_name,
        email=f"leaver-{suffix}@test.example",
    )
    db.add(user)
    await db.flush()
    db.add(CampaignMember(campaign_id=campaign.id, user_id=user.id, role=role))
    await db.flush()
    return user


async def _save(db, session, author: User, audience: str, content: str) -> None:
    """A save as the notes panel makes it: the text, who, and a version."""
    await session_note_service.save(db, session, audience, content, actor_id=author.id)


async def _shared_note(db, session_id, audience=NOTE_TABLE) -> SessionNote:
    return await db.scalar(
        select(SessionNote).where(
            SessionNote.session_id == session_id,
            SessionNote.visibility == audience,
        )
    )


# ── Notes: one shared note, so nothing collides (D97) ────────────────────────
#
# Before D97 each GM had a public note of their own, one per (session, user,
# visibility), and a second leaver's collided with the first's on the
# tombstone (#412), which is what the merge here was for. A session has one
# table note and one GMs' note now, whoever wrote them, so two leavers only
# ever repoint the same row.


async def test_two_leavers_months_apart_keep_the_note_and_its_history(
    db, campaign, gm_user, confirmed_session
):
    """The issue's scenario, on the note as it is now.

    The first GM starts the table note and the second rewrites it; both leave.
    The text stays, it is created by "Deleted user", nobody is named as the
    last to change it, and every version is kept, credited to "Deleted user".
    """
    first = await _member(db, campaign, "First Leaver")
    second = await _member(db, campaign, "Second Leaver")
    await _save(db, confirmed_session, first, NOTE_TABLE, "The first GM's account.")
    await _save(
        db,
        confirmed_session,
        second,
        NOTE_TABLE,
        "The first GM's account.\nThe second GM's account.",
    )
    await db.commit()

    await account_deletion_service.delete_user_account(db, first, actor_id=gm_user.id)
    counts = await account_deletion_service.delete_user_account(
        db, second, actor_id=gm_user.id
    )

    note = await _shared_note(db, confirmed_session.id)
    await db.refresh(note)
    assert note.content == "The first GM's account.\nThe second GM's account."
    tomb = await account_deletion_service._ensure_tombstone(db)
    assert note.user_id == tomb.id
    assert note.updated_by_id is None
    assert counts["shared_notes_last_saved"] == 1

    versions = list(
        (
            await db.scalars(
                select(SessionNoteVersion).where(SessionNoteVersion.note_id == note.id)
            )
        ).all()
    )
    assert sorted(v.text for v in versions) == [
        "The first GM's account.",
        "The first GM's account.\nThe second GM's account.",
    ]
    assert {v.created_by for v in versions} == {tomb.id}


async def test_a_leaver_who_only_edited_leaves_the_creator_alone(
    db, campaign, gm_user, confirmed_session
):
    """Only what they did changes hands: the note someone else created stays
    theirs, and only its "last changed by" lets go of the leaver."""
    leaver = await _member(db, campaign, "Only Leaver")
    await _save(db, confirmed_session, gm_user, NOTE_GM, "Dana's plan.")
    await _save(db, confirmed_session, leaver, NOTE_GM, "Dana's plan, amended.")
    await db.commit()

    counts = await account_deletion_service.delete_user_account(
        db, leaver, actor_id=gm_user.id
    )

    note = await _shared_note(db, confirmed_session.id, NOTE_GM)
    await db.refresh(note)
    assert note.content == "Dana's plan, amended."
    assert note.user_id == gm_user.id
    assert note.updated_by_id is None
    assert counts["shared_notes"] == 0
    assert counts["note_versions"] == 1


async def test_a_leavers_own_note_is_deleted(db, campaign, gm_user, confirmed_session):
    """A player's "just me and the GM" note is personal: it goes with them."""
    leaver = await _member(db, campaign, "Only Leaver", role=MemberRole.player)
    await _save(db, confirmed_session, leaver, NOTE_MINE, "Ossian owes the ferryman.")
    await db.commit()

    counts = await account_deletion_service.delete_user_account(
        db, leaver, actor_id=gm_user.id
    )

    assert counts["private_notes_deleted"] == 1
    assert (
        await db.scalar(
            select(SessionNote).where(
                SessionNote.session_id == confirmed_session.id,
                SessionNote.visibility == NOTE_MINE,
            )
        )
    ) is None


# ── Votes and attendance: dropped, but deliberately and visibly ───────────────


async def test_a_colliding_attendance_row_is_dropped_and_counted(
    db, campaign, gm_user, confirmed_session
):
    """Merging is not meaningful here — attendance is one yes/no per person.

    With exactly one tombstone, two anonymised people genuinely cannot both be
    represented. The count is what turns that from silent loss into a recorded
    consequence.
    """
    first = await _member(db, campaign, "First Leaver", role=MemberRole.player)
    second = await _member(db, campaign, "Second Leaver", role=MemberRole.player)
    db.add(
        SessionAttendance(
            session_id=confirmed_session.id, user_id=first.id, attended=True
        )
    )
    db.add(
        SessionAttendance(
            session_id=confirmed_session.id, user_id=second.id, attended=True
        )
    )
    await db.commit()

    await account_deletion_service.delete_user_account(db, first, actor_id=gm_user.id)
    counts = await account_deletion_service.delete_user_account(
        db, second, actor_id=gm_user.id
    )

    assert counts["attendance_lost"] == 1
    assert counts["attendance"] == 0


async def test_the_drop_counts_reach_the_audit_entry(
    db, campaign, gm_user, confirmed_session
):
    """Recorded, not merely returned — nobody reads a return value later."""
    from app.models.audit_log import AuditLog

    first = await _member(db, campaign, "First Leaver", role=MemberRole.player)
    second = await _member(db, campaign, "Second Leaver", role=MemberRole.player)
    db.add(
        SessionAttendance(
            session_id=confirmed_session.id, user_id=first.id, attended=True
        )
    )
    db.add(
        SessionAttendance(
            session_id=confirmed_session.id, user_id=second.id, attended=True
        )
    )
    await db.commit()

    await account_deletion_service.delete_user_account(db, first, actor_id=gm_user.id)
    await account_deletion_service.delete_user_account(db, second, actor_id=gm_user.id)

    row = (
        await db.execute(
            select(AuditLog).where(
                AuditLog.event == "user.deleted",
                AuditLog.target_id == str(second.id),
            )
        )
    ).scalar_one()
    assert row.context["attendance_lost"] == 1
