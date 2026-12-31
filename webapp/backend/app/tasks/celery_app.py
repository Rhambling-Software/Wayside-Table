"""Celery application instance for Wayside Table.

Workers are launched by the `worker` Docker service:
    celery -A app.tasks.celery_app worker --loglevel=info

The beat scheduler (for scheduled tasks) runs in the `beat` service:
    celery -A app.tasks.celery_app beat --loglevel=info

Redis is used as both the broker (database 1) and the result backend (database 2).
All serialization is JSON to avoid pickle-related security risks.
"""

from pathlib import Path

from celery import Celery
from kombu import Exchange, Queue
from celery.schedules import crontab
from celery.signals import after_task_publish, beat_init, task_failure

from app.addons import loader as addon_loader
from app.config import ai_timeouts, settings
from app.metrics import celery_task_failed_total

# Resolved once, here, at worker start (#353). The AI tasks are the only ones
# that can approach these limits, and what they are allowed to take is a
# property of the hardware the providers run on: on the CPU profile every
# provider call is six times longer, so a limit sized for a GPU would kill a
# run that was working exactly as intended.
#
# Read at import, which means ``QB_AI_PROFILE=auto`` is resolved against
# whatever the last preflight told *this* process — nothing, at import — and so
# yields the GPU figure. That is the documented limitation: a CPU deployment
# pins ``QB_AI_PROFILE=cpu``, and the admin panel says so when it classifies
# one. ``auto`` still moves the per-request HTTP timeouts, which are resolved
# per call.
_ai_timeouts = ai_timeouts()

celery_app = Celery(
    "quest_board",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    # Modules containing task definitions — imported by workers on startup
    include=[
        "app.tasks.addon_tasks",
        "app.tasks.announcement_tasks",
        "app.tasks.cleanup_tasks",
        "app.tasks.erasure_tasks",
        "app.tasks.recording_tasks",
        "app.tasks.reminder_tasks",
        "app.tasks.wiki_tasks",
        "app.tasks.planning_tasks",
        "app.tasks.canary_tasks",
        "app.tasks.content_pack_tasks",
        "app.tasks.notifications",
        "app.tasks.map_tiles",
        "app.tasks.sheet_tasks",
        "app.tasks.import_jobs",
        "app.tasks.fact_tasks",
        "app.tasks.digest_tasks",
        "app.tasks.foundry_tasks",
        "app.tasks.room_tasks",
        "app.tasks.screen_tasks",
    ],
)

#: The work that takes many minutes and that nobody is watching: recordings, and
#: what the model writes by itself after one. It has a worker of its own, so that
#: two recordings can't hold up the reminders and emails (#1150).
RECORDINGS = "recordings"
LONG_TASKS = (
    "app.tasks.reminder_tasks.process_audio",
    "app.tasks.reminder_tasks.recompose_session_summary",
    "app.tasks.reminder_tasks.update_campaign_storyline",
    "app.tasks.reminder_tasks.generate_session_title_suggestions",
    "app.tasks.room_tasks.process_room_audio",
    "app.tasks.room_tasks.summarise_session",
    "app.tasks.fact_tasks.suggest_fact_changes",
)

celery_app.conf.update(
    # A worker that isn't told which queues to take (``-Q``) takes both, so a
    # server that hasn't added the second worker still does everything. Each
    # queue names its exchange: without one they would share the default, and
    # every message would go to both.
    task_default_queue="celery",
    task_queues=[
        Queue(name, Exchange(name), routing_key=name) for name in ("celery", RECORDINGS)
    ],
    task_routes={task: {"queue": RECORDINGS} for task in LONG_TASKS},
    task_serializer="json",
    result_serializer="json",
    accept_content=[
        "json"
    ],  # Reject non-JSON content to prevent deserialization attacks
    timezone="UTC",
    enable_utc=True,
    # Redis delivers a message again when it has gone unacknowledged for this
    # long, so it must exceed the longest a task can run or wait to be retried.
    # Nothing is held in the broker until a date: work due at a time is found by
    # a poll, from the database (#1673).
    broker_transport_options={
        "visibility_timeout": 8 * 24 * 3600,
        # Bound how long publishing a task can block. Several enqueues happen
        # inline on user-facing request paths (approving a lore proposal, for
        # one), and with Celery's defaults an unreachable broker made a single
        # .delay() take ~2 minutes to fail — measured, not estimated. That turns
        # "Redis is down" into an HTTP request that appears to hang.
        "socket_connect_timeout": 2,
        "socket_timeout": 2,
        "retry_on_timeout": False,
    },
    # Fire-and-forget enqueues would rather fail fast and be logged than stall
    # the request that triggered them; the callers all treat a failed enqueue as
    # non-fatal.
    task_publish_retry_policy={
        "max_retries": 2,
        "interval_start": 0,
        "interval_step": 0.2,
        "interval_max": 0.5,
    },
    # The same bound for the *result backend*, which the two settings above do
    # not reach (#841). Every .delay() touches it before it touches the broker:
    # Celery subscribes to the task's result channel (``on_task_call``) in the
    # process that enqueues, so the web process opens a pub/sub connection to
    # DB 2 on its first enqueue. With no socket timeout that connect waited
    # forever on a Redis that accepted the TCP connection but did not answer (a
    # paused container: measured, a .delay() still stuck after five minutes),
    # and a refused connection retried twenty times a second apart (measured:
    # 19 s per .delay()). Bounded like this, a paused Redis costs about 8 s and
    # a refused one well under 1 s.
    #
    # The worker stores results through the same client, so a Redis outage now
    # fails a result write after two retries instead of twenty. Nothing reads a
    # task result — no AsyncResult, .get() or chord anywhere in the app — so
    # that costs nothing but a logged error.
    redis_socket_connect_timeout=2,
    redis_socket_timeout=2,
    result_backend_transport_options={
        "visibility_timeout": 8 * 24 * 3600,
        "retry_policy": {
            "max_retries": 2,
            "interval_start": 0,
            "interval_step": 0.2,
            "interval_max": 0.5,
        },
    },
    # ── Surviving a lost worker (#398) ────────────────────────────────────────
    #
    # Celery acknowledges a task the moment it is *received*, so a worker killed
    # mid-job takes the task with it — nothing is redelivered, and nothing is
    # logged. The session row had already been flipped to `processing` on
    # intake, so it sat there forever: the GM's retry button and the admin's
    # both require `failed` and 409 on `processing`, leaving a manual UPDATE as
    # the only way out. An ordinary `docker compose up -d --build` during a
    # three-hour transcription was enough to cause it.
    #
    # Acknowledging after completion instead means the broker redelivers what a
    # dying worker was holding: at once for a killed child process, but only
    # after visibility_timeout (8 days) for a killed container, so the hourly
    # watchdog releases the row long before. Safe only because the re-submission guard landed
    # first (#397, recording_tasks.py): a redelivered process_audio refuses to
    # overwrite an existing transcript rather than clobbering GM edits. That
    # ordering was a stated precondition of this change, not an accident.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # The companions that make acks_late safe rather than merely different.
    #
    # Redelivery turns a task that kills its worker into a loop: it comes back,
    # kills the next worker, and comes back again. A time limit converts that
    # into an ordinary task failure, which the existing on_failure paths
    # already record as `failed` and the retry buttons can act on.
    #
    # Six hours is deliberately generous — it sits just above
    # max_recording_hours (6), so a legitimate full-length transcription is
    # never cut off by it. This is a bound on pathology, not a performance
    # budget. The soft limit fires first and raises SoftTimeLimitExceeded so a
    # task can still record its own failure; the hard limit is the backstop for
    # one that cannot.
    #
    # Derived from the AI timeouts rather than written twice (#353). The pair
    # is still exactly 6 h / 6 h 10 m on the GPU profile — ``task_limits``
    # scales the same floor — and the derivation is what keeps the invariant
    # that matters: the limit can never be shorter than the provider calls the
    # task is allowed to make.
    task_soft_time_limit=_ai_timeouts.task_soft_time_limit_seconds,
    task_time_limit=_ai_timeouts.task_time_limit_seconds,
    # With acks_late, a prefetching worker reserves several long tasks at once
    # and redelivers all of them when it dies. One at a time keeps the blast
    # radius of a worker loss to the job actually in flight.
    worker_prefetch_multiplier=1,
    # A worker process that has been large is replaced when its task ends
    # (#1054). Python gives little of a large task's memory back: after two
    # imports that were stopped for their size, an idle worker stood at
    # 365 MB where it had started at 208 MB (measured), and the next large
    # task's peak is counted on top of that, inside a 1 GB limit that a
    # map's picture or an import can take 700 MB of. The figure is the
    # process's peak (``ru_maxrss``, in KiB), looked at after each task: a
    # fresh process is about 100 MB and a reminder never takes one near
    # 300 MB, so only a process that has read an import, checked a map or
    # done something as large is replaced, and a fresh one costs a fork.
    # The task itself always finishes first.
    worker_max_memory_per_child=300_000,
    # Periodic tasks (requires celery beat worker)
    #
    # Anything rarer than hourly runs at a time of day (UTC), not every so many
    # seconds. An interval counts from when beat first started, and beat's
    # record of that lives in the container: every update began the wait again,
    # so a daily task ran a day after the last deploy at whatever hour that
    # was, and a 30-day one never ran on an instance updated monthly (#1591,
    # #1602). The backup goes first, so it holds what the sweeps then remove.
    beat_schedule={
        "sweep-shared-screens": {
            # Unpairs a screen 12 h after its session is played or canceled and
            # deletes screens never paired (#1552). Hourly.
            "task": "app.tasks.screen_tasks.sweep_screens",
            "schedule": 3600.0,
        },
        "sweep-stuck-pack-imports": {
            # Content pack imports whose worker died part-way: the pack says to
            # upload the file again, and the staged file is deleted (#1744).
            "task": "app.tasks.content_pack_tasks.sweep_stuck_imports",
            "schedule": 3600.0,
        },
        "expire-foundry-commands": {
            # Things queued for a Foundry world that stayed closed past their
            # lifetime fail with a reason (#9, D335). Daily; a connected holder
            # expires its own campaign's on every heartbeat.
            "task": "app.tasks.foundry_tasks.expire_foundry_commands",
            "schedule": crontab(hour=4, minute=0),
        },
        "poll-weekly-digests": {
            # The weekly email digest (#11): queues it for each opted-in person
            # for whom it is 08:00 or later on their chosen weekday and who has
            # not had one in six days. Hourly, so every zone's 08:00 is seen.
            "task": "app.tasks.digest_tasks.poll_weekly_digests",
            "schedule": 3600.0,  # every hour
        },
        "poll-session-reminders": {
            "task": "app.tasks.reminder_tasks.poll_session_reminders",
            "schedule": 60.0,  # every minute
        },
        "poll-rsvp-nudges": {
            # Nudge the people who have not answered "Are you in?", once, a
            # campaign-set time before a confirmed session (#1158, D303).
            "task": "app.tasks.reminder_tasks.poll_rsvp_nudges",
            "schedule": 60.0,  # every minute, as the reminders are
        },
        "poll-votes": {
            # Close the votes whose time is up, and nudge people who haven't
            # voted three days in (#1673).
            "task": "app.tasks.reminder_tasks.poll_votes",
            "schedule": 60.0,  # every minute
        },
        "auto-complete-sessions": {
            "task": "app.tasks.reminder_tasks.auto_complete_sessions",
            "schedule": 300.0,  # every 5 minutes
        },
        "close-line-of-the-night-votes": {
            # Finishes the votes whose three days are up (#1191): stamps the
            # close and stores the winner. Idempotent; reads compute the same
            # winner meanwhile, so a late tick changes nothing anyone sees.
            "task": "app.tasks.reminder_tasks.close_line_of_the_night_votes",
            "schedule": 300.0,  # every 5 minutes
        },
        "poll-session-at-risk": {
            "task": "app.tasks.reminder_tasks.poll_session_at_risk",
            "schedule": 300.0,  # every 5 minutes
        },
        "materialize-session-series": {
            "task": "app.tasks.reminder_tasks.materialize_session_series",
            "schedule": 3600.0,  # every hour (rolling 28-day materialization window)
        },
        "reconcile-audio-directories": {
            # Removes audio directories no session row refers to (#406) — the
            # gap between the backend's row-driven sweeps and the bot's
            # marker-driven one, which a hard-deleted campaign falls straight
            # through. Daily, with a 7-day grace on each directory, so a
            # campaign delete is reclaimed within a bounded time rather than
            # needing its own cleanup path.
            "task": "app.tasks.reminder_tasks.reconcile_audio_directories",
            "schedule": crontab(hour=4, minute=5),
        },
        "sweep-recording-tests": {
            # Test the bot (D124): a test the bot never handed over, or whose
            # worker was lost, is marked failed after a few minutes, and an
            # unkept run's results go after a day. Every five minutes, because
            # the GM may be watching the page that says "Handing over".
            "task": "app.tasks.reminder_tasks.sweep_recording_tests",
            "schedule": 300.0,
        },
        "check-bot-event-stream": {
            # Samples whether bot events are ageing out before the bot reads
            # them (#415). Read-only; publishes a gauge an operator can size
            # BOT_EVENTS_MAXLEN from. Hourly is ample — the interesting case is
            # a bot down for a maintenance window, measured in hours.
            "task": "app.tasks.reminder_tasks.check_bot_event_stream",
            "schedule": 3600.0,
        },
        "warn-before-audio-deletion": {
            # Notice before retention removes a recording for good (#402).
            # Scheduled ahead of enforce-retention in this table for readability
            # only — they are independent, and the warning's lead time is what
            # actually keeps it ahead of the sweep. Idempotent per trip through
            # the trash via audio_deletion_warned_at. It warns about a
            # transcript in the bin as well (#680), on the same lead, with
            # transcript_deletion_warned_at as that marker.
            "task": "app.tasks.reminder_tasks.warn_before_audio_deletion",
            "schedule": crontab(hour=4, minute=10),
        },
        "enforce-retention": {
            # Configurable audio/transcript retention (#119), and the only task
            # that deletes trashed audio. Idempotent and state-driven.
            "task": "app.tasks.reminder_tasks.enforce_retention",
            "schedule": crontab(hour=4, minute=15),
        },
        "purge-trashed-records": {
            # Permanently removes soft-deleted records past their grace (#408).
            # Daily rather than hourly on purpose: the grace is measured in
            # weeks, so a sweep that runs a few hours late costs nothing, while
            # a frequent one is more chances for a bug to delete something.
            "task": "app.tasks.reminder_tasks.purge_trashed_lore_entries",
            "schedule": crontab(hour=4, minute=20),
        },
        "backfill-map-thumbs": {
            # Thumbnails for maps cut before there were any (#1263); a no-op
            # once every map has one.
            "task": "app.tasks.map_tiles.backfill_map_thumbs",
            "schedule": crontab(hour=4, minute=55),
        },
        "purge-trashed-maps": {
            # Maps and atlases in the bin past their grace, and their pictures
            # and tiles (#1263). Daily, for the reasons the wiki bin's sweep is.
            "task": "app.tasks.reminder_tasks.purge_trashed_maps",
            "schedule": crontab(hour=4, minute=25),
        },
        "purge-trashed-campaigns": {
            # The campaign equivalent (#405), and by far the most destructive
            # task in this schedule — it runs the cascade across 17 child
            # tables that deleting a campaign used to do inline. Same daily
            # cadence and the same reasoning: the grace is measured in weeks.
            "task": "app.tasks.reminder_tasks.purge_trashed_campaigns",
            "schedule": crontab(hour=4, minute=30),
        },
        "purge-stale-sheet-creations": {
            # Character creations left untouched for 30 days (Q7). The list
            # route only hides them; this deletes them (#1206).
            "task": "app.tasks.reminder_tasks.purge_stale_sheet_creations",
            "schedule": crontab(hour=4, minute=35),
        },
        "sweep-legacy-lore-images": {
            # Moves pictures stored publicly before #894 into the private
            # store and rewrites their image_url (#1206). Idempotent; a no-op
            # once none are left.
            "task": "app.tasks.reminder_tasks.sweep_legacy_lore_images",
            "schedule": crontab(hour=4, minute=40),
        },
        "sweep-orphan-campaign-media": {
            # Removes media directories no campaign row owns: what a backend
            # killed mid-import leaves behind (#1075). Daily; it only touches
            # directories untouched for 24 hours, so it never races an import.
            "task": "app.tasks.reminder_tasks.sweep_orphan_campaign_media",
            "schedule": crontab(hour=4, minute=45),
        },
        "run-scheduled-backup": {
            "task": "app.tasks.reminder_tasks.run_scheduled_backup",
            "schedule": crontab(hour=3, minute=0),  # no-op if disabled in settings
        },
        "unstick-lost-tasks": {
            # Releases rows stranded in an in-progress state by a lost worker
            # (#398). Hourly rather than daily: the whole point is that a GM
            # stops seeing "Processing…" forever, and a day of that is already
            # long enough to file a support ticket. Idempotent and state-driven.
            "task": "app.tasks.reminder_tasks.unstick_lost_tasks",
            "schedule": 3600.0,
        },
        "prune-audit-log": {
            "task": "app.tasks.reminder_tasks.prune_audit_log",
            "schedule": crontab(day_of_month=1, hour=5, minute=0),
        },
        "provider-canary": {
            # One cheap round trip against the configured ASR and LLM (#359).
            # Monthly, matching prune-audit-log's cadence, because the failure
            # it catches — an endpoint that quietly stopped answering months
            # ago — is measured in months, and because it is the one scheduled
            # task that makes an outbound call to a possibly metered provider.
            # Idempotent: it overwrites one app_settings row and touches
            # nothing else.
            "task": "app.tasks.canary_tasks.provider_canary",
            "schedule": crontab(day_of_month=1, hour=5, minute=10),
        },
        "check-server-load": {
            # Tells the administrators before the server is full (#1152).
            # Measures the machine and reads a few counts; no provider call.
            "task": "app.tasks.cleanup_tasks.check_server_load",
            "schedule": 300.0,  # every 5 minutes
        },
        "expire-ownership-offers": {
            # Resolves campaign and server ownership offers past their expiry
            # and tells the owner (#1178). Reads treat a stale offer as gone in
            # memory, so this only makes the record and the notice catch up.
            # Idempotent: a resolved offer is no longer open.
            "task": "app.tasks.reminder_tasks.expire_ownership_offers",
            "schedule": 300.0,  # every 5 minutes
        },
        "prune-generation-results": {
            # GM Workbench scratchpad retention (#138): sweeps generation results
            # older than 30 days that no prep sheet keeps (D39). Idempotent.
            "task": "app.tasks.reminder_tasks.prune_generation_results",
            "schedule": crontab(hour=4, minute=50),
        },
    },
)


@task_failure.connect
def _record_task_failure(sender=None, **kwargs) -> None:
    """Increment celery_task_failed_total for every task that raises.

    Registered once here (rather than in each task) so newly added tasks are
    covered automatically. ``sender`` is the Task instance; fall back to
    "unknown" if Celery ever calls this without one.
    """
    task_name = getattr(sender, "name", None) or "unknown"
    celery_task_failed_total.inc(task_name)


# Beat's container is healthy while this file is fresh (docker-compose.yml).
# Beat itself touches it each time it hands a job to the broker, which it does
# every minute, so a Beat that has hung or lost the broker goes stale (#1673).
BEAT_HEARTBEAT = Path("/tmp/beat-heartbeat")


def _beat_is_working(**_kwargs) -> None:
    BEAT_HEARTBEAT.touch()


@beat_init.connect
def _keep_a_heartbeat(**_kwargs) -> None:
    """Only Beat sends ``beat_init``, so nothing else touches the file."""
    _beat_is_working()
    after_task_publish.connect(_beat_is_working, weak=False)


# Last, because the add-on's jobs import ``celery_app`` from here.
addon_loader.add_jobs(celery_app)
