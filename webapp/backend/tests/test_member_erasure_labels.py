"""A label says who spoke only where nobody else spoke under it (#1581).

The rows know whose track each line came from. Everything an erase matches by
name instead (stored versions, a hand-edited transcript, quotes, the note a
later run reads) must use them: "GM" is whoever ran that session, a character
can pass to another player, and somebody who has left is still a person.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import SessionAttendance
from app.models.session_highlight import HighlightKind, SessionHighlight
from app.models.session_transcript_version import SOURCE_GM_EDIT
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User
from app.services import transcript_versions
from app.services.transcript_assembly import render_transcript_from_rows
from app.tasks.erasure_tasks import (
    count_member_erasure,
    erasure_name_hash,
    run_member_erasure,
)


class Table:
    """One campaign, and the people and sessions a test puts in it."""

    def __init__(self, db):
        self.db = db
        self.tag = uuid.uuid4().hex[:8]
        self.campaign = None

    async def person(self, name, *, linked=True, member=True, character=None):
        user = User(
            oidc_sub=f"{name}-{self.tag}",
            oidc_issuer="http://test-issuer",
            display_name=name,
            email=f"{name}-{self.tag}@test.example".lower(),
        )
        self.db.add(user)
        await self.db.flush()
        if self.campaign is None:
            self.campaign = Campaign(name=f"Labels {self.tag}", owner_id=user.id)
            self.db.add(self.campaign)
            await self.db.flush()
        if member:
            self.db.add(
                CampaignMember(
                    campaign_id=self.campaign.id,
                    user_id=user.id,
                    role=MemberRole.player,
                )
            )
            await self.db.flush()
        if character:
            self.db.add(
                CampaignCharacter(
                    campaign_id=self.campaign.id,
                    user_id=user.id,
                    name=character,
                    is_active=True,
                    position=0,
                )
            )
        if linked:
            self.db.add(
                PlatformLink(
                    user_id=user.id,
                    platform=PlatformType.discord,
                    platform_user_id=self.track(user),
                    verified_at=datetime.now(timezone.utc),
                )
            )
        await self.db.flush()
        return user

    def track(self, user):
        return f"{user.display_name}-track-{self.tag}"

    async def session(self, lines=(), *, transcript=None, quotes=(), version=None):
        """*lines* are ``(owner id, label, text)``; *quotes* ``(speaker, text)``."""
        session = Session(
            campaign_id=self.campaign.id,
            title="Labels",
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.completed,
            created_by=self.campaign.owner_id,
        )
        self.db.add(session)
        await self.db.flush()
        rows = [
            TranscriptSegment(
                session_id=session.id,
                seq=seq,
                track_owner_id=owner,
                speaker_label=label,
                start_seconds=float(seq * 10),
                end_seconds=float(seq * 10) + 1.0,
                text=text,
            )
            for seq, (owner, label, text) in enumerate(lines)
        ]
        self.db.add_all(rows)
        session.transcript = (
            render_transcript_from_rows(rows) if transcript is None else transcript
        )
        for speaker, text in quotes:
            self.db.add(
                SessionHighlight(
                    session_id=session.id,
                    campaign_id=self.campaign.id,
                    kind=HighlightKind.quote,
                    speaker=speaker,
                    text=text,
                )
            )
        await self.db.flush()
        if version is not None:
            await transcript_versions.record(
                self.db, session, source=SOURCE_GM_EDIT, text=version
            )
        return session

    async def versions(self, session):
        return [
            v.text
            for v in await transcript_versions.list_for_session(self.db, session.id)
        ]

    async def quotes(self):
        return sorted(
            await self.db.scalars(
                select(SessionHighlight.text).where(
                    SessionHighlight.campaign_id == self.campaign.id
                )
            )
        )

    async def audit(self):
        return await self.db.scalar(
            select(AuditLog)
            .where(AuditLog.campaign_id == self.campaign.id)
            .order_by(AuditLog.created_at.desc())
        )


async def test_gm_means_whoever_ran_that_session(db):
    """Two people took turns running the game, so both spoke as "GM"."""
    table = Table(db)
    bo = await table.person("Bo")
    ade = await table.person("Ade")
    ades = await table.session(
        [(table.track(ade), "GM", "Ade opens the gate.")],
        quotes=[("GM", "Ade's line")],
    )
    bos_version = "[00:00:00] GM: Bo's first wording.\n[00:00:10] Ade: My turn."
    bos = await table.session(
        [
            (table.track(bo), "GM", "Bo opens the gate."),
            (table.track(ade), "Ade", "My turn."),
        ],
        quotes=[("GM", "Bo's line"), ("Ade", "Ade as a player")],
        version=bos_version,
    )
    # Recorded before lines were kept one by one: nothing says who GM was.
    old = await table.session(transcript="[00:00:00] GM: Long ago.")
    count = await count_member_erasure(db, table.campaign.id, ade.id)

    await run_member_erasure(db, table.campaign.id, ade.id)

    assert ades.transcript == "[00:00:00] GM: [removed]"
    assert "Bo opens the gate." in bos.transcript
    assert "My turn." not in bos.transcript
    for text in await table.versions(bos):
        assert "GM: Bo" in text and "My turn." not in text
    assert old.transcript == "[00:00:00] GM: Long ago."
    assert await table.quotes() == ["Bo's line"]
    assert count["quotes"] == 2
    # A later run of Bo's session must not leave Bo out for being "GM".
    assert erasure_name_hash("GM") not in bos.erasure_notes[-1]["speaker_name_hashes"]
    assert (await table.audit()).context["sessions_to_review"] == 1


async def test_two_people_under_one_label_in_one_session(db):
    """Their own lines go from edited and stored text; the other's stay."""
    table = Table(db)
    bo = await table.person("Bo")
    ade = await table.person("Ade")
    edited = (
        "Edited by hand.\n"
        "[00:00:00] GM: Bo speaks.\n"
        "[00:00:10] GM: Ade speaks.\n"
        "[00:00:20] GM: Somebody, reworded."
    )
    session = await table.session(
        [
            (table.track(bo), "GM", "Bo speaks."),
            (table.track(ade), "GM", "Ade speaks."),
        ],
        transcript=edited,
        quotes=[("GM", "Whose?")],
        version=edited,
    )

    await run_member_erasure(db, table.campaign.id, ade.id)

    for text in [session.transcript, *await table.versions(session)]:
        assert "GM: Bo speaks." in text
        assert "Ade speaks." not in text
        assert "[00:00:10] GM: [removed]" in text
        assert "Somebody, reworded." in text
    assert await table.quotes() == ["Whose?"]
    context = (await table.audit()).context
    assert context["quotes_withheld"] == 1
    assert context["sessions_to_review"] == 1


async def test_an_old_character_name_that_is_another_players_now(db):
    """Learned from the leaver's own rows, so no lookup of their names has it."""
    table = Table(db)
    ade = await table.person("Ade")
    bo = await table.person("Bo", character="Thoradin")
    first = await table.session(
        [(table.track(ade), "Thoradin", "Ade as Thoradin.")],
    )
    later = await table.session(
        transcript="[00:00:00] Thoradin: Bo as Thoradin.",
        quotes=[("Thoradin", "Bo's line")],
    )

    await run_member_erasure(db, table.campaign.id, ade.id)

    assert bo is not None
    assert "[removed]" in first.transcript
    assert later.transcript == "[00:00:00] Thoradin: Bo as Thoradin."
    assert await table.quotes() == ["Bo's line"]


async def test_a_name_a_former_member_had(db):
    """They have left, so the member list no longer has their name."""
    table = Table(db)
    ade = await table.person("Ade", character="Rook")
    rook = await table.person("Rook", member=False, linked=False)
    old = await table.session(transcript="[00:00:00] Rook: Before Ade's time.")
    db.add(SessionAttendance(session_id=old.id, user_id=rook.id, attended=True))
    await db.flush()

    await run_member_erasure(db, table.campaign.id, ade.id)

    assert old.transcript == "[00:00:00] Rook: Before Ade's time."


async def test_a_name_heard_from_another_account_elsewhere_in_the_campaign(db):
    table = Table(db)
    ade = await table.person("Ade", character="Mira")
    await table.session([("999", "Mira", "A guest as Mira.")])
    old = await table.session(transcript="[00:00:00] Mira: Which one?")

    await run_member_erasure(db, table.campaign.id, ade.id)

    assert old.transcript == "[00:00:00] Mira: Which one?"


async def test_an_unlinked_member_is_found_by_name_only_when_one_account_has_it(db):
    table = Table(db)
    bo = await table.person("Bo")
    ade = await table.person("Ade", linked=False, character="Mira")
    sole = await table.session(
        [("777", "Ade", "Surely Ade."), (table.track(bo), "Mira", "Bo as Mira.")]
    )
    two = await table.session(transcript="[00:00:00] Ade: Also Ade.")

    await run_member_erasure(db, table.campaign.id, ade.id)

    assert "Surely Ade." not in sole.transcript
    assert "Bo as Mira." in sole.transcript
    # The one account heard as Ade is taken to be theirs, so the name is too.
    assert two.transcript == "[00:00:00] Ade: [removed]"


async def test_lines_from_another_account_under_their_name_are_said(db):
    table = Table(db)
    ade = await table.person("Ade")
    session = await table.session([("777", "Ade", "From an older account?")])

    result = await run_member_erasure(db, table.campaign.id, ade.id)

    assert "From an older account?" in session.transcript
    assert result["sessions_from_another_account"] == 1
    assert result["left_behind"] is True


async def test_an_unlinked_member_with_two_accounts_under_their_name(db):
    table = Table(db)
    ade = await table.person("Ade", linked=False)
    session = await table.session(
        [("777", "Ade", "One of them."), ("888", "Ade", "The other.")]
    )
    before = session.transcript

    await run_member_erasure(db, table.campaign.id, ade.id)

    assert session.transcript == before


async def test_a_name_only_theirs_still_goes_everywhere(db):
    """The guard is for shared names; it must not stop an ordinary erase."""
    table = Table(db)
    await table.person("Bo")
    ade = await table.person("Ade", character="Mira")
    text = "[00:00:00] Mira: Hello.\n[00:00:10] Bo: Hi."
    session = await table.session(
        transcript=text, quotes=[("Mira", "Ade's line")], version=text
    )

    await run_member_erasure(db, table.campaign.id, ade.id)

    for body in [session.transcript, *await table.versions(session)]:
        assert body == "[00:00:00] Mira: [removed]\n[00:00:10] Bo: Hi."
    assert await table.quotes() == []
    assert (await table.audit()).context["sessions_to_review"] == 0
