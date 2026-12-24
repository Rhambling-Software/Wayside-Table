"""scripts/ci_plan.py: which CI jobs a change can affect (ci-speed audit).

The rules may only ever remove work that provably cannot matter, so these pin
the cases where a job must still run as firmly as the ones where it skips.
"""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "ci_plan.py"


@pytest.fixture(scope="module")
def plan():
    spec = importlib.util.spec_from_file_location("ci_plan", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_an_unreadable_diff_runs_everything(plan):
    assert all(plan.affected(None).values())


def test_docs_only_skips_every_test_job(plan):
    got = plan.affected(
        ["docs/design/foundry-sync.md", "changelog.d/x.added.md", "README.md"]
    )
    assert got == {
        "frontend": False,
        "bot": False,
        "evals": False,
        "docker": False,
        "backend": False,
    }


def test_the_bots_integration_doc_still_runs_the_bot(plan):
    assert plan.affected(["docs/INTEGRATIONS.md"])["bot"] is True


def test_frontend_only_skips_the_backend_and_bot(plan):
    got = plan.affected(["webapp/frontend/src/pages/sheet/FoundryStrip.jsx"])
    assert got["frontend"] and got["docker"]
    assert not got["backend"] and not got["bot"] and not got["evals"]


@pytest.mark.parametrize(
    "path",
    [
        "webapp/frontend/src/wiki/fillData.js",
        "webapp/frontend/src/calendar/cases.json",
        "webapp/frontend/nginx.conf",
        "webapp/frontend/nginx-security-headers.conf",
        "webapp/frontend/package.json",
        "bot/questboard_bot/api_client.py",
        "tools/feedback-site/static/fill-data.js",
        "tools/feedback-site/static/names-people.js",
        "docs/OPERATIONS.md",  # test_import_bounds reads the limits it documents
        "scripts/check_version_sync.py",
        "docker-compose.yml",
        "Dockerfile",
    ],
)
def test_files_the_backend_reads_from_elsewhere_run_it(plan, path):
    assert plan.affected([path])["backend"] is True


def test_the_backends_sheet_definitions_run_the_frontend(plan):
    assert (
        plan.affected(["webapp/backend/app/sheets/builtin/dnd5e/character.json"])[
            "frontend"
        ]
        is True
    )


def test_the_notification_kinds_run_the_frontend(plan):
    """AppFrame.test.jsx reads the kinds out of the backend's model."""
    path = "webapp/backend/app/models/notification.py"
    assert plan.affected([path])["frontend"] is True


def test_backend_only_skips_the_frontend_and_bot(plan):
    got = plan.affected(["webapp/backend/app/services/foundry_sheets.py"])
    assert got["backend"] and got["evals"] and got["docker"]
    assert not got["frontend"] and not got["bot"]


def test_the_foundry_module_runs_the_backend_not_the_frontend(plan):
    got = plan.affected(["webapp/backend/app/foundry/module/scripts/sheets5e.js"])
    assert got["backend"] and not got["frontend"]


def test_a_workflow_change_runs_everything(plan):
    assert all(plan.affected([".forgejo/workflows/ci.yml"]).values())


def test_an_unknown_path_runs_the_backend(plan):
    assert plan.affected(["something/new.txt"])["backend"] is True


def test_nothing_is_reused_off_a_push(plan, monkeypatch):
    monkeypatch.setenv("EVENT", "pull_request")
    assert plan.tested_by_pull_request() is None


def test_an_api_failure_reuses_nothing(plan, monkeypatch):
    monkeypatch.setenv("EVENT", "push")
    monkeypatch.setenv("SHA", "a" * 40)

    def boom(path):
        raise OSError("no network")

    monkeypatch.setattr(plan, "api", boom)
    assert plan.tested_by_pull_request() is None


def test_only_jobs_the_pull_request_passed_are_reused(plan, monkeypatch):
    sha = "b" * 40
    monkeypatch.setenv("EVENT", "push")
    monkeypatch.setenv("SHA", sha)
    jobs = [
        {"name": "Frontend (shard 1/2)", "status": "success"},
        {"name": "Frontend (shard 2/2)", "status": "success"},
        {"name": "Backend migration, tests, and audit", "status": "success"},
        {"name": "Backend migration, tests, and audit-1", "status": "success"},
        {"name": "Backend migration, tests, and audit-2", "status": "failure"},
        {"name": "Synthetic session harness (no GPU, no LLM)", "status": "skipped"},
        {"name": "End-to-end journeys (desktop)", "status": "success"},
    ]

    def fake(path):
        if path.startswith("/actions/runs?"):
            return {
                "workflow_runs": [
                    {
                        "id": 7,
                        "event": "pull_request",
                        "workflow_id": "ci.yml",
                        "status": "success",
                        "commit_sha": sha,
                    },
                    {
                        "id": 8,
                        "event": "push",
                        "workflow_id": "ci.yml",
                        "status": "success",
                        "commit_sha": sha,
                    },
                ]
            }
        return {"jobs": jobs}

    monkeypatch.setattr(plan, "api", fake)
    got = plan.tested_by_pull_request()
    assert got["frontend"] is True
    assert got["backend"] is False  # one shard did not pass
    assert got["audio"] is False  # skipped on the PR: still runs on the push
    assert got["journeys-desktop"] is True
    assert got["journeys-phone"] is False


def test_a_red_pull_request_run_reuses_nothing(plan, monkeypatch):
    sha = "c" * 40
    monkeypatch.setenv("EVENT", "push")
    monkeypatch.setenv("SHA", sha)
    monkeypatch.setattr(
        plan,
        "api",
        lambda path: {
            "workflow_runs": [
                {
                    "id": 9,
                    "event": "pull_request",
                    "workflow_id": "ci.yml",
                    "status": "failure",
                    "commit_sha": sha,
                }
            ]
        },
    )
    assert plan.tested_by_pull_request() is None


# ── What a push is measured against (#1674) ─────────────────────────────────

_REF = "refs/heads/develop/9.9"


@pytest.fixture
def history(tmp_path, monkeypatch):
    """A repository with one commit per file named, checked out at the last."""

    def git(*args):
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def commit(path):
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(path, encoding="utf-8")
        git("add", "-A")
        git("commit", "-q", "-m", path)
        return git("rev-parse", "HEAD")

    git("init", "-q")
    commit.git = git
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EVENT", "push")
    monkeypatch.setenv("REF", _REF)
    return commit


def _run(run_id, sha, status="success", event="push", workflow="ci.yml"):
    return {
        "id": run_id,
        "event": event,
        "workflow_id": workflow,
        "status": status,
        "commit_sha": sha,
    }


def _runs(plan, monkeypatch, *runs):
    asked = []

    def fake(path):
        asked.append(path)
        return {"workflow_runs": list(runs)}

    monkeypatch.setattr(plan, "api", fake)
    return asked


def test_what_a_red_push_changed_is_still_counted_by_the_next(
    plan, monkeypatch, history
):
    green = history("README.md")
    red = history("bot/questboard_bot/main.py")
    history("docs/API.md")
    asked = _runs(plan, monkeypatch, _run(12, red, status="failure"), _run(11, green))

    files = plan.changed_files()

    assert files == ["bot/questboard_bot/main.py", "docs/API.md"]
    assert plan.affected(files)["bot"] is True
    # The API returns nothing for a short branch name, only for the full ref.
    assert "ref=refs%2Fheads%2Fdevelop%2F9.9" in asked[0]


def test_the_newest_green_push_is_the_base(plan, monkeypatch, history):
    first = history("README.md")
    second = history("bot/questboard_bot/main.py")
    history("docs/API.md")
    _runs(plan, monkeypatch, _run(11, first), _run(12, second))
    assert plan.changed_files() == ["docs/API.md"]


def test_a_green_run_that_is_not_behind_this_commit_is_not_the_base(
    plan, monkeypatch, history
):
    first = history("README.md")
    dropped = history("bot/questboard_bot/main.py")
    history.git("reset", "-q", "--hard", first)
    history("docs/API.md")
    _runs(plan, monkeypatch, _run(12, dropped), _run(11, first))
    assert plan.changed_files() == ["docs/API.md"]


def test_only_this_workflows_push_runs_are_a_base(plan, monkeypatch, history):
    history("README.md")
    second = history("bot/questboard_bot/main.py")
    history("docs/API.md")
    _runs(
        plan,
        monkeypatch,
        _run(12, second, event="pull_request"),
        _run(13, second, workflow="docs.yml"),
        _run(14, second, status="cancelled"),
    )
    assert plan.changed_files() is None


def test_a_push_runs_everything_when_the_earlier_runs_cannot_be_read(
    plan, monkeypatch, history
):
    history("README.md")

    def boom(path):
        raise OSError("no network")

    monkeypatch.setattr(plan, "api", boom)
    assert plan.changed_files() is None
