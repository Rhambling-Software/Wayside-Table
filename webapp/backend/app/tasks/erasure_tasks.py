"""Erasing one member from a campaign's recordings and transcripts (#118).

The registered names still start with ``app.tasks.reminder_tasks``, where these
jobs used to live (#1669). A job already in the queue refers to them by name.
"""

from dataclasses import dataclass, field
import logging
import re as _re

from app.services import deletion_record, member_erasure
from app.tasks.celery_app import celery_app


logger = logging.getLogger(__name__)


# ── Per-member erasure (#118) ─────────────────────────────────────────────────


# A merged-transcript line is "[HH:MM:SS] <speaker>: <text>" (see
# transcript_assembly.render_transcript_line). We anchor the timestamp skeleton and
# then require the remainder to start with "<label>: " so only whole speaker
# labels match (never a substring of a longer name or of the text).
#
# Since #335 this is the *fallback*, not the primary mechanism: sessions with
# transcript rows are scrubbed by track owner, which cannot miss a speaker
# whose label has since changed. It still runs for sessions recorded before
# rows existed, and for a transcript a GM has hand-edited away from its rows.
#
# The bracket also matches the ``[HH:MM:SS-HH:MM:SS]`` overlap range
# transcript_assembly renders for a line that overlapped a different track (#345) —
# group 1 is kept and re-emitted verbatim either way, so an overlap range
# survives a scrub unchanged.
_TRANSCRIPT_LINE_RE = _re.compile(
    r"^(\[\d{2}:\d{2}:\d{2}(?:-\d{2}:\d{2}:\d{2})?\]) (.*)$"
)
_ERASURE_MARKER = "[removed]"


async def _ambiguous_labels(
    db, campaign_id, member_user_id, labels: set[str]
) -> set[str]:
    """Which of *labels* could just as easily belong to somebody else (#407).

    Speaker labels are display names and character names. Nothing makes them
    unique — two players called Alex are an ordinary situation, not a corner
    case — and a name-matched erasure cannot tell their lines apart. Since the
    scrub is deliberately irreversible, guessing wrong destroys a staying
    member's transcript lines and quotes with nothing to restore from.

    Returns the labels that also belong to *another* current member of the same
    campaign, comparing case-insensitively and ignoring surrounding whitespace
    because that is how a person reading the two names would compare them.
    """
    from sqlalchemy import select as _select

    from app.models.campaign import CampaignMember
    from app.models.user import User
    from app.services.erasure_labels import normal, spoken_names

    if not labels:
        return set()

    wanted = {label.strip().casefold() for label in labels if label and label.strip()}
    if not wanted:
        return set()

    others = list(
        (
            await db.execute(
                _select(CampaignMember, User)
                .join(User, User.id == CampaignMember.user_id)
                .where(
                    CampaignMember.campaign_id == campaign_id,
                    CampaignMember.user_id != member_user_id,
                )
            )
        ).all()
    )

    taken: set[str] = set()
    for other_member, other_user in others:
        taken |= {
            normal(name)
            for name in spoken_names(other_user, other_member.character_names)
        }

    return {
        label
        for label in labels
        if label and label.strip().casefold() in (wanted & taken)
    }


@dataclass
class _SessionScrubPlan:
    """What erasing one member would do to one session's transcript.

    Worked out without changing anything (#778), so the count a GM confirms
    and the erase that follows are the same decision: ``plan_member_erasure``
    builds these, the count endpoint counts them, and ``run_member_erasure``
    applies exactly them.
    """

    session: object
    rows: list
    # Rows whose text becomes the erasure marker.
    redact: list = field(default_factory=list)
    # The blob is re-rendered from the redacted rows (it was a faithful view
    # of them) rather than scrubbed as text.
    rerender: bool = False
    # The scrubbed blob, when the text itself is what changes.
    new_transcript: str | None = None
    text_changed: bool = False
    # The labels that mean this member and nobody else in this session: what
    # its stored versions and put-aside lines may be matched by.
    labels: set = field(default_factory=set)
    # Labels that may be theirs here and may not: never matched, but words left
    # under one are a gap a person has to look at.
    undecided: set = field(default_factory=set)
    # Their own lines as rendered, each with its redacted form. How their words
    # are found under a label somebody else used in the same session.
    lines: dict = field(default_factory=dict)
    # Everybody else's lines as rendered.
    others_lines: set = field(default_factory=set)
    # Lines carry one of their names but came from another track — a Discord
    # account that changed. Not erased; reported by the erase (never by a
    # count, which must not write to the log on every look).
    owner_mismatch: bool = False

    @property
    def changed(self) -> bool:
        return bool(self.redact) or self.text_changed


async def _load_transcript_rows(db, session) -> list:
    from sqlalchemy import select as _select

    from app.models.transcript_segment import TranscriptSegment

    return list(
        (
            await db.execute(
                _select(TranscriptSegment)
                .where(TranscriptSegment.session_id == session.id)
                .order_by(TranscriptSegment.seq)
            )
        )
        .scalars()
        .all()
    )


def _rendered(row, text: str | None = None) -> list[str]:
    """One row as it reads in a transcript: plain, and with an overlap range.

    Both, because a stored version may have been rendered when the lines around
    it were different, and the range depends on those.
    """
    from app.services.transcript_assembly import render_transcript_line

    text = row.text if text is None else text
    return [
        render_transcript_line(row.start_seconds, row.speaker_label, text, end=end)
        for end in (None, row.end_seconds)
    ]


def _plan_session_scrub(session, rows, evidence) -> _SessionScrubPlan:
    """Decide how one session's record of a member is redacted.

    Pure: reads the session and its rows and changes neither.

    Prefers the structured rows (#335), which are attributed by the track the
    audio came from and so cannot miss a renamed speaker, nor take a line of
    somebody with the same name. Falls back to matching rendered lines by label
    for sessions recorded before rows existed, which are never backfilled, and
    for a transcript a GM has edited by hand. *evidence*
    (``erasure_labels.LabelEvidence``) says which labels may be matched (#1581).
    """
    from app.services.transcript_assembly import render_transcript_from_rows
    from app.services.erasure_labels import normal

    mine = [
        row
        for row in rows
        if evidence.is_members(row.track_owner_id, row.speaker_label)
    ]
    others_lines = {
        line
        for row in rows
        if not evidence.is_members(row.track_owner_id, row.speaker_label)
        for line in _rendered(row)
    }
    lines = {
        line: redacted
        for row in mine
        for line, redacted in zip(_rendered(row), _rendered(row, _ERASURE_MARKER))
        if line not in others_lines
    }
    own_names = {normal(name) for name in evidence.names - evidence.ambiguous}
    plan = _SessionScrubPlan(
        session=session,
        rows=rows,
        # The timings of each word spell the words out too (#1583).
        redact=[row for row in mine if row.text != _ERASURE_MARKER or row.words],
        labels=evidence.usable(session.id),
        undecided=evidence.undecided(session.id),
        lines=lines,
        others_lines=others_lines,
        # Nothing here came from their track. Usually they simply were not in
        # this session, but a row carrying one of their names may mean the
        # audio was captured under a different Discord account, and erasing by
        # owner would silently miss it. Surface that instead of guessing:
        # matching the label anyway could destroy a different member's lines.
        owner_mismatch=bool(rows)
        and not mine
        and bool({normal(row.speaker_label) for row in rows} & own_names),
    )

    # Whether the blob is still a faithful view of the rows, or the GM has
    # edited it by hand since. Decided before anything is redacted.
    if rows and session.transcript == render_transcript_from_rows(rows):
        plan.rerender = bool(plan.redact)
        return plan

    # No rows, or edited by hand since: re-rendering would throw the edits
    # away, so the text they have instead is what gets scrubbed.
    plan.new_transcript, plan.text_changed = _scrub_transcript_for_labels(
        session.transcript, plan.labels, plan.lines
    )
    return plan


def _apply_session_scrub(plan: _SessionScrubPlan) -> None:
    """Carry out one planned scrub. Changes rows and the blob; nothing else."""
    from app.services.transcript_assembly import render_transcript_from_rows

    for row in plan.redact:
        row.text = _ERASURE_MARKER
        row.words = None
    if plan.rerender:
        plan.session.transcript = render_transcript_from_rows(plan.rows)
    elif plan.text_changed:
        plan.session.transcript = plan.new_transcript


#: The context the erasure name hash is keyed under (#1491).
_ERASURE_NAME_CONTEXT = b"qb-erasure-name"


def erasure_name_hash(name: str) -> str:
    """A keyed hash of one name, for an erasure note to recognise it by (#1491).

    A real person's name is never saved (#1377), least of all in the record of
    their erasure, and a re-run only has to recognise a name, not read it. The
    name is normalised (trimmed, inner whitespace collapsed, casefolded) and
    HMAC-SHA256'd under a key derived from ``SECRET_KEY`` and a fixed context.
    Rotating ``SECRET_KEY`` makes older hashes stop matching; notes then fall
    back to the member's Discord id, which is kept as well. Handling a rotation
    is out of scope.
    """
    import hashlib
    import hmac

    from app.config import settings

    key = hmac.new(
        settings.secret_key.encode(), _ERASURE_NAME_CONTEXT, hashlib.sha256
    ).digest()
    normal = " ".join(str(name).split()).casefold()
    return hmac.new(key, normal.encode(), hashlib.sha256).hexdigest()


async def _erased_speakers(db, session) -> tuple[set[str], set[str], set[str]]:
    """Who was erased from *session*: their track owners, the keyed hashes of
    their names (#1491), and the hashes that only count for a track whose
    account nobody has linked.

    From the session's erasure notes (#118). A note written since #1491 carries
    the member's Discord id and the hashes of every name they spoke under, as
    they were at the erase, so it holds after the member has left. An older
    note has only their user id: the id is looked up, and their names are used
    (hashed here, never stored) only when no verified Discord link names their
    track, less any another member of the campaign shares (#407), so a name
    never leaves out someone else's track.
    """
    import uuid

    from sqlalchemy import select as _select

    from app.models.campaign import CampaignMember
    from app.models.platform_link import PlatformLink, PlatformType
    from app.models.user import User
    from app.services.erasure_labels import spoken_names

    owners: set[str] = set()
    hashes: set[str] = set()
    unlinked_hashes: set[str] = set()
    # getattr: the pipeline's test seams drive it with a stand-in row.
    for note in getattr(session, "erasure_notes", None) or []:
        if not isinstance(note, dict):
            continue
        if note.get("discord_user_id"):
            owners.add(str(note["discord_user_id"]))
            owners.update(str(x) for x in note.get("earlier_discord_user_ids") or [])
            # The account settles whose track it is, where the track's account
            # is somebody's: a character can pass to another player, and their
            # track must not be left out for it (#1581). One nobody has linked
            # may be this member's other account.
            unlinked_hashes.update(
                str(x) for x in note.get("speaker_name_hashes") or [] if x
            )
        elif isinstance(note.get("speaker_name_hashes"), list):
            hashes.update(str(x) for x in note["speaker_name_hashes"] if x)
        member_id = note.get("member_user_id")
        # A note written since #1491 already says all of it.
        if not member_id or "speaker_name_hashes" in note or "discord_user_id" in note:
            continue
        try:
            member_uuid = uuid.UUID(str(member_id))
        except ValueError:
            continue
        linked = (
            await db.scalars(
                _select(PlatformLink.platform_user_id).where(
                    PlatformLink.user_id == member_uuid,
                    PlatformLink.platform == PlatformType.discord,
                    PlatformLink.verified_at.is_not(None),
                )
            )
        ).all()
        owners.update(str(x) for x in linked)
        if linked:
            continue
        member = await db.scalar(
            _select(CampaignMember).where(
                CampaignMember.campaign_id == session.campaign_id,
                CampaignMember.user_id == member_uuid,
            )
        )
        names = spoken_names(
            await db.get(User, member_uuid),
            member.character_names if member is not None else (),
        )
        names -= await _ambiguous_labels(db, session.campaign_id, member_uuid, names)
        hashes |= {erasure_name_hash(n) for n in names}
    return owners, hashes, unlinked_hashes


def _is_erased(
    identity,
    owners: set[str],
    name_hashes: set[str],
    unlinked_hashes: set[str] = frozenset(),
) -> bool:
    """Whether a track's speaker is an erased member: by the account that owns
    the track, or by a name they were known under, compared by its keyed hash
    (the speaker legend's label, and the display and character names from
    ``speakers.json`` and the campaign)."""
    if identity is None:
        return False
    if identity.owner_id in owners:
        return True
    names = {identity.label, identity.display_name, identity.character_name}
    names.update(identity.characters or ())
    if identity.role == "unknown":
        name_hashes = name_hashes | unlinked_hashes
    return bool(name_hashes & {erasure_name_hash(n) for n in names if n})


async def _without_erased_quotes(db, session, highlights, segments, identities):
    """*highlights* less the quotes of anyone erased from *session* (#1582).

    Under whatever name each spoke in it: the label of a line or a track that
    is theirs, or a name the note recognises.
    """
    from app.services.erasure_labels import normal

    owners, hashes, unlinked = await _erased_speakers(db, session)
    # A room recording's voices are owned by the member, not a Discord account.
    for note in getattr(session, "erasure_notes", None) or []:
        if isinstance(note, dict) and note.get("member_user_id"):
            owners |= {note["member_user_id"], f"room:{note['member_user_id']}"}
    if not (owners or hashes or unlinked):
        return highlights
    names = {
        seg.get("speaker")
        for seg in segments
        if str(seg.get("track_owner_id") or "") in owners
    }
    for identity in identities:
        if _is_erased(identity, owners, hashes, unlinked):
            names |= {
                identity.label,
                identity.display_name,
                identity.character_name,
                *(identity.characters or ()),
            }
    names = {normal(name) for name in names if name}
    return [
        h
        for h in highlights
        if h["kind"] != "quote"
        or not h.get("speaker")
        or (
            normal(h["speaker"]) not in names
            and erasure_name_hash(h["speaker"]) not in hashes
        )
    ]


def _has_undecided_lines(text: str | None, scrub: _SessionScrubPlan) -> bool:
    """Whether *text* holds words that may be the member's and won't be erased.

    True when a line stands under a name they share with somebody and no
    transcript row says whose it is. Those are left for a person to look at.
    """
    if not text or not scrub.undecided:
        return False
    for line in text.split("\n"):
        m = _TRANSCRIPT_LINE_RE.match(line)
        if not m or line in scrub.others_lines or line in scrub.lines:
            continue
        for label in scrub.undecided:
            if (
                m.group(2).startswith(f"{label}: ")
                and m.group(2) != f"{label}: {_ERASURE_MARKER}"
            ):
                return True
    return False


def _scrub_transcript_for_labels(
    transcript: str | None, labels: set[str], lines: dict[str, str] | None = None
) -> tuple[str | None, bool]:
    """Redact every transcript line spoken by one of *labels*.

    For each line matching ``[HH:MM:SS] <label>: <text>`` where ``<label>`` is in
    *labels*, the ``<text>`` is replaced with ``[removed]`` while the
    ``[HH:MM:SS] <label>:`` prefix is preserved so the timeline stays readable.
    Lines for other speakers, and lines already redacted, are left byte-for-byte
    unchanged. *lines* maps whole lines known to be theirs to the redacted form,
    for a label that is not theirs alone (#1581).

    A line with no timestamp under one of theirs is the rest of what they said,
    where a GM broke it into paragraphs by hand, so it goes too (#1583).
    Returns ``(new_transcript, changed)``.
    """
    lines = lines or {}
    if not transcript or not (labels or lines):
        return transcript, False

    redacted = set(lines.values())
    theirs = False
    out_lines: list[str] = []
    for line in transcript.split("\n"):
        m = _TRANSCRIPT_LINE_RE.match(line)
        if m is None:
            if not (theirs and line.strip()):
                out_lines.append(line)
            continue
        new_line = lines.get(line, line)
        theirs = line in lines or line in redacted
        if not theirs:
            ts, rest = m.group(1), m.group(2)
            for label in labels:
                if rest.startswith(f"{label}: "):
                    new_line = f"{ts} {label}: {_ERASURE_MARKER}"
                    theirs = True
                    break
        out_lines.append(new_line)

    new_transcript = "\n".join(out_lines)
    changed = new_transcript != transcript

    return new_transcript, changed


@celery_app.task(
    name="app.tasks.reminder_tasks.erase_member_recordings",
    bind=True,
    max_retries=4,
    default_retry_delay=60,
)
def erase_member_recordings(
    self,
    campaign_id: str,
    member_user_id: str,
    # Accepted-but-ignored (D94, #797): a rolling deploy can leave a task queued
    # by the old router, which still serialises this positional argument. It
    # must stay in this position so an in-flight message unpickles cleanly;
    # nothing in this task reads it any more.
    regenerate_summaries: bool = False,
    actor_id: str | None = None,
    # The member's linked Foundry actor ids, read when the erase was asked for
    # (#1382): removing the member right after would delete their characters,
    # and with them the only way to find what they typed.
    foundry_actor_ids: list[str] | None = None,
    # And their linked Foundry user ids (#1427, D368), for the same reason.
    foundry_user_ids: list[str] | None = None,
    # And the names they spoke under and their Discord account (#1582). Gone
    # with the membership, or with the account.
    speaker_names: list[str] | None = None,
    discord_user_id: str | None = None,
) -> None:
    """Scrub a member's contributions from a campaign's recorded material.

    Enqueued by ``POST /campaigns/{id}/members/{member_id}/erase-recordings``.
    Opens its own session and delegates to :func:`run_member_erasure`, the
    testable core. Tried again if it fails; whoever asked is told how it ended,
    either way (#1582).
    """
    import asyncio
    import uuid as _uuid

    from app.database import task_session

    async def _run() -> None:
        async with task_session() as db:
            result = await run_member_erasure(
                db,
                _uuid.UUID(campaign_id),
                _uuid.UUID(member_user_id),
                actor_id=_uuid.UUID(actor_id) if actor_id else None,
                foundry_actor_ids=foundry_actor_ids,
                foundry_user_ids=foundry_user_ids,
                speaker_names=speaker_names,
                discord_user_id=discord_user_id,
            )
            await deletion_record.note(
                deletion_record.RECORDINGS,
                campaign_id=_uuid.UUID(campaign_id),
                user_id=_uuid.UUID(member_user_id),
                foundry_actor_ids=foundry_actor_ids,
                foundry_user_ids=foundry_user_ids,
                discord_user_id=discord_user_id,
            )
            await _tell(db, complete=not result["left_behind"])

    async def _tell(db, *, complete: bool) -> None:
        if actor_id:
            await member_erasure.tell_requester(
                db,
                campaign_id=_uuid.UUID(campaign_id),
                member_user_id=_uuid.UUID(member_user_id),
                requester_id=_uuid.UUID(actor_id),
                complete=complete,
            )

    async def _gave_up() -> None:
        from app.services import audit_service

        async with task_session() as db:
            await audit_service.log_event(
                db,
                event="member.recordings_erase_failed",
                description=(
                    f"Recordings could not be erased for member {member_user_id} "
                    f"in campaign {campaign_id}"
                ),
                actor_id=_uuid.UUID(actor_id) if actor_id else None,
                campaign_id=_uuid.UUID(campaign_id),
                target_type="user",
                target_id=member_user_id,
            )
            await db.commit()
            await _tell(db, complete=False)

    try:
        asyncio.run(_run())
    except Exception as exc:
        # The type only: a database error can quote what it was writing.
        logger.error("erase_member_recordings failed: %s", type(exc).__name__)
        if self.request.retries < self.max_retries:
            raise self.retry(
                exc=exc,
                countdown=self.default_retry_delay * (2**self.request.retries),
            )
        asyncio.run(_gave_up())
        raise


async def run_member_erasure(
    db,
    campaign_id,
    member_user_id,
    actor_id=None,
    foundry_actor_ids=None,
    foundry_user_ids=None,
    speaker_names=None,
    discord_user_id=None,
) -> dict:
    """Erase a member's contributions from a campaign's sessions.

    Split out from the Celery wrapper so tests can drive it against the per-test
    transactional session. Idempotent: a repeat run finds already-redacted lines,
    already-deleted WAVs/quotes/cache and makes no further change — and, when
    nothing changed, writes **no** audit entry. Never raises on a missing
    file/dir and never logs transcript or quote text.

    One at a time in a campaign, and never while a recording's transcript is
    being saved (:func:`app.services.member_erasure.lock`, #1582). The words go
    first, in one commit; then the files; then the notes and the audit entry
    say which files really went.

    Returns a counts dict:
    ``{sessions_scrubbed, wavs_deleted, wavs_not_deleted,
    nicknames_not_removed, cache_rows,
    quotes_deleted, quotes_withheld, sessions_to_review,
    sessions_from_another_account, recordings_not_ready,
    transcript_versions_scrubbed, changed, left_behind}`` (and the Foundry chat
    counts). ``left_behind`` is whether anything that is or may be theirs is
    still there.
    """
    import logging
    from datetime import datetime as _dt, timezone as _tz

    from sqlalchemy import delete as _delete

    from app.models.lore_extract_cache import LoreExtractCache
    from app.models.session_highlight import SessionHighlight
    from app.services import audit_service

    logger = logging.getLogger(__name__)
    await member_erasure.lock(db, campaign_id)

    # ── 1–3. Decide what goes: one plan, shared with the count (#778) ─────────
    # `plan_member_erasure` changes nothing; this applies exactly what it
    # decided. The count a GM reads in the confirmation is the same plan, so
    # "Ade's audio from 11 sessions" is this erase's own selection and cannot
    # drift from it.
    plan = await plan_member_erasure(
        db,
        campaign_id,
        member_user_id,
        names=speaker_names,
        discord_user_id=discord_user_id,
    )
    ambiguous = plan.ambiguous

    if ambiguous:
        logger.warning(
            "erase_member_recordings: %d label(s) for member %s are shared with "
            "another member of campaign %s and will not be used to match "
            "content: %s. Anything attributable by track owner is still erased "
            "exactly; the rest needs a human.",
            len(ambiguous),
            member_user_id,
            campaign_id,
            sorted(ambiguous),
        )

    scrubbed_ids: set = set()
    affected_ids: set = set()

    # ── 2. Transcript scrub (by track owner, falling back to labels) ──────────
    for scrub in plan.scrubs:
        if scrub.owner_mismatch:
            logger.warning(
                "erase_member_recordings: session %s has lines labelled for this "
                "member but owned by a different track; not erased by owner. "
                "Check whether their Discord account changed.",
                scrub.session.id,
            )
        if scrub.changed:
            _apply_session_scrub(scrub)
            # A suggestion quoting the erased lines goes with them (#1280).
            from app.services import fact_suggestions as _facts

            # Exactly the lines the scrub redacted, by whatever identity it
            # matched them (track owner or name): their ``seq``.
            await _facts.forget_speakers(
                db, scrub.session.id, seqs={r.seq for r in scrub.redact}
            )
            scrub.session.transcript_updated_at = _dt.now(_tz.utc)
            scrubbed_ids.add(scrub.session.id)
            affected_ids.add(scrub.session.id)

    # ── 2-room. A room recording's voices (#1541) ─────────────────────────────
    # What a "noise" voice put aside, and the clips of the member's voices.
    from app.services import room_recording as _room

    redacted_voices: dict = {}
    for scrub in plan.scrubs:
        redacted_voices[scrub.session.id] = {
            r.voice_number for r in scrub.redact if r.voice_number is not None
        }
    room_owners = {str(member_user_id), f"room:{member_user_id}"}
    if plan.discord_user_id:
        room_owners.add(str(plan.discord_user_id))
    for scrub in plan.scrubs:
        session = scrub.session
        if session.recording_source != "room":
            continue
        if await _room.scrub_voices(
            db,
            session.id,
            member_user_id=member_user_id,
            owners=room_owners,
            labels=scrub.labels,
            voice_numbers=redacted_voices.get(session.id, set()),
            marker=_ERASURE_MARKER,
        ):
            affected_ids.add(session.id)

    # ── 2a. Every stored version of every transcript (#1491, D94) ─────────────
    # A version is a whole earlier text, so one left alone would bring the
    # erased words back the moment a GM put it back. Scrubbed in place, in
    # every session (not only those whose current text changed: a GM may have
    # edited them out of the transcript and left them in a version), by the same
    # labels and lines as a hand-edited transcript. Then a session whose
    # transcript changed records it as an ``erasure`` version, unless the newest
    # version, scrubbed, already reads exactly that.
    from app.models.session_transcript_version import (
        SOURCE_ERASURE as _SOURCE_ERASURE,
    )
    from app.services import transcript_versions as _transcript_versions

    versions_scrubbed = 0
    # Sessions where words are left under a name shared with somebody, and
    # nothing says whose they are (#1581).
    review_ids: set = set()
    for scrub in plan.scrubs:
        in_versions = await _transcript_versions.scrub(
            db, scrub.session.id, scrub.labels, scrub.lines
        )
        if in_versions:
            versions_scrubbed += in_versions
            affected_ids.add(scrub.session.id)
        texts = [scrub.session.transcript] + [
            v.text
            for v in await _transcript_versions.list_for_session(db, scrub.session.id)
        ]
        if any(_has_undecided_lines(text, scrub) for text in texts):
            review_ids.add(scrub.session.id)
        if scrub.session.id in scrubbed_ids:
            newest = await _transcript_versions.showing(db, scrub.session.id)
            if newest is None or newest.text != (scrub.session.transcript or ""):
                await _transcript_versions.record(
                    db, scrub.session, source=_SOURCE_ERASURE
                )

    # ── 2b. What they typed in Foundry (#1382) ────────────────────────────────
    # The text of their chat events goes (their lines, any audience), found by
    # the Foundry actors their characters are linked to. Rolls are game data and
    # stay.
    chat_sessions = await _erase_foundry_chat(
        db, campaign_id, member_user_id, foundry_actor_ids, foundry_user_ids
    )
    chat_cleared = sum(chat_sessions.values())
    affected_ids |= set(chat_sessions)
    # Lines by a Foundry user who might be this member (an actor with two
    # owners) but cannot be told apart from another person: withheld, like the
    # quotes of an ambiguous name (#407), and counted for a human to review.
    chat_withheld = await _count_withheld_foundry_chat(
        db, campaign_id, member_user_id, foundry_actor_ids
    )

    # ── 3. Audio: the member's own track in any session dir, and the whole of
    # a room recording they're in (#1541). Found now, deleted after the commit.
    files = {session_id: [wav] for session_id, wav in plan.wavs.items()}
    for session_id, found in plan.room_files.items():
        files.setdefault(session_id, []).extend(found)

    # ── 4. Pipeline cache purge for scrubbed sessions ─────────────────────────
    cache_rows = 0
    if scrubbed_ids:
        res = await db.execute(
            _delete(LoreExtractCache).where(
                LoreExtractCache.session_id.in_(scrubbed_ids)
            )
        )
        cache_rows = res.rowcount or 0

    # ── 5. Delete the member's attributed quote highlights ────────────────────
    # A highlight records only a speaker *name* and its session, so a name
    # somebody else shares is genuinely undecidable here (#407). Those are
    # withheld rather than deleted: erasing a quote that might be the staying
    # member's is the irreversible mistake, and an un-erased quote is a gap
    # someone can still close by hand. The plan decided which is which.
    quotes_deleted = 0
    if plan.quote_ids:
        res = await db.execute(
            _delete(SessionHighlight).where(SessionHighlight.id.in_(plan.quote_ids))
        )
        quotes_deleted = res.rowcount or 0

    quotes_withheld = plan.quotes_withheld
    if quotes_withheld or review_ids:
        logger.warning(
            "erase_member_recordings: in campaign %s, %d quote highlight(s) and the "
            "transcripts of %d session(s) carry a name this member shares with "
            "somebody else and were NOT erased. Review them by hand: %s",
            campaign_id,
            quotes_withheld,
            len(review_ids),
            sorted(str(session_id) for session_id in review_ids),
        )

    changed_anything = (
        bool(affected_ids)
        or bool(files)
        or bool(plan.speaker_files)
        or quotes_deleted > 0
        or cache_rows > 0
        or chat_cleared > 0
        or versions_scrubbed > 0
    )

    # ── 6. The erasure note on each session it touches ────────────────────────
    # A session whose audio is about to go, or is still to be transcribed, has
    # a note without words until something is really taken out of it (#1582).
    erased_at = _dt.now(_tz.utc)

    def _note(scrub, *, removed: bool) -> None:
        member_erasure.add_note(
            scrub.session,
            member_user_id=member_user_id,
            erased_at=erased_at,
            discord_user_id=plan.discord_user_id,
            # Only the names that are theirs alone in this session (#1581).
            name_hashes=[erasure_name_hash(name) for name in scrub.labels],
            removed=removed,
        )

    for scrub in plan.scrubs:
        session_id = scrub.session.id
        if session_id in affected_ids:
            _note(scrub, removed=True)
        elif (
            session_id in files
            or session_id in plan.speaker_files
            or session_id in plan.pending_session_ids
        ):
            _note(scrub, removed=False)

    counts = {
        "sessions_scrubbed": len(scrubbed_ids),
        "wavs_deleted": 0,
        # Until they are gone, they are not (#1582).
        "wavs_not_deleted": sum(len(found) for found in files.values()),
        "nicknames_not_removed": len(plan.speaker_files),
        "cache_rows": cache_rows,
        "quotes_deleted": quotes_deleted,
        "foundry_chat_cleared": chat_cleared,
        "foundry_chat_withheld": chat_withheld,
        "transcript_versions_scrubbed": versions_scrubbed,
        # What could not be decided, so the erasure record says plainly that it
        # is incomplete rather than implying it finished (#407).
        "quotes_withheld": quotes_withheld,
        "sessions_to_review": len(review_ids),
        # Lines under their name from an account that isn't the one linked now.
        "sessions_from_another_account": sum(s.owner_mismatch for s in plan.scrubs),
        "recordings_not_ready": member_erasure.capture_tracks_left(
            plan.sessions,
            plan.pending_session_ids,
            member_user_id=member_user_id,
            account=plan.discord_user_id,
            others=await member_erasure.accounts_of_others(db, member_user_id),
        ),
    }

    def _left_behind() -> bool:
        return any(
            counts[key]
            for key in (
                "wavs_not_deleted",
                "nicknames_not_removed",
                "quotes_withheld",
                "sessions_to_review",
                "foundry_chat_withheld",
                "sessions_from_another_account",
                "recordings_not_ready",
            )
        )

    # ── 7. One audit entry, when something changed or something is left ───────
    # Whoever asked is sent to the audit log for what is left (#1582).
    entry = None
    if changed_anything or _left_behind():
        entry = await audit_service.log_event(
            db,
            event="member.recordings_erased",
            description=(
                f"Recordings {'scrubbed' if changed_anything else 'not erased'} "
                f"for member {member_user_id} in campaign {campaign_id}"
            ),
            actor_id=actor_id,
            campaign_id=campaign_id,
            target_type="user",
            target_id=str(member_user_id),
            context={**counts, "ambiguous_labels": sorted(ambiguous)},
        )
    else:
        logger.info(
            "erase_member_recordings: nothing to erase for member %s in campaign %s",
            member_user_id,
            campaign_id,
        )
    await db.commit()

    # ── 8. The files, once the words are gone for certain ─────────────────────
    # Deleted before the commit, a failure would leave the words and a record
    # of nothing. A file that will not go is said, not passed over (#1582).
    if files or plan.speaker_files:
        from app.services import audio_files as _audio_files

        cleared: set = set()
        counts["wavs_not_deleted"] = 0
        counts["nicknames_not_removed"] = sum(
            not member_erasure.forget_recorded_name(folder, str(plan.discord_user_id))
            for folder in plan.speaker_files.values()
        )
        for session_id, found in files.items():
            went, stayed = member_erasure.delete_files(found)
            counts["wavs_deleted"] += went
            counts["wavs_not_deleted"] += stayed
            if went:
                cleared.add(session_id)
        await member_erasure.lock(db, campaign_id)
        for scrub in plan.scrubs:
            if scrub.session.id in cleared:
                await db.refresh(scrub.session)
                _note(scrub, removed=True)
                if scrub.session.id in plan.room_files:
                    _audio_files.settle_erased_room(scrub.session)
        entry.context = {**counts, "ambiguous_labels": sorted(ambiguous)}
        await db.commit()

    return {
        **counts,
        "changed": changed_anything,
        "left_behind": _left_behind(),
    }


@dataclass
class MemberErasurePlan:
    """Everything erasing one member from one campaign would remove (#778).

    Built by :func:`plan_member_erasure` without changing anything. The erase
    applies it; ``GET …/members/{id}/recordings`` counts it. Two readers of
    one decision, so the number in the confirmation is the erase's own.
    """

    sessions: list
    ambiguous: set
    scrubs: list  # _SessionScrubPlan, one per session, in session order
    # session id → that session's WAV of this member, present on disk.
    wavs: dict
    # The quote highlights that go, and how many carry a name of theirs that
    # may be somebody else's, so stay (#407).
    quote_ids: list
    quotes_withheld: int
    # The member's verified Discord id, which names their audio track; None
    # without a verified link. Kept on the erasure note so a later run of the
    # recording can leave their track out (#1491).
    discord_user_id: str | None = None
    # Sessions with a recording still to be transcribed, which must leave them
    # out when it is (#1582).
    pending_session_ids: set = field(default_factory=set)
    # session id → every audio file of a room recording they are in. It is one
    # mixed track, so all of it goes, everybody's voices included (#1541).
    room_files: dict = field(default_factory=dict)
    # session id → the folder whose speakers.json has their server nickname.
    speaker_files: dict = field(default_factory=dict)

    @property
    def transcript_session_ids(self) -> set:
        return {s.session.id for s in self.scrubs if s.changed}

    @property
    def affected_session_ids(self) -> set:
        return (
            self.transcript_session_ids
            | set(self.wavs)
            | set(self.room_files)
            | set(self.speaker_files)
        )


async def member_speaker_identity(
    db, campaign_id, member_user_id
) -> tuple[set[str], str | None]:
    """The names a member's words are under in a campaign, and their verified
    Discord id.

    Every character they ever ran, not just the active one (#330). A player who
    swapped characters mid-campaign appears in older transcripts under the old
    name, and erasing only the current one would leave those lines attributed to
    a person who asked to be removed — the precise failure this routine exists
    to prevent.
    """
    from sqlalchemy import select as _select

    from app.models.campaign import CampaignMember
    from app.models.platform_link import PlatformLink, PlatformType
    from app.models.user import User
    from app.services import erasure_labels

    member = await db.scalar(
        _select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == member_user_id,
        )
    )
    names = erasure_labels.spoken_names(
        await db.get(User, member_user_id),
        member.character_names if member is not None else (),
    )
    discord_user_id = await db.scalar(
        _select(PlatformLink.platform_user_id).where(
            PlatformLink.user_id == member_user_id,
            PlatformLink.platform == PlatformType.discord,
            PlatformLink.verified_at.is_not(None),
        )
    )
    return names, discord_user_id


async def plan_member_erasure(
    db, campaign_id, member_user_id, *, names=None, discord_user_id=None
) -> MemberErasurePlan:
    """Work out what erasing a member would remove, without removing anything.

    Reads the database and checks which WAVs exist on the audio volume; writes
    nothing and logs nothing, so it is safe to call from a GET.

    *names* and *discord_user_id* are what :func:`member_speaker_identity` said
    when the erase was asked for: the member may have been removed, or their
    account deleted, since (#1582).
    """
    from sqlalchemy import select as _select

    from app.models.session import Session
    from app.models.session_highlight import HighlightKind, SessionHighlight
    from app.services.audio_path_service import validate_audio_path

    # ── 1. Resolve the speaker labels this member appears under ────────────────
    # Their Discord id names their track. Without a verified link, now or when
    # the erase was asked for, audio is skipped; the words still go.
    labels, linked = await member_speaker_identity(db, campaign_id, member_user_id)
    labels |= {name for name in names or () if name}
    discord_user_id = linked or discord_user_id

    sessions = list(
        (await db.execute(_select(Session).where(Session.campaign_id == campaign_id)))
        .scalars()
        .all()
    )

    # A bot recording labels a track with the nickname it had in the Discord
    # server that night, which nothing else remembers (#1583).
    # A recording the bot has not handed over yet has no path, but its folder is
    # known (#1582).
    waiting = member_erasure.recordings_not_handed_over(sessions)
    audio_dirs: dict = {}
    speaker_files: dict = {}
    if discord_user_id:
        for session in sessions:
            try:
                audio_dir = validate_audio_path(
                    session.audio_file_path or str(waiting.get(session.id, ""))
                )
            except ValueError:
                continue
            if not audio_dir.is_dir():
                continue
            audio_dirs[session.id] = audio_dir
            nickname = member_erasure.recorded_name(audio_dir, str(discord_user_id))
            if nickname is not None:
                speaker_files[session.id] = audio_dir
            if nickname:
                labels.add(nickname)

    # ── 2. Transcript scrub (by track owner, falling back to labels) ──────────
    # Every row of every session first: whether a label is theirs alone depends
    # on who else was heard under it, in that session and in the campaign
    # (#407, #1581). It also learns what they were called at the time, which a
    # name lookup cannot know, so a nickname from two sessions ago still goes.
    from app.services import erasure_labels, room_recording as _room

    rows_of = {s.id: await _load_transcript_rows(db, s) for s in sessions}
    lines = {
        session_id: [(row.track_owner_id, row.speaker_label) for row in rows]
        for session_id, rows in rows_of.items()
    }
    voices_of: dict = {}
    for session in sessions:
        if session.recording_source == "room":
            voices_of[session.id] = await _room.list_voices(db, session.id)
            # What a "noise" voice put aside is no row, but says who spoke.
            for voice in voices_of[session.id]:
                lines[session.id] += [
                    (item.get("track_owner_id"), item.get("speaker_label"))
                    for item in voice.removed_lines or ()
                ]
    evidence = await erasure_labels.gather(
        db,
        campaign_id,
        member_user_id,
        discord_user_id=discord_user_id,
        names=labels,
        lines=lines,
    )
    scrubs = [
        _plan_session_scrub(session, rows_of[session.id], evidence)
        for session in sessions
    ]

    # ── 3. Audio: the member's per-speaker WAV in any session dir ─────────────
    # Only with a verified Discord link: the WAV is named after the account, so
    # without one there is no file that is theirs to find.
    # Capture tracks are left: the bot may be writing them.
    wavs: dict = {}
    for session_id, audio_dir in audio_dirs.items():
        wav = audio_dir / f"{discord_user_id}.wav"
        if wav.is_file():
            wavs[session_id] = wav

    # A room recording is one mixed track: their voice can't be cut out of it,
    # so the whole recording's audio goes, as their own track would for
    # Discord. The transcript stays, with their lines scrubbed.
    room_files: dict = {}
    for scrub in scrubs:
        session_id = scrub.session.id
        if session_id not in voices_of:
            continue
        if any(row.voice_number is not None for row in scrub.redact) or any(
            voice.user_id == member_user_id for voice in voices_of[session_id]
        ):
            found = _room.room_audio_files(session_id)
            if found:
                room_files[session_id] = found

    # ── 5. The quote highlights that go ───────────────────────────────────────
    # By name and session: under a name that is theirs alone there, and never
    # under one another current member goes by, even where the rows heard only
    # this member: a quote can have been written in by hand (#407).
    quote_ids: list = []
    quotes_withheld = 0
    plans = {scrub.session.id: scrub for scrub in scrubs}
    quotes = await db.execute(
        _select(
            SessionHighlight.id, SessionHighlight.session_id, SessionHighlight.speaker
        ).where(
            SessionHighlight.campaign_id == campaign_id,
            SessionHighlight.kind == HighlightKind.quote,
        )
    )
    # Compared as a person reads them: a quote can be typed in by hand (#1583).
    normal = erasure_labels.normal
    shared = {normal(label) for label in evidence.ambiguous}
    for quote_id, session_id, speaker in quotes:
        scrub = plans.get(session_id)
        if scrub is None or not normal(speaker):
            continue
        theirs = {normal(label) for label in scrub.labels}
        if normal(speaker) in theirs - shared:
            quote_ids.append(quote_id)
        elif normal(speaker) in theirs | {normal(x) for x in scrub.undecided}:
            quotes_withheld += 1

    return MemberErasurePlan(
        sessions=sessions,
        ambiguous=evidence.ambiguous,
        scrubs=scrubs,
        wavs=wavs,
        quote_ids=quote_ids,
        quotes_withheld=quotes_withheld,
        discord_user_id=discord_user_id,
        room_files=room_files,
        speaker_files=speaker_files,
        pending_session_ids=set(waiting)
        | {s.id for s in sessions if member_erasure.awaiting_transcript(s)},
    )


async def member_foundry_actor_ids(db, campaign_id, member_user_id) -> list[str]:
    """The Foundry actor ids of the characters linked to a member in a campaign
    (member sync, #8). Read by the erase endpoint when it queues the task."""
    from sqlalchemy import select as _select

    from app.models.campaign_character import CampaignCharacter

    return sorted(
        {
            str(i)
            for i in (
                await db.execute(
                    _select(CampaignCharacter.foundry_document_id).where(
                        CampaignCharacter.campaign_id == campaign_id,
                        CampaignCharacter.user_id == member_user_id,
                        CampaignCharacter.foundry_document_id.is_not(None),
                    )
                )
            )
            .scalars()
            .all()
            if i
        }
    )


async def _member_foundry_chat(
    db, campaign_id, member_user_id, known_actor_ids=None, known_user_ids=None
) -> list:
    """The conditions that pick out the member's typed Foundry chat that has
    not been cleared yet: what the erase clears, and what the count counts.

    Matched by the actor ids of the characters linked to them in this campaign,
    read now and also as they were when the erase was asked for
    (*known_actor_ids*), so a member removed in between is still found.
    """
    from sqlalchemy import and_, func, literal, or_, true

    from app.models.foundry import FoundryEvent

    actor_ids = set(await member_foundry_actor_ids(db, campaign_id, member_user_id))
    actor_ids |= {str(i) for i in (known_actor_ids or []) if i}
    from app.services import foundry_members

    # Who typed it (D368). Three things find a member's chat:
    #  1. the member stamped on the event when it arrived (``author_member_id``),
    #     which a later relink never moves;
    #  2. for an event with no stamp, an author whose Foundry user is linked to
    #     the member now, or was when the erase was asked for (a user linked to
    #     a DIFFERENT member since is never taken for this one);
    #  3. the speaking actor being one of the member's characters, unless the
    #     author is known to be someone else.
    current = await foundry_members.user_members(db, campaign_id)
    theirs = {u for u, m in current.items() if m == member_user_id}
    theirs |= {
        str(i)
        for i in (known_user_ids or [])
        if i and current.get(str(i)) in (None, member_user_id)
    }
    others = {u for u, m in current.items() if m is not None and m != member_user_id}
    stamped = FoundryEvent.author_member_id == member_user_id
    unstamped = FoundryEvent.author_member_id.is_(None)
    match = stamped
    if theirs:
        match = or_(
            match, and_(unstamped, FoundryEvent.author_user_id.in_(sorted(theirs)))
        )
    if actor_ids:
        by_actor = FoundryEvent.actor_document_id.in_(sorted(actor_ids))
        not_another = or_(
            FoundryEvent.author_user_id.is_(None),
            FoundryEvent.author_user_id.not_in(sorted(others)) if others else true(),
        )
        match = or_(match, and_(by_actor, unstamped, not_another))
    text = func.coalesce(FoundryEvent.data["text"].astext, literal(""))
    return [
        FoundryEvent.campaign_id == campaign_id,
        FoundryEvent.kind == "chat",
        match,
        # What they are called in Foundry goes with what they typed (#1583).
        or_(text != _ERASURE_MARKER, FoundryEvent.user_name.is_not(None)),
    ]


async def _erase_foundry_chat(
    db, campaign_id, member_user_id, known_actor_ids=None, known_user_ids=None
) -> dict:
    """Clear the text of the member's typed Foundry chat, and their Foundry
    name on it (#1382, #1583).

    The summary carries both too, so it is reduced to the character and the
    marker. Returns ``{session_id: events cleared}``; an event already cleared
    is not counted again, so a repeat erase changes nothing.
    """
    import json as _json

    from sqlalchemy import case, cast, func, literal, update as _update
    from sqlalchemy.dialects.postgresql import JSONB

    from app.models.foundry import FoundryEvent

    mine = await _member_foundry_chat(
        db, campaign_id, member_user_id, known_actor_ids, known_user_ids
    )
    cleared = cast(literal(_json.dumps({"text": _ERASURE_MARKER})), JSONB)
    res = await db.execute(
        _update(FoundryEvent)
        .where(*mine)
        .values(
            user_name=None,
            summary=func.coalesce(FoundryEvent.actor_name, literal("Someone"))
            + literal(f": {_ERASURE_MARKER}"),
            data=FoundryEvent.data.op("||")(cleared),
            # The public form carries the same words (D366).
            public_summary=case(
                (FoundryEvent.public_summary.is_(None), None),
                else_=func.coalesce(FoundryEvent.public_actor_name, literal("Someone"))
                + literal(f": {_ERASURE_MARKER}"),
            ),
            public_data=case(
                (FoundryEvent.public_data.is_(None), None),
                else_=FoundryEvent.public_data.op("||")(cleared),
            ),
        )
        .returning(FoundryEvent.session_id)
        .execution_options(synchronize_session=False)
    )
    out: dict = {}
    for (session_id,) in res.all():
        out[session_id] = out.get(session_id, 0) + 1
    return out


async def _count_withheld_foundry_chat(
    db, campaign_id, member_user_id, known_actor_ids=None
) -> int:
    """How many chat lines were left because their author is only a candidate
    for this member (unlinked, owns the member's character along with someone
    else) and they were not spoken as the member's actor. Counts only; no name
    or text is read out."""
    from sqlalchemy import and_, func, literal, not_, select as _select

    from app.models.foundry import FoundryEvent
    from app.services import foundry_members

    candidates = await foundry_members.member_foundry_user_ids(
        db, campaign_id, member_user_id, ambiguous=True
    )
    if not candidates:
        return 0
    actor_ids = set(await member_foundry_actor_ids(db, campaign_id, member_user_id))
    actor_ids |= {str(i) for i in (known_actor_ids or []) if i}
    clauses = [
        FoundryEvent.campaign_id == campaign_id,
        FoundryEvent.kind == "chat",
        FoundryEvent.author_member_id.is_(None),
        FoundryEvent.author_user_id.in_(candidates),
        func.coalesce(FoundryEvent.data["text"].astext, literal("")) != _ERASURE_MARKER,
    ]
    if actor_ids:
        clauses.append(
            not_(
                and_(
                    FoundryEvent.actor_document_id.is_not(None),
                    FoundryEvent.actor_document_id.in_(sorted(actor_ids)),
                )
            )
        )
    return (
        await db.execute(
            _select(func.count()).select_from(FoundryEvent).where(*clauses)
        )
    ).scalar_one()


async def count_member_erasure(db, campaign_id, member_user_id) -> dict:
    """What the erase confirmation says it would do (#778, #1584, CA-203).

    Counted from :func:`plan_member_erasure` — the erase's own selection — so
    the numbers are the erase's, not an estimate beside it. ``sessions`` is
    every session it would change at all, and the other counts split that by
    what goes (one session can be in several). The last four are what it would
    leave: things under a name of theirs that may be somebody else's, for a
    person to look at, and recordings that aren't finished yet.
    """
    from sqlalchemy import func, select as _select

    from app.models.foundry import FoundryEvent
    from app.services import transcript_versions as _versions

    plan = await plan_member_erasure(db, campaign_id, member_user_id)
    transcripts = set(plan.transcript_session_ids)
    review = {s.session.id for s in plan.scrubs if s.owner_mismatch}
    for scrub in plan.scrubs:
        session_id = scrub.session.id
        texts = [v.text for v in await _versions.list_for_session(db, session_id)]
        if any(
            _scrub_transcript_for_labels(text, scrub.labels, scrub.lines)[1]
            for text in texts
        ):
            transcripts.add(session_id)
        if any(
            _has_undecided_lines(text, scrub)
            for text in (scrub.session.transcript, *texts)
        ):
            review.add(session_id)
    chat_rows = await db.execute(
        _select(FoundryEvent.session_id, func.count())
        .where(*await _member_foundry_chat(db, campaign_id, member_user_id))
        .group_by(FoundryEvent.session_id)
    )
    chat = {session_id: found for session_id, found in chat_rows}
    return {
        "sessions": len(plan.affected_session_ids | transcripts | set(chat)),
        "recordings": len(plan.wavs),
        "room_recordings": len(plan.room_files),
        "transcripts": len(transcripts),
        "quotes": len(plan.quote_ids),
        "foundry_chat": sum(chat.values()),
        "quotes_withheld": plan.quotes_withheld,
        "sessions_to_review": len(review),
        "foundry_chat_withheld": await _count_withheld_foundry_chat(
            db, campaign_id, member_user_id
        ),
        "recordings_not_ready": member_erasure.capture_tracks_left(
            plan.sessions,
            plan.pending_session_ids,
            member_user_id=member_user_id,
            account=plan.discord_user_id,
            others=await member_erasure.accounts_of_others(db, member_user_id),
        ),
    }
