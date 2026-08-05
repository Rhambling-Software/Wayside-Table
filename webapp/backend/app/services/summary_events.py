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


def _safe_delay(task, task_name: str, *args) -> None:
    """Enqueue a Celery task, logging (not raising) on broker failure.

    Used so one broker hiccup can't prevent the other fan-out tasks in the
    same call from being enqueued.
    """
    try:
        task.delay(*args)
    except Exception as exc:
        logger.warning(
            "on_session_summary_available: failed to enqueue %s: %s",
            task_name,
            exc,
        )


def on_session_summary_available(
    session_id: str, campaign_id: str, *, first_time: bool
) -> None:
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

    _safe_delay(update_campaign_storyline, "update_campaign_storyline", session_id)
    _safe_delay(generate_journal_entry, "generate_journal_entry", session_id)
    _safe_delay(
        generate_session_title_suggestions,
        "generate_session_title_suggestions",
        campaign_id,
    )

    if first_time:
        _safe_delay(send_recap_email, "send_recap_email", session_id)
        _safe_delay(generate_lore_proposals, "generate_lore_proposals", session_id)
