"""From a recording to a transcript and a summary.

The registered names still start with ``app.tasks.reminder_tasks``, where these
jobs used to live (#1669). A job already in the queue refers to them by name.
"""

import logging

import httpx

from app import ai_gate
from app.services import ai_use
from app.services import campaign_service, member_erasure, post_session_tasks as pst
from app.services import recording_runs
from app.tasks.celery_app import celery_app
from app.tasks.erasure_tasks import _erased_speakers, _is_erased, _without_erased_quotes


logger = logging.getLogger(__name__)


# How many proper nouns to send an ASR provider that supports vocabulary bias
# but declares no limit of its own (#355). Nothing declares that today — the
# bundled Whisper adapter caps itself at 100 — so this only ever applies to a
# future adapter, and a bounded list is the right default for one whose limit
# nobody has measured yet.
_UNCAPPED_VOCABULARY_LIMIT = 200


async def resolve_asr_vocabulary(db, campaign_id, whisper_cfg, *, context: str = ""):
    """Return the campaign proper nouns to bias this transcription with (#355).

    The provider is resolved first so the *limit* comes from the adapter that
    will actually run: the bundled Whisper server takes 100 terms, in an
    ``initial_prompt`` or as ``hotwords`` (#577), and a managed provider with
    keyterms will declare its own. A provider that resolves to
    :attr:`VocabularyStyle.NONE` gets an empty tuple and the wiki is not queried
    at all — there is no point assembling a list nothing will read. That covers
    the operator who has set ``QB_ASR_VOCABULARY_STYLE=none`` as much as the
    server that cannot take one, which is what makes the control arm of a
    comparison genuinely free rather than merely inert.

    Kept out of ``process_audio`` so this decision can be tested against a real
    campaign without running a whole transcription.
    """
    from app.providers.asr import VocabularyStyle, resolve_capabilities
    from app.providers.registry import asr_provider_for
    from app.services.vocabulary_service import campaign_vocabulary

    # Resolved rather than read: the bundled server only accepts vocabulary
    # bias at all from v4.2.0 onward, and which build is behind the URL is
    # discovered from ``/health`` (#352). Reading the un-probed value here
    # would skip the wiki query for a server that would have used it.
    caps = await resolve_capabilities(asr_provider_for(whisper_cfg))

    vocabulary: tuple[str, ...] = ()
    if caps.vocabulary is not VocabularyStyle.NONE:
        vocabulary = tuple(
            await campaign_vocabulary(
                db,
                campaign_id,
                # A provider that declares no cap still gets a bounded list. An
                # unbounded prompt is not something to discover in production.
                limit=caps.max_vocabulary_terms or _UNCAPPED_VOCABULARY_LIMIT,
            )
        )

    # Counts only. The terms are the campaign's character and place names —
    # content the GM wrote, which does not belong in a log file.
    logger.info(
        "ASR vocabulary: %d term(s), provider=%s style=%s limit=%s%s",
        len(vocabulary),
        caps.name,
        caps.vocabulary.value,
        caps.max_vocabulary_terms,
        f" ({context})" if context else "",
    )
    return vocabulary


def resolve_asr_vocabulary_style(whisper_cfg) -> str | None:
    """Which vocabulary mechanism this run's transcription requests used (#577).

    A **read** of what discovery already learned, not a probe: call it after
    ``resolve_asr_vocabulary`` has warmed the per-endpoint cache and it is a
    dictionary lookup. The same idiom, and the same ordering requirement, as
    ``usage_service.resolve_asr_identity`` — ``provider.capabilities`` is
    pessimistic until something has asked.

    Returned as the enum's string rather than the enum, because it is on its way
    to a text column and to ``docs/API.md``: a build that grows a fourth style
    must not make an older reader of the stored value fail.

    ``None`` when there is no configured endpoint, or when resolving the
    provider raised — the same "unknown is not a blank string" the usage
    telemetry keeps. Never raises: this is provenance, and a provenance stamp
    must not be what fails a recording.
    """
    if whisper_cfg is None:
        return None
    try:
        from app.providers.registry import asr_provider_for

        provider = asr_provider_for(whisper_cfg)
        return provider.capabilities.vocabulary.value
    except Exception as exc:  # noqa: BLE001 — see the docstring
        logger.warning("Could not record which ASR vocabulary style was used: %s", exc)
        return None


async def resolve_person_names(
    db, campaign_id, identities, *, context: str = ""
) -> frozenset[str] | None:
    """The names the hallucination filter must not treat as prompt echoes (#569).

    Returns the campaign's character, NPC and deity names, plus the characters the
    resolved speakers are playing tonight — or **None** when they could not be
    read at all.

    None is not an empty set, and the difference decides whether a rule runs. The
    prompt-echo rule drops a segment that is nothing but one of the terms this run
    sent to the ASR, *unless* the term names a person; with an empty allow-list it
    would happily delete "Wilhelmina?". So a caller that gets None disables the
    rule instead of running it without its exceptions, and the failure costs a
    handful of surviving hallucinations rather than somebody's line.

    Never raises, for the same reason ``resolve_asr_vocabulary`` does not: a query
    against the wiki must not be the thing that fails a recording. Kept out of
    ``process_audio`` so "which names are exempt" can be tested against a real
    campaign without running a whole transcription.
    """
    from app.services.vocabulary_service import campaign_person_names

    # From the tracks, so a character resolved for tonight's session is exempt
    # even if the row it came from has since been renamed. Free — the identities
    # are already in memory — and it is the only part of this that cannot fail.
    spoken = {name for ident in (identities or []) for name in (ident.characters or ())}
    try:
        names = await campaign_person_names(db, campaign_id)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        logger.warning(
            "Could not resolve the person-name allow-list%s: %s — the "
            "hallucination filter will skip its prompt-echo rule for this run",
            f" ({context})" if context else "",
            exc,
        )
        return None
    return frozenset(spoken | names)


async def resolve_character_aliases(db, campaign_id, *, context: str = "") -> dict:
    """``{misspelling: real name}`` for this campaign's characters (#579).

    What ``transcript_filter.snap_names`` corrects the transcript with. Read from
    every character in the campaign rather than from tonight's speakers: players
    say each other's characters' names, and an absent player's character is one
    of the names most likely to be said and least likely to be transcribed
    right, because nobody on the call is introducing themselves as it.

    Never raises, for the same reason ``resolve_asr_vocabulary`` does not — a
    query against the campaign must not be the thing that fails a recording. An
    empty map on failure is a transcript with the names as Whisper heard them,
    which is what every release before this one produced.

    Kept out of ``process_audio`` so "which corrections apply" can be tested
    against a real campaign without running a whole transcription.
    """
    from app.services.vocabulary_service import campaign_character_aliases

    try:
        aliases = await campaign_character_aliases(db, campaign_id)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        logger.warning(
            "Could not resolve the character alias map%s: %s — this session's "
            "transcript will keep whatever spelling the transcriber produced",
            f" ({context})" if context else "",
            exc,
        )
        return {}
    # Counts only. The aliases are the campaign's character names, spelled
    # wrong; a log file is not where the GM put them.
    logger.info(
        "Character name corrections for campaign %s: %d alias(es)%s",
        campaign_id,
        len(aliases),
        f" ({context})" if context else "",
    )
    return aliases


class _AsrShouldRequeue(Exception):
    """Come back later — this session has not failed (#356).

    Two causes, one response. Either every transcription slot on the configured
    endpoint is taken, or the provider itself answered 429; in both cases the
    recording is fine, the configuration is fine, and the only thing wrong is
    the moment. Retrying is the entire remedy.

    It exists as a type so that "wait your turn" can travel out of the async
    body and become a Celery retry in the sync one **without passing through the
    ``except Exception`` that turns a genuine failure into a red banner on the
    GM's session page**. A session that is queued must not look failed; that is
    the whole point, and a bare exception could not express it.

    ``countdown`` is the provider's own advice when it gave any (a 429's
    ``Retry-After``), and ``None`` when nobody has an opinion — in which case
    the caller picks a short jittered interval of its own.
    """

    def __init__(self, reason: str, *, countdown: float | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.countdown = countdown


@celery_app.task(
    bind=True,
    # Retry the transient ones only (#398).
    #
    # This was 0, on the reasoning that failures are surfaced to the admin panel
    # — true, and it still left a GM re-running a three-hour transcription by
    # hand because Whisper's connection dropped once. A network blip and a
    # malformed input are not the same event and should not have the same
    # outcome.
    #
    # So: retries are available, but `autoretry_for` is deliberately narrow.
    # Only transport-level errors qualify. Anything else — a bad path, an
    # unreadable WAV, a guard refusing to build a scrambled transcript — is
    # permanent, and retrying it three times just delays the honest failure the
    # admin panel is waiting to show.
    autoretry_for=(httpx.TransportError, TimeoutError, ConnectionError),
    retry_backoff=60,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=2,
    name="app.tasks.reminder_tasks.process_audio",
)
def process_audio(
    self,
    session_id_str: str,
    audio_dir_path: str,
    guild_id: str,
    channel_id: str,
    duration_seconds: int,
    replace_existing: bool = False,
    from_transcript: bool = False,
    run: str | None = None,
    by_administrator: bool = False,
) -> None:
    """Transcribe and summarise per-speaker WAVs uploaded by the Discord bot.

    *audio_dir_path* points to the per-session directory on the shared
    audio_temp volume.  The directory contains one 16 kHz mono WAV per
    Discord user and a speakers.json mapping user IDs to display names.

    Each WAV is transcribed independently via Whisper (verbose_json), then
    all segments are merged into a single attributed transcript sorted by
    timestamp before summarisation.

    On success the transcript and summary are saved to the session and the
    campaign is told in Wayside Table (the GMs have a transcript to review,
    everyone has a recap to read). On failure the error is stored and the GMs
    are told, in Wayside Table. Neither posts to Discord (D96): the summary
    reaches the channel when a GM approves it. ``guild_id`` and ``channel_id``
    are therefore unused. They stay in the signature because a task queued by
    an older backend, still sitting in the broker across an upgrade, carries
    them positionally.

    The transcript is saved before the summary is written, so a run that is
    retried (by Celery, or by a worker picking up a lost one's job) starts at
    the summary rather than transcribing the recording again (#1607).
    *from_transcript* says the same for a GM's Try again: the run it follows
    had already saved its transcript.

    The session directory is NEVER deleted here — how long it stays is the
    retention policy's business.
    """
    import asyncio
    import json as _json
    import logging

    from app.services import provider_slots

    logger = logging.getLogger(__name__)

    async def _run() -> None:
        import uuid as _uuid

        from app.database import task_session
        from sqlalchemy import delete as _delete

        from app.models.session import AudioProcessingStatus, Session
        from app.models.session_transcript_version import (
            SOURCE_PIPELINE as TRANSCRIPT_SOURCE_PIPELINE,
        )
        from app.models.transcript_segment import TranscriptSegment
        from app.providers.errors import ProviderRateLimitError
        from app.providers.registry import asr_provider_for
        from app.services import transcript_versions
        from app.services.audio_path_service import validate_audio_path
        from app.services.audio_service import transcribe_with_optional_vad
        from app.services.recorded_tracks import (
            Track,
            drop_silent_tracks,
            narrow_speakers_to_captured,
        )
        from app.services.transcript_assembly import (
            TRANSCRIPT_COVERAGE_MIN,
            check_tracks_cover_session,
            check_transcript_covers_session,
            merge_attributed_transcript,
            order_segments,
        )
        from app.services.transcript_filter import (
            drop_hallucinations,
            hallucination_drop_counts,
            hallucination_drops_by_speaker,
            snap_names,
        )
        from app.services.transcription_losses import TranscriptionLosses
        from app.services.speaker_service import (
            format_legend,
            resolve_speakers,
            resolved_speaker_name,
        )
        from app.services.game_system_service import resolve_system_prompt_context
        from app.services.settings_service import (
            get_llm_config,
            get_vad_config,
            get_whisper_config,
        )

        # ── Cost and usage telemetry: setup (#357) ────────────────────────────
        #
        # This task is the only place that knows all of it at once — how much
        # audio was submitted and how much survived VAD, which providers were
        # configured, how long each phase took, and whether the run succeeded —
        # and until now it computed most of those, logged some of them, and
        # threw them all away. One row is written at the end of both the success
        # and the failure paths.
        #
        # `datetime`/`timezone` are imported under aliases: the success path
        # below does its own `from datetime import datetime, timezone`, which
        # makes both plain names *locals of this function*, so using them up
        # here would raise UnboundLocalError.
        import time as _usage_time
        from datetime import datetime as _usage_datetime, timezone as _usage_tz

        from app.models.session_usage import (
            USAGE_STATUS_FAILED,
        )
        from app.services.recorded_tracks import total_track_seconds
        from app.services.usage_meter import UsageMeter
        from app.services.usage_service import (
            own_keys,
            record_session_usage,
            resolve_asr_identity,
            resolve_llm_identity,
        )

        usage_started_at = _usage_datetime.now(_usage_tz.utc)
        # One meter for the whole run. The LLM phases open scopes onto it; every
        # call underneath a scope is counted with no parameter threaded through
        # the pipeline to reach it — see app.services.usage_meter.
        usage_meter = UsageMeter()
        usage_asr_seconds = 0.0
        usage_audio_submitted = 0.0
        usage_audio_transcribed = 0.0
        # Who actually served this run, resolved rather than as configured
        # (#502). Filled in once the configs are read, below; None until then,
        # which is what a run that failed before reading them should record.
        usage_asr_provider: str | None = None
        usage_asr_model: str | None = None
        usage_asr_host: str | None = None
        usage_llm_provider: str | None = None
        usage_llm_model: str | None = None
        usage_llm_host: str | None = None
        usage_own_keys = {"asr_own_keys": False, "llm_own_keys": False}
        usage_owner_id = None
        usage_transcript_saved = False

        async def _record_usage(status: str) -> None:
            """Write this run's usage row. Never raises — see usage_service."""
            await record_session_usage(
                db,
                session_id=session.id,
                campaign_id=session.campaign_id,
                started_at=usage_started_at,
                finished_at=_usage_datetime.now(_usage_tz.utc),
                status=status,
                # Which attempt this was. Retries are separate rows because each
                # one is separately paid for (#398 made this task retryable).
                retry_count=int(getattr(self.request, "retries", 0) or 0),
                audio_seconds_submitted=usage_audio_submitted,
                audio_seconds_transcribed=usage_audio_transcribed,
                # The resolved adapter, model and host — never the configured
                # provider string (#502). "Detect from the URL" is the default
                # in Admin → AI models, so the configured string is empty on
                # most deployments, and an empty ASR provider is read as the
                # bundled server: a run against Groq was filed as free compute.
                asr_provider=usage_asr_provider,
                asr_model=usage_asr_model,
                asr_endpoint_host=usage_asr_host,
                asr_seconds=usage_asr_seconds,
                meter=usage_meter,
                # Fallbacks only, for a run that died before its first LLM call:
                # the meter's own provider/model win where it recorded any. The
                # meter has always recorded ``capabilities.name``; these now
                # agree with it rather than reintroducing the configured string
                # on exactly the runs the meter could not answer for.
                llm_provider=usage_llm_provider,
                llm_model=usage_llm_model,
                llm_endpoint_host=usage_llm_host,
                **usage_own_keys,
                owner_id=usage_owner_id,
                transcript_saved=usage_transcript_saved,
            )

        async with task_session() as db:
            session = await db.get(Session, _uuid.UUID(session_id_str))
            if session is None:
                logger.warning("process_audio: session %s not found", session_id_str)
                return

            if await recording_runs.is_replaced(db, session, run):
                logger.warning(
                    "process_audio: this run of session %s was stopped, or another "
                    "took its place",
                    session_id_str,
                )
                return

            # The GM's work is not ours to overwrite (#397, #425 sweep).
            #
            # This check used to live only in the bot-upload router, but there
            # are four ways into this task and the router guarded one of them.
            # Member erasure used to be able to ask for summaries to be
            # regenerated after scrubbing, which reached here directly and
            # would have silently replaced a *different* GM's edited summary —
            # the same loss the router was added to prevent, through a door it
            # did not cover. That option is gone (D94, #797): erasure never
            # touches a summary, so it never asks this task to replace one.
            #
            # So the rule lives with the write it protects. A caller that
            # genuinely means to replace existing content says so; retry and
            # admin reprocess do.
            # Only while the run is unfinished: a finished one delivered twice
            # must not write its summary over again.
            resume = (
                session.audio_processing_status == AudioProcessingStatus.processing
                and await transcript_saved_by_run(
                    db, session, from_transcript=from_transcript
                )
            )
            if (
                session.transcript_updated_at is not None
                and not replace_existing
                and not resume
            ):
                logger.warning(
                    "process_audio: session %s already has a transcript "
                    "(updated %s) and replace_existing was not set — refusing to "
                    "overwrite it",
                    session_id_str,
                    session.transcript_updated_at.isoformat(),
                )
                return

            # The transcript this run was started over: asked again before the
            # new one is saved.
            transcript_seen = session.transcript_updated_at

            # Everything from here can fail, and a failure must reach the
            # session and its GMs, so all of it is under the one handler (#1605).
            asr_lease = None
            try:
                # ── Path traversal guard ──────────────────────────────────────────────
                try:
                    session_dir = validate_audio_path(
                        audio_dir_path,
                        require_exists=True,
                        require_directory=True,
                    )
                except ValueError as exc:
                    logger.error("process_audio: unusable audio path: %s", exc)
                    raise RuntimeError(
                        "Wayside Table can't find this recording's files."
                    ) from exc

                # ── Discover WAV tracks and speaker names ─────────────────────────────
                wav_files = sorted(session_dir.glob("*.wav"))
                if not wav_files:
                    logger.error("process_audio: no WAV files in %s", session_dir)
                    raise RuntimeError(
                        "This recording's folder has no audio files in it."
                    )

                speakers_file = session_dir / "speakers.json"
                if speakers_file.exists():
                    # discord_user_id (str) → display_name
                    try:
                        speakers: dict[str, str] = dict(
                            _json.loads(speakers_file.read_text())
                        )
                    except (OSError, ValueError, TypeError) as exc:
                        raise RuntimeError(
                            "Wayside Table can't read this recording's list of speakers."
                        ) from exc
                else:
                    speakers = {}

                # Normalise so every discovered track has an entry. A WAV missing from
                # speakers.json previously fell through as a raw Discord snowflake in
                # the transcript, which the LLM would then read as a person's name and
                # merge into or guess at (#344).
                #
                # `or` alone is not enough, and 2114f42 fixed only the producer. It
                # catches a *missing* key; a snowflake **present as the value** is
                # truthy and walks straight through. That is not hypothetical: every
                # speakers.json the bot wrote before 2114f42 has exactly that shape, the
                # per-session audio directory outlives this run (until retention), and
                # reprocess is one of four documented ways back into this task. So an
                # old recording reprocessed on a new backend would reproduce #344
                # verbatim. Checked symmetrically against the stem instead.
                speakers = {
                    wav.stem: resolved_speaker_name(speakers.get(wav.stem), wav.stem)
                    for wav in wav_files
                }

                campaign = await campaign_service.get_campaign_even_in_trash(
                    db, session.campaign_id
                )
                campaign_name = campaign.name if campaign else "Wayside Table"
                game_system = (
                    await resolve_system_prompt_context(db, campaign)
                    if campaign
                    else None
                )

                # ── Resolve every track owner to a transcript identity (#329) ──────
                # Attribution is settled here, in code, before the model sees
                # anything: labels are derived from the Discord user id that owns
                # each file, are unique within the session, and the GM is always
                # GM. The prompt is no longer asked to rename anyone or to guess
                # which lines are NPCs speaking.
                identities = await resolve_speakers(
                    db, session.campaign_id, speakers, session_id=session.id
                )
                by_owner = {ident.owner_id: ident for ident in identities}
                speaker_legend = format_legend(identities)

                tracks = [
                    Track(path=wav, label=by_owner[wav.stem].label, owner_id=wav.stem)
                    for wav in wav_files
                ]

                logger.info(
                    "process_audio: session=%s speakers=%s",
                    session_id_str,
                    [(i.label, i.role) for i in identities],
                )

                # Fail before a byte reaches the GPU if the tracks cannot possibly
                # produce a correct transcript (#324).
                check_tracks_cover_session(tracks, duration_seconds)

                # A member erased from this session (#118, D94) stays erased when
                # the recording is run again (#1491): their track is not
                # transcribed, and their names leave the legend, so nothing they
                # said reaches the transcript, the summary, the events or the
                # highlights. Erasure deletes the track when it knows the member's
                # Discord account; this is the defence for when it did not, or for
                # a track put back by hand. Their erasure note stays.
                erased = await _erased_speakers(db, session)
                erased_owners = erased[0]
                if any(erased):
                    erased_tracks = [
                        t
                        for t in tracks
                        if _is_erased(by_owner.get(t.owner_id), *erased)
                    ]
                    if erased_tracks:
                        logger.info(
                            "process_audio: leaving out %d erased member track(s) "
                            "(session=%s)",
                            len(erased_tracks),
                            session_id_str,
                        )
                        # A recording that had not been handed over when they
                        # were erased still has their track (#1582). The
                        # account it is named after says it is theirs; a name
                        # alone is not enough to delete somebody's audio by.
                        member_erasure.delete_files(
                            t.path for t in erased_tracks if t.owner_id in erased_owners
                        )
                        gone = {t.owner_id for t in erased_tracks}
                        tracks = [t for t in tracks if t.owner_id not in gone]
                        speakers = narrow_speakers_to_captured(speakers, erased_tracks)
                        identities = [i for i in identities if i.owner_id not in gone]
                        by_owner = {i.owner_id: i for i in identities}
                        speaker_legend = format_legend(identities)
                    if not tracks:
                        raise RuntimeError(
                            "Every track in this recording belongs to a member whose "
                            "words were erased — there is nothing to transcribe."
                        )

                # A track with no speech in it must not be transcribed (#348).
                # Whisper hallucinates phantom text on silence and attribution is
                # per track, so it would be published under that speaker's name.
                # The bot already declines to upload these, but it cannot be the
                # only line of defence — this also catches an older recording, a
                # hand-placed directory, or a bot one version behind.
                tracks, silent_tracks = drop_silent_tracks(tracks)
                if silent_tracks:
                    logger.info(
                        "process_audio: skipping %d silent track(s) (session=%s): %s",
                        len(silent_tracks),
                        session_id_str,
                        ", ".join(t.label for t in silent_tracks),
                    )
                    # A dropped owner is no longer a captured speaker (#432). The
                    # necessary counterpart to merge_uncaptured_members below —
                    # see that pair's docstrings for why omitting this made #425's
                    # fix do nothing.
                    speakers = narrow_speakers_to_captured(speakers, silent_tracks)
                if not tracks:
                    raise RuntimeError(
                        "Every track in this recording is silent — there is nothing "
                        "to transcribe. Check that the bot could hear the channel."
                    )

                # Both sides resolved against this session's campaign (#128), so a
                # group that brought its own transcription and/or its own LLM pays
                # its own bill for its own recording. Each side falls back to the
                # instance default independently. Resolved here, before anything
                # downstream reads them, so provider slots, capability gaps and the
                # usage row all describe the providers this run actually used.
                # Before it waits for a turn, and also for a run whose transcript is
                # made: with AI features off, nothing more is sent (#1857).
                await ai_use.refuse_if_off(db, session.campaign_id)
                ai_gate.working_for(session.campaign_id)
                whisper_cfg = await get_whisper_config(
                    db, campaign_id=session.campaign_id
                )
                llm_cfg = await get_llm_config(db, campaign_id=session.campaign_id)
                vad_cfg = await get_vad_config(db)

                # ── Usage telemetry: who is about to serve this (#502) ────────────
                #
                # Captured here, next to the configs, so the failure paths below
                # record it too — a run that dies in transcription has already been
                # billed for the transcription. Resolution is free: constructing an
                # adapter reads no network and touches no database.
                (
                    usage_asr_provider,
                    usage_asr_model,
                    usage_asr_host,
                ) = resolve_asr_identity(whisper_cfg)
                (
                    usage_llm_provider,
                    usage_llm_model,
                    usage_llm_host,
                ) = resolve_llm_identity(llm_cfg)
                usage_own_keys.update(own_keys(whisper_cfg, llm_cfg))
                usage_owner_id = await ai_use.owner_of(db, session.campaign_id)

                # ── Wait for a turn on the transcriber (#356) ─────────────────────
                #
                # Sessions arrive in bursts — most groups play Friday or Saturday
                # evening — and the transcriber is the narrowest thing in the
                # pipeline: one model on one GPU for the bundled server, and a CPU
                # deployment is more serial still. Two workers against it do not go
                # twice as fast; they interleave, both get slower, and on a hosted
                # provider they collect 429s.
                #
                # So this is a queue, not a failure. With no slot free the worker
                # gives itself back to the pool on a short jittered countdown and
                # Celery gets on with other work meanwhile. Nobody needs their
                # recap inside thirty seconds; what they need is for it to arrive,
                # and for the wait to be visible while it has not — which is what
                # the qb:session_wait record the session page reads is for.
                #
                # Placed here rather than at the top of the task deliberately: which
                # slot to take is not knowable until the endpoint is read, and
                # everything above this line is local work. No provider request has
                # been made yet, so a re-queue costs a re-read of some WAV headers
                # and nothing at all on the wire.
                provider_slots.current_session_id.set(session_id_str)
                asr_caps = None
                asr_server = None
                if whisper_cfg is not None:
                    try:
                        # Read, deliberately not probed (#352). A session waiting
                        # for a slot must cost nothing on the wire — that is the
                        # whole of #356 — and probing here would put a ``/health``
                        # request in front of the decision *not* to make a request.
                        #
                        # The cost of reading the last known answer is at worst a
                        # cap of 1 on the first session a worker handles, which is
                        # both the pre-#352 behaviour and what the bundled server
                        # reports anyway. Erring low over-queues; erring high would
                        # overload the GPU this cap exists to protect.
                        asr_server = asr_provider_for(whisper_cfg)
                        asr_caps = asr_server.capabilities
                    except Exception as exc:  # noqa: BLE001
                        # A provider name that does not resolve is a real
                        # misconfiguration, and the block below already reports it
                        # properly. Failing here instead would raise it outside the
                        # handler that marks the session failed, so the GM would get
                        # a spinner rather than the message.
                        logger.warning(
                            "process_audio: could not resolve the ASR provider for "
                            "session=%s (%s); running this one without a "
                            "concurrency cap",
                            session_id_str,
                            exc,
                        )
                server_off = _AsrShouldRequeue(
                    recording_runs.OFF, countdown=recording_runs.OFF_RETRY_SECONDS
                )
                if (
                    asr_server is not None
                    and not resume
                    and await recording_runs.was_off(session_id_str)
                    and await recording_runs.waits_for_server(
                        asr_server, session_id_str
                    )
                ):
                    # Asked before taking a turn, which would clear the note on
                    # the session's page each time.
                    raise server_off
                if asr_caps is not None and not resume:
                    asr_lease = await provider_slots.acquire_now(
                        provider_slots.KIND_ASR,
                        asr_caps.name,
                        provider_slots.endpoint_host(whisper_cfg.endpoint_url),
                        limit=provider_slots.resolve_limit(
                            provider_slots.KIND_ASR, asr_caps.concurrency_limit
                        ),
                        ttl=provider_slots.ASR_LEASE_TTL_SECONDS,
                        renew_every=provider_slots.ASR_RENEW_SECONDS,
                        session_id=session_id_str,
                        ahead=await recording_runs.ahead_of(
                            db, session, whisper_cfg.endpoint_url
                        ),
                    )
                    if asr_lease is None:
                        raise _AsrShouldRequeue(
                            "every transcription slot is in use",
                        )
                    if await recording_runs.waits_for_server(
                        asr_server, session_id_str
                    ):
                        # Switched off for maintenance, say. Not a failure: it
                        # used to become one after a few tries (#1877).
                        await provider_slots.release(asr_lease, used=False)
                        asr_lease = None
                        raise server_off

                if whisper_cfg is None:
                    raise RuntimeError(
                        "Whisper endpoint not configured. Set it in Admin → AI models."
                    )
                if llm_cfg is None:
                    raise RuntimeError(
                        "LLM endpoint not configured. Set it in Admin → AI models."
                    )
                if not resume:
                    # Both before anything is sent. With a transcript already
                    # made by this run, the work has started and finishes (D420);
                    # a GM's Try again was asked about at the button.
                    about = {"recording": session, "seconds": duration_seconds}
                    await ai_use.ask(
                        db,
                        session.campaign_id,
                        "recording.transcript",
                        whisper_cfg,
                        **about,
                    )
                    await ai_use.ask(
                        db, session.campaign_id, "recording.summary", llm_cfg, **about
                    )

                async def _publish(**made) -> None:
                    await _summarise_and_publish(
                        db,
                        session,
                        campaign=campaign,
                        campaign_name=campaign_name,
                        game_system=game_system,
                        whisper_cfg=whisper_cfg,
                        llm_cfg=llm_cfg,
                        identities=identities,
                        speaker_legend=speaker_legend,
                        usage_meter=usage_meter,
                        record_usage=_record_usage,
                        session_dir=session_dir,
                        speakers=speakers,
                        silent_tracks=silent_tracks,
                        track_count=len(tracks),
                        first_time=True,
                        run=run,
                        **made,
                    )

                if resume:
                    from app.retention import readable_transcript

                    # The transcript of this run is saved, with any edit a GM
                    # has made since, and without anyone erased since. Only the
                    # summary is left to write.
                    await db.refresh(session, ["transcript", "erasure_notes"])
                    logger.info(
                        "process_audio: session=%s already has this run's "
                        "transcript; writing the summary from it",
                        session_id_str,
                    )
                    found = await transcript_versions.latest_findings(db, session.id)
                    await _publish(
                        transcript=readable_transcript(session),
                        all_segments=await _saved_segments(db, session),
                        hallucination_drops=found.get("hallucinations"),
                        name_snaps=found.get("names"),
                        vocabulary_style=found.get("vocabulary_style"),
                        transcription_losses=found.get("losses"),
                        play=await _play_record(db, session),
                    )
                    return

                # When VAD is disabled this is byte-identical to the untrimmed
                # path (whole tracks, one request each).  When enabled, each
                # track is trimmed to its speech spans, transcribed per-span, and
                # every segment offset back onto the session timeline.
                # A GM who has told us what their table speaks beats any guess
                # from a three-second clip (#419). Unset means detect, which is
                # the default and must stay so — see language_service.
                configured_language = (
                    campaign.transcription_language if campaign is not None else None
                )
                logger.info(
                    "process_audio: transcription language %s (session=%s)",
                    f"pinned to {configured_language!r} by campaign setting"
                    if configured_language
                    else "will be detected from the audio",
                    session_id_str,
                )

                # ── Vocabulary bias (#355) ────────────────────────────────────
                # The campaign's own proper nouns, handed to the model before it
                # listens. A name the ASR never heard cannot be repaired
                # downstream — the summariser, the beat extractor and the wiki
                # proposer all read the transcript rather than the audio — so
                # this is the only point in the pipeline where "Quillfeather"
                # can stop becoming "quill feather".
                #
                # Computed here, per session, from the database as it stands
                # right now: a name added to the wiki last night is in the list
                # tonight, with no cache to invalidate.
                vocabulary = await resolve_asr_vocabulary(
                    db,
                    session.campaign_id,
                    whisper_cfg,
                    context=f"session={session_id_str}",
                )
                # Which mechanism that list is about to ride in on (#577), read
                # here rather than at the record below. Free either way — the
                # call above has just probed, so this is a cache read — but the
                # cache is *deliberately* dropped when a transcription request
                # fails, so a session with one bad span would otherwise record
                # the pessimistic "none" for an ASR phase that ran on prompts.
                # Same reasoning, same position, as the identity resolve below.
                vocabulary_style = resolve_asr_vocabulary_style(whisper_cfg)

                # ── Usage telemetry: which model, now that we have asked (#508)
                #
                # Resolved a second time on purpose. The bundled server takes no
                # model parameter — it loads one at startup and names it in
                # ``/health`` — so the only way to record which model
                # transcribed a session is to read what discovery learned, and
                # the first resolution above ran before anything had probed.
                # ``resolve_asr_vocabulary`` has just probed (cached per
                # endpoint), so this is a dictionary read rather than a second
                # request on the wire, and it happens *before* transcription so
                # that a run which dies mid-ASR still records what was serving
                # it. Nothing is overwritten with less: a managed adapter's
                # requested model is the same string either way.
                (
                    usage_asr_provider,
                    usage_asr_model,
                    usage_asr_host,
                ) = resolve_asr_identity(whisper_cfg)

                # ── Usage telemetry: the ASR phase (#357) ────────────────────
                _usage_asr_started = _usage_time.monotonic()
                losses = TranscriptionLosses()
                try:
                    (
                        all_segments,
                        original_s,
                        kept_s,
                    ) = await transcribe_with_optional_vad(
                        tracks,
                        whisper_cfg.endpoint_url,
                        whisper_cfg.api_key,
                        vad_cfg,
                        language=configured_language,
                        asr_provider=whisper_cfg.provider,
                        asr_model=whisper_cfg.model,
                        asr_campaign_address=whisper_cfg.campaign_address,
                        vocabulary=vocabulary,
                        losses=losses,
                    )
                except ProviderRateLimitError as exc:
                    # The same answer as a full slot, from the other direction
                    # (#356). Our own cap said there was room and the provider
                    # disagreed — which is exactly what a shared box, a gateway
                    # in front of it, or a managed endpoint's per-account limit
                    # looks like, none of which the declared figure can know.
                    #
                    # So it is a re-queue, not a failure: nothing is wrong with
                    # the recording and there is nothing for the GM to fix. The
                    # slot goes back in the `finally` below before the wait, so
                    # a session that would have been allowed through is not
                    # blocked behind one that was told to stop.
                    raise _AsrShouldRequeue(
                        "the transcription service returned 429",
                        countdown=exc.retry_after,
                    ) from exc
                finally:
                    # Handed back here, before summarisation, rather than at the
                    # end of the task (#356). What follows is a different
                    # provider with a different limit, and holding the
                    # transcriber through it would idle a GPU for the length of
                    # a summary — turning a cap meant to protect throughput into
                    # the thing that destroys it.
                    await provider_slots.release(asr_lease)
                    asr_lease = None
                usage_asr_seconds = _usage_time.monotonic() - _usage_asr_started
                if original_s is not None:
                    usage_audio_submitted = float(original_s)
                    usage_audio_transcribed = float(kept_s or 0.0)
                else:
                    # VAD off: nothing was trimmed, so the two are equal — and
                    # neither exists unless the tracks are measured, because the
                    # untrimmed path returns (segments, None, None). Without
                    # this, the deployments not running VAD would be the ones
                    # with no audio figure at all.
                    usage_audio_submitted = total_track_seconds(tracks)
                    usage_audio_transcribed = usage_audio_submitted
                # ─────────────────────────────────────────────────────────────
                if original_s is not None:
                    logger.info(
                        "process_audio: VAD trimmed %.1fh -> %.1fh of audio (session=%s)",
                        original_s / 3600.0,
                        (kept_s or 0.0) / 3600.0,
                        session_id_str,
                    )
                # No relabelling step here any more: segments already carry the
                # resolved label and the owning Discord id, set from the track
                # rather than from the transcription server's echo (#342).
                #
                # Deliberately ahead of the hallucination filter below (#569).
                # This guard asks "did transcription come back covering all of
                # the audio we sent it", and a hallucinated segment at 03:12:00
                # is genuine evidence that the transcriber *processed* the span at
                # 03:12:00 — which is the only thing being measured here. Judging
                # coverage on the filtered list instead would fail a session whose
                # last forty minutes are open mics and no speech, and this guard
                # raises: it would destroy a correct transcript that was already
                # paid for, which is precisely #431 and the mistake its docstring
                # is about. A shortfall the filter hides is reported below as a
                # log line instead, because it does not warrant that.
                check_transcript_covers_session(all_segments, duration_seconds, tracks)

                # ── Drop what Whisper wrote about silence (#569) ──────────────
                #
                # Here, immediately after the guard and before everything that
                # reads the segment list — the merged transcript, the stored rows,
                # beat evidence, highlights. One filtered set, decided once.
                #
                # `configured_language` is the campaign's pinned language, never
                # a detected one: the script rule deletes text, and #347 is what
                # a detected language is worth.
                people = await resolve_person_names(
                    db,
                    session.campaign_id,
                    identities,
                    context=f"session={session_id_str}",
                )
                # ``default`` because transcription returning nothing at all is a
                # different failure, reported by the empty-transcript check below
                # in its own words.
                unfiltered_end = max((s["end"] for s in all_segments), default=0.0)
                all_segments, hallucinations = drop_hallucinations(
                    all_segments,
                    language=configured_language,
                    # Unresolvable people means the prompt-echo rule runs without
                    # its exceptions, which is how it would drop a character's
                    # name. Disabled instead — see `resolve_person_names`.
                    vocabulary=vocabulary if people is not None else (),
                    people=people or (),
                )
                hallucination_drops = hallucination_drop_counts(hallucinations)
                if hallucinations:
                    # Counts only. The dropped text is what this module is not
                    # allowed to log even when it is keeping it.
                    logger.info(
                        "process_audio: hallucination filter dropped %d of %d "
                        "segment(s) (session=%s) by rule %s, by speaker %s",
                        len(hallucinations),
                        len(hallucinations) + len(all_segments),
                        session_id_str,
                        hallucination_drops,
                        hallucination_drops_by_speaker(hallucinations),
                    )
                if hallucinations and not all_segments:
                    # Every segment was an artefact, which is not a transcript.
                    # Said plainly here rather than left to the empty-transcript
                    # check below, because "the filter removed all of it" and
                    # "the model returned nothing" want different investigations.
                    raise RuntimeError(
                        "Every transcribed segment looked like a Whisper "
                        "hallucination on silence — there is no speech in this "
                        "recording to summarise."
                    )
                filtered_end = max((s["end"] for s in all_segments), default=0.0)
                if unfiltered_end and (
                    filtered_end < TRANSCRIPT_COVERAGE_MIN * unfiltered_end
                ):
                    # The tail of this recording transcribed to nothing but
                    # artefacts. Which is what a room left recording with the
                    # mics open looks like, and also what a transcriber that
                    # quietly gave up on the last hour looks like — so it is said
                    # out loud rather than raised, because only one of those is a
                    # fault and neither is worth destroying the transcript over.
                    logger.warning(
                        "process_audio: transcript ends at %.0fs but segments "
                        "reached %.0fs before filtering (session=%s) — the tail "
                        "of this recording produced hallucinations and no speech",
                        filtered_end,
                        unfiltered_end,
                        session_id_str,
                    )

                # ── Correct the names the transcriber got wrong (#579) ────────
                #
                # After the filter and before the merge, so one corrected set
                # reaches the transcript, the stored segment rows, beat evidence
                # and highlights.
                #
                # The order against the filter is not arbitrary. Snapping first
                # would hand the prompt-echo rule a one-word line reading
                # exactly like a term this run sent to the ASR — a corrected
                # "Viq?" is indistinguishable from a vocabulary echo — and the
                # rule would delete somebody's line. Correcting what survived is
                # the safe direction.
                aliases = await resolve_character_aliases(
                    db, session.campaign_id, context=f"session={session_id_str}"
                )
                all_segments, name_snaps = snap_names(all_segments, aliases)
                if name_snaps:
                    # How many, and how many names — never which. The names are
                    # the campaign's own content; they belong on the run record
                    # (where the speaker legend already is) and not in a log.
                    logger.info(
                        "process_audio: corrected %d name mention(s) across %d "
                        "character name(s) (session=%s)",
                        sum(name_snaps.values()),
                        len(name_snaps),
                        session_id_str,
                    )

                # ── The Foundry play record (#1382) ──────────────────────────
                # Public events only (D360: players read the summary). Typed
                # chat joins the transcript as its own lines (D358), after the
                # filter and the name snapping so neither touches what a person
                # typed, and with no track owner. Best-effort: a failure here
                # costs the play record's help, never the transcript.
                from app.services import play_evidence

                # Somebody may have been erased while this was being
                # transcribed (#1582). From here to the commit an erasure
                # waits, so it finds what this saves; one that finished first
                # is honoured now. Before the chat is read, so that is either
                # already cleared or cleared after.
                await member_erasure.lock(db, session.campaign_id)
                await recording_runs.check(db, session, run)
                await db.refresh(session, ["erasure_notes"])
                erased = await _erased_speakers(db, session)
                gone = {
                    owner
                    for owner, identity in by_owner.items()
                    if _is_erased(identity, *erased)
                }
                if gone:
                    logger.info(
                        "process_audio: %d member(s) were erased while this was "
                        "being transcribed; leaving them out (session=%s)",
                        len(gone),
                        session_id_str,
                    )
                    all_segments = [
                        seg
                        for seg in all_segments
                        if str(seg.get("track_owner_id") or "") not in gone
                    ]
                    speakers = narrow_speakers_to_captured(
                        speakers, [t for t in tracks if t.owner_id in gone]
                    )
                    tracks = [t for t in tracks if t.owner_id not in gone]
                    silent_tracks = [t for t in silent_tracks if t.owner_id not in gone]
                    identities = [i for i in identities if i.owner_id not in gone]
                    by_owner = {i.owner_id: i for i in identities}
                    speaker_legend = format_legend(identities)
                    if not tracks:
                        raise RuntimeError(
                            "Every track in this recording belongs to a member whose "
                            "words were erased — there is nothing to transcribe."
                        )

                play = await _play_record(db, session)
                try:
                    typed_owners = await play_evidence.chat_owners(
                        db, session.campaign_id, play
                    )
                except Exception:  # noqa: BLE001 - unowned is the safe default
                    typed_owners = {}
                try:
                    typed_authors = await play_evidence.author_owners(
                        db, session.campaign_id, play
                    )
                except Exception:  # noqa: BLE001 - unowned is the safe default
                    typed_authors = {}
                typed = play_evidence.typed_chat_segments(
                    play, duration_seconds, typed_owners, typed_authors
                )
                if typed:
                    all_segments = [*all_segments, *typed]
                    logger.info(
                        "process_audio: %d typed chat line(s) joined the "
                        "transcript (session=%s)",
                        len(typed),
                        session_id_str,
                    )

                transcript = merge_attributed_transcript(all_segments)
                if not transcript.strip():
                    raise RuntimeError(
                        "Transcript was empty — audio may have contained no speech."
                    )

                # Persist the structured form alongside the text (#335). The
                # text column stays what the GM edits and the UI renders; these
                # rows are what erasure, highlight validation and per-speaker QA
                # query instead of re-parsing that text with a regex.
                #
                # Replaced wholesale on a reprocess, because they describe this
                # transcription run — unlike the transcript and summary, which
                # may carry GM edits and are guarded separately (#397).
                #
                # A fact suggestion names its quote's lines by ``seq`` (#1280),
                # and the new rows are numbered afresh, so the old links would
                # point at the wrong lines and a later erasure could miss them.
                # Its quote goes with the old lines; the run after this one
                # suggests again from the new.
                from app.services import fact_suggestions as _facts

                await _facts.forget_transcript(db, [session.id])
                await db.execute(
                    _delete(TranscriptSegment).where(
                        TranscriptSegment.session_id == session.id
                    )
                )
                for seq, seg in enumerate(order_segments(all_segments)):
                    db.add(
                        TranscriptSegment(
                            session_id=session.id,
                            seq=seq,
                            track_owner_id=str(seg.get("track_owner_id") or ""),
                            speaker_label=seg["speaker"],
                            start_seconds=float(seg["start"]),
                            end_seconds=float(seg.get("end", seg["start"])),
                            text=seg["text"],
                            # One shape for every provider (#352) — measured
                            # spans from a forced-alignment server, estimated
                            # ones from a server without it, each word saying
                            # which it is. ``None`` rather than ``[]`` when
                            # there are none, so a row from a provider that
                            # returned no words reads the same as a row written
                            # before the column existed: not recorded.
                            words=seg.get("words") or None,
                        )
                    )
                logger.info(
                    "process_audio: persisted %d transcript segment(s) (session=%s)",
                    len(all_segments),
                    session_id_str,
                )

                # Saved now, before the summary is attempted (#1607). The
                # transcription is the slow half and often the paid one: a
                # summary that fails must not cost it.
                saved_at = _usage_datetime.now(_usage_tz.utc)
                keep_theirs = (
                    await transcript_versions.landed_since(db, session, transcript_seen)
                    and not replace_existing
                )
                if not keep_theirs:
                    session.transcript = transcript
                    session.transcript_updated_at = saved_at
                    # A new transcript, so not the one that was in the bin.
                    session.transcript_trashed_at = None
                    session.transcript_deletion_warned_at = None
                # Write-once (#791): the retention clock starts when the
                # recording is first transcribed and a reprocess never
                # restarts it. It is how long we have held this recording,
                # not when its transcript was last rewritten.
                if session.audio_processed_at is None:
                    session.audio_processed_at = saved_at
                # Kept with the text, for a summary that has to be written from
                # it later (#1794).
                findings = {
                    "losses": losses.as_record(),
                    "hallucinations": hallucination_drops,
                    "names": name_snaps,
                    "vocabulary_style": vocabulary_style,
                }
                # A version (#1491): a reprocess keeps the old one as a version
                # the GM can put back, the last five of them. Its date is also
                # how a retry knows this run got this far.
                if keep_theirs:
                    # A GM wrote the transcript while this ran (#1608). Theirs
                    # stays and the summary is written from it; this one is
                    # kept as a version they can put back.
                    logger.warning(
                        "process_audio: session %s was given a transcript while "
                        "this run was transcribing; keeping that one",
                        session_id_str,
                    )
                    await transcript_versions.record_behind(
                        db,
                        session,
                        text=transcript,
                        source=TRANSCRIPT_SOURCE_PIPELINE,
                        created_at=saved_at,
                        findings=findings,
                    )
                    transcript = session.transcript
                else:
                    await transcript_versions.record(
                        db,
                        session,
                        source=TRANSCRIPT_SOURCE_PIPELINE,
                        created_at=saved_at,
                        findings=findings,
                    )
                await db.commit()
                usage_transcript_saved = True

                await _publish(
                    transcript=transcript,
                    all_segments=all_segments,
                    hallucination_drops=hallucination_drops,
                    name_snaps=name_snaps,
                    vocabulary_style=vocabulary_style,
                    transcription_losses=losses.as_record(),
                    play=play,
                )

            except _AsrShouldRequeue:
                # Ahead of the generic handler on purpose, and now for two
                # reasons. "Come back later" is not a failure, so marking the
                # session `failed` would show the GM a red banner and a Retry
                # button for a queue that is already going to retry itself —
                # which is how one busy evening becomes two copies of every
                # recording. And the handler below writes a usage row (#357):
                # a re-queued run has consumed nothing — no transcription
                # completed, no LLM call was made — so a `failed` row for it
                # would be a charge for work that never happened, repeated
                # every twenty seconds for as long as the queue is full.
                #
                # The attempt that eventually runs writes the row for what it
                # actually cost, and `retry_count` on that row is where the
                # waiting shows up.
                raise
            except recording_runs.RunReplaced:
                logger.warning(
                    "process_audio: session %s was stopped, or run again, while "
                    "this was at work; nothing more of it is saved",
                    session_id_str,
                )
                await db.rollback()
                session = await db.get(Session, _uuid.UUID(session_id_str))
                if session is not None:
                    await _record_usage(USAGE_STATUS_FAILED)
                    await db.commit()
            except Exception as exc:
                error_msg = failure_message(exc)
                logger.error(
                    "process_audio failed: session=%s error=%s",
                    session_id_str,
                    error_msg,
                )
                # Whatever was half written goes with the failure. It also
                # clears a database error, after which nothing else could be
                # saved and the session would stay on "processing" (#1605).
                await db.rollback()
                session = await db.get(Session, _uuid.UUID(session_id_str))
                if session is None:
                    raise
                # Another run's state isn't this one's to change.
                quiet = will_retry(self, exc) or await recording_runs.is_replaced(
                    db, session, run
                )
                if not quiet:
                    session.audio_processing_status = AudioProcessingStatus.failed
                    session.audio_processing_error = error_msg

                # ── Usage telemetry: the row (#357) ──────────────────────────
                # A failed run still cost money. Transcription is the expensive
                # half and it completes long before most failures do, so
                # recording only successes would under-report exactly the
                # deployments that are having trouble — and a retry storm, the
                # most expensive thing this pipeline can do, would be invisible.
                await _record_usage(USAGE_STATUS_FAILED)
                # ─────────────────────────────────────────────────────────────

                await db.commit()

                # The GMs hear about it, in Wayside Table; the channel does not
                # (D96). It used to be a notice to the whole table (#372), for
                # a problem only a GM can act on. Not while another attempt is
                # coming: the session is still processing until the last one.
                if not quiet:
                    await _notify_gms_processing_failed(db, session)
                raise
            finally:
                # A no-op on the ordinary path — the ASR phase released it
                # already — and the safety net for anything that failed between
                # taking the slot and reaching the transcriber. The lease would
                # expire on its own within five minutes, but five minutes of a
                # one-slot GPU is a whole session's delay for the next GM in
                # the queue.
                await provider_slots.release(asr_lease)

    try:
        asyncio.run(
            recording_runs.carry(
                session_id_str, _run(), by_administrator=by_administrator
            )
        )
    except _AsrShouldRequeue as requeue:
        # Not a failure, and deliberately not reported as one: the session stays
        # `processing`, and the GM's page shows the queue position rather than
        # an error they could not act on anyway.
        if not recording_runs.wait_turn(
            self, session_id_str, requeue.reason, requeue.countdown
        ):
            logger.error(
                "process_audio: session=%s waited too long (%s)",
                session_id_str,
                requeue.reason,
            )
            asyncio.run(
                _record_audio_queue_timeout(session_id_str, requeue.reason, run)
            )
            raise


def will_retry(task, exc: Exception) -> bool:
    """Is Celery about to run *task* again because of *exc*?

    The recording tasks' ``autoretry_for`` and ``max_retries``, read back: a
    failure that is about to be retried is not one to show a GM yet (#1607).
    """
    import httpx

    return (
        isinstance(exc, (httpx.TransportError, TimeoutError, ConnectionError))
        and not task.request.called_directly
        and task.request.retries < task.max_retries
    )


def failure_message(exc: Exception) -> str:
    """What a failed recording tells its GMs about *exc*.

    A database error's own text quotes the statement and its values, which here
    are lines of the transcript, so it is never stored or shown.
    """
    from sqlalchemy.exc import SQLAlchemyError

    if isinstance(exc, SQLAlchemyError):
        return (
            "Wayside Table couldn't save this recording's results. The recording "
            f"is safe. Try again. (Details: {type(exc).__name__})"
        )
    return str(exc)


async def transcript_saved_by_run(
    db, session, *, from_transcript: bool = False
) -> bool:
    """Did the current run of *session*'s audio get as far as its transcript?

    A run saves its transcript as a ``pipeline`` version before it writes the
    summary, so one dated since the run was queued is this run's own. The
    transcript's own date will not do: a GM's edit moves it. *from_transcript*
    is the caller's word for it, for a Try again, which restarts the clock. The
    session keeps it too, for the Try again after that one (#1868).
    """
    if (
        not (getattr(session, "transcript", None) or "").strip()
        or getattr(session, "transcript_trashed_at", None) is not None
    ):
        return False
    if from_transcript or getattr(session, "audio_processing_from_transcript", False):
        return True
    started = getattr(session, "audio_processing_started_at", None)
    if started is None:
        return False

    from sqlalchemy import select

    from app.models.session_transcript_version import (
        SOURCE_PIPELINE,
        SessionTranscriptVersion,
    )

    return (
        await db.scalar(
            select(SessionTranscriptVersion.id)
            .where(
                SessionTranscriptVersion.session_id == session.id,
                SessionTranscriptVersion.source == SOURCE_PIPELINE,
                SessionTranscriptVersion.created_at >= started,
            )
            .limit(1)
        )
    ) is not None


async def _saved_segments(db, session) -> list[dict]:
    """The stored transcript lines, in the shape the summary stage reads."""
    from sqlalchemy import select

    from app.models.transcript_segment import TranscriptSegment
    from app.services.room_recording import _line_dict

    rows = await db.scalars(
        select(TranscriptSegment)
        .where(TranscriptSegment.session_id == session.id)
        .order_by(TranscriptSegment.seq)
    )
    return [_line_dict(row) for row in rows]


async def _play_record(db, session):
    """The session's Foundry play record, or an empty one. Never raises."""
    import logging

    from app.services import play_evidence

    try:
        return await play_evidence.load(db, session)
    except Exception as exc:  # noqa: BLE001 - it only helps the summary
        logging.getLogger(__name__).warning(
            "process_audio: play record unavailable (session=%s): %s",
            session.id,
            type(exc).__name__,
        )
        return play_evidence.PlayEvidence()


async def _record_audio_queue_timeout(
    session_id_str: str, reason: str, run: str | None = None
) -> None:
    """Mark a session failed after it never got onto the transcriber (#356).

    Deliberately worded as a capacity problem rather than a transcription one:
    nothing was wrong with the recording, and the operator — not the GM — is
    the one who can fix it. *reason* carries which wall it kept hitting, because
    "our cap was full" and "the service kept saying 429" point an admin at
    different settings.
    """
    import logging
    import uuid as _uuid

    from app.database import task_session
    from app.models.session import AudioProcessingStatus, Session
    from app.services import provider_slots

    message = (
        f"Waited for a turn on the transcription service and never got one "
        f"({reason}). It is either down or permanently saturated — ask your "
        f"admin to check it, then run this again. Nothing was lost; the "
        f"recording is still here."
    )
    try:
        async with task_session() as db:
            session = await db.get(Session, _uuid.UUID(session_id_str))
            # Another run may have finished, or the recording may have been
            # binned, while this one waited (#1605).
            if (
                session is None
                or session.audio_processing_status != AudioProcessingStatus.processing
                or await recording_runs.is_replaced(db, session, run)
            ):
                return
            session.audio_processing_status = AudioProcessingStatus.failed
            session.audio_processing_error = message
            await db.commit()
            # Same as the generic failure path: the GMs, in the app (D96).
            await _notify_gms_processing_failed(db, session)
        await provider_slots.clear_session_wait(session_id_str)
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).error(
            "process_audio: could not record the queue timeout for session=%s: %s",
            session_id_str,
            exc,
        )


async def _summarise_and_publish(
    db,
    session,
    *,
    campaign,
    campaign_name,
    game_system,
    whisper_cfg,
    llm_cfg,
    transcript,
    all_segments,
    identities,
    speaker_legend,
    hallucination_drops,
    name_snaps,
    vocabulary_style,
    usage_meter,
    record_usage,
    play,
    session_dir,
    speakers,
    silent_tracks,
    track_count,
    first_time,
    attendance_user_ids=None,
    transcription_losses=None,
    run=None,
) -> None:
    """The summary stage of a recording, shared by both pipelines (#1541).

    ``process_audio`` (Discord) and ``summarise_session`` (a room recording,
    once its voices are named) both end here, so the summary, its run record,
    the highlights, the attendance proposals, the usage row, the notices and the
    fan-out cannot drift apart. Nothing in this body is specific to either: what
    differs is passed in.

    The transcript is already saved, by whoever made it, and is not written
    here: a GM may have edited it while the summary was being written.
    *attendance_user_ids*, when given, proposes attendance from those members
    rather than from Discord ids. Commits the session.
    """
    import json as _json
    import logging

    from app.models.session import AudioProcessingStatus
    from app.models.session_usage import USAGE_STATUS_SUCCEEDED
    from app.services import play_evidence
    from app.services.highlight_finder import anchor_highlights, extract_highlights
    from app.services.recorded_tracks import merge_uncaptured_members
    from app.services.summary_writer import summarise
    from app.services.settings_service import (
        SUMMARISATION_MODE_BEATS,
        get_summarisation_mode,
    )
    from app.services.usage_meter import meter_scope

    logger = logging.getLogger(__name__)
    session_id_str = str(session.id)
    _record_usage = record_usage

    from app.services.summary_writer import SummarisationRecord

    summarisation_record = SummarisationRecord(
        # Stamped before generation, from both sides of the
        # pipeline (#358). This is the only place that knows the
        # ASR config as well as the LLM one, so it is the only
        # place that can record "quote timings on this summary were
        # estimated" alongside "the schema was not enforced".
        # `summarise` tops up the LLM side for every other caller.
        capability_gaps=await _resolve_capability_gaps(whisper_cfg, llm_cfg),
        # What the filter took out of the transcript this summary is
        # about to be written from (#569). Seeded here because this
        # is the only caller that transcribes, and therefore the only
        # one for which the question has an answer.
        hallucination_drops=hallucination_drops,
        # And which names it had to correct on the way (#579), for
        # the same reason: a GM comparing a summary against their
        # memory of the session should be able to see that the
        # transcript behind it says "Viq" because 22 mentions were
        # snapped, not because the decoder ever got it right.
        name_snaps=name_snaps,
        # Which mechanism the campaign's names rode in on (#577),
        # captured above before a single request was made. The
        # point of the switch is a comparison, and a comparison
        # nobody can attribute afterwards is an anecdote: this is
        # what lets "were the names better this month?" be answered
        # from the runs rather than from someone's memory of when
        # they changed the setting.
        vocabulary_style=vocabulary_style,
        # The speech the transcript is missing (#1609).
        transcription_losses=transcription_losses,
    )
    # ── Whose pronouns the writer is told (#999) ─────────────────
    # The players', their characters' and those of the wiki's
    # people this transcript names, each kind labelled, read now
    # rather than stored: nothing of it is kept on the run, so a
    # change or a deleted account leaves no copy here. Never
    # raises — a recap without it is the recap every release
    # before this one wrote.
    from app.services import pronoun_context, summary_style

    pronoun_notes = await pronoun_context.notes(
        db,
        session.campaign_id,
        world_text=transcript,
        identities=identities,
        context=f"session={session_id_str}",
    )
    # ── Usage telemetry: the LLM phase (#357) ────────────────────
    # Everything under this scope is counted — beat extraction, the
    # critic, every chunk of prose — without any of them knowing.
    truncations_before = usage_meter.prompt_truncations
    with meter_scope(usage_meter):
        summary = await summarise(
            transcript,
            campaign_name,
            game_system,
            llm_cfg,
            session.canonical_names or [],
            speaker_legend=speaker_legend,
            identities=identities,
            record=summarisation_record,
            # The one-release rollback lever (#334). Defaults to the
            # verified path; an operator has to choose otherwise.
            use_beats=(await get_summarisation_mode(db) == SUMMARISATION_MODE_BEATS),
            pronoun_notes=pronoun_notes,
            style=summary_style.of(campaign),
            # Only when there is a record, so a session with no
            # Foundry play calls it exactly as before (#1382).
            **({"play": play} if play else {}),
        )
    # ─────────────────────────────────────────────────────────────
    # Did any summarisation call report reading far less than was
    # sent? Logged before; kept on the run now (#1187).
    summarisation_record.prompt_truncated = (
        usage_meter.prompt_truncations > truncations_before
    )

    await recording_runs.check(db, session, run)

    # The events the summary was built from, kept (#332, #333).
    # They used to live for the length of this task and then not
    # exist, which meant a beat "flagged rather than dropped" was
    # flagged only into a log nobody reads.
    summarisation_run = await _persist_summarisation_run(
        db,
        session,
        record=summarisation_record,
        identities=identities,
        model=llm_cfg.model,
    )

    from app.models.session_summary_version import SOURCE_PIPELINE
    from app.services import summary_recompose_service as recompose
    from app.services import summary_versions

    session.summary = summary
    # Every write of the summary is a version (IS-379), committed
    # with it below. A reprocess or a retry is a new one, not an
    # overwrite of the old: the GM can put the old one back.
    summary_versions.record(
        db,
        session,
        source=SOURCE_PIPELINE,
        run_id=(summarisation_run.id if summarisation_run is not None else None),
    )
    session.audio_processing_status = AudioProcessingStatus.ready
    session.audio_processing_error = None
    if getattr(session, "summary_recompose_status", None) == recompose.STATUS_FAILED:
        # What went wrong with the summary before this one no longer matters.
        session.summary_recompose_status = None
        session.summary_recompose_error = None
    # Wiki-suggestion generation no longer starts here (#610) — it
    # used to be queued by this task's own fan-out call below, so
    # `pending` was set eagerly in the same transaction as the
    # transcript. Now nothing queues it until a GM approves the
    # session (or presses "Suggest wiki updates" manually), so
    # setting `pending` here would leave the session claiming
    # work that nobody will ever pick up — the exact #413 failure
    # shape, self-inflicted. Left at whatever it already was
    # (None on a first transcription).

    # ── Quote board / session highlights (#116) ───────────────────
    # Best-effort: a highlight failure must never fail audio
    # processing or change audio_processing_status. Idempotent on
    # reprocessing via delete-then-reinsert (so a retry never
    # duplicates rows). Never log quote/transcript text — counts only.
    try:
        from sqlalchemy import delete as _delete

        from app.models.session_highlight import (
            HighlightKind,
            SessionHighlight,
        )

        max_quotes = campaign.highlights_max_quotes if campaign is not None else 5
        # The run's second LLM phase, metered onto the same meter
        # (#357). A separate scope rather than one wrapping both,
        # because a stretch of database work sits between them and
        # counting it as LLM time would inflate the number a
        # self-hoster reads as GPU occupancy.
        with meter_scope(usage_meter):
            highlights_result = await extract_highlights(
                transcript,
                campaign_name,
                game_system,
                llm_cfg,
                max_quotes=max_quotes,
                # A key moment is a sentence about someone (#999).
                pronoun_notes=pronoun_notes,
                # Quotes within ten seconds of a bookmark go first
                # (D353).
                **({"bookmarks_s": play.bookmarks_s} if play.bookmarks_s else {}),
            )
        highlights = highlights_result.highlights
        if highlights_result.failed_windows:
            # A partial result (#614) — at least one window never
            # returned usable data, even after extract_highlights'
            # own retry. This is the case the empty-result guard
            # below does NOT cover and used to get wrong: on the
            # session that motivated this fix, one window of two
            # was rejected as too large for the endpoint's context
            # window, the retry also failed, and the *nonempty*
            # result that came back — real quotes, just only from
            # the other window — was written by the delete-then-
            # reinsert below as if it were the whole board. It
            # replaced a full, previously-good quote board with one
            # built from the last twenty minutes of the session,
            # and the delete had already destroyed the original by
            # the time anyone could tell. Skipping the replace here
            # keeps whatever was already stored instead.
            logger.warning(
                "recording: highlight extraction partially "
                "failed (session=%s): %d window(s) never returned "
                "usable data — keeping any existing highlights "
                "rather than replacing them with an incomplete "
                "board",
                session_id_str,
                highlights_result.failed_windows,
            )
        elif not highlights:
            # Extraction yielded nothing. Deliberately do NOT run the
            # delete below: extract_highlights returns [] both when
            # the model genuinely found nothing AND when the response
            # failed to parse (#279), so wiping here would destroy a
            # good set from an earlier successful run on every retry.
            # extract_highlights logs the parse-failure case at
            # WARNING, which distinguishes the two.
            logger.warning(
                "recording: extracted 0 highlights (session=%s) — "
                "keeping any existing highlights rather than clearing "
                "them; see preceding log line for whether this was a "
                "parse failure or a genuinely empty result",
                session_id_str,
            )
        else:
            # The quote text is verified; the speaker and timestamp
            # printed beside it on the quote board were not. Take
            # both from the utterance the words came from (#346).
            # Done here, not above, so that anchoring dropping every
            # quote is not mistaken for "extraction found nothing".
            highlights, anchoring = anchor_highlights(highlights, all_segments)
            # Anchoring may have moved a quote's stamp; the
            # bookmarked ones lead on the corrected one (D353).
            highlights = play_evidence.bookmarked_first(highlights, play.bookmarks_s)
            if anchoring.total:
                logger.info(
                    "recording: highlight anchoring (session=%s): %s",
                    session_id_str,
                    anchoring.summary,
                )

            # A quote of somebody erased since the transcript was saved (#1582).
            # Held until these rows are committed, so an erasure either has
            # been seen here or finds them.
            # In a savepoint: a database error here must not take the finished
            # summary with it (#1628).
            async with db.begin_nested():
                await member_erasure.lock(db, session.campaign_id)
                await db.refresh(session, ["erasure_notes"])
                highlights = await _without_erased_quotes(
                    db, session, highlights, all_segments, identities
                )

                # Delete-then-reinsert, but never over the GM's own work
                # (#397). The delete was previously by session_id alone,
                # so a reprocess destroyed hand-edited rows, approved
                # rows, and any highlight the GM had added manually —
                # silently, and with no way to get them back.
                await db.execute(
                    _delete(SessionHighlight).where(
                        SessionHighlight.session_id == session.id,
                        SessionHighlight.approved.is_(False),
                        SessionHighlight.edited_by_id.is_(None),
                    )
                )
                for h in highlights:
                    db.add(
                        SessionHighlight(
                            session_id=session.id,
                            campaign_id=session.campaign_id,
                            kind=HighlightKind(h["kind"]),
                            speaker=h.get("speaker"),
                            text=h["text"],
                            timestamp_ref=h.get("timestamp_ref"),
                            approved=False,
                        )
                    )
            logger.info(
                "recording: extracted %d highlights (session=%s)",
                len(highlights),
                session_id_str,
            )
    except Exception as hl_exc:
        logger.warning(
            "recording: highlight extraction failed (session=%s): %s",
            session_id_str,
            type(hl_exc).__name__,
        )

    # ── Attendance auto-fill from recording speakers (#114) ───────
    # Best-effort and mode-aware: propose (default) / auto_apply /
    # off, per campaign.attendance_autofill. Reads presence.json
    # (silent in-channel member IDs) from the session dir so a manual
    # reprocess still has it. Non-fatal — wrapped in a savepoint so a
    # failure never rolls back the transcript nor changes
    # audio_processing_status. Idempotent (delete-then-reinsert).
    # Never logs names/text — counts only.
    try:
        from app.services.attendance_service import (
            generate_attendance_proposals,
            generate_attendance_proposals_for_members,
        )

        presence_file = session_dir / "presence.json"
        if presence_file.exists():
            _presence = _json.loads(presence_file.read_text())
            uncaptured_member_ids = (
                [str(x) for x in _presence] if isinstance(_presence, list) else []
            )
        else:
            uncaptured_member_ids = []

        # A track the backend dropped for silence puts its owner in
        # the same state as one the bot declined to upload: present,
        # never captured. Only the bot's own drops reached this list
        # (#425).
        uncaptured_member_ids = merge_uncaptured_members(
            uncaptured_member_ids, silent_tracks
        )

        async with db.begin_nested():
            if attendance_user_ids is not None:
                att_counts = await generate_attendance_proposals_for_members(
                    db, session, campaign, attendance_user_ids
                )
            else:
                att_counts = await generate_attendance_proposals(
                    db,
                    session,
                    campaign,
                    speakers,
                    uncaptured_member_ids,
                )
        logger.info(
            "recording: attendance autofill (session=%s) %s",
            session_id_str,
            att_counts,
        )
    except Exception as att_exc:
        logger.warning(
            "recording: attendance autofill failed (session=%s): %s",
            session_id_str,
            type(att_exc).__name__,
        )

    # ── Retention: a documented no-op now (#119, #427, #834) ──────
    # Binning moved to the GM's approval — see
    # apply_post_processing_audio_retention's docstring. The call
    # stays so this pipeline stage is still visible here.
    await apply_post_processing_audio_retention(db, session, campaign, session_dir)

    # ── Usage telemetry: the row (#357) ──────────────────────────
    # Written inside the same transaction as the transcript, but in
    # its own savepoint, so a telemetry failure cannot take the
    # summary down with it.
    await _record_usage(USAGE_STATUS_SUCCEEDED)
    # ─────────────────────────────────────────────────────────────

    await db.commit()

    # The two in-app rows this moment produces (#655), written
    # after the commit that made them true. Different audiences and
    # different jobs: the GMs have a transcript to sign off, and
    # everyone has a recap to read. Best-effort — the transcript is
    # saved, and no notification is worth failing the task that
    # saved it.
    try:
        from app.models.notification import NotificationKind
        from app.services import notification_service

        await notification_service.notify_campaign(
            db,
            kind=NotificationKind.transcript_ready,
            campaign_id=session.campaign_id,
            subject_type="session",
            subject_id=session.id,
            gm_only=True,
        )
        await notification_service.notify_campaign(
            db,
            kind=NotificationKind.summary_ready,
            campaign_id=session.campaign_id,
            subject_type="session",
            subject_id=session.id,
        )
        await db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "recording: could not record notifications for " "session=%s: %s",
            session_id_str,
            exc,
        )

    # Single fan-out point for "summary is now available": recap
    # email, storyline chapter, and title
    # suggestions. This is the initial transcription, so
    # first_time=True fires the once-only side effect (the recap
    # email) too. Wiki-suggestion generation is deliberately NOT
    # part of this call — see the comment above and #610.
    from app.services.summary_events import on_session_summary_available

    enqueue_failures = on_session_summary_available(
        session_id_str, str(session.campaign_id), first_time=first_time
    )

    # #380 — the four tasks with no status of their own get theirs
    # written here, at the moment they are handed to the broker, so
    # "queued" is visible before any of them starts and a refused
    # enqueue is visible instead of silent.
    await pst.record_fanout(
        db, session.id, first_time=first_time, failed=enqueue_failures
    )

    # Facts the session may have changed (#1280): its own task,
    # queued last and outside the fan-out, so that nothing about
    # it can fail or slow the summarisation that has just
    # finished. A broker that refuses it is logged and ignored;
    # the backfill finds the session later.
    try:
        from app.tasks.fact_tasks import suggest_fact_changes

        suggest_fact_changes.delay(session_id_str)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "recording: could not queue fact suggestions for " "session=%s: %s",
            session_id_str,
            exc,
        )

    # Nothing goes to Discord here (D96). The summary reaches the
    # campaign's channel when a GM approves it — the approve
    # endpoint is the first and only post — and until then the
    # table reads it in Wayside Table. The GMs were told above, by
    # the transcript_ready row; Home's "Needs you" lists the same
    # summary until it is approved (`attention_service`).
    word_count = len(transcript.split())
    logger.info(
        "recording processed: session=%s words=%d speakers=%d",
        session_id_str,
        word_count,
        track_count,
    )


async def _notify_gms_processing_failed(db, session) -> None:
    """Tell each GM of the campaign, in Wayside Table, that a recording failed (D96).

    Both of ``process_audio``'s failure paths end here — a run that raised, and
    one that never got a turn on the transcriber (#356). Until D96 they
    published ``session_summarised`` with an ``error``, and the bot posted a
    "Summary Failed" notice to the campaign's channel (#372): to the whole
    table, about something only a GM can retry. Nothing goes to the channel
    now; since lane 10 (#736) this row is also what a GM's DM or email
    carries, per their own settings (D151).

    Called after the commit that marked the session failed, so the row is
    written about a failure that is already true. Best-effort: the failure is
    recorded on the session whatever happens here, and a notification is never
    worth masking the error that is about to be re-raised.
    """
    import logging

    try:
        from app.models.notification import NotificationKind
        from app.services import notification_service

        await notification_service.notify_campaign(
            db,
            kind=NotificationKind.transcript_failed,
            campaign_id=session.campaign_id,
            subject_type="session",
            subject_id=session.id,
            gm_only=True,
        )
        await db.commit()
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).warning(
            "process_audio: could not tell the GMs of a failure (session=%s): %s",
            getattr(session, "id", None),
            exc,
        )


# ── Configurable retention enforcement (#119) ─────────────────────────────────


async def apply_post_processing_audio_retention(
    db, session, campaign, session_dir
) -> bool:
    """A documented no-op. Nothing bins audio here any more (#834).

    Called on the success path of ``process_audio`` once the transcript and
    summary are saved — the call is kept so a reader following that path still
    lands here, on the explanation of why it does nothing.

    ## History

    Until #427 this used to ``shutil.rmtree`` the per-speaker WAV directory the
    moment the transcript was written, on the reasoning that "there is nothing
    left to approve or reprocess". That reasoning is wrong in the case that
    matters: there is always something to reprocess, because *the pipeline
    changes*. It cost a real session — the Shifting Caverns audio was destroyed
    27 seconds after its transcript was written, an hour before the GM approved
    anything. #427 changed the mode to **trash on success** instead: mark
    ``audio_trashed_at`` and leave the bytes on disk for a grace period, rather
    than delete them outright.

    That was still wrong, just less destructively so. "Move it to the trash once approved" is
    what the setup wizard and the Privacy page have always told a self-hoster
    the default does, and trashing the moment ``process_audio`` succeeds —
    before any GM has read the summary — is not that: it broke reprocessing a
    disputed or wrong transcript before anyone had seen it, which is exactly
    what the recording architecture keeps audio around for.

    #834 moves the trigger to where the product always said it was: the GM's
    approval, ``POST /sessions/{id}/approve`` in ``app.routers.sessions``. This
    function therefore never trashes anything now, under any mode — a
    successfully transcribed recording stays ``ready`` until it is approved,
    however long that takes; the instance cap does not limit it (#1590).
    ``retain_days`` was never this function's concern: it always binned on the
    nightly sweep's own schedule, approval or not (see ``retention.
    audio_window_catches``), and #834 does not change that.

    Returns ``False``, always.
    """
    return False


@celery_app.task(
    name="app.tasks.reminder_tasks.process_recording_test",
)
def process_recording_test(test_id: str) -> None:
    """Transcribe and summarise one Test the bot run (D124, #824).

    The same pieces a session's recording goes through — the campaign's own
    transcription and summary models where it has them, the VAD trim, the
    hallucination filter, the attributed merge — then a short summary prompt.
    The audio is deleted the moment it is transcribed (D150).

    **Calls nothing that notifies**: no ``notify``, no bot event, no wiki
    suggestions, no highlights, no storyline. A test is not a session. No
    retries either: a test that fails has found what it was run to find, and
    the GM reads why. See ``app.services.recording_test_service``.
    """
    import asyncio

    from app.services import recording_test_service

    asyncio.run(recording_test_service.run_in_task(test_id))


# The worker used to queue ``backfill_journal_entries`` as it started. The
# journal entry stopped (D98), so nothing is queued at start any more.


async def _resolve_capability_gaps(whisper_cfg, llm_cfg) -> list[dict] | None:
    """Both sides' declared gaps, for stamping on the run about to be made (#358).

    Returns ``None`` — "not recorded" — rather than ``[]`` if resolution fails,
    because an empty list is a positive claim that the configuration had no
    gaps, and a stored provider name this build does not know is not evidence of
    that. Never raises: a summary must not be lost over its provenance.

    Async since #352, because the ASR side is discovered from the endpoint
    rather than declared. The probe is cached and the transcription that just
    finished warmed it, so in practice this costs nothing — but it must not
    depend on having been called after ASR, because the value it stamps is read
    back months later as a record of what the configuration could do.
    """
    from app.providers.asr import resolve_capabilities
    from app.providers.registry import llm_provider_for, asr_provider_for
    from app.services.capability_service import (
        derive_capability_gaps,
        gaps_as_dicts,
    )

    try:
        asr = await resolve_capabilities(asr_provider_for(whisper_cfg))
        llm = llm_provider_for(llm_cfg).capabilities
        return gaps_as_dicts(
            derive_capability_gaps(asr=asr, llm=llm, llm_config=llm_cfg)
        )
    except Exception as exc:  # noqa: BLE001 — provenance must not cost a summary
        logger.warning("process_audio: could not resolve capability gaps: %s", exc)
        return None


async def _persist_summarisation_run(
    db,
    session,
    *,
    record,
    identities,
    model: str,
):
    """Store the events a summary was built from, the verdict on each, and
    whether the model ran out of budget before finishing the prose (#338).

    Returns the run, or None when none was recorded — the summary version
    process_audio writes names it (IS-379).

    Best-effort by design: a failure here must not fail audio processing. The
    summary is the thing the GM asked for, and losing it because a provenance
    write failed would trade a small gap for a large one. Logged loudly instead.

    Runs are appended, never replaced. A session can be summarised more than
    once — retry, admin reprocess, an erasure regenerate — and two runs over the
    same audio genuinely differ (#423), so overwriting would destroy the record
    of what an earlier summary was actually built from, at exactly the moment a
    GM is trying to compare.
    """
    # Every run gets a row.
    #
    # This used to skip a run with no beats, reasoning that an empty row "later
    # reads as a run that found no events". That was true when the only columns
    # were counts — an empty row was genuinely ambiguous between "the prose
    # fallback ran" and "beats were extracted and all of them failed".
    #
    # `used_beats` removes the ambiguity (#333), and once it does, skipping is
    # strictly worse: the prose fallback is the case where chronology and
    # attribution were *trusted rather than checked*, which is the exact thing
    # this milestone exists to eliminate — and it was the one case that left no
    # trace. "Validation results recorded per session so accuracy can be tracked
    # over time" cannot mean anything if the sessions that skipped validation
    # are invisible.
    if record is None:
        return None

    from app.models.session_beat import SessionBeat, SummarisationRun

    try:
        # A savepoint, not a bare try/except (#332). Catching the exception is
        # not enough to keep the promise this function's docstring makes: a
        # `flush()` that raises leaves the AsyncSession needing a rollback, and
        # swallowing the error does not clear that. The next `commit()` — the one
        # at the end of process_audio that writes the transcript and the summary
        # — would then raise PendingRollbackError, so a failure to record
        # *provenance* would destroy the artifact the GM actually asked for.
        # Exactly backwards, and the attendance block a few hundred lines below
        # already had this right.
        async with db.begin_nested():
            run = SummarisationRun(
                session_id=session.id,
                model=model or None,
                # Stored as it was used, not as it would be recomputed. A member's
                # active character can change (#330), so re-deriving this later
                # would describe the session with names nobody used at the time.
                speaker_legend=[
                    {
                        "owner_id": ident.owner_id,
                        "label": ident.label,
                        "role": ident.role,
                        "display_name": ident.display_name,
                        "characters": list(ident.characters),
                    }
                    for ident in (identities or [])
                ],
                beats_extracted=len(record.validations),
                beats_valid=sum(1 for v in record.validations if v.ok),
                extraction_passes=record.extraction_passes or 1,
                # The prose stopped at the model's output cap somewhere in this run
                # (#338). Orthogonal to the beat counts: the events can be complete
                # and verified while the summary written from them is still cut off.
                truncated=bool(record.truncated),
                # All three were computed on every run and then discarded (#332,
                # #333, #334). Without them a GM reading their summary cannot
                # tell a verified run from a trusted one, and nobody can tell
                # whether the milestone's checks are actually running.
                used_beats=bool(record.used_beats),
                unsupported_sentences=int(record.unsupported_sentences or 0),
                schema_degraded=bool(record.schema_degraded),
                # Stamped on the record before generation started (#358), so
                # this describes the configuration that wrote the summary
                # rather than the one in force whenever it is next read.
                capability_gaps=record.capability_gaps,
                # What the hallucination filter took out of the transcript this
                # summary was written from (#569), per rule. None from any caller
                # that did not transcribe — a re-summarisation reads a transcript
                # that was already filtered on the run that produced it, and
                # writing 0 there would claim a measurement nobody made.
                hallucination_drops=record.hallucination_drops,
                transcription_losses=record.transcription_losses,
                # Which character names the transcript had to be corrected to,
                # and how often (#579). None from any caller that did not
                # transcribe, for the same reason as the line above: a
                # re-summarisation reads a transcript that was corrected on the
                # run that produced it, and `{}` there would claim this run
                # looked and found nothing.
                name_snaps=record.name_snaps,
                # Which windows the summariser never returned anything for
                # (#572). None from a run that did not take the beats path at
                # all — there were no windows for it to lose — and `[]` from one
                # where every window was read.
                windows_failed=record.windows_failed,
                # How many beats dedupe collapsed (#588). None from a run that
                # never extracted beats, where `0` would claim dedupe ran.
                beats_collapsed=record.beats_collapsed,
                # The summary ended on a bare "What's next?" and the heading was
                # removed (#595) — the prompt did not hold for this model.
                hook_dropped=bool(record.hook_dropped),
                # Which mechanism biased this run's transcription (#577). None
                # from any caller that did not transcribe, for the same reason:
                # the style in force today says nothing about the transcript a
                # re-summarisation is reading.
                vocabulary_style=record.vocabulary_style,
                # How many windows the transcript was read in, and whether a
                # truncated prompt was detected (#1187). What the session page
                # says about the summary comes from these, not from the
                # capability gaps, which describe what could have gone wrong.
                windows_read=record.windows_read,
                prompt_truncated=record.prompt_truncated,
                # How the campaign asked for it to be written (#1869).
                summary_length=record.style.length if record.style else None,
                summary_instructions=(
                    record.style.instructions if record.style else None
                ),
            )
            db.add(run)
            await db.flush()

            for result in record.validations:
                beat = result.beat
                db.add(
                    SessionBeat(
                        run_id=run.id,
                        t_start=float(beat.t_start),
                        t_end=float(beat.t_end),
                        actors=list(beat.actors),
                        kind=beat.kind,
                        summary=beat.summary,
                        evidence_seconds=[int(e) for e in beat.evidence],
                        narrated=bool(beat.narrated),
                        # The validator's own words. Empty means it passed.
                        problems=list(result.problems),
                        # What it corrected so the beat *could* pass — a
                        # re-anchored time range, mostly (#333).
                        repairs=list(result.repairs),
                    )
                )
            await db.flush()
        logger.info(
            "process_audio: recorded %d beat(s), %d verified, from %d pass(es)%s",
            run.beats_extracted,
            run.beats_valid,
            run.extraction_passes,
            " — the summary prose was truncated at the output cap"
            if run.truncated
            else "",
        )
    except Exception as exc:  # noqa: BLE001 — provenance must not cost a summary
        logger.warning(
            "process_audio: could not record the summarisation run for %s: %s",
            session.id,
            exc,
        )
        return None
    return run


# ── Summary recompose (#424) ──────────────────────────────────────────────────


@celery_app.task(name="app.tasks.reminder_tasks.recompose_session_summary")
def recompose_session_summary(
    session_id: str,
    source_run_id: str,
    corrections: list,
    corrected_by_id: str | None,
    requested_at: str,
    expected_latest_run_id: str | None = None,
    pending_correction_ids: list | None = None,
) -> None:
    """Compose a session's summary again from a run's beats, as a GM corrected
    them (#424). Queued by ``POST .../summarisation-runs/{run_id}/recompose``.

    Compose only — no extraction, no transcription — so this is one to a few
    prose calls, not a pipeline. No automatic retry: a failure is recorded on
    the session and shown to the GM, whose corrections are still saved (D31),
    and a silent second attempt would spend another compose on the same fault.
    Everything else is in ``summary_recompose_service.run_recompose``.

    *pending_correction_ids* is new with D31 and optional, so a message queued
    by the release before it still runs.
    """
    import asyncio

    asyncio.run(
        _recompose_session_summary_async(
            session_id,
            source_run_id,
            corrections,
            corrected_by_id,
            requested_at,
            expected_latest_run_id,
            pending_correction_ids,
        )
    )


async def _recompose_session_summary_async(
    session_id: str,
    source_run_id: str,
    corrections: list,
    corrected_by_id: str | None,
    requested_at: str,
    expected_latest_run_id: str | None = None,
    pending_correction_ids: list | None = None,
) -> None:
    """The task body, separated so a test can await it on its own session."""
    import uuid as _uuid
    from datetime import datetime as _datetime

    from app.database import task_session
    from app.services import summary_recompose_service

    async with task_session() as db:
        await summary_recompose_service.run_recompose(
            db,
            session_id=_uuid.UUID(session_id),
            source_run_id=_uuid.UUID(source_run_id),
            corrections=list(corrections or []),
            corrected_by_id=_uuid.UUID(corrected_by_id) if corrected_by_id else None,
            requested_at=_datetime.fromisoformat(requested_at),
            expected_latest_run_id=(
                _uuid.UUID(expected_latest_run_id) if expected_latest_run_id else None
            ),
            pending_correction_ids=[
                _uuid.UUID(str(row_id)) for row_id in pending_correction_ids or []
            ],
        )
