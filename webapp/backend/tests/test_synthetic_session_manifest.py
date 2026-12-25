"""The manifest is the ground truth, so these guard the ground truth (#433).

No network, no GPU, no ffmpeg: everything here is structural, and it all runs in
the ordinary backend job. If the manifest and the committed clips ever disagree,
or the scene stops satisfying the properties the scorers assume, this is what
says so -- before any number derived from them is believed.
"""

from __future__ import annotations

import json

import pytest

from evals.synthetic_session import (
    audio_chain,
    paths,
    roster,
    scene,
    script,
    text_norm,
)
from tests.synthetic_session_support import load_manifest

pytestmark = pytest.mark.synthetic


@pytest.fixture(scope="module")
def manifest() -> dict:
    return load_manifest()


def test_scene_is_structurally_valid():
    """The authored scene satisfies every invariant the builder relies on.

    Marker lexicons partition, no speaker says another's marker, no overlap is
    marked against the same track, and the silent and presence-only members
    have no turns.
    """
    assert script.check_script(script.resolve_script()) == []


def test_every_utterance_has_a_committed_clip_that_matches(manifest):
    for utterance in manifest["utterances"]:
        clip = paths.CLIPS_DIR / utterance["clip"]
        assert clip.exists(), f"{utterance['clip']} is missing"
        assert audio_chain.sha256_file(clip) == utterance["clip_sha256"], (
            f"{utterance['clip']} does not match the manifest. The clips are "
            "build output; the manifest is the source of truth for what they "
            "say, and a clip that has drifted from its recorded hash means one "
            "of the two is lying."
        )


def test_committed_audio_stays_within_its_budget(manifest):
    """``CLAUDE.md``'s carve-out puts the whole fixture at about 10 MB.

    Not a style rule. The exception to "never commit audio" was granted for a
    30-minute scene of roughly this size; a fixture set that grows past it wants
    a rethink, not another commit.
    """
    total = sum(
        (paths.CLIPS_DIR / u["clip"]).stat().st_size for u in manifest["utterances"]
    )
    assert total < 12_000_000, f"{total / 1e6:.1f} MB of committed clips"


def test_only_opus_is_committed_under_the_fixture_directory():
    """The carve-out is Opus-only, and the format is the signal.

    ``.wav``/``.mp3``/``.pcm``/``.ogg`` stay git-ignored, so a file in one of
    those formats appearing here means somebody worked around the ignore rules
    rather than authored a fixture.
    """
    strays = [
        p.name
        for p in paths.FIXTURE_DIR.rglob("*")
        if p.is_file() and p.suffix in {".wav", ".mp3", ".pcm", ".ogg", ".flac"}
    ]
    assert strays == []


def test_every_speaker_resolves_to_exactly_one_label(manifest):
    labels = [s["expected_label"] for s in manifest["speakers"] if s["has_track"]]
    assert len(labels) == len(set(labels)), (
        "two speakers share a transcript label, which is a silent "
        "misattribution by construction"
    )


def test_the_three_speaker_resolution_paths_are_all_present(manifest):
    """GM, linked player with a character, unlinked guest.

    Losing any one of these quietly removes a whole branch of
    ``resolve_speakers`` from the fixture's reach.
    """
    roles = {s["expected_role"] for s in manifest["speakers"] if s["has_track"]}
    assert roles == {"gm", "player", "unknown"}

    gm = [s for s in manifest["speakers"] if s["expected_role"] == "gm"]
    assert len(gm) == 1 and gm[0]["expected_label"] == "GM"

    unlinked = [s for s in manifest["speakers"] if s["expected_role"] == "unknown"]
    assert len(unlinked) == 1
    assert unlinked[0]["db"]["linked"] is False, (
        "the unlinked guest must genuinely have no PlatformLink; with a linked "
        "owner resolve_speakers recovers the name from the database and #344's "
        "snowflake path is never taken"
    )


def test_marker_lexicons_are_private_and_screened(manifest):
    owners: dict[str, list[str]] = {}
    for speaker in manifest["speakers"]:
        for marker in speaker["markers"]:
            owners.setdefault(marker.lower(), []).append(speaker["key"])
    for marker, keys in owners.items():
        assert len(keys) == 1, f"{marker!r} belongs to {keys}"

    screening = json.loads(paths.SCREENING_PATH.read_text(encoding="utf-8"))
    for speaker in manifest["speakers"]:
        survivors = set(screening["survivors"].get(speaker["key"], []))
        assert set(speaker["markers"]) <= survivors, (
            f"{speaker['key']} carries markers that did not survive screening. "
            "Which invented proper nouns survive ASR is an empirical question, "
            "not a judgement call -- the spike lost five of eight names chosen "
            "by judgement."
        )


def test_no_speaker_utters_a_foreign_marker(manifest):
    """The exact assertion in ``scorers`` rests on this holding in the *script*.

    If two people say the same marker, "foreign markers must be zero" becomes
    unfalsifiable rather than strict.
    """
    owner_of = {m.lower(): s["key"] for s in manifest["speakers"] for m in s["markers"]}
    for utterance in manifest["utterances"]:
        for marker, key in owner_of.items():
            if key == utterance["speaker"]:
                continue
            assert not text_norm.contains_word(utterance["text"], marker), (
                f"{utterance['id']} ({utterance['speaker']}) says {marker!r}, "
                f"which belongs to {key}"
            )


def test_every_marker_slot_is_numbered_in_scene_order(manifest):
    seen: dict[str, int] = {}
    for utterance in sorted(manifest["utterances"], key=lambda u: u["start_s"]):
        for index in utterance["marker_indices"]:
            speaker = utterance["speaker"]
            assert index == seen.get(speaker, 0), (
                f"{utterance['id']}: marker index {index} out of sequence for "
                f"{speaker}"
            )
            seen[speaker] = index + 1


def test_marker_density_is_high_enough_for_an_aggregate_floor(manifest):
    """No individual marker may be load-bearing.

    The spike measured a ~40% loss rate and this scene's own screening measured
    ~36% survival among *candidates*, so the per-speaker floor only means
    anything if there are enough occurrences for it to average over.
    """
    counts: dict[str, int] = {}
    for utterance in manifest["utterances"]:
        counts[utterance["speaker"]] = counts.get(utterance["speaker"], 0) + len(
            utterance["markers"]
        )
    for speaker in manifest["speakers"]:
        if speaker["profile"] is None:
            continue
        assert counts.get(speaker["key"], 0) >= 4, (
            f"{speaker['key']} has {counts.get(speaker['key'], 0)} marker "
            "occurrences; that is too few for an aggregate floor to mean "
            "anything"
        )
    total = sum(counts.values())
    per_minute = total / (manifest["duration_seconds"] / 60)
    assert per_minute >= 1.5, f"{per_minute:.2f} markers/minute"


def test_registers_and_the_paired_assembly(manifest):
    registers = {u["register"] for u in manifest["utterances"]}
    assert registers == set(scene.REGISTERS), (
        "every register must actually occur, or the assembly that filters on it "
        "is filtering nothing"
    )
    assert set(manifest["assemblies"]) == set(scene.ASSEMBLIES)
    full = set(manifest["assemblies"]["full"]["registers"])
    ic_only = set(manifest["assemblies"]["ic_only"]["registers"])
    assert ic_only < full, "ic_only must be a strict subset of full"
    assert scene.OOC not in ic_only and scene.META not in ic_only


def test_table_talk_is_about_a_fifth_of_the_session(manifest):
    """The design target, checked rather than asserted in prose.

    A wide band on purpose: 20% is an estimate of a typical session, not a
    measured figure -- the surviving real transcript was never labelled by
    register, so there is no ground truth to check it against.
    """
    share = manifest["statistics"]["table_talk_share"]
    assert 0.13 <= share <= 0.28, share


def test_overlap_happens_at_a_realistic_duty_cycle(manifest):
    rate = manifest["statistics"]["overlap_rate"]
    assert 0.08 <= rate <= 0.30, (
        f"overlap rate {rate}; this is what exercises mark_overlapping's range "
        "rendering, and one token of overlap would not"
    )


def test_the_repeated_line_is_said_by_two_different_people(manifest):
    """Without it ``anchor_highlights``' ambiguity branch is unreachable.

    On an all-unique script it never runs and reports a perfect record, which is
    the most misleading result a harness can produce.
    """
    speakers = {
        u["speaker"]
        for u in manifest["utterances"]
        if u["text"].strip() == scene.REPEATED_LINE
    }
    assert len(speakers) == 2, speakers


def test_the_late_joiner_has_nothing_before_their_entry(manifest):
    first = min(u["start_s"] for u in manifest["utterances"] if u["speaker"] == "bryn")
    assert first >= scene.LATE_JOIN_SECONDS - 0.01
    assert first <= scene.LATE_JOIN_SECONDS + 30


def test_the_silent_and_presence_only_members_are_distinct_cases(manifest):
    silent = [s for s in manifest["speakers"] if s["silent"]]
    presence = [s for s in manifest["speakers"] if not s["has_track"]]
    assert len(silent) == 1 and silent[0]["has_track"] is True, (
        "the silent member must have a track of zeros -- that is what "
        "drop_silent_tracks is for; a member with no file at all is the other "
        "case"
    )
    assert len(presence) == 1
    assert manifest["presence_uncaptured"] == [presence[0]["discord_user_id"]]


def test_no_track_overlaps_itself(manifest):
    """Capture cannot produce this, so the assembler must never have to mix."""
    by_owner: dict[str, list[dict]] = {}
    for u in manifest["utterances"]:
        by_owner.setdefault(u["discord_user_id"], []).append(u)
    for owner, mine in by_owner.items():
        mine.sort(key=lambda u: u["start_s"])
        for previous, following in zip(mine, mine[1:]):
            assert (
                following["start_s"] >= previous["end_s"]
            ), f"{owner}: {following['id']} starts before {previous['id']} ends"


def test_the_session_is_long_enough_to_arm_the_duration_guards(manifest):
    from app.services import transcript_assembly

    assert manifest["duration_seconds"] > transcript_assembly.DURATION_GUARD_MIN_SECONDS
    end = manifest["statistics"]["session_end_s"]
    assert end < manifest["duration_seconds"], (
        "the tracks are tail-padded past the last utterance, which is what "
        "real capture produces and what #431 is about"
    )


def test_scripted_silences_and_ooc_only_spans_exist(manifest):
    assert manifest["scripted_silence_regions"], (
        "without a region where nobody speaks there is nothing to raise a "
        "hallucination alarm against"
    )
    assert manifest["ooc_only_spans"], (
        "without a span covered only by out-of-game speech, 'no beat evidence "
        "timestamp inside an OOC-only span' has nothing to check"
    )
    for a, b in manifest["ooc_only_spans"]:
        for u in manifest["utterances"]:
            if u["register"] in (scene.IC, scene.PROPOSED):
                assert u["speech_end_s"] <= a or u["speech_start_s"] >= b


def test_all_four_seeded_episodes_landed(manifest):
    assert set(manifest["episodes"]) == {"arrival", "derail", "rules", "lull"}
    for name, (start, end) in manifest["episodes"].items():
        assert end > start, name


def test_the_proposed_plan_is_present_and_never_performed(manifest):
    proposed = [u for u in manifest["utterances"] if u["register"] == scene.PROPOSED]
    assert proposed, "nothing is tagged proposed"
    forbidden = scene.probes_of(scene.FORBIDDEN)
    assert forbidden, "no probe checks that the proposed plan stayed out"
    joined = " ".join(u["text"] for u in proposed).lower()
    assert any(
        alt.lower() in joined for group in forbidden[0].phrases for alt in group
    ), "the forbidden probe does not match the text it is supposed to detect"


def test_the_quiet_player_speaks_but_barely(manifest):
    seconds = manifest["statistics"]["quiet_player_speech_seconds"]
    assert 25 <= seconds <= 90, seconds


def test_voice_profiles_cover_the_bitrate_ladder_and_the_quiet_channel(manifest):
    profiles = [s["profile"] for s in manifest["speakers"] if s["profile"]]
    assert {p["bitrate_k"] for p in profiles} == {32, 64, 96}
    assert (
        min(p["level_db"] for p in profiles) <= -18
    ), "one speaker must be around 20 dB down, or the VAD floor sits unused"
    assert len({p["voice"] for p in profiles}) == len(
        profiles
    ), "every speaker needs a distinct voice"


def test_the_roster_and_the_manifest_agree(manifest):
    assert [s["key"] for s in manifest["speakers"]] == [s.key for s in roster.SPEAKERS]


def test_every_assembly_carries_a_well_formed_track_fingerprint(manifest):
    """The reference the assembly test asserts against exists, in the shape the
    code measures.

    Structural and free, which is the point: a manifest regenerated by a build
    that predates the fingerprint, or one whose window size no longer matches
    ``audio_chain``, would otherwise surface only in the slow ffmpeg job and only
    as "no track_fingerprint".
    """
    owners = {s["discord_user_id"] for s in manifest["speakers"] if s["has_track"]}
    windows = manifest["duration_seconds"] * 1000 // audio_chain.FINGERPRINT_WINDOW_MS
    samples = manifest["duration_seconds"] * audio_chain.WHISPER_SAMPLE_RATE

    for name, entry in manifest["assemblies"].items():
        fingerprints = entry["track_fingerprint"]
        assert set(fingerprints) == owners, name
        for owner, fingerprint in fingerprints.items():
            assert fingerprint["window_ms"] == audio_chain.FINGERPRINT_WINDOW_MS
            assert fingerprint["samples"] == samples, f"{name}/{owner}"
            values = audio_chain.unpack_fingerprint_rms(fingerprint)
            assert len(values) == windows, f"{name}/{owner}"
            assert max(values) > 0 or fingerprint["peak"] == 0, (
                f"{name}/{owner}: every window is silence but the track is not "
                "recorded as the silent one"
            )


def test_the_silent_track_is_the_only_all_zero_fingerprint(manifest):
    """The control in the cross-CPU experiment, pinned in the manifest itself.

    The all-zero track is the one track whose exact PCM hash is still asserted,
    because zeros survive any resampler. If a second track ever became all
    zeros, that assertion would silently start covering a track that is supposed
    to carry speech.
    """
    silent = {s["discord_user_id"] for s in manifest["speakers"] if s["silent"]}
    for name, entry in manifest["assemblies"].items():
        zero = {
            owner
            for owner, fingerprint in entry["track_fingerprint"].items()
            if fingerprint["peak"] == 0
        }
        assert zero == silent, f"{name}: {zero} != {silent}"
