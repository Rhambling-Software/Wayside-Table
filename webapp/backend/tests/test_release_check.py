"""scripts/release_check.py: what stops a release tag (#1674)."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[3]
_SHA = "a" * 40


@pytest.fixture
def check(monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "release_check", _ROOT / "scripts" / "release_check.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(
        module.check_version_sync,
        "read_constants",
        lambda path, names: {"APP_VERSION": "5.5.0"},
    )
    monkeypatch.setattr(module.check_version_sync, "main", lambda: 0)
    monkeypatch.setattr(module, "api", lambda path: {"workflow_runs": [_run()]})
    monkeypatch.setattr(module, "_tags", lambda: ["v5.4.0", "v5.5.0"])
    return module


def _run(**changes) -> dict:
    return {
        "id": 7,
        "event": "push",
        "workflow_id": "ci.yml",
        "status": "success",
        "commit_sha": _SHA,
        **changes,
    }


def _release(check, tag="v5.5.0") -> int:
    return check.main(["--tag", tag, "--sha", _SHA])


def test_a_tested_commit_with_its_own_version_is_released(check, tmp_path, monkeypatch):
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    assert _release(check) == 0
    assert output.read_text() == "latest=true\n"


@pytest.mark.parametrize("tag", ["v5.4.9", "v5.5.0-rc1", "5.5.0"])
def test_a_tag_that_is_not_the_codes_version_is_refused(check, capsys, tag):
    assert _release(check, tag) == 1
    assert "APP_VERSION at this commit is 5.5.0" in capsys.readouterr().err


def test_version_files_that_disagree_are_refused(check, monkeypatch):
    monkeypatch.setattr(check.check_version_sync, "main", lambda: 1)
    assert _release(check) == 1


@pytest.mark.parametrize(
    "runs",
    [
        [],
        [_run(status="failure")],
        [_run(status="running")],
        [_run(event="pull_request")],
        [_run(workflow_id="docs.yml")],
        [_run(commit_sha="b" * 40)],
    ],
    ids=["no run", "red", "still going", "pull request", "other file", "other commit"],
)
def test_a_commit_ci_has_not_passed_is_refused(check, monkeypatch, runs):
    monkeypatch.setattr(check, "api", lambda path: {"workflow_runs": runs})
    assert _release(check) == 1


def test_a_run_started_by_hand_counts(check, monkeypatch):
    runs = [_run(status="failure"), _run(id=8, event="workflow_dispatch")]
    monkeypatch.setattr(check, "api", lambda path: {"workflow_runs": runs})
    assert _release(check) == 0


def test_an_api_that_does_not_answer_is_a_refusal(check, monkeypatch, capsys):
    def down(path):
        raise OSError("no route")

    monkeypatch.setattr(check, "api", down)
    assert _release(check) == 1
    assert "Could not read the CI runs" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("tag", "others", "moves"),
    [
        ("v5.5.0", ["v5.4.0", "v5.4.10"], True),
        ("v5.10.0", ["v5.9.0"], True),
        ("v5.4.1", ["v5.4.0", "v5.5.0"], False),
        ("v5.4.1", ["v5.4.0", "v5.5.0-rc1"], True),
        ("v5.5.0-rc1", ["v5.4.0"], False),
    ],
    ids=["newest", "by number", "older patch", "only an rc is newer", "rc"],
)
def test_latest_moves_only_for_the_newest_final_release(check, tag, others, moves):
    assert check.moves_latest(tag, [*others, tag]) is moves


def test_a_checkout_without_the_tags_is_an_error(check):
    with pytest.raises(SystemExit, match="not among"):
        check.moves_latest("v5.4.1", [])


def _jobs() -> dict[str, str]:
    text = (_ROOT / ".forgejo/workflows/release.yml").read_text(encoding="utf-8")
    parts = re.split(r"^  ([a-z]+):\n", text.split("\njobs:\n", 1)[1], flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def test_nothing_is_published_before_the_check():
    jobs = _jobs()
    assert "scripts/release_check.py" in jobs.pop("check")
    assert set(jobs) == {"release", "images"}
    for name, body in jobs.items():
        assert "\n    needs: check\n" in body, name


def test_latest_follows_the_check():
    images = _jobs()["images"]
    assert "LATEST: ${{ needs.check.outputs.latest }}" in images
    assert 'if [ "$LATEST" = true ]; then' in images


def test_no_workflow_mounts_the_checkout_into_a_container():
    """The daemon is the runner's host, where the job's checkout does not exist:
    the mount is an empty directory. The Foundry module's tests ran like that,
    and passed, with no test in them."""
    for path in (_ROOT / ".forgejo/workflows").glob("*.yml"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.lstrip().startswith("#"):
                assert not re.search(
                    r"(-v|--volume|source=|src=)[ =]?[\"']?(\$\{?PWD|\$\(pwd|\.)", line
                ), f"{path.name}: {line.strip()}"
