"""Recent changes, Wiki health, merging two pages, and personal notes (lane 8
PR 2b, #734; IS-051, IS-055 to IS-060, IS-105, D69, D197).

The same table as the discussions tests (:mod:`tests.discussions.world`).
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.models.discussion import DiscussionThread
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryAlias,
    LoreEntryOwner,
    LoreEntryOwnerRole,
    LoreLink,
    LoreNameTarget,
    LoreReference,
    LoreRelationship,
    LoreSessionAppearance,
    LoreType,
)
from app.models.lore_personal_note import LorePersonalNote
from app.services import draft_service, lore_service, wiki_feed, wiki_merge
from app.services.audience_service import Audience


def _lore(world, entry_id: str = "") -> str:
    base = f"/api/campaigns/{world.campaign.id}/lore"
    return f"{base}/{entry_id}" if entry_id else base


# ── Recent changes ───────────────────────────────────────────────────────────


async def test_recent_changes_hides_a_gm_only_page_and_its_deletion(api, world, db):
    await lore_service.create_lore_entry(
        db,
        world.campaign.id,
        world.id("dana"),
        LoreType.concept,
        "Everyone reads this",
        "Plain text.",
        linked_session_id=None,
    )
    secret = await lore_service.create_lore_entry(
        db,
        world.campaign.id,
        world.id("dana"),
        LoreType.concept,
        "GMs only",
        "Secret text.",
        linked_session_id=None,
        audience=Audience("gm"),
    )
    await lore_service.delete_lore_entry(db, secret, deleted_by=world.id("dana"))

    gm_view = await api(
        "dana", "GET", f"/api/campaigns/{world.campaign.id}/wiki/recent"
    )
    assert gm_view.status_code == 200
    gm_titles = {i["title"] for i in gm_view.json()["items"]}
    assert "Everyone reads this" in gm_titles
    assert "GMs only" in gm_titles
    kinds = {i["kind"] for i in gm_view.json()["items"] if i["title"] == "GMs only"}
    assert kinds == {"created", "deleted"}

    player_view = await api(
        "ade", "GET", f"/api/campaigns/{world.campaign.id}/wiki/recent"
    )
    assert player_view.status_code == 200
    player_titles = {i["title"] for i in player_view.json()["items"]}
    assert "Everyone reads this" in player_titles
    assert "GMs only" not in player_titles


async def test_recent_changes_hides_a_page_that_is_the_gms_own(api, world, db):
    """A page still there, not only a deleted one (#1650)."""
    await lore_service.create_lore_entry(
        db,
        world.campaign.id,
        world.id("dana"),
        LoreType.concept,
        "Count Ferrow",
        "Secret text.",
        linked_session_id=None,
        audience=Audience("gm"),
    )
    url = f"/api/campaigns/{world.campaign.id}/wiki/recent"
    assert "Count Ferrow" in (await api("dana", "GET", url)).text
    seen = await api("priya", "GET", url)
    assert seen.status_code == 200
    assert "Count Ferrow" not in seen.text


@pytest.mark.parametrize("with_text", [False, True])
async def test_a_revealed_page_is_in_recent_changes(api, world, db, with_text):
    page = await lore_service.create_lore_entry(
        db,
        world.campaign.id,
        world.id("dana"),
        LoreType.concept,
        "Count Ferrow",
        "Secret text.",
        linked_session_id=None,
        audience=Audience("gm"),
    )
    url = f"/api/campaigns/{world.campaign.id}/wiki/recent?filter=revealed"

    async def save(kind):
        body = {"audience": {"kind": kind}}
        if with_text:
            body["body"] = f"Text for {kind}."
        saved = await api("dana", "PATCH", _lore(world, page.id), json=body)
        assert saved.status_code == 200, saved.text

    await save("gm")
    assert (await api("dana", "GET", url)).json()["items"] == []
    await save("table")
    (seen,) = (await api("priya", "GET", url)).json()["items"]
    assert (seen["kind"], seen["title"]) == ("revealed", "Count Ferrow")
    # Taken back: the page is the GMs' again, and so is the news of it.
    await save("gm")
    assert (await api("priya", "GET", url)).json()["items"] == []
    assert len((await api("dana", "GET", url)).json()["items"]) == 1


async def test_recent_changes_drops_an_edit_that_did_not_change_the_readers_view(
    api, world, db
):
    entry = await lore_service.create_lore_entry(
        db,
        world.campaign.id,
        world.id("dana"),
        LoreType.concept,
        "A page with a secret",
        "Public line one.",
        linked_session_id=None,
    )
    # A GM-only block added: the table's rendered view doesn't change.
    await lore_service.update_lore_entry(
        db,
        entry,
        {"body": "Public line one.\n\n:::gm\nA secret aside.\n:::"},
        editor_id=world.id("dana"),
    )
    player_view = await api(
        "ade", "GET", f"/api/campaigns/{world.campaign.id}/wiki/recent"
    )
    events = [
        i for i in player_view.json()["items"] if i["title"] == "A page with a secret"
    ]
    assert [e["kind"] for e in events] == ["created"]  # the "updated" line is dropped

    gm_view = await api(
        "dana", "GET", f"/api/campaigns/{world.campaign.id}/wiki/recent"
    )
    gm_events = [
        i for i in gm_view.json()["items"] if i["title"] == "A page with a secret"
    ]
    assert {e["kind"] for e in gm_events} == {"created", "updated"}


async def test_the_filter_is_validated(api, world):
    response = await api(
        "dana",
        "GET",
        f"/api/campaigns/{world.campaign.id}/wiki/recent?filter=nonsense",
    )
    assert response.status_code == 422


# ── History (D69) ────────────────────────────────────────────────────────────


async def test_history_opens_to_anyone_who_may_edit_and_drops_unchanged_versions(
    api, world, db
):
    entry = await lore_service.create_lore_entry(
        db,
        world.campaign.id,
        world.id("dana"),
        LoreType.concept,
        "Odile's file",
        "The first line.",
        linked_session_id=None,
    )
    await lore_service.update_lore_entry(
        db,
        entry,
        {"body": "The first line.\n\n:::gm\nOnly Dana reads this.\n:::"},
        editor_id=world.id("dana"),
    )
    await lore_service.update_lore_entry(
        db,
        entry,
        {"body": "The second line.\n\n:::gm\nOnly Dana reads this.\n:::"},
        editor_id=world.id("dana"),
    )

    # own_pages mode (the default): a player who neither made nor owns the
    # page may not see its History.
    refused = await api("ade", "GET", _lore(world, f"{entry.id}/versions"))
    assert refused.status_code == 403

    # The GM sees every version (three snapshots' worth of history exists,
    # but consecutive ones whose table+GM view is identical collapse — here
    # each edit changed the GM's own view, so nothing collapses for her).
    gm_versions = await api("dana", "GET", _lore(world, f"{entry.id}/versions"))
    assert gm_versions.status_code == 200
    assert len(gm_versions.json()) == 2


# ── Wiki health ──────────────────────────────────────────────────────────────


async def test_wiki_health_is_gm_only_and_finds_wanted_and_orphans(api, world, db):
    await lore_service.create_lore_entry(
        db,
        world.campaign.id,
        world.id("dana"),
        LoreType.concept,
        "Links to nowhere",
        "See [[A page nobody wrote]] for more.",
        linked_session_id=None,
    )
    refused = await api("ade", "GET", f"/api/campaigns/{world.campaign.id}/wiki/health")
    assert refused.status_code == 403

    report = await api("dana", "GET", f"/api/campaigns/{world.campaign.id}/wiki/health")
    assert report.status_code == 200
    body = report.json()
    wanted_titles = {w["title"] for w in body["wanted"]}
    assert "A page nobody wrote" in wanted_titles
    orphan_titles = {o["title"] for o in body["orphans"]}
    assert "Links to nowhere" in orphan_titles


async def test_wiki_health_finds_a_near_duplicate_title(api, world, db):
    await lore_service.create_lore_entry(
        db,
        world.campaign.id,
        world.id("dana"),
        LoreType.npc,
        "Odile Marsh",
        "The surveyor.",
        linked_session_id=None,
    )
    await lore_service.create_lore_entry(
        db,
        world.campaign.id,
        world.id("dana"),
        LoreType.npc,
        "Odille Marsh",
        "Spelled differently.",
        linked_session_id=None,
    )
    report = await api("dana", "GET", f"/api/campaigns/{world.campaign.id}/wiki/health")
    pairs = {
        frozenset({d["a"]["title"], d["b"]["title"]})
        for d in report.json()["possible_duplicates"]
    }
    assert frozenset({"Odile Marsh", "Odille Marsh"}) in pairs


# ── Personal notes (IS-105, D197) ────────────────────────────────────────────


async def test_personal_notes_are_private_to_the_writer_and_open_to_gms(api, world, db):
    entry = await lore_service.create_lore_entry(
        db,
        world.campaign.id,
        world.id("dana"),
        LoreType.concept,
        "A quest page",
        "The quest.",
        linked_session_id=None,
    )
    empty = await api("priya", "GET", _lore(world, f"{entry.id}/notes"))
    assert empty.status_code == 200
    assert empty.json() == {"body": "", "updated_at": None}

    saved = await api(
        "priya", "PUT", _lore(world, f"{entry.id}/notes"), json={"body": "My own plan."}
    )
    assert saved.status_code == 200
    assert saved.json()["body"] == "My own plan."

    # Another player never sees it through the plain endpoint.
    other = await api("ade", "GET", _lore(world, f"{entry.id}/notes"))
    assert other.json()["body"] == ""

    # A GM may read it by name (D197: "the same as D97").
    gm_read = await api(
        "dana", "GET", _lore(world, f"{entry.id}/notes/{world.id('priya')}")
    )
    assert gm_read.status_code == 200
    assert gm_read.json()["body"] == "My own plan."

    # A non-GM may not use the by-user route, even for their own id.
    refused = await api(
        "priya", "GET", _lore(world, f"{entry.id}/notes/{world.id('priya')}")
    )
    assert refused.status_code == 403


# ── Merge (IS-060) ───────────────────────────────────────────────────────────


async def test_starting_a_merge_rejects_self_and_bot_proposals(api, world, db):
    target = await lore_service.create_lore_entry(
        db,
        world.campaign.id,
        world.id("dana"),
        LoreType.npc,
        "Odile Marsh",
        "The surveyor.",
        linked_session_id=None,
    )
    self_merge = await api(
        "dana",
        "POST",
        _lore(world, f"{target.id}/merge"),
        json={"from_entry_id": str(target.id)},
    )
    assert self_merge.status_code == 422

    bot_merge = await api(
        "dana",
        "POST",
        _lore(world, f"{target.id}/merge"),
        json={"from_entry_id": str(world.proposal.id)},
    )
    assert bot_merge.status_code == 404

    with patch("app.services.draft_service._enqueue_llm_task"):
        started = await api(
            "dana",
            "POST",
            _lore(world, f"{target.id}/merge"),
            json={"from_entry_id": str(world.article.id)},
        )
    assert started.status_code == 201, started.text
    assert started.json()["mode"] == "merge"


async def test_merge_pages_moves_everything_and_trashes_the_source(db, world):
    target = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.npc,
        title="Odile Marsh",
        body="The surveyor.",
    )
    source = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.npc,
        title="Odille Marsh",
        body="A duplicate entry.",
    )
    db.add_all([target, source])
    await db.flush()
    db.add(LoreEntryAlias(lore_entry_id=source.id, alias="The surveyor's clerk"))
    db.add(
        LoreRelationship(
            campaign_id=world.campaign.id,
            from_entry_id=source.id,
            to_entry_id=world.article.id,
            relation_label="works at",
        )
    )
    db.add(
        LoreLink(
            campaign_id=world.campaign.id,
            from_entry_id=world.article.id,
            to_entry_id=source.id,
            to_title="Odille Marsh",
            to_key="odille marsh",
            position=0,
        )
    )
    db.add_all(
        [
            LoreLink(
                campaign_id=world.campaign.id,
                from_entry_id=source.id,
                to_entry_id=world.article.id,
                to_title=world.article.title,
                to_key=world.article.title.casefold(),
                position=0,
            ),
            LoreNameTarget(
                campaign_id=world.campaign.id,
                name="The clerk",
                name_key="the clerk",
                lore_entry_id=source.id,
            ),
            LoreReference(
                campaign_id=world.campaign.id,
                lore_entry_id=source.id,
                label="The first time",
                kind="session",
                target_id=world.played.id,
                position=0,
            ),
        ]
    )
    db.add(LoreSessionAppearance(lore_entry_id=source.id, session_id=world.played.id))
    db.add(
        LoreEntryOwner(
            lore_entry_id=source.id,
            user_id=world.id("priya"),
            owner_role=LoreEntryOwnerRole.secondary,
        )
    )
    db.add(
        LorePersonalNote(
            user_id=world.id("priya"), lore_entry_id=source.id, body="Watch her."
        )
    )
    thread = DiscussionThread(
        campaign_id=world.campaign.id,
        kind="discussion",
        title="About Odille",
        audience_kind="table",
        lore_entry_id=source.id,
        started_by=world.id("dana"),
    )
    db.add(thread)
    await db.flush()

    await wiki_merge.merge_pages(
        db, target=target, source=source, actor_id=world.id("dana")
    )
    await db.commit()

    await db.refresh(target)
    await db.refresh(source)
    await db.refresh(thread)

    aliases = set(
        (
            await db.execute(
                select(LoreEntryAlias.alias).where(
                    LoreEntryAlias.lore_entry_id == target.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert "Odille Marsh" in aliases  # the old title
    assert "The surveyor's clerk" in aliases  # its own alias, moved over

    rel = await db.scalar(
        select(LoreRelationship).where(LoreRelationship.from_entry_id == target.id)
    )
    assert rel is not None

    link = await db.scalar(select(LoreLink).where(LoreLink.to_entry_id == target.id))
    assert link is not None
    out = await db.scalar(select(LoreLink).where(LoreLink.from_entry_id == target.id))
    assert out is not None and out.to_entry_id == world.article.id
    for moved in (LoreNameTarget, LoreReference):
        assert await db.scalar(
            select(moved.id).where(moved.lore_entry_id == target.id)
        ), moved.__name__

    appearance = await db.scalar(
        select(LoreSessionAppearance).where(
            LoreSessionAppearance.lore_entry_id == target.id
        )
    )
    assert appearance is not None

    owner = await db.scalar(
        select(LoreEntryOwner).where(LoreEntryOwner.lore_entry_id == target.id)
    )
    assert owner is not None

    note = await db.scalar(
        select(LorePersonalNote).where(LorePersonalNote.lore_entry_id == target.id)
    )
    assert note is not None and note.body == "Watch her."

    assert thread.lore_entry_id == target.id
    assert source.deleted_at is not None

    events = (
        (
            await db.execute(
                select(wiki_feed.WikiEvent).where(
                    wiki_feed.WikiEvent.lore_entry_id.in_([target.id, source.id])
                )
            )
        )
        .scalars()
        .all()
    )
    assert {e.kind for e in events} == {"merged"}


async def test_a_merge_via_the_approve_path_does_not_delete_a_live_page(db, world):
    """The bot-proposal path (delete) and the live-page path (fold + trash)
    share one line of code (`draft_service.approve_draft`); this holds the
    live one distinct."""
    target = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.npc,
        title="Odile Marsh",
        body="The surveyor.",
    )
    source = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.npc,
        title="Odille Marsh",
        body="A duplicate entry.",
    )
    db.add_all([target, source])
    await db.flush()
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_merge_draft(
            db, target, source, requested_by=world.id("dana")
        )
    draft.current_body = "The surveyor, and her clerk."
    from app.models.lore_entry_draft import LoreDraftStatus

    draft.status = LoreDraftStatus.ready
    await db.commit()

    await draft_service.approve_draft(db, draft, editor_id=world.id("dana"))

    still_there = await db.get(LoreEntry, source.id)
    assert still_there is not None  # not hard-deleted, unlike a bot's own dup
    assert still_there.deleted_at is not None  # trashed by the merge instead

    refreshed = await db.get(LoreEntry, target.id)
    assert "surveyor, and her clerk" in refreshed.body
