"""An export carries no argument for every row it reads (#1113).

asyncpg takes 32,767 arguments in one statement. The export read what hangs off
the pages, posts, markers and sessions with a list of every parent's id, so a
campaign with more than that many (an import takes 50,000 pages, 100,000 posts,
50,000 markers) could be imported and then not exported: a 500.

At a smaller scale, the same: 300 of each, and no statement of the export has
more than 200 arguments, so a list that grows with the campaign would trip it.
"""

from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

from sqlalchemy import event

from app.models.discussion import DiscussionPost, DiscussionThread
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryAlias,
    LoreSessionAppearance,
    LoreType,
)
from app.models.map import Atlas, Map, MapLink, MapMarker
from app.models.party import Party
from app.models.prep_sheet import PrepSheet
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_note import SessionNote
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


# ── Order (#1113) ────────────────────────────────────────────────────────────
# A join says nothing of the order rows come back in, so each of these carries
# an ORDER BY; two exports of one campaign are the same file.

_T0 = datetime(2026, 3, 1, tzinfo=timezone.utc)


async def _seed_shuffled(db, world):
    """Three of each, inserted newest first, so insertion order, key order and
    created_at order all disagree."""
    campaign_id = world.campaign.id
    dana = world.users["dana"]
    page = LoreEntry(
        campaign_id=campaign_id,
        entry_type=LoreType.document,
        title="The ordered page",
        body="x",
    )
    sessions = [
        Session(
            campaign_id=campaign_id,
            title=f"Order {i}",
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.completed,
            created_by=dana.id,
        )
        for i in range(3)
    ]
    db.add_all([page, *sessions])
    await db.flush()
    # created_at order is 2, 0, 1 for each collection; inserted 1, 0, 2.
    rank = {0: 1, 1: 2, 2: 0}
    for i in (1, 0, 2):
        db.add(
            LoreEntryAlias(
                lore_entry_id=page.id,
                alias=f"Alias {i}",
                created_at=_T0 + timedelta(minutes=rank[i]),
            )
        )
        db.add(
            LoreSessionAppearance(
                lore_entry_id=page.id,
                session_id=sessions[i].id,
                created_at=_T0 + timedelta(minutes=rank[i]),
            )
        )
    for visibility, minute in (("gm", 0), ("mine", 2), ("table", 1)):
        db.add(
            SessionNote(
                session_id=sessions[0].id,
                user_id=dana.id,
                content=f"note {visibility}",
                visibility=visibility,
                created_at=_T0 + timedelta(minutes=minute),
            )
        )
    await db.flush()


async def _data(api, campaign_id) -> dict:
    response = await api("dana", "GET", f"/api/campaigns/{campaign_id}/export")
    assert response.status_code == 200, response.text
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    return json.loads(archive.read("data.json"))


async def test_rows_come_out_in_the_order_they_were_made(db, world, api):
    await _seed_shuffled(db, world)
    data = await _data(api, world.campaign.id)

    page = next(e for e in data["lore_entries"] if e["title"] == "The ordered page")
    assert [a["alias"] for a in page["aliases"]] == ["Alias 2", "Alias 0", "Alias 1"]

    titles = {s["key"]: s["title"] for s in data["sessions"]}
    assert [titles[k] for k in page["session_appearances"]] == [
        "Order 2",
        "Order 0",
        "Order 1",
    ]

    first = next(s for s in data["sessions"] if s["title"] == "Order 0")
    assert [n["content"] for n in first["notes"]] == [
        "note gm",
        "note table",
        "note mine",
    ]


async def test_two_exports_of_one_campaign_are_the_same_file(db, world, api):
    await _seed_shuffled(db, world)
    campaign_id = world.campaign.id
    # Enough rows that an unordered join would have room to differ.
    db.add_all(
        LoreEntry(
            campaign_id=campaign_id,
            entry_type=LoreType.document,
            title=f"Same {i}",
            body="x",
        )
        for i in range(40)
    )
    await db.flush()

    first = await _data(api, campaign_id)
    second = await _data(api, campaign_id)
    first.pop("exported_at")
    second.pop("exported_at")
    assert first == second
    assert json.dumps(first) == json.dumps(second)
