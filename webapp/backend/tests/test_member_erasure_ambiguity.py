"""Erasure must not scrub a member who merely shares a name (#407).

Speaker labels are display names and character names, and nothing makes those
unique — two players called Alex is an ordinary situation. The scrub is
deliberately irreversible, so a name-matched erasure that guesses wrong
destroys a *staying* member's transcript lines and quote highlights with
nothing to restore from.

Sessions recorded since #335 carry per-row ``track_owner_id``, which settles it
exactly. These tests cover what happens when that is unavailable — a session
recorded before rows existed, or a quote highlight, which records only a name.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_highlight import HighlightKind, SessionHighlight
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User
from app.tasks.reminder_tasks import (
    _ambiguous_labels,
    erasure_name_hash,
    run_member_erasure,
)

SHARED_NAME = "Alex"


async def _seed_two_alexes(
    db, *, rows=None, transcript=None, quotes=(), leaver_character=None
):
    """A campaign with a departing Alex and a staying Alex.

    Returns ``(campaign, leaver, stayer, session)``. *rows* seeds transcript
    segments; omit them to simulate a session recorded before #335, where names
    are the only thing to match on.
    """
    suffix = uuid.uuid4()
    gm = User(
        oidc_sub=f"amb-gm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="Ambiguity GM",
        email=f"amb-gm-{suffix}@test.example",
    )
    leaver = User(
        oidc_sub=f"amb-leaver-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name=SHARED_NAME,
        email=f"amb-leaver-{suffix}@test.example",
    )
    stayer = User(
        oidc_sub=f"amb-stayer-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name=SHARED_NAME,
        email=f"amb-stayer-{suffix}@test.example",
    )
    db.add_all([gm, leaver, stayer])
    await db.flush()

    campaign = Campaign(name=f"Two Alexes {suffix}", owner_id=gm.id)
    db.add(campaign)
    await db.flush()
    db.add_all(
        [
            CampaignMember(campaign_id=campaign.id, user_id=gm.id, role=MemberRole.gm),
            CampaignMember(
                campaign_id=campaign.id, user_id=leaver.id, role=MemberRole.player
            ),
            CampaignMember(
                campaign_id=campaign.id, user_id=stayer.id, role=MemberRole.player
            ),
        ]
    )
    await db.flush()

    if leaver_character:
        db.add(
            CampaignCharacter(
                campaign_id=campaign.id,
                user_id=leaver.id,
                name=leaver_character,
                is_active=True,
                position=0,
            )
        )
    db.add(
        PlatformLink(
            user_id=leaver.id,
            platform=PlatformType.discord,
            platform_user_id=f"amb-leaver-discord-{suffix}",
            verified_at=datetime.now(timezone.utc),
        )
    )
    await db.flush()

    session = Session(
        campaign_id=campaign.id,
        title="Shared Name Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm.id,
        transcript=transcript,
        transcript_updated_at=datetime.now(timezone.utc),
    )
    db.add(session)
    await db.flush()

    for seq, owner, label, text in rows or ():
        db.add(
            TranscriptSegment(
                session_id=session.id,
                seq=seq,
                track_owner_id=owner,
                speaker_label=label,
                start_seconds=float(seq),
                end_seconds=float(seq) + 1.0,
                text=text,
            )
        )
    for speaker, text in quotes:
        db.add(
            SessionHighlight(
                session_id=session.id,
                campaign_id=campaign.id,
                kind=HighlightKind.quote,
                speaker=speaker,
                text=text,
            )
        )
    await db.flush()
    return campaign, leaver, stayer, session


# ── The ambiguity check itself ────────────────────────────────────────────────


async def test_a_name_shared_with_another_member_is_ambiguous(db):
    campaign, leaver, _stayer, _s = await _seed_two_alexes(db)

    found = await _ambiguous_labels(db, campaign.id, leaver.id, {SHARED_NAME})

    assert found == {SHARED_NAME}


async def test_a_name_nobody_else_has_is_not_ambiguous(db):
    campaign, leaver, _stayer, _s = await _seed_two_alexes(db)

    assert await _ambiguous_labels(db, campaign.id, leaver.id, {"Thoradin"}) == set()


async def test_the_members_own_name_does_not_make_itself_ambiguous(db):
    """Comparing against every member including themselves would match always."""
    suffix = uuid.uuid4()
    user = User(
        oidc_sub=f"solo-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="Solo",
        email=f"solo-{suffix}@test.example",
    )
    db.add(user)
    await db.flush()
    campaign = Campaign(name=f"Solo Campaign {suffix}", owner_id=user.id)
    db.add(campaign)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=campaign.id, user_id=user.id, role=MemberRole.player)
    )
    await db.flush()

    assert await _ambiguous_labels(db, campaign.id, user.id, {"Solo"}) == set()


async def test_a_character_name_shared_with_another_member_is_ambiguous(db):
    """Character names collide as readily as display names (#330)."""
    campaign, leaver, stayer, _s = await _seed_two_alexes(db)
    db.add(
        CampaignCharacter(
            campaign_id=campaign.id,
            user_id=stayer.id,
            name="Grimlock",
            is_active=True,
            position=0,
        )
    )
    await db.flush()

    found = await _ambiguous_labels(db, campaign.id, leaver.id, {"Grimlock"})

    assert found == {"Grimlock"}


async def test_names_are_compared_the_way_a_person_would(db):
    """'alex ' and 'Alex' are the same person's name to anyone reading them."""
    campaign, leaver, _stayer, _s = await _seed_two_alexes(db)

    assert await _ambiguous_labels(db, campaign.id, leaver.id, {" alex "}) == {" alex "}


# ── The regression the issue asks for ─────────────────────────────────────────


async def test_erasing_one_alex_leaves_the_others_lines_alone(db):
    """#407's stated failure scenario, on a pre-#335 session.

    No rows, so the only thing to match on is the name — and it belongs to two
    people. Redacting on it would destroy the staying Alex's lines with no way
    to tell afterwards whose content went.
    """
    # [HH:MM:SS], the format _TRANSCRIPT_LINE_RE actually matches. An [MM:SS]
    # timestamp here made this test vacuous — the scrub matched nothing, so it
    # passed whether or not the ambiguity guard existed.
    transcript = "[00:00:00] Alex: I open the door.\n[00:00:05] Bram: Careful."
    campaign, leaver, _stayer, session = await _seed_two_alexes(
        db, transcript=transcript
    )

    await run_member_erasure(db, campaign.id, leaver.id)

    await db.refresh(session)
    assert session.transcript == transcript, (
        "a shared name was used to redact, so the staying Alex's lines were "
        "destroyed along with the leaver's"
    )


async def test_erasing_one_alex_leaves_the_others_quotes_alone(db):
    """A highlight records only a name — there is no owner column to fall back on."""
    campaign, leaver, _stayer, _session = await _seed_two_alexes(
        db, quotes=[(SHARED_NAME, "The best line of the night.")]
    )

    await run_member_erasure(db, campaign.id, leaver.id)

    remaining = (
        (
            await db.execute(
                select(SessionHighlight).where(
                    SessionHighlight.campaign_id == campaign.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(remaining) == 1, "an ambiguous quote was deleted rather than withheld"


async def test_an_unambiguous_quote_is_still_deleted(db):
    """Withholding must be limited to the genuinely undecidable case.

    Otherwise the fix for over-deletion quietly becomes a failure to erase.
    """
    campaign, leaver, _stayer, _session = await _seed_two_alexes(
        db,
        leaver_character="Thoradin",
        quotes=[("Thoradin", "For the mountain!"), (SHARED_NAME, "Ambiguous one.")],
    )

    await run_member_erasure(db, campaign.id, leaver.id)

    speakers = {
        h.speaker
        for h in (
            await db.execute(
                select(SessionHighlight).where(
                    SessionHighlight.campaign_id == campaign.id
                )
            )
        )
        .scalars()
        .all()
    }
    assert "Thoradin" not in speakers, "the unambiguous quote should have been erased"
    assert SHARED_NAME in speakers, "the ambiguous quote should have been withheld"


async def test_the_authoritative_key_still_erases_exactly_despite_a_shared_name(db):
    """Ambiguity withholds *name* matching, never the owner key.

    A session recorded since #335 knows which track each line came from, so a
    shared display name changes nothing about what gets erased there — and it
    must not, or the fix for over-deletion becomes an under-deletion.
    """
    leaver_discord = None
    campaign, leaver, _stayer, session = await _seed_two_alexes(db, rows=[])
    leaver_discord = await db.scalar(
        select(PlatformLink.platform_user_id).where(PlatformLink.user_id == leaver.id)
    )
    db.add_all(
        [
            TranscriptSegment(
                session_id=session.id,
                seq=0,
                track_owner_id=leaver_discord,
                speaker_label=SHARED_NAME,
                start_seconds=0.0,
                end_seconds=1.0,
                text="Mine to erase.",
            ),
            TranscriptSegment(
                session_id=session.id,
                seq=1,
                track_owner_id="someone-else-999",
                speaker_label=SHARED_NAME,
                start_seconds=1.0,
                end_seconds=2.0,
                text="Not mine.",
            ),
        ]
    )
    await db.flush()

    await run_member_erasure(db, campaign.id, leaver.id)

    rows = (
        (
            await db.execute(
                select(TranscriptSegment)
                .where(TranscriptSegment.session_id == session.id)
                .order_by(TranscriptSegment.seq)
            )
        )
        .scalars()
        .all()
    )
    assert rows[0].text != "Mine to erase.", "the owner's own line was not erased"
    assert (
        rows[1].text == "Not mine."
    ), "another track's line was erased because it shared a label"


async def test_the_audit_record_says_the_erasure_was_incomplete(db):
    """An erasure that could not finish must not look like one that did."""
    from app.models.audit_log import AuditLog

    campaign, leaver, _stayer, _session = await _seed_two_alexes(
        db,
        leaver_character="Thoradin",
        quotes=[("Thoradin", "erase me"), (SHARED_NAME, "withheld")],
    )

    await run_member_erasure(db, campaign.id, leaver.id)

    entry = await db.scalar(
        select(AuditLog)
        .where(AuditLog.event == "member.recordings_erased")
        .order_by(AuditLog.created_at.desc())
        .limit(1)
    )
    assert entry is not None
    assert entry.context["ambiguous_labels"] == [SHARED_NAME]
    assert entry.context["quotes_withheld"] == 1


async def test_an_ambiguous_label_learned_from_the_rows_is_still_withheld(db):
    """The seed set is not the only way an ambiguous label reaches the delete.

    Owner rows contribute whatever labels the member actually spoke under, and
    one of those can be the shared name — both Alexes' rows say "Alex". So the
    filter has to sit at the deletion itself, not only on the seed.
    """
    campaign, leaver, _stayer, session = await _seed_two_alexes(
        db, quotes=[(SHARED_NAME, "Whose line is this?")]
    )
    leaver_discord = await db.scalar(
        select(PlatformLink.platform_user_id).where(PlatformLink.user_id == leaver.id)
    )
    db.add(
        TranscriptSegment(
            session_id=session.id,
            seq=0,
            track_owner_id=leaver_discord,
            speaker_label=SHARED_NAME,
            start_seconds=0.0,
            end_seconds=1.0,
            text="Spoken under the shared name.",
        )
    )
    await db.flush()

    await run_member_erasure(db, campaign.id, leaver.id)

    remaining = (
        (
            await db.execute(
                select(SessionHighlight).where(
                    SessionHighlight.campaign_id == campaign.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(remaining) == 1, (
        "the ambiguous label came back via the owner rows and deleted a quote "
        "that might belong to the staying member"
    )


async def test_the_erasure_note_does_not_name_the_other_alex(db):
    """A hash of the shared name would leave the other Alex out of a rerun (#1586)."""
    campaign, leaver, _stayer, session = await _seed_two_alexes(
        db, leaver_character="Thoradin"
    )
    db.add(
        TranscriptSegment(
            session_id=session.id,
            seq=0,
            track_owner_id=str(leaver.id),
            speaker_label="Thoradin",
            start_seconds=0.0,
            end_seconds=1.0,
            text="Spoken in character.",
        )
    )
    await db.flush()

    await run_member_erasure(db, campaign.id, leaver.id)

    hashes = session.erasure_notes[-1]["speaker_name_hashes"]
    assert erasure_name_hash("Thoradin") in hashes
    assert erasure_name_hash(SHARED_NAME) not in hashes
