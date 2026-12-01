"""scripts/ci_plan.py: which CI jobs a change can affect (ci-speed audit).

The rules may only ever remove work that provably cannot matter, so these pin
the cases where a job must still run as firmly as the ones where it skips.
"""

from __future__ import annotations

import importlib.util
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
        "webapp/frontend/package.json",
        "bot/questboard_bot/api_client.py",
        "tools/feedback-site/static/fill-data.js",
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
