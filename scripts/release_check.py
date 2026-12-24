#!/usr/bin/env python3
"""Refuse to publish a release tag that should not be published (#1674).

`.forgejo/workflows/release.yml` runs this before it creates a release or
pushes an image. A tag is easy to push from the wrong place, and what it
publishes is what hosts pull, so three things are checked:

* The tag's version is the version the code carries, and the other places that
  carry it agree (``check_version_sync``). Images tagged 5.5.0 that report 5.4.9
  break ``/api/meta`` and the bot's startup check.
* CI passed on this exact commit, in a push run or one started by hand. A tag
  can be pushed while its commit's run is still going, or after it failed.
* Whether ``:latest`` moves. Only a final release moves it, and only when no
  newer final release has been tagged: a 5.4.1 patch cut after 5.5.0 must not
  take ``:latest`` back. The answer is written as ``latest=true|false``.

Standard library only, so the job needs nothing installed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_version_sync  # noqa: E402

_FINAL_RE = re.compile(r"v(\d+)\.(\d+)\.(\d+)")


def version_problem(tag: str) -> str | None:
    """Why *tag* does not name the version in the code, or None."""
    code = check_version_sync.read_constants(
        check_version_sync.BACKEND_VERSION_FILE, {"APP_VERSION"}
    )["APP_VERSION"]
    if tag != f"v{code}":
        return (
            f"The tag is {tag}, but APP_VERSION at this commit is {code}. "
            "Tag the release commit, or set the version files first."
        )
    if check_version_sync.main() != 0:
        return "The version files do not agree (see above)."
    return None


def api(path: str) -> dict:
    """One authenticated GET against this repository's API."""
    url = f"{os.environ['SERVER_URL']}/api/v1/repos/{os.environ['REPO']}{path}"
    req = urllib.request.Request(
        url, headers={"Authorization": f"token {os.environ['TOKEN']}"}
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.load(resp)


def ci_problem(sha: str) -> str | None:
    """Why *sha* does not count as passed by CI, or None.

    Pull request runs do not count: they may test a merge that never landed."""
    query = urllib.parse.urlencode({"head_sha": sha, "limit": 50})
    try:
        runs = api(f"/actions/runs?{query}").get("workflow_runs") or []
    except Exception as exc:  # noqa: BLE001 - not proven, so not published
        return f"Could not read the CI runs for {sha} ({exc})."
    seen = [
        r
        for r in runs
        if r.get("commit_sha") == sha
        and r.get("workflow_id") == "ci.yml"
        and r.get("event") in ("push", "workflow_dispatch")
    ]
    if any(r.get("status") == "success" for r in seen):
        return None
    if not seen:
        return (
            f"CI has no push run for {sha}. Start one by hand on that commit's "
            "branch, then re-run this workflow."
        )
    states = ", ".join(f"{r.get('id')}: {r.get('status')}" for r in seen)
    return (
        f"CI has not passed on {sha} ({states}). Wait for it to pass, then "
        "re-run this workflow."
    )


def moves_latest(tag: str, tags: list[str]) -> bool:
    """True when *tag* is a final release and none of *tags* is a newer one."""
    mine = _FINAL_RE.fullmatch(tag)
    if not mine:
        return False
    finals = [m for m in map(_FINAL_RE.fullmatch, tags) if m]
    # Without its own tag in the list, the checkout did not fetch the tags, and
    # a newer release would go unseen.
    if tag not in tags:
        raise SystemExit(f"error: {tag} is not among this checkout's tags")
    number = tuple(map(int, mine.groups()))
    return number == max(tuple(map(int, m.groups())) for m in finals)


def _tags() -> list[str]:
    return subprocess.run(
        ["git", "tag", "--list", "v*"], capture_output=True, text=True, check=True
    ).stdout.split()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a release tag.")
    parser.add_argument("--tag", required=True)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args(argv)

    problems = [p for p in (version_problem(args.tag), ci_problem(args.sha)) if p]
    if problems:
        for problem in problems:
            print(f"Not releasing: {problem}", file=sys.stderr)
        return 1

    latest = moves_latest(args.tag, _tags())
    print(f"{args.tag} can be released. :latest {'moves' if latest else 'stays'}.")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as f:
            f.write(f"latest={'true' if latest else 'false'}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
