"""A name change rewrites the old name in the person's past sessions (#1377)."""

import json
import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.campaign_storyline import CampaignStoryline
from app.models.fact_suggestion import FactSuggestion
from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_extract_cache import LoreExtractCache
from app.models.session_attendance import SessionAttendance
from app.models.session_highlight import HighlightKind, SessionHighlight
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_beat import SessionBeat, SummarisationRun
from app.models.session_summary_version import SessionSummaryVersion
from app.models.session_transcript_version import SessionTranscriptVersion
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User
from app.services.person_rename import (
    rename_in_prose,
    rename_label,
    rename_person,
)

OLD = "Ann Realname"
NEW = "Ash"
# In the story, but not from a summary this person is in.
ELSEWHERE = f"{OLD} is a word in a chapter about somebody else."
MINE = "ren-mine-1111"
THEIRS = "ren-other-2222"


def test_rename_label_forms():
    assert rename_label(OLD, OLD, NEW) == NEW
    assert rename_label(f"{OLD} (Thoradin)", OLD, NEW) == f"{NEW} (Thoradin)"
    assert rename_label(f"{OLD} (1111)", OLD, NEW) == f"{NEW} (1111)"
    assert rename_label(f"{OLD} (1111-2)", OLD, NEW) == f"{NEW} (1111-2)"
    assert (
        rename_label(f"{OLD} (Thoradin) (1111)", OLD, NEW) == f"{NEW} (Thoradin) (1111)"
    )
    assert rename_label("GM", OLD, NEW) == "GM"
    assert rename_label("Thoradin", OLD, NEW) == "Thoradin"
    assert rename_label(f"{OLD}son", OLD, NEW) == f"{OLD}son"
    assert rename_label(OLD, OLD, OLD) == OLD
    assert rename_label(OLD, "", NEW) == OLD


def test_prose_is_whole_word_and_case_sensitive():
    assert rename_in_prose("Ann hit it. Anne ran. ann sat.", "Ann", "Ash") == (
        "Ash hit it. Anne ran. ann sat."
    )
    assert rename_in_prose("Ann's axe", "Ann", "Ash") == "Ash's axe"


async def _seed(db, tmp_path=None):
    suffix = uuid.uuid4()
    gm = User(
        oidc_sub=f"ren-gm-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name="Ren GM",
        email=f"ren-gm-{suffix}@test.example",
    )
    person = User(
        oidc_sub=f"ren-p-{suffix}",
        oidc_issuer="http://test-issuer",
        display_name=NEW,
        email=f"ren-p-{suffix}@test.example",
    )
    db.add_all([gm, person])
    await db.flush()
    campaign = Campaign(name=f"Ren {suffix}", owner_id=gm.id)
    db.add(campaign)
    await db.flush()
    db.add(
        PlatformLink(
            user_id=person.id,
            platform=PlatformType.discord,
            platform_user_id=MINE,
            verified_at=datetime.now(timezone.utc),
        )
    )
    transcript = (
        f"[00:00:01] {OLD}: I am {OLD} and Anne agrees\n"
        "[00:00:05] Bob: Hello Ann Realname\n"
        f"[00:00:09] {OLD}: bye"
    )
    summary = f"{OLD} fought. Anne Realname watched; Bob cheered {OLD}."
    session = Session(
        campaign_id=campaign.id,
        title="S",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm.id,
        transcript=transcript,
        summary=summary,
    )
    if tmp_path is not None:
        session.audio_file_path = str(tmp_path)
    db.add(session)
    db.add(
        CampaignStoryline(
            campaign_id=campaign.id,
            body=f"Chapter 1 — S\n\n{summary}\n\n{ELSEWHERE}",
        )
    )
    await db.flush()
    for seq, owner, label in [(0, MINE, OLD), (1, THEIRS, "Bob"), (2, MINE, OLD)]:
        db.add(
            TranscriptSegment(
                session_id=session.id,
                seq=seq,
                track_owner_id=owner,
                speaker_label=label,
                start_seconds=float(seq),
                end_seconds=float(seq) + 1,
                text="words",
            )
        )
    db.add(
        SessionTranscriptVersion(
            session_id=session.id, text=transcript, source="pipeline"
        )
    )
    db.add(
        SessionSummaryVersion(session_id=session.id, text=summary, source="pipeline")
    )
    run = SummarisationRun(
        session_id=session.id,
        speaker_legend=[
            {"owner_id": MINE, "label": OLD, "display_name": OLD, "role": "player"},
            {
                "owner_id": THEIRS,
                "label": "Bob",
                "display_name": "Bob",
                "role": "player",
            },
        ],
    )
    db.add(run)
    await db.flush()
    db.add(
        SessionBeat(
            run_id=run.id,
            t_start=0.0,
            t_end=1.0,
            actors=[OLD, "Bob"],
            kind="story",
            summary=f"{OLD} swings",
        )
    )
    await db.flush()
    return person, session, run


async def _all_text(db, session):
    await db.refresh(session)
    parts = [session.transcript, session.summary]
    for model in (SessionTranscriptVersion, SessionSummaryVersion):
        parts += [
            v.text
            for v in (
                await db.scalars(select(model).where(model.session_id == session.id))
            )
        ]
    parts += [
        s.speaker_label
        for s in await db.scalars(
            select(TranscriptSegment).where(TranscriptSegment.session_id == session.id)
        )
    ]
    for run in await db.scalars(
        select(SummarisationRun).where(SummarisationRun.session_id == session.id)
    ):
        parts.append(json.dumps(run.speaker_legend))
        for beat in await db.scalars(
            select(SessionBeat).where(SessionBeat.run_id == run.id)
        ):
            parts += [beat.summary, json.dumps(beat.actors)]
    parts.append((await _story(db, session)).replace(ELSEWHERE, ""))
    return "\n".join(p for p in parts if p)


async def _story(db, session):
    return await db.scalar(
        select(CampaignStoryline.body).where(
            CampaignStoryline.campaign_id == session.campaign_id
        )
    )


async def test_rename_rewrites_every_store(db, tmp_path, monkeypatch):
    # The audio folder must sit under the audio root, or the path guard skips it.
    from app.config import settings

    monkeypatch.setattr(settings, "audio_temp_dir", str(tmp_path.parent))
    (tmp_path / "speakers.json").write_text(json.dumps({MINE: OLD, THEIRS: "Bob"}))
    person, session, run = await _seed(db, tmp_path)
    session_id, run_id = session.id, run.id

    counts = await rename_person(db, person, OLD, NEW)
    await db.flush()
    db.expire_all()

    assert counts["segments"] == 2
    session = await db.get(Session, session_id)
    # Labels change; spoken words do not.
    assert session.transcript.splitlines() == [
        f"[00:00:01] {NEW}: I am {OLD} and Anne agrees",
        "[00:00:05] Bob: Hello Ann Realname",
        f"[00:00:09] {NEW}: bye",
    ]
    # Prose changes, whole word only.
    assert session.summary == f"{NEW} fought. Anne Realname watched; Bob cheered {NEW}."
    assert await _story(db, session) == (
        f"Chapter 1 — S\n\n{session.summary}\n\n{ELSEWHERE}"
    )
    labels = list(
        await db.scalars(
            select(TranscriptSegment.speaker_label)
            .where(TranscriptSegment.session_id == session.id)
            .order_by(TranscriptSegment.seq)
        )
    )
    assert labels == [NEW, "Bob", NEW]
    version = await db.scalar(
        select(SessionTranscriptVersion).where(
            SessionTranscriptVersion.session_id == session.id
        )
    )
    assert version.text.startswith(f"[00:00:01] {NEW}:")
    assert (
        await db.scalar(
            select(SessionSummaryVersion.text).where(
                SessionSummaryVersion.session_id == session.id
            )
        )
    ).startswith(NEW)
    run = await db.get(SummarisationRun, run_id)
    assert run.speaker_legend[0]["label"] == NEW
    assert run.speaker_legend[0]["display_name"] == NEW
    assert run.speaker_legend[1]["label"] == "Bob"
    beat = await db.scalar(select(SessionBeat).where(SessionBeat.run_id == run.id))
    assert beat.actors == [NEW, "Bob"]
    assert beat.summary == f"{NEW} swings"
    assert json.loads((tmp_path / "speakers.json").read_text()) == {
        MINE: NEW,
        THEIRS: "Bob",
    }
    # No new transcript version for a rename.
    assert (
        len(
            list(
                await db.scalars(
                    select(SessionTranscriptVersion).where(
                        SessionTranscriptVersion.session_id == session.id
                    )
                )
            )
        )
        == 1
    )


async def test_audit_row_names_no_one(db):
    person, session, _ = await _seed(db)
    await rename_person(db, person, OLD, NEW)
    await db.flush()
    rows = list(
        await db.scalars(
            select(AuditLog).where(AuditLog.event == "user.rename_propagated")
        )
    )
    assert len(rows) == 1
    blob = json.dumps([rows[0].description, rows[0].context, rows[0].target_id])
    assert OLD not in blob and NEW not in blob
    assert rows[0].actor_id == person.id


async def test_noop_when_unchanged_or_unlinked(db):
    person, session, _ = await _seed(db)
    assert await rename_person(db, person, OLD, OLD) == {}
    assert await rename_person(db, person, "", NEW) == {}
    stranger = User(
        oidc_sub=f"ren-s-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Stranger",
        email=f"ren-s-{uuid.uuid4()}@test.example",
    )
    db.add(stranger)
    await db.flush()
    assert await rename_person(db, stranger, OLD, NEW) == {}
    assert OLD in (await _all_text(db, session))


async def test_patch_me_triggers_rename(db, gm_client, gm_user):
    person, session, _ = await _seed(db)
    # Point the authenticated user at the seeded Discord track.
    db.add(
        PlatformLink(
            user_id=gm_user.id,
            platform=PlatformType.discord,
            platform_user_id=THEIRS,
            verified_at=datetime.now(timezone.utc),
        )
    )
    gm_user.display_name_override = "Bob"
    await db.flush()
    resp = await gm_client.patch("/api/me", json={"display_name_override": "Robert"})
    assert resp.status_code == 200
    labels = set(
        await db.scalars(
            select(TranscriptSegment.speaker_label).where(
                TranscriptSegment.session_id == session.id
            )
        )
    )
    assert labels == {OLD, "Robert"}
    # Someone else's lines are untouched.
    await db.refresh(session)
    assert f"[00:00:01] {OLD}:" in session.transcript
    assert "[00:00:05] Robert:" in session.transcript


async def test_patch_me_unchanged_name_does_nothing(db, gm_client, gm_user):
    gm_user.display_name_override = "Same"
    await db.flush()
    resp = await gm_client.patch(
        "/api/me", json={"display_name_override": "Same", "timezone": "UTC"}
    )
    assert resp.status_code in (200, 422)
    assert (
        await db.scalar(
            select(AuditLog).where(AuditLog.event == "user.rename_propagated")
        )
        is None
    )


# ── Discovery, label safety, prose guard, more stores, hygiene ────────────────


async def test_session_without_segment_rows_is_renamed_by_label(db):
    person, session, _ = await _seed(db)
    # A pre-#335 session in a campaign the person belongs to; no Discord link.
    db.add(
        CampaignMember(
            campaign_id=session.campaign_id, user_id=person.id, role=MemberRole.player
        )
    )
    old_session = Session(
        campaign_id=session.campaign_id,
        title="Old",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=person.id,
        transcript=f"[00:00:01] {OLD}: hi\n[00:00:02] Bob: {OLD} said so",
    )
    db.add(old_session)
    await db.flush()
    # The fallback's evidence that the person was there.
    db.add(
        SessionAttendance(session_id=old_session.id, user_id=person.id, attended=True)
    )
    await db.flush()
    await db.execute(
        TranscriptSegment.__table__.delete().where(
            TranscriptSegment.session_id == session.id
        )
    )
    link = await db.scalar(
        select(PlatformLink).where(PlatformLink.user_id == person.id)
    )
    await db.delete(link)
    await db.flush()

    counts = await rename_person(db, person, OLD, NEW)
    await db.refresh(old_session)
    assert counts["transcripts"] >= 1
    assert old_session.transcript.splitlines() == [
        f"[00:00:01] {NEW}: hi",
        f"[00:00:02] Bob: {OLD} said so",
    ]


async def test_fallback_refuses_another_members_name(db):
    """Taking someone else's name for a moment and renaming away from it must
    not rewrite their lines in sessions with no track to prove whose is whose."""
    person, session, _ = await _seed(db)
    db.add(
        CampaignMember(
            campaign_id=session.campaign_id, user_id=person.id, role=MemberRole.player
        )
    )
    bob = User(
        oidc_sub=f"ren-bob-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Bob Realname",
        email=f"ren-bob-{uuid.uuid4()}@test.example",
    )
    db.add(bob)
    await db.flush()
    db.add(
        CampaignMember(
            campaign_id=session.campaign_id, user_id=bob.id, role=MemberRole.player
        )
    )
    old_session = Session(
        campaign_id=session.campaign_id,
        title="Old",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=person.id,
        transcript="[00:00:01] Bob Realname: my own words",
    )
    db.add(old_session)
    await db.flush()
    # The fallback's evidence that the person was there.
    db.add(
        SessionAttendance(session_id=old_session.id, user_id=person.id, attended=True)
    )
    await db.flush()

    counts = await rename_person(db, person, "Bob Realname", NEW)
    await db.refresh(old_session)
    assert old_session.transcript == "[00:00:01] Bob Realname: my own words"
    assert counts.get("fallback_refused_other_member", 0) >= 1


async def test_fallback_needs_evidence_the_person_was_there(db):
    person, session, _ = await _seed(db)
    db.add(
        CampaignMember(
            campaign_id=session.campaign_id, user_id=person.id, role=MemberRole.player
        )
    )
    old_session = Session(
        campaign_id=session.campaign_id,
        title="Old",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=person.id,
        transcript=f"[00:00:01] {OLD}: hi",
    )
    db.add(old_session)
    await db.commit()
    counts = await rename_person(db, person, OLD, NEW)
    await db.refresh(old_session)
    assert old_session.transcript == f"[00:00:01] {OLD}: hi"
    assert counts.get("fallback_refused_no_evidence", 0) >= 1


async def test_label_another_track_also_carries_is_not_renamed(db):
    person, session, _ = await _seed(db)
    db.add(
        TranscriptSegment(
            session_id=session.id,
            seq=9,
            track_owner_id=THEIRS,
            speaker_label=OLD,
            start_seconds=9.0,
            end_seconds=10.0,
            text="x",
        )
    )
    await db.flush()
    before = session.transcript
    counts = await rename_person(db, person, OLD, NEW)
    await db.refresh(session)
    assert counts == {}
    assert session.transcript == before


async def _ambiguity_counts(db, prepare):
    person, session, run = await _seed(db)
    await prepare(db, person, session, run)
    await db.flush()
    counts = await rename_person(db, person, OLD, NEW)
    await db.refresh(session)
    return counts, session


async def test_the_story_changes_with_an_earlier_version_of_a_summary(db):
    person, session = (await _seed(db))[:2]
    earlier = f"Before that, {OLD} slept."
    db.add(
        SessionSummaryVersion(session_id=session.id, text=earlier, source="pipeline")
    )
    story = await db.scalar(
        select(CampaignStoryline).where(
            CampaignStoryline.campaign_id == session.campaign_id
        )
    )
    story.body = f"{earlier}\n\n{ELSEWHERE}"
    await db.flush()
    await rename_person(db, person, OLD, NEW)
    assert await _story(db, session) == f"Before that, {NEW} slept.\n\n{ELSEWHERE}"


async def test_prose_skipped_when_old_is_a_character_name(db):
    async def prepare(db, person, session, run):
        db.add(
            CampaignMember(
                campaign_id=session.campaign_id,
                user_id=person.id,
                role=MemberRole.player,
            )
        )
        await db.flush()
        db.add(
            CampaignCharacter(
                campaign_id=session.campaign_id,
                user_id=person.id,
                name=OLD.upper(),
                is_active=True,
                position=0,
            )
        )

    counts, session = await _ambiguity_counts(db, prepare)
    assert counts["prose_skipped_ambiguous"] == 1
    assert OLD in session.summary
    assert OLD in await _story(db, session)
    assert session.transcript.startswith(f"[00:00:01] {NEW}:")


async def test_prose_skipped_when_old_is_a_lore_page_title(db):
    async def prepare(db, person, session, run):
        db.add(
            LoreEntry(
                campaign_id=session.campaign_id,
                entry_type=LoreType.npc,
                title=OLD,
                body="An NPC.",
            )
        )

    counts, session = await _ambiguity_counts(db, prepare)
    assert counts["prose_skipped_ambiguous"] == 1
    assert OLD in session.summary


async def test_prose_skipped_when_another_participant_is_called_that(db):
    async def prepare(db, person, session, run):
        run.speaker_legend = [
            *run.speaker_legend[:1],
            {"owner_id": THEIRS, "label": "Bob", "display_name": OLD.lower()},
        ]

    counts, session = await _ambiguity_counts(db, prepare)
    assert counts["prose_skipped_ambiguous"] == 1
    assert OLD in session.summary


async def test_highlights_facts_and_lore_cache(db):
    person, session, _ = await _seed(db)
    page = LoreEntry(
        campaign_id=session.campaign_id,
        entry_type=LoreType.npc,
        title="Captain Harrow",
        body="x",
    )
    db.add(page)
    await db.flush()
    db.add_all(
        [
            SessionHighlight(
                session_id=session.id,
                campaign_id=session.campaign_id,
                kind=HighlightKind.quote,
                speaker=OLD,
                text="a line",
            ),
            SessionHighlight(
                session_id=session.id,
                campaign_id=session.campaign_id,
                kind=HighlightKind.quote,
                speaker="Bob",
                text="b line",
            ),
            FactSuggestion(
                campaign_id=session.campaign_id,
                lore_entry_id=page.id,
                session_id=session.id,
                label="Status",
                value="Dead",
                speaker=OLD,
                at_seconds=1.0,
                status="pending",
                previous_row={"label": "Status", "value": "Alive"},
            ),
            LoreExtractCache(session_id=session.id, chunk_index=0, extracts=[]),
        ]
    )
    await db.flush()
    sid = session.id
    counts = await rename_person(db, person, OLD, NEW)
    db.expire_all()
    speakers = set(
        await db.scalars(
            select(SessionHighlight.speaker).where(SessionHighlight.session_id == sid)
        )
    )
    assert speakers == {NEW, "Bob"}
    fact = await db.scalar(
        select(FactSuggestion).where(FactSuggestion.session_id == sid)
    )
    assert fact.speaker == NEW
    assert (
        await db.scalar(
            select(LoreExtractCache).where(LoreExtractCache.session_id == sid)
        )
        is None
    )
    assert counts["lore_extract_cache"] == 1


async def test_control_character_in_new_name_is_refused(db):
    person, session, _ = await _seed(db)
    assert await rename_person(db, person, OLD, "Ash\nEvil") == {}


async def test_newline_in_display_name_override_is_422(db, gm_client):
    resp = await gm_client.patch("/api/me", json={"display_name_override": "A\nB"})
    assert resp.status_code == 422
    resp = await gm_client.patch("/api/me", json={"display_name_override": "A\tB"})
    assert resp.status_code == 422


async def test_display_name_override_whitespace_is_collapsed(db, gm_client):
    resp = await gm_client.patch(
        "/api/me", json={"display_name_override": "  Ann   Lee "}
    )
    assert resp.status_code == 200
    assert resp.json()["display_name_override"] == "Ann Lee"


def test_provider_name_is_sanitised():
    from app.routers.auth import _provider_name

    assert _provider_name({"name": "Ann\r\n  Lee\x00"}, "sub") == "Ann Lee"
    assert _provider_name({"name": "\n"}, "sub") == "sub"


async def test_failed_rename_changes_nothing_and_names_no_one(
    db, gm_client, gm_user, monkeypatch
):
    from app.services import person_rename

    async def boom(*_a, **_k):
        raise RuntimeError(f"parameters: {OLD} {NEW}")

    rolled_back = []

    async def fake_rollback():
        rolled_back.append(True)

    monkeypatch.setattr(person_rename, "rename_person", boom)
    monkeypatch.setattr(db, "rollback", fake_rollback)
    resp = await gm_client.patch("/api/me", json={"display_name_override": "Robert"})
    assert resp.status_code == 500
    assert rolled_back
    detail = resp.json()["detail"]
    assert OLD not in detail and "Robert" not in detail
    assert "so it changed nothing" in detail
