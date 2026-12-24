"""What a clone does once its campaign exists: the packs, then the invitations,
and the word on the job of what did not come (#1655)."""

# ruff: noqa: F811
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select

from app import database
from app.models.audit_log import AuditLog
from app.models.campaign_invite import CampaignInvite
from app.models.content_pack import ContentPack
from app.models.import_job import ImportJob
from app.services import clone_service, import_jobs
from app.tasks import import_jobs as import_tasks
from tests.content_pack_support import ORC_LIKE_LICENCE
from tests.test_poll_marker_claims import committed  # noqa: F401
from tests.test_reference_search import make_entry, make_pack


@pytest.fixture(autouse=True)
async def _audit_rows_do_not_outlive_the_test(committed):
    """These tests really commit, and the record keeps its rows when a campaign
    goes, so another file's count would find them."""
    async with committed._factory() as db:
        before = set(await db.scalars(select(AuditLog.id)))
    yield
    async with committed._factory() as db:
        await db.execute(delete(AuditLog).where(AuditLog.id.not_in(before)))
        await db.commit()


def _job(source: uuid.UUID, gm: uuid.UUID) -> clone_service.CloneJob:
    return clone_service.CloneJob(
        source_id=str(source),
        user_id=str(gm),
        name="Two",
        pages=[],
        maps=False,
        include_packs=True,
        include_safety=False,
        invite_same_people=True,
    )


async def _two_packs(committed, source: uuid.UUID) -> None:
    """One pack with nothing in it, which can't be copied, and a good one that
    is read after it."""
    async with committed._factory() as db:
        for key in ("aa-empty", "bb-good"):
            pack = await make_pack(
                db,
                key=key,
                scope="campaign",
                campaign_id=source,
                licence=ORC_LIKE_LICENCE,
            )
        await make_entry(db, pack, slug="ogre", name="Ogre")
        await db.commit()


async def test_a_pack_that_cannot_be_copied_costs_only_itself(committed):
    gm = await committed.user("GM")
    source = await committed.campaign(gm)
    await committed.player(source, "Priya")
    new = await committed.campaign(gm)
    await _two_packs(committed, source)

    outcome = clone_service.CloneOutcome()
    async with database.task_session() as db:
        await clone_service.finish(_job(source, gm), new, db, outcome)

    copied = await committed.scalars(
        select(ContentPack.key).where(ContentPack.campaign_id == new)
    )
    invites = await committed.scalars(
        select(CampaignInvite.id).where(CampaignInvite.campaign_id == new)
    )
    assert len(copied) == 1 and len(invites) == 1
    assert len(outcome.packs_left_out) == 1
    assert outcome.invitations_failed is False
    # Both campaigns' records say what was done.
    audited = await committed.scalars(
        select(AuditLog.campaign_id).where(AuditLog.campaign_id.in_([source, new]))
    )
    assert set(audited) == {source, new}


async def _done_clone(committed, gm: uuid.UUID, new: uuid.UUID) -> uuid.UUID:
    job = ImportJob(
        id=uuid.uuid4(),
        user_id=gm,
        status="done",
        kind="clone",
        clone_args={},
        result={"id": str(new), "name": "Two"},
        finished_at=datetime.now(timezone.utc),
    )
    async with committed._factory() as db:
        db.add(job)
        await db.commit()
    return job.id


@pytest.mark.parametrize("breaks", [False, True])
async def test_the_job_is_working_until_the_finishing_has_ended(
    committed, monkeypatch, breaks
):
    """However it ended: a finishing that raised must not leave the dialog
    waiting."""
    gm = await committed.user("GM")
    source = await committed.campaign(gm)
    new = await committed.campaign(gm)
    await _two_packs(committed, source)
    job_id = await _done_clone(committed, gm, new)

    async def read() -> dict:
        async with committed._factory() as db:
            return import_jobs.view(await import_jobs.get_job(db, job_id))

    before = await read()
    assert before["status"] == "working" and before["result"] is None

    if breaks:

        async def refuse(*_a, **_k):
            raise RuntimeError("no")

        monkeypatch.setattr(clone_service, "finish", refuse)
    await import_tasks._finish_clone(str(job_id), _job(source, gm), new)

    after = await read()
    assert after["status"] == "done"
    assert after["result"]["id"] == str(new)
    left = after["result"]["clone"]
    assert left["invitations_failed"] is False
    assert len(left["packs_left_out"]) == (0 if breaks else 1)


def _view(**over) -> dict:
    fields = {
        "id": uuid.uuid4(),
        "kind": "clone",
        "status": "done",
        "result": {"id": "x"},
        "finished_at": datetime.now(timezone.utc),
        **over,
    }
    return import_jobs.view(ImportJob(**fields))


def test_a_worker_that_died_while_finishing_does_not_hold_the_job():
    long_ago = datetime.now(timezone.utc) - timedelta(
        seconds=import_jobs.CLONE_FINISHING_SECONDS + 1
    )
    assert _view()["status"] == "working"
    assert _view(finished_at=long_ago)["status"] == "done"
    assert _view(finished_at=long_ago)["result"] == {"id": "x"}


def test_an_import_is_done_when_it_is_done():
    assert _view(kind="import")["status"] == "done"
