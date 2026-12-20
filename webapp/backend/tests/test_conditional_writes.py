"""Concurrent edits stop silently clobbering each other (#403).

Every mutable row was last-write-wins with no version check, so two writers
moments apart meant one edit simply vanished — no error, no merge, no trace.

The scenario the issue is built around, and the first test below: a player
opens the session on a laptop, types notes from their phone all evening via
the Discord `/note` command (which appends server-side), then clicks Save on
the laptop out of habit. The laptop replaces the whole note with what it
loaded before the session, and the evening is gone.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models.session_note import NOTE_GM, SessionNote


async def _note(db, session_id, user_id, visibility=NOTE_GM):
    # A GM's "private" on the old page is the GMs' note now (D97), which the
    # GM who first saved it created.
    return await db.scalar(
        select(SessionNote).where(
            SessionNote.session_id == session_id,
            SessionNote.user_id == user_id,
            SessionNote.visibility == visibility,
        )
    )


# ── The issue's scenario ──────────────────────────────────────────────────────


async def test_a_stale_laptop_save_cannot_erase_notes_typed_from_a_phone(
    gm_client, db, confirmed_session, gm_user
):
    """The acceptance criterion, end to end.

    Run against the unfixed endpoint and this fails: the PUT succeeds, and the
    crypt line — captured live over Discord — is gone with a 200 response.
    """
    # The laptop opens the session and reads the note as it stands.
    r = await gm_client.put(
        f"/api/sessions/{confirmed_session.id}/my-note",
        json={
            "content": "Pre-session prep: ask about the lever.",
            "visibility": "private",
        },
    )
    assert r.status_code == 200
    as_loaded_by_the_laptop = r.json()["updated_at"]

    # Mid-session, the bot appends from the phone. This is the bot's own code
    # path — a server-side append, which is already correct.
    note = await _note(db, confirmed_session.id, gm_user.id)
    note.content = note.content + "\nFound a hidden lever in the crypt"
    note.updated_at = datetime.now(timezone.utc)
    await db.commit()

    # End of the night: the laptop still shows the pre-session text and Save
    # is clicked out of habit.
    r = await gm_client.put(
        f"/api/sessions/{confirmed_session.id}/my-note",
        json={
            "content": "Pre-session prep: ask about the lever.",
            "visibility": "private",
            "expected_updated_at": as_loaded_by_the_laptop,
        },
    )

    assert r.status_code == 409
    assert "changed this note after you opened it" in r.json()["detail"]

    note = await _note(db, confirmed_session.id, gm_user.id)
    await db.refresh(note)
    assert "Found a hidden lever in the crypt" in note.content


async def test_a_save_from_a_current_view_still_works(
    gm_client, db, confirmed_session, gm_user
):
    """The guard must not make ordinary editing harder.

    Load, edit, save — the common path, and the one that would break if the
    token were compared too strictly (a timestamp mangled in a round-trip
    would fail here rather than in a race nobody reproduces).
    """
    r = await gm_client.put(
        f"/api/sessions/{confirmed_session.id}/my-note",
        json={"content": "First draft.", "visibility": "private"},
    )
    current = r.json()["updated_at"]

    r = await gm_client.put(
        f"/api/sessions/{confirmed_session.id}/my-note",
        json={
            "content": "First draft, now corrected.",
            "visibility": "private",
            "expected_updated_at": current,
        },
    )

    assert r.status_code == 200
    assert r.json()["content"] == "First draft, now corrected."


async def test_a_first_note_needs_no_token(gm_client, confirmed_session):
    """There is no version to claim before the row exists."""
    r = await gm_client.put(
        f"/api/sessions/{confirmed_session.id}/my-note",
        json={"content": "A brand new note.", "visibility": "private"},
    )
    assert r.status_code == 200


async def test_a_client_that_sends_no_token_is_not_blocked(
    gm_client, db, confirmed_session, gm_user
):
    """Deliberate: the token is optional.

    The bot's append path needs none and older clients keep working. Requiring
    it would be a breaking API change for a guarantee that is purely additive —
    the clients that do full replacements are the ones that send it.
    """
    await gm_client.put(
        f"/api/sessions/{confirmed_session.id}/my-note",
        json={"content": "Original.", "visibility": "private"},
    )
    note = await _note(db, confirmed_session.id, gm_user.id)
    note.content = "Changed by someone else"
    note.updated_at = datetime.now(timezone.utc)
    await db.commit()

    r = await gm_client.put(
        f"/api/sessions/{confirmed_session.id}/my-note",
        json={"content": "No token sent.", "visibility": "private"},
    )
    assert r.status_code == 200


async def test_a_token_for_a_note_that_no_longer_exists_is_a_conflict(
    gm_client, db, confirmed_session, gm_user
):
    """Claiming a version of a deleted row is exactly as stale as any other."""
    r = await gm_client.put(
        f"/api/sessions/{confirmed_session.id}/my-note",
        json={"content": "Soon to be deleted.", "visibility": "private"},
    )
    token = r.json()["updated_at"]

    note = await _note(db, confirmed_session.id, gm_user.id)
    await db.delete(note)
    await db.commit()

    r = await gm_client.put(
        f"/api/sessions/{confirmed_session.id}/my-note",
        json={
            "content": "Written over nothing.",
            "visibility": "private",
            "expected_updated_at": token,
        },
    )
    assert r.status_code == 409


# ── The session itself ────────────────────────────────────────────────────────


async def test_the_session_version_token_is_exposed(gm_client, confirmed_session):
    """It has existed on the model since #107 and was never sent to anyone.

    Without it no client can compare-and-swap even if it wants to, which is why
    the issue lists exposing it as its own acceptance criterion.
    """
    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}")
    assert r.status_code == 200
    assert r.json()["updated_at"] is not None


async def test_a_stale_summary_edit_is_refused(gm_client, db, confirmed_session):
    """Two GMs on the same summary, or a GM racing process_audio."""
    confirmed_session.summary = "The summary as generated."
    await db.commit()

    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}")
    stale_token = r.json()["updated_at"]

    r = await gm_client.patch(
        f"/api/sessions/{confirmed_session.id}",
        json={"summary": "Edited by the first GM.", "expected_updated_at": stale_token},
    )
    assert r.status_code == 200

    # The second GM's page still holds the token from before that edit.
    r = await gm_client.patch(
        f"/api/sessions/{confirmed_session.id}",
        json={
            "summary": "Edited by the second GM, over the top.",
            "expected_updated_at": stale_token,
        },
    )

    assert r.status_code == 409
    await db.refresh(confirmed_session)
    assert confirmed_session.summary == "Edited by the first GM."


async def test_a_session_edit_with_a_current_token_succeeds(
    gm_client, db, confirmed_session
):
    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}")
    token = r.json()["updated_at"]

    r = await gm_client.patch(
        f"/api/sessions/{confirmed_session.id}",
        json={"title": "A new title", "expected_updated_at": token},
    )

    assert r.status_code == 200
    assert r.json()["title"] == "A new title"


# ── Beat notes ────────────────────────────────────────────────────────────────


async def test_stale_beat_notes_are_refused(gm_client, db, campaign, confirmed_session):
    """Two tabs on the GM's planning notes was the same silent overwrite."""
    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}")
    stale_token = r.json()["updated_at"]

    url = (
        f"/api/campaigns/{campaign.id}/planning/sessions/"
        f"{confirmed_session.id}/beat-notes"
    )
    r = await gm_client.patch(
        url, json={"beat_notes": "Tab one's plan.", "expected_updated_at": stale_token}
    )
    assert r.status_code == 200

    r = await gm_client.patch(
        url, json={"beat_notes": "Tab two's plan.", "expected_updated_at": stale_token}
    )

    assert r.status_code == 409
    await db.refresh(confirmed_session)
    assert confirmed_session.beat_notes == "Tab one's plan."


# ── The comparison itself ─────────────────────────────────────────────────────


def test_a_naive_timestamp_is_read_as_utc():
    """A naive datetime from a client must not raise on comparison.

    Every timestamp in this codebase is stored UTC, so treating naive input as
    UTC is the only reading that is ever right — and crashing on it would turn
    a concurrency guard into a 500.
    """
    from app.concurrency import require_unmodified_since

    aware = datetime(2026, 5, 2, 15, 30, tzinfo=timezone.utc)
    naive = datetime(2026, 5, 2, 15, 30)

    require_unmodified_since(aware, naive, what="thing")  # must not raise


def test_a_difference_of_microseconds_is_still_a_conflict():
    """Exact equality, because these survive a JSON round-trip intact."""
    import pytest
    from fastapi import HTTPException

    from app.concurrency import require_unmodified_since

    current = datetime(2026, 5, 2, 15, 30, 0, 1, tzinfo=timezone.utc)
    expected = current - timedelta(microseconds=1)

    with pytest.raises(HTTPException) as exc:
        require_unmodified_since(current, expected, what="thing")
    assert exc.value.status_code == 409
