# ruff: noqa: F811
"""Starting a campaign from another one: the setup file, the clone, the one-shot (#125).

(``tests/test_campaign_templates.py`` is the other thing called a template:
the settings presets on New campaign, #727. This file is the design of
``docs/design/campaign-templates.md``, T1 to T12 and Q188 to Q191.)

The table is the discussions tests' (:mod:`tests.discussions.world`): Dana runs
*The Amberwake Accord* with Joss as co-GM, and Priya, Marcus, Tomas, Ines and
Ade play. :func:`_seed` gives the campaign a history worth leaving behind and a
world worth taking, and the tests then look at

* the **file**: every "never" of T4 is absent from the zip, each "always" of
  T2 is in it, and what a copied page carries is cut as T3 says;
* the **clone**: the job, end to end, in the test's own session;
* the **people**: invitations, never members;
* the **one-shot** of Q191 and its single suggestion to archive.
"""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_ai_settings import CampaignAiSettings
from app.models.campaign_table import CampaignTable
from app.models.campaign_invite import CampaignInvite
from app.models.loot import GoldLedgerEntry, LootEntry, XpAward, XpAwardScope
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryAlias,
    LoreEntryOwner,
    LoreEntryOwnerRole,
    LoreSessionAppearance,
    LoreType,
)
from app.models.lore_personal_note import LorePersonalNote
from app.models.milestone import Milestone
from app.models.quest import QuestDetails, QuestObjective
from app.models.safety import SafetyEntry
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_note import SessionNote
from app.models.user import User
from app.reference.affirmation import AFFIRMATION_VERSION
from app.services import (
    discussion_archive,
    prep_shelf_archive,
    clone_service,
    import_jobs,
    invite_service,
    setup_archive,
    wiki_settings_service,
)
from app.tasks import import_jobs as import_tasks
from tests.retention_defaults import set_audio_retention
from tests.content_pack_support import ORC_LIKE_LICENCE
from tests.discussions.world import api, world  # noqa: F401
from tests.import_answer import import_answer
from tests.test_reference_search import make_entry, make_pack

HISTORY = {
    "summary": "TEAL-SUMMARY the party sold the ledger",
    "transcript": "TEAL-TRANSCRIPT [00:01] Priya: we do not sell it",
    "note": "TEAL-NOTE remember the harbour master",
    "loot": "TEAL-LOOT a ring of drowned brass",
    "gold": "TEAL-GOLD the bribe",
    "xp": "TEAL-XP for the fight",
    "milestone": "TEAL-MILESTONE the bridge falls",
    "personal": "TEAL-PERSONAL priya's private doubts",
    "webhook": "https://discord.com/api/webhooks/1/TEAL-WEBHOOK",
    "ai_key": "TEAL-AI-KEY-sk-secret",
    "invite": "TEAL-INVITE-CODE",
}

GM_SECRET = "The mayor is the Survey Office's spy."
WORLD_DATE = {"y": 1492, "m": 2, "d": 9, "precision": "day", "about": False}


async def _seed(api, world, db) -> dict:
    """The campaign's world and its history. Returns the pages by name."""
    campaign = world.campaign
    cid = campaign.id
    played = world.played

    # Settings, so a copy has something to carry.
    campaign.timezone = "Europe/London"
    campaign.reminder_offsets_minutes = [90]
    campaign.quorum_min_players = 3
    campaign.wiki_edit_mode = "gm_only"
    campaign.rsvp_nudge_minutes = None
    campaign.game_system = "Homebrew Heroes"
    campaign.discord_webhook_url = HISTORY["webhook"]
    campaign.guild_id = "123456789"
    campaign.notification_channel_id = "987654321"

    pages: dict[str, LoreEntry] = {}

    def page(title, kind, body, **kw):
        e = LoreEntry(
            campaign_id=cid,
            entry_type=kind,
            title=title,
            body=body,
            audience_kind=kw.pop("audience_kind", "table"),
            **kw,
        )
        db.add(e)
        pages[title] = e
        return e

    kettle = page(
        "Kettlebridge",
        LoreType.settlement,
        "A river town. Ask [[Odile Marsh]], or [[Odile Marsh|the surveyor]], about "
        "[[Hidden Cellar]] and [[Hidden Cellar|the cellar]] and [[The Tidewatch Ledger]]. "
        "A wanted one: [[Nobody Yet]].\n\n"
        f":::gm\n{GM_SECRET}\n:::\n\n"
        f"[^1]: session:{played.id}@0:42 said at the table\n"
        "[^2]: https://example.org/survey",
        summary="Where the river bends.",
        sidebar_fields=[
            {
                "id": "f1",
                "label": "Ruler",
                "value": "See [[Hidden Cellar]]",
                "visibility": "public",
                "start_session_id": str(played.id),
            }
        ],
        timeline_events=[
            {
                "id": "t1",
                "title": "The fall",
                "details": "At [[Hidden Cellar]]",
                "visibility": "public",
                "session_id": str(played.id),
                "start_session_id": str(played.id),
                "world_date": {**WORLD_DATE, "sort": 1},
            }
        ],
    )
    page("Odile Marsh", LoreType.npc, "The surveyor of Kettlebridge.")
    page("Hidden Cellar", LoreType.geography, "Under the ledger house.")
    page("The Idol of Nix", LoreType.deity, "Worshipped by nobody.", audience_kind="gm")
    page(
        "Ossian Vale",
        LoreType.player_character,
        "Priya's character, a surveyor.",
        summary="Ossian",
    )
    page(
        "Learned on the road",
        LoreType.document,
        "Made from a session.",
        linked_session_id=played.id,
    )
    quest = page("The Sister Quill errand", LoreType.quest, "A quest.")
    await db.flush()
    db.add(QuestDetails(lore_entry_id=quest.id, status="completed"))
    await db.flush()
    db.add(
        QuestObjective(
            lore_entry_id=quest.id,
            position=0,
            text="Find her",
            done_session_id=played.id,
        )
    )
    db.add(LoreEntryAlias(lore_entry_id=kettle.id, alias="The Bridge Town"))
    # A former name, and who may know it was one.
    db.add(
        LoreEntryAlias(
            lore_entry_id=kettle.id,
            alias="Old Crossing",
            kind="former",
            audience={
                "kind": "chosen",
                "people": [{"user_id": str(world.id("priya"))}],
            },
        )
    )
    db.add(
        LoreEntryOwner(
            lore_entry_id=kettle.id,
            user_id=world.id("priya"),
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    db.add(LoreSessionAppearance(lore_entry_id=kettle.id, session_id=played.id))
    db.add(
        LorePersonalNote(
            user_id=world.id("priya"), lore_entry_id=kettle.id, body=HISTORY["personal"]
        )
    )

    # The history.
    played.summary = HISTORY["summary"]
    played.transcript = HISTORY["transcript"]
    db.add(
        SessionNote(
            session_id=played.id,
            user_id=world.id("priya"),
            content=HISTORY["note"],
            visibility="gm",
        )
    )
    db.add(
        LootEntry(campaign_id=cid, name=HISTORY["loot"], created_by_id=world.id("dana"))
    )
    db.add(
        GoldLedgerEntry(
            campaign_id=cid,
            amount=Decimal("12"),
            description=HISTORY["gold"],
            created_by_id=world.id("dana"),
        )
    )
    db.add(
        XpAward(
            campaign_id=cid,
            amount=50,
            scope=XpAwardScope.party,
            note=HISTORY["xp"],
            created_by_id=world.id("dana"),
        )
    )
    db.add(Milestone(campaign_id=cid, title=HISTORY["milestone"]))
    db.add(
        SafetyEntry(
            campaign_id=cid,
            kind="line",
            text="Harm to children",
            sort=0,
            created_by=world.id("dana"),
        )
    )
    db.add(CampaignAiSettings(campaign_id=cid, llm_api_key=HISTORY["ai_key"]))
    db.add(
        CampaignInvite(
            campaign_id=cid, code=HISTORY["invite"], created_by=world.id("dana")
        )
    )
    await wiki_settings_service.set_template(db, cid, "npc", "## Wants\n")
    await wiki_settings_service.set_reputation_levels(
        db, cid, [(None, "Hated"), (None, "Welcome")]
    )
    await db.flush()
    # The calendar, by the route that saves one.
    from app.services import world_calendar as engine

    cal = engine.load_preset("twelve_thirty_festivals")
    res = await api(
        "dana", "PUT", f"/api/campaigns/{cid}/calendar", json={"definition": cal}
    )
    assert res.status_code == 200, res.text
    return {name: e for name, e in pages.items()}


def _opened(content: bytes) -> tuple[zipfile.ZipFile, dict]:
    archive = zipfile.ZipFile(io.BytesIO(content))
    return archive, json.loads(archive.read("data.json"))


async def _ticked(api, world) -> list[uuid.UUID]:
    res = await api("dana", "GET", f"/api/campaigns/{world.campaign.id}/setup")
    assert res.status_code == 200, res.text
    return [
        p["id"] for g in res.json()["groups"] for p in g["pages"] if p["default_ticked"]
    ]


async def _setup_file(api, world, *, pages, who="dana", **more):
    return await api(
        who,
        "POST",
        f"/api/campaigns/{world.campaign.id}/setup-file",
        json={"pages": [str(p) for p in pages], **more},
    )


async def _by_title(db, campaign_id) -> dict[str, LoreEntry]:
    rows = (
        await db.scalars(select(LoreEntry).where(LoreEntry.campaign_id == campaign_id))
    ).all()
    return {r.title: r for r in rows}


@pytest.fixture
def clone_runs_at_once(request, monkeypatch, same_task_session):
    """Run the clone's task body where it is queued, in the test's session."""

    async def run(job_id, clone) -> None:
        # As with a real worker, what the task raises never reaches the request
        # that queued it; the job is left as it stood.
        import logging

        try:
            job = clone_service.CloneJob.from_args(clone)
            if not await import_tasks._build_setup_upload(str(job_id), job):
                return
            answer = await import_tasks._read_import_async(str(job_id))
            if answer["status"] == "done":
                await import_tasks._finish_clone(
                    str(job_id), job, uuid.UUID(answer["campaign_id"])
                )
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("the clone's task raised")

    monkeypatch.setattr(import_jobs, "queue_clone", run)


async def _clone(api, world, *, who="dana", **body):
    body.setdefault("name", "The Amberwake Accord, season two")
    body.setdefault("pages", [])
    return await api(
        who, "POST", f"/api/campaigns/{world.campaign.id}/clone", json=body
    )


# ── Who may ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "path,method",
    [
        ("setup", "GET"),
        ("export", "GET"),
        ("setup-file", "POST"),
        ("clone", "POST"),
        ("archive-suggestion/dismiss", "POST"),
    ],
)
async def test_a_player_is_refused_every_route(api, world, path, method):
    res = await api(
        "priya",
        method,
        f"/api/campaigns/{world.campaign.id}/{path}",
        **({"json": {"name": "x", "pages": []}} if method == "POST" else {}),
    )
    assert res.status_code == 403
    assert "detail" in res.json()


async def test_an_owner_who_is_not_a_gm_is_refused(api, world, db):
    """Ownership grants no content (#644), and a setup carries GM-only text."""
    world.campaign.owner_id = world.id("priya")
    await db.flush()
    for method, path in (("GET", "setup"), ("POST", "setup-file"), ("POST", "clone")):
        res = await api(
            "priya",
            method,
            f"/api/campaigns/{world.campaign.id}/{path}",
            **({"json": {"name": "x", "pages": []}} if method == "POST" else {}),
        )
        assert res.status_code == 403, (path, res.text)
    # And a GM who is not the owner is let in.
    assert (
        await api("joss", "GET", f"/api/campaigns/{world.campaign.id}/setup")
    ).status_code == 200


async def test_someone_outside_the_campaign_is_refused(api, world):
    res = await api("kit", "GET", f"/api/campaigns/{world.campaign.id}/setup")
    assert res.status_code == 403


async def test_a_page_of_another_campaign_cannot_be_named(api, world, db):
    stranger = LoreEntry(
        campaign_id=world.other_campaign.id,
        entry_type=LoreType.npc,
        title="A Tuesday Tide secret",
        body="x",
    )
    db.add(stranger)
    await db.flush()
    res = await _setup_file(api, world, pages=[stranger.id])
    assert res.status_code == 422
    assert res.json() == {"detail": "A page you chose isn't in this campaign."}
    res = await _clone(api, world, pages=[str(stranger.id)])
    assert res.status_code == 422


# ── The dialog's list and its ticks (Q189 a) ─────────────────────────────────


async def test_the_world_starts_ticked_and_the_story_does_not(api, world, db):
    await _seed(api, world, db)
    res = await api("dana", "GET", f"/api/campaigns/{world.campaign.id}/setup")
    body = res.json()
    ticks = {
        p["title"]: p["default_ticked"] for g in body["groups"] for p in g["pages"]
    }
    # The world.
    assert ticks["Kettlebridge"] is True
    assert ticks["Odile Marsh"] is True
    assert ticks["Hidden Cellar"] is True
    assert ticks["The Idol of Nix"] is True
    # The story so far.
    assert ticks["Ossian Vale"] is False
    assert ticks["The Sister Quill errand"] is False
    assert ticks["Learned on the road"] is False  # made from a session
    # An AI proposal still waiting, and a binned page, are not offered at all.
    assert "A ledger the bot guessed at" not in ticks
    assert "A torn page" not in ticks
    kinds = [g["kind"] for g in body["groups"]]
    assert kinds.index("settlement") < kinds.index("player_character")
    assert body["source_name"] == "The Amberwake Accord"
    assert body["members"] == {"players": 5, "gms": 1}
    assert body["safety_entries"] == 1
    assert body["has_maps"] is False
    assert body["affirmation"]["version"] == AFFIRMATION_VERSION


async def test_the_world_kinds_are_exactly_the_ones_the_owner_named():
    assert set(setup_archive.WORLD_KINDS) == {
        "settlement",
        "country",
        "geography",
        "organization",
        "deity",
        "business",
        "historical_event",
        "artifact",
        "creature",
        "concept",
        "document",
        "npc",
    }
    assert set(setup_archive.STORY_KINDS) == {"player_character", "quest"}


# ── The file: what is never in it (T4) ───────────────────────────────────────

#: The sections a setup file may have at its top level. A new section in the
#: export is absent from a setup file until it is added here on purpose.
ALLOWED = {
    "schema_version",
    "exported_at",
    "setup_only",
    "setup",
    "campaign",
    "members",
    "world_calendar",
    "sessions",
    "milestones",
    "lore_entries",
    "lore_relationships",
    "npcs",
    "wiki",
    "wiki_bin",
    "sheet_definitions",
    "parties",
    "loot_entries",
    "xp_awards",
    "gold_entries",
    "table_rules",
    "random_tables",
    "discussions",
    "atlas",
}
HISTORY_LISTS = (
    "members",
    "sessions",
    "milestones",
    "npcs",
    "parties",
    "loot_entries",
    "xp_awards",
    "gold_entries",
    "discussions",
)


async def test_the_file_is_marked_and_holds_only_what_the_design_names(api, world, db):
    pages = await _seed(api, world, db)
    res = await _setup_file(api, world, pages=await _ticked(api, world))
    assert res.status_code == 200, res.text
    assert "_setup.zip" in res.headers["content-disposition"]
    archive, data = _opened(res.content)
    assert data["setup_only"] is True
    assert data["schema_version"] == "21"
    assert data["setup"] == {"copied_from": "The Amberwake Accord"}
    assert set(data) <= ALLOWED
    for name in HISTORY_LISTS:
        assert data[name] == [], name
    # No section the export has for the GMs' prep, the shelf, the trail, the
    # story or the AI.
    for name in ("storyline", "arcs", "prep", "shelf", "scenes", "highlights"):
        assert name not in data
    assert data["wiki_bin"]["pages"] == []
    assert pages  # seeded


async def test_not_one_word_of_the_history_is_anywhere_in_the_zip(api, world, db):
    await _seed(api, world, db)
    res = await _setup_file(
        api, world, pages=await _ticked(api, world), include_safety=False
    )
    archive, data = _opened(res.content)
    everything = "\n".join(
        archive.read(name).decode("utf-8", "replace") for name in archive.namelist()
    )
    for label, word in HISTORY.items():
        assert word not in everything, label
    # Nor the people, the sessions' names, the Discord ids, or the lines & veils.
    for word in (
        "Priya",
        "Marcus",
        "Tidewright's Bargain",
        "Kettlebridge at dusk",
        "123456789",
        "987654321",
        "Harm to children",
    ):
        assert word not in everything, word
    # And nothing a person reads of a campaign: no sessions/ or members.md.
    assert not [
        n for n in archive.namelist() if n.startswith("sessions/") or n == "members.md"
    ]
    assert "setup file" in archive.read("README.md").decode()


async def test_the_settings_the_game_system_and_the_world_are_in_the_file(
    api, world, db
):
    await _seed(api, world, db)
    res = await _setup_file(api, world, pages=await _ticked(api, world))
    _, data = _opened(res.content)
    camp = data["campaign"]
    assert camp["game_system"] == "Homebrew Heroes"
    assert camp["timezone"] == "Europe/London"
    assert camp["reminder_offsets_minutes"] == [90]
    assert camp["rsvp_nudge_minutes"] is None
    settings = camp["setup_settings"]
    assert settings["quorum_min_players"] == 3
    assert settings["wiki_edit_mode"] == "gm_only"
    # The calendar's definition, with no date of any session.
    assert data["world_calendar"]["definition"]["months"]
    # The wiki's templates and levels.
    assert {"entry_type": "npc", "text": "## Wants\n"} in data["wiki"]["templates"]
    assert data["wiki"]["reputation_levels"] == ["Hated", "Welcome"]
    assert data["wiki"]["edit_mode"] == "gm_only"


async def test_lines_and_veils_travel_only_when_asked(api, world, db):
    await _seed(api, world, db)
    pages = await _ticked(api, world)
    _, off = _opened((await _setup_file(api, world, pages=pages)).content)
    _, on = _opened(
        (await _setup_file(api, world, pages=pages, include_safety=True)).content
    )
    assert off["table_rules"] == []
    assert [r["text"] for r in on["table_rules"]] == ["Harm to children"]


async def test_the_gms_random_tables_come_along(api, world, db):
    """In an export, in a copy, and back out of either (#1858)."""
    table = CampaignTable(
        campaign_id=world.campaign.id, name="Trouble", results=["A bell", "A goat"]
    )
    db.add(table)
    await db.flush()
    res = await _setup_file(api, world, pages=[])
    _, data = _opened(res.content)
    assert data["random_tables"] == [
        {"name": "Trouble", "results": ["A bell", "A goat"]}
    ]

    done = import_answer(
        await api(
            "kit",
            "POST",
            "/api/campaigns/import",
            files={"file": ("setup.zip", res.content, "application/zip")},
        )
    )
    new_id = uuid.UUID(done.json()["id"])
    (came,) = await db.scalars(
        select(CampaignTable).where(CampaignTable.campaign_id == new_id)
    )
    assert (came.name, came.results) == ("Trouble", ["A bell", "A goat"])


# ── The file: inside a copied page (T3) ──────────────────────────────────────


async def _kettlebridge(api, world, db, **more) -> dict:
    pages = await _seed(api, world, db)
    chosen = [
        pages[t].id
        for t in ("Kettlebridge", "Odile Marsh", "The Idol of Nix", "Ossian Vale")
    ]
    res = await _setup_file(api, world, pages=chosen, **more)
    _, data = _opened(res.content)
    return {p["title"]: p for p in data["lore_entries"]}


async def test_only_the_chosen_pages_are_copied(api, world, db):
    got = await _kettlebridge(api, world, db)
    assert set(got) == {"Kettlebridge", "Odile Marsh", "The Idol of Nix", "Ossian Vale"}


async def test_gm_only_stays_gm_only_and_nothing_widens(api, world, db):
    got = await _kettlebridge(api, world, db)
    # A GM-only page is a GM-only page.
    assert got["The Idol of Nix"]["audience"] == {"kind": "gm"}
    # A GM-only block is still a block: the text is copied whole, marker and all.
    body = got["Kettlebridge"]["body"]
    assert f":::gm\n{GM_SECRET}\n:::" in body
    assert got["Kettlebridge"]["audience"] == {"kind": "table"}


async def test_links_to_pages_that_were_not_copied_become_plain_words(api, world, db):
    got = await _kettlebridge(api, world, db)
    body = got["Kettlebridge"]["body"]
    # Hidden Cellar and the Ledger stay behind: words, no brackets.
    assert "[[Hidden Cellar" not in body
    assert "about Hidden Cellar and the cellar and The Tidewatch Ledger." in body
    # Odile Marsh is coming: the links are links.
    assert "[[Odile Marsh]]" in body and "[[Odile Marsh|the surveyor]]" in body
    # A link to nothing was wanted there and is wanted here.
    assert "[[Nobody Yet]]" in body
    # The same in a fact and in an event.
    assert got["Kettlebridge"]["sidebar_fields"][0]["value"] == "See Hidden Cellar"
    assert got["Kettlebridge"]["timeline_events"][0]["details"] == "At Hidden Cellar"


def test_delink_reads_a_link_as_the_wiki_does():
    copied = {"odile marsh"}
    elsewhere = {"odile marsh", "hidden cellar", "kettlebridge"}
    text = (
        "A [[Hidden Cellar#Doors]] and ![[Hidden Cellar]] and `[[Hidden Cellar]]`.\n"
        "```\n[[Hidden Cellar]]\n```\n"
        ":::gm\n[[Kettlebridge|the town]] is [[Odile Marsh]]\n:::\n"
        "Escaped \\[[Hidden Cellar]]."
    )
    out = setup_archive.delink(text, copied, elsewhere)
    assert out.split("\n")[0] == "A Hidden Cellar and and `[[Hidden Cellar]]`."
    # Code is text.
    assert "```\n[[Hidden Cellar]]\n```" in out
    # A link inside a GM block is still a link or a word, never a leak.
    assert ":::gm\nthe town is [[Odile Marsh]]\n:::" in out
    assert "\\[[Hidden Cellar]]" in out
    assert setup_archive.delink(None, copied, elsewhere) is None
    assert setup_archive.delink("no links", copied, elsewhere) == "no links"


async def test_everything_that_points_at_a_session_is_dropped(api, world, db):
    got = await _kettlebridge(api, world, db)
    page = got["Kettlebridge"]
    assert page["session_appearances"] == []
    assert page["sidebar_fields"][0]["start_session_key"] is None
    event = page["timeline_events"][0]
    assert event["session_key"] is None and event["start_session_key"] is None
    assert event["milestone_key"] is None
    assert all(
        a["start_session_key"] is None and a["end_session_key"] is None
        for a in page["aliases"]
    )
    assert {a["alias"] for a in page["aliases"]} == {"The Bridge Town", "Old Crossing"}
    # Who may know a former name is a list of this campaign's players.
    assert all(a.get("audience") is None for a in page["aliases"])
    # The footnote that cited a moment of the recording is words now.
    assert f"session:{world.played.id}" not in page["body"]
    assert "[^1]: said at the table" in page["body"]
    assert "[^2]: https://example.org/survey" in page["body"]
    # A page does not know who owned it.
    assert page["owners"] == []


async def test_timeline_events_keep_their_world_dates(api, world, db):
    got = await _kettlebridge(api, world, db)
    event = got["Kettlebridge"]["timeline_events"][0]
    assert event["world_date"] == WORLD_DATE  # no sort number travels


async def test_a_quest_is_copied_as_not_started(api, world, db):
    pages = await _seed(api, world, db)
    res = await _setup_file(api, world, pages=[pages["The Sister Quill errand"].id])
    _, data = _opened(res.content)
    quest = data["lore_entries"][0]["quest"]
    assert quest["status"] == "rumored"
    assert quest["started_session_key"] is None and quest["ended_session_key"] is None
    assert quest["posted_by"] is None
    assert [o["text"] for o in quest["objectives"]] == ["Find her"]
    assert all(o["done_session_key"] is None for o in quest["objectives"])


async def test_personal_notes_are_never_copied(api, world, db):
    """A player's own notes on a page are theirs: not in the file, whether the
    page is copied or not."""
    pages = await _seed(api, world, db)
    res = await _setup_file(api, world, pages=[p.id for p in pages.values()])
    archive, data = _opened(res.content)
    text = "\n".join(
        archive.read(n).decode("utf-8", "replace") for n in archive.namelist()
    )
    assert HISTORY["personal"] not in text
    page = next(p for p in data["lore_entries"] if p["title"] == "Kettlebridge")
    assert page["player_private_notes"] is None and page["gm_notes"] is None


async def test_a_character_page_carries_no_sheet_and_no_stat_block(api, world, db):
    pages = await _seed(api, world, db)
    pages["Ossian Vale"].stats = {"system": "x", "schema_version": 1, "values": {}}
    await db.flush()
    res = await _setup_file(api, world, pages=[pages["Ossian Vale"].id])
    _, data = _opened(res.content)
    page = data["lore_entries"][0]
    assert page["sheet"] is None and page["stats"] is None


# ── Maps ─────────────────────────────────────────────────────────────────────


async def test_maps_come_without_the_trail_and_without_reveals(api, world, db):
    from app.models.map import Atlas, Map, MapMarker, TrailStop
    from app.models.party import Party

    pages = await _seed(api, world, db)
    atlas = Atlas(campaign_id=world.campaign.id, name="The Marches")
    db.add(atlas)
    await db.flush()
    the_map = Map(
        campaign_id=world.campaign.id, atlas_id=atlas.id, name="Kettle Valley"
    )
    db.add(the_map)
    await db.flush()
    db.add(
        MapMarker(
            map_id=the_map.id,
            x=0.2,
            y=0.4,
            kind="place",
            label="The ford",
            lore_entry_id=pages["Hidden Cellar"].id,
            revealed_at=datetime.now(timezone.utc),
        )
    )
    party = Party(campaign_id=world.campaign.id, name="The Lowmoor Irregulars")
    db.add(party)
    await db.flush()
    db.add(
        TrailStop(
            party_id=party.id,
            session_id=world.played.id,
            map_id=the_map.id,
            x=33.0,
            y=44.0,
            days_on_road=1,
        )
    )
    await db.flush()
    ids = [pages["Kettlebridge"].id]
    _, off = _opened((await _setup_file(api, world, pages=ids)).content)
    assert "atlas" not in off
    _, on = _opened((await _setup_file(api, world, pages=ids, maps=True)).content)
    assert [m["name"] for m in on["atlas"]["maps"]] == ["Kettle Valley"]
    marker = on["atlas"]["markers"][0]
    assert marker["label"] == "The ford"
    # It named a page that was not copied: it names none here.
    assert marker["lore_key"] is None
    assert marker["revealed_at"] is None
    assert on["atlas"]["trail"] == []
    overview = (
        await api("dana", "GET", f"/api/campaigns/{world.campaign.id}/setup")
    ).json()
    assert overview["has_maps"] and overview["map_count"] == 1


# ── Files ────────────────────────────────────────────────────────────────────


async def test_a_copied_pages_files_come_and_a_left_behind_pages_do_not(
    api, world, db, clone_runs_at_once
):
    from app.models.lore_entry import LoreAttachment
    from tests.export.test_export_files_maps import TEXT, _attach

    pages = await _seed(api, world, db)
    await _attach(api, db, world, pages["Kettlebridge"], "ledger.txt", TEXT)
    await _attach(api, db, world, pages["Hidden Cellar"], "cellar.txt", TEXT + b"x")
    res = await _setup_file(
        api, world, pages=[pages["Kettlebridge"].id, pages["Odile Marsh"].id]
    )
    archive, data = _opened(res.content)
    files = [n for n in archive.namelist() if n not in ("data.json", "README.md")]
    assert len(files) == 1
    kettle = next(p for p in data["lore_entries"] if p["title"] == "Kettlebridge")
    assert [a["asset_path"] for a in kettle["attachments"]] == files

    # And the clone brings exactly that one into the new campaign.
    done = await _clone(
        api,
        world,
        pages=[str(pages["Kettlebridge"].id), str(pages["Odile Marsh"].id)],
    )
    new_id = uuid.UUID(done.json()["result"]["id"])
    stored = (
        await db.scalars(
            select(LoreAttachment)
            .join(LoreEntry, LoreEntry.id == LoreAttachment.lore_entry_id)
            .where(LoreEntry.campaign_id == new_id)
        )
    ).all()
    assert len(stored) == 1


# ── A setup file through the ordinary import ─────────────────────────────────


async def test_a_setup_file_is_an_ordinary_campaign_file(api, world, db):
    pages = await _seed(api, world, db)
    ids = [pages[t].id for t in ("Kettlebridge", "Odile Marsh", "Hidden Cellar")]
    res = await _setup_file(api, world, pages=ids, include_safety=True)
    done = import_answer(
        await api(
            "kit",
            "POST",
            "/api/campaigns/import",
            files={"file": ("setup.zip", res.content, "application/zip")},
        )
    )
    assert done.status_code == 201, done.text
    new_id = uuid.UUID(done.json()["id"])
    assert done.json()["unlinked_member_count"] == 0

    campaign = await db.get(Campaign, new_id)
    assert campaign.name == "The Amberwake Accord"
    # The importer owns it and is its GM, and nobody else is in it.
    assert campaign.owner_id == world.id("kit")
    members = (
        await db.scalars(
            select(CampaignMember).where(CampaignMember.campaign_id == new_id)
        )
    ).all()
    assert [(m.user_id, m.role) for m in members] == [(world.id("kit"), MemberRole.gm)]
    # The settings, from the setup block as well as the old keys.
    assert campaign.timezone == "Europe/London"
    assert campaign.reminder_offsets_minutes == [90]
    assert campaign.quorum_min_players == 3
    assert campaign.wiki_edit_mode == "gm_only"
    assert campaign.rsvp_nudge_minutes is None
    assert campaign.game_system == "Homebrew Heroes"
    # What is not a setting did not come.
    assert campaign.discord_webhook_url is None and campaign.guild_id is None
    # History is absent: no sessions, no ledger, no notes.
    assert (
        await db.scalars(select(Session).where(Session.campaign_id == new_id))
    ).all() == []
    assert (
        await db.scalars(select(LootEntry).where(LootEntry.campaign_id == new_id))
    ).all() == []
    assert (
        await db.scalars(select(SafetyEntry).where(SafetyEntry.campaign_id == new_id))
    ).all()[0].text == "Harm to children"
    # The pages, the templates, the levels.
    rows = await _by_title(db, new_id)
    assert set(rows) == {"Kettlebridge", "Odile Marsh", "Hidden Cellar"}
    assert (await wiki_settings_service.templates(db, new_id)) == {"npc": "## Wants\n"}
    assert [
        lvl.name for lvl in await wiki_settings_service.reputation_levels(db, new_id)
    ] == ["Hated", "Welcome"]
    from app.services import world_calendar_service

    assert await world_calendar_service.get_definition(db, new_id)


async def test_a_setup_file_with_no_pages_imports(api, world, db):
    await _seed(api, world, db)
    res = await _setup_file(api, world, pages=[])
    done = import_answer(
        await api(
            "kit",
            "POST",
            "/api/campaigns/import",
            files={"file": ("setup.zip", res.content, "application/zip")},
        )
    )
    assert done.status_code == 201, done.text


async def test_an_ordinary_export_is_not_a_setup_file(api, world, db):
    await _seed(api, world, db)
    res = await api("dana", "GET", f"/api/campaigns/{world.campaign.id}/export")
    _, data = _opened(res.content)
    assert "setup_only" not in data
    assert data["sessions"]


async def test_hostile_settings_in_a_setup_file_are_dropped_not_trusted(api, world, db):
    await _seed(api, world, db)
    res = await _setup_file(api, world, pages=[])
    archive, data = _opened(res.content)
    data["campaign"]["setup_settings"] = {
        "timezone": "Not/AZone",
        "reminder_offsets_minutes": [-5, "x"],
        "quorum_min_players": 0,
        "wiki_edit_mode": "everything",
        "advancement": "milestone",
        "highlights_max_quotes": 4,
        "discord_webhook_url": "https://example.invalid/hook",
        "owner_id": str(uuid.uuid4()),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("data.json", json.dumps(data))
    done = import_answer(
        await api(
            "kit",
            "POST",
            "/api/campaigns/import",
            files={"file": ("setup.zip", buf.getvalue(), "application/zip")},
        )
    )
    assert done.status_code == 201, done.text
    campaign = await db.get(Campaign, uuid.UUID(done.json()["id"]))
    assert campaign.advancement == "milestone" and campaign.highlights_max_quotes == 4
    # "everything" is not a mode: the file's own wiki section says gm_only.
    assert campaign.wiki_edit_mode == "gm_only"
    assert campaign.quorum_min_players is None
    assert campaign.timezone == "Europe/London"  # the old key stands
    assert campaign.discord_webhook_url is None
    assert campaign.owner_id == world.id("kit")


async def test_a_setup_files_retention_is_held_to_this_servers_limit(api, world, db):
    """#1600: a file from another server can't keep recordings longer."""
    await _seed(api, world, db)
    res = await _setup_file(api, world, pages=[])
    _, data = _opened(res.content)
    data["campaign"]["setup_settings"] = {
        "audio_retention_mode": "retain_days",
        "audio_retention_days": 3650,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("data.json", json.dumps(data))
    await set_audio_retention(db, "retain_days", 7, "retain_days", 30)
    done = import_answer(
        await api(
            "kit",
            "POST",
            "/api/campaigns/import",
            files={"file": ("setup.zip", buf.getvalue(), "application/zip")},
        )
    )
    assert done.status_code == 201, done.text
    campaign = await db.get(Campaign, uuid.UUID(done.json()["id"]))
    assert campaign.audio_retention_mode == "retain_days"
    assert campaign.audio_retention_days == 30


# ── The clone ────────────────────────────────────────────────────────────────


async def test_the_clone_runs_end_to_end(api, world, db, clone_runs_at_once):
    pages = await _seed(api, world, db)
    ids = [pages[t].id for t in ("Kettlebridge", "Odile Marsh")]
    res = await _clone(api, world, pages=[str(i) for i in ids], maps=False)
    assert res.status_code == 202, res.text
    job = res.json()
    assert job["status"] == "done", job
    new_id = uuid.UUID(job["result"]["id"])
    assert job["result"]["name"] == "The Amberwake Accord, season two"

    campaign = await db.get(Campaign, new_id)
    assert campaign.owner_id == world.id("dana")
    members = (
        await db.scalars(
            select(CampaignMember).where(CampaignMember.campaign_id == new_id)
        )
    ).all()
    assert [(m.user_id, m.role) for m in members] == [(world.id("dana"), MemberRole.gm)]
    assert campaign.timezone == "Europe/London" and campaign.quorum_min_players == 3
    assert (
        await db.scalars(select(Session).where(Session.campaign_id == new_id))
    ).all() == []
    got = await _by_title(db, new_id)
    assert set(got) == {"Kettlebridge", "Odile Marsh"}
    kettle = got["Kettlebridge"]
    assert "[[Hidden Cellar" not in kettle.body and "[[Odile Marsh]]" in kettle.body
    assert GM_SECRET in kettle.body
    assert kettle.linked_session_id is None
    # The source is untouched.
    assert (await _by_title(db, world.campaign.id))["Hidden Cellar"].deleted_at is None
    assert (await db.get(Campaign, world.campaign.id)).name == "The Amberwake Accord"

    # One audit row on each side (T11), the unticked count in them (T12).
    out = (
        await db.scalars(
            select(AuditLog).where(AuditLog.event == "campaign.setup.copied_out")
        )
    ).all()
    into = (
        await db.scalars(
            select(AuditLog).where(AuditLog.event == "campaign.setup.copied_from")
        )
    ).all()
    assert [r.campaign_id for r in out] == [world.campaign.id]
    assert [r.campaign_id for r in into] == [new_id]
    assert out[0].actor_id == into[0].actor_id == world.id("dana")
    assert into[0].context["pages_copied"] == 2
    assert into[0].context["pages_not_copied"] == 8  # of ten offered
    assert into[0].context["invited"] == 0


async def test_an_archived_source_can_be_cloned(api, world, db, clone_runs_at_once):
    await _seed(api, world, db)
    world.campaign.is_archived = True
    world.campaign.archived_at = datetime.now(timezone.utc)
    await db.flush()
    res = await _clone(api, world)
    assert res.status_code == 202 and res.json()["status"] == "done", res.text


async def test_a_co_gm_who_is_not_the_owner_can_clone_and_owns_the_clone(
    api, world, db, clone_runs_at_once
):
    await _seed(api, world, db)
    res = await _clone(api, world, who="joss")
    new_id = uuid.UUID(res.json()["result"]["id"])
    assert (await db.get(Campaign, new_id)).owner_id == world.id("joss")


async def test_the_clone_needs_a_name(api, world):
    res = await _clone(api, world, name="  ")
    assert res.status_code == 422


async def test_lines_and_veils_follow_the_people(api, world, db, clone_runs_at_once):
    await _seed(api, world, db)
    alone = await _clone(api, world, include_safety=True, name="Alone")
    new_alone = uuid.UUID(alone.json()["result"]["id"])
    together = await _clone(
        api, world, include_safety=True, invite_same_people=True, name="Together"
    )
    new_together = uuid.UUID(together.json()["result"]["id"])
    count = lambda cid: select(SafetyEntry).where(SafetyEntry.campaign_id == cid)  # noqa: E731
    assert (await db.scalars(count(new_alone))).all() == []
    assert [e.text for e in (await db.scalars(count(new_together))).all()] == [
        "Harm to children"
    ]


# ── The people (Q190 a) ──────────────────────────────────────────────────────


async def test_invite_the_same_people_makes_invitations_and_adds_nobody(
    api, world, db, clone_runs_at_once
):
    await _seed(api, world, db)
    res = await _clone(api, world, invite_same_people=True)
    new_id = uuid.UUID(res.json()["result"]["id"])
    # Nobody is in the new campaign but the person who made it.
    members = (
        await db.scalars(
            select(CampaignMember).where(CampaignMember.campaign_id == new_id)
        )
    ).all()
    assert [m.user_id for m in members] == [world.id("dana")]
    # One ordinary invitation for each other member, labelled with their name.
    invites = (
        await db.scalars(
            select(CampaignInvite).where(CampaignInvite.campaign_id == new_id)
        )
    ).all()
    by_label = {i.label: i for i in invites}
    assert set(by_label) == {"Joss", "Priya", "Marcus", "Tomás", "Ines", "Ade"}
    assert by_label["Joss"].invited_role == "gm"
    assert {i.invited_role for name, i in by_label.items() if name != "Joss"} == {
        "player"
    }
    assert all(i.max_uses == 1 and i.expires_at is not None for i in invites)
    assert all(invite_service.invite_is_live(i) for i in invites)
    # The invites page lists them (the GM shares the links).
    listed = await api("dana", "GET", f"/api/campaigns/{new_id}/invites")
    assert {i["label"]: i["invited_role"] for i in listed.json()}["Joss"] == "gm"
    # The source's own invite was not copied.
    assert HISTORY["invite"] not in {i.code for i in invites}
    audit = (
        await db.scalars(
            select(AuditLog).where(AuditLog.event == "campaign.setup.copied_from")
        )
    ).one()
    assert audit.context["invited"] == 6


async def test_accepting_makes_a_gm_a_gm_and_a_player_a_player(
    api, world, db, clone_runs_at_once
):
    await _seed(api, world, db)
    res = await _clone(api, world, invite_same_people=True)
    new_id = uuid.UUID(res.json()["result"]["id"])
    invites = {
        i.label: i
        for i in (
            await db.scalars(
                select(CampaignInvite).where(CampaignInvite.campaign_id == new_id)
            )
        ).all()
    }
    for who, label in (("joss", "Joss"), ("priya", "Priya")):
        user: User = world.users[who]
        outcome = await invite_service.redeem_invite(db, invites[label].code, user)
        assert outcome.outcome == "joined"
    roles = {
        m.user_id: m.role
        for m in (
            await db.scalars(
                select(CampaignMember).where(CampaignMember.campaign_id == new_id)
            )
        ).all()
    }
    assert roles[world.id("joss")] == MemberRole.gm
    assert roles[world.id("priya")] == MemberRole.player
    # An invite is used once.
    with pytest.raises(invite_service.InviteRefused):
        await invite_service.redeem_invite(
            db, invites["Priya"].code, world.users["marcus"]
        )


async def test_an_invitation_that_needs_approval_still_keeps_the_gms_role(
    api, world, db, clone_runs_at_once
):
    await _seed(api, world, db)
    new_id = uuid.UUID(
        (await _clone(api, world, invite_same_people=True)).json()["result"]["id"]
    )
    new_campaign = await db.get(Campaign, new_id)
    new_campaign.join_requires_approval = True
    await db.flush()
    invite = (
        await db.scalars(
            select(CampaignInvite).where(
                CampaignInvite.campaign_id == new_id, CampaignInvite.label == "Joss"
            )
        )
    ).one()
    outcome = await invite_service.redeem_invite(db, invite.code, world.users["joss"])
    assert outcome.outcome == "requested"
    from app.models.campaign_invite import CampaignJoinRequest

    request = (
        await db.scalars(
            select(CampaignJoinRequest).where(CampaignJoinRequest.campaign_id == new_id)
        )
    ).one()
    await invite_service.approve_join_request(db, request, actor_id=world.id("dana"))
    member = await db.get(CampaignMember, (new_id, world.id("joss")))
    assert member.role == MemberRole.gm


async def test_the_invites_page_still_only_makes_players(api, world, db):
    res = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/invites",
        json={"expires_in_days": 7, "max_uses": 1, "label": "x"},
    )
    assert res.status_code == 201
    assert res.json()["invited_role"] == "player"


# ── Content packs (T5) ───────────────────────────────────────────────────────


async def test_packs_need_the_current_affirmation(api, world, db, clone_runs_at_once):
    await _seed(api, world, db)
    for body in (
        {"include_packs": True},
        {
            "include_packs": True,
            "affirmed": False,
            "affirmation_version": AFFIRMATION_VERSION,
        },
        {"include_packs": True, "affirmed": True, "affirmation_version": "1999-01"},
    ):
        res = await _clone(api, world, **body)
        assert res.status_code == 422, res.text
        assert res.json()["detail"]
        assert res.json()["affirmation"]["version"] == AFFIRMATION_VERSION
    # Nothing was made by the refusals.
    assert (
        await db.scalars(
            select(Campaign).where(Campaign.name == "The Amberwake Accord, season two")
        )
    ).all() == []
    # Without packs, no affirmation is asked.
    assert (await _clone(api, world)).status_code == 202


async def test_an_affirmed_clone_copies_the_campaigns_own_packs_and_not_instance_ones(
    api, world, db, clone_runs_at_once
):
    await _seed(api, world, db)
    own = await make_pack(
        db,
        key="amberwake-bestiary",
        scope="campaign",
        campaign_id=world.campaign.id,
        licence=dict(ORC_LIKE_LICENCE),
    )
    await make_entry(
        db, own, slug="fen-drake", name="Fen Drake", summary="A drake.", body_md="x"
    )
    instance = await make_pack(db, key="shared-rules", licence=dict(ORC_LIKE_LICENCE))
    res = await _clone(
        api,
        world,
        include_packs=True,
        affirmed=True,
        affirmation_version=AFFIRMATION_VERSION,
    )
    assert res.status_code == 202 and res.json()["status"] == "done", res.text
    new_id = uuid.UUID(res.json()["result"]["id"])
    from app.models.content_pack import ContentPack

    copied = (
        await db.scalars(select(ContentPack).where(ContentPack.campaign_id == new_id))
    ).all()
    assert [p.key for p in copied] == ["amberwake-bestiary"]
    assert copied[0].scope == "campaign"
    # The instance pack is the instance's: not copied, not touched.
    assert (await db.get(ContentPack, instance.id)).campaign_id is None
    audit = (
        await db.scalars(
            select(AuditLog).where(AuditLog.event == "campaign.setup.copied_from")
        )
    ).one()
    assert audit.context["packs"]["copied"] == 1


async def test_a_clone_without_the_packs_tick_copies_none(
    api, world, db, clone_runs_at_once
):
    await _seed(api, world, db)
    await make_pack(
        db,
        key="mine",
        scope="campaign",
        campaign_id=world.campaign.id,
        licence=dict(ORC_LIKE_LICENCE),
    )
    res = await _clone(api, world)
    new_id = uuid.UUID(res.json()["result"]["id"])
    from app.models.content_pack import ContentPack

    assert (
        await db.scalars(select(ContentPack).where(ContentPack.campaign_id == new_id))
    ).all() == []
    overview = (
        await api("dana", "GET", f"/api/campaigns/{world.campaign.id}/setup")
    ).json()
    assert [p["name"] for p in overview["packs"]] == ["Mine"]


# ── The job's limits are the import's ────────────────────────────────────────


async def test_a_person_with_an_import_under_way_cannot_start_a_second_job(
    api, world, db, monkeypatch
):
    async def leave_waiting(job_id, clone) -> None:
        return None

    monkeypatch.setattr(import_jobs, "queue_clone", leave_waiting)
    first = await _clone(api, world)
    assert first.status_code == 202 and first.json()["status"] == "waiting"
    second = await _clone(api, world, name="Again")
    assert second.status_code == 429
    # The job follows like an import's.
    followed = await api(
        "dana", "GET", f"/api/campaigns/import/jobs/{first.json()['id']}"
    )
    assert followed.status_code == 200 and followed.json()["status"] == "waiting"


async def test_an_unreachable_broker_fails_the_job_in_words(
    api, world, db, monkeypatch
):
    async def broker_down(job_id, clone) -> None:
        raise RuntimeError("no broker")

    monkeypatch.setattr(import_jobs, "queue_clone", broker_down)
    res = await _clone(api, world)
    assert res.status_code == 503
    assert res.json() == {"detail": import_jobs.NOT_QUEUED[1]}
    # The place was given back.
    monkeypatch.setattr(import_jobs, "queue_clone", lambda *a: _none())
    assert (await _clone(api, world)).status_code == 202


async def _none():
    return None


# ── The one-shot (Q191 a) ────────────────────────────────────────────────────


async def _make_one_shot(api, who="kit", **more):
    res = await api(
        who,
        "POST",
        "/api/campaigns",
        json={"name": "The Salt Chapel", "one_shot": True, **more},
    )
    assert res.status_code == 201, res.text
    return res.json()


async def test_one_shot_true_makes_a_stripped_back_campaign(api, world, db):
    body = await _make_one_shot(api)
    assert body["is_one_shot"] is True
    assert body["reminder_offsets_minutes"] == [1440]
    assert body["rsvp_nudge_minutes"] is None  # the nudge is off
    assert body["journal_entry_enabled"] is False
    campaign_id = uuid.UUID(body["id"])
    sessions = (
        await db.scalars(select(Session).where(Session.campaign_id == campaign_id))
    ).all()
    assert [s.title for s in sessions] == ["The Salt Chapel"]  # named from the campaign
    assert sessions[0].status == SessionStatus.proposed  # pencilled in
    assert sessions[0].series_id is None
    from app.models.session_series import SessionSeries

    assert (
        await db.scalars(
            select(SessionSeries).where(SessionSeries.campaign_id == campaign_id)
        )
    ).all() == []


async def test_one_shot_false_is_an_ordinary_campaign(api, world, db):
    res = await api(
        "kit", "POST", "/api/campaigns", json={"name": "Weekly", "one_shot": False}
    )
    body = res.json()
    assert body["is_one_shot"] is False and body["rsvp_nudge_minutes"] == 2880


async def test_the_one_shot_object_form_still_works_and_a_setting_still_wins(
    api, world
):
    body = await _make_one_shot(api)  # sanity
    res = await api(
        "kit",
        "POST",
        "/api/campaigns",
        json={
            "name": "Dated",
            "one_shot": {"when_text": "Saturday"},
            "reminder_offsets_minutes": [60],
        },
    )
    assert res.status_code == 201
    assert res.json()["reminder_offsets_minutes"] == [60]
    assert res.json()["rsvp_nudge_minutes"] is None
    assert body


async def _needs_you(api, who):
    res = await api(who, "GET", "/api/me/attention")
    assert res.status_code == 200, res.text
    return [i for i in res.json()["items"] if i["kind"] == "archive_one_shot"]


async def test_after_it_is_played_the_gm_gets_one_suggestion_to_archive_it(
    api, world, db
):
    body = await _make_one_shot(api)
    campaign_id = uuid.UUID(body["id"])
    # Not played yet: nothing to suggest.
    assert await _needs_you(api, "kit") == []
    session = (
        await db.scalars(select(Session).where(Session.campaign_id == campaign_id))
    ).one()
    session.status = SessionStatus.completed
    await db.flush()
    items = await _needs_you(api, "kit")
    assert len(items) == 1
    assert items[0]["campaign_id"] == str(campaign_id)
    assert items[0]["href"] == f"/campaigns/{campaign_id}/settings/archive"
    # Asked again, the same one: it is one suggestion, not one per visit.
    assert len(await _needs_you(api, "kit")) == 1
    # Answered: never again, even with another session played.
    res = await api(
        "kit", "POST", f"/api/campaigns/{campaign_id}/archive-suggestion/dismiss"
    )
    assert res.status_code == 204
    assert await _needs_you(api, "kit") == []
    assert (
        await db.get(Campaign, campaign_id)
    ).one_shot_archive_dismissed_at is not None
    again = await api(
        "kit", "POST", f"/api/campaigns/{campaign_id}/archive-suggestion/dismiss"
    )
    assert again.status_code == 204
    db.add(
        Session(
            campaign_id=campaign_id,
            title="Another",
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.completed,
            created_by=world.id("kit"),
        )
    )
    await db.flush()
    assert await _needs_you(api, "kit") == []


async def test_archiving_ends_the_suggestion_and_a_player_never_sees_it(api, world, db):
    body = await _make_one_shot(api)
    campaign_id = uuid.UUID(body["id"])
    session = (
        await db.scalars(select(Session).where(Session.campaign_id == campaign_id))
    ).one()
    session.status = SessionStatus.completed
    db.add(
        CampaignMember(
            campaign_id=campaign_id, user_id=world.id("priya"), role=MemberRole.player
        )
    )
    await db.flush()
    assert len(await _needs_you(api, "kit")) == 1
    assert await _needs_you(api, "priya") == []
    campaign = await db.get(Campaign, campaign_id)
    campaign.is_archived = True
    await db.flush()
    assert await _needs_you(api, "kit") == []


async def test_an_ordinary_campaign_with_a_played_session_is_never_asked(api, world):
    assert await _needs_you(api, "dana") == []


# ── The job knows it is a clone (#125) ───────────────────────────────────────


async def test_a_clone_job_is_marked_as_one_and_keeps_its_choices(
    api, world, db, monkeypatch
):
    """The job answers ``kind: "clone"``, here and from ``jobs/latest``, so the
    "Import a campaign" page does not take it for an import; and it keeps the
    choices the hourly sweep needs to queue it again."""

    async def left_waiting(job_id, clone) -> None:
        return None

    monkeypatch.setattr(import_jobs, "queue_clone", left_waiting)
    res = await _clone(api, world, name="Season two")
    assert res.status_code == 202
    assert res.json()["kind"] == "clone"
    job = await import_jobs.get_job(db, uuid.UUID(res.json()["id"]))
    assert job.kind == "clone"
    assert job.clone_args["name"] == "Season two"
    assert job.clone_args["source_id"] == str(world.campaign.id)
    latest = (await api("dana", "GET", "/api/campaigns/import/jobs/latest")).json()
    assert (latest["id"], latest["kind"]) == (res.json()["id"], "clone")


# ── The invitations are sent (Q190) ──────────────────────────────────────────


async def _invitations(db, new_id):
    from app.models.notification import Notification

    invites = {
        i.id: i
        for i in (
            await db.scalars(
                select(CampaignInvite).where(CampaignInvite.campaign_id == new_id)
            )
        ).all()
    }
    rows = (
        await db.scalars(
            select(Notification).where(Notification.kind == "campaign_invitation")
        )
    ).all()
    return invites, rows


async def test_each_member_is_sent_their_invitation_once_and_the_caller_is_not(
    api, world, db, clone_runs_at_once
):
    from app.services import notification_service

    await _seed(api, world, db)
    res = await _clone(api, world, invite_same_people=True, name="Season two")
    new_id = uuid.UUID(res.json()["result"]["id"])
    invites, rows = await _invitations(db, new_id)

    assert len(rows) == 6 == len(invites)
    assert world.id("dana") not in {r.user_id for r in rows}
    # One each, about that person's own invite, in nobody's campaign yet.
    assert len({r.user_id for r in rows}) == 6
    for row in rows:
        assert row.subject_type == "campaign_invite"
        assert row.campaign_id is None and row.in_bell
        invite = invites[row.subject_id]
        person = next(u for u in world.users.values() if u.id == row.user_id)
        assert invite.label == person.effective_display_name
    # Nobody was added.
    members = (
        await db.scalars(
            select(CampaignMember).where(CampaignMember.campaign_id == new_id)
        )
    ).all()
    assert [m.user_id for m in members] == [world.id("dana")]

    # The sentence, with the link to that invite's join page.
    joss = next(r for r in rows if r.user_id == world.id("joss"))
    seen = await notification_service.render(db, joss, world.users["joss"])
    gm = world.users["dana"].effective_display_name
    assert not seen.unavailable
    assert seen.what == f"{gm} invited you to Season two."
    assert seen.href == f"/join/{invites[joss.subject_id].code}"


async def test_without_the_tick_nobody_is_sent_anything(
    api, world, db, clone_runs_at_once
):
    await _seed(api, world, db)
    res = await _clone(api, world)
    _invites, rows = await _invitations(db, uuid.UUID(res.json()["result"]["id"]))
    assert rows == []


async def test_an_invitation_that_is_used_expired_or_withdrawn_says_so(
    api, world, db, clone_runs_at_once
):
    from datetime import timedelta

    from app.services import notification_service

    await _seed(api, world, db)
    res = await _clone(api, world, invite_same_people=True, name="Season two")
    invites, rows = await _invitations(db, uuid.UUID(res.json()["result"]["id"]))
    by_user = {r.user_id: r for r in rows}

    async def seen(who):
        row = by_user[world.id(who)]
        return await notification_service.render(db, row, world.users[who])

    # Redeemed by somebody else: a single-use invite works as it always has
    # (whoever holds the link), and the sentence stops offering it.
    priya_invite = invites[by_user[world.id("priya")].subject_id]
    await invite_service.redeem_invite(db, priya_invite.code, world.users["marcus"])
    used = await seen("priya")
    assert used.what.endswith("Someone has already used the invitation.")
    assert used.href is None and not used.unavailable

    marcus_invite = invites[by_user[world.id("marcus")].subject_id]
    marcus_invite.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
    tomas_invite = invites[by_user[world.id("tomas")].subject_id]
    tomas_invite.revoked_at = datetime.now(timezone.utc)
    await db.flush()
    expired = await seen("marcus")
    assert expired.what.endswith("The invitation has expired.")
    assert expired.href is None
    withdrawn = await seen("tomas")
    assert withdrawn.what.endswith("The invitation was withdrawn.")
    assert withdrawn.href is None
    # Still the offer for everyone else.
    assert (await seen("ines")).href.startswith("/join/")


async def test_the_invitation_email_follows_each_persons_settings(
    api, world, db, clone_runs_at_once
):
    from unittest.mock import patch

    from app.services import notification_settings_service
    from app.tasks.notifications import _deliver
    from tests.test_notifications import _smtp

    await _seed(api, world, db)
    await _smtp(db)
    users = world.users
    await notification_settings_service.set_channel(
        db, users["joss"], "gm_tasks", "email", True
    )
    await notification_settings_service.set_channel(
        db, users["ines"], "gm_tasks", "email", False
    )
    res = await _clone(api, world, invite_same_people=True, name="Season two")
    invites, rows = await _invitations(db, uuid.UUID(res.json()["result"]["id"]))
    by_user = {r.user_id: r for r in rows}

    async def deliver(who):
        sent: list[dict] = []
        with patch(
            "app.notifications.email.email_backend.send_notification",
            side_effect=lambda **kw: sent.append(kw),
        ):
            await _deliver(str(by_user[world.id(who)].id))
        return sent

    (mail,) = await deliver("joss")
    assert mail["to_address"] == users["joss"].email
    code = invites[by_user[world.id("joss")].subject_id].code
    assert mail["url"].endswith(f"/join/{code}")
    # A short line and the link: the sentence, and nothing of the campaign.
    assert mail["line"].endswith("invited you to Season two.")
    assert "Kettlebridge" not in mail["line"] + mail["subject"]
    assert await deliver("ines") == []


async def test_rows_an_import_cannot_read_are_logged(db, campaign, gm_user, caplog):
    await discussion_archive.import_threads(
        db, campaign.id, [{"kind": "nope"}], session_by_key={}, lore_by_key={}
    )
    await prep_shelf_archive.import_sections(
        db,
        campaign.id,
        {"story_arcs": {"arcs": [{}]}},
        importing_user_id=gm_user.id,
        session_by_key={},
        lore_by_key={},
    )

    assert "left out 1 discussion rows" in caplog.text
    assert "'story_arcs': 1" in caplog.text
