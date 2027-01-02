"""Campaign import service.

Parses a Wayside Table export zip and atomically restores it
as a brand-new campaign owned by the requesting user.

Design invariants:
- All DB writes happen inside a single transaction; on any error the whole import
  rolls back so no partial data is left behind.
- Members are created as UnlinkedMember stubs; the GM assigns them to real user
  accounts from the campaign settings page after import.
- Session notes become D97's table and GMs-only notes, the importer's (they
  are the GM, and a GM has no "just me" note). A member's own note is put in
  the GMs' note under a "— Name" line, since a stub has no account to own it
  and nothing is hidden from the GMs (D106). See ``_plan_notes``.
- Attendance records reference stubs via the export member key; user_id is set
  to the importing user as a placeholder (kept consistent with session notes).
- Discord IDs, invite codes, and analytics tokens are deliberately NOT imported.
- Bot-proposed lore entries and relationships are not exported, so not imported.
- The table's lines and veils (v12) come in as the importer's. The anonymous
  safety queue is never exported, so there is nothing of it to import (#121).
- Discussions (v13) come back with every audience but the table's and the
  party's narrowed to the GMs, and writers as names (``discussion_archive``).
- Wiki pages (v14, lane 8) carry their notes as blocks in the body and their
  audience; a ``chosen`` page comes back as the GMs'. Older archives' notes are
  moved into the text as blocks, their private notes as the GMs' (the owners
  are placeholders), and their bodies' ``:::`` lines escaped.
- Story arcs, prep sheets and the shelf (v15, #830) come back as the GMs',
  which is all they can be. A reveal comes back never wider than it was shown,
  and one taken back comes back taken back; nothing of Discord's and no
  Workbench run travels (``prep_shelf_archive``).
- Nothing comes back out of the bin (#990). The export leaves a soft-deleted
  row out; a row in a file that says it was deleted (``deleted_at``,
  ``deleted``; ``removed_at`` on a prep item or a table rule) is skipped, and
  what names it finds no row. A file from before the fix can hold a binned
  page with no mark on it, and that one does import live: export again
  (``archive_bin``).
- A wiki page in the bin comes back **in the bin** (v16, #1009, D262), from
  ``wiki_bin.pages`` and from nowhere else. Its row is written with
  ``deleted_at`` already on it, the time it went into the old campaign's bin
  (never later than now, and now if the file's time cannot be read), so it is
  not live for an instant and the bin's clock does not start again. What
  hangs off it and points at it comes back as it stood beside a binned page
  there, so Restore finds what it would have found. See ``archive_bin``.
- A page's quest details and its sheet (v17, #991) come back with the page,
  from the page's own object: a quest's objectives and a sheet's fields never
  for a wider audience than they had (one for named people comes back as the
  GMs', D263), a sheet only under the definition it was made under, and its
  history as one ``import`` version. A sheet whose definition this server
  does not have is left out and said so (``report["sheets_left_out"]``); the
  import installs no definition. A part of either that is not what it should
  be refuses the import. See ``quest_archive`` and ``sheet_archive``.
- A page's attachments and the map (v18, #991 part 2) come back with their
  files. An attachment is checked as its upload was and stored privately
  under a new name; who may read it is its page's to say, and the page comes
  back narrowed. The map (``atlas``) comes back with every audience but the
  table's and the party's narrowed to the GMs, and a marker narrowed to the
  GMs is no longer "revealed". A map's picture is copied in and checked by
  the worker once the import has committed, which then cuts its tiles
  (``report["maps_to_check"]``). A file that would take the import past what
  the archive may unpack to, or that the export left out to stay within its
  own server's limit, is left out and said so (``report["files_left_out"]``);
  a file that is not what it says it is refuses the import. See
  ``files_archive`` and ``atlas_archive``.
- A rule finds its rules pack again (v19, #1070). A shelf card, a pin and a
  prep item of a rule, and a page made from a pack's record, name the pack by
  its key and the record by its kind and slug. Where this server has that
  pack in use and the record in it, the link is made again; otherwise the row
  comes in with its own copy and no link, as every rule did before 19. No id
  from the file is used, a reference that is not one is ignored, and the
  answer counts both (``report["rule_links"]``). See ``rules_archive``.
- A sheet's rows find their record the same way (v20, #1095), and a sheet
  holds no id the file gave: each place that named a record has this
  server's ids or none. An older file's sheets carried the old server's ids,
  which are dropped. See ``sheet_archive``.
- What a file holds is counted before anything is built (#1105, D289). Every
  list the code below loops over to make rows is counted first, through the
  accessor the loop itself uses, and a file with more of any kind than
  ``import_bounds.BOUNDS`` takes is refused in words that name the kind: no
  row is constructed and no statement sent. **A new list that makes rows
  needs a count there**, and a new model a line in ``ROWS_BUILT``; every
  import a test runs fails if it builds more of a model than it counted.
  The large kinds (pages, links, markers, cards and the like) are written as
  the import goes, a few thousand at a time. The smaller ones (notes,
  milestones, sheets, party members, attachments, link targets) are still
  added whole and written once, so what is waiting to be written is held by
  those kinds' bounds, not by a fixed few thousand.
- An import that fails leaves no file behind: the caller removes the new
  campaign's media (``report["campaign_id"]``,
  ``files_service.discard_campaign_media``).
- The caller is the worker's task (#1054, D281, ``app.tasks.import_jobs``),
  not a request: ``data.json`` is parsed where there is memory for it.
"""

import functools
import logging
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy import null, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.addons import policy
from app.models.audience import (
    AUDIENCE_GM,
    AUDIENCE_KINDS,
    AUDIENCE_PARTY,
    AUDIENCE_TABLE,
)
from app.models.campaign import (
    LINE_OF_THE_NIGHT_MODES,
    Campaign,
    CampaignMember,
    MemberRole,
)
from app.models.campaign_storyline import CampaignStoryline
from app.names.pronouns import parse_mix, stored_mix
from app.models.lore_entry import (
    ALIAS_KIND,
    FORMER_KIND,
    LoreAttachment,
    LoreEntry,
    LoreEntryAlias,
    LoreEntryOwnerRole,
    LoreRelationship,
    LoreSessionAppearance,
    LoreType,
)
from app.models.loot import GoldLedgerEntry, LootEntry, XpAward, XpAwardScope
from app.models.milestone import Milestone
from app.models.npc import NPC, NPCAppearance
from app.models.safety import SAFETY_ENTRY_KINDS, SafetyEntry
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import SessionAttendance
from app.models.session_note import (
    NOTE_GM,
    NOTE_TABLE,
    SessionNote,
    SessionNoteVersion,
)
from app.models.unlinked_lore_entry_owner import UnlinkedLoreEntryOwner
from app.models.unlinked_member import UnlinkedMember
from app.models.user import User
from app.schemas.safety import SAFETY_ENTRY_TEXT_MAX
from app.config import settings
from app.services import (
    archive_bin,
    archive_json,
    archive_zip,
    files_archive,
    files_service,
    image_service,
    import_bounds,
    prep_lists_service,
    versions_archive,
    wiki_facts,
    wiki_text,
)
from app.services.settings_service import get_trash_retention_days
from app.services.campaign_character_service import normalise_heard_as
from app.services.image_service import (
    ImageError,
    ImageTooLarge,
    restore_exported_image,
)
from app.services.session_note_service import combine
from app.services.session_numbering import allocate_session_numbers

logger = logging.getLogger(__name__)


def _nudge_setting(campaign_data: dict) -> dict:
    """The campaign's nudge lead time from a file, as constructor keywords (#1158).

    A key that is there is the GM's choice, and ``null`` is "off", not the
    default: it is passed as a SQL NULL, because the ORM would otherwise treat
    a plain ``None`` as unset and apply the column's default. No key (an older
    file) or a value that is not a lead time (a whole number of minutes from 1
    to 43200) gives nothing, and the campaign has the default.
    """
    if "rsvp_nudge_minutes" not in campaign_data:
        return {}
    raw = campaign_data["rsvp_nudge_minutes"]
    if raw is None:
        return {"rsvp_nudge_minutes": null()}
    if isinstance(raw, int) and not isinstance(raw, bool) and 1 <= raw <= 43200:
        return {"rsvp_nudge_minutes": raw}
    return {}


SUPPORTED_SCHEMA_VERSIONS = {
    "2",
    "3",
    "4",
    "5",
    "6",
    "7",
    "8",
    "9",
    "10",
    "11",
    "12",
    "13",
    "14",
    "15",
    "16",
    "17",
    "18",
    "19",
    "20",
    "21",
}

#: The first version whose ``wiki_bin`` an import reads (#1009). An older
#: file never had one, and imports as it always did.
WIKI_BIN_SINCE = 16

#: The first version whose pages carry their ``quest`` and ``sheet`` (#991),
#: and whose campaign says its linked system and how it levels. An older file
#: has none of them, and a key of that name in one is not read.
QUESTS_AND_SHEETS_SINCE = 17

#: The first version whose pages carry their ``attachments`` and whose file
#: has an ``atlas`` (#991 part 2), and the first in which a file may be left
#: out and say so. In an older file none of them is read.
FILES_SINCE = 18

#: The first version whose rules name their rules pack (#1070): ``rule_ref``
#: on a shelf card, a pin and a prep item, ``based_on_rule`` on a page. In an
#: older file neither is read, and every rule stands alone as it always did.
RULE_LINKS_SINCE = 19

#: The first version whose sheets name their records the same way (#1095),
#: and hold no id of a pack or a record. An older file's sheets hold the old
#: server's ids, which are dropped, and a ``rule_ref`` in one is not read.
SHEET_LINKS_SINCE = 20

#: The first version whose file carries the campaign's in-world calendar and
#: the dates against it (#126): ``world_calendar``, a session's ``world_*``
#: fields and a timeline event's ``world_date`` and ``named_age``. An older
#: file has none of them, and a key of that name in one is not read.
WORLD_CALENDAR_SINCE = 21

#: The label the upgrade gave the old ``sessions.session_notes`` text when it
#: shared a note with others (migration ``e9a0b1c2d3f4``).
SESSION_NOTES_LABEL = "Session notes"


#: Raised when the import bundle is invalid or cannot be restored. One class
#: with ``archive_json.Refused``, which the modules that read a part of the
#: file raise (``quest_archive``, ``sheet_archive``) and which cannot import
#: this one: so their refusal is the import's ordinary one, a 422 at the route.
ImportError = archive_json.Refused

#: Said by the request that takes the upload as well as here (#1054): it
#: needs no reading to know, so the person is told at once.
NO_DATA_JSON = (
    "This archive does not contain a data.json file. "
    "Only Wayside Table exports from schema version 2 or later can be imported. "
    "Re-export the campaign using the current version of Wayside Table."
)


def _parse_dt(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        dt = datetime.fromisoformat(value.rstrip("Z"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, AttributeError):
        return None


def _caption_in(value) -> str | None:
    """A page's picture caption (#1279): text of at most 200 characters."""
    if not isinstance(value, str):
        return None
    return value.strip()[: wiki_facts.MAX_CAPTION] or None


def _dismissed_in(value) -> list[str]:
    """A page's removed suggested facts (#1279): the labels that are text,
    cut to the limits the form holds."""
    if not isinstance(value, list):
        return []
    labels = [v[: wiki_facts.MAX_LABEL] for v in value if isinstance(v, str)]
    return wiki_facts.clean_dismissed(labels)[: wiki_facts.MAX_DISMISSED]


def _require(obj: dict, key: str, context: str):
    if key not in obj:
        raise ImportError(f"Missing required field '{key}' in {context}")
    return obj[key]


def _live(
    data: dict, key: str, marks: tuple[str, ...] = archive_bin.DELETED_MARKS
) -> list:
    """One of the file's lists, without the rows that say they were deleted
    (#990). A missing list is empty; anything else that isn't a list is left
    for the code that reads it to refuse, as it always was."""
    rows = data.get(key, [])
    if not isinstance(rows, list):
        return rows
    return [row for row in rows if not archive_bin.marked_deleted(row, marks)]


# ── The lists inside a row ───────────────────────────────────────────────────
# Each is read here and nowhere else: by the count that is taken before
# anything is built (``import_bounds``, #1105) and by the loop that builds.
# One accessor for both is what makes the count the number of turns the loop
# takes; a second way of reading the same key is how a bound is walked round.


def _notes_of(s: dict):
    """A session's notes, as the file has them."""
    return s.get("notes", [])


def _attendance_of(s: dict):
    """A session's attendance records, as the file has them."""
    return s.get("attendance", [])


def _transcript_of(s: dict):
    """A session's transcript, or None for one the file says was in the bin
    (#680): there is no importing into the bin, and the exporter never
    writes one. See ``archive_bin``."""
    return None if archive_bin.transcript_binned(s) else s.get("transcript")


def _summary_versions_of(s: dict) -> list[dict]:
    """A session's summary versions (Q286, #1491), oldest first. A file written
    before them has none."""
    return versions_archive.read(s.get("summary_versions"), s.get("summary"))


def _transcript_versions_of(s: dict) -> list[dict]:
    """The transcript versions an import keeps: the last five (Q285), and none
    for a transcript the file says was in the bin (#680)."""
    from app.models.session_transcript_version import KEEP_VERSIONS

    transcript = _transcript_of(s)
    if transcript is None:
        return []
    carried = versions_archive.read(s.get("transcript_versions"), transcript)
    return carried[-KEEP_VERSIONS:]


def _version_dates(versions: list[dict]) -> list[datetime | None]:
    """Each version's own date, or None for all of them when any is missing,
    unreadable or in the future: then the server's clock dates them in the
    file's order, so the newest stays the newest."""
    now = datetime.now(timezone.utc)
    dates = [_parse_dt(v.get("created_at")) for v in versions]
    if any(d is None or d > now for d in dates):
        return [None] * len(versions)
    return dates


def _appearances_of(row: dict):
    """The sessions a page or an NPC appeared in, as the file has them."""
    return row.get("session_appearances", [])


def _alias_audience(wire: object) -> dict | None:
    """A former name's audience as an export carried it, or ``None`` (the GMs'
    only) for none or anything that isn't an audience.

    Nobody it names is here, so one for named people or another party is the
    GMs' (D263). A file from before #1657 names a party by its old id, which
    could be any party's."""
    if not isinstance(wire, dict) or wire.get("kind") not in AUDIENCE_KINDS:
        return None
    kind = wire["kind"]
    if wire.get("party_id") or kind not in (AUDIENCE_TABLE, AUDIENCE_PARTY):
        kind = AUDIENCE_GM
    return {"kind": kind}


def _aliases_of(e: dict):
    return e.get("aliases", [])


def _owners_of(e: dict):
    return e.get("owners", [])


def _page_body(e: dict, blocks_in_body: bool) -> str:
    """A page's text as it is stored: what its links and footnotes are read
    from.

    Lane 8 (v14): an export from before carries the notes beside the body,
    and its body's ":::" lines were plain text, so they are escaped; one from
    v14 on carries its notes as blocks already. Private notes from an old
    file go in as the GMs' own: the owners they were for are placeholders
    until they join, and a name could match somebody else first.
    """
    body_text = str(e.get("body") or "")
    if not blocks_in_body:
        body_text = wiki_text.escape_markers(body_text)
    return wiki_text.compose_legacy(
        e.get("gm_notes"), body_text, e.get("player_private_notes"), ":::gm"
    )


def _templates_of(wiki: dict):
    return wiki.get("templates") or []


def _name_targets_of(wiki: dict):
    return wiki.get("name_targets") or []


def _in(row, accessor) -> int:
    """How many turns the builder's loop over ``accessor(row)`` takes; none
    for a row that is not an object, which the builder never gets as far as
    looping over."""
    return import_bounds.size(accessor(row)) if isinstance(row, dict) else 0


def _plan_session_numbers(
    sessions_data: list[dict],
) -> tuple[dict[int, int], list[int]]:
    """Which imported sessions keep their number, and the order the rest get one.

    A bundle written since #760 carries each session's ``number``, and a
    restored campaign should read "Session 14" wherever the old one did — the
    number is what recaps, the wiki and Discord cite. So a usable number is
    kept: a positive integer that no earlier session in the bundle has
    already claimed. The first claimant wins a clash, in bundle order.

    Everything else — a bundle from before #760, or a number that is missing,
    malformed or taken — is numbered after the kept ones, in the same order
    the migration's backfill used (``f3a4b5c6d7e8``): when the session was
    made, then when it was, then where it sits in the bundle. So an old bundle
    imports with the numbers its own instance would have given it.

    Returns ``{bundle index: kept number}`` and the bundle indices still to
    number, in the order they should be numbered.
    """
    kept: dict[int, int] = {}
    taken: set[int] = set()
    rest: list[int] = []
    for index, s in enumerate(sessions_data):
        number = s.get("number")
        # ``bool`` is an ``int`` to Python and never a session number.
        usable = (
            isinstance(number, int)
            and not isinstance(number, bool)
            and number >= 1
            and number not in taken
        )
        if usable:
            kept[index] = number
            taken.add(number)
        else:
            rest.append(index)

    def when(index: int) -> tuple:
        s = sessions_data[index]
        made = _parse_dt(s.get("created_at"))
        held = _parse_dt(s.get("confirmed_time"))
        return (made is None, made or _EPOCH, held is None, held or _EPOCH, index)

    return kept, sorted(rest, key=when)


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _plan_notes(s: dict, stub_by_key: dict) -> dict[str, str]:
    """One exported session's notes as ``{audience: text}`` (D97, D106).

    Both shapes, as the upgrade maps them:

    * v11: ``table`` and ``gm`` are the session's two shared notes; a member's
      ``mine`` joins the GMs' note under their name.
    * v2–10: ``session_notes`` and every ``public`` note make the table note;
      every ``private`` note joins the GMs' note under its author's name. The
      upgrade kept a player's private note as theirs, but an import has no
      account to give it to — and the GMs could read it after the upgrade
      anyway (D106).

    More than one text in a note are separated by ``— Name`` lines, so nothing
    is lost and it is clear who wrote what.
    """
    table: list[tuple[str | None, str, bool]] = []
    gm: list[tuple[str | None, str, bool]] = []
    if isinstance(s.get("session_notes"), str):
        table.append((SESSION_NOTES_LABEL, s["session_notes"], False))
    for n in _notes_of(s):
        if archive_bin.marked_deleted(n):
            continue
        audience = str(n.get("visibility") or "private")
        author = stub_by_key.get(str(n.get("author_member_key", "")))
        name = author.display_name if author else None
        content = str(n.get("content") or "")
        if audience == NOTE_TABLE:
            table.insert(0, (None, content, False))
        elif audience == "public":
            table.append((name, content, False))
        elif audience == NOTE_GM:
            gm.insert(0, (None, content, False))
        else:  # mine, private, or anything unknown: somebody's own note
            gm.append((name, content, True))
    planned = {NOTE_TABLE: combine(table), NOTE_GM: combine(gm)}
    return {audience: text for audience, text in planned.items() if text}


def _first_present(obj: dict, *keys: str):
    for key in keys:
        value = obj.get(key)
        if value is not None:
            return value
    return None


def _clean_heard_as(raw, character_name) -> list[str]:
    """The export's aliases, put through the same rules the API applies (#580).

    ``data.json`` is hand-editable text from another instance, so the list is
    normalised rather than trusted — an alias with a stray space silently never
    matches anything once the transcription pipeline builds its alias map, which
    is a feature that does nothing rather than an error.

    A list the rules reject refuses the import with a message naming the
    character, exactly as an invalid member role does. Dropping the aliases and
    carrying on would restore a campaign whose transcripts quietly spell a name
    wrong — the failure this whole change exists to prevent — and doing it
    silently would be worse than not carrying them at all.
    """
    try:
        return normalise_heard_as(raw)
    except ValueError as exc:
        name = character_name or "an unnamed character"
        raise ImportError(f"Invalid heard-as aliases for {name}: {exc}") from exc


def _stub_character_fields(m: dict) -> dict:
    """The one character an UnlinkedMember stub carries (#330).

    Schema v9+ exports a full ``characters`` list per member; a stub can only
    hold one, so this picks the active character (or the first, if somehow
    none is flagged active) and returns it in the shape the flat
    ``character_*`` keys used pre-v9. Versions 2-8 have no ``characters`` key
    at all, so this falls back to those flat keys exactly as before — the
    claim path in ``campaign_service`` is what turns this single character
    back into a real ``CampaignCharacter`` row once a GM assigns the stub.
    """
    characters = m.get("characters")
    if not characters:
        return {
            "name": m.get("character_name"),
            "pronouns": m.get("character_pronouns"),
            "sheet_url": m.get("character_sheet_url"),
            "sheet_notes": m.get("character_sheet_notes"),
            "lore_entry_key": m.get("character_lore_entry_key"),
            # No export before v10 could carry aliases, so an empty list here
            # is the true value and not a missing one (#580).
            "heard_as": [],
        }
    chosen = next((c for c in characters if c.get("is_active")), characters[0])
    return {
        "name": chosen.get("name"),
        "pronouns": chosen.get("pronouns"),
        "sheet_url": chosen.get("sheet_url"),
        "sheet_notes": chosen.get("sheet_notes"),
        "heard_as": _clean_heard_as(chosen.get("heard_as"), chosen.get("name")),
        "lore_entry_key": chosen.get("lore_entry_key"),
    }


#: Whether an import that built more rows than it counted is failed for it.
#: Off: the rows are built by then, the campaign is a whole one, and failing
#: it would give the person nothing but a wasted import; it is logged as an
#: error instead. The tests turn it on, so every import any test runs holds
#: the builder to the count.
HOLD_TO_THE_COUNT = False


class BuiltMoreThanCounted(RuntimeError):
    """An import built rows its count did not allow: a list the builder
    iterates that ``import_bounds`` does not count (#1105)."""


def _world_calendar_of(data: dict, schema_version: str) -> dict | None:
    """The calendar a v21 file carries, validated, or None (#126).

    A calendar that is not a calendar refuses the import, like any other part
    of the file that cannot be read.
    """
    if int(schema_version) < WORLD_CALENDAR_SINCE:
        return None
    raw = data.get("world_calendar")
    if raw is None:
        return None
    from app.models.world_calendar import SOURCE_FILE
    from app.services import world_calendar as engine
    from app.services import world_calendar_service

    if not isinstance(raw, dict):
        raise ImportError("The calendar in this file is not a calendar.")
    try:
        definition = world_calendar_service.validate_definition(raw.get("definition"))
    except ValueError as exc:
        first = str(exc).splitlines()[0] if str(exc) else "it could not be read"
        raise ImportError(f"The calendar in this file is not valid: {first}") from exc
    source = raw.get("source")
    if source not in (*world_calendar_service.SOURCES, *engine.PRESET_KEYS):
        source = SOURCE_FILE
    return {"definition": definition, "source": source}


def _event_world_of(defn: dict | None, event: dict, carries: bool) -> dict:
    """A timeline event's ``world_date`` and ``named_age`` as stored (#126).

    The date is checked against the file's calendar and given its sort number
    (the file carries none). A date that does not fit refuses the import; a
    named age that is not one, or a date in a file with no calendar, is left
    out.
    """
    out: dict = {}
    if not carries:
        return out
    wd = event.get("world_date")
    if isinstance(wd, dict) and defn is not None:
        from app.services import world_calendar_service

        try:
            out["world_date"] = world_calendar_service.event_date(defn, wd)
        except (ValueError, TypeError, KeyError) as exc:
            raise ImportError(
                f"The in-world date of the event '{event.get('title')}' does "
                f"not fit the calendar in this file: {exc}"
            ) from exc
    age = event.get("named_age")
    if isinstance(age, dict):
        from app.services import world_calendar_service

        try:
            sort = float(age["sort"])
            if sort == sort and abs(sort) <= 1e12:
                out["named_age"] = {
                    "label": world_calendar_service.age_label(age.get("label")),
                    "sort": sort,
                }
        except (ValueError, TypeError, KeyError):
            pass
    return out


def _loot_notes(loot: dict) -> str | None:
    """An item's notes, with whose it was when a character held it: an import
    makes no characters, and the party pool says nothing about who had it."""
    notes = loot.get("notes")
    holder = loot.get("holder_character")
    name = holder.get("name") if isinstance(holder, dict) else None
    if loot.get("holder_kind") != "character" or not isinstance(name, str):
        return notes
    if not name.strip():
        return notes
    line = f"Held by {name.strip()[:200]} before the import."
    return f"{notes}\n\n{line}" if isinstance(notes, str) and notes else line


def _held_to_its_count(build):
    """Run an import with the rows it writes counted by model, and hold them
    to what it counted in the file before it built anything
    (``import_bounds``, #1105). The count is the bound; this is the check
    that the builder builds no more than was counted."""

    @functools.wraps(build)
    async def held(
        archive: archive_zip.Archive,
        importing_user: User,
        db: AsyncSession,
        report: dict | None = None,
        campaign_id: uuid.UUID | None = None,
    ) -> Campaign:
        counts = import_bounds.Counts()
        with import_bounds.watching(db) as built:
            campaign = await build(
                archive, importing_user, db, report, campaign_id, counts=counts
            )
            await db.flush()
        wrong = import_bounds.over_allowance(built, counts)
        if wrong:
            logger.error(
                "An import built more rows than it counted (#1105): %s",
                "; ".join(wrong),
            )
            if HOLD_TO_THE_COUNT:
                raise BuiltMoreThanCounted("; ".join(wrong))
        return campaign

    return held


@_held_to_its_count
async def import_campaign(
    archive: archive_zip.Archive,
    importing_user: User,
    db: AsyncSession,
    report: dict | None = None,
    campaign_id: uuid.UUID | None = None,
    *,
    counts: import_bounds.Counts | None = None,
) -> Campaign:
    """Read *archive*, validate, and write a new campaign to *db*.

    The caller is responsible for committing the transaction.  On validation
    failure an ImportError is raised before any writes occur.

    **Counted before anything is built** (#1105, D289). Every list the code
    below loops over to build rows is counted into *counts* first, through
    the accessor the loop itself uses, and a file with more of any kind than
    ``import_bounds.BOUNDS`` takes is refused there: before the campaign's
    own row is constructed, and before a statement is sent. *counts* is the
    caller's to read afterwards (:func:`_held_to_its_count`).

    *archive* is the export zip on disk, opened by the caller
    (``archive_zip.Archive``, #991 part 2). ``data.json`` and each page's
    picture are read through it, within their caps and its total, and off the
    event loop; a refusal of its own is an ImportError like any other.

    Returns the newly created Campaign instance. *report*, when given, is
    filled with what the import has to say beyond that: ``sheets_left_out``,
    the sheets whose definition this server does not have (#991);
    ``files_left_out``, the files that did not come (``files_archive``);
    ``rule_links``, how many rules found their rules pack here
    (``rules_archive``, #1070);
    ``maps_to_check``, the ids of the maps whose picture the worker is to
    check once the caller has committed; and ``campaign_id``, set as soon as
    the new campaign has an id, so a caller whose import fails knows whose
    media to remove.

    *campaign_id*, when given, is the id the new campaign is to have. The
    worker's task chooses it and writes it down before calling (#1054), so
    that if its process dies here the files stored under that id can still
    be found. It is the caller's own fresh id, never one from the file.
    """
    if report is None:
        report = {}
    if counts is None:
        counts = import_bounds.Counts()
    files_left_out: list[dict] = report.setdefault("files_left_out", [])
    maps_to_check: list[uuid.UUID] = report.setdefault("maps_to_check", [])
    # ── Read data.json ───────────────────────────────────────────────────────
    if not archive.has("data.json"):
        raise ImportError(NO_DATA_JSON)

    data = await archive_zip.off_loop(
        archive.read_json, "data.json", archive_zip.DATA_JSON_MAX_BYTES
    )
    if not isinstance(data, dict):
        # A list or a bare value parses, and then nothing below can read it.
        raise ImportError(
            "data.json is not a Wayside Table export: it must hold one object."
        )

    schema_version = str(data.get("schema_version", ""))
    if schema_version not in SUPPORTED_SCHEMA_VERSIONS:
        newest = max(int(v) for v in SUPPORTED_SCHEMA_VERSIONS)
        # ASCII digits only: "²" is a digit to ``str.isdigit`` and not a
        # number to ``int``.
        if (
            schema_version.isascii()
            and schema_version.isdigit()
            and int(schema_version) > newest
        ):
            # The one refusal a GM moving a campaign is likely to meet, so it
            # says what to do about it.
            raise ImportError(
                f"This archive was made by a newer Wayside Table (export schema "
                f"version {schema_version}); this one reads up to version "
                f"{newest}. Update this Wayside Table, then import it again."
            )
        raise ImportError(
            f"Unsupported export schema version '{schema_version}'. "
            f"Supported versions: 2 to {newest}."
        )
    # v14 (lane 8): a wiki page's notes are blocks in its body.
    blocks_in_body = int(schema_version) >= 14

    campaign_data = _require(data, "campaign", "root")
    archive_json.check(campaign_data, "The campaign's settings")
    # A row that says it was deleted is left out before anything reads it
    # (#990). There is no importing into the bin, so the only other thing to
    # do with it is bring it back live, with whatever audience the file gives
    # it. Whatever names it by key then finds nothing, as a missing key always
    # has. The export never writes such a row: this is for a file made by
    # hand, or by a Wayside Table that one day does. See ``archive_bin``.
    members_data: list[dict] = _live(data, "members")
    sessions_data: list[dict] = _live(data, "sessions")
    milestones_data: list[dict] = _live(data, "milestones")
    lore_data: list[dict] = _live(data, "lore_entries")
    # The wiki's bin (v16, #1009): the one thing a file can say to be put
    # *in* the bin, and this section is the only way to say it. A marked row
    # anywhere else is still skipped, above and below.
    binned_lore_data: list[dict] = (
        archive_bin.binned_pages(data) if int(schema_version) >= WIKI_BIN_SINCE else []
    )
    relationships_data: list[dict] = _live(data, "lore_relationships")
    npcs_data: list[dict] = _live(data, "npcs")
    storyline_data: dict | None = data.get("storyline")

    loot_data = _live(data, "loot_entries")
    xp_data = _live(data, "xp_awards")
    gold_data = _live(data, "gold_entries")
    # A removed line is an undo, not a rule, so one marked removed stays out.
    rules_data = _live(data, "table_rules", archive_bin.REMOVED_MARKS)
    tables_data = _live(data, "random_tables")
    wiki_data = data.get("wiki")

    name = _require(campaign_data, "name", "campaign")
    if not isinstance(name, str) or not name.strip():
        raise ImportError("Campaign name must be a non-empty string.")

    # ── How much the file holds (#1105, D289) ────────────────────────────────
    # The lists that are the file's own, and what hangs off each session,
    # before anything walks them: a file of eighty thousand sessions is
    # refused here, not planned first. What hangs off the pages, and the
    # sections that are read into plans, are counted below as they are read,
    # and the whole count is looked at once more before the first row.
    size = import_bounds.size
    counts.add("members", size(members_data))
    counts.add("sessions", size(sessions_data))
    counts.add("milestones", size(milestones_data))
    counts.add("pages", size(lore_data) + size(binned_lore_data))
    counts.add("relationships", size(relationships_data))
    counts.add("npcs", size(npcs_data))
    counts.add("loot", size(loot_data))
    counts.add("xp_awards", size(xp_data))
    counts.add("gold", size(gold_data))
    counts.add("table_rules", size(rules_data))
    counts.add("random_tables", size(tables_data))
    import_bounds.refuse_over(counts)
    for s in sessions_data if isinstance(sessions_data, list) else []:
        if not isinstance(s, dict):
            continue
        counts.add("session_notes", _in(s, _notes_of))
        counts.add("attendance", _in(s, _attendance_of))
        counts.add("transcript_lines", import_bounds.lines(_transcript_of(s)))
        counts.add("summary_versions", len(_summary_versions_of(s)))
        counts.add(
            "transcript_version_lines",
            sum(import_bounds.lines(v["text"]) for v in _transcript_versions_of(s)),
        )
    for n in npcs_data if isinstance(npcs_data, list) else []:
        counts.add("npc_appearances", _in(n, _appearances_of))
    if isinstance(wiki_data, dict):
        counts.add("wiki_templates", size(_templates_of(wiki_data)))
        counts.add("name_targets", size(_name_targets_of(wiki_data)))
    import_bounds.refuse_over(counts)

    kept_numbers, to_number = _plan_session_numbers(sessions_data)

    # ── Quests and sheets, read before anything is written (v17, #991) ─────
    # Each page's ``quest`` and ``sheet`` is read and checked here, so a part
    # of either that is not what it should be refuses the import while there
    # is still nothing to undo. They are written after the pages, below. A
    # file older than 17 has neither, and a key of that name in one is left
    # unread, as it always was.
    from app.models.campaign import ADVANCEMENT_MODES, DND5E_RULES
    from app.models.game_system import GameSystem
    from app.services import (
        atlas_archive,
        discussion_archive,
        game_system_service,
        party_archive,
        prep_shelf_archive,
        quest_archive,
        rules_archive,
        sheet_archive,
        wiki_links,
    )

    carries_sheets = int(schema_version) >= QUESTS_AND_SHEETS_SINCE
    # Attachments and the map (v18, #991 part 2), read and checked here like
    # the quests and sheets. In an older file neither is read.
    carries_files = int(schema_version) >= FILES_SINCE
    # The rules-pack records the file names (v19, #1070), looked for once
    # among what this server holds. An older file is read with links that
    # find nothing. See ``rules_archive``.
    # A sheet's rows are among them since v20 (#1095): one look and one
    # bound for the whole file.
    # (Looked for after the count, below: it is the first thing here that
    # asks the database anything.)
    sheet_links = int(schema_version) >= SHEET_LINKS_SINCE
    # What the files have claimed, across the pages and the map: an archive
    # entry is one file's, and an import brings so many files and no more.
    tally = files_archive.Tally()
    atlas_plan = (
        atlas_archive.plan(data.get("atlas"), tally)
        if carries_files
        else atlas_archive.Plan()
    )
    attachment_plans: dict[int, list[files_archive.AttachmentPlan]] = {}
    page_plans: dict[int, tuple] = {}
    # The parties and who was in them (v17): what a sheet's XP is worked out
    # from. See ``party_archive``.
    party_plans = party_archive.plan(data.get("parties")) if carries_sheets else []
    for page in [
        *(lore_data if isinstance(lore_data, list) else []),
        *binned_lore_data,
    ]:
        if not isinstance(page, dict):
            continue
        # What hangs off the page, counted as the loops below will read it.
        counts.add("page_appearances", _in(page, _appearances_of))
        counts.add("page_aliases", _in(page, _aliases_of))
        counts.add("page_owners", _in(page, _owners_of))
        # Its links and footnotes are rows too, and the file says how many
        # only in the text itself: counted from the text as it will be
        # stored, by the scan that will read them out of it.
        counts.add("page_links", wiki_links.count(_page_body(page, blocks_in_body)))
        label = str(page.get("title") or page.get("key") or "with no title")
        # A page's ``stats`` is stored as it arrives, whatever the file's
        # version: one its readers could not read is refused here.
        sheet_archive.check_stats(page.get("stats"), label)
        if carries_sheets:
            quest_plan = quest_archive.plan(page.get("quest"), label)
            sheet_plan = sheet_archive.plan(page.get("sheet"), label)
            page_plans[id(page)] = (quest_plan, sheet_plan)
            if quest_plan is not None:
                counts.add("quests", 1)
                counts.add("quest_objectives", len(quest_plan.objectives))
            if sheet_plan is not None:
                counts.add("sheets", 1)
        if carries_files:
            attachment_plans[id(page)] = files_archive.plan_attachments(
                page.get("attachments"), label, tally
            )
            counts.add("attachments", len(attachment_plans[id(page)]))

    # The sections read into plans above, and the two that are read as they
    # are written (each by the lists its own module's count reads).
    counts.add("parties", len(party_plans))
    counts.add("party_members", sum(len(p.spans) for p in party_plans))
    counts.add("atlases", len(atlas_plan.atlases))
    counts.add("maps", len(atlas_plan.maps))
    counts.add("markers", len(atlas_plan.markers))
    counts.add("map_links", len(atlas_plan.links))
    counts.add("trail_stops", len(atlas_plan.trail))
    for kind, how_many in discussion_archive.count(data.get("discussions", [])).items():
        counts.add(kind, how_many)
    for kind, how_many in prep_shelf_archive.count(data).items():
        counts.add(kind, how_many)
    # The whole count, before the first row is constructed and before the
    # database is asked anything.
    import_bounds.refuse_over(counts)
    written = import_bounds.Written(db)

    rule_links = (
        await rules_archive.resolve(
            db, rules_archive.refs_in_file(data, sheets=sheet_links)
        )
        if int(schema_version) >= RULE_LINKS_SINCE
        else rules_archive.Links()
    )

    # The registry system the old campaign was linked to (#133), if this
    # server has it and it is in use; else no link, and the name as text.
    linked_system_id = None
    advancement = None
    if carries_sheets:
        system_key = campaign_data.get("game_system_key")
        if isinstance(system_key, str) and system_key:
            await game_system_service.ensure_builtin_systems(db)
            linked_system_id = await db.scalar(
                select(GameSystem.id).where(
                    GameSystem.key == system_key, GameSystem.is_active.is_(True)
                )
            )
        if campaign_data.get("advancement") in ADVANCEMENT_MODES:
            advancement = campaign_data["advancement"]

    # The nudge's lead time (#1158): a key that is there is the GM's choice,
    # and ``null`` is "off", not the default. No key (an older file) or a
    # value that is not a lead time leaves the campaign the default.
    nudge = _nudge_setting(campaign_data)

    # ── Campaign ──────────────────────────────────────────────────────────────
    from app.services import setup_archive

    await policy.require(
        policy.Question(
            "campaign.activate", owner_id=importing_user.id, actor_id=importing_user.id
        ),
        db,
    )
    if archive.files_size:
        await policy.require(
            policy.Question(
                "file.store",
                campaign_id=campaign_id,
                owner_id=importing_user.id,
                actor_id=importing_user.id,
                size=archive.files_size,
            )
        )
    campaign = Campaign(
        id=campaign_id or uuid.uuid4(),
        name=name.strip(),
        # The importer owns the new campaign and is its GM (#644). Ownership is
        # never read from the bundle: the exporting instance's owner is an
        # account that does not exist here, and an import must not be a way to
        # hand a campaign to someone who never accepted it.
        owner_id=importing_user.id,
        game_system_id=linked_system_id,
        # How its characters level (D204): a sheet reads it. XP unless the
        # file says milestones.
        advancement=advancement or "xp",
        # Which D&D 5e rules the game uses (D371); an older file has no key,
        # and the 2024 rules are what everything assumed before it.
        dnd5e_rules=(
            campaign_data["dnd5e_rules"]
            if campaign_data.get("dnd5e_rules") in DND5E_RULES
            else "2024"
        ),
        # The pronoun mix for generated people (#1376); an older file has no
        # key, and a value this server can't read is the default.
        pronoun_mix=stored_mix(parse_mix(campaign_data.get("pronoun_mix"))),
        # Who picks the line of the night (#1191); an older file has no key.
        line_of_the_night_mode=(
            campaign_data["line_of_the_night_mode"]
            if campaign_data.get("line_of_the_night_mode") in LINE_OF_THE_NIGHT_MODES
            else "gm"
        ),
        # As every new campaign starts (#1857), whatever the file's own campaign did.
        ai_enabled=False,
        # The bot's chimes (#1502); an older file has no key, and chimes are on.
        recording_chime=bool(campaign_data.get("recording_chime", True)),
        recap_email_enabled=bool(campaign_data.get("recap_email_enabled", False)),
        journal_entry_enabled=bool(campaign_data.get("journal_entry_enabled", False)),
        # Its description, time zone, reminders, voting and style.
        **setup_archive.read_plain_settings(campaign_data),
        **nudge,
        # Past every number the bundle keeps, so nothing allocated below — or
        # created in this campaign afterwards — can land on one (#760).
        next_session_number=max(kept_numbers.values(), default=0) + 1,
    )
    # The campaign's settings in full: in a setup file (#125), and in every
    # export since #1653. They are read like the rest of the file: a value
    # that is not one is left at its default. An export says some of them twice,
    # and there the older place, read above, is the one that counts: it is where
    # every earlier version looked, and where somebody editing a file would.
    setup_only = data.get("setup_only") is True
    for column, value in (
        await setup_archive.read_settings(db, campaign_data.get("setup_settings"))
    ).items():
        if setup_only or column not in campaign_data:
            setattr(campaign, column, value)
    if setup_only:
        report["setup_only"] = True
    db.add(campaign)
    # From here a file may be written under this id. If the import fails,
    # whoever called removes them (``files_service.discard_campaign_media``).
    report["campaign_id"] = campaign.id

    db.add(
        CampaignMember(
            campaign_id=campaign.id,
            user_id=importing_user.id,
            role=MemberRole.gm,
        )
    )
    # The main party (lane 8 PR 3, D168): an imported "party" audience is it.
    from app.models.party import Party

    main_party = Party(
        id=uuid.uuid4(), campaign_id=campaign.id, name="The party", is_main=True
    )
    db.add(main_party)

    # ── The in-world calendar (v21, #126) ─────────────────────────────────────
    world_plan = _world_calendar_of(data, schema_version)
    world_defn = world_plan["definition"] if world_plan else None
    if world_plan is not None:
        from app.models.world_calendar import WorldCalendar

        db.add(
            WorldCalendar(
                id=uuid.uuid4(),
                campaign_id=campaign.id,
                name=world_defn.get("name") or "",
                definition=world_defn,
                revision=1,
                source=world_plan["source"],
                updated_by_id=importing_user.id,
            )
        )

    # ── Member stubs ──────────────────────────────────────────────────────────
    stub_by_key: dict[str, UnlinkedMember] = {}
    stub_character_lore_key: dict[str, str] = {}
    for m in members_data:
        key = str(_require(m, "key", "member"))
        display_name = _require(m, "display_name", f"member[{key}]")
        role_str = m.get("role", "player")
        try:
            role = MemberRole(role_str)
        except ValueError:
            raise ImportError(
                f"Invalid member role '{role_str}' for member '{display_name}'."
            )
        char_fields = _stub_character_fields(m)
        stub = UnlinkedMember(
            id=uuid.uuid4(),
            campaign_id=campaign.id,
            display_name=str(display_name),
            role=role,
            character_name=char_fields["name"],
            character_pronouns=char_fields["pronouns"],
            character_sheet_url=char_fields["sheet_url"],
            character_sheet_notes=char_fields["sheet_notes"],
            character_heard_as=char_fields["heard_as"],
            original_joined_at=_parse_dt(m.get("joined_at")),
        )
        db.add(stub)
        stub_by_key[key] = stub
        if char_fields["lore_entry_key"] is not None:
            stub_character_lore_key[key] = str(char_fields["lore_entry_key"])

    # ── Sessions ──────────────────────────────────────────────────────────────
    # Numbers first, from the campaign's counter and in date order rather than
    # in the loop's bundle order. The counter's row has to exist for that, so
    # the campaign is flushed here — still inside the import's one transaction.
    # One statement for all of them (#1105): the counter is moved past the
    # lot, and they take its numbers in order. One statement each was five
    # thousand of them for a file at the bound, and gave the same numbers.
    numbers = dict(kept_numbers)
    if to_number:
        await db.flush()
        first = await allocate_session_numbers(db, campaign.id, len(to_number))
        for place, index in enumerate(to_number):
            numbers[index] = first + place

    session_by_key: dict[str, Session] = {}
    # A session's notes, as {audience: text}, written once the sessions exist.
    imported_notes: dict[uuid.UUID, dict[str, str]] = {}
    # Each session made, with the file's row it was made from: its versions
    # are written once the sessions are flushed.
    session_rows: list[tuple[Session, dict]] = []
    for index, s in enumerate(sessions_data):
        key = str(_require(s, "key", "session"))
        status_str = s.get("status", "proposed")
        try:
            sess_status = SessionStatus(status_str)
        except ValueError:
            raise ImportError(
                f"Invalid session status '{status_str}' for session key {key}."
            )
        mode_str = s.get("scheduling_mode", "direct")
        try:
            sched_mode = SchedulingMode(mode_str)
        except ValueError:
            raise ImportError(
                f"Invalid scheduling_mode '{mode_str}' for session key {key}."
            )

        session = Session(
            id=uuid.uuid4(),
            campaign_id=campaign.id,
            number=numbers[index],
            title=s.get("title"),
            description=s.get("description"),
            scheduling_mode=sched_mode,
            status=sess_status,
            confirmed_time=_parse_dt(s.get("confirmed_time")),
            end_time=_parse_dt(s.get("end_time")),
            created_by=importing_user.id,
            recording_url=s.get("recording_url"),
            # Not one the file says was in the bin (#680).
            transcript=_transcript_of(s),
            summary=s.get("summary"),
            canonical_names=s.get("canonical_names") or [],
            transcript_updated_at=_parse_dt(s.get("transcript_updated_at")),
            # Absent from an export written before #791; retention then falls
            # back to transcript_updated_at (retention.first_processed_at).
            audio_processed_at=_parse_dt(s.get("audio_processed_at")),
            # Absent before #798; a failed run then falls back to updated_at.
            audio_received_at=_parse_dt(s.get("audio_received_at")),
        )
        if world_defn is not None and s.get("world_start") is not None:
            # A cancelled session carries no dates; any other must fit the
            # calendar the file brought.
            from app.services import world_calendar_service

            if sess_status != SessionStatus.cancelled:
                try:
                    world_calendar_service.apply_session_dates(
                        session,
                        world_defn,
                        {
                            "world_start": s.get("world_start"),
                            "world_span_amount": s.get("world_span_amount"),
                            "world_span_unit": s.get("world_span_unit"),
                            "world_past_midnight": bool(s.get("world_past_midnight")),
                        },
                    )
                except (ValueError, TypeError, KeyError, AttributeError) as exc:
                    raise ImportError(
                        f"The in-story dates of session {key} do not fit the "
                        f"calendar in this file: {exc}"
                    ) from exc
        db.add(session)
        session_by_key[key] = session
        session_rows.append((session, s))
        for legacy_ref in (s.get("id"), s.get("session_id")):
            if legacy_ref is not None:
                session_by_key[str(legacy_ref)] = session

        imported_notes[session.id] = _plan_notes(s, stub_by_key)

        # Attendance — unique constraint (session_id, user_id) means we can only
        # store one record per session until stubs are linked to real users.
        # We write a single record for the importing user reflecting whether
        # *any* member attended, as a placeholder.
        attendance_records = _attendance_of(s)
        if attendance_records:
            any_attended = any(
                bool(a.get("attended", False)) for a in attendance_records
            )
            db.add(
                SessionAttendance(
                    id=uuid.uuid4(),
                    session_id=session.id,
                    user_id=importing_user.id,
                    attended=any_attended,
                    attended_set_at=datetime.now(timezone.utc),
                )
            )
        await written.more(2)

    # ── Summary and transcript versions (IS-379, Q286, #1491) ───────────────
    # Every version the file carries, oldest first, with the source and date
    # it had: a moved campaign has the history its GMs could put back. The
    # authors were members and arrive as placeholders, which are not accounts,
    # so a carried version has none. When the versions do not end on the text
    # the session shows (or there are none, as in a file written before them),
    # that text is recorded as an ``import`` version, so the newest version is
    # always the one showing. Transcripts keep only their last five (Q285).
    # After the sessions are flushed, which the version rows point at.
    await db.flush()
    from app.models.session_summary_version import (
        SOURCE_IMPORT,
        SUMMARY_VERSION_SOURCES,
    )
    from app.models.session_transcript_version import (
        SOURCE_IMPORT as TRANSCRIPT_SOURCE_IMPORT,
        TRANSCRIPT_VERSION_SOURCES,
    )
    from app.services import summary_versions, transcript_versions

    for session, row in session_rows:
        carried = _summary_versions_of(row)
        for version, at in zip(carried, _version_dates(carried)):
            source = version.get("source")
            summary_versions.record(
                db,
                session,
                text=version["text"],
                source=source if source in SUMMARY_VERSION_SOURCES else SOURCE_IMPORT,
                created_at=at,
            )
        if session.summary is not None and (
            not carried or carried[-1]["text"] != session.summary
        ):
            summary_versions.record(
                db, session, source=SOURCE_IMPORT, created_by_id=importing_user.id
            )

        if session.transcript is None:
            continue
        carried = _transcript_versions_of(row)
        for version, at in zip(carried, _version_dates(carried)):
            source = version.get("source")
            await transcript_versions.record(
                db,
                session,
                text=version["text"],
                source=(
                    source
                    if source in TRANSCRIPT_VERSION_SOURCES
                    else TRANSCRIPT_SOURCE_IMPORT
                ),
                created_at=at,
            )
        if not carried or carried[-1]["text"] != session.transcript:
            await transcript_versions.record(
                db,
                session,
                source=TRANSCRIPT_SOURCE_IMPORT,
                created_by_id=importing_user.id,
            )

    # ── The line of the night (#1191) ───────────────────────────────────────
    # Made again as a highlight holding the words the file carries, marked as
    # the session's best. Not approved: the summary of an imported session is
    # not either, and approving it publishes the highlight with the rest (D96).
    # A file written before this has no key, and a bad one is left unread.
    from app.models.session_highlight import HighlightKind, SessionHighlight

    for s in sessions_data:
        line = s.get("line_of_the_night") if isinstance(s, dict) else None
        if not isinstance(line, dict):
            continue
        text = line.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        try:
            kind = HighlightKind(line.get("kind", "quote"))
        except ValueError:
            kind = HighlightKind.quote
        speaker = line.get("speaker")
        ref = line.get("timestamp_ref")
        target = session_by_key.get(str(s.get("key")))
        if target is None:
            continue
        highlight = SessionHighlight(
            id=uuid.uuid4(),
            session_id=target.id,
            campaign_id=campaign.id,
            kind=kind,
            speaker=speaker[:200] if isinstance(speaker, str) else None,
            text=text[:2000],
            timestamp_ref=ref[:20] if isinstance(ref, str) else None,
            approved=False,
        )
        db.add(highlight)
        await db.flush()
        target.best_highlight_id = highlight.id

    # ── Notes (D97) ─────────────────────────────────────────────────────────
    # The importer's, as the campaign is: the members are stubs, not accounts,
    # so no note can be theirs. A shared note starts its history with the text
    # it arrived with, as a ``legacy`` version.
    from app.models.session_note import SHARED_AUDIENCES, SOURCE_LEGACY
    from app.services import text_versions

    written_notes: list[SessionNote] = []
    for session_id, texts in imported_notes.items():
        for audience, content in texts.items():
            note = SessionNote(
                id=uuid.uuid4(),
                session_id=session_id,
                user_id=importing_user.id,
                updated_by_id=importing_user.id,
                content=content,
                visibility=audience,
                updated_at=datetime.now(timezone.utc),
            )
            db.add(note)
            written_notes.append(note)
    await db.flush()
    for note in written_notes:
        if note.visibility in SHARED_AUDIENCES:
            text_versions.record(
                db,
                SessionNoteVersion,
                parent_id=note.id,
                text=note.content,
                source=SOURCE_LEGACY,
                created_by_id=importing_user.id,
            )

    # ── Milestones ────────────────────────────────────────────────────────────
    await db.flush()
    # A row keeps the day it was made (#1653), and rows without one the
    # file's order.
    now = datetime.now(timezone.utc)
    milestone_by_key: dict[str, Milestone] = {}
    for index, m in enumerate(milestones_data):
        key = str(_require(m, "key", "milestone"))
        title = _require(m, "title", f"milestone[{key}]")
        session_key_ref = _first_present(m, "session_key", "session_id")
        linked_session = (
            session_by_key.get(str(session_key_ref))
            if session_key_ref is not None
            else None
        )
        milestone = Milestone(
            id=uuid.uuid4(),
            campaign_id=campaign.id,
            title=str(title),
            description=m.get("description"),
            icon=m.get("icon"),
            milestone_date=_parse_dt(m.get("milestone_date")),
            session_id=linked_session.id if linked_session else None,
            created_by=importing_user.id,
            created_at=files_archive.made_at(m.get("created_at"), now, index),
        )
        db.add(milestone)
        milestone_by_key[key] = milestone

    # ── Lore entries ──────────────────────────────────────────────────────────
    lore_by_key: dict[str, LoreEntry] = {}
    # A page's owners, with the page itself and not its key: a key can name
    # another page (one in the bin that claims a live page's key, or two live
    # pages that share one), and an owner is the page's it was written on.
    imported_lore_owner_refs: list[tuple[LoreEntry, str, str]] = []
    # Every page the file holds, with the time it went into the bin: None for
    # a live page. The binned ones (#1009) are written by the same code as
    # the live ones, so each gets what a live page gets and nothing is done
    # for a page that is not also done for the bin, with one difference: its
    # row is made with ``deleted_at`` on it. It is never inserted live and
    # then stamped.
    arrived = datetime.now(timezone.utc)
    # The bin's days on this server: a page already past them gets a week (#1055).
    grace_days = await get_trash_retention_days(db)
    # ``data.json`` is text anyone can edit. A ``lore_entries`` that is not a
    # list, or a row in it that is not an object, is refused as a row with no
    # key always was, before anything below asks it for one.
    if lore_data == {}:
        # An empty object held no page and was never refused.
        lore_data = []
    if not isinstance(lore_data, list) or not all(
        isinstance(e, dict) for e in lore_data
    ):
        raise ImportError("Missing required field 'key' in lore_entry")
    pages_in: list[tuple[dict, datetime | None, uuid.UUID]] = [
        (e, None, uuid.uuid4()) for e in lore_data
    ] + [
        (e, archive_bin.binned_time(e, arrived, grace_days), uuid.uuid4())
        for e in binned_lore_data
    ]
    # A live page keeps its key if the bin holds a page that claims the same
    # one: a file made by hand must not be able to turn a link to a live page
    # into a link to a binned one.
    live_keys = {str(e.get("key")) for e in lore_data}
    # Each page's new id, by its key, before any page is written: a fact or a
    # timeline row can name a page further down the file, and one in the bin
    # is always further down. (Before #1009 such a pointer was dropped.)
    # Two live pages that share a key are both written; the key names the
    # later one, as it always has, and each keeps what is written on it.
    page_id_by_key: dict[str, uuid.UUID] = {}
    for e, binned_at, page_id in pages_in:
        if binned_at is None or str(e.get("key")) not in live_keys:
            page_id_by_key[str(e.get("key"))] = page_id

    written_pages: list[LoreEntry] = []
    # The pages' files, as rows: added once the pages' own rows are written,
    # since nothing but the page already being there orders the two.
    attachment_rows: list[LoreAttachment] = []
    for e, binned_at, page_id in pages_in:
        key = str(_require(e, "key", "lore_entry"))
        title = _require(e, "title", f"lore_entry[{key}]")
        type_str = _require(e, "entry_type", f"lore_entry[{key}]")
        try:
            entry_type = LoreType(type_str)
        except ValueError:
            raise ImportError(
                f"Invalid lore entry_type '{type_str}' for entry '{title}'."
            )
        # Lane 8 (v14): an export from before carries the notes beside the
        # body, and its body's ":::" lines were plain text, so they are
        # escaped; one from v14 on carries its notes as blocks already, and
        # its audience. Private notes from an old file go in as the GMs' own:
        # the owners they were for are placeholders until they join, and a
        # name could match somebody else first.
        audience_in = e.get("audience")
        body_text = _page_body(e, blocks_in_body)
        page_kind = audience_in.get("kind") if isinstance(audience_in, dict) else None
        entry = LoreEntry(
            id=page_id,
            campaign_id=campaign.id,
            # In the bin from the row's first instant (#1009), with the time
            # it went in there. Nobody the file names has an account here,
            # so who binned it is nobody, as a loot line's holder is.
            deleted_at=binned_at,
            deleted_by_id=None,
            entry_type=entry_type,
            title=str(title),
            pronouns=e.get("pronouns"),
            # An unidentified item stays unidentified (lane 8 PR 3, IS-122).
            player_title=str(e["player_title"])
            if isinstance(e.get("player_title"), str) and e["player_title"].strip()
            else None,
            identified_at=_parse_dt(e.get("identified_at"))
            if isinstance(e.get("player_title"), str)
            else None,
            body=body_text,
            # A chosen page's people don't travel: it comes in as the GMs'.
            audience_kind=page_kind
            if page_kind in ("table", "party", "gm")
            else ("table" if page_kind is None else "gm"),
            sidebar_fields=[],
            timeline_events=[],
            # #139 structured stat envelope. Restored VERBATIM: the envelope
            # self-describes its system key + schema_version, so we do NOT
            # re-validate it against the destination campaign's linked system —
            # a mismatch is surfaced by the dormant-state stat-block UI. Bundles
            # from before #139 (or entries without stats) simply omit the key,
            # leaving stats=None.
            # A sheet's printed block (lane 11) is the one thing here that
            # names people: each line's audience is narrowed, so one for
            # named people is the GMs' (#991, D263). The block is written
            # again from the sheet if the sheet comes in, below.
            stats=sheet_archive.projection_in(e.get("stats")),
            summary=e.get("summary"),
            # A bundle's picture comes in as the file it carries (below). An
            # address it names that this app does not store is dropped: the
            # browser would fetch it as every reader opens the page (#1138).
            image_url=image_service.own_picture_url(e.get("image_url")),
            # The infobox (#1279). The page's map is set once the maps are
            # written (``page_maps`` in the atlas section).
            image_caption=_caption_in(e.get("image_caption")),
            facts_dismissed=_dismissed_in(e.get("facts_dismissed")),
            proposed_by_bot=False,
            created_by=importing_user.id,
        )
        # "Based on Marsh viper" (v19, #1070): the pack's record the page was
        # made from, if this server has it.
        based_on = rule_links.link(e.get(rules_archive.PAGE_REF))
        if based_on is not None:
            entry.source_reference_entry_id = based_on.entry_id
        db.add(entry)
        written_pages.append(entry)
        if page_id_by_key[key] == page_id:
            lore_by_key[key] = entry

        def left(kind: str, reason: str, size: int | None) -> None:
            files_left_out.append(
                files_archive.left_out(kind, str(title), reason, size)
            )

        image_asset_path = e.get("image_asset_path")
        picture_size = archive.declared_size(image_asset_path)
        if carries_files and not image_asset_path and e.get("image_left_out"):
            # The export left the picture out (v18): to stay within its
            # server's limit, or because the stored file was over that
            # server's cap. The address it had is the old server's.
            entry.image_url = None
            left(
                files_archive.KIND_PICTURE,
                files_archive.exports_reason(e, "image_left_out"),
                None,
            )
        elif (
            carries_files
            and picture_size is not None
            and picture_size > settings.media_max_upload_bytes
        ):
            # Larger than this server takes for a picture: left out and said
            # so (v18). An honest size only: an entry that holds more than it
            # says is refused when it is read. In an older file this refuses
            # the import, as it always did.
            entry.image_url = None
            left(
                files_archive.KIND_PICTURE,
                files_archive.REASON_TOO_LARGE,
                picture_size,
            )
        elif (
            carries_files
            and picture_size is not None
            and not archive.fits(image_asset_path)
        ):
            # It would take the import past what the archive may unpack to:
            # left out and said so, and the page comes without it (v18). In
            # an older file this refuses the import, as it always did.
            entry.image_url = None
            left(files_archive.KIND_PICTURE, files_archive.REASON_LIMIT, picture_size)
        elif image_asset_path:
            if not archive.has(image_asset_path):
                raise ImportError(
                    f"Page '{title}' references missing image asset '{image_asset_path}'."
                )
            picture = None
            try:
                picture = await archive_zip.off_loop(
                    files_archive.read_picture, archive, image_asset_path
                )
            except files_service.MapTooLarge:
                # More pixels than the backend decodes, by its header: not
                # decoded to find out. Left out and said so, in a file of
                # any version: a picture like that ends the backend.
                entry.image_url = None
                left(
                    files_archive.KIND_PICTURE,
                    files_archive.REASON_PIXELS,
                    picture_size,
                )
            except archive_zip.Refused as exc:
                # Named by its page, as an invalid picture is below.
                raise ImportError(
                    f"Page '{title}' has an invalid bundled image: {exc}"
                ) from exc
            if picture is not None:
                try:
                    # Decoded off the loop, on the archive thread (#1078).
                    entry.image_url = await archive_zip.off_loop(
                        restore_exported_image, picture, campaign.id, entry.id
                    )
                except ImageTooLarge:
                    # The re-encode's output cap: leave the picture out and
                    # list it, as a too-large attachment is (#1078 fix 7),
                    # not refuse the whole import.
                    entry.image_url = None
                    left(
                        files_archive.KIND_PICTURE,
                        files_archive.REASON_PIXELS,
                        picture_size,
                    )
                except ImageError as exc:
                    raise ImportError(
                        f"Page '{title}' has an invalid bundled image: {exc}"
                    ) from exc
                del picture

        # The page's files (v18, #991 part 2). Each is read within an
        # upload's cap and checked by the upload's own check, which stores
        # it under a new random name in the new campaign's private store.
        # The entry's name in the archive is only what it is looked up by.
        for index, wanted in enumerate(attachment_plans.get(id(e), [])):
            if wanted.asset is None:
                left(
                    files_archive.KIND_ATTACHMENT,
                    wanted.left_out or files_archive.REASON_EXPORT,
                    wanted.size,
                )
                continue
            if not archive.has(wanted.asset):
                raise ImportError(
                    f"Page '{title}' references missing file '{wanted.asset}'."
                )
            declared = archive.declared_size(wanted.asset)
            if declared > settings.media_max_upload_bytes:
                # Larger than this server takes for one file. A stored file
                # can be: what is stored is the upload re-encoded, and
                # another server's cap may be higher. Left out, not refused.
                left(
                    files_archive.KIND_ATTACHMENT,
                    files_archive.REASON_TOO_LARGE,
                    declared,
                )
                continue
            if not archive.fits(wanted.asset):
                left(
                    files_archive.KIND_ATTACHMENT, files_archive.REASON_LIMIT, declared
                )
                continue
            try:
                kind, stored_path, stored_size, pages = await archive_zip.off_loop(
                    files_archive.restore_attachment,
                    archive,
                    wanted.asset,
                    campaign.id,
                )
            except files_service.MapTooLarge:
                left(
                    files_archive.KIND_ATTACHMENT, files_archive.REASON_PIXELS, declared
                )
                continue
            except (archive_zip.Refused, files_service.AttachmentError) as exc:
                raise ImportError(
                    f"Page '{title}' has an invalid bundled file: {exc}"
                ) from exc
            attachment_rows.append(
                LoreAttachment(
                    id=uuid.uuid4(),
                    lore_entry_id=entry.id,
                    kind=kind,
                    path=stored_path,
                    bytes=stored_size,
                    pages=pages,
                    created_by=importing_user.id,
                    created_at=files_archive.made_at(wanted.created_at, arrived, index),
                )
            )

        hung = 1
        for sk in _appearances_of(e):
            linked_session = session_by_key.get(str(sk))
            if linked_session:
                hung += 1
                db.add(
                    LoreSessionAppearance(
                        lore_entry_id=entry.id,
                        session_id=linked_session.id,
                    )
                )
        for alias in _aliases_of(e):
            alias_text = alias.get("alias")
            if not alias_text or archive_bin.marked_deleted(alias):
                continue
            hung += 1
            start_session = (
                session_by_key.get(str(alias.get("start_session_key")))
                if alias.get("start_session_key") is not None
                else None
            )
            end_session = (
                session_by_key.get(str(alias.get("end_session_key")))
                if alias.get("end_session_key") is not None
                else None
            )
            db.add(
                LoreEntryAlias(
                    lore_entry_id=entry.id,
                    alias=str(alias_text),
                    # An old export has neither: a plain alias (#1377).
                    kind=(
                        FORMER_KIND if alias.get("kind") == FORMER_KIND else ALIAS_KIND
                    ),
                    audience=_alias_audience(alias.get("audience")),
                    start_session_id=start_session.id if start_session else None,
                    end_session_id=end_session.id if end_session else None,
                )
            )
        for field in e.get("sidebar_fields", []):
            label = field.get("label")
            value = field.get("value")
            if not label or not value:
                continue
            related_id = page_id_by_key.get(str(field.get("related_entry_key", "")))
            start_session = (
                session_by_key.get(str(field.get("start_session_key")))
                if field.get("start_session_key") is not None
                else None
            )
            end_session = (
                session_by_key.get(str(field.get("end_session_key")))
                if field.get("end_session_key") is not None
                else None
            )
            entry.sidebar_fields.append(
                {
                    "id": field.get("id") or str(uuid.uuid4()),
                    "label": str(label).strip(),
                    "value": str(value).strip(),
                    "visibility": field.get("visibility")
                    if field.get("visibility") in {"public", "gm", "player_private"}
                    else "public",
                    "related_entry_id": str(related_id) if related_id else None,
                    "start_session_id": str(start_session.id)
                    if start_session
                    else None,
                    "end_session_id": str(end_session.id) if end_session else None,
                }
            )
        for event in e.get("timeline_events", []):
            title_text = event.get("title")
            if not title_text:
                continue
            related_id = page_id_by_key.get(str(event.get("related_entry_key", "")))
            linked_session = (
                session_by_key.get(str(event.get("session_key")))
                if event.get("session_key") is not None
                else None
            )
            linked_milestone = (
                milestone_by_key.get(str(event.get("milestone_key")))
                if event.get("milestone_key") is not None
                else None
            )
            start_session = (
                session_by_key.get(str(event.get("start_session_key")))
                if event.get("start_session_key") is not None
                else None
            )
            end_session = (
                session_by_key.get(str(event.get("end_session_key")))
                if event.get("end_session_key") is not None
                else None
            )
            entry.timeline_events.append(
                {
                    **_event_world_of(
                        world_defn,
                        event,
                        int(schema_version) >= WORLD_CALENDAR_SINCE,
                    ),
                    "id": event.get("id") or str(uuid.uuid4()),
                    "title": str(title_text).strip(),
                    "details": str(event.get("details")).strip()
                    if event.get("details")
                    else None,
                    "visibility": event.get("visibility")
                    if event.get("visibility") in {"public", "gm", "player_private"}
                    else "public",
                    "related_entry_id": str(related_id) if related_id else None,
                    "session_id": str(linked_session.id) if linked_session else None,
                    "milestone_id": str(linked_milestone.id)
                    if linked_milestone
                    else None,
                    "start_session_id": str(start_session.id)
                    if start_session
                    else None,
                    "end_session_id": str(end_session.id) if end_session else None,
                }
            )
        for owner in _owners_of(e):
            member_key = owner.get("member_key")
            owner_role = owner.get("owner_role")
            if member_key is None or owner_role is None:
                continue
            imported_lore_owner_refs.append((entry, str(member_key), str(owner_role)))
        # The page and what hangs off it are written as the loop goes, a few
        # thousand rows at a time (#1105). Nothing below changes this page's
        # own columns but ``stats``, which is an UPDATE either way.
        await written.more(hung)

    for member_key, lore_key_ref in stub_character_lore_key.items():
        stub = stub_by_key.get(member_key)
        entry = lore_by_key.get(lore_key_ref)
        if stub and entry:
            # A page in the bin is still its character's page, as it is in
            # the old campaign, but it lends nobody its title (#1009).
            if entry.deleted_at is None:
                stub.character_name = stub.character_name or entry.title
            stub.character_lore_entry_id = entry.id

    # One row per page and member (the table's key): a member a file lists
    # twice on a page is its owner once, in the first role given.
    owned: set[tuple[uuid.UUID, uuid.UUID]] = set()
    for owned_entry, member_key, owner_role_str in imported_lore_owner_refs:
        entry = owned_entry
        stub = stub_by_key.get(member_key)
        if not stub or (entry.id, stub.id) in owned:
            continue
        try:
            owner_role = LoreEntryOwnerRole(owner_role_str)
        except ValueError:
            continue
        owned.add((entry.id, stub.id))
        db.add(
            UnlinkedLoreEntryOwner(
                lore_entry_id=entry.id,
                unlinked_member_id=stub.id,
                owner_role=owner_role,
            )
        )
        await written.more()

    # Every page's row is written here, the binned ones with their stamp, so
    # that what names a page below (a relationship, a thread, a card, a name
    # target) finds its row: nothing orders a thread's INSERT after its
    # page's but the page already being there.
    await db.flush()
    db.add_all(attachment_rows)

    # ── Parties (v17, #991) ──────────────────────────────────────────────────
    # After the pages: a member comes back as its page (``party_archive``).
    # An older file has none, and every award below is the one party's, as
    # it always was.
    party_by_key = party_archive.write(
        db,
        campaign.id,
        main_party,
        party_plans,
        page_id_by_key=page_id_by_key,
        session_by_key=session_by_key,
    )
    await db.flush()

    # ── Lore relationships ────────────────────────────────────────────────────
    for r in relationships_data:
        from_entry = lore_by_key.get(str(r.get("from_key", "")))
        to_entry = lore_by_key.get(str(r.get("to_key", "")))
        label = r.get("relation_label")
        if not from_entry or not to_entry or not label:
            continue
        # Lane 8 PR 2a: its audience by kind — a chosen one comes back as the
        # GMs', like a page's (the file names nobody here) — and its span.
        rel_audience = r.get("audience")
        rel_kind = rel_audience.get("kind") if isinstance(rel_audience, dict) else None
        start = session_by_key.get(str(r.get("start_session_key") or ""))
        end = session_by_key.get(str(r.get("end_session_key") or ""))
        db.add(
            LoreRelationship(
                id=uuid.uuid4(),
                campaign_id=campaign.id,
                from_entry_id=from_entry.id,
                to_entry_id=to_entry.id,
                relation_label=str(label),
                inverse_label=r.get("inverse_label"),
                proposed_by_bot=False,
                created_by=importing_user.id,
                audience_kind=rel_kind
                if rel_kind in ("table", "party", "gm")
                else ("gm" if rel_kind else "table"),
                start_session_id=start.id if start else None,
                end_session_id=end.id if end else None,
            )
        )
        await written.more()

    # ── NPCs ──────────────────────────────────────────────────────────────────
    for n in npcs_data:
        key = str(_require(n, "key", "npc"))
        name = _require(n, "name", f"npc[{key}]")
        npc = NPC(
            id=uuid.uuid4(),
            campaign_id=campaign.id,
            name=str(name),
            pronouns=n.get("pronouns"),
            description=n.get("description"),
            tags=n.get("tags") or [],
            created_by=importing_user.id,
        )
        db.add(npc)
        hung = 1
        for sk in _appearances_of(n):
            linked_session = session_by_key.get(str(sk))
            if linked_session:
                hung += 1
                db.add(NPCAppearance(npc_id=npc.id, session_id=linked_session.id))
        await written.more(hung)

    # ── Storyline ─────────────────────────────────────────────────────────────
    if storyline_data and storyline_data.get("body"):
        db.add(
            CampaignStoryline(
                id=uuid.uuid4(),
                campaign_id=campaign.id,
                body=storyline_data["body"],
                generated_at=_parse_dt(storyline_data.get("generated_at")),
            )
        )

    # ── Loot ledger, XP, gold (#112, schema v8) ───────────────────────────────
    # Members import as stubs with no real user_id, and an import makes no
    # characters, so what a player's character holds goes to the party pool,
    # with a line in its notes that says whose it was (#1653); a member's gold
    # goes to the party fund. An item an NPC or a place holds stays there: its
    # page is here. The creator is the importing user, and session_id is
    # remapped via the session key. v7-and-earlier zips simply omit these
    # keys → empty ledgers.
    def _party_id(key: object) -> uuid.UUID | None:
        party = party_by_key.get(archive_json.key(key))
        return party.id if party is not None else None

    for index, loot in enumerate(loot_data):
        name = loot.get("name")
        if not name:
            continue
        linked_session = session_by_key.get(str(loot.get("session_key")))
        try:
            qty = int(loot.get("qty", 1))
        except (TypeError, ValueError):
            qty = 1
        holder_kind = loot.get("holder_kind")
        holder_page = (
            page_id_by_key.get(archive_json.key(loot.get("holder_entry_key")))
            if holder_kind in ("npc", "place")
            else None
        )
        db.add(
            LootEntry(
                id=uuid.uuid4(),
                campaign_id=campaign.id,
                session_id=linked_session.id if linked_session else None,
                name=str(name),
                qty=qty if qty >= 1 else 1,
                est_value=loot.get("est_value"),
                currency=loot.get("currency"),
                holder_user_id=None,
                holder_kind=holder_kind if holder_page is not None else "pool",
                holder_entry_id=holder_page,
                party_id=_party_id(loot.get("party_key")),
                lore_entry_id=page_id_by_key.get(
                    archive_json.key(loot.get("entry_key"))
                ),
                notes=_loot_notes(loot),
                created_by_id=importing_user.id,
                created_at=files_archive.made_at(loot.get("created_at"), now, index),
            )
        )
        await written.more()

    # The awards that were one character's, by the character's page: kept on
    # that page's sheet until the character is claimed (v17, below).
    awards_waiting: dict[uuid.UUID, list[uuid.UUID]] = {}
    for award in xp_data:
        try:
            amount = int(award.get("amount"))
        except (TypeError, ValueError):
            continue
        linked_session = session_by_key.get(str(award.get("session_key")))
        xp_award = XpAward(
            id=uuid.uuid4(),
            campaign_id=campaign.id,
            session_id=linked_session.id if linked_session else None,
            amount=amount,
            # A member-scoped award's recipient (member_user_id) can't be
            # resolved to a real user (members import as stubs), so every
            # imported award collapses to party scope. (Before schema 17.
            # Since, see below.)
            scope=XpAwardScope.party,
            member_user_id=None,
            note=award.get("note"),
            created_by_id=importing_user.id,
        )
        if carries_sheets:
            # A sheet's XP is its own awards plus its party's (D204), and the
            # sheets are here now: an award must not become everybody's
            # (#991). It keeps what it was.
            #
            # * One character's stays one character's (``member`` scope). It
            #   names nobody yet, since an import makes no characters, and so
            #   counts toward no sheet; it is the character's again when the
            #   placeholder is claimed, if the character's page has a sheet
            #   to keep it for (``sheet_archive.claim_awards``).
            # * A party's is that party's, by the file's key: the main one,
            #   or another, which the file carries with its members. With no
            #   party named it is no party's, as it was (D254).
            # * One for a party the file does not hold is nobody's, not the
            #   main party's: ``member`` scope, with nobody named.
            character = award.get("character")
            party_ref = archive_json.key(award.get("party_key"))
            if award.get("scope") == XpAwardScope.member.value:
                xp_award.scope = XpAwardScope.member
                page_id = (
                    page_id_by_key.get(archive_json.key(character.get("lore_key")))
                    if isinstance(character, dict)
                    else None
                )
                if page_id is not None:
                    awards_waiting.setdefault(page_id, []).append(xp_award.id)
            elif party_ref is not None:
                party = party_by_key.get(party_ref)
                if party is not None:
                    xp_award.party_id = party.id
                else:
                    xp_award.scope = XpAwardScope.member
        # A sheet's XP is the ledger's awards since the sheet was made (D204),
        # so in a file that carries sheets an award keeps the day it was
        # given (#991): all given "now" would be all after every sheet, or
        # all before. Never in the future.
        given = _parse_dt(award.get("created_at")) if carries_sheets else None
        if given is not None:
            xp_award.created_at = min(given, datetime.now(timezone.utc))
        db.add(xp_award)
        await written.more()

    for index, gold in enumerate(gold_data):
        try:
            amount = Decimal(str(gold.get("amount")))
        except (TypeError, ValueError, InvalidOperation):
            continue
        linked_session = session_by_key.get(str(gold.get("session_key")))
        db.add(
            GoldLedgerEntry(
                id=uuid.uuid4(),
                campaign_id=campaign.id,
                session_id=linked_session.id if linked_session else None,
                amount=amount,
                currency=gold.get("currency"),
                description=gold.get("description"),
                member_user_id=None,
                party_id=_party_id(gold.get("party_key")),
                created_by_id=importing_user.id,
                created_at=files_archive.made_at(gold.get("created_at"), now, index),
            )
        )
        await written.more()

    # The GMs' own random tables (#1858).
    db.add_all(prep_lists_service.rows_from_file(campaign.id, tables_data))

    # The table's lines and veils (v12, #121), written by the importer, who is
    # the GM. A kind this version doesn't know, or an empty line, is skipped
    # rather than failing the whole import.
    for position, rule in enumerate(rules_data):
        if not isinstance(rule, dict):
            continue
        kind = rule.get("kind")
        text = rule.get("text")
        if kind not in SAFETY_ENTRY_KINDS or not isinstance(text, str):
            continue
        text = text.strip()[:SAFETY_ENTRY_TEXT_MAX]
        if not text:
            continue
        sort = rule.get("sort")
        db.add(
            SafetyEntry(
                id=uuid.uuid4(),
                campaign_id=campaign.id,
                kind=kind,
                text=text,
                sort=sort if isinstance(sort, int) and sort >= 0 else position,
                created_by=importing_user.id,
            )
        )

    # Discussions (v13, #654). A narrow audience comes back as the GMs', and
    # writers as their names: see ``discussion_archive``.
    moved = {
        ("session", old): session_by_key[str(s.get("key"))].id
        for s in data.get("sessions", [])
        if str(s.get("key")) in session_by_key
        and (old := discussion_archive.old_id(s)) is not None
    }
    await discussion_archive.import_threads(
        db,
        campaign.id,
        data.get("discussions", []),
        session_by_key=session_by_key,
        lore_by_key=lore_by_key,
        moved=moved,
    )
    # The pages' citations name the old campaign's sessions, threads and posts
    # by id; these are the same ones here (#1657).
    for entry in written_pages:
        entry.body = wiki_links.move_footnotes(entry.body, moved)

    # Story arcs, prep sheets and the shelf (v15, #830). An older archive has
    # none of them. See ``prep_shelf_archive``.
    arc_by_key = await prep_shelf_archive.import_sections(
        db,
        campaign.id,
        data,
        importing_user_id=importing_user.id,
        session_by_key=session_by_key,
        lore_by_key=lore_by_key,
        rules=rule_links,
    )

    # Quest details and sheets (v17, #991), each on the page it was read
    # from: a binned page's go into the bin with it. After the arcs, which a
    # quest may name. See ``quest_archive`` and ``sheet_archive``.
    sheets_in: list[tuple] = []
    for (e, _binned_at, _page_id), entry in zip(pages_in, written_pages, strict=True):
        quest, sheet = page_plans.get(id(e), (None, None))
        if quest is not None:
            quest_archive.write(
                db,
                entry.id,
                quest,
                page_id_by_key=page_id_by_key,
                session_by_key=session_by_key,
                arc_by_key=arc_by_key,
            )
            await written.more(1 + len(quest.objectives))
        if sheet is not None:
            sheets_in.append((entry, sheet))
    await db.flush()
    left_out = await sheet_archive.import_sheets(
        db,
        campaign,
        importing_user,
        sheets_in,
        page_id_by_key=page_id_by_key,
        awards_waiting=awards_waiting,
        # A v19 file's sheets hold the old server's ids: read with links
        # that find nothing, they come in with none.
        rules=rule_links if sheet_links else None,
    )
    report["sheets_left_out"] = left_out
    # After the sheets, whose rows are counted with the shelf's rules.
    report["rule_links"] = rule_links.report()

    # The map (v18, #991 part 2): atlases, maps, markers, links and the
    # trail, then each map's picture. After the pages, the sessions and the
    # parties, which they name. See ``atlas_archive``.
    written_maps = await atlas_archive.write(
        db,
        campaign.id,
        atlas_plan,
        importing_user_id=importing_user.id,
        page_id_by_key=page_id_by_key,
        session_by_key=session_by_key,
        party_by_key=party_by_key,
    )
    # A page that shows a map as its picture (#1279): the map this import
    # wrote, if the file carried it; otherwise the page has none.
    new_map_by_key = {wm.key: mr.id for mr, wm in written_maps if wm.key is not None}
    for page_key, map_key in atlas_plan.page_maps.items():
        page_id, new_map_id = page_id_by_key.get(page_key), new_map_by_key.get(map_key)
        if page_id is not None and new_map_id is not None:
            await db.execute(
                update(LoreEntry)
                .where(LoreEntry.id == page_id)
                .values(image_map_id=new_map_id)
            )
    for map_row, wanted_map in written_maps:
        asset = wanted_map.image_asset

        def without(reason: str, size: int | None, name=wanted_map.name) -> None:
            files_left_out.append(
                files_archive.left_out(files_archive.KIND_MAP, name, reason, size)
            )

        if asset is None:
            if wanted_map.image_left_out:
                without(wanted_map.image_left_out, None)
            continue
        if not archive.has(asset):
            raise ImportError(
                f"Map '{wanted_map.name}' references missing image asset '{asset}'."
            )
        declared = archive.declared_size(asset)
        if declared > settings.map_max_upload_bytes:
            # Larger than this server takes for a map's picture. A stored
            # one can be (the upload re-encoded; another server's cap). Left
            # out, not refused; an entry that lies about its size is refused
            # when it is read.
            without(files_archive.REASON_TOO_LARGE, declared)
            continue
        if not archive.fits(asset):
            without(files_archive.REASON_LIMIT, declared)
            continue
        try:
            await archive_zip.off_loop(
                atlas_archive.receive_map_image,
                archive,
                asset,
                campaign.id,
                map_row.id,
            )
        except files_service.MapTooLarge:
            without(files_archive.REASON_PIXELS, declared)
            continue
        except (archive_zip.Refused, files_service.AttachmentError) as exc:
            raise ImportError(
                f"Map '{wanted_map.name}' has an invalid bundled image: {exc}"
            ) from exc
        # No image yet: the worker gives it one when it has checked the
        # file, and the page waits as it does for an upload's tiles.
        map_row.tiles_status = "cutting"
        maps_to_check.append(map_row.id)
    await db.flush()

    await _import_wiki_settings(db, campaign, wiki_data, lore_by_key)
    # Every page's links and footnotes, read out of its text (lane 8 PR 2a).
    # The names are the live pages' only (``load_names``), read after the
    # flush that wrote every page with its ``deleted_at``. So a link to a
    # binned page's name finds no page, and a binned page's own links are
    # recorded for when it comes back: what ``lore_service.delete_lore_entry``
    # leaves behind it, which ``restore_lore_entry``'s relink then undoes.
    await db.flush()
    names = await wiki_links.load_names(db, campaign.id)
    for entry in written_pages:
        # ``fresh``: the page was made by this import and has no links to
        # clear first. Clearing them was two statements a page, each of
        # which looked through every row the import holds (#1105).
        await written.more(await wiki_links.index_page(db, entry, names, fresh=True))

    return campaign


async def _import_wiki_settings(
    db: AsyncSession, campaign: Campaign, wiki, lore_by_key: dict
) -> None:
    """Settings → Wiki from an archive (lane 8 PR 2a); older archives have
    none, and keep the defaults."""
    from app.models.campaign import WIKI_EDIT_MODES
    from app.models.lore_entry import LoreNameTarget
    from app.services import wiki_links, wiki_settings_service

    if not isinstance(wiki, dict):
        return
    if wiki.get("edit_mode") in WIKI_EDIT_MODES:
        campaign.wiki_edit_mode = wiki["edit_mode"]
    for template in _templates_of(wiki):
        kind = template.get("entry_type") if isinstance(template, dict) else None
        text = template.get("text") if isinstance(template, dict) else None
        if isinstance(text, str) and kind and wiki_settings_service.known_kind(kind):
            await wiki_settings_service.set_template(db, campaign.id, kind, text)
    levels = wiki.get("reputation_levels")
    if isinstance(levels, list) and levels:
        try:
            cleaned = wiki_settings_service.clean_levels(
                [{"name": str(name)} for name in levels]
            )
        except wiki_settings_service.LevelsError:
            cleaned = None
        if cleaned:
            await wiki_settings_service.set_reputation_levels(db, campaign.id, cleaned)
    seen: set[str] = set()
    for target in _name_targets_of(wiki):
        if not isinstance(target, dict):
            continue
        entry = lore_by_key.get(str(target.get("entry_key", "")))
        name = " ".join(str(target.get("name") or "").split())
        name_key = wiki_links.key(name)
        if entry is None or not name or name_key in seen:
            continue
        seen.add(name_key)
        db.add(
            LoreNameTarget(
                campaign_id=campaign.id,
                name=name,
                name_key=name_key,
                lore_entry_id=entry.id,
            )
        )
