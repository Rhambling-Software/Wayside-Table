"""Rewrite a person's old name in session data when they change it (#1377).

Owner rule: real people's names must never be saved. When someone changes their
Wayside Table name, every stored copy of the old one in the data of the sessions
they spoke in becomes the new one, and nothing keeps the old one: the audit row
this writes carries counts and the user id only, and nothing here logs a name.

Three kinds of copy, three rules:

* **Labels** (transcript segment labels, the speaker legend, and the label at the
  head of a transcript line) are rewritten with :func:`rename_label`. A line's
  spoken words are never touched, only the label before them.
* **Prose** (summaries, their versions, beats) has the old name replaced as a
  whole word, case-sensitive. The campaign's story changes only where it holds
  one of those summaries word for word.
* **speakers.json** in a kept audio directory, where the value is the old name.

A session is found by the person's track (the verified Discord ids on their
links, matched to ``transcript_segments.track_owner_id``), or, for a session with no
segment rows (recorded before #335, or imported), by a transcript line label
equal to the old name in a campaign they belong to. A label another track in the
same session also carries is never renamed. Prose is rewritten only where a
label was renamed (evidence they were recorded under the old name) and only
when the old name cannot mean something else in that campaign.

Messages already posted to Discord and emails already sent are not reachable
and keep the old name.
"""

from __future__ import annotations

import json
import re
import uuid

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import CampaignMember
from app.models.campaign_character import CampaignCharacter
from app.models.campaign_storyline import CampaignStoryline
from app.models.fact_suggestion import FactSuggestion
from app.models.lore_entry import LoreEntry, LoreEntryAlias
from app.models.lore_extract_cache import LoreExtractCache
from app.models.session_attendance import SessionAttendance
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import Session
from app.models.session_beat import SessionBeat, SummarisationRun
from app.models.session_highlight import SessionHighlight
from app.models.session_pending_correction import SessionPendingCorrection
from app.models.session_summary_version import SessionSummaryVersion
from app.models.session_transcript_version import SessionTranscriptVersion
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User
from app.name_text import has_control_char

#: The same line shape the pipeline writes and erasure parses.
_LINE_RE = re.compile(r"^(\[\d{2}:\d{2}:\d{2}(?:-\d{2}:\d{2}:\d{2})?\]) (.*)$")


def rename_label(label: str, old: str, new: str) -> str:
    """The label with *old* replaced by *new*, or the label unchanged.

    Handles the forms ``speaker_service`` builds a person's label in: ``old``,
    ``old (Character)``, and either of them followed by the disambiguation
    suffix ``_disambiguate`` adds on a collision, `` (abcd)`` or `` (abcd-2)``
    (the last four characters of the Discord id). Any other label (``GM``, a
    character name, someone else's name) is returned as it came.
    """
    if not old or old == new or not label:
        return label
    if label == old:
        return new
    if label.startswith(f"{old} ("):
        return new + label[len(old) :]
    return label


def _whole_word(old: str) -> re.Pattern[str]:
    return re.compile(r"(?<!\w)" + re.escape(old) + r"(?!\w)")


#: What follows "Will" or "May" when it opens a question or a wish, and hardly
#: ever follows a person's name.
_AFTER_MODAL = re.compile(
    r"\s+(?:the|a|an|i|you|he|she|it|we|they|there"
    r"|his|her|its|our|your|their|my|anyone|everyone|someone)\b",
    re.IGNORECASE,
)
_SENTENCE_START = re.compile(r"(?:^|[.!?:;\n]|[-*•]\s)[\s\"'“”‘’(*_]*$")
_ASKED = re.compile(r"[^.!?\n]*\?")
_MONTHS = frozenset({"April", "May", "June", "August"})
#: A date, and nothing looser: "in May" can be "she believed in May".
_DATE_BEFORE = re.compile(
    r"\b(?:\d{1,2}(?:st|nd|rd|th)\s+of\s+|in\s+(?:early|mid|late)[\s-]+|mid-)$",
    re.IGNORECASE,
)
_DATE_AFTER = re.compile(r"\s+(?:\d{1,2}(?:st|nd|rd|th)|\d{4})\b")


def _is_ordinary_word(text: str, m: re.Match[str]) -> bool:
    """Whether the name at *m* is the word it is spelled like (#1696): "Will the
    party survive?", "the 3rd of May". Only where the words around it settle it;
    in doubt it is the person, whose old name must not be left behind."""
    before, after = text[max(0, m.start() - 40) : m.start()], text[m.end() :]
    word = m.group()
    if (
        word in {"Will", "May"}
        and _AFTER_MODAL.match(after)
        and _SENTENCE_START.search(before)
    ):
        return word == "May" or bool(_ASKED.match(after))
    if word in _MONTHS:
        return bool(_DATE_BEFORE.search(before) or _DATE_AFTER.match(after)) and (
            not after.startswith(("'s", "’s"))
        )
    return False


def rename_in_prose(text: str | None, old: str, new: str) -> str | None:
    """Replace *old* as a whole word, case-sensitive ("Ann" is not in "Anne"),
    except where it is plainly the ordinary word (``_is_ordinary_word``)."""
    if not text or not old or old == new:
        return text
    return _whole_word(old).sub(
        lambda m: m.group() if _is_ordinary_word(text, m) else new, text
    )


def rename_in_transcript(text: str | None, label_map: dict[str, str]) -> str | None:
    """Rewrite the label at the head of each transcript line, never the words."""
    if not text or not label_map:
        return text
    # Longest first so a label that is another's prefix cannot shadow it.
    ordered = sorted(label_map, key=len, reverse=True)
    out: list[str] = []
    for line in text.split("\n"):
        m = _LINE_RE.match(line)
        if m:
            ts, rest = m.group(1), m.group(2)
            for label in ordered:
                if rest.startswith(f"{label}: "):
                    line = f"{ts} {label_map[label]}: {rest[len(label) + 2 :]}"
                    break
        out.append(line)
    return "\n".join(out)


def _rename_audio_speakers(
    audio_file_path: str | None, owner_ids: set[str], old: str, new: str
) -> bool:
    """Rewrite the name in a kept ``speakers.json``. Best effort; never raises."""
    if not audio_file_path:
        return False
    try:
        from app.services.audio_path_service import validate_audio_path

        directory = validate_audio_path(audio_file_path)
        path = directory / "speakers.json"
        if not path.is_file():
            return False
        data = json.loads(path.read_text())
        if not isinstance(data, dict):
            return False
        changed = False
        for owner_id in owner_ids:
            if data.get(owner_id) == old:
                data[owner_id] = new
                changed = True
        if changed:
            path.write_text(json.dumps(data))
        return changed
    except Exception:
        return False


def _transcript_labels(text: str | None, old: str) -> set[str]:
    """Labels at the head of transcript lines that are *old* or ``old (…)``."""
    if not text or old not in text:
        return set()
    label_re = re.compile(re.escape(old) + r"(?: \([^()\n]*\))*(?=: )")
    found: set[str] = set()
    for line in text.split("\n"):
        m = _LINE_RE.match(line)
        if m:
            lm = label_re.match(m.group(2))
            if lm:
                found.add(lm.group(0))
    return found


async def _ambiguous_in_campaign(
    db: AsyncSession, campaign_id: uuid.UUID, old: str
) -> bool:
    """Whether *old* is also a character name, a live lore title or an alias."""
    folded = old.casefold()
    names = (
        await db.scalars(
            select(CampaignCharacter.name).where(
                CampaignCharacter.campaign_id == campaign_id
            )
        )
    ).all()
    if any(n and n.casefold() == folded for n in names):
        return True
    titles = (
        await db.execute(
            select(LoreEntry.title, LoreEntry.player_title).where(
                LoreEntry.campaign_id == campaign_id,
                LoreEntry.deleted_at.is_(None),
            )
        )
    ).all()
    if any(t and t.casefold() == folded for row in titles for t in row):
        return True
    aliases = (
        await db.scalars(
            select(LoreEntryAlias.alias)
            .join(LoreEntry, LoreEntry.id == LoreEntryAlias.lore_entry_id)
            .where(
                LoreEntry.campaign_id == campaign_id,
                LoreEntry.deleted_at.is_(None),
            )
        )
    ).all()
    return any(a and a.casefold() == folded for a in aliases)


async def _someone_elses_name(
    db: AsyncSession, campaign_id: uuid.UUID, user_id: uuid.UUID, old: str
) -> bool:
    """Whether *old* is another member's name or character in the campaign.

    The label fallback has no track to prove whose line is whose, so it must
    not run where the old name could be someone else's: otherwise anyone could
    take another member's name for a moment and then rename "themselves",
    rewriting that member's lines in older sessions.
    """
    folded = old.casefold()
    others = (
        await db.scalars(
            select(User)
            .join(CampaignMember, CampaignMember.user_id == User.id)
            .where(
                CampaignMember.campaign_id == campaign_id,
                CampaignMember.user_id != user_id,
            )
        )
    ).all()
    for other in others:
        for name in (other.effective_display_name, other.display_name):
            if name and name.casefold() == folded:
                return True
    characters = (
        await db.scalars(
            select(CampaignCharacter.name).where(
                CampaignCharacter.campaign_id == campaign_id,
                CampaignCharacter.user_id != user_id,
            )
        )
    ).all()
    return any(n and n.casefold() == folded for n in characters)


async def rename_person(
    db: AsyncSession, user: User, old_name: str, new_name: str
) -> dict[str, int]:
    """Rewrite *old_name* to *new_name* in *user*'s sessions; counts per store.

    Runs in the caller's transaction and does not commit.
    """
    counts: dict[str, int] = {}
    old = (old_name or "").strip()
    new = (new_name or "").strip()
    if not old or not new or old == new or has_control_char(new):
        return counts

    def bump(key: str, n: int = 1) -> None:
        if n:
            counts[key] = counts.get(key, 0) + n

    owner_ids = {
        str(x)
        for x in (
            await db.scalars(
                select(PlatformLink.platform_user_id).where(
                    PlatformLink.user_id == user.id,
                    PlatformLink.platform == PlatformType.discord,
                    PlatformLink.verified_at.is_not(None),
                )
            )
        ).all()
    }

    # Sessions by their track, with the labels each speaker carried there.
    label_maps: dict[uuid.UUID, dict[str, str]] = {}
    other_labels: dict[uuid.UUID, set[str]] = {}
    seg_sessions: set[uuid.UUID] = set()
    if owner_ids:
        mine = (
            await db.execute(
                select(TranscriptSegment.session_id, TranscriptSegment.speaker_label)
                .where(TranscriptSegment.track_owner_id.in_(owner_ids))
                .distinct()
            )
        ).all()
        seg_sessions = {sid for sid, _ in mine}
        if seg_sessions:
            for sid, label in (
                await db.execute(
                    select(
                        TranscriptSegment.session_id, TranscriptSegment.speaker_label
                    )
                    .where(
                        TranscriptSegment.session_id.in_(seg_sessions),
                        TranscriptSegment.track_owner_id.not_in(owner_ids),
                    )
                    .distinct()
                )
            ).all():
                other_labels.setdefault(sid, set()).add(label)
        for sid, label in mine:
            renamed = rename_label(label, old, new)
            # A label another track also carries is not provably theirs.
            if renamed != label and label not in other_labels.get(sid, set()):
                label_maps.setdefault(sid, {})[label] = renamed

    # Sessions with no segment rows: the label fallback, in their campaigns.
    fallback: set[uuid.UUID] = set()
    candidates = (
        await db.execute(
            select(Session.id, Session.transcript, Session.campaign_id)
            .join(CampaignMember, CampaignMember.campaign_id == Session.campaign_id)
            .where(
                CampaignMember.user_id == user.id,
                Session.transcript.contains(old, autoescape=True),
            )
        )
    ).all()
    if candidates:
        have_rows = set(
            (
                await db.scalars(
                    select(TranscriptSegment.session_id)
                    .where(TranscriptSegment.session_id.in_([c[0] for c in candidates]))
                    .distinct()
                )
            ).all()
        )
        # The fallback fails closed: with no track to prove whose line is
        # whose, it needs positive evidence the person was there — a
        # recorded attendance — and refuses where the old name could be
        # someone else's, or where it carries brackets that could be read as
        # another label's suffix. It renames only the bare old name, or the
        # old name with one of the person's own characters in brackets.
        attended = set(
            (
                await db.scalars(
                    select(SessionAttendance.session_id).where(
                        SessionAttendance.user_id == user.id,
                        SessionAttendance.attended.is_(True),
                        SessionAttendance.session_id.in_([c[0] for c in candidates]),
                    )
                )
            ).all()
        )
        # This person's own characters, per campaign: a bracketed label is
        # theirs only with a character of theirs in that same campaign.
        own_characters: dict[uuid.UUID, set[str]] = {}
        for campaign_id_, name in (
            await db.execute(
                select(CampaignCharacter.campaign_id, CampaignCharacter.name).where(
                    CampaignCharacter.user_id == user.id
                )
            )
        ).all():
            if name:
                own_characters.setdefault(campaign_id_, set()).add(name)
        refused: dict[uuid.UUID, bool] = {}
        for sid, text, campaign_id in candidates:
            if sid in have_rows or sid in fallback:
                continue
            if "(" in old or ")" in old or sid not in attended:
                bump("fallback_refused_no_evidence")
                continue
            if campaign_id not in refused:
                refused[campaign_id] = await _someone_elses_name(
                    db, campaign_id, user.id, old
                )
            if refused[campaign_id]:
                bump("fallback_refused_other_member")
                continue
            allowed_labels = {old} | {
                f"{old} ({c})" for c in own_characters.get(campaign_id, set())
            }
            for label in _transcript_labels(text, old) & allowed_labels:
                renamed = rename_label(label, old, new)
                if renamed != label:
                    label_maps.setdefault(sid, {})[label] = renamed
                    fallback.add(sid)

    label_maps = {sid: m for sid, m in label_maps.items() if m}
    if not label_maps:
        return counts
    session_ids = list(label_maps)

    # Segments.
    for session_id, mapping in label_maps.items():
        if session_id not in seg_sessions:
            continue
        for label, renamed in mapping.items():
            result = await db.execute(
                update(TranscriptSegment)
                .where(
                    TranscriptSegment.session_id == session_id,
                    TranscriptSegment.track_owner_id.in_(owner_ids),
                    TranscriptSegment.speaker_label == label,
                )
                .values(speaker_label=renamed)
                .execution_options(synchronize_session=False)
            )
            bump("segments", result.rowcount or 0)

    sessions = {
        s.id: s
        for s in (await db.execute(select(Session).where(Session.id.in_(session_ids))))
        .scalars()
        .all()
    }
    for session in sessions.values():
        new_transcript = rename_in_transcript(
            session.transcript, label_maps[session.id]
        )
        if new_transcript != session.transcript:
            session.transcript = new_transcript
            bump("transcripts")

    # Versions: no new version is recorded for a rename.
    for version in (
        (
            await db.execute(
                select(SessionTranscriptVersion).where(
                    SessionTranscriptVersion.session_id.in_(session_ids)
                )
            )
        )
        .scalars()
        .all()
    ):
        text = rename_in_transcript(version.text, label_maps[version.session_id])
        if text != version.text:
            version.text = text or ""
            bump("transcript_versions")

    # Highlights and fact suggestions carry the speaker label.
    for highlight in (
        (
            await db.execute(
                select(SessionHighlight).where(
                    SessionHighlight.session_id.in_(session_ids)
                )
            )
        )
        .scalars()
        .all()
    ):
        renamed = label_maps[highlight.session_id].get(highlight.speaker or "")
        if renamed:
            highlight.speaker = renamed
            bump("highlights")
    for fact in (
        (
            await db.execute(
                select(FactSuggestion).where(FactSuggestion.session_id.in_(session_ids))
            )
        )
        .scalars()
        .all()
    ):
        mapping = label_maps[fact.session_id]
        touched = False
        if fact.speaker in mapping:
            fact.speaker = mapping[fact.speaker]
            touched = True
        if touched:
            bump("fact_suggestions")

    # The lore extraction cache holds quotes with labels. It is only a cache:
    # the pipeline clears a session's rows before every multi-pass extraction
    # and refills them, so deleting it loses nothing that is not rebuilt.
    result = await db.execute(
        delete(LoreExtractCache)
        .where(LoreExtractCache.session_id.in_(session_ids))
        .execution_options(synchronize_session=False)
    )
    bump("lore_extract_cache", result.rowcount or 0)

    # Summarisation runs: the legend labels, then (below) their prose.
    runs = (
        (
            await db.execute(
                select(SummarisationRun).where(
                    SummarisationRun.session_id.in_(session_ids)
                )
            )
        )
        .scalars()
        .all()
    )
    runs_by_session: dict[uuid.UUID, list[SummarisationRun]] = {}
    for run in runs:
        runs_by_session.setdefault(run.session_id, []).append(run)
        if not run.speaker_legend:
            continue
        legend = []
        touched = False
        for row in run.speaker_legend:
            # Only this person's own legend rows: by Discord id, or, in a
            # fallback session, a row with no owner id at all — never a row
            # that names someone else's account.
            owner = row.get("owner_id") if isinstance(row, dict) else None
            if isinstance(row, dict) and (
                str(owner) in owner_ids or (run.session_id in fallback and not owner)
            ):
                row = dict(row)
                for key in ("label", "display_name"):
                    if isinstance(row.get(key), str):
                        renamed = rename_label(row[key], old, new)
                        if renamed != row[key]:
                            row[key] = renamed
                            touched = True
            legend.append(row)
        if touched:
            run.speaker_legend = legend
            bump("legend_rows")

    # Prose: only where a label was renamed, and only if the old name cannot
    # mean something else in that campaign or session.
    if len(old) >= 2:
        campaign_ambiguous: dict[uuid.UUID, bool] = {}
        folded = old.casefold()
        rewritten: dict[uuid.UUID, dict[str, str]] = {}
        for session in sessions.values():
            if session.campaign_id not in campaign_ambiguous:
                campaign_ambiguous[session.campaign_id] = await _ambiguous_in_campaign(
                    db, session.campaign_id, old
                )
            ambiguous = campaign_ambiguous[session.campaign_id]
            if not ambiguous:
                # Another participant recorded under the same name.
                others = set(other_labels.get(session.id, set()))
                for run in runs_by_session.get(session.id, []):
                    for row in run.speaker_legend or []:
                        if isinstance(row, dict) and str(row.get("owner_id")) not in (
                            owner_ids
                        ):
                            others.update(
                                row[k]
                                for k in ("label", "display_name")
                                if isinstance(row.get(k), str)
                            )
                ambiguous = any(o.casefold() == folded for o in others)
            if ambiguous:
                bump("prose_skipped_ambiguous")
                continue
            passages = await _rename_session_prose(
                db, session, runs_by_session.get(session.id, []), old, new, bump
            )
            rewritten.setdefault(session.campaign_id, {}).update(passages)

        # The story holds each session's summary word for word, perhaps an
        # earlier version of it. Only those
        # passages change: the rest may be about sessions this person wasn't in,
        # or written by a GM.
        for campaign_id, passages in rewritten.items():
            if not passages:
                continue
            storyline = await db.scalar(
                select(CampaignStoryline)
                .where(CampaignStoryline.campaign_id == campaign_id)
                .with_for_update()
            )
            if storyline is None:
                continue
            # One pass, so a passage put in is never searched again.
            longest_first = sorted(passages, key=len, reverse=True)
            body = re.sub(
                "|".join(re.escape(was) for was in longest_first),
                lambda m: passages[m.group()],
                storyline.body or "",
            )
            if body != (storyline.body or ""):
                storyline.body = body
                bump("storylines")

    await db.flush()

    # Files only after the rows are safely written.
    for session in sessions.values():
        if session.id in seg_sessions and _rename_audio_speakers(
            session.audio_file_path, owner_ids, old, new
        ):
            bump("speakers_files")

    # Counts and the user id only: never either name.
    from app.services import audit_service

    await audit_service.log_event(
        db,
        "user.rename_propagated",
        "A person's name was updated in their past sessions",
        actor_id=user.id,
        context=dict(counts, sessions=len(session_ids)),
        target_type="user",
        target_id=str(user.id),
    )
    return counts


async def _rename_session_prose(db, session, runs, old, new, bump) -> dict[str, str]:
    """Returns each summary text that changed, as it was and as it is now."""
    passages: dict[str, str] = {}
    new_summary = rename_in_prose(session.summary, old, new)
    if new_summary != session.summary:
        passages[session.summary.strip()] = new_summary.strip()
        session.summary = new_summary
        bump("summaries")
    for sversion in (
        (
            await db.execute(
                select(SessionSummaryVersion).where(
                    SessionSummaryVersion.session_id == session.id
                )
            )
        )
        .scalars()
        .all()
    ):
        text = rename_in_prose(sversion.text, old, new)
        if text != sversion.text:
            passages[sversion.text.strip()] = text.strip()
            sversion.text = text or ""
            bump("summary_versions")

    for run in runs:
        prev = rename_in_prose(run.previous_summary, old, new)
        if prev != run.previous_summary:
            run.previous_summary = prev
            bump("run_summaries")

    def actors(values):
        if values and old in values:
            return [new if a == old else a for a in values]
        return None

    run_ids = [r.id for r in runs]
    if run_ids:
        for beat in (
            (
                await db.execute(
                    select(SessionBeat).where(SessionBeat.run_id.in_(run_ids))
                )
            )
            .scalars()
            .all()
        ):
            touched = False
            summary = rename_in_prose(beat.summary, old, new)
            if summary != beat.summary:
                beat.summary = summary or ""
                touched = True
            original = rename_in_prose(beat.gm_original_summary, old, new)
            if original != beat.gm_original_summary:
                beat.gm_original_summary = original
                touched = True
            for attr in ("actors", "gm_original_actors"):
                renamed = actors(getattr(beat, attr))
                if renamed is not None:
                    setattr(beat, attr, renamed)
                    touched = True
            problems = [rename_in_prose(p, old, new) or "" for p in beat.problems or []]
            if problems != list(beat.problems or []):
                beat.problems = problems
                touched = True
            if touched:
                bump("beats")

    for pending in (
        (
            await db.execute(
                select(SessionPendingCorrection).where(
                    SessionPendingCorrection.session_id == session.id
                )
            )
        )
        .scalars()
        .all()
    ):
        touched = False
        summary = rename_in_prose(pending.summary, old, new)
        if summary != pending.summary:
            pending.summary = summary
            touched = True
        renamed = actors(pending.actors)
        if renamed is not None:
            pending.actors = renamed
            touched = True
        if touched:
            bump("pending_corrections")
    return passages
