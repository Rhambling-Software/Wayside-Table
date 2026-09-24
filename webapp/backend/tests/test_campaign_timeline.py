"""The campaign timeline, ``GET /api/campaigns/{id}/timeline`` (#729, lane 3).

What is worth testing here is not that three lists can be concatenated. It is
that a player is never handed a ``gm`` wiki event, that a milestone with no
date of its own lands against the session it was recorded against, that a
generated milestone arrives with ``editable: false`` and an id nothing could
mistake for a primary key, and that an unknown kind is refused rather than
ignored.
"""

import uuid
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryOwner,
    LoreEntryOwnerRole,
    LoreType,
)
from app.models.milestone import Milestone
from app.models.npc import NPC, NPCAppearance
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User

NOW = datetime.now(timezone.utc)


def _url(campaign: Campaign, query: str = "") -> str:
    return f"/api/campaigns/{campaign.id}/timeline{query}"


async def _played(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    *,
    title: str = "The Drowned Halls",
    ago: timedelta = timedelta(days=14),
    status: SessionStatus = SessionStatus.completed,
    summary: str | None = None,
) -> Session:
    session = Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=status,
        confirmed_time=NOW - ago,
        created_by=gm_user.id,
        summary=summary,
    )
    db.add(session)
    await db.flush()
    return session


async def _wiki_entry(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    events: list[dict],
    *,
    title: str = "Odile Marsh",
    entry_type: LoreType = LoreType.npc,
) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=entry_type,
        title=title,
        body="A marsh-wife with a ledger she will not explain.",
        created_by=gm_user.id,
        timeline_events=events,
    )
    db.add(entry)
    await db.flush()
    return entry


def _by_kind(body: list[dict], kind: str) -> list[dict]:
    return [row for row in body if row["kind"] == kind]


# ── Who may read it ───────────────────────────────────────────────────────────


async def test_a_member_may_read_the_timeline(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.get(_url(campaign_with_player))

    assert resp.status_code == 200
    assert resp.json() == []


async def test_a_non_member_may_not(anon_client: AsyncClient, campaign: Campaign):
    resp = await anon_client.get(_url(campaign))

    assert resp.status_code == 401


# ── The wiki's visibility, from both sides ────────────────────────────────────


async def test_a_player_is_not_handed_a_gm_wiki_event(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    """The leak this endpoint exists to not be."""
    await _wiki_entry(
        db,
        campaign_with_player,
        gm_user,
        [
            {
                "id": "e1",
                "title": "Odile Marsh first appears",
                "visibility": "public",
            },
            {
                "id": "e2",
                "title": "Odile Marsh signed the Amberwake Accord under duress",
                "details": "She has not said so to the party.",
                "visibility": "gm",
            },
        ],
    )

    body = (await player_client.get(_url(campaign_with_player))).json()

    titles = [row["title"] for row in body]
    assert "Odile Marsh first appears" in titles
    assert not any("under duress" in (row["title"] or "") for row in body)
    assert not any("has not said so" in (row["line"] or "") for row in body)


async def test_the_gm_is_handed_the_same_event(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    """The other direction: it is hidden from a player, not from everyone."""
    await _wiki_entry(
        db,
        campaign_with_player,
        gm_user,
        [
            {
                "id": "e2",
                "title": "Odile Marsh signed the Amberwake Accord under duress",
                "visibility": "gm",
            }
        ],
    )

    body = (await gm_client.get(_url(campaign_with_player))).json()

    assert [row["title"] for row in body] == [
        "Odile Marsh signed the Amberwake Accord under duress"
    ]


async def test_player_private_reaches_the_entrys_primary_owner_only(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
):
    """The third visibility, which is neither public nor the GM's."""
    hers = await _wiki_entry(
        db,
        campaign_with_player,
        gm_user,
        [
            {
                "id": "p1",
                "title": "Priya's own reading of the Accord",
                "visibility": "player_private",
            }
        ],
        title="Ossian Vale",
        entry_type=LoreType.player_character,
    )
    await _wiki_entry(
        db,
        campaign_with_player,
        gm_user,
        [
            {
                "id": "p2",
                "title": "Dana Whitlock's note to herself",
                "visibility": "player_private",
            }
        ],
        title="Wren Halloway",
        entry_type=LoreType.player_character,
    )
    db.add(
        LoreEntryOwner(
            lore_entry_id=hers.id,
            user_id=player_user.id,
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()

    body = (await player_client.get(_url(campaign_with_player))).json()

    titles = [row["title"] for row in body]
    assert "Priya's own reading of the Accord" in titles
    assert "Dana Whitlock's note to herself" not in titles


async def test_a_wiki_line_says_which_page_and_chapter_it_came_from(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    entry = await _wiki_entry(
        db,
        campaign,
        gm_user,
        [{"id": "e1", "title": "The Kettlebridge assay office enters the story"}],
        title="Kettlebridge assay office",
        entry_type=LoreType.organization,
    )

    body = (await gm_client.get(_url(campaign))).json()

    assert body[0]["source"] == {
        "entry_id": str(entry.id),
        "entry_title": "Kettlebridge assay office",
        "chapter": "Groups",
    }
    # Its id is the entry's plus the event's own — neither alone identifies it.
    assert body[0]["id"] == f"{entry.id}:e1"
    assert body[0]["editable"] is False


async def test_a_trashed_wiki_entry_takes_its_events_with_it(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    entry = await _wiki_entry(
        db, campaign, gm_user, [{"id": "e1", "title": "A page since binned"}]
    )
    entry.deleted_at = NOW
    await db.flush()

    assert (await gm_client.get(_url(campaign))).json() == []


# ── Milestones, stored and generated ──────────────────────────────────────────


async def test_a_generated_milestone_is_not_editable_and_has_no_writable_id(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """An NPC's repeat appearance has no row, so it must not offer one."""
    first = await _played(db, campaign, gm_user, ago=timedelta(days=30))
    second = await _played(
        db, campaign, gm_user, title="Low Tide", ago=timedelta(days=7)
    )
    npc = NPC(campaign_id=campaign.id, created_by=gm_user.id, name="Pike", tags=[])
    db.add(npc)
    await db.flush()
    # Both appearance rows would otherwise take the same transaction timestamp,
    # and "all but the first" needs an order to be first in.
    db.add(
        NPCAppearance(
            npc_id=npc.id, session_id=first.id, created_at=NOW - timedelta(days=30)
        )
    )
    db.add(
        NPCAppearance(
            npc_id=npc.id, session_id=second.id, created_at=NOW - timedelta(days=7)
        )
    )
    await db.flush()

    body = (await gm_client.get(_url(campaign, "?kinds=milestone"))).json()

    assert len(body) == 1
    generated = body[0]
    assert generated["title"] == "Pike reappeared"
    assert generated["editable"] is False
    assert generated["id"] == f"npc:{npc.id}:{second.id}"
    # Emphatically not the session's id, which is what the milestones endpoint
    # hands back and what a PATCH would take for a primary key.
    assert generated["id"] != str(second.id)
    assert generated["session_id"] == str(second.id)
    # It sits against the evening it happened in, not the moment it was read.
    assert datetime.fromisoformat(generated["at"]) == second.confirmed_time


async def _a_milestone(db: AsyncSession, campaign: Campaign, gm_user: User) -> None:
    db.add(
        Milestone(
            campaign_id=campaign.id,
            title="The split key turns up",
            created_by=gm_user.id,
            milestone_date=NOW - timedelta(days=1),
            icon="good",
        )
    )
    await db.flush()


async def test_a_gm_added_milestone_is_editable_by_the_gm(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    await _a_milestone(db, campaign_with_player, gm_user)

    body = (await gm_client.get(_url(campaign_with_player))).json()

    assert body[0]["editable"] is True
    assert body[0]["mark"] == "good"


async def test_the_same_milestone_is_not_editable_by_a_player(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    """D36: a control appears only when it can work, rather than answering 403."""
    await _a_milestone(db, campaign_with_player, gm_user)

    body = (await player_client.get(_url(campaign_with_player))).json()

    assert body[0]["title"] == "The split key turns up"
    assert body[0]["editable"] is False


async def test_an_icon_the_page_cannot_draw_reads_as_no_mark(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """A row written before the eight were enforced still reads."""
    db.add(
        Milestone(
            campaign_id=campaign.id,
            title="An older milestone",
            created_by=gm_user.id,
            icon="trophy",
        )
    )
    await db.flush()

    body = (await gm_client.get(_url(campaign))).json()

    assert body[0]["mark"] is None


async def test_writing_a_milestone_with_an_unknown_mark_is_refused(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/milestones",
        json={"title": "They reach Kettlebridge", "icon": "trophy"},
    )

    assert resp.status_code == 422


async def test_writing_a_milestone_with_one_of_the_eight_is_allowed(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/milestones",
        json={"title": "They reach Kettlebridge", "icon": "map"},
    )

    assert resp.status_code == 201
    assert resp.json()["icon"] == "map"


# ── The order things come back in ─────────────────────────────────────────────


async def test_a_milestone_with_no_date_sits_against_its_session(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The ordering rule that matters: a GM picks a session, not a date.

    The milestone is *written* long after the session it belongs to, so a
    fallback to ``created_at`` would file it at the top of the list instead of
    beside the evening it is about.
    """
    old = await _played(
        db, campaign, gm_user, title="The Accord", ago=timedelta(days=120)
    )
    await _played(db, campaign, gm_user, title="Low Tide", ago=timedelta(days=2))
    db.add(
        Milestone(
            campaign_id=campaign.id,
            title="The Accord is read",
            created_by=gm_user.id,
            session_id=old.id,
            milestone_date=None,
            icon="lore",
        )
    )
    await db.flush()

    body = (await gm_client.get(_url(campaign))).json()

    assert [row["title"] for row in body] == [
        "Low Tide",
        "The Accord",
        "The Accord is read",
    ]
    milestone = _by_kind(body, "milestone")[0]
    session = next(row for row in body if row["title"] == "The Accord")
    assert milestone["at"] == session["at"]


async def test_its_own_date_wins_over_its_sessions(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    old = await _played(db, campaign, gm_user, ago=timedelta(days=120))
    db.add(
        Milestone(
            campaign_id=campaign.id,
            title="Dated by hand",
            created_by=gm_user.id,
            session_id=old.id,
            milestone_date=NOW - timedelta(days=1),
        )
    )
    await db.flush()

    body = (await gm_client.get(_url(campaign))).json()

    assert [row["title"] for row in body] == ["Dated by hand", "The Drowned Halls"]


async def test_a_milestone_with_neither_falls_back_to_when_it_was_written(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    db.add(
        Milestone(
            campaign_id=campaign.id,
            title="Loose milestone",
            created_by=gm_user.id,
        )
    )
    await db.flush()

    body = (await gm_client.get(_url(campaign))).json()

    assert len(body) == 1
    assert body[0]["at"] is not None


async def test_the_list_is_newest_first(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _played(db, campaign, gm_user, title="Older", ago=timedelta(days=30))
    await _played(db, campaign, gm_user, title="Newer", ago=timedelta(days=1))

    body = (await gm_client.get(_url(campaign))).json()

    assert [row["title"] for row in body] == ["Newer", "Older"]


# ── Which sessions are on it ──────────────────────────────────────────────────


async def test_sessions_arrive_once_they_are_played(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """What the empty state promises: "it fills as sessions are played"."""
    await _played(db, campaign, gm_user, title="Played", ago=timedelta(days=2))
    await _played(
        db,
        campaign,
        gm_user,
        title="Being played",
        ago=timedelta(hours=1),
        status=SessionStatus.in_progress,
    )
    await _played(
        db,
        campaign,
        gm_user,
        title="Scheduled",
        ago=timedelta(days=-3),
        status=SessionStatus.confirmed,
    )
    await _played(
        db,
        campaign,
        gm_user,
        title="Called off",
        ago=timedelta(days=5),
        status=SessionStatus.cancelled,
    )

    body = (await gm_client.get(_url(campaign))).json()

    assert sorted(row["title"] for row in body) == ["Being played", "Played"]


async def test_a_sessions_line_is_the_first_sentence_of_its_recap(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _played(
        db,
        campaign,
        gm_user,
        summary="A flooded passage, and a ledger with a wren on it. Then it got worse.",
    )

    body = (await gm_client.get(_url(campaign))).json()

    assert body[0]["line"] == "A flooded passage, and a ledger with a wren on it."
    # The session's number (#760, D86): the first in a new campaign.
    assert body[0]["session_number"] == 1


# ── The filter ────────────────────────────────────────────────────────────────


async def test_kinds_narrows_the_list(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _played(db, campaign, gm_user)
    db.add(
        Milestone(campaign_id=campaign.id, title="A milestone", created_by=gm_user.id)
    )
    await _wiki_entry(db, campaign, gm_user, [{"id": "e1", "title": "A wiki event"}])
    await db.flush()

    everything = (await gm_client.get(_url(campaign))).json()
    two = (await gm_client.get(_url(campaign, "?kinds=session,wiki"))).json()

    assert len(everything) == 3
    assert sorted({row["kind"] for row in two}) == ["session", "wiki"]


async def test_an_unknown_kind_is_refused_the_way_search_all_refuses_one(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.get(_url(campaign, "?kinds=session,quest"))

    assert resp.status_code == 400
    assert resp.json() == {"detail": "'quest' is not a kind of thing on the timeline"}


# ── Not this campaign's ───────────────────────────────────────────────────────


async def test_another_campaigns_session_id_in_a_wiki_event_is_not_echoed(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """``session_id`` on a wiki event is client-written JSON, not a foreign key."""
    await _wiki_entry(
        db,
        campaign,
        gm_user,
        [
            {
                "id": "e1",
                "title": "An event pointing somewhere else",
                "session_id": str(uuid.uuid4()),
            }
        ],
    )

    body = (await gm_client.get(_url(campaign))).json()

    assert body[0]["session_id"] is None
