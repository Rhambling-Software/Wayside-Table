"""Run the real transcription path over an assembled session, and measure it.

This deliberately calls the *production* functions rather than reimplementing
the loop:

* ``drop_silent_tracks`` -- so the silent track's drop is exercised, not assumed.
* ``check_tracks_cover_session`` -- so the duration guard runs and passes rather
  than being skipped, which is half of what a green run is supposed to prove.
* ``transcribe_with_optional_vad`` -- so ``compute_speech_spans``,
  ``_cut_segment``, ``_offset_segments`` and the per-span retry are all in the
  path. ``_offset_segments`` in particular is where #320's shape lives, and it
  is only reachable through the VAD branch.
* ``drop_hallucinations`` -- so the transcript scored is the one a session gets,
  and so a filter that starts eating invented speech shows up as a coverage loss
  here rather than as a mystery in production (#569).
* ``snap_names`` -- for the same reason, one step later (#579). A no-op on this
  fixture, which lists no misspellings, and wired in anyway so it cannot start
  rewriting words that are not names without this leg noticing.
* ``check_transcript_covers_session`` and ``merge_attributed_transcript``.

What it does **not** do is call an LLM. The summary half of the pipeline is a
separate leg (the eval harness's ``--provider live``), because mixing them makes
ASR-induced degradation and model variance impossible to tell apart. Leg 3 minus
leg 2 is the number worth having, and it needs the two run separately; the
``summary-leg`` command (``summary_leg.py``) chains this leg into the same
summarisation and scoring code leg 2 runs, still reporting the two apart.

Needs the live Whisper server and ffmpeg. Never runs in CI.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import subprocess
import time
import wave
from collections.abc import Sequence
from dataclasses import dataclass, field as dataclass_field
from pathlib import Path

from evals.synthetic_session import asr_client, assemble, paths

_SILENCE_START_RE = re.compile(r"silence_start:\s*(-?[\d.]+)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*(-?[\d.]+)")


@dataclass(frozen=True)
class VadConfig:
    """The shape ``transcribe_with_optional_vad`` reads off its ``vad_cfg``.

    A plain object rather than the app's settings type so this can be
    constructed without loading settings, and so the values used are visible in
    the recorded calibration rather than depending on whatever the database
    happened to hold.
    """

    enabled: bool = True
    min_silence_ms: int = 2000
    noise_floor_db: int = -45


@dataclass
class LegResult:
    assembly: str
    segments: list[dict]
    transcript: str
    kept_seconds: dict[str, float]
    original_seconds: float
    total_kept_seconds: float
    silent_dropped: list[str]
    elapsed_s: float
    #: What this run asked the pipeline for, carried on the result so the
    #: recorded numbers cannot be separated from the configuration that
    #: produced them. A marker-detection figure with no note of whether
    #: vocabulary bias was on is not a measurement, it is a rumour.
    asr_provider: str = ""
    asr_model: str = ""
    vocabulary_mode: str = "none"
    vocabulary: tuple[str, ...] = ()
    #: What the hallucination filter removed, by rule (#569). Recorded for the
    #: same reason the vocabulary mode is: the filter is part of the path being
    #: measured, and a coverage number with no note of how many segments were
    #: deleted before it was computed is not a measurement.
    hallucination_drops: dict[str, int] = dataclass_field(default_factory=dict)
    #: What the name snap corrected, by character name (#579). Empty on this
    #: fixture, which lists no misspellings — a non-empty entry means the scene
    #: grew one, or that the step is reaching into text it should not be.
    name_snaps: dict[str, int] = dataclass_field(default_factory=dict)
    #: Which field the vocabulary was sent in: what the run *asked* for
    #: (``initial_prompt`` | ``hotwords`` | ``both``, or ``""`` for "whatever the
    #: product's ``QB_ASR_VOCABULARY_STYLE`` says") and what the adapter
    #: *resolved* after reading the server's ``/health``. They can differ -- the
    #: adapter falls back to ``initial_prompt`` on a server that does not declare
    #: hotwords -- and a comparison that records only the request would present a
    #: fallback as the other arm.
    vocabulary_mechanism: str = ""
    vocabulary_style_resolved: str = ""


def measure_vad_kept(wav_path: Path, cfg: VadConfig) -> float:
    """VAD kept seconds for one track, through the production functions.

    This is the input to the quiet-player branch, and the reason the harness
    measures it rather than assuming it: ``check_every_speaker_was_transcribed``
    compares against *kept* seconds, and ``compute_speech_spans`` pads every span
    by 300 ms a side and folds in every gap under 2 s. Fourteen seconds of speech
    in twenty short bursts yields well over 26 s kept; the same fourteen seconds
    contiguous yields about 14.6. Which branch Wren takes is decided by how her
    audio chunks, not by how long she spoke.
    """
    from app.services import audio_service

    with wave.open(str(wav_path), "rb") as wf:
        total = wf.getnframes() / float(wf.getframerate() or 1)
    proc = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-i",
            str(wav_path),
            "-af",
            f"silencedetect=noise={cfg.noise_floor_db}dB:"
            f"d={cfg.min_silence_ms / 1000:g}",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        timeout=600,
    )
    silences = audio_service.parse_silencedetect(proc.stderr or "", total)
    spans = audio_service.compute_speech_spans(silences, total)
    return sum(b - a for a, b in spans)


MECHANISM_INITIAL_PROMPT = "initial_prompt"
MECHANISM_HOTWORDS = "hotwords"
#: Harness-only. The product sends exactly one field (see
#: ``app.providers.asr._LOCAL_VOCABULARY_FIELD``), so this arm cannot be reached
#: through the adapter's own switch; it is added on the wire by
#: :func:`pinned_vocabulary_mechanism` so the question "does a request carrying both
#: differ from initial_prompt alone?" can be measured rather than assumed.
MECHANISM_BOTH = "both"
MECHANISMS = (MECHANISM_INITIAL_PROMPT, MECHANISM_HOTWORDS, MECHANISM_BOTH)


@contextlib.contextmanager
def pinned_vocabulary_mechanism(mechanism: str | None):
    """Pin which field the product adapter sends the vocabulary in.

    ``None`` changes nothing: the adapter follows ``QB_ASR_VOCABULARY_STYLE``,
    which is the configuration a deployment actually has. The other values set
    the same switch the operator would (``settings.asr_vocabulary_style``) and
    drop the adapter's probe cache so the new choice is the one resolved, then
    restore both on exit. The provider code is not touched.

    ``both`` sets the switch to ``initial_prompt`` and has the harness copy the
    prompt into a ``hotwords`` form field on the outgoing ``/transcribe``
    request.
    """
    if mechanism is None:
        yield
        return
    if mechanism not in MECHANISMS:
        raise ValueError(
            f"unknown vocabulary mechanism {mechanism!r}: expected one of "
            f"{', '.join(MECHANISMS)}"
        )
    from unittest import mock

    import httpx

    from app.config import settings
    from app.providers import asr

    style = (
        MECHANISM_HOTWORDS
        if mechanism == MECHANISM_HOTWORDS
        else MECHANISM_INITIAL_PROMPT
    )
    original_post = httpx.AsyncClient.post

    async def post_with_both(self, url, *args, **kwargs):
        data = kwargs.get("data")
        if str(url).endswith("/transcribe") and isinstance(data, dict):
            prompt = data.get(MECHANISM_INITIAL_PROMPT)
            if prompt:
                kwargs["data"] = {**data, MECHANISM_HOTWORDS: prompt}
        return await original_post(self, url, *args, **kwargs)

    asr.reset_capability_cache()
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch.object(settings, "asr_vocabulary_style", style))
        if mechanism == MECHANISM_BOTH:
            stack.enter_context(
                mock.patch.object(httpx.AsyncClient, "post", post_with_both)
            )
        try:
            yield
        finally:
            asr.reset_capability_cache()


def resolved_vocabulary_style(endpoint: str) -> str:
    """What the adapter decided for *endpoint* on its last probe, or ``""``."""
    from app.providers import asr

    cached = asr._capability_cache.get(endpoint.rstrip("/"))
    return cached.capabilities.vocabulary.value if cached else ""


VOCABULARY_NONE = "none"
VOCABULARY_MARKERS = "markers"
VOCABULARY_FILE_PREFIX = "file:"


def marker_vocabulary(manifest: dict) -> list[str]:
    """Every screened marker in the scene, deduplicated, in manifest order.

    The union across speakers, not a per-track list. That is what production
    does: :mod:`app.services.vocabulary_service` assembles *the campaign's*
    proper nouns once and hands the same list to every track, because the
    campaign is what the wiki knows and it does not know who is about to say
    what. Biasing each track toward only its own markers would measure a
    pipeline nobody can build.

    It also keeps the foreign-marker assertion meaningful in the direction that
    matters: with every speaker's markers in every speaker's prompt, a bias
    that *manufactures* a name on the wrong track now has the opportunity to do
    so, and ``foreign_markers == 0`` stops being true by construction.
    """
    seen: dict[str, None] = {}
    for speaker in manifest["speakers"]:
        for marker in speaker.get("markers") or []:
            seen.setdefault(marker, None)
    return list(seen)


def person_names(manifest: dict) -> set[str]:
    """Every name in the scene that belongs to a person (#569).

    The harness's stand-in for ``vocabulary_service.campaign_person_names``: the
    hallucination filter's prompt-echo rule needs to know which of the terms in
    the ASR prompt name people, because a bare name is plausible speech and a bare
    place name is a vocabulary echo. Built from the manifest's own speakers and
    their characters, so a scene that adds a character does not need this updated.
    """
    names: set[str] = set()
    for speaker in manifest["speakers"]:
        names.add(speaker.get("display_name") or "")
        names.add(speaker.get("expected_label") or "")
        names.update((speaker.get("db") or {}).get("characters") or [])
    names.discard("")
    return names


def character_aliases(manifest: dict) -> dict[str, str]:
    """``{misspelling: real name}`` for the scene, or ``{}`` (#579).

    The harness's stand-in for ``vocabulary_service.campaign_character_aliases``,
    built through the production ``build_alias_map`` so the collision and
    ambiguity rules being measured are the real ones rather than a second
    implementation of them.

    Read from an optional ``db.heard_as`` on each speaker — ``{character name:
    [misspellings]}``. Optional because the scene as written has none: piper
    pronounces the invented names consistently, so there is no misheard spelling
    to correct, and a fixture that invented one would be measuring the regex
    rather than the pipeline. A scene that adds one gets the snap for free.
    """
    from app.services.vocabulary_service import build_alias_map

    pairs: list[tuple[str, list[str]]] = []
    for speaker in manifest["speakers"]:
        heard_as = (speaker.get("db") or {}).get("heard_as") or {}
        for name in (speaker.get("db") or {}).get("characters") or []:
            pairs.append((name, list(heard_as.get(name) or [])))
    return build_alias_map(pairs)


def resolve_vocabulary(spec: str, manifest: dict) -> tuple[str, list[str]]:
    """``none`` | ``markers`` | ``file:<path>`` -> (mode, terms).

    Returns the mode as well as the terms so a run can record *how* its
    vocabulary was chosen and not merely how many terms it had. Two runs with
    24 terms each are not the same experiment if one list came from the
    manifest and the other from a file somebody edited.
    """
    spec = (spec or VOCABULARY_NONE).strip()
    if spec == VOCABULARY_NONE:
        return VOCABULARY_NONE, []
    if spec == VOCABULARY_MARKERS:
        return VOCABULARY_MARKERS, marker_vocabulary(manifest)
    if spec.startswith(VOCABULARY_FILE_PREFIX):
        path = Path(spec[len(VOCABULARY_FILE_PREFIX) :]).expanduser()
        terms: dict[str, None] = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                terms.setdefault(line, None)
        return f"{VOCABULARY_FILE_PREFIX}{path.name}", list(terms)
    raise ValueError(
        f"unknown --vocabulary {spec!r}: expected "
        f"{VOCABULARY_NONE!r}, {VOCABULARY_MARKERS!r} or "
        f"{VOCABULARY_FILE_PREFIX}<path>"
    )


async def run_leg(
    session_dir: Path,
    manifest: dict,
    assembly: str,
    *,
    endpoint: str | None = None,
    api_key: str = "",
    vad: VadConfig | None = None,
    asr_provider: str | None = None,
    asr_model: str = "",
    vocabulary: Sequence[str] = (),
    vocabulary_mode: str = VOCABULARY_NONE,
    mechanism: str | None = None,
) -> LegResult:
    """Transcribe *session_dir* through the production path.

    *asr_provider*, *asr_model* and *vocabulary* are the three inputs
    ``transcribe_with_optional_vad`` takes that a caller settles once and that
    reach every request it makes. The harness passes them for the same reason
    it calls the production function at all: a leg that leaves them at their
    defaults measures one configuration and quietly presents it as *the*
    number. Vocabulary in particular is not a tuning knob here — it is the
    thing #355 built and #360 ranked first, and the only way to know what it
    bought is to run the leg twice.

    *vocabulary* is a plain list of terms, deliberately not a formatted prompt.
    Whether it becomes Whisper's comma-joined ``initial_prompt`` or a managed
    provider's keyterms, and how far it is truncated, belongs to the adapter
    (``LocalWhisperProvider.submit`` caps at 100), and reproducing that
    formatting here would measure the harness's idea of the shape rather than
    the pipeline's.
    """
    from app.services import (
        audio_service,
        recorded_tracks,
        transcript_assembly,
        transcript_filter,
    )

    endpoint = endpoint or asr_client.endpoint_from_env()
    cfg = vad or VadConfig()
    terms = tuple(vocabulary)

    labels = {s["discord_user_id"]: s["expected_label"] for s in manifest["speakers"]}
    tracks = [
        recorded_tracks.Track(
            path=wav, label=labels.get(wav.stem, wav.stem), owner_id=wav.stem
        )
        for wav in sorted(session_dir.glob("*.wav"))
    ]
    speaking, silent = recorded_tracks.drop_silent_tracks(tracks)

    duration = transcript_assembly.derive_session_duration(session_dir)
    transcript_assembly.check_tracks_cover_session(speaking, duration)

    kept_by_track = {t.owner_id: measure_vad_kept(t.path, cfg) for t in speaking}

    started = time.monotonic()
    with pinned_vocabulary_mechanism(mechanism):
        (
            segments,
            original_seconds,
            kept_seconds,
        ) = await audio_service.transcribe_with_optional_vad(
            speaking,
            endpoint,
            api_key,
            cfg,
            asr_provider=asr_provider or None,
            asr_model=asr_model,
            vocabulary=terms,
        )
        resolved = resolved_vocabulary_style(endpoint)
    elapsed = time.monotonic() - started

    transcript_assembly.check_transcript_covers_session(segments, duration, speaking)

    # The production filter, in the production position (#569) — after the
    # coverage guard, which measures what the transcriber returned, and before
    # the merge, which is what gets scored. A leg that skipped it would score a
    # transcript no session ever gets, and this is exactly the leg that should
    # notice the filter eating invented speech: the manifest says what was said
    # and the scorers check for it.
    #
    # ``people`` is the scene's characters and speaker names: the prompt-echo
    # rule is allowed to drop a bare marker ("Marlgate"), which is what a
    # vocabulary echo looks like, and never a person's name.
    segments, dropped = transcript_filter.drop_hallucinations(
        segments,
        language=manifest.get("language") or None,
        vocabulary=terms,
        people=person_names(manifest),
    )

    # The GM-stated name corrections (#579), in the production position — after
    # the filter, before the merge. The fixture's manifest lists no misspellings
    # today, so this is a no-op that changes no recorded number; it is wired
    # anyway because the scored transcript has to be the one a session gets, and
    # because the leg that would catch this step damaging real speech is this
    # one, where the manifest says what was said.
    segments, snaps = transcript_filter.snap_names(
        segments, character_aliases(manifest)
    )

    transcript = transcript_assembly.merge_attributed_transcript(segments)

    return LegResult(
        assembly=assembly,
        segments=segments,
        transcript=transcript,
        hallucination_drops=transcript_filter.hallucination_drop_counts(dropped),
        name_snaps=snaps,
        kept_seconds=kept_by_track,
        original_seconds=original_seconds or 0.0,
        total_kept_seconds=kept_seconds or 0.0,
        silent_dropped=[t.owner_id for t in silent],
        elapsed_s=elapsed,
        asr_provider=asr_provider or "",
        asr_model=asr_model,
        vocabulary_mode=vocabulary_mode,
        vocabulary=terms,
        vocabulary_mechanism=mechanism or "",
        vocabulary_style_resolved=resolved,
    )


def artifact_stem(
    assembly: str, vocabulary_mode: str, mechanism: str | None = None
) -> str:
    """The filename stem for one run's artifacts.

    The vocabulary mode is in the name so a with-bias run cannot silently
    overwrite the control it is being compared against -- which is the one file
    you still need when the two numbers disagree and somebody asks to see the
    transcripts.
    """
    mode = (vocabulary_mode or VOCABULARY_NONE).replace(":", "_")
    if mode == VOCABULARY_NONE:
        return assembly
    suffix = f"+{mechanism}" if mechanism else ""
    return f"{assembly}.vocab-{mode}{suffix}"


def run(
    assembly: str,
    out_dir: Path,
    *,
    manifest: dict | None = None,
    endpoint: str | None = None,
    keep_audio: bool = False,
    asr_provider: str | None = None,
    asr_model: str = "",
    vocabulary: Sequence[str] = (),
    vocabulary_mode: str = VOCABULARY_NONE,
    mechanism: str | None = None,
) -> LegResult:
    """Assemble, transcribe, score-ready. Writes the artifacts under *out_dir*."""
    manifest = manifest if manifest is not None else assemble.load_manifest()
    session_dir = out_dir / f"session_{assembly}"
    result = assemble.assemble(assembly, session_dir, manifest=manifest)
    problems = assemble.check_against_manifest(result, manifest)
    if problems:
        raise RuntimeError(
            "the assembled tracks do not match the manifest:\n  "
            + "\n  ".join(problems)
        )

    leg = asyncio.run(
        run_leg(
            session_dir,
            manifest,
            assembly,
            endpoint=endpoint,
            asr_provider=asr_provider,
            asr_model=asr_model,
            vocabulary=vocabulary,
            vocabulary_mode=vocabulary_mode,
            mechanism=mechanism,
        )
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    stem = artifact_stem(assembly, leg.vocabulary_mode, leg.vocabulary_mechanism)
    (out_dir / f"{stem}.segments.json").write_text(
        json.dumps(leg.segments, indent=2), encoding="utf-8"
    )
    (out_dir / f"{stem}.asr.transcript.txt").write_text(
        leg.transcript + "\n", encoding="utf-8"
    )
    if not keep_audio:
        for wav in session_dir.glob("*.wav"):
            wav.unlink()
    return leg


def default_out_dir() -> Path:
    return paths.RESULTS_DIR / "synthetic_session"
