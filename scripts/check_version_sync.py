#!/usr/bin/env python3
"""Fail if the backend and bot version constants have drifted apart (#268).

Both `CLAUDE.md` and `bot/CLAUDE.md` require these be bumped on *both* sides in
the same commit. This turns that convention into something CI enforces.

Two invariants:

* ``BOT_CONTRACT_VERSION`` — the wire contract. The bot's startup handshake
  calls ``SystemExit(1)`` on a mismatch, so a commit that bumps only one side
  goes green in CI and then the bot refuses to start on deploy. Catching it here
  turns a failed deploy into a failed CI run.
* ``APP_VERSION`` vs ``BOT_EXPECTED_APP_VERSION`` — the backend release the bot
  build was cut alongside. Only informational at runtime, but it drifted from
  3.6.1 across six releases precisely because nothing checked it, and a warning
  that is always wrong trains you to ignore the one that matters.

The constants are read with ``ast`` rather than imported: the backend and bot
have separate dependency sets, so importing either module would drag in its
whole runtime (FastAPI/SQLAlchemy, or discord.py) just to read two literals.
That also keeps this script dependency-free, so CI can run it on a bare Python.

Run directly, or via ``make check-versions``.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_VERSION_FILE = REPO_ROOT / "webapp" / "backend" / "app" / "version.py"
BOT_VERSION_FILE = REPO_ROOT / "bot" / "questboard_bot" / "api_client.py"


def _rel(path: Path) -> str:
    """Repo-relative path for display, falling back to the absolute path.

    Never raises: these strings are built while reporting a failure, and a
    crash in the error path would replace the diagnosis with a traceback.
    """
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def read_constants(path: Path, names: set[str]) -> dict[str, object]:
    """Return the module-level literal assignments in *path* matching *names*.

    Only simple ``NAME = <literal>`` assignments at module level are considered,
    which is exactly how both files declare these.
    """
    if not path.exists():
        sys.exit(f"error: expected version file not found: {path}")

    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: dict[str, object] = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id in names:
                try:
                    found[target.id] = ast.literal_eval(node.value)
                except ValueError:
                    sys.exit(
                        f"error: {path.name}:{node.lineno}: {target.id} is not a "
                        f"literal; this check can only read literal assignments."
                    )

    missing = names - found.keys()
    if missing:
        sys.exit(
            f"error: {path} is missing expected constant(s): "
            f"{', '.join(sorted(missing))}"
        )
    return found


def main() -> int:
    backend = read_constants(
        BACKEND_VERSION_FILE, {"APP_VERSION", "BOT_CONTRACT_VERSION"}
    )
    bot = read_constants(
        BOT_VERSION_FILE, {"BOT_CONTRACT_VERSION", "BOT_EXPECTED_APP_VERSION"}
    )

    failures: list[str] = []

    if backend["BOT_CONTRACT_VERSION"] != bot["BOT_CONTRACT_VERSION"]:
        failures.append(
            "BOT_CONTRACT_VERSION mismatch — the bot will refuse to start:\n"
            f"    backend {_rel(BACKEND_VERSION_FILE)}: "
            f"{backend['BOT_CONTRACT_VERSION']}\n"
            f"    bot     {_rel(BOT_VERSION_FILE)}: "
            f"{bot['BOT_CONTRACT_VERSION']}\n"
            "    Bump both sides in the same commit. Only bump it at all for a\n"
            "    backwards-incompatible /api/bot/* change; additive changes do not."
        )

    if backend["APP_VERSION"] != bot["BOT_EXPECTED_APP_VERSION"]:
        failures.append(
            "APP_VERSION / BOT_EXPECTED_APP_VERSION mismatch:\n"
            f"    backend APP_VERSION:            {backend['APP_VERSION']}\n"
            f"    bot     BOT_EXPECTED_APP_VERSION: "
            f"{bot['BOT_EXPECTED_APP_VERSION']}\n"
            "    Set BOT_EXPECTED_APP_VERSION to the backend APP_VERSION as part\n"
            "    of the release commit (see docs/OPERATIONS.md, \"Cutting a release\")."
        )

    if failures:
        print("Version sync check FAILED\n", file=sys.stderr)
        for failure in failures:
            print(f"  - {failure}\n", file=sys.stderr)
        return 1

    print(
        "Version sync OK — "
        f"app {backend['APP_VERSION']}, "
        f"bot contract v{backend['BOT_CONTRACT_VERSION']}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
