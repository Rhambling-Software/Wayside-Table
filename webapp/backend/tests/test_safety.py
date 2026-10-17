"""Table rules & safety (CAMP-18, #121, lane 7): the lists and the queue.

Who may do what, the lists' order and undo, the queue's accept and dismiss,
Table mode's quiet count (T4), the GMs' bell, export and import, and account
deletion. What makes a submission anonymous is proved separately, in
``test_safety_anonymity``.

One signed-in client per test (see ``conftest``): a "the GM can, the player
can't" pair is two tests.
"""

import io
import json
import uuid
import zipfile
from datetime import date, datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.notification import Notification, NotificationKind
from app.models.safety import SafetyEntry, SafetySubmission
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.services import account_deletion_service, safety_service
from tests.import_answer import import_answer


def _safety(campaign: Campaign) -> str:
    return f"/api/campaigns/{campaign.id}/safety"


async def _entry(
    db: AsyncSession, campaign: Campaign, kind: str, text: str, sort: int
) -> SafetyEntry:
    entry = SafetyEntry(campaign_id=campaign.id, kind=kind, text=text, sort=sort)
    db.add(entry)
    await db.flush()
    return entry


async def _waiting(
    db: AsyncSession,
    campaign: Campaign,
    kind: str,
    text: str,
    *,
    day: date = date(2026, 9, 22),
    session: Session | None = None,
) -> SafetySubmission:
    row = SafetySubmission(
        campaign_id=campaign.id,
        kind=kind,
        text=text,
        submitted_on=day,
        session_id=session.id if session else None,
    )
    db.add(row)
    await db.flush()
    return row


async def _session(db: AsyncSession, campaign: Campaign, gm: User, title: str):
    session = Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=datetime(2026, 9, 14, 19, tzinfo=timezone.utc),
        created_by=gm.id,
    )
    db.add(session)
    await db.flush()
    return session


async def _co_gm(db: AsyncSession, campaign: Campaign) -> User:
    user = User(
        oidc_sub=f"cogm-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Wren Halloway",
        email="wren@test.example",
    )
    db.add(user)
    await db.flush()
    db.add(CampaignMember(campaign_id=campaign.id, user_id=user.id, role=MemberRole.gm))
    await db.flush()
    return user


async def _bell_rows(db: AsyncSession, campaign: Campaign) -> list[Notification]:
    rows = await db.execute(
        select(Notification).where(
            Notification.campaign_id == campaign.id,
            Notification.kind == NotificationKind.safety_waiting.value,
        )
    )
    return list(rows.scalars().all())


# ── Reading the page ─────────────────────────────────────────────────────────


async def test_a_player_reads_the_lists_and_not_the_queue(
    db: AsyncSession, player_client: AsyncClient, campaign_with_player: Campaign
):
    campaign = campaign_with_player
    await _entry(db, campaign, "veil", "Torture, off-screen", 1)
    await _entry(db, campaign, "line", "Harm to children", 0)
    await _entry(db, campaign, "veil", "Spiders, described in detail", 0)
    await _waiting(db, campaign, "veil", "Drowning")

    resp = await player_client.get(_safety(campaign))
    assert resp.status_code == 200
    body = resp.json()
    assert [e["text"] for e in body["lines"]] == ["Harm to children"]
    assert [e["text"] for e in body["veils"]] == [
        "Spiders, described in detail",
        "Torture, off-screen",
    ]
    assert body["can_edit"] is False
    # Neither the queue nor its size.
    assert body["waiting"] is None
    assert "Drowning" not in resp.text


async def test_a_gm_reads_the_queue_newest_day_first(
    db: AsyncSession, gm_client: AsyncClient, campaign: Campaign, gm_user: User
):
    session = await _session(db, campaign, gm_user, "The Brine Market")
    await _waiting(db, campaign, "unsure", "The shipwreck scene", day=date(2026, 9, 8))
    await _waiting(
        db,
        campaign,
        "concern",
        "It went too far",
        day=date(2026, 9, 22),
        session=session,
    )

    resp = await gm_client.get(_safety(campaign))
    body = resp.json()
    assert body["can_edit"] is True
    assert [w["text"] for w in body["waiting"]] == [
        "It went too far",
        "The shipwreck scene",
    ]
    concern = body["waiting"][0]
    assert concern["kind"] == "concern"
    assert concern["submitted_on"] == "2026-09-22"
    assert concern["session"] == {
        "id": str(session.id),
        "number": session.number,
        "title": "The Brine Market",
    }
    # A day and nothing finer, and no field that could name anyone.
    assert set(concern) == {"id", "kind", "text", "session", "submitted_on"}
    assert body["waiting"][1]["session"] is None


async def test_nobody_outside_the_campaign_reads_it(
    db: AsyncSession, player_client: AsyncClient, campaign: Campaign
):
    # player_user is not a member of ``campaign``.
    assert (await player_client.get(_safety(campaign))).status_code == 403
    resp = await player_client.post(
        f"{_safety(campaign)}/submissions", json={"kind": "veil", "text": "Spiders"}
    )
    assert resp.status_code == 403
    assert await db.scalar(select(SafetySubmission.id)) is None


async def test_signing_in_is_needed(anon_client: AsyncClient, campaign: Campaign):
    assert (await anon_client.get(_safety(campaign))).status_code == 401


# ── The lists: a GM's ────────────────────────────────────────────────────────


async def test_a_gm_adds_lines_and_veils_at_the_end_of_each_list(
    gm_client: AsyncClient, campaign: Campaign, gm_user: User, db: AsyncSession
):
    base = f"{_safety(campaign)}/entries"
    first = await gm_client.post(
        base, json={"kind": "line", "text": "  Harm to children "}
    )
    assert first.status_code == 201
    assert first.json()["text"] == "Harm to children"
    assert first.json()["sort"] == 0
    second = await gm_client.post(base, json={"kind": "line", "text": "Sexual content"})
    assert second.json()["sort"] == 1
    veil = await gm_client.post(base, json={"kind": "veil", "text": "Torture"})
    assert veil.json()["sort"] == 0

    stored = await db.get(SafetyEntry, uuid.UUID(first.json()["id"]))
    assert stored.created_by == gm_user.id

    body = (await gm_client.get(_safety(campaign))).json()
    assert [e["text"] for e in body["lines"]] == ["Harm to children", "Sexual content"]
    assert [e["text"] for e in body["veils"]] == ["Torture"]


async def test_an_entry_needs_words(gm_client: AsyncClient, campaign: Campaign):
    base = f"{_safety(campaign)}/entries"
    assert (
        await gm_client.post(base, json={"kind": "line", "text": "  "})
    ).status_code == 422
    assert (
        await gm_client.post(base, json={"kind": "boundary", "text": "Spiders"})
    ).status_code == 422
    assert (
        await gm_client.post(base, json={"kind": "line", "text": "x" * 501})
    ).status_code == 422


async def test_editing_moves_an_entry_to_the_end_of_its_new_list(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    await _entry(db, campaign, "line", "Harm to children", 0)
    await _entry(db, campaign, "line", "Sexual content", 1)
    moving = await _entry(db, campaign, "veil", "Spiders", 0)

    resp = await gm_client.patch(
        f"{_safety(campaign)}/entries/{moving.id}",
        json={"kind": "line", "text": "Spiders, at all"},
    )
    assert resp.status_code == 200
    assert resp.json()["kind"] == "line"
    assert resp.json()["text"] == "Spiders, at all"
    assert resp.json()["sort"] == 2

    reorder = await gm_client.patch(
        f"{_safety(campaign)}/entries/{moving.id}", json={"sort": 0}
    )
    assert reorder.json()["sort"] == 0


async def test_remove_has_an_undo(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    entry = await _entry(db, campaign, "veil", "Torture", 3)

    removed = await gm_client.delete(f"{_safety(campaign)}/entries/{entry.id}")
    assert removed.status_code == 200
    assert removed.json()["removed_at"] is not None
    assert (await gm_client.get(_safety(campaign))).json()["veils"] == []
    # A removed entry can't be edited, only restored.
    assert (
        await gm_client.patch(
            f"{_safety(campaign)}/entries/{entry.id}", json={"text": "Torture, briefly"}
        )
    ).status_code == 404

    restored = await gm_client.post(f"{_safety(campaign)}/entries/{entry.id}/restore")
    assert restored.status_code == 200
    assert restored.json()["removed_at"] is None
    assert restored.json()["sort"] == 3
    assert [
        e["text"] for e in (await gm_client.get(_safety(campaign))).json()["veils"]
    ] == ["Torture"]


async def test_another_campaigns_entry_is_not_found(
    gm_client: AsyncClient, campaign: Campaign, gm_user: User, db: AsyncSession
):
    other = Campaign(name="Hollow & Ash", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    elsewhere = await _entry(db, other, "line", "Spiders", 0)

    resp = await gm_client.patch(
        f"{_safety(campaign)}/entries/{elsewhere.id}", json={"text": "Mine now"}
    )
    assert resp.status_code == 404


@pytest.mark.parametrize(
    "method, suffix, body",
    [
        ("post", "/entries", {"kind": "line", "text": "Spiders"}),
        ("patch", "/entries/{entry}", {"text": "Spiders"}),
        ("delete", "/entries/{entry}", None),
        ("post", "/entries/{entry}/restore", None),
        ("post", "/submissions/{submission}/accept", {"kind": "veil"}),
        ("delete", "/submissions/{submission}", None),
        ("get", "/waiting", None),
    ],
)
async def test_a_player_changes_nothing(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
    method: str,
    suffix: str,
    body: dict | None,
):
    campaign = campaign_with_player
    entry = await _entry(db, campaign, "line", "Harm to children", 0)
    submission = await _waiting(db, campaign, "veil", "Drowning")
    url = _safety(campaign) + suffix.format(entry=entry.id, submission=submission.id)
    kwargs = {"json": body} if body is not None else {}

    resp = await getattr(player_client, method)(url, **kwargs)
    assert resp.status_code == 403
    assert await db.get(SafetySubmission, submission.id) is not None


# ── Sending something ────────────────────────────────────────────────────────


async def test_a_player_sends_a_suggestion_and_it_waits_for_the_gm(
    player_client: AsyncClient, campaign_with_player: Campaign, db: AsyncSession
):
    campaign = campaign_with_player
    campaign.timezone = "Pacific/Auckland"
    await db.flush()

    resp = await player_client.post(
        f"{_safety(campaign)}/submissions",
        json={"kind": "veil", "text": "  Drowning, described slowly "},
    )
    assert resp.status_code == 201
    # That it was sent, and nothing else — not even the row's id.
    assert resp.json() == {"sent": True}

    row = await db.scalar(
        select(SafetySubmission).where(SafetySubmission.campaign_id == campaign.id)
    )
    assert row.kind == "veil"
    assert row.text == "Drowning, described slowly"
    assert row.session_id is None
    assert row.submitted_on == safety_service.submission_day(campaign)


@pytest.mark.parametrize("kind", ["line", "veil", "unsure", "concern"])
async def test_every_kind_can_be_sent(
    player_client: AsyncClient, campaign_with_player: Campaign, kind: str
):
    resp = await player_client.post(
        f"{_safety(campaign_with_player)}/submissions",
        json={"kind": kind, "text": "The mind-flayer scene"},
    )
    assert resp.status_code == 201


async def test_a_concern_can_be_about_a_session_of_the_campaign(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    campaign = campaign_with_player
    session = await _session(db, campaign, gm_user, "The Brine Market")
    base = f"{_safety(campaign)}/submissions"

    ok = await player_client.post(
        base,
        json={
            "kind": "concern",
            "text": "It went too far",
            "session_id": str(session.id),
        },
    )
    assert ok.status_code == 201
    row = await db.scalar(
        select(SafetySubmission).where(SafetySubmission.campaign_id == campaign.id)
    )
    assert row.session_id == session.id

    # Only a concern is about a session.
    not_a_concern = await player_client.post(
        base, json={"kind": "veil", "text": "Drowning", "session_id": str(session.id)}
    )
    assert not_a_concern.status_code == 422

    # And only one of this campaign's.
    other = Campaign(name="Hollow & Ash", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    elsewhere = await _session(db, other, gm_user, "Elsewhere")
    stray = await player_client.post(
        base,
        json={"kind": "concern", "text": "Hmm", "session_id": str(elsewhere.id)},
    )
    assert stray.status_code == 404


async def test_a_submission_needs_words(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    base = f"{_safety(campaign_with_player)}/submissions"
    assert (
        await player_client.post(base, json={"kind": "veil", "text": "   "})
    ).status_code == 422
    assert (
        await player_client.post(base, json={"kind": "rant", "text": "Spiders"})
    ).status_code == 422
    assert (
        await player_client.post(base, json={"kind": "veil", "text": "x" * 2001})
    ).status_code == 422


async def test_sending_is_rate_limited(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    base = f"{_safety(campaign_with_player)}/submissions"
    for _ in range(30):
        resp = await player_client.post(base, json={"kind": "unsure", "text": "Hm"})
        assert resp.status_code == 201
    resp = await player_client.post(base, json={"kind": "unsure", "text": "Hm"})
    assert resp.status_code == 429


def test_the_day_is_the_campaigns_day():
    """T3: a day, in the table's timezone. 23:30 UTC on a Monday is already
    Tuesday in Auckland and still Monday in Chicago."""
    moment = datetime(2026, 9, 21, 23, 30, tzinfo=timezone.utc)
    assert safety_service.submission_day(
        Campaign(timezone="Pacific/Auckland"), moment
    ) == date(2026, 9, 22)
    assert safety_service.submission_day(
        Campaign(timezone="America/Chicago"), moment
    ) == date(2026, 9, 21)
    assert safety_service.submission_day(Campaign(timezone=None), moment) == date(
        2026, 9, 21
    )
    assert safety_service.submission_day(
        Campaign(timezone="Not/AZone"), moment
    ) == date(2026, 9, 21)


# ── The GMs' bell ────────────────────────────────────────────────────────────


async def test_every_gm_is_told_and_no_player(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    db: AsyncSession,
):
    campaign = campaign_with_player
    co_gm = await _co_gm(db, campaign)

    await player_client.post(
        f"{_safety(campaign)}/submissions", json={"kind": "veil", "text": "Drowning"}
    )
    rows = await _bell_rows(db, campaign)
    assert {r.user_id for r in rows} == {gm_user.id, co_gm.id}
    assert all(r.subject_type == "campaign" for r in rows)
    assert all(r.subject_id == campaign.id for r in rows)


async def test_a_gm_who_sends_is_told_like_every_other_gm(
    gm_client: AsyncClient, campaign: Campaign, gm_user: User, db: AsyncSession
):
    """``notify`` drops the actor. If the sender were passed as one, a co-GM who
    flagged would be the one GM not told — which would name them."""
    co_gm = await _co_gm(db, campaign)

    resp = await gm_client.post(
        f"{_safety(campaign)}/submissions", json={"kind": "concern", "text": "Too far"}
    )
    assert resp.status_code == 201
    rows = await _bell_rows(db, campaign)
    assert {r.user_id for r in rows} == {gm_user.id, co_gm.id}


async def test_one_unread_row_is_enough(
    player_client: AsyncClient, campaign_with_player: Campaign, db: AsyncSession
):
    base = f"{_safety(campaign_with_player)}/submissions"
    await player_client.post(base, json={"kind": "veil", "text": "Drowning"})
    await player_client.post(base, json={"kind": "line", "text": "Spiders"})
    assert len(await _bell_rows(db, campaign_with_player)) == 1


async def test_a_gm_who_has_read_it_is_told_again(
    player_client: AsyncClient, campaign_with_player: Campaign, db: AsyncSession
):
    base = f"{_safety(campaign_with_player)}/submissions"
    await player_client.post(base, json={"kind": "veil", "text": "Drowning"})
    (first,) = await _bell_rows(db, campaign_with_player)
    first.read_at = datetime.now(timezone.utc)
    await db.flush()

    await player_client.post(base, json={"kind": "line", "text": "Spiders"})
    assert len(await _bell_rows(db, campaign_with_player)) == 2


async def test_the_bell_says_nothing_of_what_was_sent(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    from app.services import notification_service

    await safety_service.submit(
        db, campaign, kind="concern", text="The drowning scene", session_id=None
    )
    (row,) = await _bell_rows(db, campaign)
    rendered = await notification_service.render(db, row, gm_user)
    assert rendered.what == "Something is waiting in Table rules & safety"
    assert rendered.href == f"/campaigns/{campaign.id}/safety"
    assert "drowning" not in (rendered.what + (rendered.meta or "")).lower()


async def test_a_player_could_never_read_the_row(
    db: AsyncSession, campaign_with_player: Campaign, player_user: User
):
    """GM-only by kind: a row that somehow reached a player reads "No longer
    available", as every GM-only kind does."""
    from app.services import notification_service

    row = Notification(
        user_id=player_user.id,
        campaign_id=campaign_with_player.id,
        kind=NotificationKind.safety_waiting.value,
        subject_type="campaign",
        subject_id=campaign_with_player.id,
    )
    db.add(row)
    await db.flush()
    rendered = await notification_service.render(db, row, player_user)
    assert rendered.unavailable


# ── Working the queue ────────────────────────────────────────────────────────


async def test_accepting_adds_it_in_the_gms_words_and_takes_it_off_the_queue(
    gm_client: AsyncClient, campaign: Campaign, gm_user: User, db: AsyncSession
):
    await _entry(db, campaign, "veil", "Torture", 0)
    submission = await _waiting(db, campaign, "concern", "The drowning got to me")

    resp = await gm_client.post(
        f"{_safety(campaign)}/submissions/{submission.id}/accept",
        json={"kind": "veil", "text": "Drowning"},
    )
    assert resp.status_code == 201
    entry = resp.json()
    assert entry["kind"] == "veil"
    assert entry["text"] == "Drowning"
    assert entry["sort"] == 1
    # Nothing on the entry says where it came from.
    assert set(entry) == {
        "id",
        "kind",
        "text",
        "sort",
        "created_at",
        "updated_at",
        "removed_at",
    }
    stored = await db.get(SafetyEntry, uuid.UUID(entry["id"]))
    assert stored.created_by == gm_user.id
    assert await db.get(SafetySubmission, submission.id) is None


async def test_accepting_without_new_words_keeps_the_suggestions(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    submission = await _waiting(db, campaign, "line", "Harm to animals")
    resp = await gm_client.post(
        f"{_safety(campaign)}/submissions/{submission.id}/accept",
        json={"kind": "line"},
    )
    assert resp.json()["text"] == "Harm to animals"


async def test_a_long_concern_needs_the_gms_own_words(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    submission = await _waiting(db, campaign, "concern", "x" * 900)
    resp = await gm_client.post(
        f"{_safety(campaign)}/submissions/{submission.id}/accept",
        json={"kind": "veil"},
    )
    assert resp.status_code == 422
    assert await db.get(SafetySubmission, submission.id) is not None


async def test_dismissing_deletes_it(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    submission = await _waiting(db, campaign, "unsure", "The shipwreck")
    url = f"{_safety(campaign)}/submissions/{submission.id}"

    assert (await gm_client.delete(url)).status_code == 204
    assert await db.get(SafetySubmission, submission.id) is None
    assert (await gm_client.delete(url)).status_code == 404


async def test_an_empty_queue_quiets_the_bell(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    await safety_service.submit(
        db, campaign, kind="veil", text="Drowning", session_id=None
    )
    await safety_service.submit(
        db, campaign, kind="line", text="Spiders", session_id=None
    )
    (row,) = await _bell_rows(db, campaign)
    first, second = (
        await db.execute(
            select(SafetySubmission.id).where(
                SafetySubmission.campaign_id == campaign.id
            )
        )
    ).scalars()

    await gm_client.delete(f"{_safety(campaign)}/submissions/{first}")
    await db.refresh(row)
    assert row.read_at is None  # one is still waiting

    await gm_client.post(
        f"{_safety(campaign)}/submissions/{second}/accept", json={"kind": "line"}
    )
    await db.refresh(row)
    assert row.read_at is not None


async def test_t11_nothing_expires_a_submission():
    """T11(a): no timer. Nothing in the retention sweep touches the queue."""
    import inspect

    import app.retention as retention

    assert "SafetySubmission" not in inspect.getsource(retention)
    assert "safety_submissions" not in inspect.getsource(retention)


# ── Table mode's quiet count (T4) ────────────────────────────────────────────


async def test_the_quiet_count_is_a_number_and_nothing_else(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    url = f"{_safety(campaign)}/waiting"
    assert (await gm_client.get(url)).json() == {"waiting": 0}

    await _waiting(db, campaign, "concern", "It went too far")
    await _waiting(db, campaign, "veil", "Drowning")
    resp = await gm_client.get(url)
    assert resp.status_code == 200
    assert resp.json() == {"waiting": 2}


# ── Export, import and account deletion ──────────────────────────────────────


async def _export(client: AsyncClient, campaign: Campaign) -> bytes:
    resp = await client.get(f"/api/campaigns/{campaign.id}/export")
    assert resp.status_code == 200
    return resp.content


async def test_the_export_carries_the_lists_and_never_the_queue(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    await _entry(db, campaign, "line", "Harm to children", 0)
    await _entry(db, campaign, "veil", "Torture", 0)
    gone = await _entry(db, campaign, "veil", "Spiders", 1)
    gone.removed_at = datetime.now(timezone.utc)
    await _waiting(db, campaign, "concern", "The drowning got to me")
    await db.flush()

    archive = zipfile.ZipFile(io.BytesIO(await _export(gm_client, campaign)))
    data = json.loads(archive.read("data.json"))
    assert data["schema_version"] == "21"
    assert data["table_rules"] == [
        {"kind": "line", "text": "Harm to children", "sort": 0},
        {"kind": "veil", "text": "Torture", "sort": 0},
    ]
    # Not in data.json, and not in any other file of the archive.
    for name in archive.namelist():
        assert b"drowning got to me" not in archive.read(name).lower(), name


async def test_an_import_restores_the_lists(
    gm_client: AsyncClient, campaign: Campaign, gm_user: User, db: AsyncSession
):
    await _entry(db, campaign, "line", "Harm to children", 0)
    await _entry(db, campaign, "veil", "Torture", 0)
    await _entry(db, campaign, "veil", "Spiders, in detail", 1)

    resp = import_answer(
        await gm_client.post(
            "/api/campaigns/import",
            files={
                "file": (
                    "export.zip",
                    await _export(gm_client, campaign),
                    "application/zip",
                )
            },
        )
    )
    assert resp.status_code == 201
    new_id = uuid.UUID(resp.json()["id"])

    entries = await safety_service.list_entries(db, new_id)
    assert [(e.kind, e.text, e.sort) for e in entries] == [
        ("line", "Harm to children", 0),
        ("veil", "Torture", 0),
        ("veil", "Spiders, in detail", 1),
    ]
    assert all(e.created_by == gm_user.id for e in entries)


async def test_a_departing_gms_lines_stand(
    db: AsyncSession, campaign: Campaign, player_user: User
):
    """A line or veil is the table's: deleting the GM who wrote it leaves it
    standing, with no writer. A submission has no one to delete it with."""
    co_gm = await _co_gm(db, campaign)
    entry = await safety_service.add_entry(
        db, campaign.id, kind="line", text="Harm to children", created_by=co_gm.id
    )
    await safety_service.submit(
        db, campaign, kind="veil", text="Drowning", session_id=None
    )

    await account_deletion_service.delete_user_account(db, co_gm, actor_id=co_gm.id)

    await db.refresh(entry)
    assert entry.text == "Harm to children"
    assert entry.removed_at is None
    assert entry.created_by is None
    assert await safety_service.waiting_count(db, campaign.id) == 1
