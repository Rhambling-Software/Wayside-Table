"""A campaign as one file: everything the person asking may have.

Part of what was one file, ``campaigns.py`` (#1669). Mounted under
``/api/campaigns`` with the others.
"""

import asyncio
from datetime import datetime, timezone
import re
import uuid
import zipfile

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_gm
from app.database import get_db
from app.models.user import User
from app.retention import readable_transcript
from app.services import (
    prep_lists_service,
    settings_service,
    setup_archive,
    wiki_audience,
    wiki_settings_service,
)
from app.services.session_label import display_title


router = APIRouter()


# ── Campaign export ─────────────────────────────────────────────────────────────

# 11 (D97): a session's notes carry their audience — ``mine``, ``table`` or
# ``gm`` — in ``visibility``, and the session has no ``session_notes`` any more;
# its text is the ``table`` note. An older Wayside Table would read the new values
# as private notes, so the version says so rather than letting it guess. The
# import still takes 2–10's private/public notes and ``session_notes``.
#
# 12 (#121): ``table_rules``, the campaign's lines and veils. Additive — an
# older Wayside Table ignores the key — but it is bumped so an archive says it
# carries them. Nothing waiting in the anonymous queue is ever exported.
#
# 13 (#654, lane 7): ``discussions``, the campaign's threads and posts with
# their audiences and canon references. Additive; an import narrows every
# audience but the table's and the party's to the GMs, since nobody it names
# has an account in the new campaign.
#
# 14 (lane 8, #734): a wiki page's ``body`` holds its GM notes and private
# notes as blocks (``:::gm``, ``:::for``), ``gm_notes`` and
# ``player_private_notes`` are empty, and each page carries its ``audience``.
# Not additive: an older Wayside Table would show the blocks to everyone as
# text, so it must refuse the archive. The import still takes 2–13's notes,
# and escapes their bodies' ``:::`` lines so nothing old becomes a block.
#
# 15 (#830): ``story_arcs``, ``prep`` (each session's sheet, its beats and its
# items) and ``shelf`` (scenes, pins, cards and reveals). Additive — an older
# Wayside Table ignores the keys — and each section says it is the GMs'. A
# reveal carries the audience it was shown to and whether it was taken back;
# nothing of Discord's, and no Workbench run. See ``prep_shelf_archive``.
#
# 16 (#1009, D262): ``wiki_bin``, the wiki pages in the bin, each with the
# time it was binned; an import puts them straight back in the bin. Not
# additive: 15 said "nothing in the bin is in the file", and keys all over
# the file now name pages that only this section holds. See ``archive_bin``.
#
# 17 (#991): a page carries its ``quest`` (the quest's details and objectives)
# and its ``sheet`` (the character sheet or stat block, with the definition it
# was made under by name), each on the page's own object, so both go into the
# bin with a binned page. ``sheet_definitions`` lists the definitions the
# sheets use, a story arc has a ``key``, and the campaign says which game
# system it is linked to and how its characters level. A sheet's printed block
# (``stats``) names the people a line is for by member key, where 16 wrote the
# old server's account ids. An older Wayside Table would show nothing wider for
# any of it, but it would bring the pages in without their quests and sheets
# and say nothing, so the version says the file carries them and an older
# one refuses it. See ``quest_archive`` and ``sheet_archive``.
#
# 18 (#991 part 2, D273): the files. A page carries its ``attachments``, each
# with the archive entry that holds it (``media/files/``, or
# ``media/bin/files/`` for a page in the bin), and ``atlas`` holds the map:
# atlases, maps, markers, links and the parties' trails, with each map's
# original image under ``media/maps/``. Tiles do not travel. A file that would
# take the archive past this server's import limit is left out: its object
# keeps its place with no path and ``left_out`` (``image_left_out`` for a
# picture), and the README lists it. An older Wayside Table would bring the
# pages in without their files and the campaign without its map and say
# nothing, so the version says the file carries them and an older one refuses
# it. See ``files_archive`` and ``atlas_archive``.
#
# 19 (#1070): a rule keeps its link to its rules pack. A shelf card, a pin and
# a prep item of a rule carry ``rule_ref``, and a page made from a pack's
# record carries ``based_on_rule``: the pack by its key and the record by its
# kind and slug, never an id. An import makes the link again where this
# server has the pack and the record, and says how many it made. An older
# Wayside Table would bring every one of them in standing alone and say
# nothing, so the version says the file carries them and an older one refuses
# it. See ``rules_archive``.
#
# 20 (#1095): a sheet holds no id of a pack or a record. A row from content,
# a condition, a choice made from content and what creation and a level-up
# kept each carry ``rule_ref`` where the two ids were, in the same words as
# 19's. Not additive: an older Wayside Table would store a row with no ids and
# no link and say nothing, where this one links it. See ``sheet_archive``.
#
# 21 (#126): the in-world calendar. ``world_calendar`` (name, source and the
# definition) at the top level; on each session ``world_start``,
# ``world_span_amount``, ``world_span_unit`` and ``world_past_midnight``; on
# each wiki timeline event ``world_date`` and ``named_age``. No sort number
# travels: an import works them out from the calendar it carries. Not
# additive: an older Wayside Table would import the campaign with no calendar and
# no dates and say nothing, so the version says the file carries them and an
# older one refuses it.
#
# Still 21, additively (#1491, Q286): each session's ``summary_versions`` and
# ``transcript_versions``, every version oldest first (``text``, ``source``,
# ``created_at``, ``author_member_key``). An older Wayside Table ignores them and
# imports the texts showing, as it always did. A version that is the text
# showing carries ``current: true`` in place of ``text`` (#1652), which an older
# Wayside Table leaves unread: it records the text showing itself.
#
# Still 21, additively (#1653): ``campaign.setup_settings`` (every setting a
# copy takes; a setup file always had it), ``is_one_shot``,
# ``join_requires_approval`` and ``media_add_mode``; on a loot entry
# ``holder_kind``, ``holder_entry_key``, ``holder_character``, ``party_key``
# and ``entry_key``; on a gold entry ``party_key`` and ``character``. An older
# Wayside Table ignores them and imports what it always did.
EXPORT_SCHEMA_VERSION = "21"


def _safe_filename(text: str, max_len: int = 60) -> str:
    """Sanitise a string for use as a filename component."""
    text = re.sub(r"[^\w\s\-]", "", text, flags=re.UNICODE).strip()
    text = re.sub(r"[\s]+", "_", text)
    return text[:max_len] or "untitled"


def _entry_namer():
    """A namer for one archive's Markdown files: the name asked for, or that
    name with a number when another file has it (#1652). Two pages may share a
    title, and two titles may differ only in what a filename cannot hold. Case
    is no difference, as it is none on the disks most of these are unpacked on.
    """
    taken: set[str] = set()

    def name(stem: str) -> str:
        candidate, n = stem, 1
        while candidate.casefold() in taken:
            n += 1
            candidate = f"{stem}_{n}"
        taken.add(candidate.casefold())
        return f"{candidate}.md"

    return name


def _iso(dt) -> str | None:
    return dt.isoformat() if dt is not None else None


def _export_kind(row, main_party: uuid.UUID | None) -> str:
    """A row's audience kind as an export writes it: a party other than the
    main one is the GMs' (lane 8 PR 3, D168)."""
    kind = row.audience_kind
    party_id = getattr(row, "audience_party_id", None)
    if kind == "party" and party_id is not None and party_id != main_party:
        return "gm"
    return kind


def _export_item_kind(audience: dict, main_party: uuid.UUID | None) -> str:
    """The same for an audience kept as a fact's is."""
    kind, party_id = audience.get("kind"), audience.get("party_id")
    if kind == "party" and party_id and str(party_id) != str(main_party):
        return "gm"
    return str(kind or "gm")


@router.get("/{campaign_id}/export")
async def export_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> StreamingResponse:
    """Download a zip archive of all campaign data (GM only).

    The body is :func:`build_campaign_export`, which the setup flavour (#125,
    ``POST /{campaign_id}/setup-file``) and the clone job share.
    """
    from app.services import archive_zip

    spool, size, filename = await build_campaign_export(db, campaign_id)
    # The response closes the file when it has been sent, or has failed.
    return archive_zip.SpoolResponse(spool, size, filename=filename)


async def build_campaign_export(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    setup: setup_archive.SetupOptions | None = None,
):
    """Build the export zip of a campaign: ``(spool file, its length, a name)``.

    The caller owns the spool and closes it (closing removes it).

    With *setup*, the **setup flavour** (#125): the same ``data.json`` cut down
    to the settings, the calendar, the chosen wiki pages and (if asked) the maps
    (``setup_archive.reduce``), marked ``"setup_only": true``, with a README that
    says so and none of the Markdown a person reads. Nothing in it comes from a
    session, a person or the GMs' prep.

    Full-export description:

    Built in a temp file and streamed from it, with its length
    (``archive_zip``, #991 part 2).

    The archive contains:
    - data.json  — everything the import endpoint restores, the GMs' prep,
      story arcs and shelf included (``prep_shelf_archive``), the wiki's
      bin (``wiki_bin``), and each page's quest details and sheet
      (``quest_archive``, ``sheet_archive``)
    - README.md  — human-readable campaign overview
    - sessions/  — one Markdown file per non-cancelled session
    - wiki/      — one Markdown file per approved lore entry
    - npcs.md    — NPC roster
    - milestones.md
    - members.md
    - media/     — each page's picture and attachments, and each map's
      original image (``files_archive``, ``atlas_archive``). A file that
      would take the archive past this server's import limit is left out,
      and the README lists it with its page or its map.

    Nothing in a bin is in any of them (#990): a soft-deleted row, and what
    hangs off it, stays behind. The one exception is a wiki page (#1009,
    D262): it travels in ``data.json`` only, with the time it was binned, and
    an import puts it back in the bin. It is in none of the files a person
    reads. ``archive_bin`` has the rule, table by table.
    """
    from sqlalchemy import select as sel
    from app.models.campaign import Campaign, CampaignMember
    from app.models.session import Session
    from app.models.session_note import SessionNote
    from app.models.session_attendance import SessionAttendance
    from app.models.milestone import Milestone
    from app.models.lore_entry import (
        LoreEntry,
        LoreEntryAlias,
        LoreEntryOwner,
        LoreNameTarget,
        LoreRelationship,
        LoreSessionAppearance,
    )
    from app.models.npc import NPC, NPCAppearance
    from app.models.campaign_storyline import CampaignStoryline
    from app.models.loot import GoldLedgerEntry, LootEntry, XpAward
    from app.models.user import User as UserModel
    from app.models.game_system import GameSystem
    from app.services import (
        archive_zip,
        atlas_archive,
        discussion_archive,
        files_archive,
        party_archive,
        prep_shelf_archive,
        rules_archive,
        quest_archive,
        safety_service,
        sheet_archive,
        versions_archive,
    )
    from app.services.image_service import get_entry_image_path

    campaign = await db.scalar(sel(Campaign).where(Campaign.id == campaign_id))
    if campaign is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that campaign. Check the link and try again.",
        )

    # ── Fetch all data ────────────────────────────────────────────────────────

    sessions = list(
        (
            await db.execute(
                sel(Session)
                .where(Session.campaign_id == campaign_id)
                .order_by(Session.confirmed_time.nulls_last(), Session.created_at)
            )
        )
        .scalars()
        .all()
    )
    all_session_ids = [s.id for s in sessions]
    # Stable string keys for cross-referencing within the export (index-based).
    session_key: dict[uuid.UUID, str] = {s.id: str(i) for i, s in enumerate(sessions)}

    notes_by_session: dict[uuid.UUID, list[SessionNote]] = {}
    attendance_by_session: dict[uuid.UUID, list] = {}
    if all_session_ids:
        for note in (
            (
                await db.execute(
                    sel(SessionNote)
                    .join(Session, Session.id == SessionNote.session_id)
                    .where(Session.campaign_id == campaign_id)
                    .order_by(SessionNote.created_at, SessionNote.id)
                )
            )
            .scalars()
            .all()
        ):
            notes_by_session.setdefault(note.session_id, []).append(note)
        for att in (
            (
                await db.execute(
                    sel(SessionAttendance)
                    .join(Session, Session.id == SessionAttendance.session_id)
                    .where(Session.campaign_id == campaign_id)
                    .order_by(SessionAttendance.noted_at, SessionAttendance.id)
                )
            )
            .scalars()
            .all()
        ):
            attendance_by_session.setdefault(att.session_id, []).append(att)

    # Every version of both texts (Q286, #1491), oldest first, so a moved
    # campaign keeps the history its GMs can put back. Authors travel as member
    # keys; ``restored_from_id`` does not (an id means nothing elsewhere).
    from app.models.session_summary_version import (
        SessionSummaryVersion as _SummaryVersion,
    )
    from app.models.session_transcript_version import (
        SessionTranscriptVersion as _TranscriptVersion,
    )

    summary_versions_by_session: dict[uuid.UUID, list] = {}
    transcript_versions_by_session: dict[uuid.UUID, list] = {}
    if all_session_ids:
        for model, into in (
            (_SummaryVersion, summary_versions_by_session),
            (_TranscriptVersion, transcript_versions_by_session),
        ):
            for version in (
                await db.scalars(
                    sel(model)
                    .join(Session, Session.id == model.session_id)
                    .where(Session.campaign_id == campaign_id)
                    .order_by(model.created_at, model.id)
                )
            ).all():
                into.setdefault(version.session_id, []).append(version)

    # Each session's line of the night (#1191), by what it says: a highlight's
    # id means nothing on another server. Only the stored pick; a vote not yet
    # closed has none.
    from app.models.session_highlight import SessionHighlight as _Highlight

    line_by_session: dict[uuid.UUID, dict] = {}
    if all_session_ids:
        for sess_id, h in (
            await db.execute(
                sel(Session.id, _Highlight)
                .join(_Highlight, _Highlight.id == Session.best_highlight_id)
                .where(Session.campaign_id == campaign_id)
            )
        ).all():
            line_by_session[sess_id] = {
                "kind": h.kind.value,
                "speaker": h.speaker,
                "text": h.text,
                "timestamp_ref": h.timestamp_ref,
            }

    milestones = list(
        (
            await db.execute(
                sel(Milestone)
                .where(Milestone.campaign_id == campaign_id)
                .order_by(Milestone.milestone_date.nulls_last(), Milestone.created_at)
            )
        )
        .scalars()
        .all()
    )
    milestone_key: dict[uuid.UUID, str] = {
        m.id: str(i) for i, m in enumerate(milestones)
    }

    lore_entries = list(
        (
            await db.execute(
                sel(LoreEntry)
                .where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.proposed_by_bot == False,  # noqa: E712
                    # The live pages: the only ones in ``lore_entries``, in
                    # ``wiki/*.md`` and in the counts. See ``archive_bin``.
                    LoreEntry.deleted_at.is_(None),
                )
                .order_by(LoreEntry.entry_type, LoreEntry.title)
            )
        )
        .scalars()
        .all()
    )
    # The pages in the bin (#1009, D262). They travel, in ``wiki_bin`` and in
    # nothing a person reads, and an import puts them back in the bin with
    # the time they went in. A proposal a GM threw away is not a page, and
    # stays behind as every proposal does.
    binned_pages = list(
        (
            await db.execute(
                sel(LoreEntry)
                .where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.proposed_by_bot == False,  # noqa: E712
                    LoreEntry.deleted_at.is_not(None),
                )
                .order_by(LoreEntry.deleted_at, LoreEntry.id)
            )
        )
        .scalars()
        .all()
    )
    # Live pages first, so their keys are what they always were. What hangs
    # off a page (below, and in ``discussion_archive`` and
    # ``prep_shelf_archive``) is keyed on both, as it is in the campaign.
    all_pages = [*lore_entries, *binned_pages]
    # The rules-pack record each page was made from (v19, #1070), named the
    # way another server can find it. See ``rules_archive``.
    page_rule_refs = await rules_archive.refs_out(
        db, [e.source_reference_entry_id for e in all_pages]
    )
    lore_key: dict[uuid.UUID, str] = {e.id: str(i) for i, e in enumerate(all_pages)}
    # What is in the bin and does not travel (a binned proposal), for the
    # rows that would otherwise carry a copy of one: a wiki card's snapshot
    # is its page's title, text and stat block.
    binned_lore_ids: set[uuid.UUID] = set(
        (
            await db.execute(
                sel(LoreEntry.id).where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.deleted_at.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    ) - set(lore_key)

    lore_ids = [e.id for e in all_pages]
    relationships: list[LoreRelationship] = []
    lore_owners: dict[uuid.UUID, list[dict]] = {}
    from app.models.party import Party as _Party

    main_party = await db.scalar(
        sel(_Party.id).where(_Party.campaign_id == campaign_id, _Party.is_main)
    )
    lore_aliases: dict[uuid.UUID, list[dict]] = {}
    lore_appearances: dict[uuid.UUID, list[str]] = {}  # lore_id → [session_key]
    if lore_ids:
        relationships = list(
            (
                await db.execute(
                    sel(LoreRelationship)
                    .join(LoreEntry, LoreEntry.id == LoreRelationship.from_entry_id)
                    .where(
                        LoreRelationship.campaign_id == campaign_id,
                        # ``all_pages``, as a join: a list of their ids would
                        # carry an argument a page (#1113).
                        LoreEntry.campaign_id == campaign_id,
                        LoreEntry.proposed_by_bot == False,  # noqa: E712
                        LoreRelationship.proposed_by_bot == False,  # noqa: E712
                    )
                    .order_by(LoreRelationship.created_at, LoreRelationship.id)
                )
            )
            .scalars()
            .all()
        )
        for app_ in (
            (
                await db.execute(
                    sel(LoreSessionAppearance)
                    .join(
                        LoreEntry, LoreEntry.id == LoreSessionAppearance.lore_entry_id
                    )
                    .where(
                        LoreEntry.campaign_id == campaign_id,
                        LoreEntry.proposed_by_bot == False,  # noqa: E712
                    )
                    .order_by(
                        LoreSessionAppearance.created_at,
                        LoreSessionAppearance.lore_entry_id,
                        LoreSessionAppearance.session_id,
                    )
                )
            )
            .scalars()
            .all()
        ):
            sk = session_key.get(app_.session_id)
            if sk is not None:
                lore_appearances.setdefault(app_.lore_entry_id, []).append(sk)
        for owner in (
            (
                await db.execute(
                    sel(LoreEntryOwner)
                    .join(LoreEntry, LoreEntry.id == LoreEntryOwner.lore_entry_id)
                    .where(
                        LoreEntry.campaign_id == campaign_id,
                        LoreEntry.proposed_by_bot == False,  # noqa: E712
                    )
                    .order_by(
                        LoreEntryOwner.created_at,
                        LoreEntryOwner.lore_entry_id,
                        LoreEntryOwner.user_id,
                        LoreEntryOwner.owner_role,
                    )
                )
            )
            .scalars()
            .all()
        ):
            lore_owners.setdefault(owner.lore_entry_id, []).append(
                {
                    "user_id": owner.user_id,
                    "owner_role": owner.owner_role.value
                    if hasattr(owner.owner_role, "value")
                    else str(owner.owner_role),
                }
            )
        for alias in (
            (
                await db.execute(
                    sel(LoreEntryAlias)
                    .join(LoreEntry, LoreEntry.id == LoreEntryAlias.lore_entry_id)
                    .where(
                        LoreEntry.campaign_id == campaign_id,
                        LoreEntry.proposed_by_bot == False,  # noqa: E712
                    )
                    .order_by(LoreEntryAlias.created_at, LoreEntryAlias.id)
                )
            )
            .scalars()
            .all()
        ):
            lore_aliases.setdefault(alias.lore_entry_id, []).append(
                {
                    "alias": alias.alias,
                    "kind": alias.kind,
                    # Never who: an account's id means nobody, or the wrong
                    # person, in another campaign (#1657).
                    "audience": {"kind": _export_item_kind(alias.audience, main_party)}
                    if alias.audience
                    else None,
                    "start_session_key": session_key.get(alias.start_session_id)
                    if alias.start_session_id
                    else None,
                    "end_session_key": session_key.get(alias.end_session_id)
                    if alias.end_session_id
                    else None,
                }
            )

    npcs = list(
        (
            await db.execute(
                sel(NPC).where(NPC.campaign_id == campaign_id).order_by(NPC.name)
            )
        )
        .scalars()
        .all()
    )
    npc_key: dict[uuid.UUID, str] = {n.id: str(i) for i, n in enumerate(npcs)}
    npc_ids = [n.id for n in npcs]
    npc_appearances: dict[uuid.UUID, list[str]] = {}  # npc_id → [session_key]
    if npc_ids:
        for app_ in (
            (
                await db.execute(
                    sel(NPCAppearance)
                    .join(NPC, NPC.id == NPCAppearance.npc_id)
                    .where(NPC.campaign_id == campaign_id)
                    .order_by(
                        NPCAppearance.created_at,
                        NPCAppearance.npc_id,
                        NPCAppearance.session_id,
                    )
                )
            )
            .scalars()
            .all()
        ):
            sk = session_key.get(app_.session_id)
            if sk is not None:
                npc_appearances.setdefault(app_.npc_id, []).append(sk)

    storyline = await db.scalar(
        sel(CampaignStoryline).where(CampaignStoryline.campaign_id == campaign_id)
    )

    # ── Loot ledger, XP, gold (#112) ──────────────────────────────────────────
    # A party other than the main one goes out as the GMs' (lane 8 PR 3):
    # "party" in the file means the main one (D168), and it must never widen.

    loot_entries_data = list(
        (
            await db.execute(
                sel(LootEntry)
                .where(
                    LootEntry.campaign_id == campaign_id,
                    LootEntry.deleted_at.is_(None),
                )
                .order_by(LootEntry.created_at)
            )
        )
        .scalars()
        .all()
    )
    xp_awards_data = list(
        (
            await db.execute(
                sel(XpAward)
                .where(
                    XpAward.campaign_id == campaign_id,
                    XpAward.deleted_at.is_(None),
                )
                .order_by(XpAward.created_at)
            )
        )
        .scalars()
        .all()
    )
    gold_entries_data = list(
        (
            await db.execute(
                sel(GoldLedgerEntry)
                .where(
                    GoldLedgerEntry.campaign_id == campaign_id,
                    GoldLedgerEntry.deleted_at.is_(None),
                )
                .order_by(GoldLedgerEntry.created_at)
            )
        )
        .scalars()
        .all()
    )

    members_rows = list(
        (
            await db.execute(
                sel(CampaignMember, UserModel)
                .join(UserModel, UserModel.id == CampaignMember.user_id)
                .where(CampaignMember.campaign_id == campaign_id)
                .order_by(CampaignMember.role, UserModel.display_name)
            )
        ).all()
    )
    # member key by user_id for attendance cross-referencing
    member_key: dict[uuid.UUID, str] = {
        member.user_id: str(i) for i, (member, _) in enumerate(members_rows)
    }

    # What hangs off a page and is written on the page's own object (v17,
    # #991): a quest's details and a sheet, for the live pages and the binned
    # ones alike. See ``quest_archive`` and ``sheet_archive``.
    arc_key: dict[uuid.UUID, str] = {
        arc.id: str(i)
        for i, arc in enumerate(await prep_shelf_archive.live_arcs(db, campaign_id))
    }
    quests_out, quest_markdown = await quest_archive.export_quests(
        db,
        campaign_id,
        sessions=sessions,
        lore_key=lore_key,
        session_key=session_key,
        member_key=member_key,
        arc_key=arc_key,
    )
    sheets_out, sheet_definitions, sheet_people = await sheet_archive.export_sheets(
        db,
        campaign_id,
        lore_key=lore_key,
        member_key=member_key,
        main_party=main_party,
    )
    # The parties and who was in them (v17, #991): what a sheet's XP is worked
    # out from, so an award below can say which party or character it was
    # for. See ``party_archive``.
    parties_out, party_key, character_out = await party_archive.export_parties(
        db,
        campaign_id,
        lore_key=lore_key,
        session_key=session_key,
        member_key=member_key,
    )
    # The registry system the campaign is linked to (#133), by its key: an
    # id means nothing on another server.
    game_system_key = (
        await db.scalar(
            sel(GameSystem.key).where(GameSystem.id == campaign.game_system_id)
        )
        if campaign.game_system_id is not None
        else None
    )

    # The in-world calendar (v21, #126), written as the GM keeps it.
    from app.services import world_calendar_service

    world_cal = await world_calendar_service.get_calendar(db, campaign_id)

    # ── Build data.json ───────────────────────────────────────────────────────

    data: dict = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "campaign": {
            "name": campaign.name,
            "game_system": campaign.game_system,
            # v17 (#991): the linked system and how characters level (D204).
            # A sheet reads both: which rules a new row is picked from, and
            # whether a level waits on XP.
            "game_system_key": game_system_key,
            "advancement": campaign.advancement,
            # Which D&D 5e rules the game uses (D371). A file without the key
            # (an older export) imports as the 2024 rules.
            "dnd5e_rules": campaign.dnd5e_rules,
            # The pronoun mix for generated people (#1376); null is the default.
            "pronoun_mix": campaign.pronoun_mix,
            "description": campaign.description,
            "timezone": campaign.timezone,
            "reminder_offsets_minutes": campaign.reminder_offsets_minutes,
            # Minutes before a confirmed session the "who hasn't answered"
            # nudge goes (#1158); null is off, and is not the default. A file
            # without the key (an older export) imports with the default.
            "rsvp_nudge_minutes": campaign.rsvp_nudge_minutes,
            "vote_notification_mode": campaign.vote_notification_mode,
            "vote_auto_close_hours": campaign.vote_auto_close_hours,
            "recap_email_enabled": campaign.recap_email_enabled,
            "journal_entry_enabled": campaign.journal_entry_enabled,
            "narrative_style": campaign.narrative_style,
            # Who picks a session's line of the night (#1191): "gm" or "vote".
            # A file without the key (an older export) imports as "gm".
            "line_of_the_night_mode": campaign.line_of_the_night_mode,
            # The bot's chimes (#1502). A file without the key (an older
            # export) imports as on.
            "recording_chime": campaign.recording_chime,
            "is_one_shot": campaign.is_one_shot,
            "join_requires_approval": campaign.join_requires_approval,
            "media_add_mode": campaign.media_add_mode,
            # Every setting a copy takes (#1653): retention, the quorum, the
            # language, the sheet rules. The keys above stay, and win on the way in.
            "setup_settings": setup_archive.settings_of(campaign),
        },
        "members": [
            {
                "key": member_key[member.user_id],
                "display_name": user_obj.effective_display_name,
                "role": member.role.value,
                "character_name": member.character_name,
                "character_pronouns": member.character_pronouns,
                "character_lore_entry_key": lore_key.get(member.character_lore_entry_id)
                if member.character_lore_entry_id
                else None,
                "character_sheet_url": member.character_sheet_url,
                "character_sheet_notes": member.character_sheet_notes,
                # Every character this member runs (#330). The flat
                # character_* keys above stay populated from the active one so
                # a v9 export still restores into an older Wayside Table.
                "characters": [
                    {
                        "name": c.name,
                        "pronouns": c.pronouns,
                        "lore_entry_key": lore_key.get(c.lore_entry_id)
                        if c.lore_entry_id
                        else None,
                        "sheet_url": c.sheet_url,
                        "sheet_notes": c.sheet_notes,
                        # What the transcriber actually writes for this name
                        # (#579). New in v10 — without it an imported campaign
                        # spells the character the way the ASR mishears it,
                        # with nothing to say why (#580).
                        "heard_as": list(c.heard_as or []),
                        "is_active": c.is_active,
                        "position": c.position,
                    }
                    for c in member.characters
                ],
                "joined_at": _iso(member.joined_at),
            }
            for member, user_obj in members_rows
        ],
        "world_calendar": (
            {
                "name": world_cal.name,
                "source": world_cal.source,
                "definition": world_cal.definition,
            }
            if world_cal is not None
            else None
        ),
        "sessions": [
            {
                "key": session_key[s.id],
                # What a page's footnotes call it (#1657), and only that.
                "id": str(s.id),
                # "Session 14" (#760). Kept on import when it is free, so a
                # restored campaign cites its sessions the way the old one did.
                "number": s.number,
                # In the story (v21, #126). Sort numbers are not exported.
                "world_start": s.world_start,
                "world_span_amount": s.world_span_amount,
                "world_span_unit": s.world_span_unit,
                "world_past_midnight": bool(s.world_past_midnight),
                "title": s.title,
                "description": s.description,
                "scheduling_mode": s.scheduling_mode.value,
                "status": s.status.value,
                "confirmed_time": _iso(s.confirmed_time),
                "end_time": _iso(s.end_time),
                "recording_url": s.recording_url,
                # What is in the bin does not travel (#680): a binned
                # transcript is left out, so an import cannot bring back
                # as live what the retention window had already taken.
                "transcript": readable_transcript(s),
                "summary": s.summary,
                "canonical_names": s.canonical_names or [],
                "transcript_updated_at": _iso(s.transcript_updated_at),
                # The retention clock (#791), so a restored campaign's words
                # keep their original age rather than starting again.
                "audio_processed_at": _iso(s.audio_processed_at),
                # A failed run's clock (#798), carried the same way.
                "audio_received_at": _iso(s.audio_received_at),
                "created_at": _iso(s.created_at),
                # The line of the night (#1191): the highlight's own words,
                # or null. Additive; an older file has no such key.
                "line_of_the_night": line_by_session.get(s.id),
                # Every version of the summary and the transcript (Q286,
                # #1491), oldest first. Additive; an older file has neither
                # key. A binned transcript's versions stay with it.
                "summary_versions": versions_archive.as_dicts(
                    summary_versions_by_session.get(s.id, []),
                    s.summary,
                    member_key,
                ),
                "transcript_versions": versions_archive.as_dicts(
                    transcript_versions_by_session.get(s.id, []),
                    readable_transcript(s),
                    member_key,
                )
                if readable_transcript(s) is not None
                else [],
                # D97's audiences (v11). ``author_member_key`` is a ``mine``
                # note's author, or who created a shared one;
                # ``updated_by_member_key`` who saved it last.
                "notes": [
                    {
                        "author_member_key": member_key.get(n.user_id),
                        "updated_by_member_key": member_key.get(n.updated_by_id)
                        if n.updated_by_id
                        else None,
                        "content": n.content,
                        "visibility": n.visibility,
                        "created_at": _iso(n.created_at),
                        "updated_at": _iso(n.updated_at),
                    }
                    for n in notes_by_session.get(s.id, [])
                ],
                "attendance": [
                    {
                        "member_key": member_key.get(a.user_id),
                        "attended": a.attended,
                        "noted_at": _iso(a.noted_at),
                    }
                    for a in attendance_by_session.get(s.id, [])
                    if member_key.get(a.user_id) is not None
                ],
            }
            for s in sessions
        ],
        "milestones": [
            {
                "key": milestone_key[m.id],
                "title": m.title,
                "description": m.description,
                "icon": m.icon,
                "milestone_date": _iso(m.milestone_date),
                "session_key": session_key.get(m.session_id) if m.session_id else None,
                "created_at": _iso(m.created_at),
            }
            for m in milestones
        ],
        "lore_entries": [
            {
                "key": lore_key[e.id],
                # Set on a page in the bin only, and such a page is moved to
                # ``wiki_bin`` below: nothing in ``lore_entries`` has either.
                "deleted_at": _iso(e.deleted_at),
                "deleted_by_member_key": member_key.get(e.deleted_by_id),
                "entry_type": e.entry_type.value,
                "title": e.title,
                "pronouns": e.pronouns,
                # An unidentified item (lane 8 PR 3, IS-122) keeps the name the
                # party knows it by, so an import never shows players its true one.
                "player_title": e.player_title,
                "identified_at": _iso(e.identified_at),
                # The whole text, blocks and all (lane 8): the notes are in it,
                # so the two old keys are empty. An importer that predates
                # blocks would show the blocks as text — to the GM who
                # imports, since the import is theirs to review.
                "body": e.body,
                "gm_notes": None,
                "player_private_notes": None,
                "audience": {"kind": _export_kind(e, main_party)},
                "summary": e.summary,
                "image_url": e.image_url,
                # The infobox (#1279): the caption and the removed facts. The
                # page's map travels in the ``atlas`` section (``page_maps``),
                # where the maps do.
                "image_caption": e.image_caption,
                "facts_dismissed": list(e.facts_dismissed or []),
                # Set below, with the page's other files (``files_archive``).
                "image_asset_path": None,
                "created_at": _iso(e.created_at),
                "updated_at": _iso(e.updated_at),
                "session_appearances": lore_appearances.get(e.id, []),
                "aliases": lore_aliases.get(e.id, []),
                "sidebar_fields": [
                    {
                        "id": field.get("id"),
                        "label": field.get("label"),
                        "value": field.get("value"),
                        "visibility": wiki_audience.legacy_visibility(field),
                        "related_entry_key": lore_key.get(
                            uuid.UUID(field["related_entry_id"])
                        )
                        if field.get("related_entry_id")
                        else None,
                        "start_session_key": session_key.get(
                            uuid.UUID(field["start_session_id"])
                        )
                        if field.get("start_session_id")
                        else None,
                        "end_session_key": session_key.get(
                            uuid.UUID(field["end_session_id"])
                        )
                        if field.get("end_session_id")
                        else None,
                    }
                    for field in (e.sidebar_fields or [])
                    if field.get("label") and field.get("value")
                ],
                "timeline_events": [
                    {
                        "id": event.get("id"),
                        "title": event.get("title"),
                        "details": event.get("details"),
                        "visibility": wiki_audience.legacy_visibility(event),
                        "related_entry_key": lore_key.get(
                            uuid.UUID(event["related_entry_id"])
                        )
                        if event.get("related_entry_id")
                        else None,
                        "session_key": session_key.get(uuid.UUID(event["session_id"]))
                        if event.get("session_id")
                        else None,
                        "milestone_key": milestone_key.get(
                            uuid.UUID(event["milestone_id"])
                        )
                        if event.get("milestone_id")
                        else None,
                        "start_session_key": session_key.get(
                            uuid.UUID(event["start_session_id"])
                        )
                        if event.get("start_session_id")
                        else None,
                        "end_session_key": session_key.get(
                            uuid.UUID(event["end_session_id"])
                        )
                        if event.get("end_session_id")
                        else None,
                        # v21 (#126): when it happened in the world.
                        "world_date": {
                            k: v for k, v in event["world_date"].items() if k != "sort"
                        }
                        if isinstance(event.get("world_date"), dict)
                        else None,
                        "named_age": event.get("named_age")
                        if isinstance(event.get("named_age"), dict)
                        else None,
                    }
                    for event in (e.timeline_events or [])
                    if event.get("title")
                ],
                # #139 structured stat envelope ({system, schema_version, values,
                # visibility}). Exported verbatim — it self-describes its system
                # key + schema version, so import restores it as-is without
                # re-validating against the destination campaign's linked system
                # (a mismatch is handled by the dormant-state stat-block UI).
                # A sheet's printed block (lane 11) is here too, with the
                # people each line is for written by member key (v17).
                "stats": sheet_archive.projection_out(e.stats, **sheet_people),
                # v17 (#991): the page's quest details and its sheet, when it
                # has them. On the page's own object, so they go where it
                # goes: into ``wiki_bin`` with a binned page.
                "quest": quests_out.get(e.id),
                "sheet": sheets_out.get(e.id),
                # v19 (#1070): "Based on Marsh viper", for a page made from
                # a rules pack's record. None for every other page.
                rules_archive.PAGE_REF: page_rule_refs.get(e.source_reference_entry_id),
                "owners": [
                    {
                        "member_key": member_key.get(owner["user_id"]),
                        "owner_role": owner["owner_role"],
                    }
                    for owner in lore_owners.get(e.id, [])
                    if member_key.get(owner["user_id"]) is not None
                ],
            }
            for e in all_pages
        ],
        "lore_relationships": [
            {
                "from_key": lore_key.get(r.from_entry_id),
                "to_key": lore_key.get(r.to_entry_id),
                "relation_label": r.relation_label,
                "inverse_label": r.inverse_label,
                # Lane 8 PR 2a: who sees it (by kind; a chosen one comes back
                # as the GMs', like a page's), and its span (IS-085).
                "audience": {"kind": _export_kind(r, main_party)},
                "start_session_key": session_key.get(r.start_session_id),
                "end_session_key": session_key.get(r.end_session_id),
            }
            for r in relationships
            if lore_key.get(r.from_entry_id) is not None
            and lore_key.get(r.to_entry_id) is not None
        ],
        "npcs": [
            {
                "key": npc_key[n.id],
                "name": n.name,
                "pronouns": n.pronouns,
                "description": n.description,
                "tags": n.tags or [],
                "created_at": _iso(n.created_at),
                "session_appearances": npc_appearances.get(n.id, []),
            }
            for n in npcs
        ],
        "storyline": {
            "body": storyline.body,
            "generated_at": _iso(storyline.generated_at),
        }
        if storyline and storyline.body
        else None,
        # Settings → Wiki (lane 8 PR 2a). Links and footnotes aren't here:
        # they are read back out of each page's text on import.
        "wiki": {
            "edit_mode": campaign.wiki_edit_mode,
            "templates": [
                {"entry_type": kind, "text": text}
                for kind, text in sorted(
                    (await wiki_settings_service.templates(db, campaign_id)).items()
                )
            ],
            "reputation_levels": [
                level.name
                for level in await wiki_settings_service.reputation_levels(
                    db, campaign_id
                )
            ]
            or None,
            "name_targets": [
                {"name": t.name, "entry_key": lore_key[t.lore_entry_id]}
                for t in (
                    await db.execute(
                        sel(LoreNameTarget).where(
                            LoreNameTarget.campaign_id == campaign_id
                        )
                    )
                ).scalars()
                if t.lore_entry_id in lore_key
            ],
        },
        "loot_entries": [
            {
                "name": entry.name,
                "qty": entry.qty,
                "est_value": entry.est_value,
                "currency": entry.currency,
                "notes": entry.notes,
                "session_key": session_key.get(entry.session_id)
                if entry.session_id
                else None,
                "holder_member_key": member_key.get(entry.holder_user_id)
                if entry.holder_user_id
                else None,
                "holder_kind": entry.holder_kind,
                "holder_entry_key": lore_key.get(entry.holder_entry_id),
                "holder_character": character_out.get(entry.holder_character_id),
                "party_key": party_key.get(entry.party_id),
                "entry_key": lore_key.get(entry.lore_entry_id),
                "created_at": _iso(entry.created_at),
            }
            for entry in loot_entries_data
        ],
        "xp_awards": [
            {
                "amount": award.amount,
                "scope": award.scope.value,
                "note": award.note,
                "session_key": session_key.get(award.session_id)
                if award.session_id
                else None,
                "member_key": member_key.get(award.member_user_id)
                if award.member_user_id
                else None,
                # v17 (#991): the party it was for (none: no party's), and
                # the character a ``member`` award was for. An import keeps
                # each what it was; it used to make them all the party's.
                "party_key": party_key.get(award.party_id),
                "character": character_out.get(award.character_id),
                "created_at": _iso(award.created_at),
            }
            for award in xp_awards_data
        ],
        "gold_entries": [
            {
                "amount": str(entry.amount),
                "currency": entry.currency,
                "description": entry.description,
                "session_key": session_key.get(entry.session_id)
                if entry.session_id
                else None,
                "member_key": member_key.get(entry.member_user_id)
                if entry.member_user_id
                else None,
                "party_key": party_key.get(entry.party_id),
                "character": character_out.get(entry.character_id),
                "created_at": _iso(entry.created_at),
            }
            for entry in gold_entries_data
        ],
        # The table's lines and veils (#121, v12), in their order. Standing
        # entries only: a removed one is an undo, not a rule. What is waiting
        # in the queue is never exported — it is anonymous and transient, and
        # an archive is exactly the kind of copy nobody can take back.
        "table_rules": [
            {"kind": entry.kind, "text": entry.text, "sort": entry.sort}
            for entry in await safety_service.list_entries(db, campaign_id)
        ],
        # The GMs' own random tables (#1858). Additive: a file without the key
        # has none.
        "random_tables": await prep_lists_service.export_tables(db, campaign_id),
        # Discussions (v13, #654): threads, posts, audiences and canon
        # references. Not follows or reads (one person's), nor a deleted
        # thread. A thread about a binned page still names it (#1009), and
        # reads as about nothing while the page is in the bin, there as
        # here. See ``discussion_archive``.
        "discussions": await discussion_archive.export_threads(
            db,
            campaign_id,
            member_key=member_key,
            session_key=session_key,
            lore_key=lore_key,
        ),
    }
    # The wiki's bin (v16, #1009, D262). Every page was written above the
    # same way; the binned ones are moved out of ``lore_entries`` here, so the
    # list a reader takes for "the wiki" holds no page a GM threw away, and a
    # live page carries neither mark. The GMs', and marked so, like the
    # sections below: only a GM reads a bin.
    written_pages = data["lore_entries"]
    data["lore_entries"] = [
        {
            name: value
            for name, value in page.items()
            if name not in ("deleted_at", "deleted_by_member_key")
        }
        for page in written_pages[: len(lore_entries)]
    ]
    data["wiki_bin"] = {
        "audience": {"kind": "gm"},
        "pages": written_pages[len(lore_entries) :],
    }
    # The definitions the sheets were made under (v17, #991), each once. An
    # import matches a sheet to this server's own copy and installs nothing;
    # a definition that is not built in carries its document, so the file
    # still says what its sheets mean. See ``sheet_archive``.
    data["sheet_definitions"] = sheet_definitions
    data["parties"] = parties_out
    # The files (v18, #991 part 2): each page's picture and attachments, on
    # the page's own object so a binned page's go into the bin with it, and
    # the map with each map's original image. Which of them the archive has
    # room for is settled as it is written, below. See ``files_archive`` and
    # ``atlas_archive``.
    page_objects = [
        (e.id, page, e.deleted_at is not None)
        for e, page in zip(
            all_pages,
            [*data["lore_entries"], *data["wiki_bin"]["pages"]],
            strict=True,
        )
    ]
    export_files: list[files_archive.ExportFile] = [
        picture
        for page_id, page, binned in page_objects
        if (
            picture := files_archive.picture_file(
                page,
                lore_key[page_id],
                get_entry_image_path(campaign.id, page_id),
                binned=binned,
            )
        )
        is not None
    ]
    export_files += await files_archive.export_attachments(
        db, campaign_id, page_objects, lore_key
    )
    data["atlas"], map_files = await atlas_archive.export_atlas(
        db,
        campaign_id,
        lore_key=lore_key,
        session_key=session_key,
        party_key=party_key,
        main_party=main_party,
        image_maps={e.id: e.image_map_id for e in all_pages if e.image_map_id},
    )
    export_files += map_files
    # The archive is made to fit what this server would take back (D273).
    import_limit = await settings_service.get_campaign_import_limit_bytes(db)
    # Story arcs, prep sheets and the shelf (v15, #830): the GMs', and marked
    # so. See ``prep_shelf_archive`` for what travels and what does not.
    if setup is None:
        data.update(
            await prep_shelf_archive.export_sections(
                db,
                campaign_id,
                sessions=sessions,
                lore_entries=lore_entries,
                member_key=member_key,
                session_key=session_key,
                lore_key=lore_key,
                main_party=main_party,
                binned_lore_ids=binned_lore_ids,
            )
        )
    else:
        # The setup flavour (#125): cut down to an allowlist. The pages edited
        # in place keep naming their files, so the files to carry are the ones
        # whose holder is still in the result.
        data = setup_archive.reduce(
            data,
            options=setup,
            lore_key=lore_key,
            source_name=campaign.name,
            campaign_settings=setup_archive.settings_of(campaign),
            sheet_definitions=sheet_definitions,
        )
        kept_holders = setup_archive.retained_holders(data)
        export_files = [f for f in export_files if id(f.holder) in kept_holders]

    # ── Build the zip on disk ─────────────────────────────────────────────────
    # In a temp file and on a thread (#991 part 2): the zip, the text of
    # data.json and the pictures were all held in memory at once, and written
    # on the event loop. Everything ``_write_export_entries`` reads was loaded above;
    # it awaits nothing and touches the database not at all.

    non_cancelled = [s for s in sessions if s.status.value != "cancelled"]
    approved_lore = lore_entries  # already filtered above

    def _write_setup_entries(zf: zipfile.ZipFile) -> None:
        # A setup file (#125): the data, the files it names, a README that says
        # what it is. None of the Markdown a person reads of a campaign.
        readme_lines = setup_archive.readme(
            campaign.name,
            len(data["lore_entries"]),
            "atlas" in data,
            bool(data["table_rules"]),
        )
        left_out = files_archive.settle(zf, data, export_files, import_limit)
        archive_zip.write_json(zf, "data.json", data)
        files_archive.write_files(zf, export_files)
        readme_lines.extend(files_archive.readme_left_out(left_out, import_limit))
        zf.writestr("README.md", "\n".join(readme_lines))

    def _write_export_entries(zf: zipfile.ZipFile) -> None:
        # README.md: put together here, and written last, when it is known
        # which files the archive had room for.
        readme_lines = [f"# {campaign.name}", ""]
        if campaign.game_system:
            readme_lines.append(f"**System:** {campaign.game_system}  ")
        if campaign.description:
            readme_lines += ["", campaign.description, ""]
        readme_lines += [
            "",
            f"Exported from Wayside Table — {len(non_cancelled)} session(s), "
            f"{len(approved_lore)} wiki entry/entries, {len(milestones)} milestone(s), "
            f"{len(npcs)} NPC(s).",
        ]
        # Before anything is written: what is left out is left out of the
        # import's own limit on ``data.json`` (#1652).
        old_versions = versions_archive.fit(data)
        warning = versions_archive.readme_too_large(data)
        readme_lines += warning or [
            "",
            "_This archive contains a `data.json` file that can be imported back into Wayside Table._",
        ]
        entry_name = _entry_namer()
        if binned_pages:
            # Said, not shown: a page in the bin has no file under wiki/ and
            # is in no count above.
            readme_lines += [
                "",
                f"_{len(binned_pages)} wiki page(s) were in the bin when this "
                "was exported. They are in `data.json` only, and an import puts "
                "them back in the bin, with the time left that they had._",
            ]
        readme_lines += [
            "",
            "_An import does not bring back who answered for a session, "
            "proposed times and their votes, how a standing changed over time, "
            "or who held an item before the person who has it now._",
        ]

        # sessions/<date>_<title>.md
        # The table note: what everyone at the table could read (D97). The
        # other two audiences stay in data.json, as private notes always did.
        table_note_by_session: dict[uuid.UUID, SessionNote] = {
            n.session_id: n
            for notes in notes_by_session.values()
            for n in notes
            if n.visibility == "table" and n.content.strip()
        }
        for s in non_cancelled:
            date_prefix = (
                s.confirmed_time.strftime("%Y-%m-%d") if s.confirmed_time else "undated"
            )
            fname = entry_name(
                f"sessions/{date_prefix}_{_safe_filename(s.title or 'untitled')}"
            )
            lines = [f"# {display_title(s)}"]
            if s.confirmed_time:
                lines.append(
                    f"\n**Date:** {s.confirmed_time.strftime('%Y-%m-%d %H:%M UTC')}"
                )
            lines.append(f"**Status:** {s.status.value}")
            if s.description:
                lines += ["", s.description]
            if s.summary:
                lines += ["", "## Summary", "", s.summary]
            if readable_transcript(s):
                lines += ["", "## Transcript", "", readable_transcript(s)]
            table_note = table_note_by_session.get(s.id)
            if table_note is not None:
                lines += ["", "## Notes", "", table_note.content]
            zf.writestr(fname, "\n".join(lines))

        # wiki/<type>_<title>.md
        for entry in approved_lore:
            fname = entry_name(
                f"wiki/{entry.entry_type.value}_{_safe_filename(entry.title)}"
            )
            lines = [
                f"# {entry.title}",
                f"\n**Type:** {entry.entry_type.value}",
            ]
            if entry.pronouns:
                lines.append(f"**Pronouns:** {entry.pronouns}")
            # A former name is not an "Also known as" (#1377).
            aliases = [
                a for a in lore_aliases.get(entry.id, []) if a["kind"] == "alias"
            ]
            if aliases:
                lines.append(
                    f"**Also known as:** {', '.join(alias['alias'] for alias in aliases)}"
                )
            # The GM's own export: the whole text, its blocks (the notes since
            # lane 8) marked where they are.
            lines += ["", entry.body or ""]
            if entry.sidebar_fields:
                lines += ["", "## Sidebar Fields", ""]
                for field in entry.sidebar_fields:
                    label = field.get("label")
                    value = field.get("value")
                    if not label or not value:
                        continue
                    lines.append(f"- **{label}:** {value}")
                    if readers := wiki_audience.readers_in_words(field):
                        lines.append(f"  - Visibility: {readers}")
            if entry.timeline_events:
                lines += ["", "## Character Timeline", ""]
                for event in entry.timeline_events:
                    title = event.get("title")
                    if not title:
                        continue
                    details = event.get("details")
                    lines.append(f"- **{title}**")
                    if details:
                        lines.append(f"  - {details}")
                    if readers := wiki_audience.readers_in_words(event):
                        lines.append(f"  - Visibility: {readers}")
            # A quest's facts and objectives, and a sheet's printed block
            # (#991): the GM's own view, with what the table cannot read
            # marked, as a fact's is above.
            lines += quest_markdown.get(entry.id, [])
            lines += sheet_archive.readable(entry.stats)
            if entry.summary:
                lines += ["", "## Summary", "", entry.summary]
            zf.writestr(fname, "\n".join(lines))

        # npcs.md
        if npcs:
            lines = ["# NPCs", ""]
            for n in npcs:
                pronouns = f" ({n.pronouns})" if n.pronouns else ""
                lines.append(f"## {n.name}{pronouns}")
                if n.tags:
                    lines.append(f"**Tags:** {', '.join(n.tags)}")
                if n.description:
                    lines += ["", n.description]
                appeared_in = npc_appearances.get(n.id, [])
                if appeared_in:
                    session_titles = []
                    for sk in appeared_in:
                        idx = int(sk)
                        if 0 <= idx < len(sessions):
                            session_titles.append(
                                sessions[idx].title or "Untitled session"
                            )
                    if session_titles:
                        lines.append(f"**Appeared in:** {', '.join(session_titles)}")
                lines.append("")
            zf.writestr("npcs.md", "\n".join(lines))

        # milestones.md
        if milestones:
            lines = ["# Milestones", ""]
            for m in milestones:
                icon = f"{m.icon} " if m.icon else ""
                date_str = (
                    f" — {m.milestone_date.strftime('%Y-%m-%d')}"
                    if m.milestone_date
                    else ""
                )
                lines.append(f"## {icon}{m.title}{date_str}")
                if m.description:
                    lines += ["", m.description]
                lines.append("")
            zf.writestr("milestones.md", "\n".join(lines))

        # members.md
        if members_rows:
            lines = ["# Campaign Members", ""]
            for member, user_obj in members_rows:
                role_label = "GM" if member.role.value == "gm" else "Player"
                lines.append(f"- **{user_obj.effective_display_name}** ({role_label})")
                # The character on a line of its own, with its pronouns said
                # to be the character's (#991): beside the player's name they
                # read as the player's, and a player's own never travel
                # (``tests/export/test_export_pronouns.py``).
                if member.character_name or member.character_pronouns:
                    character = f"*{member.character_name or 'Unnamed'}*"
                    if member.character_pronouns:
                        character += (
                            f" (the character's pronouns: {member.character_pronouns})"
                        )
                    lines.append(f"  - Character: {character}")
                if member.character_sheet_url:
                    lines.append(f"  - Sheet: {member.character_sheet_url}")
                if member.character_sheet_notes:
                    lines.append(f"  - Notes: {member.character_sheet_notes}")
            zf.writestr("members.md", "\n".join(lines))

        # The files, and what names them. Everything a person reads is in
        # the zip by now, so what is left of the limit is known: a file with
        # no room is left out and marked so in ``data``, which is why
        # data.json is written only here (machine-readable, used by import;
        # encoded as it is written, never held whole as text). Each file
        # goes from its own file to the zip's, never through memory.
        left_out = files_archive.settle(zf, data, export_files, import_limit)
        archive_zip.write_json(zf, "data.json", data)
        files_archive.write_files(zf, export_files)
        readme_lines.extend(versions_archive.readme_left_out(old_versions))
        readme_lines.extend(files_archive.readme_left_out(left_out, import_limit))
        zf.writestr("README.md", "\n".join(readme_lines))

    safe_name = _safe_filename(campaign.name)
    filename = f"{safe_name}_{'setup' if setup is not None else 'export'}.zip"
    spool = archive_zip.new_spool()
    try:
        size = await asyncio.to_thread(
            archive_zip.write_zip,
            spool,
            _write_setup_entries if setup is not None else _write_export_entries,
        )
    except BaseException:
        # Closing it is removing it: the file never had a name.
        spool.close()
        raise
    return spool, size, filename
