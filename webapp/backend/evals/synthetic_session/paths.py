"""Where everything lives.

The committed audio sits under ``evals/fixtures/`` because that is the only path
``CLAUDE.md``'s committed-audio carve-out allows and the only path
``.gitignore``'s ``!webapp/backend/evals/fixtures/**/*.opus`` negation covers.
The code sits beside it in ``evals/synthetic_session/``. Data and code are kept
apart deliberately: the manifest is reviewed as code, and the clips are build
output that happens to be committed, so a diff to a clip without a matching
manifest change should be read as suspicious.
"""

from __future__ import annotations

from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
EVALS_DIR = PACKAGE_DIR.parent
BACKEND_DIR = EVALS_DIR.parent

FIXTURE_DIR = EVALS_DIR / "fixtures" / "synthetic_session"
CLIPS_DIR = FIXTURE_DIR / "clips"
GOLDEN_DIR = FIXTURE_DIR / "golden"
MANIFEST_PATH = FIXTURE_DIR / "manifest.json"
SCREENING_PATH = FIXTURE_DIR / "screening.json"
CLIP_VERIFICATION_PATH = FIXTURE_DIR / "clip_verification.json"
CALIBRATION_PATH = FIXTURE_DIR / "calibration.json"
RESULTS_DIR = EVALS_DIR / "results"


def golden_transcript_path(assembly: str) -> Path:
    return GOLDEN_DIR / f"{assembly}.transcript.txt"
