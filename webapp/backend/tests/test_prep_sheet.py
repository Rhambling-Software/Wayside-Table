"""A session's prep sheet: ``GET`` and ``PATCH /api/sessions/{id}/prep``
(lane 6 PR 1a, #732, D38–D40).

The sheet is made lazily, on its first save, and has its own ``version`` for
autosave's conflicts (D40): a stale save is a 409 that carries the sheet as
the other window left it, so the page can offer "Keep mine" or "Use the other
window's". The beats stay in ``sessions.beat_notes``, a named contract, and
are read and written under the sheet's version. Every GM of the campaign may
open it (P7).

``carried`` is what rides onto this sheet from earlier sheets: every pin, from
its own session on, whether or not it ever reached a shelf (P3).
"""

import uuid
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.lore_entry import LoreEntry, LoreType
from app.models.prep_sheet import PrepSheet
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.shelf_pin import ShelfPin
from app.models.user import User


def _prep(session: Session) -> str:
    return f"/api/sessions/{session.id}/prep"


def _session(
    campaign: Campaign,
    gm_user: User,
    *,
    days: int,
    title: str,
    status: SessionStatus = SessionStatus.confirmed,
    summary: str | None = None,
) -> Session:
    return Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=status,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=days),
        created_by=gm_user.id,
        summary=summary,
    )


async def _user(db: AsyncSession, name: str) -> User:
    user = User(
        oidc_sub=f"{name}-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name=name,
        email=f"{name.lower()}@test.example",
        is_admin=False,
    )
    db.add(user)
    await db.flush()
    return user


# ── Reading a sheet nobody has written ───────────────────────────────────────


async def test_a_new_sheet_reads_empty_at_version_zero(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    confirmed_session.beat_notes = "1. The ferry is late."
    await db.flush()

    resp = await gm_client.get(_prep(confirmed_session))

    assert resp.status_code == 200
    body = resp.json()
    assert body["version"] == 0
    assert body["want"] is None
    # The beats are the session's, sheet or no sheet.
    assert body["beat_notes"] == "1. The ferry is late."
    assert body["plan"] is None
    assert body["plan_drafted_at"] is None
    assert body["plan_stale"] is False
    assert body["updated_by"] is None
    assert body["where_we_left"] is None
    assert body["carried"] == []
    assert body["session"]["id"] == str(confirmed_session.id)
    assert body["session"]["number"] == confirmed_session.number
    assert body["session"]["title"] == "Confirmed Session"
    assert body["session"]["status"] == "confirmed"
    # Reading made nothing.
    assert await db.scalar(select(PrepSheet)) is None


async def test_where_we_left_is_the_end_of_the_last_recap(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    played = _session(
        campaign,
        gm_user,
        days=-7,
        title="The coast road",
        status=SessionStatus.completed,
        summary="The party left Amberwake at dawn.\n\n"
        "At the ferry, Pike asked for twice the fare.\n\n"
        "They paid, and the river took them north.",
    )
    next_one = _session(campaign, gm_user, days=7, title="Sallow Reach")
    db.add_all([played, next_one])
    await db.flush()

    body = (await gm_client.get(_prep(next_one))).json()

    left = body["where_we_left"]
    assert left["session_id"] == str(played.id)
    assert left["number"] == played.number
    assert left["closing_paragraphs"] == [
        "At the ferry, Pike asked for twice the fare.",
        "They paid, and the river took them north.",
    ]


# ── Saving ───────────────────────────────────────────────────────────────────


async def test_the_first_save_makes_the_sheet(
    gm_client: AsyncClient,
    confirmed_session: Session,
    db: AsyncSession,
    gm_user: User,
):
    resp = await gm_client.patch(
        _prep(confirmed_session),
        json={
            "want": "  They finally meet the Duchess.  ",
            "beat_notes": "1. The toll bridge.\n2. The Duchess's barge.",
            "expected_version": 0,
        },
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["version"] == 1
    assert body["want"] == "They finally meet the Duchess."
    assert body["beat_notes"] == "1. The toll bridge.\n2. The Duchess's barge."
    assert body["updated_by"] == {"id": str(gm_user.id), "name": "Test GM"}
    assert body["updated_at"] is not None

    sheet = await db.scalar(
        select(PrepSheet).where(PrepSheet.session_id == confirmed_session.id)
    )
    assert sheet.campaign_id == confirmed_session.campaign_id
    assert sheet.version == 1
    # The beats live on the session, not the sheet.
    await db.refresh(confirmed_session)
    assert confirmed_session.beat_notes.startswith("1. The toll bridge.")

    again = (await gm_client.get(_prep(confirmed_session))).json()
    assert again["version"] == 1
    assert again["want"] == "They finally meet the Duchess."


async def test_each_save_moves_the_version_on(
    gm_client: AsyncClient, confirmed_session: Session
):
    first = await gm_client.patch(
        _prep(confirmed_session), json={"want": "A quiet night.", "expected_version": 0}
    )
    second = await gm_client.patch(
        _prep(confirmed_session),
        json={"beat_notes": "1. Nothing happens.", "expected_version": 1},
    )
    assert first.json()["version"] == 1
    assert second.status_code == 200
    body = second.json()
    assert body["version"] == 2
    # A field not sent is left alone.
    assert body["want"] == "A quiet night."
    assert body["beat_notes"] == "1. Nothing happens."


async def test_a_save_that_changes_nothing_keeps_the_version(
    gm_client: AsyncClient, confirmed_session: Session
):
    """Autosave may send what is already there; that is not a new version, so
    it can't set off a conflict in another window."""
    await gm_client.patch(
        _prep(confirmed_session), json={"want": "A quiet night.", "expected_version": 0}
    )
    same = await gm_client.patch(
        _prep(confirmed_session), json={"want": "A quiet night.", "expected_version": 1}
    )
    assert same.status_code == 200
    assert same.json()["version"] == 1


async def test_clearing_what_i_want(gm_client: AsyncClient, confirmed_session: Session):
    await gm_client.patch(
        _prep(confirmed_session), json={"want": "A quiet night.", "expected_version": 0}
    )
    cleared = await gm_client.patch(
        _prep(confirmed_session), json={"want": "   ", "expected_version": 1}
    )
    assert cleared.json()["want"] is None
    assert cleared.json()["version"] == 2


async def test_what_i_want_is_one_line_not_a_novel(
    gm_client: AsyncClient, confirmed_session: Session
):
    resp = await gm_client.patch(
        _prep(confirmed_session), json={"want": "x" * 2001, "expected_version": 0}
    )
    assert resp.status_code == 422


async def test_a_save_must_say_which_version_it_was_made_on(
    gm_client: AsyncClient, confirmed_session: Session
):
    resp = await gm_client.patch(_prep(confirmed_session), json={"want": "Hm."})
    assert resp.status_code == 422


# ── Changed in another window (D40) ──────────────────────────────────────────


async def test_a_stale_save_is_a_409_carrying_the_other_windows_sheet(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    await gm_client.patch(
        _prep(confirmed_session),
        json={"want": "From the laptop.", "expected_version": 0},
    )
    await gm_client.patch(
        _prep(confirmed_session),
        json={"want": "From the phone.", "expected_version": 1},
    )

    stale = await gm_client.patch(
        _prep(confirmed_session),
        json={"want": "The laptop again.", "expected_version": 1},
    )

    assert stale.status_code == 409
    body = stale.json()
    assert "another window" in body["detail"]
    assert body["current"]["version"] == 2
    assert body["current"]["want"] == "From the phone."
    # Wayside Table didn't save over it.
    sheet = await db.scalar(
        select(PrepSheet).where(PrepSheet.session_id == confirmed_session.id)
    )
    assert sheet.want == "From the phone."


async def test_two_first_saves_meet_as_a_conflict(
    gm_client: AsyncClient, confirmed_session: Session
):
    """Two windows open on a sheet nobody had written both start from version
    0. The second to save is the one that is stale."""
    await gm_client.patch(
        _prep(confirmed_session), json={"want": "First.", "expected_version": 0}
    )
    second = await gm_client.patch(
        _prep(confirmed_session), json={"want": "Second.", "expected_version": 0}
    )
    assert second.status_code == 409
    assert second.json()["current"]["want"] == "First."


async def test_the_old_beat_notes_editor_moves_the_sheets_version(
    gm_client: AsyncClient, confirmed_session: Session, campaign: Campaign
):
    """The beats have two editors until the old Prep page goes. A save from
    the old one is a change to the sheet, so the sheet's autosave meets it as
    a conflict rather than writing over it."""
    old = await gm_client.patch(
        f"/api/campaigns/{campaign.id}/planning/sessions/"
        f"{confirmed_session.id}/beat-notes",
        json={"beat_notes": "1. Written on the old page."},
    )
    assert old.status_code == 200

    sheet = (await gm_client.get(_prep(confirmed_session))).json()
    assert sheet["version"] == 1
    assert sheet["beat_notes"] == "1. Written on the old page."

    stale = await gm_client.patch(
        _prep(confirmed_session),
        json={"beat_notes": "1. Written on the sheet.", "expected_version": 0},
    )
    assert stale.status_code == 409


async def test_the_sheet_moves_the_old_editors_token(
    gm_client: AsyncClient, confirmed_session: Session, campaign: Campaign
):
    """And the other way: the old page's token is the session's
    ``updated_at``, so a beats save from the sheet moves it."""
    old_path = (
        f"/api/campaigns/{campaign.id}/planning/sessions/"
        f"{confirmed_session.id}/beat-notes"
    )
    token = (await gm_client.get(old_path)).json()["updated_at"]

    await gm_client.patch(
        _prep(confirmed_session),
        json={"beat_notes": "1. From the sheet.", "expected_version": 0},
    )

    stale = await gm_client.patch(
        old_path,
        json={"beat_notes": "1. From the old page.", "expected_updated_at": token},
    )
    assert stale.status_code == 409


# ── The plan goes stale when its inputs change (IS-329) ──────────────────────


async def test_changing_the_beats_after_a_draft_marks_the_plan_stale(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    await gm_client.patch(
        _prep(confirmed_session), json={"want": "A chase.", "expected_version": 0}
    )
    sheet = await db.scalar(
        select(PrepSheet).where(PrepSheet.session_id == confirmed_session.id)
    )
    # Stamped on every change to what a plan is drafted from (1b: a change
    # made while the plan is drafting makes it stale when it lands).
    assert sheet.inputs_changed_at is not None
    sheet.plan = {"strong_start": "The bridge is already burning."}
    sheet.plan_drafted_at = datetime.now(timezone.utc)
    await db.flush()

    fresh = (await gm_client.get(_prep(confirmed_session))).json()
    assert fresh["plan_stale"] is False
    assert fresh["plan"]["strong_start"] == "The bridge is already burning."

    changed = await gm_client.patch(
        _prep(confirmed_session),
        json={"beat_notes": "1. The bridge.", "expected_version": 1},
    )
    body = changed.json()
    assert body["plan_stale"] is True
    assert body["inputs_changed_at"] is not None


# ── Who may open it (P7) ─────────────────────────────────────────────────────


async def test_a_player_may_not_open_the_sheet(
    player_client: AsyncClient, campaign_with_player: Campaign, db: AsyncSession
):
    session = Session(
        campaign_id=campaign_with_player.id,
        title="Sallow Reach",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=3),
        created_by=campaign_with_player.owner_id,
    )
    db.add(session)
    await db.flush()

    assert (await player_client.get(_prep(session))).status_code == 403
    patched = await player_client.patch(
        _prep(session), json={"want": "Peek.", "expected_version": 0}
    )
    assert patched.status_code == 403


async def test_every_gm_of_the_campaign_may_open_and_write_it(
    gm_client: AsyncClient, db: AsyncSession, gm_user: User
):
    """The sheet is "GMs only", not its author's: a co-GM reads and writes the
    sheet the owner wrote, and meets it through the version like any window."""
    owner = await _user(db, "Dana")
    campaign = Campaign(
        name="The Amberwake Accord", game_system="D&D 5e", owner_id=owner.id
    )
    db.add(campaign)
    await db.flush()
    db.add_all(
        [
            CampaignMember(
                campaign_id=campaign.id, user_id=owner.id, role=MemberRole.gm
            ),
            CampaignMember(
                campaign_id=campaign.id, user_id=gm_user.id, role=MemberRole.gm
            ),
        ]
    )
    session = _session(campaign, owner, days=3, title="Kettlebridge")
    db.add(session)
    await db.flush()
    db.add(
        PrepSheet(
            campaign_id=campaign.id,
            session_id=session.id,
            want="Dana's steer.",
            version=4,
            updated_by=owner.id,
        )
    )
    await db.flush()

    read = (await gm_client.get(_prep(session))).json()
    assert read["want"] == "Dana's steer."
    assert read["updated_by"] == {"id": str(owner.id), "name": "Dana"}

    written = await gm_client.patch(
        _prep(session), json={"want": "The co-GM's steer.", "expected_version": 4}
    )
    assert written.status_code == 200
    assert written.json()["version"] == 5
    assert written.json()["updated_by"]["id"] == str(gm_user.id)


async def test_a_missing_session_is_a_404(gm_client: AsyncClient):
    missing = f"/api/sessions/{uuid.uuid4()}/prep"
    assert (await gm_client.get(missing)).status_code == 404
    patched = await gm_client.patch(missing, json={"want": "x", "expected_version": 0})
    assert patched.status_code == 404


async def test_a_gm_of_another_campaign_may_not_open_it(
    gm_client: AsyncClient, db: AsyncSession
):
    owner = await _user(db, "Tomas")
    other = Campaign(name="Hollow & Ash", game_system="D&D 5e", owner_id=owner.id)
    db.add(other)
    await db.flush()
    db.add(CampaignMember(campaign_id=other.id, user_id=owner.id, role=MemberRole.gm))
    session = _session(other, owner, days=3, title="The salt mine")
    db.add(session)
    await db.flush()

    assert (await gm_client.get(_prep(session))).status_code == 403


# ── Carried forward (D39, P3) ────────────────────────────────────────────────


async def _pike(db: AsyncSession, campaign: Campaign, gm_user: User) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Pike",
        body="A heron-necked ferryman who never gives his first name.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()
    return entry


async def _sessions(db: AsyncSession, campaign: Campaign, gm_user: User):
    sessions = [
        _session(campaign, gm_user, days=7 * i, title=title)
        for i, title in enumerate(
            ("The coast road", "Sallow Reach", "Kettlebridge", "The sea-wall gate"),
            start=1,
        )
    ]
    db.add_all(sessions)
    await db.flush()
    return sessions


def _pin(campaign, gm_user, entry, *, start, shelf_start, end=None) -> ShelfPin:
    return ShelfPin(
        campaign_id=campaign.id,
        card_kind="lore",
        lore_entry_id=entry.id,
        snapshot={"kind": "lore", "title": "Pike (as pinned)"},
        start_session_id=start.id,
        shelf_start_session_id=shelf_start.id if shelf_start else None,
        end_session_id=end.id if end else None,
        created_by=gm_user.id,
    )


async def test_a_sheet_only_pin_rides_every_later_sheet(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    first, second, third, _ = await _sessions(db, campaign, gm_user)
    entry = await _pike(db, campaign, gm_user)
    pin = _pin(campaign, gm_user, entry, start=first, shelf_start=None)
    db.add(pin)
    await db.flush()

    # Its own sheet shows it where it was made (1b), not under Carried forward.
    assert (await gm_client.get(_prep(first))).json()["carried"] == []
    for session in (second, third):
        carried = (await gm_client.get(_prep(session))).json()["carried"]
        assert len(carried) == 1
        row = carried[0]
        assert row["pin_id"] == str(pin.id)
        assert row["card_kind"] == "lore"
        assert row["lore_entry_id"] == str(entry.id)
        # A wiki pin reads live, as a shelf card does.
        assert row["snapshot"]["title"] == "Pike"
        assert row["start"] == {
            "session_id": str(first.id),
            "number": first.number,
            "title": "The coast road",
        }
        assert row["end"] is None
        assert row["shelf_start"] is None
        assert row["pinned"] is True
        assert row["on_shelf"] is False


async def test_a_pin_says_on_the_shelf_from_its_shelf_start(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    first, second, third, fourth = await _sessions(db, campaign, gm_user)
    entry = await _pike(db, campaign, gm_user)
    db.add(_pin(campaign, gm_user, entry, start=first, shelf_start=third))
    await db.flush()

    on_shelf = {}
    for session in (second, third, fourth):
        (row,) = (await gm_client.get(_prep(session))).json()["carried"]
        on_shelf[session.title] = row["on_shelf"]
        assert row["shelf_start"]["session_id"] == str(third.id)
    assert on_shelf == {
        "Sallow Reach": False,
        "Kettlebridge": True,
        "The sea-wall gate": True,
    }


async def test_a_played_sheet_shows_the_span_and_a_later_one_does_not(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """ "Carried from Session 1 · pinned until Session 3" (IS-335)."""
    first, second, third, fourth = await _sessions(db, campaign, gm_user)
    entry = await _pike(db, campaign, gm_user)
    db.add(_pin(campaign, gm_user, entry, start=first, shelf_start=first, end=third))
    await db.flush()

    (row,) = (await gm_client.get(_prep(second))).json()["carried"]
    assert row["pinned"] is False
    assert row["end"]["session_id"] == str(third.id)
    assert row["end"]["number"] == third.number
    assert (await gm_client.get(_prep(fourth))).json()["carried"] == []


async def test_a_card_already_on_the_shelf_counts_as_on_the_shelf(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """A sheet-only pin whose wiki entry the GM put on this shelf by hand: the
    sheet says "On the shelf", because it is."""
    first, second, *_ = await _sessions(db, campaign, gm_user)
    entry = await _pike(db, campaign, gm_user)
    db.add(_pin(campaign, gm_user, entry, start=first, shelf_start=None))
    await db.flush()
    added = await gm_client.post(
        f"/api/sessions/{second.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    assert added.status_code == 201

    (row,) = (await gm_client.get(_prep(second))).json()["carried"]
    assert row["on_shelf"] is True


async def test_a_card_taken_off_the_shelf_is_not_on_it(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    first, second, *_ = await _sessions(db, campaign, gm_user)
    entry = await _pike(db, campaign, gm_user)
    db.add(_pin(campaign, gm_user, entry, start=first, shelf_start=first))
    await db.flush()
    (card,) = (await gm_client.get(f"/api/sessions/{second.id}/shelf")).json()
    removed = await gm_client.delete(f"/api/sessions/{second.id}/shelf/{card['id']}")
    assert removed.status_code in (200, 204)

    (row,) = (await gm_client.get(_prep(second))).json()["carried"]
    assert row["on_shelf"] is False
