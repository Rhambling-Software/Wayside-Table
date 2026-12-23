"""A page's stored summary never outlives what it was written from (#1646).

``LoreEntry.summary`` is written by a model from the table's view of the page
and shown to everyone who may see the page. The rewrite after an edit runs
later, in a worker, and may never run at all (no model set up, a failed call).
Until it does, the old summary would keep telling the table what a GM has just
moved into a GM-only block, or the name an item was just hidden under.

So the summary is dropped in the same transaction as the edit, by a
``before_flush`` hook rather than by each caller: there are many ways to change
a page's text (an edit, a restore, a merge, a suggestion, a link rewrite), and
one that forgot would leak. Where there is no summary, readers get the page's
own text.

Only a change that takes something away from the table drops it. A page that
only gained text keeps its summary until the new one is written.
"""

from __future__ import annotations

from collections import Counter

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm.attributes import flag_modified

from app.services import wiki_audience, wiki_links, wiki_text

#: What the name the table reads is worked out from.
_TITLE_FIELDS = ("title", "player_title", "identified_at")


class _Was:
    """The page's name fields as they were before this flush."""

    def __init__(self, **fields) -> None:
        self.__dict__.update(fields)


def _title_changed(entry) -> bool:
    """Whether the name the table reads is another one now. A field whose old
    value isn't known counts as changed."""
    attrs = inspect(entry).attrs
    was: dict = {}
    changed = False
    for name in _TITLE_FIELDS:
        history = attrs[name].history
        if history.has_changes():
            changed = True
            if not history.deleted:
                return True
            was[name] = history.deleted[0]
        else:
            was[name] = history.unchanged[0] if history.unchanged else None
            if not history.unchanged and changed:
                return True
    if not changed:
        return False
    return wiki_audience.table_title(_Was(**was)) != wiki_audience.table_title(entry)


def table_reads(text: str | None) -> Counter[str]:
    """The lines everyone at the table reads of *text*, links as they are
    shown: one rewritten to a page's new name, with the old name still shown,
    is the same line."""
    shown = wiki_links.plain_text(wiki_text.table_view(text))
    return Counter(line.strip() for line in shown.split("\n") if line.strip())


def _text_lost(entry) -> bool:
    """Whether the table can no longer read a line it could before."""
    history = inspect(entry).attrs.body.history
    if not history.has_changes():
        return False
    if not history.deleted:
        return True  # changed without being read first
    return bool(table_reads(history.deleted[0]) - table_reads(history.added[0]))


@event.listens_for(OrmSession, "before_flush")
def _drop_stale_summaries(session: OrmSession, _flush_context, _instances) -> None:
    from app.models.lore_entry import LoreEntry

    for entry in session.dirty:
        if not isinstance(entry, LoreEntry):
            continue
        if inspect(entry).attrs.summary.history.has_changes():
            continue  # this change is the summary being written
        if _title_changed(entry) or _text_lost(entry):
            entry.summary = None
            # Written even if this transaction read no summary: a worker may
            # have stored one since.
            flag_modified(entry, "summary")
