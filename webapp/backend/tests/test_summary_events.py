"""Tests for the summary-availability fan-out (app.services.summary_events).

Verifies the task set fired for first_time=True vs first_time=False, and that
a broker failure on one task doesn't prevent the others from being enqueued.
"""

from unittest.mock import patch

from app.services.summary_events import on_session_summary_available


@patch("app.tasks.reminder_tasks.generate_lore_proposals")
@patch("app.tasks.reminder_tasks.send_recap_email")
@patch("app.tasks.reminder_tasks.generate_session_title_suggestions")
@patch("app.tasks.reminder_tasks.generate_journal_entry")
@patch("app.tasks.reminder_tasks.update_campaign_storyline")
async def test_first_time_fires_all_five_tasks(
    mock_storyline,
    mock_journal,
    mock_titles,
    mock_recap,
    mock_lore,
):
    on_session_summary_available("session-1", "campaign-1", first_time=True)

    mock_storyline.delay.assert_called_once_with("session-1")
    mock_journal.delay.assert_called_once_with("session-1")
    mock_titles.delay.assert_called_once_with("campaign-1", "session-1")
    mock_recap.delay.assert_called_once_with("session-1")
    mock_lore.delay.assert_called_once_with("session-1")


@patch("app.tasks.reminder_tasks.generate_lore_proposals")
@patch("app.tasks.reminder_tasks.send_recap_email")
@patch("app.tasks.reminder_tasks.generate_session_title_suggestions")
@patch("app.tasks.reminder_tasks.generate_journal_entry")
@patch("app.tasks.reminder_tasks.update_campaign_storyline")
async def test_not_first_time_skips_recap_and_lore(
    mock_storyline,
    mock_journal,
    mock_titles,
    mock_recap,
    mock_lore,
):
    on_session_summary_available("session-1", "campaign-1", first_time=False)

    mock_storyline.delay.assert_called_once_with("session-1")
    mock_journal.delay.assert_called_once_with("session-1")
    mock_titles.delay.assert_called_once_with("campaign-1", "session-1")
    mock_recap.delay.assert_not_called()
    mock_lore.delay.assert_not_called()


@patch("app.tasks.reminder_tasks.generate_lore_proposals")
@patch("app.tasks.reminder_tasks.send_recap_email")
@patch("app.tasks.reminder_tasks.generate_session_title_suggestions")
@patch("app.tasks.reminder_tasks.generate_journal_entry")
@patch("app.tasks.reminder_tasks.update_campaign_storyline")
async def test_one_broker_failure_does_not_block_the_others(
    mock_storyline,
    mock_journal,
    mock_titles,
    mock_recap,
    mock_lore,
):
    """A single .delay() raising must not prevent the other four enqueues."""
    mock_storyline.delay.side_effect = RuntimeError("broker down")

    on_session_summary_available("session-1", "campaign-1", first_time=True)

    mock_storyline.delay.assert_called_once_with("session-1")
    mock_journal.delay.assert_called_once_with("session-1")
    mock_titles.delay.assert_called_once_with("campaign-1", "session-1")
    mock_recap.delay.assert_called_once_with("session-1")
    mock_lore.delay.assert_called_once_with("session-1")
