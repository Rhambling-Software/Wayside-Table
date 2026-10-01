"""What is in the bin stays out of a campaign's export, and out of an import
(#990).

A GM who puts a wiki page in the bin has taken it away from the table: a
player gets a 404 for it. The export used to write the page anyway, and the
import cannot set ``deleted_at``, so the page came back **live** in the new
campaign with the audience it last had. The bin became a way to publish.

**The rule.** A soft-deleted row does not travel, and neither does anything in
the file that hangs off it. "Import it into the bin" was the other option; it
is not built, because a file is a copy nobody can take back, and a row the GM
threw away has no business being in it.

**On the way out** (``export_campaign``, ``discussion_archive``,
``prep_shelf_archive``):

* **A wiki page** in the bin is left out of ``data.json``, of ``wiki/*.md``
  and of ``media/lore/``. Its aliases, owners, appearances, name targets and
  relationships (either end) go with it. A reference to it from a row that
  stays is written as no key: a fact's or a timeline row's related page, a
  member's character page, a thread's article, an answer's canon page, a plan
  NPC's page. A **wiki card, pin or prep item of it is left out**, since its
  snapshot is a copy of the page's title, text and stat block. A reveal of
  the page is left out.
* **A deleted thread** is left out, with its posts.
* **A deleted story arc or scene** is left out. A card filed in a deleted
  scene goes unfiled, which is how it read.
* **A removed prep item, line or veil** is left out.
* **A deleted loot, XP or gold entry** is left out.
* **A transcript in the bin** (#680) is left out of its session. This one
  is a *field's* bin, not a row's: the retention sweep stamps
  ``sessions.transcript_trashed_at`` and keeps the words until the bin's
  grace has passed. The session travels — its summary, its notes, and the
  dates its retention clock counts from — with ``transcript`` null and no
  ``## Transcript`` in its Markdown file, exactly as it reads once the
  sweep has destroyed the words. The stamp itself is not written. (The
  structured ``transcript_segments`` rows were never in the file.) A
  recording never travels at all, in its bin or out of it.

**What is ended but not binned keeps travelling, as what it is:** a cancelled
session; a hidden post, as hidden; a reveal taken back, as taken back; a card
taken off a shelf, as taken off (it stands for its pin, #830); a relationship
or alias whose span has closed. Each is something its readers still see as
ended in the old campaign, and the import keeps it ended.

A card's reveal (the session's, shown to the whole table) travels even when
the card was a binned page's: it is the text the GM chose to show, the table
still reads it under the session in the old campaign, and only "Take it back"
removes it there. It comes back with no card.

**On the way in** there is nothing a file can say to be imported *into* the
bin, so a row that says it was deleted is skipped: :func:`marked_deleted`.
The exporter never writes such a row; a hand-made file, or one from a Quest
Board that some day does, must not get a live row out of it. Everything that
names the skipped row by key then finds no row, and degrades as a missing key
always has.

A session that says its transcript was in the bin keeps its other fields and
comes in with no transcript: :func:`transcript_binned`. The exporter never
writes that either, for the same reason.

A file made **before** this fix can hold a binned page with nothing to mark
it. That cannot be told apart from a live page, and it imports live: the cure
is to export again.

``tests/export/test_export_bin.py`` holds the ledger of every soft-deletable
table, and of every column that bins part of a row, and fails when a new one
appears without a line here.
"""

from __future__ import annotations

#: The keys a row in ``data.json`` can say "I was deleted" with.
DELETED_MARKS = ("deleted_at", "deleted")

#: The same, for a row whose Remove is its delete (a prep item, a table rule).
#: Not a shelf card: ``removed_at`` there is "off this shelf", which travels.
REMOVED_MARKS = (*DELETED_MARKS, "removed_at")


#: The key a session in ``data.json`` can say "my transcript was in the bin"
#: with (#680). The column's own name, which is what a file would carry.
TRANSCRIPT_BIN_MARK = "transcript_trashed_at"


def transcript_binned(row) -> bool:
    """Whether *row* (one session from ``data.json``) says its transcript was
    in the bin, and so must not come in as a live one.

    Anything truthy counts, as in :func:`marked_deleted`.
    """
    return isinstance(row, dict) and bool(row.get(TRANSCRIPT_BIN_MARK))


def marked_deleted(row, marks: tuple[str, ...] = DELETED_MARKS) -> bool:
    """Whether *row* (one object from ``data.json``) says it was deleted.

    Anything truthy counts, a time or not: a mark that cannot be read still
    means the row must not come back live.
    """
    return isinstance(row, dict) and any(row.get(mark) for mark in marks)
