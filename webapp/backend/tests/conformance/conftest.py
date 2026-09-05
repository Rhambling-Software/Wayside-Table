"""Fixtures and parametrisation for the conformance suite (#359).

Every test in this package takes an ``asr_case`` or an ``llm_case`` and is run
once per adapter. The set of adapters is decided here, at collection time, so
that ``--live`` adds a case rather than changing what any test does.

``--live`` itself is declared in the parent ``tests/conftest.py``: pytest only
reads ``pytest_addoption`` from conftests it loads during startup, and running
the whole suite (``pytest``) never descends into this directory early enough for
an option declared here to exist.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.conformance.cases import asr_cases, llm_cases
from tests.conformance.stubs import write_silence_wav


def _live_requested(config) -> bool:
    return bool(config.getoption("--live", default=False))


def pytest_configure(config) -> None:
    """Refuse to run live from CI.

    A live run talks to a real, possibly metered endpoint, and a scheduled CI
    job that quietly does so every push is both a cost and a flake source — the
    suite would start failing for reasons that have nothing to do with the
    commit. The monthly canary (``app.tasks.canary_tasks``) is the sanctioned
    way to touch a real provider on a schedule; it runs against the deployment's
    own configuration, not against CI's.
    """
    if _live_requested(config) and os.environ.get("CI"):
        raise pytest.UsageError(
            "--live must not run in CI: it calls a real provider. Run it "
            "locally or from an operator's shell (make conformance-live)."
        )


def pytest_generate_tests(metafunc) -> None:
    live = _live_requested(metafunc.config)
    if "asr_case" in metafunc.fixturenames:
        cases = asr_cases(live)
        metafunc.parametrize("asr_case", cases, ids=[c.id for c in cases])
    if "llm_case" in metafunc.fixturenames:
        cases = llm_cases(live)
        metafunc.parametrize("llm_case", cases, ids=[c.id for c in cases])


@pytest.fixture
def audio(tmp_path: Path) -> Path:
    """One second of real 16 kHz mono silence — what the bot actually writes.

    Silence rather than speech because the assertions are about the contract,
    not about accuracy: a live endpoint returns an empty transcript for this,
    which every conformance case tolerates by design.
    """
    return write_silence_wav(tmp_path / "track.wav", seconds=1.0)
