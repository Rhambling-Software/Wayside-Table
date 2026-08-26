"""Tests for deterministic speaker resolution (#329, #342, #344).

Attribution used to be decided twice — half in code, half in the prompt — and
the prompt half asked the model to rename players to characters and to guess
which GM lines were NPCs speaking. Everything here happens before the model sees
anything, so these tests are the guarantee the summariser now relies on.
"""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.platform_link import PlatformLink, PlatformType
from app.models.user import User
from app.services.speaker_service import (
    GM_LABEL,
    format_legend,
    resolve_speakers,
)


async def _member(
    db: AsyncSession,
    campaign: Campaign,
    *,
    discord_id: str,
    display_name: str,
    role: MemberRole = MemberRole.player,
    character_name: str | None = None,
) -> User:
    """Create a linked campaign member with a Discord account."""
    user = User(
        oidc_sub=f"sub-{discord_id}",
        oidc_issuer="https://oidc.example.test",
        email=f"{discord_id}@example.test",
        display_name=display_name,
    )
    db.add(user)
    await db.flush()
    db.add(
        PlatformLink(
            user_id=user.id,
            platform=PlatformType.discord,
            platform_user_id=discord_id,
        )
    )
    db.add(
        CampaignMember(
            campaign_id=campaign.id,
            user_id=user.id,
            role=role,
            character_name=character_name,
        )
    )
    await db.flush()
    return user


def _by_owner(identities):
    return {ident.owner_id: ident for ident in identities}


# ── Core resolution ───────────────────────────────────────────────────────────


async def test_linked_player_with_a_character_is_labelled_by_character(
    db: AsyncSession, campaign: Campaign
):
    await _member(
        db, campaign, discord_id="1001", display_name="ash", character_name="Kira"
    )

    identities = _by_owner(await resolve_speakers(db, campaign.id, {"1001": "ash"}))

    assert identities["1001"].label == "Kira"
    assert identities["1001"].role == "player"
    assert identities["1001"].character_name == "Kira"


async def test_linked_player_without_a_character_keeps_their_display_name(
    db: AsyncSession, campaign: Campaign
):
    await _member(db, campaign, discord_id="1002", display_name="Bryn")

    identities = _by_owner(await resolve_speakers(db, campaign.id, {"1002": "Bryn"}))

    assert identities["1002"].label == "Bryn"
    assert identities["1002"].role == "player"
    assert identities["1002"].character_name is None


async def test_unlinked_speaker_is_kept_rather_than_dropped(
    db: AsyncSession, campaign: Campaign
):
    # A guest at the table still speaks. Dropping them would lose their lines
    # entirely, which is worse than attributing them imprecisely.
    identities = _by_owner(await resolve_speakers(db, campaign.id, {"9999": "Guest"}))

    assert identities["9999"].label == "Guest"
    assert identities["9999"].role == "unknown"


# ── The GM ────────────────────────────────────────────────────────────────────


async def test_gm_is_always_labelled_gm_even_with_a_character_name(
    db: AsyncSession, campaign: Campaign
):
    # This was a live trap: a GM row carrying a character name relabelled *all*
    # GM narration as that character, while the GM context block still named
    # their display name — leaving the prompt pointing at a name that no longer
    # appeared anywhere in the transcript.
    await _member(
        db,
        campaign,
        discord_id="2001",
        display_name="Ryan",
        role=MemberRole.gm,
        character_name="Vex",
    )

    identities = _by_owner(await resolve_speakers(db, campaign.id, {"2001": "Ryan"}))

    assert identities["2001"].label == GM_LABEL
    assert identities["2001"].role == "gm"
    assert identities["2001"].is_gm


# ── Uniqueness (#344) ─────────────────────────────────────────────────────────


async def test_two_members_sharing_a_display_name_get_distinct_labels(
    db: AsyncSession, campaign: Campaign
):
    # Two Discord accounts may legally share a display name. Both used to
    # collapse into one transcript speaker, and both mapped to whichever
    # character_map entry won a last-write-wins dict insert.
    await _member(db, campaign, discord_id="3001", display_name="Sam")
    await _member(db, campaign, discord_id="3002", display_name="Sam")

    identities = _by_owner(
        await resolve_speakers(db, campaign.id, {"3001": "Sam", "3002": "Sam"})
    )

    labels = {identities["3001"].label, identities["3002"].label}
    assert len(labels) == 2, f"labels collapsed into one speaker: {labels}"
    assert all("Sam" in label for label in labels)


async def test_two_players_sharing_a_character_name_get_distinct_labels(
    db: AsyncSession, campaign: Campaign
):
    await _member(
        db, campaign, discord_id="3101", display_name="ash", character_name="Kira"
    )
    await _member(
        db, campaign, discord_id="3102", display_name="bryn", character_name="Kira"
    )

    identities = _by_owner(
        await resolve_speakers(db, campaign.id, {"3101": "ash", "3102": "bryn"})
    )

    assert identities["3101"].label != identities["3102"].label


async def test_every_label_in_a_session_is_unique(db: AsyncSession, campaign: Campaign):
    # The invariant the session transcription path depends on: it maps the
    # server's returned labels back to tracks, which is only unambiguous when
    # labels are unique.
    await _member(
        db, campaign, discord_id="4001", display_name="Ryan", role=MemberRole.gm
    )
    await _member(
        db, campaign, discord_id="4002", display_name="Sam", character_name="Kira"
    )
    await _member(db, campaign, discord_id="4003", display_name="Sam")

    speakers = {"4001": "Ryan", "4002": "Sam", "4003": "Sam", "4004": "Sam"}
    identities = await resolve_speakers(db, campaign.id, speakers)

    labels = [ident.label for ident in identities]
    assert len(labels) == len(set(labels))
    assert len(identities) == len(speakers), "every track must get an identity"


async def test_empty_speakers_resolves_to_nothing(db: AsyncSession, campaign: Campaign):
    assert await resolve_speakers(db, campaign.id, {}) == []


# ── The legend ────────────────────────────────────────────────────────────────


async def test_legend_describes_speakers_without_asking_for_a_rename(
    db: AsyncSession, campaign: Campaign
):
    await _member(
        db, campaign, discord_id="5001", display_name="Ryan", role=MemberRole.gm
    )
    await _member(
        db, campaign, discord_id="5002", display_name="ash", character_name="Kira"
    )
    await _member(db, campaign, discord_id="5003", display_name="Bryn")

    legend = format_legend(
        await resolve_speakers(
            db, campaign.id, {"5001": "Ryan", "5002": "ash", "5003": "Bryn"}
        )
    )

    assert GM_LABEL in legend
    assert "Kira" in legend
    assert "character unknown" in legend

    # The instruction that asked the model to do the renaming itself is gone,
    # and so is the invitation to guess which GM lines are NPCs.
    assert "not player names" not in legend
    assert "use context to distinguish" not in legend

    # The rules that replaced it are present.
    assert "never attribute" in legend.lower()
    assert "not performed" in legend.lower()


async def test_legend_omits_gm_rules_when_no_gm_recorded(
    db: AsyncSession, campaign: Campaign
):
    await _member(db, campaign, discord_id="6001", display_name="Bryn")

    legend = format_legend(await resolve_speakers(db, campaign.id, {"6001": "Bryn"}))

    assert "Bryn" in legend
    assert "narration and NPC dialogue" not in legend


def test_legend_is_empty_without_speakers():
    assert format_legend([]) == ""


@pytest.mark.parametrize("bad", [None, uuid.uuid4()])
async def test_resolve_speakers_tolerates_a_campaign_with_no_members(
    db: AsyncSession, campaign: Campaign, bad
):
    # An unknown campaign id must not raise; every speaker simply resolves as
    # unlinked rather than the whole pipeline failing.
    campaign_id = campaign.id if bad is None else bad
    identities = await resolve_speakers(db, campaign_id, {"7001": "Nobody"})
    assert identities[0].label == "Nobody"
