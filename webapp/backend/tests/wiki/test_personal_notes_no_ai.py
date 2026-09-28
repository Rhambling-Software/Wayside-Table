"""A player's personal notes on a wiki page are never AI context (lane 8 PR
2b, IS-105, D197 — the same rule as #654's for Discussions).

The way to keep that true is to keep ``lore_personal_notes`` out of every
module that builds a prompt, so this lists the modules that may touch the
table at all and fails when any other module starts to.
"""

from __future__ import annotations

import re
from pathlib import Path

from tests.test_discussions_no_ai import AI_MODULES

APP = Path(__file__).resolve().parents[2] / "app"

#: Every module under ``app/`` that may touch personal notes.
ALLOWED = {
    "models/__init__.py",
    "models/lore_personal_note.py",
    "routers/campaigns.py",
    "services/wiki_notes.py",
    "services/account_deletion_service.py",
    # A merge (IS-060) repoints a writer's note from the trashed page onto the
    # surviving one; it never reads what it says.
    "services/wiki_merge.py",
}

MENTION = re.compile(
    r"app\.models\.lore_personal_note\b|\bLorePersonalNote\b|\blore_personal_notes\b"
)


def test_only_the_listed_modules_read_personal_notes():
    readers = {
        str(path.relative_to(APP)).replace("\\", "/")
        for path in APP.rglob("*.py")
        if MENTION.search(path.read_text(encoding="utf-8"))
    }
    assert readers <= ALLOWED, sorted(readers - ALLOWED)


def test_no_ai_module_is_allowed():
    assert not (ALLOWED & AI_MODULES)
