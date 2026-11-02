"""Leg 3 plumbing (#506): ASR transcript -> summary -> scores, and the
vocabulary-mechanism switch the hotwords matrix uses.

No network and no GPU: the summariser is the eval harness's stub provider, and
the HTTP seam is an ``httpx.MockTransport``. The live runs are the commands in
``evals/synthetic_session/README.md``.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from evals.synthetic_session import __main__ as cli
from evals.synthetic_session import asr_leg, golden, summary_leg
from tests.synthetic_session_support import load_manifest

pytestmark = pytest.mark.synthetic


def test_summary_leg_defaults_are_the_offline_ones():
    args = cli.build_parser().parse_args(["summary-leg"])
    assert args.provider == "stub"
    assert args.assembly == "full"
    assert args.vocabulary == "none"
    assert args.vocabulary_mechanism is None
    assert args.transcript is None
    assert args.baseline is False


def test_asr_leg_default_mechanism_is_the_products_own():
    args = cli.build_parser().parse_args(["asr-leg"])
    assert args.vocabulary_mechanism is None


def test_summary_leg_is_the_full_assembly_only():
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["summary-leg", "--assembly", "ic_only"])


def test_asr_fixture_swaps_only_the_transcript():
    fixture = summary_leg.load_leg2_fixture()
    swapped = summary_leg.asr_fixture(fixture, "[00:00:01] GM: hello\n")
    assert swapped.transcript == "[00:00:01] GM: hello"
    assert swapped.id == fixture.id + "-asr"
    assert swapped.events == fixture.events
    assert swapped.forbidden == fixture.forbidden
    assert swapped.stub_beats == fixture.stub_beats
    assert swapped.identities == fixture.identities


def test_leg3_on_the_golden_transcript_equals_leg2(tmp_path, capsys):
    """The control: feed leg 3 the golden transcript and it must score as leg 2.

    This is the property that makes "leg 3 minus leg 2" mean ASR error and
    nothing else -- both go through the same ``run_fixture``.
    """
    transcript = tmp_path / "full.asr.transcript.txt"
    transcript.write_text(golden.read_golden("full"), encoding="utf-8")
    code = cli.main(
        [
            "summary-leg",
            "--transcript",
            str(transcript),
            "--baseline",
            "--out",
            str(tmp_path),
        ]
    )
    assert code == 0
    record = json.loads((tmp_path / "full.summary-leg.json").read_text("utf-8"))
    assert record["leg"] == summary_leg.LEG_NAME
    assert record["provider"] == "stub"
    assert record["transcript_source"] == "file:full.asr.transcript.txt"
    assert record["asr"] is None
    assert record["summary_leg"] and record["baseline"]
    assert set(record["delta"]) == set(summary_leg.DELTA_FIELDS)
    assert all(v == 0 for v in record["delta"].values() if v is not None)
    out = capsys.readouterr().out
    assert "leg 3 (ASR)" in out and "3 minus 2" in out


def test_leg3_on_a_damaged_transcript_is_reported_not_hidden(tmp_path):
    """Drop the second half of the session: leg 3 may not beat leg 2."""
    lines = golden.read_golden("full").splitlines()
    transcript = tmp_path / "damaged.txt"
    transcript.write_text("\n".join(lines[: len(lines) // 2]), encoding="utf-8")
    cli.main(
        [
            "summary-leg",
            "--transcript",
            str(transcript),
            "--baseline",
            "--out",
            str(tmp_path),
        ]
    )
    record = json.loads((tmp_path / "damaged.summary-leg.json").read_text("utf-8"))
    assert record["delta"]["beat_validation_rate"] <= 0


def test_artifact_stem_names_the_mechanism_only_when_one_was_pinned():
    assert asr_leg.artifact_stem("full", "none", "hotwords") == "full"
    assert asr_leg.artifact_stem("full", "markers") == "full.vocab-markers"
    assert (
        asr_leg.artifact_stem("full", "markers", "hotwords")
        == "full.vocab-markers+hotwords"
    )


def test_calibration_key_keeps_the_control_and_default_slots_unchanged():
    assert cli._calibration_key("none", "hotwords") == "none"
    assert cli._calibration_key("markers", None) == "markers"
    assert cli._calibration_key("markers", "both") == "markers+both"


def test_the_mechanism_switch_sets_and_restores_the_products_own_switch():
    from app.config import settings

    before = settings.asr_vocabulary_style
    with asr_leg.pinned_vocabulary_mechanism("hotwords"):
        assert settings.asr_vocabulary_style == "hotwords"
    with asr_leg.pinned_vocabulary_mechanism("both"):
        assert settings.asr_vocabulary_style == "initial_prompt"
    with asr_leg.pinned_vocabulary_mechanism(None):
        assert settings.asr_vocabulary_style == before
    assert settings.asr_vocabulary_style == before


def test_an_unknown_mechanism_is_refused():
    with pytest.raises(ValueError):
        with asr_leg.pinned_vocabulary_mechanism("keyterms"):
            pass


def _transcribe_form(mechanism, tmp_path):
    """The form fields the product adapter puts on /transcribe under *mechanism*."""
    from app.providers.asr import LocalWhisperProvider

    seen: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(
                200,
                json={
                    "api_version": 2,
                    "capabilities": {
                        "initial_prompt": True,
                        "hotwords": True,
                        "word_timestamps": True,
                    },
                },
            )
        seen.append(request.read())
        return httpx.Response(200, json={"segments": []})

    real_client = httpx.AsyncClient

    class MockedClient(real_client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(*args, **kwargs)

    wav = tmp_path / "t.wav"
    wav.write_bytes(b"RIFF")

    async def go():
        provider = LocalWhisperProvider("http://asr.test")
        import unittest.mock as mock

        # Patch the constructor the adapter calls (CLAUDE memory: patch the
        # constructor, not the method), inside the mechanism switch so the
        # harness's own post wrapper is what sits on the class.
        with asr_leg.pinned_vocabulary_mechanism(mechanism):
            with mock.patch("app.providers.asr.httpx.AsyncClient", MockedClient):
                await provider.submit(
                    audio_path=wav, track_id="t", vocabulary=("Marlgate", "Viq")
                )

    asyncio.run(go())
    body = seen[0].decode("latin-1")
    return {f for f in ("initial_prompt", "hotwords") if f'name="{f}"' in body}


@pytest.mark.real_asr_probe
@pytest.mark.parametrize(
    ("mechanism", "fields"),
    [
        ("initial_prompt", {"initial_prompt"}),
        ("hotwords", {"hotwords"}),
        ("both", {"initial_prompt", "hotwords"}),
    ],
)
def test_each_mechanism_puts_the_vocabulary_in_the_fields_it_names(
    mechanism, fields, tmp_path
):
    assert _transcribe_form(mechanism, tmp_path) == fields


def test_the_run_provenance_names_the_mechanism(tmp_path):
    manifest = load_manifest()
    assert manifest  # loaded; the provenance builder needs only a LegResult
    leg = asr_leg.LegResult(
        assembly="full",
        segments=[],
        transcript="",
        kept_seconds={},
        original_seconds=0.0,
        total_kept_seconds=0.0,
        silent_dropped=[],
        elapsed_s=0.0,
        vocabulary_mechanism="hotwords",
        vocabulary_style_resolved="initial_prompt",
    )
    run = cli._run_provenance(leg)
    assert run["vocabulary_mechanism"] == "hotwords"
    # A fallback is visible as the request and the resolution disagreeing.
    assert run["vocabulary_style_resolved"] == "initial_prompt"
