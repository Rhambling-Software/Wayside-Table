"""Rewrite a person's old name in session data when they change it (#1377).

Owner rule: real people's names must never be saved. When someone changes their
Quest Board name, every stored copy of the old one in the data of the sessions
they spoke in becomes the new one, and nothing keeps the old one: the audit row
this writes carries counts and the user id only, and nothing here logs a name.

Three kinds of copy, three rules:

* **Labels** (transcript segment labels, the speaker legend, and the label at the
  head of a transcript line) are rewritten with :func:`rename_label`. A line's
  spoken words are never touched, only the label before them.
* **Prose** (summaries, their versions, beats) has the old name replaced as a
  whole word, case-sensitive.
* **speakers.json** in a kept audio directory, where the value is the old name.

A person is found by their track: the verified Discord ids on their links, and
the sessions whose transcript segments carry those ids as ``track_owner_id``.
Messages already posted to Discord and emails already sent are not reachable
and keep the old name.
"""

from __future__ import annotations

import json
import re
import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import Session
from app.models.session_beat import SessionBeat, SummarisationRun
from app.models.session_summary_version import SessionSummaryVersion
from app.models.session_transcript_version import SessionTranscriptVersion
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User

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


def rename_in_prose(text: str | None, old: str, new: str) -> str | None:
    """Replace *old* as a whole word, case-sensitive ("Ann" is not in "Anne")."""
    if not text or not old or old == new:
        return text
    return _whole_word(old).sub(lambda _m: new, text)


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


async def rename_person(
    db: AsyncSession, user: User, old_name: str, new_name: str
) -> dict[str, int]:
    """Rewrite *old_name* to *new_name* in *user*'s sessions; counts per store.

    Runs in the caller's transaction and does not commit.
    """
    counts: dict[str, int] = {}
    old = (old_name or "").strip()
    new = (new_name or "").strip()
    if not old or not new or old == new:
        return counts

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
    if not owner_ids:
        return counts

    # (session, label) pairs their tracks carry.
    pairs = (
        await db.execute(
            select(TranscriptSegment.session_id, TranscriptSegment.speaker_label)
            .where(TranscriptSegment.track_owner_id.in_(owner_ids))
            .distinct()
        )
    ).all()
    label_maps: dict[uuid.UUID, dict[str, str]] = {}
    for session_id, label in pairs:
        label_maps.setdefault(session_id, {})
        renamed = rename_label(label, old, new)
        if renamed != label:
            label_maps[session_id][label] = renamed
    if not label_maps:
        return counts

    def bump(key: str, n: int = 1) -> None:
        if n:
            counts[key] = counts.get(key, 0) + n

    session_ids = list(label_maps)

    # Segments.
    for session_id, mapping in label_maps.items():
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

    # Session text: transcript (labels), summary (prose).
    sessions = (
        (await db.execute(select(Session).where(Session.id.in_(session_ids))))
        .scalars()
        .all()
    )
    for session in sessions:
        new_transcript = rename_in_transcript(session.transcript, label_maps[session.id])
        if new_transcript != session.transcript:
            session.transcript = new_transcript
            bump("transcripts")
        new_summary = rename_in_prose(session.summary, old, new)
        if new_summary != session.summary:
            session.summary = new_summary
            bump("summaries")
        if _rename_audio_speakers(session.audio_file_path, owner_ids, old, new):
            bump("speakers_files")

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
    for sversion in (
        (
            await db.execute(
                select(SessionSummaryVersion).where(
                    SessionSummaryVersion.session_id.in_(session_ids)
                )
            )
        )
        .scalars()
        .all()
    ):
        text = rename_in_prose(sversion.text, old, new)
        if text != sversion.text:
            sversion.text = text or ""
            bump("summary_versions")

    # Summarisation runs: the legend (labels) and the summary they replaced.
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
    run_ids = []
    for run in runs:
        run_ids.append(run.id)
        if run.speaker_legend:
            legend = []
            touched = False
            for row in run.speaker_legend:
                if isinstance(row, dict) and str(row.get("owner_id")) in owner_ids:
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
        prev = rename_in_prose(run.previous_summary, old, new)
        if prev != run.previous_summary:
            run.previous_summary = prev
            bump("run_summaries")

    # Beats: prose, and actors by exact element.
    if run_ids:
        for beat in (
            (await db.execute(select(SessionBeat).where(SessionBeat.run_id.in_(run_ids))))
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
            if old in (beat.actors or []):
                beat.actors = [new if a == old else a for a in beat.actors]
                touched = True
            if beat.gm_original_actors and old in beat.gm_original_actors:
                beat.gm_original_actors = [
                    new if a == old else a for a in beat.gm_original_actors
                ]
                touched = True
            if touched:
                bump("beats")

    await db.flush()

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
