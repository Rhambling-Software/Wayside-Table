"""An export carries no argument for every row it reads (#1113).

asyncpg takes 32,767 arguments in one statement. The export read what hangs off
the pages, posts, markers and sessions with a list of every parent's id, so a
campaign with more than that many (an import takes 50,000 pages, 100,000 posts,
50,000 markers) could be imported and then not exported: a 500.

At a smaller scale, the same: 300 of each, and no statement of the export has
more than 200 arguments, so a list that grows with the campaign would trip it.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import event

from app.models.discussion import DiscussionPost, DiscussionThread
from app.models.lore_entry import LoreEntry, LoreEntryAlias, LoreType
from app.models.map import Atlas, Map, MapLink, MapMarker
from app.models.party import Party
from app.models.prep_sheet import PrepSheet
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.shelf_card import ShelfCard

MANY = 300
LIMIT = 200


def _count(parameters) -> int:
    parameters = parameters or ()
    if parameters and isinstance(parameters[0], (tuple, list, dict)):
        return max(len(p) for p in parameters)
    return len(parameters)


async def test_no_statement_of_an_export_carries_an_argument_for_every_row(
    db, world, api
):
    campaign_id = world.campaign.id
    when = datetime(2026, 1, 1, tzinfo=timezone.utc)
    dana = world.users["dana"]

    pages = [
        LoreEntry(
            campaign_id=campaign_id,
            entry_type=LoreType.document,
            title=f"Page {i}",
            body="x",
        )
        for i in range(MANY)
    ]
    sessions = [
        Session(
            campaign_id=campaign_id,
            title=f"Session {i}",
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.completed,
            created_by=dana.id,
        )
        for i in range(60)
    ]
    atlas = Atlas(campaign_id=campaign_id, name="An atlas", created_at=when)
    party = Party(campaign_id=campaign_id, name="A second party")
    thread = DiscussionThread(
        campaign_id=campaign_id,
        kind="discussion",
        title="Talk",
        started_by=dana.id,
        audience_kind="table",
    )
    db.add_all([*pages, *sessions, atlas, party, thread])
    await db.flush()
    the_map = Map(
        campaign_id=campaign_id, atlas_id=atlas.id, name="A map", created_at=when
    )
    db.add(the_map)
    await db.flush()
    markers = [
        MapMarker(map_id=the_map.id, x=1.0, y=2.0, kind="place", label=f"M{i}")
        for i in range(MANY)
    ]
    db.add_all(
        [
            *markers,
            *[
                DiscussionPost(thread_id=thread.id, author_id=dana.id, body=f"p{i}")
                for i in range(MANY)
            ],
            *[
                LoreEntryAlias(lore_entry_id=p.id, alias=f"Also {p.title}")
                for p in pages
            ],
            *[
                ShelfCard(
                    session_id=s.id,
                    card_kind="note",
                    snapshot={"kind": "note", "title": "n"},
                    position={},
                )
                for s in sessions
            ],
            *[PrepSheet(campaign_id=campaign_id, session_id=s.id) for s in sessions],
        ]
    )
    await db.flush()
    db.add_all(
        [
            MapLink(from_marker_id=a.id, to_marker_id=b.id)
            for a, b in zip(markers, markers[1:])
        ]
    )
    await db.flush()

    sent: list[tuple[str, int]] = []

    def note(_conn, _cursor, statement, parameters, _context, _many):
        sent.append((statement, _count(parameters)))

    engine = db.sync_session.get_bind()
    event.listen(engine, "before_cursor_execute", note)
    try:
        response = await api("dana", "GET", f"/api/campaigns/{campaign_id}/export")
    finally:
        event.remove(engine, "before_cursor_execute", note)
    assert response.status_code == 200, response.text
    assert len(sent) > 20, len(sent)
    worst = max(sent, key=lambda one: one[1])
    assert worst[1] <= LIMIT, worst
