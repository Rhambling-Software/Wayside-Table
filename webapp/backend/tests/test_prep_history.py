"""Generation history as lane 6 reads it (PR 2, #732, D39, PREP-3).

A run is kept by being in a sheet (or For later), and anything else clears 30
days after it was made, or after it was taken out of a sheet. History's rows
say where each run lives and when it clears (PR-150); Delete is soft, with an
undo (IS-344), and a run a sheet keeps can't be deleted from History. The
sheet's own History section lists what was made for it and not kept.

Every name here is invented for this file.
"""

from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.generation_result import GenerationResult
from app.models.prep_item import PrepItem
from app.models.prep_sheet import PrepSheet
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.shelf_pin import ShelfPin
from app.models.user import User
from app.services import generation_result_service as svc

NOW = datetime.now(timezone.utc)


def _history(campaign: Campaign) -> str:
    return f"/api/campaigns/{campaign.id}/workbench/history"


async def _session(db: AsyncSession, campaign: Campaign, gm_user: User, days=7):
    session = Session(
        campaign_id=campaign.id,
        title="Kettlebridge",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=NOW + timedelta(days=days),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()
    return session


async def _run(
    db: AsyncSession,
    campaign: Campaign,
    *,
    tool_id: str = "description",
    params: dict | None = None,
    output: dict | None = None,
    session: Session | None = None,
    days_ago: float = 0,
    status: str = "ready",
) -> GenerationResult:
    run = GenerationResult(
        campaign_id=campaign.id,
        tool_id=tool_id,
        params=params if params is not None else {"subject": "the assay yard at dusk"},
        output=output if output is not None else {"one_liner": "Lamps sway."},
        status=status,
        session_id=session.id if session else None,
        created_at=NOW - timedelta(days=days_ago),
    )
    db.add(run)
    await db.flush()
    return run


def _item(run: GenerationResult, session: Session | None, **kwargs) -> PrepItem:
    return PrepItem(
        campaign_id=run.campaign_id,
        session_id=session.id if session else None,
        section="generated",
        kind="generation",
        generation_result_id=run.id,
        snapshot={"kind": "generation", "tool_id": run.tool_id},
        **kwargs,
    )


async def _rows(client: AsyncClient, campaign: Campaign, **params) -> dict:
    resp = await client.get(_history(campaign), params=params)
    assert resp.status_code == 200, resp.text
    return {r["id"]: r for r in resp.json()}


def _at(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


# ── Where it lives (PR-150) ──────────────────────────────────────────────────


async def test_a_run_in_a_sheet_says_so_and_never_clears(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    session = await _session(db, campaign, gm_user)
    run = await _run(db, campaign, session=session)
    item = _item(run, session)
    db.add(item)
    await db.flush()

    row = (await _rows(gm_client, campaign))[str(run.id)]

    assert row["kept_by"] == {
        "as": "item",
        "item_id": str(item.id),
        "session": {
            "session_id": str(session.id),
            "number": session.number,
            "title": "Kettlebridge",
        },
        "pin": None,
    }
    assert row["clears_at"] is None
    assert row["replaced"] is False
    assert row["deleted_at"] is None


async def test_a_run_kept_for_later_has_no_session(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    run = await _run(db, campaign)
    db.add(_item(run, None))
    await db.flush()

    row = (await _rows(gm_client, campaign))[str(run.id)]
    assert row["kept_by"]["as"] == "item"
    assert row["kept_by"]["session"] is None
    assert row["clears_at"] is None


async def test_a_pinned_item_shows_its_span(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """ "In Session 8's sheet · pinned, Sessions 8–11"."""
    first = await _session(db, campaign, gm_user, days=7)
    last = await _session(db, campaign, gm_user, days=28)
    run = await _run(db, campaign, session=first)
    pin = ShelfPin(
        campaign_id=campaign.id,
        card_kind="generation",
        generation_result_id=run.id,
        start_session_id=first.id,
        end_session_id=last.id,
    )
    db.add(pin)
    await db.flush()
    db.add(_item(run, first, pin_id=pin.id))
    await db.flush()

    kept = (await _rows(gm_client, campaign))[str(run.id)]["kept_by"]
    assert kept["pin"]["start"]["session_id"] == str(first.id)
    assert kept["pin"]["end"]["session_id"] == str(last.id)
    assert kept["pin"]["pinned"] is False


async def test_a_loose_run_clears_thirty_days_after_it_was_made(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    run = await _run(db, campaign, days_ago=3)
    row = (await _rows(gm_client, campaign))[str(run.id)]
    assert row["kept_by"] is None
    expected = run.created_at + timedelta(days=30)
    assert abs((_at(row["clears_at"]) - expected).total_seconds()) < 1


async def test_a_run_taken_out_of_a_sheet_clears_thirty_days_after_that(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    session = await _session(db, campaign, gm_user)
    run = await _run(db, campaign, session=session, days_ago=40)
    removed_at = NOW - timedelta(days=2)
    db.add(_item(run, session, removed_at=removed_at))
    await db.flush()

    row = (await _rows(gm_client, campaign))[str(run.id)]
    assert row["kept_by"] is None
    expected = removed_at + timedelta(days=30)
    assert abs((_at(row["clears_at"]) - expected).total_seconds()) < 1


async def test_the_sheets_plan_is_kept_and_a_replaced_one_says_so(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """ "Replaced · clears in 30 days" (PR-150)."""
    session = await _session(db, campaign, gm_user)
    replaced = await _run(
        db, campaign, tool_id="session_prep", params={}, session=session, days_ago=1
    )
    current = await _run(
        db, campaign, tool_id="session_prep", params={}, session=session
    )
    db.add(
        PrepSheet(
            campaign_id=campaign.id,
            session_id=session.id,
            plan_result_id=current.id,
            version=0,
        )
    )
    await db.flush()

    rows = await _rows(gm_client, campaign)
    assert rows[str(current.id)]["kept_by"]["as"] == "plan"
    assert rows[str(current.id)]["clears_at"] is None
    assert rows[str(current.id)]["replaced"] is False
    assert rows[str(replaced.id)]["replaced"] is True
    assert rows[str(replaced.id)]["kept_by"] is None
    assert rows[str(replaced.id)]["clears_at"] is not None


async def test_a_failed_run_clears_like_any_other(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    """P12: nothing keeps a run that never finished. The old keep-pin that
    held the failed ones is gone, so they clear 30 days after they were made."""
    run = await _run(db, campaign, status="failed", days_ago=10)
    row = (await _rows(gm_client, campaign))[str(run.id)]
    assert row["kept_by"] is None
    assert "pinned" not in row
    expected = run.created_at + timedelta(days=30)
    assert abs((_at(row["clears_at"]) - expected).total_seconds()) < 1


# ── What it was ──────────────────────────────────────────────────────────────


async def test_each_row_says_what_it_was(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    session = await _session(db, campaign, gm_user)
    runs = {
        "The assay yard at dusk": await _run(
            db, campaign, params={"subject": "The assay yard at dusk"}
        ),
        "Settlement names": await _run(
            db,
            campaign,
            tool_id="names",
            params={"category": "settlement", "prompt": None},
            output={"options": []},
        ),
        # Said as the page type is, newer runs carrying ``kind`` (#1257).
        "NPC names": await _run(
            db,
            campaign,
            tool_id="names",
            params={"kind": "npc", "style": "hearth"},
            output={"options": []},
        ),
        "Halvard Crane": await _run(
            db,
            campaign,
            tool_id="instant_npc",
            params={"count": 1},
            output={"npcs": [{"name": "Halvard Crane"}]},
        ),
        "4 rumours": await _run(
            db,
            campaign,
            tool_id="rumor",
            params={"count": 4},
            output={"rumors": [{"text": "x"}] * 4},
        ),
        f"Session {session.number}": await _run(
            db, campaign, tool_id="session_prep", params={}, session=session
        ),
        "What lies under the ferry": await _run(
            db,
            campaign,
            tool_id="random_table",
            params={"prompt": "What lies under the ferry"},
            output={"entries": []},
        ),
    }
    rows = await _rows(gm_client, campaign)
    for label, run in runs.items():
        assert rows[str(run.id)]["label"] == label


# ── Filters ──────────────────────────────────────────────────────────────────


async def test_the_group_filter_takes_several_tools(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    names = await _run(db, campaign, tool_id="names", params={"category": "npc"})
    rumor = await _run(db, campaign, tool_id="rumor", params={})
    await _run(db, campaign, tool_id="description")

    resp = await gm_client.get(
        _history(campaign), params=[("tool_id", "names"), ("tool_id", "rumor")]
    )
    assert {r["id"] for r in resp.json()} == {str(names.id), str(rumor.id)}


async def test_the_history_of_one_session(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    session = await _session(db, campaign, gm_user)
    mine = await _run(db, campaign, session=session)
    await _run(db, campaign)
    rows = await _rows(gm_client, campaign, session_id=str(session.id))
    assert list(rows) == [str(mine.id)]


# ── Delete, with an undo (IS-344) ────────────────────────────────────────────


async def test_delete_is_undone_by_restore(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    run = await _run(db, campaign)

    deleted = await gm_client.delete(f"{_history(campaign)}/{run.id}")
    assert deleted.status_code == 204
    assert str(run.id) not in await _rows(gm_client, campaign)
    assert (await gm_client.get(f"{_history(campaign)}/{run.id}")).status_code == 404
    # Still there to undo.
    assert (await db.get(GenerationResult, run.id)).deleted_at is not None

    restored = await gm_client.post(f"{_history(campaign)}/{run.id}/restore")
    assert restored.status_code == 200
    assert restored.json()["deleted_at"] is None
    assert str(run.id) in await _rows(gm_client, campaign)


async def test_a_run_a_sheet_keeps_is_not_deleted_from_history(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    session = await _session(db, campaign, gm_user)
    run = await _run(db, campaign, session=session)
    db.add(_item(run, session))
    await db.flush()

    resp = await gm_client.delete(f"{_history(campaign)}/{run.id}")
    assert resp.status_code == 409
    assert "sheet" in resp.json()["detail"]
    assert (await db.get(GenerationResult, run.id)).deleted_at is None


# ── The sweep ────────────────────────────────────────────────────────────────


async def test_the_sweep_spares_what_is_kept(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    session = await _session(db, campaign, gm_user)
    loose = await _run(db, campaign, days_ago=40)
    in_sheet = await _run(db, campaign, session=session, days_ago=40)
    for_later = await _run(db, campaign, days_ago=40)
    removed_long_ago = await _run(db, campaign, session=session, days_ago=80)
    removed_lately = await _run(db, campaign, session=session, days_ago=80)
    plan = await _run(
        db, campaign, tool_id="session_prep", session=session, days_ago=40
    )
    failed = await _run(db, campaign, days_ago=40, status="failed")
    recent = await _run(db, campaign, days_ago=2)
    deleted_lately = await _run(db, campaign, days_ago=2)
    deleted_just_now = await _run(db, campaign, days_ago=2)
    deleted_lately.deleted_at = NOW - timedelta(days=2)
    deleted_just_now.deleted_at = NOW - timedelta(hours=1)
    db.add_all(
        [
            _item(in_sheet, session),
            _item(for_later, None),
            _item(removed_long_ago, session, removed_at=NOW - timedelta(days=45)),
            _item(removed_lately, session, removed_at=NOW - timedelta(days=5)),
            PrepSheet(
                campaign_id=campaign.id,
                session_id=session.id,
                plan_result_id=plan.id,
                version=0,
            ),
        ]
    )
    await db.flush()

    await svc.delete_expired(db, older_than_days=30)

    left = set(
        (
            await db.scalars(
                select(GenerationResult.id).where(
                    GenerationResult.campaign_id == campaign.id
                )
            )
        ).all()
    )
    assert left == {
        in_sheet.id,
        for_later.id,
        removed_lately.id,
        plan.id,
        recent.id,
        deleted_just_now.id,
    }
    assert loose.id not in left
    assert removed_long_ago.id not in left
    assert failed.id not in left  # P12: no old pin keeps it
    assert deleted_lately.id not in left


# ── The sheet's History section ──────────────────────────────────────────────


async def test_the_sheet_lists_what_was_made_for_it_and_not_kept(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    session = await _session(db, campaign, gm_user)
    kept = await _run(db, campaign, session=session, days_ago=3)
    older = await _run(db, campaign, session=session, days_ago=2)
    newer = await _run(db, campaign, session=session, days_ago=1)
    gone = await _run(db, campaign, session=session)
    gone.deleted_at = NOW
    elsewhere = await _run(db, campaign)
    plan = await _run(db, campaign, tool_id="session_prep", params={}, session=session)
    replaced = await _run(
        db, campaign, tool_id="session_prep", params={}, session=session, days_ago=4
    )
    db.add_all(
        [
            _item(kept, session),
            PrepSheet(
                campaign_id=campaign.id,
                session_id=session.id,
                plan_result_id=plan.id,
                version=0,
            ),
        ]
    )
    await db.flush()

    body = (await gm_client.get(f"/api/sessions/{session.id}/prep")).json()

    history = body["history"]
    assert [h["id"] for h in history] == [
        str(newer.id),
        str(older.id),
        str(replaced.id),
    ]
    assert history[2]["replaced"] is True
    assert history[0]["clears_at"] is not None
    # A label starts with a capital, whatever the GM typed.
    assert history[0]["label"] == "The assay yard at dusk"
    assert str(elsewhere.id) not in {h["id"] for h in history}
