"""Deleting an account leaves no pronouns behind (#999, from #653).

A player's pronouns are one column on their user row, and the row goes when
the account does. #653 found nothing copying them elsewhere, and nothing
asserted it. This does, the only way that stays true as tables are added: it
looks in **every** column of **every** table for the words, before and after.

It matters more now that the writing models are given pronouns (#999). That
block is read from the roster each time a prompt is built and is stored
nowhere — not on the summarisation run, which keeps the speaker legend — so a
deleted account is out of every later prompt with nothing to clean up. The
test builds a run and a prompt first, so that is what it is checking.

A character's pronouns are the fiction's, not the player's. The character rows
go with the membership; the character's own wiki page is the table's and
keeps what it says, like the rest of the page.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import select

from app.database import Base
from app.models.campaign import CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.lore_entry import LoreEntry
from app.models.user import TOMBSTONE_USER_ID, User
from app.services import (
    account_deletion_service,
    campaign_character_service,
    pronoun_context,
    session_beat_service,
    summary_writer,
)
from app.services.speaker_service import SpeakerIdentity
from app.tasks.recording_tasks import _persist_summarisation_run
from tests.test_account_deletion import _seed_member_contributions

#: Nobody's real pronouns, so a hit is this test's own row.
MINE = "xe/xyr-999"
THEIR_CHARACTERS = "ey/em-999"


async def _tables_holding(db, words: str) -> list[str]:
    """Every table with a row that has *words* anywhere in it."""
    held = []
    for table in Base.metadata.sorted_tables:
        count = await db.scalar(
            sa.text(
                f'SELECT count(*) FROM "{table.name}" AS t '
                "WHERE to_jsonb(t)::text LIKE :needle"
            ),
            {"needle": f"%{words}%"},
        )
        if count:
            held.append(table.name)
    return held


async def test_deleting_an_account_leaves_no_pronouns_behind(
    db, campaign, gm_user, player_user
):
    player_user.pronouns = MINE
    player_user.display_name = "Marcus"
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.flush()
    character = await campaign_character_service.create_character(
        db,
        campaign.id,
        player_user.id,
        name="Wren Halloway",
        pronouns=THEIR_CHARACTERS,
    )
    seeded = await _seed_member_contributions(db, campaign, gm_user, player_user)
    # A summarised session with this player as a speaker: the run keeps the
    # legend, and must keep nothing of their pronouns.
    session = seeded["authored"]
    session.transcript = "[00:00:10] Wren Halloway: I open the door."
    session.summary = "Wren Halloway opened the door."
    await _persist_summarisation_run(
        db,
        session,
        record=summary_writer.SummarisationRecord(
            validations=[], extraction_passes=1, used_beats=True
        ),
        identities=[
            SpeakerIdentity(
                owner_id="222",
                label="Wren Halloway",
                role="player",
                display_name="Marcus",
                character_name="Wren Halloway",
                characters=("Wren Halloway",),
            )
        ],
        model="m",
    )
    await db.flush()
    run = await session_beat_service.latest_run(db, session.id)
    assert run is not None and run.speaker_legend

    # A prompt built now is told both, each under its own heading.
    block = await pronoun_context.notes(db, campaign.id, world_text=session.transcript)
    assert f"- Marcus: {MINE}" in block
    assert f"- Wren Halloway: {THEIR_CHARACTERS} (played by Marcus)" in block

    # The player's own are in one place; the search finds them there, which
    # is what makes the empty answer below mean something.
    assert await _tables_holding(db, MINE) == ["users"]
    # The character's are on the character and on the page made for it.
    assert sorted(await _tables_holding(db, THEIR_CHARACTERS)) == [
        "campaign_characters",
        "lore_entries",
    ]
    user_id, character_id = player_user.id, character.id

    await account_deletion_service.delete_user_account(
        db, player_user, actor_id=player_user.id
    )
    await db.flush()

    # The row is gone, and the words are in no column of any table: not the
    # audit entry, not the run's legend, not a notification, not a version.
    assert await db.scalar(select(User.id).where(User.id == user_id)) is None
    assert await _tables_holding(db, MINE) == []
    # The tombstone their history now points at says nothing of them.
    assert (
        await db.scalar(select(User.pronouns).where(User.id == TOMBSTONE_USER_ID))
    ) is None
    # Their characters went with the membership, pronouns and all.
    assert (
        await db.scalar(
            select(CampaignCharacter.id).where(CampaignCharacter.id == character_id)
        )
    ) is None
    assert (
        await db.scalar(
            select(sa.func.count())
            .select_from(CampaignCharacter)
            .where(CampaignCharacter.user_id == user_id)
        )
    ) == 0
    # What is left of the character's is the wiki page, which is the table's.
    assert await _tables_holding(db, THEIR_CHARACTERS) == ["lore_entries"]
    page = await db.scalar(
        select(LoreEntry).where(
            LoreEntry.campaign_id == campaign.id, LoreEntry.title == "Wren Halloway"
        )
    )
    assert page is not None and page.pronouns == THEIR_CHARACTERS

    # And the next prompt names neither the player nor a character of theirs.
    after = await pronoun_context.notes(
        db, campaign.id, world_text="[00:00:10] GM: The door stays shut."
    )
    assert "Marcus" not in after
    assert MINE not in after
    assert "played by" not in after
