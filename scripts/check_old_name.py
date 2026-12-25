"""Fail if the old name, Quest Board, comes back (#1799).

The project became Wayside Table in 5.5.0. Identifiers that only software reads
(``questboard``, ``quest-board``, ``qb_``) keep the old name on purpose and are
not looked for: docs/OPERATIONS.md, "Upgrading to 5.5.0", lists them.

Usage: ``python scripts/check_old_name.py`` from anywhere in the repository.
"""

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# The two words, also when a line break, a comment marker or a tag sits between.
OLD_NAME = re.compile(r"\bQuest(?:\s|&nbsp;|\u00a0|<[^<>]*>|[#*/>|])+Board\b")

# History: written under the old name, and left as it was.
HISTORY = (
    "CHANGELOG.md",
    "docs/ROADMAP-COMPLETED.md",
    "docs/design/redesign-surfaces/",
    "docs/design/rules-reference-investigation-2026-09.md",
    "docs/design/v4.4.0-concepts/",
    "docs/design/v4.5.0-brief.md",
    "docs/design/v4.5.0-build-plan.md",
    "docs/design/wording/1122-",
    "docs/security-remediation-plan.md",
    "docs/security-rollout-checklist.md",
    "webapp/backend/alembic/versions/",
    "webapp/backend/evals/fixtures/",
)

# Places that say the old name on purpose, and how often.
ALLOWED = {
    "README.md": 1,
    "changelog.d/1798-wayside-table.changed.md": 1,
    "docs/OPERATIONS.md": 2,
    "scripts/check_old_name.py": 1,
    # A world paired before the rename has a journal folder of that name.
    "webapp/backend/app/foundry/module/scripts/main.js": 2,
    "webapp/frontend/src/ui/Footer/Footer.test.jsx": 1,
    "webapp/frontend/src/ui/Footer/index.jsx": 1,
}


def problems(name: str, text: str) -> list[str]:
    """One line for each use of the old name in *text* beyond those allowed."""
    if name.startswith(HISTORY):
        return []
    found = [text.count("\n", 0, m.start()) + 1 for m in OLD_NAME.finditer(text)]
    if len(found) <= ALLOWED.get(name, 0):
        return []
    return [f"{name}:{line}: says the old name" for line in found]


def main() -> int:
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, check=True
    )
    failures: list[str] = []
    for name in listed.stdout.decode("utf-8").split("\0"):
        path = REPO_ROOT / name
        if not name or not path.is_file():
            continue
        try:
            failures += problems(name, path.read_text(encoding="utf-8"))
        except UnicodeDecodeError:
            continue
    if failures:
        print("\n".join(failures))
        print("The name is Wayside Table. If the old one is meant, see ALLOWED.")
        return 1
    print("No stray use of the old name.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
