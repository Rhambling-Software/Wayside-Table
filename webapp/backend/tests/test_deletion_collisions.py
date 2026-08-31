"""A second departing member's content is preserved, not discarded (#412).

Account deletion repoints uniqueness-constrained history onto a single
"Deleted user" tombstone. A row that would collide with one the tombstone
already owns cannot be repointed — the constraint forbids two rows for one
user — and the collision was resolved by deleting the incoming row outright.

Within one deletion the tombstone owns nothing, so this never fires. It fires
across *repeated* deletions, which is exactly when nobody is watching: two GMs
leave the group months apart, and the second one's public note vanishes rather
than being tombstoned like everyone else's.
"""

import uuid

from sqlalchemy import select

from app.models.campaign import CampaignMember, MemberRole
from app.models.session_attendance import SessionAttendance
from app.models.session_note import NoteVisibility, SessionNote
from app.models.user import User
from app.services import account_deletion_service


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


async def _public_note(db, session, author: User, content: str) -> None:
    db.add(
        SessionNote(
            session_id=session.id,
            user_id=author.id,
            content=content,
            visibility=NoteVisibility.public,
        )
    )
    await db.flush()


async def _tombstone_notes(db, session_id) -> list[SessionNote]:
    tomb = await account_deletion_service._ensure_tombstone(db)
    return list(
        (
            await db.execute(
                select(SessionNote).where(
                    SessionNote.session_id == session_id,
                    SessionNote.user_id == tomb.id,
                )
            )
        )
        .scalars()
        .all()
    )


# ── Notes: merged, not discarded ──────────────────────────────────────────────


async def test_a_second_leavers_note_is_kept_not_deleted(
    db, campaign, gm_user, confirmed_session
):
    """The issue's scenario: two GMs leave months apart.

    Run against the unfixed service and this fails — the second note is gone,
    indistinguishable from never having been written.
    """
    first = await _member(db, campaign, "First Leaver")
    second = await _member(db, campaign, "Second Leaver")
    await _public_note(db, confirmed_session, first, "The first GM's account.")
    await _public_note(db, confirmed_session, second, "The second GM's account.")
    await db.commit()

    await account_deletion_service.delete_user_account(db, first, actor_id=gm_user.id)
    await account_deletion_service.delete_user_account(db, second, actor_id=gm_user.id)

    notes = await _tombstone_notes(db, confirmed_session.id)
    assert len(notes) == 1, "the constraint still permits only one tombstone note"
    merged = notes[0].content
    assert "The first GM's account." in merged
    assert "The second GM's account." in merged


async def test_a_merged_note_is_not_counted_as_lost(
    db, campaign, gm_user, confirmed_session
):
    """The count has to distinguish preserved from destroyed.

    An earlier draft returned "collisions handled" here, which reported the
    same number whether the text was merged or deleted — a number that cannot
    tell the two apart is worse than none, because the audit entry then
    testifies to something it never checked.
    """
    first = await _member(db, campaign, "First Leaver")
    second = await _member(db, campaign, "Second Leaver")
    await _public_note(db, confirmed_session, first, "First.")
    await _public_note(db, confirmed_session, second, "Second.")
    await db.commit()

    await account_deletion_service.delete_user_account(db, first, actor_id=gm_user.id)
    counts = await account_deletion_service.delete_user_account(
        db, second, actor_id=gm_user.id
    )

    assert counts["shared_notes_lost"] == 0
    # Asserted together: "nothing was lost" is only true if the text is there.
    notes = await _tombstone_notes(db, confirmed_session.id)
    assert "First." in notes[0].content
    assert "Second." in notes[0].content


async def test_a_single_deletion_merges_nothing(
    db, campaign, gm_user, confirmed_session
):
    """The tombstone owns nothing on the first pass, so there is no collision.

    Without this, "the note survived" would hold for a merge path that never
    ran — the common case is a plain repoint.
    """
    only = await _member(db, campaign, "Only Leaver")
    await _public_note(db, confirmed_session, only, "The only account.")
    await db.commit()

    counts = await account_deletion_service.delete_user_account(
        db, only, actor_id=gm_user.id
    )

    assert counts["shared_notes_lost"] == 0
    notes = await _tombstone_notes(db, confirmed_session.id)
    assert notes[0].content == "The only account."


async def test_an_empty_colliding_note_adds_no_separator(
    db, campaign, gm_user, confirmed_session
):
    """A blank note must not leave a dangling rule in the merged text."""
    first = await _member(db, campaign, "First Leaver")
    second = await _member(db, campaign, "Second Leaver")
    await _public_note(db, confirmed_session, first, "Real content.")
    await _public_note(db, confirmed_session, second, "   ")
    await db.commit()

    await account_deletion_service.delete_user_account(db, first, actor_id=gm_user.id)
    await account_deletion_service.delete_user_account(db, second, actor_id=gm_user.id)

    notes = await _tombstone_notes(db, confirmed_session.id)
    assert notes[0].content == "Real content."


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
