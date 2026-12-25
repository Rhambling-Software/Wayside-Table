"""Discussions are never AI context (#654).

"Unmarked answers are just conversation, and the AI never uses them as
context": an answer reaches the AI only once a GM has made it canon, and then
as an article. The way to keep that true is to keep the discussion tables out
of every module that builds a prompt — so this lists the modules that may read
them at all, and fails when any other module starts to.

Adding a module here is a decision, not a fix for a red test: it should be one
that shows threads to people (a router, the notification sentences, Needs you,
account deletion, export), never one that talks to a model.
"""

from __future__ import annotations

import re
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"

#: Every module under ``app/`` that may touch the discussion tables.
ALLOWED = {
    "models/__init__.py",
    "models/discussion.py",
    "routers/discussions.py",
    "schemas/discussion.py",
    "services/discussion_service.py",
    # Lane 7 PR 2: the bell and Needs you, export and import, account deletion.
    "services/discussion_telling.py",
    "services/discussion_archive.py",
    "services/account_deletion_service.py",
    # Lane 8 PR 2b: a merge repoints threads onto the surviving page; it never
    # reads what they say.
    "services/wiki_merge.py",
    # #1105: names the two models, as text, in the table of what an import
    # builds and how many. It imports neither and reads no row.
    "services/import_bounds.py",
}

#: Modules that build prompts or feed a model. None may ever be in ALLOWED.
AI_MODULES = {
    "services/llm_service.py",
    "services/ask_service.py",
    "services/audio_service.py",
    "services/highlight_finder.py",
    "services/llm_transport.py",
    "services/lore_writer.py",
    "services/summary_writer.py",
    "services/transcript_assembly.py",
    "services/transcript_filter.py",
    "services/lore_service.py",
    "services/generation_service.py",
    "services/transcript_qa_service.py",
    "services/summary_recompose_service.py",
    "services/vocabulary_service.py",
    "services/campaign_ai_service.py",
    "services/quest_service.py",
}

MENTION = re.compile(
    r"app\.models\.discussion\b|\bDiscussion(Thread|Post|AudiencePerson|Follow|Read)\b"
    r"|\bdiscussion_(threads|posts|audience_people|follows|reads)\b"
)


def test_only_the_listed_modules_read_discussions():
    readers = {
        str(path.relative_to(APP)).replace("\\", "/")
        for path in APP.rglob("*.py")
        if MENTION.search(path.read_text(encoding="utf-8"))
    }
    assert readers <= ALLOWED, sorted(readers - ALLOWED)


def test_no_ai_module_is_allowed():
    assert not (ALLOWED & AI_MODULES)
    for module in AI_MODULES:
        assert (APP / module).exists(), module
