"""Whose voice a transcript label was, for erasing one member (#118, #1581).

A label ("Alex", "Thoradin", "GM") is only a name, and an erase cannot be
undone, so a name alone may never decide that words are the erased member's
when there is any sign it was somebody else's. The signs are read from the
transcript rows, which know the track each line came from: this module turns
them into one answer per session, and everything an erase matches by name
(a hand-edited transcript, its stored versions, a room recording's put-aside
lines, quote highlights, the note a later run reads) asks here.

Within one session the rows settle it: a label only the member spoke under is
theirs, a label somebody else spoke under is not. Where a session has no rows
that say, a label is theirs only if nothing in the whole campaign says it is
shared.
"""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.speaker_service import GM_LABEL, GUEST_OWNER_ID


def normal(label: str | None) -> str:
    """A label as a person comparing two names would read it."""
    return (label or "").strip().casefold()


def spoken_names(user, characters) -> set[str]:
    """Every name a person's words may stand under, from what they are called.

    Their account's name, the one they chose for themselves here, each
    character, and the "Alex (Thoradin)" a transcript uses for a player with
    several characters.
    """
    called = {
        name.strip()
        for name in (
            getattr(user, "display_name", None),
            getattr(user, "display_name_override", None),
        )
        if name and name.strip()
    }
    played = {name.strip() for name in characters if name and name.strip()}
    return called | played | {f"{who} ({what})" for who in called for what in played}


@dataclass
class LabelEvidence:
    """Who spoke under which label, in each session of one campaign."""

    # The ids the member's own lines carry: Discord account, user id (what they
    # typed in Foundry), ``room:<user id>`` (a room recording, no Discord).
    member_owners: set[str]
    # The names their account and characters go by.
    names: set[str]
    # The ones another *current* member goes by too (#407).
    ambiguous: set[str]
    # Labels that say nothing about who is speaking, campaign-wide.
    shared: set[str]
    # Owner ids that cannot be this member's, and the lone unknown owner each
    # of their names was heard under, when no Discord link says which account
    # is theirs. That owner is presumed to be them.
    presumed: dict[str, str] = field(default_factory=dict)
    mine: dict[uuid.UUID, set[str]] = field(default_factory=dict)
    others: dict[uuid.UUID, set[str]] = field(default_factory=dict)
    # Every label they are known by or were heard under, as written.
    candidates: set[str] = field(default_factory=set)

    def is_members(self, owner: str | None, label: str | None) -> bool:
        """Whether a line with this owner and label is the member's own."""
        if owner in self.member_owners:
            return True
        key = normal(label)
        return key in self.presumed and self.presumed[key] == (owner or "")

    def usable(self, session_id: uuid.UUID) -> set[str]:
        """The labels that mean this member, and nobody else, in one session."""
        mine = self.mine.get(session_id, set())
        others = self.others.get(session_id, set())
        return {
            label
            for label in self.candidates
            if normal(label) not in others
            and (normal(label) in mine or normal(label) not in self.shared)
        }

    def undecided(self, session_id: uuid.UUID) -> set[str]:
        """The labels that may be this member's in one session, but may not.

        Left out: a label only somebody else spoke under there, unless it is
        one of the member's own names (their words may be under it from an
        account nobody linked).
        """
        mine = self.mine.get(session_id, set())
        others = self.others.get(session_id, set())
        own = {normal(name) for name in self.names}
        return {
            label
            for label in self.candidates - self.usable(session_id)
            if normal(label) in own
            or normal(label) in mine
            or normal(label) not in others
        }


async def _other_peoples_owners(
    db: AsyncSession, owners: set[str], member_user_id: uuid.UUID
) -> dict[str, uuid.UUID | None]:
    """The owner ids known to be somebody other than the member, and who."""
    from app.models.platform_link import PlatformLink, PlatformType

    known: dict[str, uuid.UUID | None] = {}
    for owner in owners:
        if owner == GUEST_OWNER_ID or owner.startswith("voice-"):
            known[owner] = None
            continue
        try:
            who = uuid.UUID(owner.removeprefix("room:"))
        except ValueError:
            continue
        if who != member_user_id:
            known[owner] = who
    rows = await db.execute(
        select(PlatformLink.platform_user_id, PlatformLink.user_id).where(
            PlatformLink.platform == PlatformType.discord,
            PlatformLink.verified_at.is_not(None),
            PlatformLink.user_id != member_user_id,
            PlatformLink.platform_user_id.in_(owners),
        )
    )
    known.update({str(owner): who for owner, who in rows})
    return known


async def _former_members_names(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    member_user_id: uuid.UUID,
    heard: set[uuid.UUID],
) -> set[str]:
    """Names of people who were at this campaign's table and may have left.

    ``_ambiguous_labels`` reads the current members; somebody who has left is
    still a person whose words an erase must not take. Found by what they leave
    behind: an attendance record, or lines in a transcript (*heard*).
    """
    from app.models.session import Session
    from app.models.session_attendance import SessionAttendance
    from app.models.user import User

    attended = (
        select(SessionAttendance.user_id)
        .join(Session, Session.id == SessionAttendance.session_id)
        .where(Session.campaign_id == campaign_id)
    )
    people = await db.execute(
        select(User.display_name, User.display_name_override).where(
            User.id != member_user_id,
            User.id.in_(attended) | User.id.in_(heard),
        )
    )
    return {normal(name) for names in people for name in names if normal(name)}


async def gather(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    member_user_id: uuid.UUID,
    *,
    discord_user_id: str | None,
    names: set[str],
    lines: dict[uuid.UUID, list[tuple[str | None, str | None]]],
) -> LabelEvidence:
    """Read the evidence from every attributed line of a campaign.

    *lines* is ``(track owner id, label)`` for each line, by session. Reads
    only; writes and logs nothing.
    """
    from app.tasks.reminder_tasks import _ambiguous_labels

    member_owners = {str(member_user_id), f"room:{member_user_id}"}
    if discord_user_id:
        member_owners.add(str(discord_user_id))

    owners = {owner or "" for pairs in lines.values() for owner, _ in pairs}
    known = await _other_peoples_owners(db, owners - member_owners, member_user_id)
    learned = {
        label
        for pairs in lines.values()
        for owner, label in pairs
        if owner in member_owners and normal(label)
    }
    candidates = {name for name in names if normal(name)} | learned
    ambiguous = await _ambiguous_labels(db, campaign_id, member_user_id, candidates)
    shared = {normal(GM_LABEL)} | {normal(label) for label in ambiguous}
    shared |= await _former_members_names(
        db, campaign_id, member_user_id, {who for who in known.values() if who}
    )

    evidence = LabelEvidence(
        member_owners=member_owners,
        names=names,
        ambiguous=ambiguous,
        shared=shared,
        candidates=candidates,
    )
    if not discord_user_id:
        # Nothing says which account is theirs, so a name has to. It only can
        # when one unknown account, and nobody known, was heard under it.
        heard: dict[str, set[str]] = {}
        for pairs in lines.values():
            for owner, label in pairs:
                if owner not in member_owners:
                    heard.setdefault(normal(label), set()).add(owner or "")
        for name in {normal(name) for name in names} - shared:
            unknown = heard.get(name, set())
            if len(unknown) == 1 and not unknown & set(known):
                evidence.presumed[name] = next(iter(unknown))

    for session_id, pairs in lines.items():
        for owner, label in pairs:
            whose = (
                evidence.mine if evidence.is_members(owner, label) else evidence.others
            )
            whose.setdefault(session_id, set()).add(normal(label))
    for labels in evidence.others.values():
        shared |= labels
    return evidence
