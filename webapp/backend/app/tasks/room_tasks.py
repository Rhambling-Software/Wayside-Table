"""The two Celery tasks of a room recording (#1541).

``process_room_audio`` joins the parts the browser sent, has the ASR server
separate the voices, and writes the transcript labelled Voice 1, Voice 2, ...
**with no summary**: the GM names the voices first (D394).

``summarise_session`` runs when they do. It is the summary stage of
``process_audio`` (``recording_tasks._summarise_and_publish``), the same function,
so a Discord recording and a room recording cannot drift apart.
"""

from __future__ import annotations

import asyncio
import logging
import random
import uuid

import httpx
from celery.exceptions import Retry as CeleryRetry

from app.services import ai_use, recording_runs
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)

NO_DIARIZATION = (
    "The transcription server can't separate voices. An administrator can update it."
)


async def _run_process_room_audio(
    task, session_id_str: str, run: str | None = None
) -> None:
    from sqlalchemy import delete

    from app.database import task_session
    from app.models.notification import NotificationKind
    from app.models.room_recording import SessionVoice
    from app.models.session import AudioProcessingStatus, Session
    from app.models.session_transcript_version import (
        SOURCE_PIPELINE as TRANSCRIPT_SOURCE_PIPELINE,
    )
    from app.models.session_usage import USAGE_STATUS_FAILED, USAGE_STATUS_SUCCEEDED
    from app.models.transcript_segment import TranscriptSegment
    from app.providers.asr import transcribe_to_completion
    from app.providers.errors import ProviderRateLimitError
    from app.providers.registry import asr_provider_for
    from app.services import (
        campaign_service,
        fact_suggestions,
        member_erasure,
        notification_service,
        play_evidence,
        provider_slots,
        room_recording as rr,
        transcript_versions,
    )
    from app.services.transcript_assembly import (
        merge_attributed_transcript,
        order_segments,
    )
    from app.services.transcript_filter import (
        drop_hallucinations,
        hallucination_drop_counts,
        snap_names,
    )
    from app.services.settings_service import get_whisper_config
    from app.services.speaker_service import voice_label, voice_owner_id
    from app.services.usage_meter import UsageMeter
    from app.services.usage_service import (
        own_keys,
        record_session_usage,
        resolve_asr_identity,
    )
    from app.tasks.recording_tasks import (
        _AsrShouldRequeue,
        _notify_gms_processing_failed,
        resolve_asr_vocabulary,
        resolve_character_aliases,
        resolve_person_names,
        failure_message,
        will_retry,
    )
    from datetime import datetime, timezone

    started = datetime.now(timezone.utc)
    asr_seconds = 0.0
    audio_seconds = 0.0
    asr_identity: tuple = (None, None, None)
    whisper_cfg = None

    async with task_session() as db:
        session = await db.get(Session, uuid.UUID(session_id_str))
        if session is None:
            logger.warning("process_room_audio: session %s not found", session_id_str)
            return
        if session.recording_source != "room":
            logger.warning(
                "process_room_audio: session %s is not a room recording", session_id_str
            )
            return
        if await recording_runs.is_replaced(db, session, run):
            logger.warning(
                "process_room_audio: this run of session %s was stopped, or another "
                "took its place",
                session_id_str,
            )
            return
        if session.transcript_updated_at is not None:
            logger.warning(
                "process_room_audio: session %s already has a transcript; "
                "refusing to overwrite it",
                session_id_str,
            )
            return

        async def _usage(status: str) -> None:
            await record_session_usage(
                db,
                session_id=session.id,
                campaign_id=session.campaign_id,
                started_at=started,
                finished_at=datetime.now(timezone.utc),
                status=status,
                retry_count=int(getattr(task.request, "retries", 0) or 0),
                audio_seconds_submitted=audio_seconds,
                audio_seconds_transcribed=audio_seconds,
                asr_provider=asr_identity[0],
                asr_model=asr_identity[1],
                asr_endpoint_host=asr_identity[2],
                asr_seconds=asr_seconds,
                meter=UsageMeter(),
                **own_keys(whisper_cfg),
            )

        provider_slots.current_session_id.set(session_id_str)
        lease = None
        try:
            whisper_cfg = await get_whisper_config(db, campaign_id=session.campaign_id)
            asr_identity = resolve_asr_identity(whisper_cfg)
            if whisper_cfg is None:
                raise RuntimeError(
                    "Whisper endpoint not configured. Set it in Admin → AI models."
                )
            await ai_use.ask(
                db,
                session.campaign_id,
                "recording.transcript",
                whisper_cfg,
                recording=session,
            )
            campaign = await campaign_service.get_live_campaign(db, session.campaign_id)

            # ── Join the parts into one WAV ─────────────────────────────────
            parts = [p for p in await rr.list_parts(db, session.id) if p.bytes_received]
            inputs = [rr.part_path(session.id, p) for p in parts]
            missing = [p for p in inputs if not p.exists()]
            if not inputs or missing:
                raise RuntimeError(
                    "Wayside Table no longer has the audio of this recording. "
                    "Record or add it again."
                )
            wav = rr.joined_path(session.id)
            await asyncio.to_thread(rr.join_parts, inputs, wav)
            from app.providers.asr import (
                NO_ANSWER,
                audio_duration_seconds,
                forget_capabilities,
            )

            audio_seconds = float(audio_duration_seconds(wav) or 0.0)

            # ── The server must be able to separate voices ──────────────────
            provider = asr_provider_for(whisper_cfg)
            discover = getattr(provider, "discover_capabilities", None)
            caps = await discover() if discover else provider.capabilities
            if not getattr(caps, "answered", True):
                # Not known to be too old: only silent. The task tries again,
                # and asks the server afresh when it does.
                forget_capabilities(whisper_cfg.endpoint_url)
                raise ConnectionError(NO_ANSWER)
            if not getattr(caps, "diarization", False):
                raise RuntimeError(NO_DIARIZATION)

            lease = await provider_slots.acquire_now(
                provider_slots.KIND_ASR,
                caps.name,
                provider_slots.endpoint_host(whisper_cfg.endpoint_url),
                limit=provider_slots.resolve_limit(
                    provider_slots.KIND_ASR, caps.concurrency_limit
                ),
                ttl=provider_slots.ASR_LEASE_TTL_SECONDS,
                renew_every=provider_slots.ASR_RENEW_SECONDS,
                session_id=session_id_str,
            )
            if lease is None:
                raise _AsrShouldRequeue("every transcription slot is in use")

            language = campaign.transcription_language if campaign else None
            vocabulary = await resolve_asr_vocabulary(
                db,
                session.campaign_id,
                whisper_cfg,
                context=f"session={session_id_str}",
            )
            asr_identity = resolve_asr_identity(whisper_cfg)

            import time

            t0 = time.monotonic()
            try:
                result = await transcribe_to_completion(
                    provider,
                    track_id="room",
                    audio_path=wav,
                    language=language,
                    vocabulary=tuple(vocabulary or ()),
                    diarize=True,
                    # A long file is one request; give it the time it needs.
                    max_polls=7200,
                )
            except ProviderRateLimitError as exc:
                raise _AsrShouldRequeue(
                    "the transcription service returned 429", countdown=exc.retry_after
                ) from exc
            finally:
                await provider_slots.release(lease)
                lease = None
            asr_seconds = time.monotonic() - t0

            # ── The same clean-up a Discord transcript gets ─────────────────
            raw = rr.split_by_speaker(result.segments)
            if not raw:
                raise RuntimeError(
                    "Transcript was empty — audio may have contained no speech."
                )
            identities: list = []
            people = await resolve_person_names(
                db,
                session.campaign_id,
                identities,
                context=f"session={session_id_str}",
            )
            kept, hallucinations = drop_hallucinations(
                raw,
                language=language,
                vocabulary=vocabulary if people is not None else (),
                people=people or (),
            )
            if hallucinations:
                logger.info(
                    "process_room_audio: hallucination filter dropped %d of %d "
                    "segment(s) (session=%s) by rule %s",
                    len(hallucinations),
                    len(hallucinations) + len(kept),
                    session_id_str,
                    hallucination_drop_counts(hallucinations),
                )
            if not kept:
                raise RuntimeError(
                    "Every transcribed segment looked like a Whisper hallucination "
                    "on silence — there is no speech in this recording to summarize."
                )
            aliases = await resolve_character_aliases(
                db, session.campaign_id, context=f"session={session_id_str}"
            )
            kept, _snaps = snap_names(kept, aliases)

            # ── Number the voices by talk time, label the lines ─────────────
            numbered = rr.number_voices(kept, result.speakers)
            number_of = {v["label"]: v["number"] for v in numbered}
            for seg in kept:
                n = number_of[seg["speaker"]]
                seg["voice_number"] = n
                seg["speaker"] = voice_label(n)
                seg["track_owner_id"] = voice_owner_id(n)

            # From here to the commit an erasure waits, so it finds what this
            # saves; one that finished first has already cleared the chat read
            # next (#1582).
            await member_erasure.lock(db, session.campaign_id)
            await recording_runs.check(db, session, run)

            # Typed chat from the Foundry play record, as for Discord (D358).
            try:
                play = await play_evidence.load(db, session)
                owners = await play_evidence.chat_owners(db, session.campaign_id, play)
                authors = await play_evidence.author_owners(
                    db, session.campaign_id, play
                )
                typed = play_evidence.typed_chat_segments(
                    play, int(audio_seconds), owners, authors
                )
            except Exception as exc:  # noqa: BLE001 - the play record only helps
                logger.warning(
                    "process_room_audio: play record unavailable (session=%s): %s",
                    session_id_str,
                    type(exc).__name__,
                )
                typed = []
            all_segments = [*kept, *typed]
            transcript = merge_attributed_transcript(all_segments)
            if not transcript.strip():
                raise RuntimeError(
                    "Transcript was empty — audio may have contained no speech."
                )

            # Asked again now, with the row held (#1608): this was checked
            # before the transcription, which can take an hour.
            keep_theirs = await transcript_versions.landed_since(db, session, None)
            if (
                keep_theirs
                and session.audio_processing_status != AudioProcessingStatus.processing
            ):
                # Another run of this recording got here first, and the GM may
                # already be naming its voices.
                logger.warning(
                    "process_room_audio: session %s was transcribed by another "
                    "run meanwhile; leaving it as it is",
                    session_id_str,
                )
                await _usage(USAGE_STATUS_SUCCEEDED)
                await db.commit()
                return

            # ── Rows, voices, transcript ────────────────────────────────────
            await fact_suggestions.forget_transcript(db, [session.id])
            await db.execute(
                delete(TranscriptSegment).where(
                    TranscriptSegment.session_id == session.id
                )
            )
            await db.execute(
                delete(SessionVoice).where(SessionVoice.session_id == session.id)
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
                        words=seg.get("words") or None,
                        voice_number=seg.get("voice_number"),
                    )
                )
            recording_end = max(float(s["end"]) for s in kept)
            for voice in numbered:
                lines = [s for s in kept if s["voice_number"] == voice["number"]]
                clips = rr.pick_clips(lines, recording_end)
                for clip in clips:
                    source = next(
                        (
                            s
                            for s in lines
                            if abs(float(s["start"]) - clip["start"]) < 0.01
                        ),
                        None,
                    )
                    if source is not None:
                        clip["text"] = rr.clip_text(source, clip["end"])
                db.add(
                    SessionVoice(
                        session_id=session.id,
                        number=voice["number"],
                        label=voice["label"],
                        seconds=voice["seconds"],
                        turns=voice["turns"],
                        spread=voice["spread"],
                        may_be_several=rr.may_be_several(
                            voice["spread"], voice["label"]
                        ),
                        clips=clips,
                    )
                )

            now = datetime.now(timezone.utc)
            if not keep_theirs:
                session.transcript = transcript
                session.transcript_updated_at = now
                # A new transcript, so not the one that was in the bin.
                session.transcript_trashed_at = None
                session.transcript_deletion_warned_at = None
            if session.audio_processed_at is None:
                session.audio_processed_at = now
            session.audio_processing_status = AudioProcessingStatus.ready
            session.audio_processing_error = None
            session.recorded_seconds = int(audio_seconds) or session.recorded_seconds
            if keep_theirs:
                # A GM wrote the transcript meanwhile. Theirs stays, and this
                # one is a version they can put back.
                await transcript_versions.record_behind(
                    db,
                    session,
                    text=transcript,
                    source=TRANSCRIPT_SOURCE_PIPELINE,
                    created_at=now,
                )
            else:
                await transcript_versions.record(
                    db, session, source=TRANSCRIPT_SOURCE_PIPELINE
                )
            await _usage(USAGE_STATUS_SUCCEEDED)
            await db.commit()

            try:
                await notification_service.notify_campaign(
                    db,
                    kind=NotificationKind.voices_to_name,
                    campaign_id=session.campaign_id,
                    subject_type="session",
                    subject_id=session.id,
                    gm_only=True,
                )
                await db.commit()
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "process_room_audio: could not tell the GMs to name the voices "
                    "(session=%s): %s",
                    session_id_str,
                    exc,
                )
            logger.info(
                "process_room_audio success: session=%s voices=%d words=%d",
                session_id_str,
                len(numbered),
                len(transcript.split()),
            )
        except _AsrShouldRequeue:
            raise
        except recording_runs.RunReplaced:
            logger.warning(
                "process_room_audio: session %s was stopped, or run again, while "
                "this was at work; nothing of it is saved",
                session_id_str,
            )
            await db.rollback()
            session = await db.get(Session, uuid.UUID(session_id_str))
            if session is not None:
                await _usage(USAGE_STATUS_FAILED)
                await db.commit()
        except Exception as exc:
            logger.error(
                "process_room_audio failed: session=%s error=%s",
                session_id_str,
                failure_message(exc),
            )
            # Segments, voices or a transcript written before the failure are
            # not kept: roll back, read the session again, mark it failed.
            await db.rollback()
            session = await db.get(Session, uuid.UUID(session_id_str))
            if session is None:
                raise
            # Still processing while another attempt is coming (#1607).
            # Another run's state isn't this one's to change.
            quiet = will_retry(task, exc) or await recording_runs.is_replaced(
                db, session, run
            )
            if not quiet:
                session.audio_processing_status = AudioProcessingStatus.failed
                session.audio_processing_error = failure_message(exc)
            await _usage(USAGE_STATUS_FAILED)
            await db.commit()
            if not quiet:
                await _notify_gms_processing_failed(db, session)
            raise
        finally:
            await provider_slots.release(lease)


@celery_app.task(
    bind=True,
    autoretry_for=(httpx.TransportError, TimeoutError, ConnectionError),
    retry_backoff=60,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=2,
    name="app.tasks.room_tasks.process_room_audio",
)
def process_room_audio(
    self,
    session_id_str: str,
    run: str | None = None,
    by_administrator: bool = False,
) -> None:
    """Join, transcribe with diarization, number the voices; no summary."""
    from app.services import provider_slots
    from app.tasks.recording_tasks import _AsrShouldRequeue, _record_audio_queue_timeout

    try:
        asyncio.run(
            recording_runs.carry(
                session_id_str,
                _run_process_room_audio(self, session_id_str, run),
                by_administrator=by_administrator,
            )
        )
    except _AsrShouldRequeue as requeue:
        if requeue.countdown is not None:
            countdown = int(
                min(
                    max(requeue.countdown, 1),
                    provider_slots.ASR_RETRY_AFTER_MAX_SECONDS,
                )
            )
        else:
            countdown = random.randint(
                provider_slots.ASR_RETRY_MIN_SECONDS,
                provider_slots.ASR_RETRY_MAX_SECONDS,
            )
        logger.info(
            "process_room_audio: re-queuing session=%s in %ds — %s",
            session_id_str,
            countdown,
            requeue.reason,
        )
        try:
            raise self.retry(
                countdown=countdown, max_retries=provider_slots.ASR_QUEUE_MAX_RETRIES
            )
        except CeleryRetry:
            raise
        except Exception:
            asyncio.run(
                _record_audio_queue_timeout(session_id_str, requeue.reason, run)
            )
            raise


# ── The summary, once the voices are named ───────────────────────────────────


async def _run_summarise_session(
    task, session_id_str: str, run: str | None = None
) -> None:
    from datetime import datetime, timezone

    from sqlalchemy import select

    from app.database import task_session
    from app.models.session import AudioProcessingStatus, Session
    from app.models.session_usage import USAGE_STATUS_FAILED
    from app.models.transcript_segment import TranscriptSegment
    from app.services import campaign_service, play_evidence, room_recording as rr
    from app.services.game_system_service import resolve_system_prompt_context
    from app.services.settings_service import get_llm_config, get_whisper_config
    from app.services.speaker_service import (
        SpeakerIdentity,
        format_legend,
        guest_identity,
        resolve_member_identities,
        voice_identity,
    )
    from app.services.usage_meter import UsageMeter
    from app.services.usage_service import (
        own_keys,
        record_session_usage,
        resolve_llm_identity,
    )
    from app.tasks.recording_tasks import (
        _notify_gms_processing_failed,
        _summarise_and_publish,
        failure_message,
        will_retry,
    )

    started = datetime.now(timezone.utc)
    meter = UsageMeter()
    llm_identity: tuple = (None, None, None)
    llm_cfg = None

    async with task_session() as db:
        session = await db.get(Session, uuid.UUID(session_id_str))
        if session is None:
            logger.warning("summarise_session: session %s not found", session_id_str)
            return
        from app.retention import readable_transcript

        transcript = readable_transcript(session)
        if await recording_runs.is_replaced(db, session, run):
            logger.warning(
                "summarise_session: this run of session %s was stopped, or another "
                "took its place",
                session_id_str,
            )
            return
        if session.recording_source != "room" or not (transcript or "").strip():
            logger.warning(
                "summarise_session: session %s has no room transcript", session_id_str
            )
            return

        async def _usage(status: str) -> None:
            await record_session_usage(
                db,
                session_id=session.id,
                campaign_id=session.campaign_id,
                started_at=started,
                finished_at=datetime.now(timezone.utc),
                status=status,
                retry_count=int(getattr(task.request, "retries", 0) or 0),
                meter=meter,
                llm_provider=llm_identity[0],
                llm_model=llm_identity[1],
                llm_endpoint_host=llm_identity[2],
                **own_keys(llm_cfg=llm_cfg),
            )

        try:
            campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
            game_system = (
                await resolve_system_prompt_context(db, campaign) if campaign else None
            )
            whisper_cfg = await get_whisper_config(db, campaign_id=session.campaign_id)
            llm_cfg = await get_llm_config(db, campaign_id=session.campaign_id)
            if llm_cfg is None:
                raise RuntimeError(
                    "LLM endpoint not configured. Set it in Admin → AI models."
                )
            await ai_use.ask(
                db,
                session.campaign_id,
                "recording.summary",
                llm_cfg,
                recording=session,
            )
            llm_identity = resolve_llm_identity(llm_cfg)

            voices = await rr.list_voices(db, session.id)
            rows = list(
                (
                    await db.execute(
                        select(TranscriptSegment)
                        .where(TranscriptSegment.session_id == session.id)
                        .order_by(TranscriptSegment.seq)
                    )
                )
                .scalars()
                .all()
            )

            # Identities from the named voices, not from Discord ids.
            member_ids = [
                v.user_id for v in voices if v.assignment == "member" and v.user_id
            ]
            members = await resolve_member_identities(
                db, session.campaign_id, member_ids, session_id=session.id
            )
            identities: list[SpeakerIdentity] = list(members.values())
            if any(v.assignment == "guest" for v in voices):
                identities.append(guest_identity())
            for v in voices:
                if v.assignment is None:
                    identities.append(voice_identity(v.number))
                elif v.assignment == "several":
                    identities.append(voice_identity(v.number, several=True))
            known = {i.label for i in identities}
            for row in rows:
                # A line of a "More than one person" voice the GM named by hand.
                if row.speaker_label not in known and row.voice_number is not None:
                    identities.append(
                        SpeakerIdentity(
                            owner_id=row.track_owner_id,
                            label=row.speaker_label,
                            role="player",
                            display_name=row.speaker_label,
                        )
                    )
                    known.add(row.speaker_label)

            all_segments = [rr._line_dict(r) for r in rows]
            try:
                play = await play_evidence.load(db, session)
            except Exception:  # noqa: BLE001
                play = play_evidence.PlayEvidence()

            await _summarise_and_publish(
                db,
                session,
                campaign=campaign,
                campaign_name=campaign.name if campaign else "Wayside Table",
                game_system=game_system,
                whisper_cfg=whisper_cfg,
                llm_cfg=llm_cfg,
                transcript=transcript,
                all_segments=all_segments,
                identities=identities,
                speaker_legend=format_legend(identities),
                hallucination_drops=None,
                name_snaps=None,
                vocabulary_style=None,
                usage_meter=meter,
                record_usage=_usage,
                play=play,
                session_dir=rr.session_dir(session.id),
                speakers={},
                silent_tracks=[],
                track_count=len(identities),
                first_time=not (session.summary or "").strip(),
                attendance_user_ids=members_user_ids(voices),
                run=run,
            )
        except recording_runs.RunReplaced:
            logger.warning(
                "summarise_session: session %s was stopped, or run again, while "
                "this was at work; nothing of it is saved",
                session_id_str,
            )
            await db.rollback()
            session = await db.get(Session, uuid.UUID(session_id_str))
            if session is not None:
                await _usage(USAGE_STATUS_FAILED)
                await db.commit()
        except Exception as exc:
            logger.error(
                "summarise_session failed: session=%s error=%s",
                session_id_str,
                failure_message(exc),
            )
            # Whatever was half written goes with the failure, then the session
            # is read again and marked failed (a transcript without the rest of
            # its run is worse than none).
            await db.rollback()
            session = await db.get(Session, uuid.UUID(session_id_str))
            if session is None:
                raise
            # Still processing while another attempt is coming (#1607).
            # Another run's state isn't this one's to change.
            quiet = will_retry(task, exc) or await recording_runs.is_replaced(
                db, session, run
            )
            if not quiet:
                session.audio_processing_status = AudioProcessingStatus.failed
                session.audio_processing_error = failure_message(exc)
            await _usage(USAGE_STATUS_FAILED)
            await db.commit()
            if not quiet:
                await _notify_gms_processing_failed(db, session)
            raise


def members_user_ids(voices) -> list:
    """The members the GM named a voice as, once each."""
    return list(
        dict.fromkeys(
            v.user_id for v in voices if v.assignment == "member" and v.user_id
        )
    )


@celery_app.task(
    bind=True,
    autoretry_for=(httpx.TransportError, TimeoutError, ConnectionError),
    retry_backoff=60,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=2,
    name="app.tasks.room_tasks.summarise_session",
)
def summarise_session(
    self,
    session_id_str: str,
    run: str | None = None,
    by_administrator: bool = False,
) -> None:
    """Write the summary of a room recording whose voices are named."""
    asyncio.run(
        recording_runs.carry(
            session_id_str,
            _run_summarise_session(self, session_id_str, run),
            by_administrator=by_administrator,
        )
    )
