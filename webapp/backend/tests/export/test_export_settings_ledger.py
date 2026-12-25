"""An export carries every setting, the ledger's dates and who holds what
(#1653), and an import puts them back."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app import retention
from app.models.campaign import Campaign
from app.models.loot import GoldLedgerEntry, LootEntry
from app.models.lore_entry import LoreEntry, LoreType
from app.models.milestone import Milestone
from app.models.party import Party
from app.models.session import Session
from app.services import campaign_service, settings_service
from tests.export.test_export_bin import _export, _import, _zip
from tests.retention_defaults import set_transcript_retention

pytestmark = pytest.mark.filterwarnings("ignore:Duplicate name")

LONG_AGO = datetime(2024, 3, 2, 19, 0, tzinfo=timezone.utc)

#: Settings an export carries that a copy of the campaign does not take.
EXPORT_ONLY = ("is_one_shot", "join_requires_approval", "media_add_mode")


async def _page(db, world, title: str, kind: LoreType = LoreType.npc) -> LoreEntry:
    page = LoreEntry(
        campaign_id=world.campaign.id, title=title, entry_type=kind, body="x"
    )
    db.add(page)
    await db.flush()
    return page


async def test_every_setting_comes_back(api, world, db):
    c = world.campaign
    names = (*campaign_service.SETTINGS_COPIED_FROM_TEMPLATE, *EXPORT_ONLY)
    for name in names:
        if isinstance(getattr(c, name), bool):
            setattr(c, name, not getattr(c, name))
    c.audio_retention_mode = "retain_indefinitely"
    c.transcript_retention_mode = "retain_indefinitely"
    c.quorum_min_players = 3
    c.transcription_language = "de"
    c.recording_start_window_minutes = 5
    c.timezone = "Europe/London"
    c.reminder_offsets_minutes = [90]
    c.sheet_options = {"milestones": True}
    c.media_add_mode = "gm_only"
    await db.flush()
    want = {name: getattr(c, name) for name in names}

    content, _z, _data = await _export(api, world)
    new = await db.get(Campaign, await _import(api, content))

    assert {name: getattr(new, name) for name in names} == want


async def test_settings_that_are_not_settings_are_left_at_their_defaults(
    api, world, db
):
    new_id = await _import(
        api,
        _zip(
            {
                "schema_version": "21",
                "campaign": {
                    "name": "X",
                    "is_one_shot": "yes",
                    "join_requires_approval": 7,
                    "media_add_mode": "everyone at all",
                    "setup_settings": {
                        "quorum_min_players": "many",
                        "transcription_language": "xx",
                        "sheet_options": ["no"],
                        "recording_start_window_minutes": -4,
                        "owner_id": str(world.id("priya")),
                    },
                },
            }
        ),
    )
    new = await db.get(Campaign, new_id)
    plain = await db.get(
        Campaign,
        await _import(api, _zip({"schema_version": "21", "campaign": {"name": "Y"}})),
    )
    for name in (
        *EXPORT_ONLY,
        "quorum_min_players",
        "transcription_language",
        "sheet_options",
        "recording_start_window_minutes",
        "owner_id",
    ):
        assert getattr(new, name) == getattr(plain, name), name


async def test_a_setting_said_twice_is_read_from_its_older_place(api, world, db):
    new_id = await _import(
        api,
        _zip(
            {
                "schema_version": "21",
                "campaign": {
                    "name": "X",
                    "timezone": "Europe/London",
                    "setup_settings": {"timezone": None, "quorum_min_players": 4},
                },
            }
        ),
    )
    new = await db.get(Campaign, new_id)
    assert (new.timezone, new.quorum_min_players) == ("Europe/London", 4)


async def test_a_setup_file_leaves_out_what_a_copy_does_not_take(api, world):
    from tests.test_campaign_setup_copy import _opened, _setup_file

    _archive, data = _opened((await _setup_file(api, world, pages=[])).content)
    assert not set(EXPORT_ONLY) & set(data["campaign"])


async def test_the_ledger_keeps_its_dates_its_parties_and_its_holders(api, world, db):
    cid = world.campaign.id
    fence = await _page(db, world, "Varn the Fence")
    lantern = await _page(db, world, "The Reef Lantern", LoreType.artifact)
    party = Party(campaign_id=cid, name="The Lowmoor Irregulars")
    db.add(party)
    await db.flush()
    db.add_all(
        [
            LootEntry(
                campaign_id=cid,
                name="Reef lantern",
                qty=1,
                holder_kind="npc",
                holder_entry_id=fence.id,
                lore_entry_id=lantern.id,
                party_id=party.id,
                created_at=LONG_AGO,
            ),
            LootEntry(
                campaign_id=cid,
                name="Bone flute",
                qty=1,
                holder_kind="character",
                holder_character_id=world.characters["Wren Halloway"].id,
                holder_user_id=world.id("marcus"),
                notes="Hums at dusk.",
                created_at=LONG_AGO,
            ),
            GoldLedgerEntry(
                campaign_id=cid,
                amount=Decimal("5"),
                currency="gp",
                party_id=party.id,
                created_at=LONG_AGO,
            ),
            Milestone(campaign_id=cid, title="Level 5", created_at=LONG_AGO),
        ]
    )
    await db.flush()

    content, _z, _data = await _export(api, world)
    new_id = await _import(api, content)

    async def rows(model):
        found = await db.scalars(select(model).where(model.campaign_id == new_id))
        return found.all()

    async def title(page_id: uuid.UUID) -> tuple:
        page = await db.get(LoreEntry, page_id)
        return page.title, page.campaign_id

    loot = {r.name: r for r in await rows(LootEntry)}
    held = loot["Reef lantern"]
    assert held.holder_kind == "npc"
    assert await title(held.holder_entry_id) == ("Varn the Fence", new_id)
    assert await title(held.lore_entry_id) == ("The Reef Lantern", new_id)
    assert (await db.get(Party, held.party_id)).campaign_id == new_id

    # An import makes no characters: the pool has it, and its notes say whose
    # it was.
    flute = loot["Bone flute"]
    assert flute.holder_kind == "pool"
    assert flute.holder_character_id is None and flute.holder_user_id is None
    assert flute.notes == "Hums at dusk.\n\nHeld by Wren Halloway before the import."

    (gold,) = await rows(GoldLedgerEntry)
    assert (await db.get(Party, gold.party_id)).name == "The Lowmoor Irregulars"
    (milestone,) = await rows(Milestone)
    assert {r.created_at for r in (held, flute, gold, milestone)} == {LONG_AGO}


async def test_a_transcript_kept_forever_is_still_kept_after_an_import(api, world, db):
    """The campaign's own retention rule was left behind, so the instance's
    applied, and an old transcript was due for deletion the next night."""
    await set_transcript_retention(db, "retain_months", 12, "retain_indefinitely", 12)
    now = datetime.now(timezone.utc)
    world.campaign.transcript_retention_mode = "retain_indefinitely"
    world.played.transcript = "[00:00] Priya: we do not sell it"
    world.played.audio_processed_at = now - timedelta(days=800)
    world.played.transcript_updated_at = now - timedelta(days=800)
    await db.flush()

    content, _z, _data = await _export(api, world)
    new = await db.get(Campaign, await _import(api, content))
    session = await db.scalar(
        select(Session).where(
            Session.campaign_id == new.id, Session.transcript.is_not(None)
        )
    )
    policy = await settings_service.get_effective_retention(db, new)
    assert policy == await settings_service.get_effective_retention(db, world.campaign)
    assert not retention.transcript_window_elapsed(session, policy, now)
