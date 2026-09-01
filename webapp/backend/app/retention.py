"""When trashed audio actually disappears — computed in exactly one place (#402).

Audio reaches deletion only through the trash now (#427), and the interval
between being trashed and being removed is the last window in which a recording
can still be saved. Three callers need to agree on when that window closes: the
admin recordings list, the GM-facing session detail, and the task that warns
before it does.

The arithmetic was already inline in the admin router, and the sweeper derives
the same boundary from the other direction (rows whose ``audio_trashed_at`` is
older than a cutoff). A third copy in the warning task is how the countdown a
GM is shown drifts away from the moment the sweep actually fires — which is a
worse failure than having no countdown, because it is believed.
"""

from datetime import datetime, timedelta

from app.models.session import AudioProcessingStatus, Session


def trash_purge_at(deleted_at: datetime | None, retention_days: int) -> datetime | None:
    """When a soft-deleted record becomes eligible for permanent deletion (#408).

    The same shape as :func:`permanent_deletion_at` and here for the same
    reason: the countdown a GM is shown and the moment the purge actually fires
    must come from one piece of arithmetic, or the number they are told drifts
    from the thing it describes — which is worse than showing no number,
    because it is believed.

    ``None`` for a record that is not deleted: no countdown, and nothing for the
    purge to consider. Never "delete it now".
    """
    if deleted_at is None:
        return None
    return deleted_at + timedelta(days=retention_days)


def permanent_deletion_at(
    session: Session, trash_retention_days: int
) -> datetime | None:
    """When this session's trashed audio becomes eligible for deletion.

    ``None`` when nothing is pending: the audio is not in the trash, or it is
    trashed without a timestamp (an older row, or one trashed by a path that
    predates the stamp). ``None`` means "no countdown to show" and, for the
    warning task, "nothing to warn about" — never "delete it now".
    """
    if session.audio_processing_status != AudioProcessingStatus.trashed:
        return None
    if session.audio_trashed_at is None:
        return None
    return session.audio_trashed_at + timedelta(days=trash_retention_days)
