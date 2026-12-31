"""Beat's schedule and heartbeat, and how the two containers stop (#1673)."""

from __future__ import annotations

import importlib
import re
from pathlib import Path

from celery.signals import after_task_publish

from app.tasks import celery_app as module
from app.tasks.celery_app import celery_app

ROOT = Path(__file__).resolve().parents[3]

#: Every job Beat runs. A line that disappears from the schedule stops the work
#: without an error anywhere, so taking one out is done here as well.
SCHEDULE = {
    "sweep-shared-screens": "screen_tasks.sweep_screens",
    "sweep-stuck-pack-imports": "content_pack_tasks.sweep_stuck_imports",
    "expire-foundry-commands": "foundry_tasks.expire_foundry_commands",
    "poll-weekly-digests": "digest_tasks.poll_weekly_digests",
    "poll-session-reminders": "reminder_tasks.poll_session_reminders",
    "poll-rsvp-nudges": "reminder_tasks.poll_rsvp_nudges",
    "poll-votes": "reminder_tasks.poll_votes",
    "auto-complete-sessions": "reminder_tasks.auto_complete_sessions",
    "close-line-of-the-night-votes": "reminder_tasks.close_line_of_the_night_votes",
    "poll-session-at-risk": "reminder_tasks.poll_session_at_risk",
    "materialize-session-series": "reminder_tasks.materialize_session_series",
    "reconcile-audio-directories": "reminder_tasks.reconcile_audio_directories",
    "sweep-recording-tests": "reminder_tasks.sweep_recording_tests",
    "check-server-load": "cleanup_tasks.check_server_load",
    "check-bot-event-stream": "reminder_tasks.check_bot_event_stream",
    "warn-before-audio-deletion": "reminder_tasks.warn_before_audio_deletion",
    "enforce-retention": "reminder_tasks.enforce_retention",
    "purge-trashed-records": "reminder_tasks.purge_trashed_lore_entries",
    "backfill-map-thumbs": "map_tiles.backfill_map_thumbs",
    "purge-trashed-maps": "reminder_tasks.purge_trashed_maps",
    "purge-trashed-campaigns": "reminder_tasks.purge_trashed_campaigns",
    "purge-stale-sheet-creations": "reminder_tasks.purge_stale_sheet_creations",
    "sweep-legacy-lore-images": "reminder_tasks.sweep_legacy_lore_images",
    "sweep-orphan-campaign-media": "reminder_tasks.sweep_orphan_campaign_media",
    "run-scheduled-backup": "reminder_tasks.run_scheduled_backup",
    "unstick-lost-tasks": "reminder_tasks.unstick_lost_tasks",
    "prune-audit-log": "reminder_tasks.prune_audit_log",
    "provider-canary": "canary_tasks.provider_canary",
    "expire-ownership-offers": "reminder_tasks.expire_ownership_offers",
    "prune-generation-results": "reminder_tasks.prune_generation_results",
}


def test_the_schedule_has_every_job():
    scheduled = {
        name: entry["task"].removeprefix("app.tasks.")
        for name, entry in celery_app.conf.beat_schedule.items()
    }
    assert scheduled == SCHEDULE


def test_every_scheduled_job_is_one_the_worker_knows():
    for name in celery_app.conf.include:
        importlib.import_module(name)
    unknown = [
        entry["task"]
        for entry in celery_app.conf.beat_schedule.values()
        if entry["task"] not in celery_app.tasks
    ]
    assert unknown == []


def test_something_is_scheduled_often_enough_for_the_health_check():
    every = [e["schedule"] for e in celery_app.conf.beat_schedule.values()]
    assert min(s for s in every if isinstance(s, (int, float))) <= 60


def test_beat_is_fresh_only_while_it_publishes(tmp_path, monkeypatch):
    beat = tmp_path / "beat-heartbeat"
    monkeypatch.setattr(module, "BEAT_HEARTBEAT", beat)

    # Everything else that publishes leaves the file alone.
    after_task_publish.send(sender="x")
    assert not beat.exists()
    try:
        module.beat_init.send(sender=None)
        assert beat.exists()
        beat.unlink()
        after_task_publish.send(sender="x")
        assert beat.exists()
    finally:
        after_task_publish.disconnect(module._beat_is_working)


def _service(name: str) -> str:
    """One service's block of the compose file, without its comments."""
    text = (ROOT / "docker-compose.yml").read_text("utf-8")
    found = re.search(
        rf"^  {name}:(?: &\w+)?\n((?:    .*\n|\s*\n|  +#.*\n)+)", text, re.M
    )
    assert found, name
    return re.sub(r"^\s*#.*\n", "", found[1], flags=re.M)


def _setting(service: str, key: str) -> str:
    found = re.search(rf"^    {key}:(.*\n(?:      .*\n)*)", _service(service), re.M)
    assert found, f"{service} has no {key}"
    return found[1].strip()


def test_nothing_but_beat_keeps_its_heartbeat():
    command = _setting("beat", "command")
    assert command.startswith("celery ")
    assert "touch" not in command
    assert str(module.BEAT_HEARTBEAT) in _setting("beat", "healthcheck")


def test_the_worker_is_given_time_to_finish():
    assert _setting("worker", "stop_grace_period") == "5m"
