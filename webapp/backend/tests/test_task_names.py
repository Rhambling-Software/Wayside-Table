"""The names background jobs are registered under (#1669).

A job already in the queue, and the timetable in ``celery_app.py``, find their
code by this name and not by the file it is in. Renaming one loses every job
queued before the upgrade, so most still say ``reminder_tasks``, which is where
nearly all of them used to be. Moving a job to another file must not change its
name; retiring or adding one changes this list on purpose.
"""

from app.tasks.celery_app import celery_app

REGISTERED = """
addon_tasks.deliver_events
canary_tasks.provider_canary
cleanup_tasks.check_server_load
cleanup_tasks.ship_deletions
content_pack_tasks.import_content_pack
content_pack_tasks.refill_facets
content_pack_tasks.sweep_stuck_imports
digest_tasks.poll_weekly_digests
digest_tasks.send_weekly_digest
fact_tasks.suggest_fact_changes
fact_tasks.suggest_fact_changes_backfill
foundry_tasks.auto_send_picture
foundry_tasks.auto_send_sheet
foundry_tasks.expire_foundry_commands
foundry_tasks.ledger_flush
foundry_tasks.ledger_note
foundry_tasks.set_character_portrait
foundry_tasks.store_character_portrait
import_jobs.clone_campaign
import_jobs.read_import
map_tiles.backfill_map_thumbs
map_tiles.cut_map_tiles
map_tiles.restore_imported_map
map_tiles.restore_imported_maps
notifications.deliver_notification
planning_tasks.prefetch_workbench_pool
reminder_tasks.auto_complete_sessions
reminder_tasks.backfill_journal_entries
reminder_tasks.check_bot_event_stream
reminder_tasks.clear_wiki_suggestions
reminder_tasks.close_line_of_the_night_votes
reminder_tasks.enforce_retention
reminder_tasks.erase_member_recordings
reminder_tasks.expire_ownership_offers
reminder_tasks.generate_journal_entry
reminder_tasks.generate_lore_entry_draft
reminder_tasks.generate_lore_entry_summary
reminder_tasks.generate_lore_proposals
reminder_tasks.generate_session_title_suggestions
reminder_tasks.lore_chunk_extract
reminder_tasks.lore_consolidate_proposals
reminder_tasks.lore_deduplicate_extracts
reminder_tasks.lore_match_category
reminder_tasks.materialize_session_series
reminder_tasks.poll_rsvp_nudges
reminder_tasks.poll_session_at_risk
reminder_tasks.poll_session_reminders
reminder_tasks.poll_votes
reminder_tasks.process_audio
reminder_tasks.process_recording_test
reminder_tasks.propose_lore_relationships
reminder_tasks.prune_audit_log
reminder_tasks.prune_generation_results
reminder_tasks.purge_stale_sheet_creations
reminder_tasks.purge_trashed_campaigns
reminder_tasks.purge_trashed_lore_entries
reminder_tasks.purge_trashed_maps
reminder_tasks.recompose_session_summary
reminder_tasks.reconcile_audio_directories
reminder_tasks.run_scheduled_backup
reminder_tasks.run_workbench_generation
reminder_tasks.send_recap_email
reminder_tasks.send_session_cancelled
reminder_tasks.send_session_completed
reminder_tasks.send_session_confirmed
reminder_tasks.send_session_proposed
reminder_tasks.send_vote_notification
reminder_tasks.sweep_legacy_lore_images
reminder_tasks.sweep_orphan_campaign_media
reminder_tasks.sweep_recording_tests
reminder_tasks.unstick_lost_tasks
reminder_tasks.update_campaign_storyline
reminder_tasks.warn_before_audio_deletion
reminder_tasks.withdraw_calendar_invites
room_tasks.process_room_audio
room_tasks.summarise_session
screen_tasks.sweep_screens
sheet_tasks.rebuild_sheet_projections
""".split()


def _registered() -> set[str]:
    celery_app.loader.import_default_modules()
    return {name for name in celery_app.tasks if name.startswith("app.")}


def test_every_job_keeps_the_name_it_is_queued_under():
    assert _registered() == {f"app.tasks.{name}" for name in REGISTERED}


def test_the_timetable_names_only_jobs_that_exist():
    named = {entry["task"] for entry in celery_app.conf.beat_schedule.values()}
    assert named <= _registered(), sorted(named - _registered())
