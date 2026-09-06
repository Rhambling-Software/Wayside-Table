"""Single fan-out point for "a session's summary is now available or changed".

Replaces three previously-independent enqueue sites (process_audio's success
path, session_service.update_session's ``"summary" in updates`` branch, and
the canonical-names endpoint's summary-refresh path) that each fired a subset
of the same downstream tasks without knowing about each other.

``first_time=True`` means this is the initial transcription of the session —
it fires everything, including the once-only side effects (recap email, lore
proposal generation) that must never repeat on a later edit. ``first_time=False``
means the summary was regenerated/edited after the fact (e.g. a canonical-name
pick reran summarisation, or a GM hand-edited the summary) — only the
self-guarding/idempotent tasks are re-fired.
"""

import logging

logger = logging.getLogger(__name__)


def _safe_delay(task, task_name: str, *args) -> bool:
    """Enqueue a Celery task, logging (not raising) on broker failure.

    Used so one broker hiccup can't prevent the other fan-out tasks in the
    same call from being enqueued.

    Returns whether the enqueue succeeded. The caller needs that for any task
    whose status was already committed as "queued" (#413): swallowing the
    failure there leaves a row claiming work is in flight that nobody will ever
    pick up.
    """
    try:
        task.delay(*args)
        return True
    except Exception as exc:
        logger.warning(
            "on_session_summary_available: failed to enqueue %s: %s",
            task_name,
            exc,
        )
        return False


# The fan-out, named once. ``on_session_summary_available`` fires exactly these
# and nothing else, and ``post_session_tasks.record_fanout`` needs the same list
# to know which statuses to write — deriving it from a second hand-maintained
# copy is how the two drift and a task ends up permanently "queued".
_ALWAYS = (
    "update_campaign_storyline",
    "generate_journal_entry",
    "generate_session_title_suggestions",
)
_FIRST_TIME_ONLY = (
    "send_recap_email",
    "generate_lore_proposals",
)


def fanout_task_names(*, first_time: bool) -> tuple[str, ...]:
    """The Celery task names this fan-out enqueues for the given call."""
    return _ALWAYS + (_FIRST_TIME_ONLY if first_time else ())


def on_session_summary_available(
    session_id: str, campaign_id: str, *, first_time: bool
) -> set[str]:
    """Fan out to every task that reacts to a session's summary being available.

    Call this once, right after a session's ``summary`` column is committed
    with a non-null value (whether that's the first transcription or a later
    edit/regeneration).

    Always enqueued (safe to re-fire on every edit):
      - update_campaign_storyline — rebuilds the campaign storyline chapter
        for this session from the latest summary text.
      - generate_journal_entry — self-guards: no-ops unless
        campaign.journal_entry_enabled (reminder_tasks.py:4113) and skips if
        a public journal note already exists for this session.
      - generate_session_title_suggestions — idempotent: always replaces the
        stored suggestion set with the latest generation attempt, so
        regenerating on an edit is harmless.

    Only enqueued when ``first_time=True`` (must never repeat on a later edit):
      - send_recap_email — re-emailing the whole party because a GM fixed a
        typo in the summary would be spammy and wrong.
      - generate_lore_proposals — re-running lore extraction on every edit
        would create duplicate/conflicting proposals from the same content.
    """
    from app.tasks.reminder_tasks import (
        generate_journal_entry,
        generate_lore_proposals,
        generate_session_title_suggestions,
        send_recap_email,
        update_campaign_storyline,
    )

    failed: set[str] = set()

    def _fire(task, name: str, *args) -> None:
        if not _safe_delay(task, name, *args):
            failed.add(name)

    _fire(update_campaign_storyline, "update_campaign_storyline", session_id)
    _fire(generate_journal_entry, "generate_journal_entry", session_id)
    # session_id rides along so the task can record its own status against the
    # session whose summary triggered it (#380) — the campaign is what it
    # generates *for*, but the session is where a GM looks for "did this run?".
    _fire(
        generate_session_title_suggestions,
        "generate_session_title_suggestions",
        campaign_id,
        session_id,
    )

    if first_time:
        _fire(send_recap_email, "send_recap_email", session_id)
        _fire(generate_lore_proposals, "generate_lore_proposals", session_id)

    return failed
