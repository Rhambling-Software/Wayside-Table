"""A message that sends somebody to an Admin page names one that exists (#1574).

The page "Bot Settings" was split up and renamed, and thirty messages went on
sending people to it.
"""

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SECTIONS = REPO / "webapp/frontend/src/shell/adminSections.js"


def test_every_admin_page_a_message_names_exists():
    labels = re.findall(r'^ {4}label: "([^"]+)"', SECTIONS.read_text("utf-8"), re.M)
    assert "AI models" in labels
    # A name is often shortened or broken over a line, so its first word counts.
    known = {label.split()[0] for label in labels}

    wrong = []
    for root in ("webapp/backend/app", "bot/questboard_bot"):
        for path in (REPO / root).rglob("*.py"):
            text = path.read_text("utf-8")
            for m in re.finditer(r"Admin (?:→|->) (\w+)( \w+)?", text):
                if m[1] not in known:
                    line = text.count("\n", 0, m.start()) + 1
                    wrong.append(f"{path.relative_to(REPO)}:{line}: {m[0]}")
    assert wrong == []
