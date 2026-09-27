"""Single fan-out point for "a session's summary is now available or changed".

Replaces three previously-independent enqueue sites (process_audio's success
path, session_service.update_session's ``"summary" in updates`` branch, and
the canonical-names endpoint's summary-refresh path) that each fired a subset
of the same downstream tasks without knowing about each other.

``first_time=True`` means this is the initial transcription of the session —
it fires the tasks that must never repeat on a later edit. ``first_time=False``
means the summary was regenerated/edited after the fact (e.g. a canonical-name
pick reran summarisation, or a GM hand-edited the summary) — the self-guarding/
idempotent tasks are re-fired, plus one edit-only task.

The recap email is **not** fired from here (D162, O15, lane 10 PR 3, #736): it
used to go out the moment a summary was first written, before anyone had
looked at it, which since D96 is earlier than the summary reaches Discord at
all. It now fires from ``sessions.approve_session_content`` instead, once,
guarded there against a later re-approval ever sending it twice — see that
router's docstring.

Wiki-suggestion generation used to be first-time-only, on the theory that a
transcript's content doesn't change on a later edit so there was nothing new
to extract. #610 revisited that: a GM approving a session is now what starts
lore extraction (``sessions.approve_session_content``; see that router's
docstring), which can itself be *first_time=False* — approving, withdrawing,
and re-approving reruns summarisation without editing anything — so lore
generation is no longer tied to this fan-out's ``first_time`` flag at all.
What this fan-out fires on an edit instead is ``clear_wiki_suggestions``: if
suggestions already exist for the old summary, an edit invalidates them, and
leaving them in place would let a GM approve a proposal for content that was
just rewritten out. It is the only task in ``first_time=False`` that isn't
also in ``first_time=True`` — the initial transcription has nothing to clear.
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
#
# The journal entry is not in it any more (D98): the journal it fed is gone
# (D47), and under D97 its note read as a table note the GM never wrote. The
# task is still registered, as a no-op, for messages already queued.
_ALWAYS = (
    "update_campaign_storyline",
    "generate_session_title_suggestions",
)
# Nothing is first-time-only any more: the recap email moved to approval
# (D162, lane 10 PR 3) and nothing has taken its place here yet. The tuple
# stays so ``fanout_task_names(first_time=True)`` keeps its shape rather than
# becoming a special case of ``first_time=False``.
_FIRST_TIME_ONLY: tuple[str, ...] = ()
# The mirror image of _FIRST_TIME_ONLY: fires only on a later edit, never on
# the initial transcription (#610) — see the module docstring for why.
_EDIT_ONLY = ("clear_wiki_suggestions",)


def fanout_task_names(*, first_time: bool) -> tuple[str, ...]:
    """The Celery task names this fan-out enqueues for the given call."""
    return _ALWAYS + (_FIRST_TIME_ONLY if first_time else _EDIT_ONLY)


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
      - generate_session_title_suggestions — idempotent: always replaces the
        stored suggestion set with the latest generation attempt, so
        regenerating on an edit is harmless.

    Nothing is fired only for ``first_time=True`` any more: the recap email,
    the one task that used to live here, fires from
    ``sessions.approve_session_content`` instead (D162).

    Only enqueued when ``first_time=False`` (nothing to do on the initial
    transcription, since no suggestions exist yet):
      - clear_wiki_suggestions — an edit invalidates any wiki suggestions
        already extracted from the old summary, so this deletes the
        still-pending ones and resets ``lore_generation_status`` (#610).
        Wiki-suggestion *generation* is no longer part of this fan-out at
        all — see the module docstring — it is queued by
        ``sessions.approve_session_content`` instead, guarded by its own
        ``lore_generation_status is None`` check so it doesn't fire twice.
    """
    from app.tasks.reminder_tasks import (
        clear_wiki_suggestions,
        generate_session_title_suggestions,
        update_campaign_storyline,
    )

    failed: set[str] = set()

    def _fire(task, name: str, *args) -> None:
        if not _safe_delay(task, name, *args):
            failed.add(name)

    _fire(update_campaign_storyline, "update_campaign_storyline", session_id)
    # session_id rides along so the task can record its own status against the
    # session whose summary triggered it (#380) — the campaign is what it
    # generates *for*, but the session is where a GM looks for "did this run?".
    _fire(
        generate_session_title_suggestions,
        "generate_session_title_suggestions",
        campaign_id,
        session_id,
    )

    if not first_time:
        _fire(clear_wiki_suggestions, "clear_wiki_suggestions", session_id)

    return failed
