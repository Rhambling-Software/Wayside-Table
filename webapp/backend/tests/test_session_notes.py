"""A session's notes: one model, three audiences (D30, D97, D98, D106).

``GET /sessions/{id}/notes``, ``PUT …/notes/{audience}``, the history of the
shared notes and putting a version back — and the paths the old session page,
the Sessions list, the bot and the export still use, which now read and write
the same notes.

The rule under test (D97): a player writes "Just me and the GM" (``mine``) or
"The table"; a GM writes "GMs only" or "The table"; anyone at the table edits
the table note; nothing is ever hidden from the GMs; every save of a shared
note is kept and can be put back.

One signed-in client per test (see conftest): a "the GM sees it, the player
does not" pair is two tests.
"""

import io
import json
import uuid
import zipfile
from datetime import datetime, timezone

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import Session
from app.models.session_note import (
    NOTE_GM,
    NOTE_MINE,
    NOTE_TABLE,
    SessionNote,
    SessionNoteVersion,
)
from app.models.user import User
from app.services import session_note_service
from tests.import_answer import import_answer


async def _save(db, session, author: User, audience: str, content: str):
    return await session_note_service.save(
        db, session, audience, content, actor_id=author.id
    )


def _url(session, *rest: str) -> str:
    return "/".join([f"/api/sessions/{session.id}/notes", *rest]).rstrip("/")


async def _note(db, session, audience, user_id=None) -> SessionNote | None:
    query = select(SessionNote).where(
        SessionNote.session_id == session.id, SessionNote.visibility == audience
    )
    if user_id is not None:
        query = query.where(SessionNote.user_id == user_id)
    return await db.scalar(query)


async def _versions(db, note) -> list[SessionNoteVersion]:
    return list(
        (
            await db.scalars(
                select(SessionNoteVersion)
                .where(SessionNoteVersion.note_id == note.id)
                .order_by(SessionNoteVersion.created_at)
            )
        ).all()
    )


# ── Reading: who gets what (D97, D106) ───────────────────────────────────────


async def test_a_player_reads_their_own_note_and_the_tables_and_nothing_else(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    gm_user: User,
    player_user: User,
):
    await _save(db, confirmed_session, player_user, NOTE_MINE, "Ossian owes a favour.")
    await _save(db, confirmed_session, gm_user, NOTE_TABLE, "Snacks: Priya.")
    await _save(db, confirmed_session, gm_user, NOTE_GM, "The ferryman is a spy.")

    r = await player_client.get(_url(confirmed_session))

    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"mine", "table"}
    assert body["mine"]["content"] == "Ossian owes a favour."
    assert body["table"]["content"] == "Snacks: Priya."
    assert body["table"]["updated_by"] == {"id": str(gm_user.id), "name": "Test GM"}
    assert "spy" not in r.text


async def test_a_gm_reads_the_gms_note_and_every_players_own(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    gm_user: User,
    player_user: User,
):
    """D97/D106: nothing is ever hidden from the GMs."""
    await _save(db, confirmed_session, player_user, NOTE_MINE, "Ossian owes a favour.")
    await _save(db, confirmed_session, gm_user, NOTE_GM, "The ferryman is a spy.")

    r = await gm_client.get(_url(confirmed_session))

    assert r.status_code == 200
    body = r.json()
    assert body["mine"] is None  # a GM has no "just me"
    assert body["table"] is None
    assert body["gm"]["content"] == "The ferryman is a spy."
    assert body["players"] == [
        {
            "user": {"id": str(player_user.id), "name": "Test Player"},
            "content": "Ossian owes a favour.",
            "updated_at": body["players"][0]["updated_at"],
        }
    ]


async def test_someone_outside_the_campaign_reads_and_writes_nothing(
    admin_client: AsyncClient, campaign: Campaign, confirmed_session: Session
):
    assert (await admin_client.get(_url(confirmed_session))).status_code == 403
    r = await admin_client.put(
        _url(confirmed_session, "table"),
        json={"content": "x", "expected_updated_at": None},
    )
    assert r.status_code == 403
    r = await admin_client.get(_url(confirmed_session, "table", "versions"))
    assert r.status_code == 403


# ── Writing: who may write which ─────────────────────────────────────────────


async def test_a_player_writes_their_own_note_and_it_keeps_no_history(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    player_user: User,
):
    r = await player_client.put(
        _url(confirmed_session, "mine"),
        json={"content": "Ask about the lantern.", "expected_updated_at": None},
    )

    assert r.status_code == 200
    assert r.json()["content"] == "Ask about the lantern."
    assert r.json()["updated_by"]["id"] == str(player_user.id)
    note = await _note(db, confirmed_session, NOTE_MINE, player_user.id)
    assert await _versions(db, note) == []


async def test_a_player_cannot_write_the_gms_note(
    player_client: AsyncClient, campaign_with_player: Campaign, confirmed_session
):
    r = await player_client.put(
        _url(confirmed_session, "gm"),
        json={"content": "Let me in.", "expected_updated_at": None},
    )
    assert r.status_code == 403


async def test_a_gm_has_no_just_me_note(gm_client: AsyncClient, confirmed_session):
    r = await gm_client.put(
        _url(confirmed_session, "mine"),
        json={"content": "Mine.", "expected_updated_at": None},
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "A GM's notes are for GMs only or the table."


async def test_anyone_at_the_table_edits_the_table_note_and_every_save_is_kept(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    gm_user: User,
    player_user: User,
):
    first = await _save(db, confirmed_session, gm_user, NOTE_TABLE, "Dana's draft.")

    r = await player_client.put(
        _url(confirmed_session, "table"),
        json={
            "content": "Dana's draft, and Priya's line.",
            "expected_updated_at": first.updated_at.isoformat(),
        },
    )

    assert r.status_code == 200
    assert r.json()["updated_by"]["name"] == "Test Player"
    note = await _note(db, confirmed_session, NOTE_TABLE)
    assert note.user_id == gm_user.id  # created by
    assert note.updated_by_id == player_user.id  # last changed by
    versions = await _versions(db, note)
    assert [(v.text, v.created_by, v.source) for v in versions] == [
        ("Dana's draft.", gm_user.id, "edit"),
        ("Dana's draft, and Priya's line.", player_user.id, "edit"),
    ]


async def test_an_empty_save_clears_a_shared_note_and_the_history_shows_it(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session, gm_user
):
    note = await _save(db, confirmed_session, gm_user, NOTE_GM, "Something.")

    r = await gm_client.put(
        _url(confirmed_session, "gm"),
        json={"content": "", "expected_updated_at": note.updated_at.isoformat()},
    )

    assert r.status_code == 200
    assert r.json()["content"] == ""
    assert [v.text for v in await _versions(db, note)] == ["Something.", ""]


async def test_moving_notes_in_says_so_in_the_history(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session
):
    """SESS-5's "Move these notes" is a save with ``source: moved``."""
    r = await gm_client.put(
        _url(confirmed_session, "table"),
        json={
            "content": "From the cancelled one.",
            "expected_updated_at": None,
            "source": "moved",
        },
    )

    assert r.status_code == 200
    note = await _note(db, confirmed_session, NOTE_TABLE)
    assert [v.source for v in await _versions(db, note)] == ["moved"]


# ── Someone else saved first: the 409 carries their note ─────────────────────


async def test_a_save_over_someone_elses_newer_note_is_a_409_with_theirs(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    player_user: User,
):
    """The page loaded no table note; Priya wrote one meanwhile. "Show me
    hers" needs her note in the refusal."""
    await _save(db, confirmed_session, player_user, NOTE_TABLE, "Priya's version.")

    r = await gm_client.put(
        _url(confirmed_session, "table"),
        json={"content": "Dana's version.", "expected_updated_at": None},
    )

    assert r.status_code == 409
    body = r.json()
    assert body["detail"].startswith(
        "Test Player saved this note while you were writing."
    )
    assert body["current"]["content"] == "Priya's version."
    assert body["current"]["updated_by"]["id"] == str(player_user.id)
    note = await _note(db, confirmed_session, NOTE_TABLE)
    assert note.content == "Priya's version."


async def test_a_stale_token_is_a_409_too(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session, gm_user
):
    await _save(db, confirmed_session, gm_user, NOTE_GM, "Now.")

    r = await gm_client.put(
        _url(confirmed_session, "gm"),
        json={
            "content": "Then.",
            "expected_updated_at": datetime(
                2020, 1, 1, tzinfo=timezone.utc
            ).isoformat(),
        },
    )

    assert r.status_code == 409
    assert r.json()["current"]["content"] == "Now."
    assert "You saved this note somewhere else" in r.json()["detail"]


async def test_the_token_is_required_even_when_null(gm_client, confirmed_session):
    """New endpoint, no older clients: saying nothing is not "write anyway"."""
    r = await gm_client.put(_url(confirmed_session, "table"), json={"content": "x"})
    assert r.status_code == 422


# ── Versions and putting one back ────────────────────────────────────────────


async def test_anyone_at_the_table_lists_the_table_notes_versions(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    gm_user: User,
    player_user: User,
):
    await _save(db, confirmed_session, gm_user, NOTE_TABLE, "One.")
    await _save(db, confirmed_session, player_user, NOTE_TABLE, "Two.")

    r = await player_client.get(_url(confirmed_session, "table", "versions"))

    assert r.status_code == 200
    items = r.json()
    assert [(i["text"], i["showing"]) for i in items] == [
        ("Two.", True),
        ("One.", False),
    ]
    assert items[0]["created_by"]["name"] == "Test Player"
    assert items[1]["created_by"]["name"] == "Test GM"


async def test_a_player_cannot_list_the_gms_notes_versions(
    player_client: AsyncClient, campaign_with_player: Campaign, confirmed_session
):
    r = await player_client.get(_url(confirmed_session, "gm", "versions"))
    assert r.status_code == 403


async def test_a_gm_lists_the_gms_notes_versions(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session, gm_user
):
    await _save(db, confirmed_session, gm_user, NOTE_GM, "Plan A.")

    r = await gm_client.get(_url(confirmed_session, "gm", "versions"))

    assert r.status_code == 200
    assert [i["text"] for i in r.json()] == ["Plan A."]


async def test_a_just_me_note_has_no_versions(
    player_client: AsyncClient, campaign_with_player: Campaign, confirmed_session
):
    r = await player_client.get(_url(confirmed_session, "mine", "versions"))
    assert r.status_code == 422


async def test_putting_a_version_back_shows_it_again_and_says_who(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    gm_user: User,
    player_user: User,
):
    await _save(db, confirmed_session, gm_user, NOTE_TABLE, "The good one.")
    note = await _save(db, confirmed_session, gm_user, NOTE_TABLE, "The mistake.")
    first = (await _versions(db, note))[0]

    r = await player_client.post(
        _url(confirmed_session, "table", "versions", str(first.id), "put-back"),
        json={"expected_updated_at": note.updated_at.isoformat()},
    )

    assert r.status_code == 200
    body = r.json()
    assert body["changed"] is True
    assert body["note"]["content"] == "The good one."
    assert body["note"]["updated_by"]["id"] == str(player_user.id)
    assert body["version"]["source"] == "put_back"
    assert body["version"]["restored_from_id"] == str(first.id)
    assert body["version"]["showing"] is True
    await db.refresh(note)
    assert note.content == "The good one."
    assert [v.source for v in await _versions(db, note)] == ["edit", "edit", "put_back"]


async def test_putting_back_the_version_showing_changes_nothing(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session, gm_user
):
    note = await _save(db, confirmed_session, gm_user, NOTE_GM, "Only.")
    only = (await _versions(db, note))[0]

    r = await gm_client.post(
        _url(confirmed_session, "gm", "versions", str(only.id), "put-back"),
        json={"expected_updated_at": note.updated_at.isoformat()},
    )

    assert r.status_code == 200
    assert r.json()["changed"] is False
    assert r.json()["version"] is None
    assert len(await _versions(db, note)) == 1


async def test_putting_back_over_a_newer_save_is_a_409_with_it(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session, gm_user
):
    first = await _save(db, confirmed_session, gm_user, NOTE_GM, "One.")
    loaded = first.updated_at
    await _save(db, confirmed_session, gm_user, NOTE_GM, "Two.")
    version = (await _versions(db, first))[0]

    r = await gm_client.post(
        _url(confirmed_session, "gm", "versions", str(version.id), "put-back"),
        json={"expected_updated_at": loaded.isoformat()},
    )

    assert r.status_code == 409
    assert r.json()["current"]["content"] == "Two."


async def test_a_version_of_another_note_cannot_be_put_back(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session, gm_user
):
    gm_note = await _save(db, confirmed_session, gm_user, NOTE_GM, "GMs only.")
    table = await _save(db, confirmed_session, gm_user, NOTE_TABLE, "Table.")
    gm_version = (await _versions(db, gm_note))[0]

    r = await gm_client.post(
        _url(confirmed_session, "table", "versions", str(gm_version.id), "put-back"),
        json={"expected_updated_at": table.updated_at.isoformat()},
    )

    assert r.status_code == 404


async def test_a_player_cannot_put_back_the_gms_note(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    gm_user: User,
):
    note = await _save(db, confirmed_session, gm_user, NOTE_GM, "Secret.")
    version = (await _versions(db, note))[0]

    r = await player_client.post(
        _url(confirmed_session, "gm", "versions", str(version.id), "put-back"),
        json={"expected_updated_at": note.updated_at.isoformat()},
    )

    assert r.status_code == 403


# ── The old page, until lane 4's pages replace it ────────────────────────────


async def test_the_old_pages_session_notes_are_the_table_note(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session, gm_user
):
    """``PATCH {session_notes}`` saves the table note, versioned, with who, and
    ``SessionResponse.session_notes`` reads it back."""
    r = await gm_client.patch(
        f"/api/sessions/{confirmed_session.id}",
        json={"session_notes": "Written on the old page."},
    )

    assert r.status_code == 200
    assert r.json()["session_notes"] == "Written on the old page."
    note = await _note(db, confirmed_session, NOTE_TABLE)
    assert note.updated_by_id == gm_user.id
    assert [v.text for v in await _versions(db, note)] == ["Written on the old page."]

    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}")
    assert r.json()["session_notes"] == "Written on the old page."


async def test_a_player_sees_the_table_note_as_the_sessions_notes(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    player_user: User,
):
    await _save(db, confirmed_session, player_user, NOTE_TABLE, "Priya wrote this.")

    r = await player_client.get(f"/api/sessions/{confirmed_session.id}")

    assert r.json()["session_notes"] == "Priya wrote this."


async def test_the_old_pages_gm_notes_are_the_gms_and_the_tables(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    """A GM's old "private" is the GMs' note; their "public" the table's."""
    await gm_client.put(
        f"/api/sessions/{confirmed_session.id}/my-note",
        json={"content": "Only for us.", "visibility": "private"},
    )
    await gm_client.put(
        f"/api/sessions/{confirmed_session.id}/my-note",
        json={"content": "For everyone.", "visibility": "public"},
    )

    r = await gm_client.get(f"/api/sessions/{confirmed_session.id}/my-notes")

    assert r.status_code == 200
    by_visibility = {n["visibility"]: n["content"] for n in r.json()}
    assert by_visibility == {"private": "Only for us.", "public": "For everyone."}
    assert (await _note(db, confirmed_session, NOTE_GM)).content == "Only for us."
    assert (await _note(db, confirmed_session, NOTE_TABLE)).content == "For everyone."


async def test_the_old_pages_player_note_is_their_own_and_public_is_downgraded(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    player_user: User,
):
    r = await player_client.put(
        f"/api/sessions/{confirmed_session.id}/my-note",
        json={"content": "Trying public.", "visibility": "public"},
    )

    assert r.status_code == 200
    assert r.json()["visibility"] == "private"
    mine = await _note(db, confirmed_session, NOTE_MINE, player_user.id)
    assert mine.content == "Trying public."
    assert await _note(db, confirmed_session, NOTE_TABLE) is None

    r = await player_client.get(f"/api/sessions/{confirmed_session.id}/my-notes")
    assert [n["visibility"] for n in r.json()] == ["private"]


# ── The bot ──────────────────────────────────────────────────────────────────


async def test_a_players_note_from_discord_goes_to_their_own_note(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    discord_link: PlatformLink,
    player_user: User,
):
    for line in ("Line one.", "Line two."):
        r = await bot_client.post(
            f"/api/bot/sessions/{confirmed_session.id}/notes",
            json={"discord_user_id": discord_link.platform_user_id, "note": line},
        )
        assert r.status_code == 201
        assert r.json() == {"detail": "Note saved"}

    mine = await _note(db, confirmed_session, NOTE_MINE, player_user.id)
    assert mine.content == "Line one.\nLine two."


async def test_a_gms_note_from_discord_goes_to_the_gms_note(
    bot_client: AsyncClient,
    db: AsyncSession,
    confirmed_session: Session,
    gm_user: User,
):
    """A GM has no "just me" (D97), so their /note lines join the GMs' note,
    versioned like any save of it."""
    db.add(
        PlatformLink(
            user_id=gm_user.id,
            platform=PlatformType.discord,
            platform_user_id="discord-gm-777",
            verified_at=datetime.now(timezone.utc),
        )
    )
    await db.flush()

    r = await bot_client.post(
        f"/api/bot/sessions/{confirmed_session.id}/notes",
        json={"discord_user_id": "discord-gm-777", "note": "Spy confirmed."},
    )

    assert r.status_code == 201
    note = await _note(db, confirmed_session, NOTE_GM)
    assert note.content == "Spy confirmed."
    assert [v.created_by for v in await _versions(db, note)] == [gm_user.id]
    assert await _note(db, confirmed_session, NOTE_MINE) is None


async def test_the_bots_recap_reads_the_table_note(
    bot_client: AsyncClient, db: AsyncSession, confirmed_session: Session, gm_user
):
    await _save(db, confirmed_session, gm_user, NOTE_TABLE, "Snacks: Priya.")
    await _save(db, confirmed_session, gm_user, NOTE_GM, "Not for the recap.")

    r = await bot_client.get(f"/api/bot/sessions/{confirmed_session.id}/summary")

    assert r.status_code == 200
    assert r.json()["session_notes"] == "Snacks: Priya."


# ── Export and import ────────────────────────────────────────────────────────


async def _export(client: AsyncClient, campaign: Campaign) -> zipfile.ZipFile:
    r = await client.get(f"/api/campaigns/{campaign.id}/export")
    assert r.status_code == 200
    return zipfile.ZipFile(io.BytesIO(r.content))


async def _import(client: AsyncClient, data: dict) -> uuid.UUID:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("data.json", json.dumps(data))
    r = import_answer(
        await client.post(
            "/api/campaigns/import",
            files={"file": ("export.zip", buf.getvalue(), "application/zip")},
        )
    )
    assert r.status_code in (200, 201), r.text
    return uuid.UUID(r.json()["id"])


async def _imported_notes(db, campaign_id) -> dict[str, SessionNote]:
    session = await db.scalar(select(Session).where(Session.campaign_id == campaign_id))
    notes = (
        await db.scalars(
            select(SessionNote).where(SessionNote.session_id == session.id)
        )
    ).all()
    return {n.visibility: n for n in notes}


async def test_the_export_carries_the_three_audiences(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    gm_user: User,
    player_user: User,
):
    await _save(db, confirmed_session, player_user, NOTE_MINE, "Priya's own.")
    await _save(db, confirmed_session, gm_user, NOTE_TABLE, "For everyone.")
    await _save(db, confirmed_session, player_user, NOTE_TABLE, "For everyone, edited.")
    await _save(db, confirmed_session, gm_user, NOTE_GM, "For the GMs.")

    zf = await _export(gm_client, campaign_with_player)
    data = json.loads(zf.read("data.json"))

    assert data["schema_version"] == "20"
    [session] = data["sessions"]
    assert "session_notes" not in session
    notes = {n["visibility"]: n for n in session["notes"]}
    assert set(notes) == {"mine", "table", "gm"}
    assert notes["table"]["content"] == "For everyone, edited."
    assert (
        notes["table"]["author_member_key"] != notes["table"]["updated_by_member_key"]
    )
    readme = [name for name in zf.namelist() if name.startswith("sessions/")]
    assert "## Notes\n\nFor everyone, edited." in zf.read(readme[0]).decode()
    assert "For the GMs." not in zf.read(readme[0]).decode()


async def test_an_export_imports_back_into_the_same_notes(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    gm_user: User,
    player_user: User,
):
    await _save(db, confirmed_session, gm_user, NOTE_TABLE, "For everyone.")
    await _save(db, confirmed_session, gm_user, NOTE_GM, "For the GMs.")
    await _save(db, confirmed_session, player_user, NOTE_MINE, "Priya's own.")
    zf = await _export(gm_client, campaign_with_player)

    new_id = await _import(gm_client, json.loads(zf.read("data.json")))

    notes = await _imported_notes(db, new_id)
    assert set(notes) == {NOTE_TABLE, NOTE_GM}
    assert notes[NOTE_TABLE].content == "For everyone."
    # Priya's note has no account to belong to in the new campaign, so it
    # joins the GMs' note under her name (D106).
    assert notes[NOTE_GM].content == "For the GMs.\n\n— Test Player\nPriya's own."
    assert [v.source for v in await _versions(db, notes[NOTE_TABLE])] == ["legacy"]


async def test_an_old_export_imports_as_the_upgrade_maps_it(
    gm_client: AsyncClient, db: AsyncSession
):
    """A v10 bundle: ``session_notes``, two GMs' public notes, private notes."""
    new_id = await _import(
        gm_client,
        {
            "schema_version": "10",
            "campaign": {"name": "The Amberwake Accord"},
            "members": [
                {"key": "0", "display_name": "Dana Whitlock", "role": "gm"},
                {"key": "1", "display_name": "Tomas Reyes", "role": "gm"},
                {"key": "2", "display_name": "Priya Raghunathan", "role": "player"},
            ],
            "sessions": [
                {
                    "key": "0",
                    "title": "The toll house",
                    "status": "completed",
                    "scheduling_mode": "direct",
                    "session_notes": "Signed at dusk.",
                    "notes": [
                        {
                            "author_member_key": "0",
                            "content": "Dana's recap.",
                            "visibility": "public",
                        },
                        {
                            "author_member_key": "1",
                            "content": "Tomas's recap.",
                            "visibility": "public",
                        },
                        {
                            "author_member_key": "0",
                            "content": "The ferryman is a spy.",
                            "visibility": "private",
                        },
                        {
                            "author_member_key": "2",
                            "content": "Ossian owes a favour.",
                            "visibility": "private",
                        },
                    ],
                }
            ],
        },
    )

    notes = await _imported_notes(db, new_id)
    assert notes[NOTE_TABLE].content == (
        "— Session notes\nSigned at dusk.\n\n"
        "— Dana Whitlock\nDana's recap.\n\n"
        "— Tomas Reyes\nTomas's recap."
    )
    assert notes[NOTE_GM].content == (
        "— Dana Whitlock\nThe ferryman is a spy.\n\n"
        "— Priya Raghunathan\nOssian owes a favour."
    )
