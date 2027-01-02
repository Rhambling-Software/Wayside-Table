"""A campaign's setup and world, without its history (#125, T1 to T12).

The "setup" flavour of the export. It is the same ``data.json`` the export
writes, cut down, with ``"setup_only": true`` in it, so the ordinary import
reads it and it is a valid campaign file on any server that reads schema 21.
There is no second format and no second importer.

**An allowlist, not a filter.** :func:`reduce` builds a new top-level object
out of the parts the design names and nothing else. A section the export gains
next year is absent from a setup file until someone adds it here on purpose,
which is the safe way round for a copy that carries GM-only text to a new
table.

**Always (T2):** settings, the game system, the sheet definitions the kept
sheets use, the links to rules packs, the calendar's definition (no dates),
the wiki's page templates and reputation levels.

**Chosen (T3):** the wiki pages the GM ticked, and the atlas if they ticked
maps. Inside a copied page, GM-only text stays GM-only (the body is copied
whole, blocks and all); a personal note is not in the export at all; links to
pages that were not copied become plain words (:func:`delink`); everything
that points at a session is dropped; a timeline event keeps its in-world date;
a quest comes back not started.

**Never (T4):** everything else. See :func:`reduce` for the list of what is
written; the tests assert the absence of each item that matters.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import SUMMARY_LENGTHS
from app.models.lore_entry import LoreEntry, LoreType
from app.services import wiki_links, wiki_text
from app.services.settings_service import MAX_RETENTION_DAYS, MAX_RETENTION_MONTHS
from app.services.summary_style import (
    MAX_INSTRUCTIONS_CHARS,
    clean_instructions,
    from_voice,
)
from app.time_zones import zone_named

#: The wiki kinds that start ticked in the dialog (Q189 a): the world.
WORLD_KINDS: tuple[str, ...] = (
    "settlement",
    "country",
    "geography",
    "organization",
    "deity",
    "business",
    "historical_event",
    "artifact",
    "creature",
    "concept",
    "document",
    "npc",
)

#: The story so far. These start unticked, and so does any page that was made
#: from a session (``LoreEntry.linked_session_id``: the field the AI's proposals
#: carry and keep once approved).
STORY_KINDS: tuple[str, ...] = ("player_character", "quest")

#: The order the dialog lists the kinds in: the world first.
KIND_ORDER: tuple[str, ...] = (*WORLD_KINDS, *STORY_KINDS)

#: The pages of these kinds never carry a sheet into a setup file: a character
#: is a person's, and "parties and characters" are never copied (T4).
NO_SHEET_KINDS = frozenset({"player_character"})

#: What a quest page comes back as.
QUEST_NOT_STARTED = "rumored"

#: The README line that says what the file is.
README_NOTE = (
    "_This is a **setup file**: the settings, the calendar and the world of a "
    "campaign, without its sessions, people or history. Start a new campaign "
    'from it with "Start from a file" on New campaign._'
)


@dataclass
class SetupOptions:
    """What the GM chose in the dialog."""

    page_ids: set[uuid.UUID] = field(default_factory=set)
    maps: bool = False
    include_safety: bool = False
    #: The new campaign's name (the clone asks for one); a setup file saved
    #: for later keeps the old campaign's.
    name: str | None = None


def default_ticked(entry: LoreEntry) -> bool:
    """Whether the dialog starts with *entry* ticked (Q189 a)."""
    kind = entry.entry_type.value
    if kind not in WORLD_KINDS:
        return False
    # Made from a session, by the AI or by hand: part of the story so far.
    if entry.linked_session_id is not None or entry.proposed_by_bot:
        return False
    return True


async def page_picks(db: AsyncSession, campaign_id: uuid.UUID) -> list[dict]:
    """The campaign's live pages grouped by kind, each with its default tick.

    Only pages a GM would see in the wiki: live, and not an AI proposal still
    waiting to be accepted. The kinds come in the dialog's order, the world
    first; a kind with no page is left out.
    """
    rows = (
        (
            await db.execute(
                select(LoreEntry)
                .where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.deleted_at.is_(None),
                    LoreEntry.proposed_by_bot.is_(False),
                )
                .order_by(LoreEntry.title, LoreEntry.id)
            )
        )
        .scalars()
        .all()
    )
    by_kind: dict[str, list[dict]] = {}
    for entry in rows:
        by_kind.setdefault(entry.entry_type.value, []).append(
            {
                "id": entry.id,
                "title": entry.title,
                "kind": entry.entry_type.value,
                "audience": entry.audience_kind,
                "default_ticked": default_ticked(entry),
            }
        )
    known = [k.value for k in LoreType]
    order = [k for k in KIND_ORDER if k in by_kind] + [
        k for k in known if k in by_kind and k not in KIND_ORDER
    ]
    return [{"kind": kind, "pages": by_kind[kind]} for kind in order]


async def live_page_ids(db: AsyncSession, campaign_id: uuid.UUID) -> set[uuid.UUID]:
    """The ids :func:`page_picks` offers: what a request may name."""
    return set(
        (
            await db.execute(
                select(LoreEntry.id).where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.deleted_at.is_(None),
                    LoreEntry.proposed_by_bot.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )


# ── Settings ─────────────────────────────────────────────────────────────────


def settings_of(campaign) -> dict:
    """The campaign's settings, as ``campaign.setup_settings`` carries them:
    in a setup file, and since #1653 in every export.

    The columns ``campaign_service.SETTINGS_COPIED_FROM_TEMPLATE`` names, and
    no others: credentials, Discord wiring and the AI keys are not settings.
    """
    from copy import deepcopy

    from app.services.campaign_service import SETTINGS_COPIED_FROM_TEMPLATE

    return {
        name: deepcopy(getattr(campaign, name))
        for name in SETTINGS_COPIED_FROM_TEMPLATE
    }


def _whole(low, high, *, nullable=False):
    """A reader for a whole number in range; ``ValueError`` for anything else."""

    def read(v):
        if v is None and nullable:
            return None
        if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
            raise ValueError
        return v

    return read


def _text(limit):
    def read(v):
        if v is None:
            return None
        if not isinstance(v, str) or (limit is not None and len(v) > limit):
            raise ValueError
        return v

    return read


def _choice(options):
    def read(v):
        if v not in options:
            raise ValueError
        return v

    return read


def _flag(v):
    if not isinstance(v, bool):
        raise ValueError
    return v


def _sheet_options(v):
    from app.schemas.campaign import SHEET_OPTION_KEY

    if not isinstance(v, dict) or len(v) > 32:
        raise ValueError
    if not all(SHEET_OPTION_KEY.fullmatch(key) for key in v):
        raise ValueError
    return {key: _flag(on) for key, on in v.items()}


def _offsets(v):
    from app.schemas.campaign import _validate_reminder_offsets

    if v is None:
        return None
    if not isinstance(v, list) or not all(
        isinstance(i, int) and not isinstance(i, bool) for i in v
    ):
        raise ValueError
    return _validate_reminder_offsets(v)


def _zone(v):
    if v is None:
        return None
    if not isinstance(v, str) or len(v) > 100 or zone_named(v) is None:
        raise ValueError
    return v


def _instructions(v):
    return clean_instructions(_text(MAX_INSTRUCTIONS_CHARS)(v))


def _keep_voice(raw: dict, out: dict) -> None:
    """A file from before #1869 has a Voice, which nothing read: what was typed
    there becomes the instructions, as it did for the campaigns here."""
    voice = raw.get("narrative_style")
    if isinstance(voice, str) and len(voice) <= 200 and voice.strip():
        out["summary_instructions"] = from_voice(voice)


def _keeper(raw: dict, out: dict):
    """``keep(name, convert)``: a value of ``raw`` that reads, into ``out``."""

    def keep(name, convert):
        if name not in raw:
            return
        try:
            value = convert(raw[name])
        except (ValueError, TypeError, KeyError, OSError):
            # KeyError: a zone this server does not know; OSError: its data.
            return
        out[name] = value

    return keep


def read_plain_settings(raw: Any) -> dict:
    """The settings every export carries on the campaign itself, as columns.

    By the rule :func:`read_settings` has: a value that is not what its column
    takes is left out, so an import never stores one that a later page or
    scheduled job cannot read (#1654).
    """
    from app.models.campaign import MEDIA_ADD_MODES
    from app.schemas.campaign import _validate_vote_notification_mode

    out: dict = {}
    if not isinstance(raw, dict):
        return out
    keep = _keeper(raw, out)
    # However long: an older file's own words are kept whole.
    keep("game_system", _text(None))
    keep("description", _text(None))
    keep("timezone", _zone)
    keep("reminder_offsets_minutes", _offsets)
    keep("vote_notification_mode", _validate_vote_notification_mode)
    keep("vote_auto_close_hours", _whole(1, 24 * 365, nullable=True))
    _keep_voice(raw, out)
    # What a new campaign made from this one does not take, so they are here
    # and not in ``setup_settings`` (#1653).
    keep("is_one_shot", _flag)
    keep("join_requires_approval", _flag)
    keep("media_add_mode", _choice(MEDIA_ADD_MODES))
    return out


async def read_settings(db: AsyncSession, raw: Any) -> dict:
    """A file's ``campaign.setup_settings`` as columns for a new campaign.

    Read like any file: a name this server does not copy is ignored, and a
    value that is not what its column takes is dropped, leaving the column's
    own default, never an error. Retention is brought under this server's cap
    (``campaign_service._clamp_copied_retention``), as a template's is.
    """
    from app.models.campaign import (
        ADVANCEMENT_MODES,
        DEFAULT_SCHEDULING_MODES,
        WIKI_EDIT_MODES,
        AttendanceAutofillMode,
    )
    from app.schemas.campaign import (
        _validate_audio_retention_mode,
        _validate_transcript_retention_mode,
        _validate_transcription_language,
        _validate_vote_notification_mode,
    )
    from app.services import campaign_service

    if not isinstance(raw, dict):
        return {}
    out: dict = {}

    keep = _keeper(raw, out)

    keep("timezone", _zone)
    keep("reminder_offsets_minutes", _offsets)
    keep(
        "default_scheduling_mode",
        lambda v: None if v is None else _choice(DEFAULT_SCHEDULING_MODES)(v),
    )
    keep("vote_notification_mode", _validate_vote_notification_mode)
    keep("vote_auto_close_hours", _whole(1, 24 * 365, nullable=True))
    keep("quorum_min_players", _whole(1, 1000, nullable=True))
    for name in (
        "recap_in_reminder",
        "recap_email_enabled",
        "journal_entry_enabled",
        "players_can_add_loot",
        "highlights_in_discord",
        "recording_chime",
    ):
        keep(name, _flag)
    _keep_voice(raw, out)
    keep("summary_length", _choice(SUMMARY_LENGTHS))
    keep("summary_instructions", _instructions)
    keep("transcription_language", _validate_transcription_language)
    keep("highlights_max_quotes", _whole(0, 20))
    keep("attendance_autofill", lambda v: AttendanceAutofillMode(v))
    keep("audio_retention_mode", _validate_audio_retention_mode)
    keep("audio_retention_days", _whole(1, MAX_RETENTION_DAYS, nullable=True))
    keep("transcript_retention_mode", _validate_transcript_retention_mode)
    keep("transcript_retention_months", _whole(1, MAX_RETENTION_MONTHS, nullable=True))
    keep("recording_start_window_minutes", _whole(0, 1440))
    keep("wiki_edit_mode", _choice(WIKI_EDIT_MODES))
    keep("advancement", _choice(ADVANCEMENT_MODES))
    keep("sheet_options", _sheet_options)
    await campaign_service._clamp_copied_retention(db, out)
    return out


# ── Links and references in a page's text ────────────────────────────────────


def _names_of(page: dict) -> set[str]:
    """Every name a link could use for *page*: its title, the title without a
    trailing "(kind)", and its aliases (the matching ``wiki_links`` does)."""
    names = {wiki_links.key(page.get("title"))}
    bare = wiki_links.bare_name(page.get("title"))
    if bare:
        names.add(wiki_links.key(bare))
    for alias in page.get("aliases") or []:
        if isinstance(alias, dict) and alias.get("alias"):
            names.add(wiki_links.key(alias["alias"]))
    names.discard("")
    return names


def delink(text: str | None, copied: set[str], elsewhere: set[str]) -> str | None:
    """*text* with every link to a page that was not copied turned into the
    words a reader would have seen, and every reference to a session, thread
    or post turned into words.

    *copied* is the names of the pages going to the new campaign; *elsewhere*
    the names of every other page of the old one. A link whose name is in
    *elsewhere* and not in *copied* means a page that stays behind, and is
    plain text. A name in neither is a wanted link already (it pointed at no
    page there either) and is left as the GM wrote it. A name in both is a page
    that is coming, and is left alone.

    ``[[Odile Marsh|the surveyor]]`` becomes ``the surveyor``; ``[[Odile
    Marsh]]`` and ``[[Odile Marsh#Wants]]`` become ``Odile Marsh``; an embed
    (``![[...]]``) becomes nothing. Fenced code, inline code and ``:::``
    marker lines are read as ``wiki_links`` reads them: a ``[[`` there is not
    a link. The text is otherwise returned exactly, blocks and all.
    """
    if not text or ("[[" not in text and "[^" not in text):
        return text
    lines = wiki_text.normalise(text).split("\n")
    fenced = wiki_text._fenced(lines)
    out: list[str] = []
    for i, line in enumerate(lines):
        if fenced[i] or wiki_text.is_marker(line) or "[" not in line:
            out.append(line)
            continue
        footnote = wiki_links.footnote(line)
        if footnote:
            out.append(wiki_links.moved_footnote(footnote, {}) or line)
            continue
        parts: list[str] = []
        at = 0
        changed = False
        for m in wiki_links._links_in(line):
            target, _, shown = m.group(2).partition("|")
            title = target.partition("#")[0].strip()
            name = wiki_links.key(title)
            if not title or name in copied or name not in elsewhere:
                continue
            parts.append(line[at : m.start()])
            at = m.end()
            changed = True
            if m.group(1) == "!":
                # One space where the picture was, not the two around it. The
                # rest of the line, and its indent, stay (#1657).
                if not "".join(parts).strip(" \t") or parts[-1][-1:] in (" ", "\t"):
                    while line[at : at + 1] in (" ", "\t"):
                        at += 1
                continue
            parts.append(shown.strip() or title)
        if changed:
            parts.append(line[at:])
            line = "".join(parts)
        out.append(line)
    return "\n".join(out)


# ── The reduction ────────────────────────────────────────────────────────────


def _walk_dicts(value: Any):
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _walk_dicts(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_dicts(item)


def reduce(
    data: dict,
    *,
    options: SetupOptions,
    lore_key: dict[uuid.UUID, str],
    source_name: str,
    campaign_settings: dict,
    sheet_definitions: list[dict],
) -> dict:
    """The setup file's ``data.json``, built from the full export's.

    *data* is the full export (the page objects in it are edited in place, so
    the files they hold keep naming them: ``retained_holders`` is how the
    caller finds which files to carry). *lore_key* maps page ids to the keys
    the export gave them.
    """
    chosen_keys = {lore_key[i] for i in options.page_ids if i in lore_key}
    live = [p for p in data.get("lore_entries", []) if isinstance(p, dict)]
    pages = [p for p in live if p.get("key") in chosen_keys]

    copied_names: set[str] = set()
    elsewhere_names: set[str] = set()
    for page in live:
        names = _names_of(page)
        elsewhere_names |= names
        if page.get("key") in chosen_keys:
            copied_names |= names

    def words(text):
        return delink(text, copied_names, elsewhere_names)

    for page in pages:
        _cleanse_page(page, chosen_keys, words)

    kept_relationships = [
        {**r, "start_session_key": None, "end_session_key": None}
        for r in data.get("lore_relationships", [])
        if r.get("from_key") in chosen_keys and r.get("to_key") in chosen_keys
    ]

    atlas = _cleanse_atlas(data.get("atlas"), chosen_keys) if options.maps else None

    wiki = data.get("wiki") or {}
    campaign = dict(data.get("campaign") or {})
    if options.name:
        campaign["name"] = options.name
    campaign["setup_settings"] = campaign_settings
    # How the old campaign was run, not how it was set up.
    for name in ("is_one_shot", "join_requires_approval", "media_add_mode"):
        campaign.pop(name, None)
    # A copy is a new campaign: its name is asked for, and the old one's
    # description is kept only as the GM's starting text.
    used = {
        (p.get("sheet") or {}).get("definition", {}).get("key")
        for p in pages
        if isinstance(p.get("sheet"), dict)
    }
    definitions = [d for d in sheet_definitions if d.get("key") in used]

    out: dict = {
        "schema_version": data["schema_version"],
        "exported_at": data["exported_at"],
        "setup_only": True,
        "setup": {"copied_from": source_name},
        "campaign": campaign,
        "members": [],
        "world_calendar": data.get("world_calendar"),
        "sessions": [],
        "milestones": [],
        "lore_entries": pages,
        "lore_relationships": kept_relationships,
        "npcs": [],
        "wiki": {
            "edit_mode": wiki.get("edit_mode"),
            "templates": wiki.get("templates") or [],
            "reputation_levels": wiki.get("reputation_levels"),
            "name_targets": [
                t
                for t in wiki.get("name_targets", [])
                if t.get("entry_key") in chosen_keys
            ],
        },
        "wiki_bin": {"audience": {"kind": "gm"}, "pages": []},
        "sheet_definitions": definitions,
        "parties": [],
        "loot_entries": [],
        "xp_awards": [],
        "gold_entries": [],
        "table_rules": data.get("table_rules", []) if options.include_safety else [],
        # The GMs wrote them to use again (#1858).
        "random_tables": data.get("random_tables", []),
        "discussions": [],
    }
    if atlas is not None:
        out["atlas"] = atlas
    return out


def retained_holders(setup_data: dict) -> set[int]:
    """The ``id()`` of every object in a setup file: the files whose holder is
    one of them are the ones to carry."""
    return {id(d) for d in _walk_dicts(setup_data)}


def _cleanse_page(page: dict, chosen: set[str], words) -> None:
    """Edit one copied page's object into what a setup file carries."""
    kind = page.get("entry_type")
    page["deleted_at"] = None
    page["deleted_by_member_key"] = None
    page["body"] = words(page.get("body"))
    page["summary"] = words(page.get("summary"))
    page["gm_notes"] = None
    page["player_private_notes"] = None
    # Learned in, appearances: gone. Aliases keep their words, not their span.
    page["session_appearances"] = []
    page["aliases"] = [
        # A former name's audience named the old campaign's people (#1377):
        # it starts again as the GMs' only.
        {**a, "start_session_key": None, "end_session_key": None, "audience": None}
        for a in page.get("aliases") or []
        if isinstance(a, dict)
    ]
    # People: the page's owners are members of the old campaign.
    page["owners"] = []
    fields = []
    for f in page.get("sidebar_fields") or []:
        related = f.get("related_entry_key")
        fields.append(
            {
                **f,
                "value": words(f.get("value")),
                "related_entry_key": related if related in chosen else None,
                "start_session_key": None,
                "end_session_key": None,
            }
        )
    page["sidebar_fields"] = fields
    events = []
    for e in page.get("timeline_events") or []:
        related = e.get("related_entry_key")
        events.append(
            {
                **e,
                "details": words(e.get("details")),
                "related_entry_key": related if related in chosen else None,
                "session_key": None,
                "milestone_key": None,
                "start_session_key": None,
                "end_session_key": None,
                # world_date and named_age stay: the world's history (#126).
            }
        )
    page["timeline_events"] = events

    quest = page.get("quest")
    if isinstance(quest, dict):
        giver = quest.get("giver_lore_key")
        page["quest"] = {
            **quest,
            "status": QUEST_NOT_STARTED,
            "giver_lore_key": giver if giver in chosen else None,
            "started_session_key": None,
            "ended_session_key": None,
            "arc_key": None,
            "posted_by": None,
            "objectives": [
                {**o, "done_session_key": None} for o in quest.get("objectives") or []
            ],
        }

    sheet = page.get("sheet")
    if kind in NO_SHEET_KINDS:
        page["sheet"] = None
        page["stats"] = None
    elif isinstance(sheet, dict):
        page["sheet"] = {
            **sheet,
            "rolls_log": [],
            "entries": [
                {**e, "added_by_member_key": None}
                for e in sheet.get("entries") or []
                if isinstance(e, dict)
            ],
            "source_ref": sheet.get("source_ref"),
        }


def _cleanse_atlas(atlas: Any, chosen: set[str]) -> dict | None:
    """The atlas as a setup file carries it: the pictures, the regions and the
    markers, without the trail (where the party has been), and with no marker
    marked as revealed. A marker that named a page that was not copied names
    none."""
    if not isinstance(atlas, dict):
        return None
    out = dict(atlas)
    out["trail"] = []
    # A page that shows a map keeps it only if the page was copied.
    out["page_maps"] = {
        k: v for k, v in (atlas.get("page_maps") or {}).items() if k in chosen
    }
    out["markers"] = [
        {
            **m,
            "lore_key": m.get("lore_key") if m.get("lore_key") in chosen else None,
            "org_lore_key": m.get("org_lore_key")
            if m.get("org_lore_key") in chosen
            else None,
            "revealed_at": None,
        }
        for m in atlas.get("markers", [])
    ]
    return out


def readme(
    source_name: str, page_count: int, maps: bool, include_safety: bool
) -> list[str]:
    """The README of a setup file."""
    lines = [
        f"# {source_name} (setup)",
        "",
        README_NOTE,
        "",
        "It holds the settings, the calendar and the wiki's page templates and "
        f"reputation levels, {page_count} wiki page(s)"
        + (", the maps" if maps else "")
        + (", and the table's lines and veils" if include_safety else "")
        + ".",
        "",
        "It holds no sessions, recordings, transcripts, summaries, people, "
        "notes, discussions, loot, characters or Discord link.",
    ]
    return lines
