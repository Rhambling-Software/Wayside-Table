"""Tests for the summary-availability fan-out (app.services.summary_events).

Verifies the task set fired for first_time=True vs first_time=False, and that
a broker failure on one task doesn't prevent the others from being enqueued.

#610 moved wiki-suggestion generation out of this fan-out entirely (it is now
queued by session approval — see test_sessions.py) and added
clear_wiki_suggestions as the mirror-image task: it fires only when
first_time=False, since there is nothing to clear on the initial
transcription.
"""

from unittest.mock import patch

from app.services import summary_events
from app.services.summary_events import on_session_summary_available


@patch("app.tasks.reminder_tasks.clear_wiki_suggestions")
@patch("app.tasks.reminder_tasks.send_recap_email")
@patch("app.tasks.reminder_tasks.generate_session_title_suggestions")
@patch("app.tasks.reminder_tasks.generate_journal_entry")
@patch("app.tasks.reminder_tasks.update_campaign_storyline")
async def test_first_time_fires_recap_but_not_clear_wiki_suggestions(
    mock_storyline,
    mock_journal,
    mock_titles,
    mock_recap,
    mock_clear_wiki,
):
    on_session_summary_available("session-1", "campaign-1", first_time=True)

    mock_storyline.delay.assert_called_once_with("session-1")
    mock_journal.delay.assert_called_once_with("session-1")
    mock_titles.delay.assert_called_once_with("campaign-1", "session-1")
    mock_recap.delay.assert_called_once_with("session-1")
    mock_clear_wiki.delay.assert_not_called()


@patch("app.tasks.reminder_tasks.clear_wiki_suggestions")
@patch("app.tasks.reminder_tasks.send_recap_email")
@patch("app.tasks.reminder_tasks.generate_session_title_suggestions")
@patch("app.tasks.reminder_tasks.generate_journal_entry")
@patch("app.tasks.reminder_tasks.update_campaign_storyline")
async def test_not_first_time_skips_recap_but_fires_clear_wiki_suggestions(
    mock_storyline,
    mock_journal,
    mock_titles,
    mock_recap,
    mock_clear_wiki,
):
    on_session_summary_available("session-1", "campaign-1", first_time=False)

    mock_storyline.delay.assert_called_once_with("session-1")
    mock_journal.delay.assert_called_once_with("session-1")
    mock_titles.delay.assert_called_once_with("campaign-1", "session-1")
    mock_recap.delay.assert_not_called()
    mock_clear_wiki.delay.assert_called_once_with("session-1")


@patch("app.tasks.reminder_tasks.clear_wiki_suggestions")
@patch("app.tasks.reminder_tasks.send_recap_email")
@patch("app.tasks.reminder_tasks.generate_session_title_suggestions")
@patch("app.tasks.reminder_tasks.generate_journal_entry")
@patch("app.tasks.reminder_tasks.update_campaign_storyline")
async def test_one_broker_failure_does_not_block_the_others(
    mock_storyline,
    mock_journal,
    mock_titles,
    mock_recap,
    mock_clear_wiki,
):
    """A single .delay() raising must not prevent the other enqueues."""
    mock_storyline.delay.side_effect = RuntimeError("broker down")

    on_session_summary_available("session-1", "campaign-1", first_time=True)

    mock_storyline.delay.assert_called_once_with("session-1")
    mock_journal.delay.assert_called_once_with("session-1")
    mock_titles.delay.assert_called_once_with("campaign-1", "session-1")
    mock_recap.delay.assert_called_once_with("session-1")


async def test_fanout_task_names_matches_what_actually_fires():
    """post_session_tasks.record_fanout derives its statuses from
    fanout_task_names() rather than a second hand-maintained list — if that
    list drifts from what on_session_summary_available actually calls, a
    task ends up permanently "queued" or never marked at all (#413). Checked
    for both first_time values so the #610 split (recap on first-time,
    clear_wiki_suggestions on edit) can't drift either.
    """
    task_names = (
        "update_campaign_storyline",
        "generate_journal_entry",
        "generate_session_title_suggestions",
        "send_recap_email",
        "clear_wiki_suggestions",
    )

    for first_time in (True, False):
        patches = [patch(f"app.tasks.reminder_tasks.{name}") for name in task_names]
        mocks = [p.start() for p in patches]
        try:
            summary_events.on_session_summary_available(
                "session-1", "campaign-1", first_time=first_time
            )
            fired = {name for name, mock in zip(task_names, mocks) if mock.delay.called}
        finally:
            for p in patches:
                p.stop()

        assert fired == set(summary_events.fanout_task_names(first_time=first_time))
