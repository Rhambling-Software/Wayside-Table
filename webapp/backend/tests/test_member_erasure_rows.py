"""Erasure driven by transcript rows rather than by parsing the text (#335).

``test_member_erasure`` covers the original path, which matches rendered lines
against a member's ``character_name`` / ``display_name``. That path is now the
fallback for sessions recorded before rows existed. Where rows exist, erasure
keys off ``track_owner_id`` — the Discord account whose audio file the words
came from — which fixes two failures label matching could not:

* a member whose transcript label is neither of the names we can look up (a
  guild nickname, or a suffix the speaker resolver added to break a collision)
  was silently **not** erased
* two members rendering under the same label meant erasing one destroyed the
  other's lines

These tests pin both, plus the two things the migration must not break: a GM's
hand-edited transcript is never re-rendered over, and a repeat run is a no-op.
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
from app.services.transcript_assembly import render_transcript_from_rows
from app.tasks.erasure_tasks import run_member_erasure

_TARGET_DISCORD = "rows-target-111"
_OTHER_DISCORD = "rows-other-222"


async def _seed(db, *, rows, with_discord=True, transcript=None):
    """Seed a campaign with one target member and one session carrying *rows*.

    *rows* is a list of ``(seq, owner_id, label, text)``. The session transcript
    defaults to the faithful render of those rows, which is what the pipeline
    writes; pass *transcript* to simulate a GM hand-edit.
    """
    suffix = uuid.uuid4()
    gm = User(
        oidc_sub=f"rows-gm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="Rows GM",
        email=f"rows-gm-{suffix}@test.example",
    )
    member = User(
        oidc_sub=f"rows-member-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="Bob Rowsmith",
        email=f"rows-member-{suffix}@test.example",
    )
    db.add_all([gm, member])
    await db.flush()

    campaign = Campaign(name=f"Rows Campaign {suffix}", owner_id=gm.id)
    db.add(campaign)
    await db.flush()
    db.add_all(
        [
            CampaignMember(campaign_id=campaign.id, user_id=gm.id, role=MemberRole.gm),
            CampaignMember(
                campaign_id=campaign.id,
                user_id=member.id,
                role=MemberRole.player,
            ),
        ]
    )
    await db.flush()
    db.add(
        CampaignCharacter(
            campaign_id=campaign.id,
            user_id=member.id,
            name="Thoradin Rowsmith",
            is_active=True,
            position=0,
        )
    )
    if with_discord:
        db.add(
            PlatformLink(
                user_id=member.id,
                platform=PlatformType.discord,
                platform_user_id=_TARGET_DISCORD,
                verified_at=datetime.now(timezone.utc),
            )
        )
    await db.flush()

    session = Session(
        campaign_id=campaign.id,
        title="Recorded Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm.id,
        transcript_updated_at=datetime.now(timezone.utc),
    )
    db.add(session)
    await db.flush()

    for seq, owner, label, text in rows:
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
    await db.flush()

    stored = await _rows(db, session.id)
    session.transcript = (
        transcript if transcript is not None else render_transcript_from_rows(stored)
    )
    await db.flush()

    return {"gm": gm, "member": member, "campaign": campaign, "session": session}


async def _rows(db, session_id):
    return list(
        (
            await db.execute(
                select(TranscriptSegment)
                .where(TranscriptSegment.session_id == session_id)
                .order_by(TranscriptSegment.seq)
            )
        )
        .scalars()
        .all()
    )


# ── The failures label matching could not catch ───────────────────────────────


async def test_erases_a_speaker_whose_label_matches_neither_name(db):
    """The case the migration exists for.

    The label here is a guild nickname — not the member's ``display_name``, not
    their ``character_name``. Under label matching this member's words survived
    an erasure request entirely.
    """
    data = await _seed(
        db,
        rows=[
            (0, _TARGET_DISCORD, "Thorry", "I strike the goblin down."),
            (1, _OTHER_DISCORD, "Alice", "Watch out for the trap."),
        ],
    )

    result = await run_member_erasure(db, data["campaign"].id, data["member"].id)
    assert result["sessions_scrubbed"] == 1

    rows = await _rows(db, data["session"].id)
    assert rows[0].text == "[removed]"
    assert rows[1].text == "Watch out for the trap."

    await db.refresh(data["session"])
    assert data["session"].transcript.split("\n") == [
        "[00:00:00] Thorry: [removed]",
        "[00:00:01] Alice: Watch out for the trap.",
    ]


async def test_a_second_speaker_sharing_a_label_is_left_alone(db):
    """Two tracks, one label — only the requesting member's track is erased.

    Label matching would have redacted both, destroying a member's words on the
    strength of a name collision.
    """
    data = await _seed(
        db,
        rows=[
            (0, _TARGET_DISCORD, "Bob Rowsmith", "This one is mine."),
            (1, _OTHER_DISCORD, "Bob Rowsmith", "This one is not."),
        ],
    )

    await run_member_erasure(db, data["campaign"].id, data["member"].id)

    rows = await _rows(db, data["session"].id)
    assert rows[0].text == "[removed]"
    assert rows[1].text == "This one is not."


async def test_the_line_survives_so_the_timeline_stays_readable(db):
    # Redacted, not deleted: the summary and any beat citing this timestamp
    # still resolve to a line, it just has no words in it.
    data = await _seed(
        db, rows=[(0, _TARGET_DISCORD, "Thorry", "Something incriminating.")]
    )

    await run_member_erasure(db, data["campaign"].id, data["member"].id)

    rows = await _rows(db, data["session"].id)
    assert len(rows) == 1
    assert rows[0].speaker_label == "Thorry"
    assert rows[0].start_seconds == 0.0
    assert rows[0].text == "[removed]"


# ── What the migration must not break ─────────────────────────────────────────


async def test_a_hand_edited_transcript_is_scrubbed_not_re_rendered(db):
    """A GM's edits are never thrown away by an erasure.

    Re-rendering from rows would silently revert every correction the GM made.
    When the text has diverged from the rows we scrub the text they have — but
    using the label learned from the rows, so the erasure is still complete.
    """
    edited = "\n".join(
        [
            "[00:00:00] Thorry: I strike the goblin down.",
            "[00:00:01] Alice: Watch out for the trap!!  (GM: it was a pit)",
        ]
    )
    data = await _seed(
        db,
        rows=[
            (0, _TARGET_DISCORD, "Thorry", "I strike the goblin down."),
            (1, _OTHER_DISCORD, "Alice", "Watch out for the trap."),
        ],
        transcript=edited,
    )

    await run_member_erasure(db, data["campaign"].id, data["member"].id)

    await db.refresh(data["session"])
    lines = data["session"].transcript.split("\n")
    assert lines[0] == "[00:00:00] Thorry: [removed]"
    # The GM's edit survives verbatim.
    assert lines[1] == "[00:00:01] Alice: Watch out for the trap!!  (GM: it was a pit)"

    # The rows are redacted regardless — they are the structured record.
    rows = await _rows(db, data["session"].id)
    assert rows[0].text == "[removed]"


async def test_a_repeat_run_changes_nothing(db):
    data = await _seed(
        db,
        rows=[
            (0, _TARGET_DISCORD, "Thorry", "I strike the goblin down."),
            (1, _OTHER_DISCORD, "Alice", "Watch out for the trap."),
        ],
    )

    first = await run_member_erasure(db, data["campaign"].id, data["member"].id)
    assert first["changed"] is True
    await db.refresh(data["session"])
    after_first = data["session"].transcript

    second = await run_member_erasure(db, data["campaign"].id, data["member"].id)
    assert second["changed"] is False
    assert second["sessions_scrubbed"] == 0

    await db.refresh(data["session"])
    assert data["session"].transcript == after_first


async def test_a_member_without_a_discord_link_still_falls_back_to_labels(db):
    """No verified link means no authoritative key — labels are all we have.

    This must not regress into "rows exist, so skip the label scrub", which
    would leave an unlinked member's words in place.
    """
    data = await _seed(
        db,
        rows=[
            (0, "some-unrelated-track", "Bob Rowsmith", "My words."),
            (1, _OTHER_DISCORD, "Alice", "Not my words."),
        ],
        with_discord=False,
    )

    result = await run_member_erasure(db, data["campaign"].id, data["member"].id)
    assert result["sessions_scrubbed"] == 1

    rows = await _rows(db, data["session"].id)
    assert rows[0].text == "[removed]"
    assert rows[1].text == "Not my words."


# ── Quote highlights follow the labels the rows reveal ────────────────────────


# ── Overlap ranges survive erasure and the row_derived check (#345) ──────────


async def test_row_derived_holds_and_ranges_survive_for_an_overlapping_session(db):
    """The equality ``reminder_tasks`` uses to detect a hand-edited transcript
    (``session.transcript == render_transcript_from_rows(rows)``) must still
    hold for a freshly processed session that has overlapping speech — this is
    the exact shape ``process_audio`` produces, not a hand-edited one.
    """
    suffix = uuid.uuid4()
    gm = User(
        oidc_sub=f"rows-overlap-gm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="Overlap GM",
        email=f"rows-overlap-gm-{suffix}@test.example",
    )
    member = User(
        oidc_sub=f"rows-overlap-member-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="Overlap Member",
        email=f"rows-overlap-member-{suffix}@test.example",
    )
    db.add_all([gm, member])
    await db.flush()

    campaign = Campaign(name=f"Overlap Campaign {suffix}", owner_id=gm.id)
    db.add(campaign)
    await db.flush()
    db.add_all(
        [
            CampaignMember(campaign_id=campaign.id, user_id=gm.id, role=MemberRole.gm),
            CampaignMember(
                campaign_id=campaign.id, user_id=member.id, role=MemberRole.player
            ),
        ]
    )
    db.add(
        PlatformLink(
            user_id=member.id,
            platform=PlatformType.discord,
            platform_user_id=_TARGET_DISCORD,
            verified_at=datetime.now(timezone.utc),
        )
    )
    await db.flush()

    session = Session(
        campaign_id=campaign.id,
        title="Overlap Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm.id,
        transcript_updated_at=datetime.now(timezone.utc),
    )
    db.add(session)
    await db.flush()

    # Thorry and Alice talk over each other; Alice speaks alone afterwards.
    db.add_all(
        [
            TranscriptSegment(
                session_id=session.id,
                seq=0,
                track_owner_id=_TARGET_DISCORD,
                speaker_label="Thorry",
                start_seconds=10.0,
                end_seconds=25.0,
                text="I strike the goblin down.",
            ),
            TranscriptSegment(
                session_id=session.id,
                seq=1,
                track_owner_id=_OTHER_DISCORD,
                speaker_label="Alice",
                start_seconds=12.0,
                end_seconds=14.0,
                text="Watch out!",
            ),
            TranscriptSegment(
                session_id=session.id,
                seq=2,
                track_owner_id=_OTHER_DISCORD,
                speaker_label="Alice",
                start_seconds=40.0,
                end_seconds=41.0,
                text="It's dead.",
            ),
        ]
    )
    await db.flush()

    rows = await _rows(db, session.id)
    rendered = render_transcript_from_rows(rows)
    assert rendered.split("\n") == [
        "[00:00:10-00:00:25] Thorry: I strike the goblin down.",
        "[00:00:12-00:00:14] Alice: Watch out!",
        "[00:00:40] Alice: It's dead.",
    ]

    # This is exactly what process_audio writes for a freshly processed
    # session — the equality below must hold.
    session.transcript = rendered
    await db.flush()

    result = await run_member_erasure(db, campaign.id, member.id)
    assert result["sessions_scrubbed"] == 1

    await db.refresh(session)
    # Redacted by re-rendering from rows (row_derived held), ranges preserved.
    assert session.transcript.split("\n") == [
        "[00:00:10-00:00:25] Thorry: [removed]",
        "[00:00:12-00:00:14] Alice: Watch out!",
        "[00:00:40] Alice: It's dead.",
    ]


async def test_quotes_are_deleted_under_a_label_learned_from_the_rows(db):
    """The highlight delete had the same blind spot as the transcript scrub.

    A quote attributed to the nickname the member spoke under matches neither
    name we can look up, so it outlived the erasure. Reading labels off their
    rows closes it.
    """
    data = await _seed(
        db, rows=[(0, _TARGET_DISCORD, "Thorry", "I strike the goblin down.")]
    )
    db.add_all(
        [
            SessionHighlight(
                session_id=data["session"].id,
                campaign_id=data["campaign"].id,
                kind=HighlightKind.quote,
                speaker="Thorry",
                text="I strike the goblin down.",
            ),
            SessionHighlight(
                session_id=data["session"].id,
                campaign_id=data["campaign"].id,
                kind=HighlightKind.quote,
                speaker="Alice",
                text="Watch out for the trap.",
            ),
        ]
    )
    await db.flush()

    result = await run_member_erasure(db, data["campaign"].id, data["member"].id)
    assert result["quotes_deleted"] == 1

    remaining = (
        (
            await db.execute(
                select(SessionHighlight).where(
                    SessionHighlight.session_id == data["session"].id
                )
            )
        )
        .scalars()
        .all()
    )
    assert [h.speaker for h in remaining] == ["Alice"]
