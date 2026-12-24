#!/usr/bin/env python3
"""What a CI run needs to do (the ci-speed audit, 2026-11-30).

Run by the `plan` job in .forgejo/workflows/ci.yml, after the journeys and
recording-path decisions. Two questions, each answered per job:

1. **Can this change affect the job at all?** Each rule names what the job's
   suite actually reads, measured with grep across the tests (the PR that
   added this lists the reads). On a pull request the diff is base...head. On
   a push it is everything since the newest commit of the branch whose own push
   run was green, not only what this push brought: a job that failed on the
   last push must run again even if this push does not touch what it reads
   (#1674). If there is no such commit, or the diff cannot be read, every job
   runs.

2. **Was this exact commit already tested by its pull request?** On a push
   only. A pull request's run tests the PR's head commit itself (verified:
   `commit_sha` of the run equals the PR head). With a fast-forward merge the
   commit that lands on the branch *is* that commit, so a job the PR run
   passed has already passed on this exact commit, and the push run does not
   repeat it. With a merge commit the SHA differs, no PR run is found, and the
   push runs in full: the release rule (a tag needs a green run on its exact
   commit) holds either way, because the green run is on that commit.

Anything the pull request skipped (phone and keyboard journeys, the harness
when the PR did not touch the recording path) still runs on the push. Any
error reading the API means "not tested": the job runs. This script only ever
removes work it can prove was done or cannot matter.

Writes `key=true|false` lines (and `projects=[...]`) to $GITHUB_OUTPUT and
says why for each, so a skipped job is explained in the plan job's log.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request

# A job runs when any changed file matches its `runs` pattern. `backend` is
# the other way round: its suite reads widely (scripts, compose files, the
# nginx config, a few frontend and tools files), so it is skipped only when
# every changed file is one it provably never reads.
RUNS = {
    # vitest reads its own tree, the backend's sheet definitions and the list
    # of notification kinds (src/shell/AppFrame.test.jsx).
    "frontend": r"^(webapp/frontend/|webapp/backend/app/sheets/"
    r"|webapp/backend/app/models/notification\.py$|\.forgejo/)",
    # The bot's tests read bot/ and docs/INTEGRATIONS.md.
    "bot": r"^(bot/|docs/INTEGRATIONS\.md$|\.forgejo/)",
    # The stub eval harness imports the backend.
    "evals": r"^(webapp/backend/|\.forgejo/)",
    # The images are built from these (see .dockerignore and the Dockerfile).
    "docker": r"^(Dockerfile$|\.dockerignore$|docker/|webapp/|bot/|\.forgejo/)",
}
BACKEND_NEVER_READS = r"^(docs/|changelog\.d/|\.claude/|[^/]+\.md$|LICENSE$|webapp/frontend/(src|public|e2e)/|bot/|tools/)"
BACKEND_READS_ANYWAY = (
    r"^(webapp/frontend/src/wiki/fillData\.js|webapp/frontend/src/calendar/cases\.json"
    r"|bot/questboard_bot/api_client\.py|tools/feedback-site/static/(fill-data|names-people)\.js"
    # tests/export/test_import_bounds.py checks the import limits it documents.
    r"|docs/OPERATIONS\.md)$"
)
ALL_PROJECTS = ["desktop", "phone", "keyboard"]


def out(key: str, value: str) -> None:
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
        f.write(f"{key}={value}\n")


def last_green_push() -> str | None:
    """The newest commit behind HEAD that this branch's push run passed on.

    A green push run answers for everything up to its commit: the jobs it did
    not run were ruled out by this script against the green run before it.
    None when there is no such run, or anything cannot be read."""
    ref = os.environ.get("REF", "")
    if not ref.startswith("refs/heads/"):
        return None
    query = urllib.parse.urlencode(
        {
            "event": "push",
            "status": "success",
            "workflow_id": "ci.yml",
            "ref": ref,
            "limit": 50,
        }
    )
    try:
        runs = api(f"/actions/runs?{query}").get("workflow_runs") or []
        green = [
            r
            for r in runs
            if r.get("event") == "push"
            and r.get("workflow_id") == "ci.yml"
            and r.get("status") == "success"
            and re.fullmatch(r"[0-9a-f]{40}", r.get("commit_sha") or "")
        ]
    except Exception as exc:  # noqa: BLE001 - not proven, so not used
        print(f"Could not read this branch's earlier runs ({exc}).")
        return None
    for run in sorted(green, key=lambda r: r.get("id", 0), reverse=True):
        sha = run["commit_sha"]
        # A run from before a force-push says nothing about this history.
        if _git("merge-base", "--is-ancestor", sha, "HEAD") is not None:
            print(f"Last green push run on this branch: {run.get('id')}, {sha}.")
            return sha
    return None


def _git(*args: str) -> str | None:
    """git's output, or None when it failed."""
    try:
        return subprocess.run(
            ["git", *args], capture_output=True, text=True, check=True
        ).stdout
    except (subprocess.CalledProcessError, OSError):
        return None


def changed_files() -> list[str] | None:
    event = os.environ.get("EVENT", "")
    if event == "pull_request":
        base = os.environ.get("BASE", "")
        rng = f"{base}...HEAD" if base else ""
    elif event == "push":
        green = last_green_push()
        rng = f"{green}..HEAD" if green else ""
    else:
        return None
    if not rng:
        return None
    diff = _git("diff", "--no-renames", "--name-only", rng)
    if diff is None:
        return None
    files = [f for f in diff.splitlines() if f.strip()]
    return files or None


def affected(files: list[str] | None) -> dict[str, bool]:
    if files is None:
        return {k: True for k in [*RUNS, "backend"]}
    got = {k: any(re.search(p, f) for f in files) for k, p in RUNS.items()}
    got["backend"] = any(
        not re.search(BACKEND_NEVER_READS, f) or re.search(BACKEND_READS_ANYWAY, f)
        for f in files
    )
    return got


def _get(url: str, token: str | None) -> dict:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"token {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def api(path: str) -> dict:
    """The repository's API, with the job token if it is allowed, else
    anonymously (which only answers while the repository is public)."""
    base = f"{os.environ['SERVER_URL']}/api/v1/repos/{os.environ['REPO']}"
    token = os.environ.get("TOKEN") or None
    try:
        return _get(base + path, token)
    except Exception:  # noqa: BLE001 - try without the token, then give up
        return _get(base + path, None)


def tested_by_pull_request() -> dict[str, bool] | None:
    """For a push: which jobs a green pull_request run of this exact commit
    passed. None when there is no such run, or anything cannot be read."""
    if os.environ.get("EVENT") != "push":
        return None
    sha = os.environ.get("SHA", "")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        return None
    try:
        runs = api(f"/actions/runs?head_sha={sha}&limit=50").get("workflow_runs", [])
        green = [
            r
            for r in runs
            if r.get("event") == "pull_request"
            and r.get("workflow_id") == "ci.yml"
            and r.get("status") == "success"
            and r.get("commit_sha") == sha
        ]
        if not green:
            return None
        run = max(green, key=lambda r: r.get("id", 0))
        jobs = api(f"/actions/runs/{run['id']}/jobs?limit=50")
        jobs = jobs.get("jobs", []) if isinstance(jobs, dict) else jobs
    except Exception as exc:  # noqa: BLE001 - not proven, so not reused
        print(f"Could not read the pull request's run ({exc}); everything runs.")
        return None
    ok = [j["name"] for j in jobs if j.get("status") == "success"]

    def passed(prefix: str, count: int = 1) -> bool:
        return sum(1 for n in ok if n.startswith(prefix)) >= count

    print(f"This commit was tested by pull request run {run['id']}.")
    got = {
        "frontend": passed("Frontend (shard", 2),
        "backend": passed("Backend migration, tests, and audit", 3),
        "evals": passed("Summarisation accuracy eval harness"),
        "bot": passed("Bot tests and audit"),
        "quick": passed("Quick checks"),
        "docker": passed("Docker image build"),
        "audio": passed("Synthetic session harness"),
    }
    for p in ALL_PROJECTS:
        got[f"journeys-{p}"] = passed(f"End-to-end journeys ({p})")
    return got


def main() -> int:
    files = changed_files()
    if files is None:
        print("Could not read what changed (or a manual run): every job may run.")
    need = affected(files)
    done = tested_by_pull_request() or {}

    for key in ["frontend", "backend", "evals", "bot", "docker"]:
        if done.get(key):
            out(key, "false")
            print(
                f"{key}: passed on this exact commit in its pull request; not repeated."
            )
        elif not need[key]:
            out(key, "false")
            print(f"{key}: nothing it reads changed; skipped.")
        else:
            out(key, "true")
            print(f"{key}: runs.")

    if done.get("quick"):
        out("quick", "false")
        print("quick: passed on this exact commit in its pull request; not repeated.")
    else:
        out("quick", "true")
        print("quick: runs.")

    # The journeys and the harness keep their own rules (decided in the steps
    # before this one); this only removes what the pull request already ran.
    audio = os.environ.get("AUDIO", "true") == "true"
    if audio and done.get("audio"):
        audio = False
        print(
            "synthetic harness: passed on this exact commit in its pull request; not repeated."
        )
    out("audio", "true" if audio else "false")

    run = os.environ.get("JOURNEYS_RUN", "true") == "true"
    try:
        projects = json.loads(os.environ.get("JOURNEYS_PROJECTS") or "[]")
    except ValueError:
        projects = ALL_PROJECTS
    if run:
        left = [p for p in projects if not done.get(f"journeys-{p}")]
        for p in projects:
            if p not in left:
                print(
                    f"journeys ({p}): passed on this exact commit in its pull request; not repeated."
                )
        projects, run = (left, True) if left else (["desktop"], False)
    out("run", "true" if run else "false")
    out("projects", json.dumps(projects))
    return 0


if __name__ == "__main__":
    sys.exit(main())
