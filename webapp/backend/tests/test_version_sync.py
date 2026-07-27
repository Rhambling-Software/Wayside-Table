"""Tests for scripts/check_version_sync.py (#268).

The point of these is that the guard can actually *fail*. When the constants are
in sync — the normal case — CI only ever exercises the success path, so a typo
that made the check unconditionally pass would go unnoticed forever and the
drift it exists to catch would come straight back.

Lives in the backend suite because that job already runs pytest and the backend
owns `app/version.py`; the script itself is repo-level and imported by path.
"""

import importlib.util
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "check_version_sync.py"


def _load_checker():
    spec = importlib.util.spec_from_file_location("check_version_sync", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_pair(
    tmp_path: Path,
    *,
    app: str,
    backend_contract: int,
    expected_app: str,
    bot_contract: int,
) -> tuple[Path, Path]:
    backend = tmp_path / "version.py"
    backend.write_text(
        f'"""docstring"""\n'
        f'APP_VERSION = "{app}"\n'
        f"BOT_CONTRACT_VERSION = {backend_contract}\n",
        encoding="utf-8",
    )
    bot = tmp_path / "api_client.py"
    bot.write_text(
        f"BOT_CONTRACT_VERSION = {bot_contract}\n"
        f'BOT_EXPECTED_APP_VERSION = "{expected_app}"\n',
        encoding="utf-8",
    )
    return backend, bot


@pytest.fixture
def checker(monkeypatch, tmp_path):
    """The script module, with its file paths redirected at temp fixtures."""
    module = _load_checker()

    def point_at(*, app, backend_contract, expected_app, bot_contract):
        backend, bot = _write_pair(
            tmp_path,
            app=app,
            backend_contract=backend_contract,
            expected_app=expected_app,
            bot_contract=bot_contract,
        )
        monkeypatch.setattr(module, "BACKEND_VERSION_FILE", backend)
        monkeypatch.setattr(module, "BOT_VERSION_FILE", bot)
        return module

    module.point_at = point_at
    return module


def test_passes_when_both_pairs_agree(checker, capsys):
    checker.point_at(
        app="3.11.0", backend_contract=1, expected_app="3.11.0", bot_contract=1
    )
    assert checker.main() == 0
    assert "Version sync OK" in capsys.readouterr().out


def test_fails_when_app_version_drifts(checker, capsys):
    checker.point_at(
        app="3.11.0", backend_contract=1, expected_app="3.6.1", bot_contract=1
    )
    assert checker.main() == 1
    err = capsys.readouterr().err
    assert "APP_VERSION / BOT_EXPECTED_APP_VERSION mismatch" in err
    assert "3.6.1" in err


def test_fails_when_contract_version_drifts(checker, capsys):
    """The serious one — a mismatch makes the bot refuse to start."""
    checker.point_at(
        app="3.11.0", backend_contract=2, expected_app="3.11.0", bot_contract=1
    )
    assert checker.main() == 1
    err = capsys.readouterr().err
    assert "BOT_CONTRACT_VERSION mismatch" in err
    assert "refuse to start" in err


def test_reports_both_failures_at_once(checker, capsys):
    """Don't make the developer fix one, re-run, and discover the other."""
    checker.point_at(
        app="3.11.0", backend_contract=2, expected_app="3.6.1", bot_contract=1
    )
    assert checker.main() == 1
    err = capsys.readouterr().err
    assert "BOT_CONTRACT_VERSION mismatch" in err
    assert "APP_VERSION / BOT_EXPECTED_APP_VERSION mismatch" in err


def test_missing_constant_is_an_error_not_a_silent_pass(checker, tmp_path, monkeypatch):
    """A renamed constant must fail loudly rather than quietly checking nothing."""
    backend = tmp_path / "version.py"
    backend.write_text('APP_VERSION = "3.11.0"\n', encoding="utf-8")  # no contract
    bot = tmp_path / "api_client.py"
    bot.write_text(
        'BOT_CONTRACT_VERSION = 1\nBOT_EXPECTED_APP_VERSION = "3.11.0"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(checker, "BACKEND_VERSION_FILE", backend)
    monkeypatch.setattr(checker, "BOT_VERSION_FILE", bot)

    with pytest.raises(SystemExit) as exc:
        checker.main()
    assert "missing expected constant" in str(exc.value)


def test_missing_file_is_an_error(checker, tmp_path, monkeypatch):
    monkeypatch.setattr(checker, "BACKEND_VERSION_FILE", tmp_path / "nope.py")
    with pytest.raises(SystemExit) as exc:
        checker.main()
    assert "not found" in str(exc.value)


def test_the_real_repo_files_are_in_sync():
    """The invariant itself, against the checked-in files."""
    module = _load_checker()
    assert module.main() == 0
