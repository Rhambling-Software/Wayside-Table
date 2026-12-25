"""Tests for deterministic speaker resolution (#329, #342, #344).

Attribution used to be decided twice — half in code, half in the prompt — and
the prompt half asked the model to rename players to characters and to guess
which GM lines were NPCs speaking. Everything here happens before the model sees
anything, so these tests are the guarantee the summariser now relies on.
"""

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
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
    characters: list[str] | None = None,
) -> User:
    """Create a linked campaign member with a Discord account.

    *character_name* is the single-character case; *characters* the #330 case,
    where the first name given is the active one.
    """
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
            verified_at=datetime.now(timezone.utc),
        )
    )
    db.add(
        CampaignMember(
            campaign_id=campaign.id,
            user_id=user.id,
            role=role,
        )
    )
    await db.flush()

    names = (
        characters
        if characters is not None
        else ([character_name] if character_name else [])
    )
    for position, name in enumerate(names):
        db.add(
            CampaignCharacter(
                campaign_id=campaign.id,
                user_id=user.id,
                name=name,
                is_active=position == 0,
                position=position,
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


# ── Several characters through one account (#330) ─────────────────────────────


async def test_one_character_still_labels_by_that_character(
    db: AsyncSession, campaign: Campaign
):
    # The degenerate case has to stay exactly as it was: #330 must not change
    # what a normal table's transcript looks like.
    await _member(
        db, campaign, discord_id="6001", display_name="ash", characters=["Kira"]
    )

    identities = _by_owner(await resolve_speakers(db, campaign.id, {"6001": "ash"}))

    assert identities["6001"].label == "Kira"
    assert identities["6001"].characters == ("Kira",)
    assert not identities["6001"].plays_several


async def test_several_characters_label_by_the_player_not_one_character(
    db: AsyncSession, campaign: Campaign
):
    # Labelling every line "Kira" would file the familiar's lines under the
    # main character. The track only proves who the *player* is.
    await _member(
        db,
        campaign,
        discord_id="6002",
        display_name="ash",
        characters=["Kira", "Whiskers"],
    )

    identities = _by_owner(await resolve_speakers(db, campaign.id, {"6002": "ash"}))

    ident = identities["6002"]
    assert ident.label == "ash (Kira)"
    assert ident.characters == ("Kira", "Whiskers")
    assert ident.plays_several
    assert ident.character_name == "Kira"


async def test_legend_names_every_character_a_player_runs(
    db: AsyncSession, campaign: Campaign
):
    await _member(
        db,
        campaign,
        discord_id="6003",
        display_name="ash",
        characters=["Kira", "Whiskers"],
    )

    legend = format_legend(await resolve_speakers(db, campaign.id, {"6003": "ash"}))

    # Both names must reach the model, or a correctly-attributed sidekick
    # action has no way to be recognised downstream.
    assert "Kira" in legend
    assert "Whiskers" in legend


async def test_a_session_override_pins_the_character_that_was_active_then(
    db: AsyncSession, campaign: Campaign
):
    """The point of the override: reprocessing an old session must not relabel
    it with the character the player runs now."""
    from app.models.campaign_character import (
        CampaignCharacter,
        SessionCharacterOverride,
    )
    from app.models.session import Session
    from sqlalchemy import select as _select

    user = await _member(
        db,
        campaign,
        discord_id="6004",
        display_name="ash",
        characters=["Brenna", "Kira"],  # Brenna is who they play now
    )
    session = Session(
        campaign_id=campaign.id,
        title="Session 5",
        created_by=user.id,
        scheduling_mode="direct",
    )
    db.add(session)
    await db.flush()

    kira = await db.scalar(
        _select(CampaignCharacter).where(
            CampaignCharacter.user_id == user.id, CampaignCharacter.name == "Kira"
        )
    )
    db.add(
        SessionCharacterOverride(
            session_id=session.id, user_id=user.id, character_id=kira.id
        )
    )
    await db.flush()

    without = _by_owner(await resolve_speakers(db, campaign.id, {"6004": "ash"}))
    assert without["6004"].character_name == "Brenna"

    with_override = _by_owner(
        await resolve_speakers(db, campaign.id, {"6004": "ash"}, session_id=session.id)
    )
    assert with_override["6004"].character_name == "Kira"
    assert with_override["6004"].label == "ash (Kira)"


# ── The snowflake guard, from the consuming side (#344) ──────────────────────
#
# 2114f42 stopped the *bot* writing a bare Discord id as a speaker name, and its
# own message notes that `speakers.get(stem) or default` catches only a missing
# key. The backend consumer kept that `or`, so a snowflake present as the value
# stayed truthy and passed through — and every speakers.json written before that
# commit has exactly that shape. The audio directory is never deleted
# automatically and reprocess is a supported path, so those files are still on
# disk and still reachable.


def test_a_snowflake_as_the_name_is_replaced_not_passed_through():
    """The case a plain `or` misses: present, truthy, and wrong.

    A bare id in the transcript is read by the LLM as a person's name and merged
    into or guessed at as a real player — #344's original symptom.
    """
    from app.services.speaker_service import resolved_speaker_name

    assert resolved_speaker_name("184623847362", "184623847362") == (
        "Unknown speaker 7362"
    )


def test_a_missing_name_is_replaced():
    from app.services.speaker_service import resolved_speaker_name

    assert resolved_speaker_name(None, "184623847362") == "Unknown speaker 7362"
    assert resolved_speaker_name("", "184623847362") == "Unknown speaker 7362"
    assert resolved_speaker_name("   ", "184623847362") == "Unknown speaker 7362"


def test_a_real_name_survives():
    """The guard must not eat a legitimate display name — including a numeric
    one, which is a permitted Discord nickname and is not this speaker's id."""
    from app.services.speaker_service import resolved_speaker_name

    assert resolved_speaker_name("Kira", "184623847362") == "Kira"
    assert resolved_speaker_name("  Kira  ", "184623847362") == "Kira"
    assert resolved_speaker_name("2001", "184623847362") == "2001"


def test_it_matches_the_bot_side_label():
    """Both directions must produce the same string, or a track handled by one
    path reads differently to a GM than the same track handled by the other."""
    from app.services.speaker_service import resolved_speaker_name

    # bot/questboard_bot/services/recording_status.py:unknown_speaker_label
    assert resolved_speaker_name(None, "184623847362") == (
        f"Unknown speaker {'184623847362'[-4:]}"
    )


# ── Recovering a name the bot could not find (#344) ──────────────────────────
#
# The bot resolves speaker names from Discord and writes them to speakers.json.
# On a cache miss it writes a placeholder — and for a *linked* member with no
# character set, that placeholder became the transcript label, even though this
# database knows exactly who they are. A linked member with a character was
# already fine, because the character name wins; this is the gap between those
# two cases.


def test_is_unresolved_name_recognises_both_placeholder_forms():
    from app.services.speaker_service import is_unresolved_name

    assert is_unresolved_name(None, "184623847362")
    assert is_unresolved_name("", "184623847362")
    assert is_unresolved_name("184623847362", "184623847362")  # bare snowflake
    assert is_unresolved_name("Unknown speaker 7362", "184623847362")
    assert not is_unresolved_name("Kira", "184623847362")
    # A numeric nickname that is not this speaker's id is a real name.
    assert not is_unresolved_name("2001", "184623847362")


def test_the_bots_name_wins_when_it_has_one():
    """The bot prefers the guild nickname, which is what the table actually calls
    each other — the account name must not override it."""
    from app.services.speaker_service import _best_display_name

    assert (
        _best_display_name("111", {"111": "Kira"}, {"111": "some-account-name"})
        == "Kira"
    )


def test_a_linked_members_account_name_recovers_a_bot_cache_miss():
    from app.services.speaker_service import _best_display_name

    uid = "184623847362"
    # Both placeholder forms the bot or the backend can produce.
    assert _best_display_name(uid, {uid: "Unknown speaker 7362"}, {uid: "ash"}) == "ash"
    assert _best_display_name(uid, {uid: uid}, {uid: "ash"}) == "ash"
    assert _best_display_name(uid, {}, {uid: "ash"}) == "ash"


def test_an_unlinked_speaker_keeps_the_readable_placeholder():
    """Nothing to recover from — but it must still never be a bare snowflake,
    and it surfaces to the GM through attendance_unmatched_speakers."""
    from app.services.speaker_service import _best_display_name

    assert (
        _best_display_name("184623847362", {"184623847362": "184623847362"}, {})
        == "Unknown speaker 7362"
    )


async def test_a_cache_missed_linked_member_is_named_from_the_database(
    db: AsyncSession, campaign: Campaign
):
    """End to end, through the real lookup — not just the helper.

    The bot could not name this speaker, so `speakers.json` carries a
    placeholder. They are a linked member with no character set, which is the
    one combination where the placeholder used to survive all the way into the
    transcript: a character name would have won, and an unlinked speaker has
    nothing to recover from. The backend knows exactly who they are.
    """
    uid = "184623847362"
    await _member(db, campaign, discord_id=uid, display_name="Bryn")

    identities = _by_owner(
        await resolve_speakers(db, campaign.id, {uid: f"Unknown speaker {uid[-4:]}"})
    )

    assert identities[uid].label == "Bryn"
    assert identities[uid].role == "player"


async def test_a_cache_missed_unlinked_speaker_keeps_the_placeholder(
    db: AsyncSession, campaign: Campaign
):
    """Nothing to recover from. It must stay readable rather than becoming a
    bare snowflake, and the GM reaches it through attendance_unmatched_speakers.
    """
    uid = "184623847999"
    identities = _by_owner(
        await resolve_speakers(db, campaign.id, {uid: f"Unknown speaker {uid[-4:]}"})
    )

    assert identities[uid].label == "Unknown speaker 7999"
    assert identities[uid].role == "unknown"


async def test_an_unverified_link_claims_no_track(db: AsyncSession, campaign: Campaign):
    """Anyone can type an id; only /link proves whose it is."""
    await _member(
        db, campaign, discord_id="8001", display_name="ash", character_name="Kira"
    )
    link = await db.scalar(
        select(PlatformLink).where(PlatformLink.platform_user_id == "8001")
    )
    link.verified_at = None
    await db.flush()

    identities = _by_owner(await resolve_speakers(db, campaign.id, {"8001": "Sam"}))

    assert identities["8001"].label == "Sam"
