"""What a campaign's export and import do with a row in a bin (#990, #1009).

A GM who puts a wiki page in the bin has taken it away from the table: a
player gets a 404 for it. The export used to write the page anyway, and the
import could not set ``deleted_at``, so the page came back **live** in the new
campaign with the audience it last had. The bin became a way to publish.

**The rule.** A soft-deleted row does not travel, and neither does anything in
the file that hangs off it. **A wiki page is the one exception** (#1009, the
owner's decision D262): it travels, and an import puts it straight back in the
bin, for the GMs only until one restores it, with the days it had left.

**A wiki page in the bin, on the way out** (``export_campaign``):

* It is written to ``data.json`` under ``wiki_bin.pages``, never under
  ``lore_entries``, in the shape of any other page plus ``deleted_at`` (when
  it went in the bin) and ``deleted_by_member_key`` (who put it there). So
  the list a reader takes for "the wiki" holds no page a GM threw away, and a
  reader that has never heard of the bin does not find one.
* It is in **nothing a person reads**: no ``wiki/*.md``, no count in
  ``README.md`` (which says how many pages are in the bin, and no more). Its
  picture is under ``media/bin/lore/``, not beside the live pages'.
* **What hangs off it travels as it stands in the campaign**, where binning a
  page changes one row and no other (``lore_service.delete_lore_entry``): its
  aliases, owners, appearances, facts, timeline rows and stat block; its
  quest details and its sheet (#991), which are written on the page's own
  object and so are in ``wiki_bin`` with it and in nothing else; its name
  targets; its relationships, either end; a thread about it and an answer
  made canon in it; a wiki card, a pin and a prep item of it, and a plan's
  NPC that names it; a reveal of it. Each names the page by its key, as it
  would a live one, and every reader of those rows already leaves a binned
  page out, because that is the state they are in on the old server.
* **What a page has that no page's export carries stays behind**, binned or
  live: its history, drafts and suggestions, files (``lore_attachments``),
  map pins, the wiki's feed, and each person's own notes; and of its sheet,
  the sheet's own history and a character still being started
  (``sheet_archive``). A proposal in the bin stays behind too: no proposal
  travels.

**And on the way in** (``import_service``, schema 16 on):

* Every page in ``wiki_bin.pages`` is written with ``deleted_at`` set in the
  same INSERT as the row: :func:`binned_time`. It is never live and then
  stamped, and the whole import is one transaction, so a failure leaves no
  row at all. (A picture already written to the private store when the
  import fails is left there, for a live page as for a binned one: a file
  with no row, which no route can serve.)
* It gets what a live page gets, from the same code, and the two steps that
  ask "which pages are live" answer as they do on the old server: links to
  its name find no page (``wiki_links.load_names``), and its own links are
  recorded for when it comes back. Restore then does what it does anywhere:
  clears the stamp and relinks.
* **The bin's clock does not start again, with one mercy** (#1055, D270). A
  page with any time left keeps its day. A page whose time is already up is
  not destroyed by the import either: it gets seven days from the import,
  stored as ``deleted_at = import + 7 days - the bin's days``, so the purge
  and the bin's list, which both count ``deleted_at`` plus the bin's days,
  agree on the new date. The stamp is never in the future, and a file
  exported from it and imported again does not extend it twice.
* Being in ``wiki_bin`` is the only way in. A row marked deleted anywhere
  else, a wiki page under ``lore_entries`` included, is still skipped, and a
  file older than schema 16 has no such section.

**The other bins, on the way out** (``export_campaign``,
``discussion_archive``, ``prep_shelf_archive``):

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

A card's reveal (the session's, shown to the whole table) travels when the
card was a binned page's, as any reveal does (D265): it is the text the GM
chose to show, the table still reads it under the session in the old
campaign, and only "Take it back" removes it there.

**On the way in**, for every bin but the wiki's, there is nothing a file can
say to be imported *into* it, so a row that says it was deleted is skipped:
:func:`marked_deleted`. The exporter never writes such a row; a hand-made
file must not get a live row out of it. Everything that names the skipped row
by key then finds no row, and degrades as a missing key always has.

A session that says its transcript was in the bin keeps its other fields and
comes in with no transcript: :func:`transcript_binned`. The exporter never
writes that either, for the same reason.

A file made **before** #990 can hold a binned page with nothing to mark it.
That cannot be told apart from a live page, and it imports live: the cure is
to export again.

``tests/export/test_export_bin.py`` holds the ledger of every soft-deletable
table, and of every column that bins part of a row, and fails when a new one
appears without a line here.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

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


#: The section of ``data.json`` that holds the wiki's bin (#1009, schema 16).
WIKI_BIN = "wiki_bin"


def binned_pages(data) -> list[dict]:
    """The wiki pages a file says to put in the bin: ``wiki_bin.pages``.

    Being in this list is what says it. A page here with no ``deleted_at``,
    or one nobody can read, is still a page for the bin: see
    :func:`binned_time`. Anything that is not a page's object is left out.
    """
    section = data.get(WIKI_BIN) if isinstance(data, dict) else None
    pages = section.get("pages") if isinstance(section, dict) else None
    return [p for p in pages if isinstance(p, dict)] if isinstance(pages, list) else []


#: No page went into a bin before this: an older ``deleted_at`` in a file is
#: a mistake or a trick, and is read as "now".
EARLIEST_BINNED = datetime(2000, 1, 1, tzinfo=timezone.utc)


#: Days an imported page whose bin time was already up gets, from the import
#: (#1055, the owner's D270). The bin's own floor, so ``deleted_at`` below
#: stays at or before the import and never in the future.
OVERDUE_GRACE_DAYS = 7


def binned_time(
    row: dict, now: datetime, grace_days: int | None = None
) -> datetime:
    """When a page from :func:`binned_pages` went into the bin: the file's
    ``deleted_at``, so the bin's days carry on from where they were.

    Never None, because None is "live". A time that cannot be read becomes
    *now*, and so does one in the future: a file must not be able to buy a
    page longer in the bin than the bin gives, and a page that reads as
    binned next year is no less binned today. So does a time before
    :data:`EARLIEST_BINNED`, or one that is not a moment in UTC at all
    (``0001-01-01T00:00:00+14:00``): no bin is that old, and the database
    and the purge's arithmetic are owed a time they can hold.
    """
    value = row.get("deleted_at")
    if not isinstance(value, str):
        return now
    try:
        at = datetime.fromisoformat(value.rstrip("Z"))
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        at = at.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return now
    if at < EARLIEST_BINNED:
        return now
    at = min(at, now)
    if grace_days is not None and at + timedelta(days=grace_days) <= now:
        at = min(now, now + timedelta(days=OVERDUE_GRACE_DAYS - grace_days))
    return at


def marked_deleted(row, marks: tuple[str, ...] = DELETED_MARKS) -> bool:
    """Whether *row* (one object from ``data.json``) says it was deleted.

    Anything truthy counts, a time or not: a mark that cannot be read still
    means the row must not come back live.
    """
    return isinstance(row, dict) and any(row.get(mark) for mark in marks)
