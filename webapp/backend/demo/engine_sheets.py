"""Lane 11's character sheets and stat blocks (#737), for the demo seed.

A mixin for :class:`demo.engine.Builder`, like :mod:`demo.engine_wiki`. What
it adds, from :mod:`demo.sheets`:

* the mini character packs (lane 11 PR 6) as a campaign pack each — the
  Pathfinder 2e one on The Amberwake Accord (and its GM copy), the D&D 5e one
  on Hollow & Ash — so sheet rows are **from the loaded content**;
* The Amberwake Accord's sheets: Ossian (the drawing, exactly), Wren, Bastian,
  Quill, Hollis (the owner's), Aldous (retired) and Hesper's old sheet, with
  their histories, a gone row, a GM lock, a "just you and the GM" group,
  conditions and hurt HP;
* its blocks: every old stat block converted as the upgrade converts them
  (D205), Odile Marsh filled out to the drawing, one partly shown to the
  party (D206), one wholly the GMs', and Hesper's sheet projected into an
  NPC's block (IS-421);
* **Hollow & Ash**, the thin 5e campaign (D248): Tomás's table, the owner
  playing Tam Ridley, four more characters and two blocks;
* **wave B**: a level reached on the sheet's own Level up (Tam's third:
  the die rolled and kept, the version before it, the milestone, D210), and
  a character begun and left in each campaign — ``status='creating'``, no
  page yet (D202), "Carry on with …" on Members (D249), one of them with
  its 4d6 kept (D85). "Level 7 is waiting" on Ossian's sheet is not written
  here at all: it is the XP ledger's doing (D204; :mod:`demo.sheets`).

**Through the sheet services, not around them.** Unlike the rest of the seed,
which writes rows, every sheet here is made and changed by the functions the
routes call — ``create_sheet`` (route #4), ``patch_sheet`` (#5, autosave),
``apply_resources`` (#7, the hot half), ``sheet_reveal.show`` (#16),
``convert_legacy_page`` (D205), ``make_sheet``, and wave B's
``sheet_creation.start`` (#22) and ``roll`` (#23) and
``sheet_levelup.apply`` (#28) — so each value passes the
definition's own checks, each save is a version, and each page's ``stats`` is
the projection the server writes. None of them notifies: Show the table only
reaches anyone while a session is being played, and the seed checks that none
of these campaigns has one before it shows anything.

**Stable ids anyway.** The services mint ``uuid4`` ids, which would make every
``--reset`` a different set of rows. While the seed writes sheets,
:func:`stable_sheet_ids` gives each new sheet the id of its page
(``did("sheet:<page id>")``) and each version the id of its sheet and number,
just before the insert — and records them in the report like every other row.

**Dates.** A service stamps "now"; the seed moves each sheet, and each version
it just made, to the moment its :class:`demo.sheets.When` names, so a history
reads as it happened over the campaign.
"""

from __future__ import annotations

import contextlib
import copy
import json
import uuid
from datetime import datetime, timedelta

from sqlalchemy import event, select

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.content_pack import ContentPack
from app.models.game_system import GameSystem
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryOwner,
    LoreEntryOwnerRole,
    LoreType,
)
from app.models.milestone import Milestone
from app.models.party import Party, PartyMember
from app.models.reference_entry import ReferenceEntry
from app.models.sheet import CharacterSheet, CharacterSheetVersion
from app.models.user import User
from app.schemas.sheets import (
    CreationStart,
    LevelApplyIn,
    ResourcesIn,
    RollIn,
    SheetCreate,
    SheetPatch,
)
from demo import sheets, world
from demo.ids import did


class SheetSeedError(RuntimeError):
    """A seeded sheet the services refused: the seed's data is wrong."""


class _NextIds:
    """The ids the next rows a service makes are to have, where the row
    itself can't say: a character being started has no page to be named
    after, and a level's milestone is made inside Reach level n."""

    started: uuid.UUID | None = None
    milestone: uuid.UUID | None = None


@contextlib.contextmanager
def stable_sheet_ids(report):
    """While open, every sheet and sheet version inserted gets a stable id
    (see the module docstring) and is recorded in *report*; so does the
    milestone a level-up makes. Yields the :class:`_NextIds` to name a
    page-less sheet and a milestone by."""
    following = _NextIds()

    def sheet_id(_mapper, _connection, target: CharacterSheet) -> None:
        if target.lore_entry_id is not None:
            target.id = did(f"sheet:{target.lore_entry_id}")
        elif following.started is not None:
            target.id, following.started = following.started, None
        report.ids["character_sheets"].add(target.id)

    def version_id(_mapper, _connection, target: CharacterSheetVersion) -> None:
        target.id = did(f"sheet-version:{target.sheet_id}:{target.number}")
        report.ids["character_sheet_versions"].add(target.id)

    def milestone_id(_mapper, _connection, target: Milestone) -> None:
        if following.milestone is None:
            return  # a milestone the seed wrote itself, under its own id
        target.id, following.milestone = following.milestone, None
        report.ids["milestones"].add(target.id)

    event.listen(CharacterSheet, "before_insert", sheet_id)
    event.listen(CharacterSheetVersion, "before_insert", version_id)
    event.listen(Milestone, "before_insert", milestone_id)
    try:
        yield following
    finally:
        event.remove(CharacterSheet, "before_insert", sheet_id)
        event.remove(CharacterSheetVersion, "before_insert", version_id)
        event.remove(Milestone, "before_insert", milestone_id)


class _Dice:
    """The dice a seeded roll comes to (D85): the server rolls through
    ``sheet_creation.RNG``, which the seed sets to these for one roll, so a
    rebuild keeps the same dice with the sheet."""

    def __init__(self, values) -> None:
        self.values = list(values)

    def randint(self, low: int, high: int) -> int:
        if not self.values:
            raise SheetSeedError("A seeded roll asked for more dice than it has")
        value = self.values.pop(0)
        if not low <= value <= high:
            raise SheetSeedError(f"A seeded die of {value} is not a d{high}")
        return value


HOLLOW_ID = did(f"campaign:{world.HOLLOW_KEY}")


class SheetsMixin:
    """Lane 11's rows. Mixed into :class:`demo.engine.Builder`."""

    # ── entry points ──────────────────────────────────────────────────────────

    def hesper_block_page(self) -> None:
        """The NPC page Hesper's old sheet is projected into (IS-421): made
        with the wiki, so the feed records it, and filled in by
        :meth:`sheets` once the sheets exist. The GMs' alone, as the route
        makes it."""
        at = self.when(sheets.HESPER_BLOCK_AT)
        self.add(
            LoreEntry(
                id=self.hesper_block_id,
                campaign_id=self.main_id,
                entry_type=LoreType.npc,
                title=sheets.HESPER_BLOCK_TITLE,
                body="",
                summary="",
                audience_kind="gm",
                created_by=self.gm,
                created_at=at,
                updated_at=at,
                version_id=self.did(
                    f"version-id:{world.CAMPAIGN_KEY}:{sheets.HESPER_BLOCK_PAGE}"
                ),
            )
        )

    @property
    def hesper_block_id(self) -> uuid.UUID:
        return self.did(f"lore:{world.CAMPAIGN_KEY}:{sheets.HESPER_BLOCK_PAGE}")

    async def sheets(self) -> None:
        """The Amberwake Accord's sheets and blocks (mirrored in the GM copy)."""
        if self.pf2e is None:
            return  # no pf2e system on this instance: no pack, no sheets
        records = self._mini_pack(
            self.main_id,
            self.pf2e,
            sheets.PF2E_PACK,
            imported=self.start_of(1) - timedelta(days=3),
            by=self.gm,
        )
        await self.flush()
        pages = dict(self.lore_ids)
        pages[sheets.HESPER_BLOCK_PAGE] = self.hesper_block_id
        await self._no_session_in_play(self.main_id)
        self._sheet_dates: dict = {}
        with stable_sheet_ids(self.report) as self._following:
            for spec in sheets.CHARACTERS:
                await self._sheet(spec, self.main_id, pages, records, self.gm)
            for begun in sheets.STARTED:
                await self._started(begun, self.main_id, records, self.gm)
            await self._project(
                sheets.HESPER,
                pages,
                sheets.HESPER_BLOCK_PAGE,
                self.when(sheets.HESPER_BLOCK_AT),
            )
            for slug in sheets.CONVERTED:
                await self._convert(pages[slug])
            for spec in sheets.BLOCKS:
                await self._sheet(spec, self.main_id, pages, records, self.gm)
        await self._settle()

    async def hollow_and_ash(self) -> None:
        """Hollow & Ash (D248): the thin 5e campaign. The original only."""
        dnd5e = await self.db.scalar(
            select(GameSystem).where(GameSystem.key == "dnd5e")
        )
        if dnd5e is None:
            return  # no 5e system on this instance: nothing to play it with
        key = world.HOLLOW_KEY
        gm = did(f"user:{world.HOLLOW_GM}")
        created = self.now - timedelta(days=world.HOLLOW_CREATED_DAYS_AGO)
        self.add(
            Campaign(
                id=HOLLOW_ID,
                name=world.HOLLOW_NAME,
                ai_enabled=True,
                owner_id=gm,
                game_system="D&D 5e",
                game_system_id=dnd5e.id,
                description=world.HOLLOW_BLURB,
                timezone=world.CAMPAIGN_TZ,
                transcription_language="en",
                reminder_offsets_minutes=[1440, 60],
                audio_retention_mode="retain_indefinitely",
                transcript_retention_mode="retain_indefinitely",
                highlights_in_discord=False,
                next_session_number=1,
                created_at=created,
            )
        )
        await self.flush()
        self.add(
            CampaignMember(
                campaign_id=HOLLOW_ID, user_id=gm, role=MemberRole.gm, joined_at=created
            )
        )
        for index, (_k, _n, _p, player, _c, _s) in enumerate(world.HOLLOW_CAST):
            self.add(
                CampaignMember(
                    campaign_id=HOLLOW_ID,
                    user_id=self.uid(player),
                    role=MemberRole.player,
                    joined_at=created + timedelta(days=1 + index),
                )
            )
        await self.flush()
        pages: dict[str, uuid.UUID] = {}
        for slug, title, kind, body in world.HOLLOW_WIKI:
            pages[slug] = did(f"lore:{key}:{slug}")
            self.add(
                LoreEntry(
                    id=pages[slug],
                    campaign_id=HOLLOW_ID,
                    entry_type=LoreType(kind),
                    title=title,
                    body=body,
                    summary=body.split(". ")[0].rstrip(".") + ".",
                    created_by=gm,
                    created_at=created + timedelta(days=2),
                    updated_at=created + timedelta(days=2),
                    version_id=did(f"version-id:{key}:{slug}"),
                )
            )
        await self.flush()
        party = did(f"party:{key}")
        self.add(
            Party(
                id=party,
                campaign_id=HOLLOW_ID,
                name=world.HOLLOW_PARTY,
                is_main=True,
                created_at=created + timedelta(days=2),
            )
        )
        for position, (char_key, name, pronouns, player, cls, slug) in enumerate(
            world.HOLLOW_CAST
        ):
            self.add(
                CampaignCharacter(
                    id=did(f"character:{key}:{char_key}"),
                    campaign_id=HOLLOW_ID,
                    user_id=self.uid(player),
                    name=name,
                    pronouns=pronouns,
                    lore_entry_id=pages[slug],
                    sheet_notes=f"{cls} 3",
                    is_active=True,
                    position=0,
                    created_at=created + timedelta(days=2),
                )
            )
            self.add(
                LoreEntryOwner(
                    lore_entry_id=pages[slug],
                    user_id=self.uid(player),
                    owner_role=LoreEntryOwnerRole.primary,
                )
            )
        await self.flush()
        for char_key, *_rest in world.HOLLOW_CAST:
            self.add(
                PartyMember(
                    id=did(f"party-member:{key}:{char_key}"),
                    party_id=party,
                    character_id=did(f"character:{key}:{char_key}"),
                    joined_at=created + timedelta(days=2),
                )
            )
        records = self._mini_pack(
            HOLLOW_ID,
            dnd5e,
            sheets.DND5E_PACK,
            imported=created + timedelta(days=1),
            by=gm,
        )
        await self.flush()
        await self._no_session_in_play(HOLLOW_ID)
        self._sheet_dates = {}
        with stable_sheet_ids(self.report) as self._following:
            for spec in (*sheets.HOLLOW_CHARACTERS, *sheets.HOLLOW_BLOCKS):
                await self._sheet(spec, HOLLOW_ID, pages, records, gm)
            for begun in sheets.HOLLOW_STARTED:
                await self._started(begun, HOLLOW_ID, records, gm)
        await self._settle()
        await self._level_waiting(HOLLOW_ID, gm, pages)

    async def _level_waiting(
        self, campaign_id: uuid.UUID, gm: uuid.UUID, pages: dict[str, uuid.UUID]
    ) -> None:
        """The campaign levels by milestones from here on, and its GM has
        marked one character's next level as waiting (D255, #1007; route
        #29). Written as that route leaves it — the mark on the sheet, a row
        in the player's bell — rather than through it, because the route
        notifies; the seed's test reads it back through the services."""
        from app.models.notification import Notification
        from app.services import sheet_levelup, sheet_service

        key, level, said = sheets.HOLLOW_LEVEL_WAITING
        spec = next(s for s in sheets.HOLLOW_CHARACTERS if s.key == key)
        campaign = await self.db.get(Campaign, campaign_id)
        campaign.advancement = "milestone"
        sheet = await self.db.get(CharacterSheet, did(f"sheet:{pages[spec.page]}"))
        at = self.when(said)
        sheet.level_waiting_to = level
        sheet.level_waiting_at = at
        sheet.level_waiting_by = gm
        updated = sheet.updated_at
        await self.db.flush()
        # Not a save: the sheet was last changed when it was.
        sheet.updated_at = updated
        await self.db.flush()
        ctx = await sheet_service.open_sheet(
            self.db, campaign_id, sheet.id, await self._user(gm)
        )
        out = await sheet_service.sheet_out(self.db, ctx)
        told = sheet_levelup.players(ctx)
        if not out["advancement"]["level_waiting"] or not told:
            raise SheetSeedError(f"{spec.key}: level {level} is not waiting")
        for player in told:
            self.add(
                Notification(
                    id=did(f"notification:level-waiting:{sheet.id}:{player}"),
                    user_id=player,
                    campaign_id=campaign_id,
                    kind="level_waiting",
                    subject_type="lore_entry",
                    subject_id=pages[spec.page],
                    created_at=at,
                    read_at=None,
                )
            )
        await self.flush()

    # ── the mini packs ────────────────────────────────────────────────────────

    def _mini_pack(
        self,
        campaign_id: uuid.UUID,
        system: GameSystem,
        name: str,
        *,
        imported: datetime,
        by: uuid.UUID,
    ) -> dict[tuple[str, str], uuid.UUID]:
        """A mini character pack, read from ``tests/fixtures/packs/<name>/``,
        as a campaign pack already imported: ``{(kind, slug): record id}``."""
        from app.reference import affirmation, sanitize
        from app.reference import fields as reference_fields

        folder = sheets.PACKS / name
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        lines = (folder / "records.jsonl").read_text(encoding="utf-8").splitlines()
        records = [json.loads(line) for line in lines if line.strip()]
        pack_id = self.did(f"pack:{manifest['key']}")
        self.add(
            ContentPack(
                id=pack_id,
                scope="campaign",
                campaign_id=campaign_id,
                system_id=system.id,
                key=manifest["key"],
                name=manifest["name"],
                version=str(manifest.get("version") or "1"),
                publisher=manifest.get("publisher"),
                description=manifest.get("description"),
                language=manifest.get("language") or "en",
                format="questboard",
                source={
                    "filename": f"{name}.qbpack",
                    "bytes": sum(len(line) + 1 for line in lines),
                    "sha256": self.did(f"pack-bytes:{name}").hex * 2,
                },
                licence=manifest.get("licence"),
                counts=manifest.get("counts") or {"records": len(records)},
                status="active",
                default_visibility="members",
                affirmation={
                    "version": affirmation.AFFIRMATION_VERSION,
                    "accepted_at": imported.isoformat(),
                    "user_id": str(by),
                    "text_sha256": affirmation.AFFIRMATION_TEXT_SHA256,
                },
                imported_by=by,
                imported_at=imported,
                created_at=imported,
                updated_at=imported,
            )
        )
        found: dict[tuple[str, str], uuid.UUID] = {}
        for record in records:
            kind, slug = record["kind"], record["slug"]
            fields, problem = reference_fields.check(kind, record.get("fields"))
            if problem:
                raise SheetSeedError(f"{name}: {record['name']}: {problem}")
            body, _cut = sanitize.sanitize_body(record.get("body_md") or "")
            found[(kind, slug)] = self.did(f"reference:{manifest['key']}:{kind}:{slug}")
            self.add(
                ReferenceEntry(
                    id=found[(kind, slug)],
                    pack_id=pack_id,
                    system_id=system.id,
                    kind=kind,
                    slug=slug,
                    name=record["name"],
                    level=record.get("level"),
                    traits=list(record.get("traits") or []),
                    summary=record.get("summary") or "",
                    body_md=body,
                    fields=fields,
                    visibility="members",
                    source_ref={
                        "format": "questboard",
                        "id": slug,
                        "path": f"{name}/records.jsonl",
                    },
                    created_at=imported,
                    updated_at=imported,
                )
            )
        return found

    # ── one sheet ─────────────────────────────────────────────────────────────

    def when(self, at: sheets.When) -> datetime:
        if at.session is not None:
            return self.start_of(at.session) + timedelta(hours=at.hours)
        day = (self.now - timedelta(days=at.days_ago)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        return min(day + timedelta(hours=at.hours), self.now - timedelta(minutes=5))

    def _who(self, key: str, gm: uuid.UUID) -> uuid.UUID:
        return gm if key == sheets.GM else self.uid(key)

    async def _user(self, user_id: uuid.UUID) -> User:
        user = await self.db.get(User, user_id)
        if user is None:  # pragma: no cover - every seat is written above
            raise SheetSeedError(f"No user {user_id}")
        return user

    async def _no_session_in_play(self, campaign_id: uuid.UUID) -> None:
        """Show the table reaches the players only while a session is being
        played (D206); the seed shows blocks only where none is."""
        from app.services import sheet_reveal

        if await sheet_reveal.playing_session(self.db, campaign_id) is not None:
            raise SheetSeedError(
                "A seeded campaign with sheets has a session in progress: "
                "Show the table would post to its players."
            )

    def _row_item(
        self, row: sheets.Row, records: dict[tuple[str, str], uuid.UUID]
    ) -> dict:
        """An entry row as the API takes it (route #5's ``entries.add``)."""
        item: dict = {"field": row.field, "fields": dict(row.fields)}
        if row.overrides:
            item["overrides"] = copy.deepcopy(row.overrides)
        if row.slug is not None:
            kind = row.kind or _field_kind(row.field)
            record = records.get((kind, row.slug))
            if record is None:
                raise SheetSeedError(f"No {kind} {row.slug!r} in the mini pack")
            item["ref"] = {"entry_id": str(record)}
            if row.name:
                item["name"] = row.name
        else:
            item["name"] = row.name
            item["kind"] = row.kind
        return item

    async def _sheet(
        self,
        spec: sheets.SheetSpec,
        campaign_id: uuid.UUID,
        pages: dict[str, uuid.UUID],
        records: dict[tuple[str, str], uuid.UUID],
        gm: uuid.UUID,
    ) -> CharacterSheet | None:
        from app.services import sheet_reveal, sheet_service
        from app.services.sheet_service import SheetError

        page_id = pages.get(spec.page)
        if page_id is None:
            return None  # the page's article isn't written yet
        stepped_data = {k for step in spec.steps for k in step.data}
        stepped_rows = {k for step in spec.steps for k in step.rows}
        rows = {row.key: row for row in spec.rows}
        steps = list(spec.steps)
        try:
            if spec.convert:
                entry = await self.db.get(LoreEntry, page_id)
                sheet = await sheet_service.convert_legacy_page(self.db, entry)
                if sheet is None:
                    raise SheetSeedError(f"{spec.page} had no old block to convert")
                await self._dated(sheet.id, self.when(sheets.UPGRADE), made=True)
                # Whatever no step writes is written with the first one.
                rest = tuple(k for k in spec.data if k not in stepped_data)
                if rest:
                    first = (
                        steps[0] if steps else sheets.Step(sheets.UPGRADE, sheets.GM)
                    )
                    steps[0:1] = [_with(first, data=first.data + rest)]
            else:
                initial = {
                    k: v for k, v in spec.data.items() if k not in stepped_data
                } | dict(spec.start)
                maker = await self._user(self._who(spec.made_by, gm))
                items = [
                    self._row_item(row, records)
                    for row in spec.rows
                    if row.key not in stepped_rows and row.gone is None
                ]
                out = await sheet_service.create_sheet(
                    self.db,
                    campaign_id,
                    page_id,
                    maker,
                    _as_the_api_takes(SheetCreate, {"data": initial, "entries": items}),
                )
                sheet_id = uuid.UUID(str(out["id"]))
                await self._dated(sheet_id, self.when(spec.made), made=True)
                sheet = await self.db.get(CharacterSheet, sheet_id)
            if spec.gm_only and steps:
                first = steps[0]
                steps[0] = _with(
                    first, visibility={**first.visibility, "*": {"kind": "gm"}}
                )
            for step in steps:
                await self._step(sheet, step, spec, rows, records, campaign_id, gm)
            if spec.show:
                who = await self._user(gm)
                ctx = await sheet_service.open_sheet(
                    self.db, campaign_id, sheet.id, who
                )
                await sheet_reveal.show(self.db, ctx, list(spec.show), [])
                await self._dated(sheet.id, self.when(spec.show_at or spec.made))
            if spec.hot:
                who = await self._user(self._who(spec.hot_by, gm))
                ctx = await sheet_service.open_sheet(
                    self.db, campaign_id, sheet.id, who, for_update=True
                )
                ops = ResourcesIn.model_validate(
                    {"ops": [self._condition_ref(op, records) for op in spec.hot]}
                )
                await sheet_service.apply_resources(
                    self.db, ctx, [op.model_dump() for op in ops.ops]
                )
        except SheetError as exc:
            raise SheetSeedError(
                f"{spec.key}: {exc.detail} {json.dumps(exc.errors or [])}"
            ) from None
        return sheet

    def _condition_ref(
        self, op: dict, records: dict[tuple[str, str], uuid.UUID]
    ) -> dict:
        """A condition op names its rules record when the pack has one, as
        the table's picker does."""
        path = str(op.get("path") or "")
        if not path.startswith("conditions.") or not isinstance(op.get("value"), dict):
            return dict(op)
        record = records.get(("condition", path.split(".", 1)[1]))
        if record is None:
            return dict(op)
        return {**op, "value": {**op["value"], "ref": {"entry_id": str(record)}}}

    async def _step(
        self,
        sheet: CharacterSheet,
        step: sheets.Step,
        spec: sheets.SheetSpec,
        rows: dict[str, sheets.Row],
        records: dict[tuple[str, str], uuid.UUID],
        campaign_id: uuid.UUID,
        gm: uuid.UUID,
    ) -> None:
        """One autosave (route #5) by one person, dated to its moment — or
        one Reach level n."""
        from app.services import sheet_service

        user = await self._user(self._who(step.by, gm))
        at = self.when(step.at)
        if step.level_up is not None:
            await self._level_up(sheet, step.level_up, spec, campaign_id, user, at)
            return
        ctx = await sheet_service.open_sheet(self.db, campaign_id, sheet.id, user)
        body: dict = {"expected_version": ctx.sheet.version}
        if step.data:
            body["data"] = {k: copy.deepcopy(spec.data[k]) for k in step.data}
        adds = [
            self._row_item(rows[k], records) for k in step.rows if rows[k].gone is None
        ]
        if adds:
            body["entries"] = {"add": adds}
        if step.visibility:
            body["visibility"] = copy.deepcopy(step.visibility)
        if step.locks:
            body["locks"] = {path: True for path in step.locks}
        if step.summary:
            body["summary_hint"] = step.summary
        await sheet_service.patch_sheet(
            self.db, ctx, _as_the_api_takes(SheetPatch, body)
        )
        gone = [rows[k] for k in step.rows if rows[k].gone is not None]
        if gone:
            await self._gone_rows(sheet, gone, campaign_id, user, at)
        await self._dated(sheet.id, at)

    async def _gone_rows(
        self,
        sheet: CharacterSheet,
        gone: list[sheets.Row],
        campaign_id: uuid.UUID,
        user: User,
        at: datetime,
    ) -> None:
        """Rows added from the Salt Crown marginalia pack while it was loaded
        (IS-411). It is disabled now, so the picker would refuse them; the
        row is the one ``add_entry`` made then, with the snapshot it took,
        saved the way every save is."""
        from app.services import sheet_service, sheet_values

        ctx = await sheet_service.open_sheet(self.db, campaign_id, sheet.id, user)
        change = sheet_service.Change(ctx)
        for row in gone:
            # The Salt Crown's own ids: never the GM copy's salted ones.
            entry = await self.db.get(
                ReferenceEntry, did(f"reference:salt-crown:{row.gone}")
            )
            pack = await self.db.get(ContentPack, entry.pack_id) if entry else None
            if entry is None or pack is None or pack.status == "active":
                raise SheetSeedError(f"{row.gone} is not a disabled pack's record")
            live = sheet_service._record(entry, pack)
            clean, problems = sheet_values.check_row_fields(
                change._row_spec(row.field, live["kind"]),
                dict(row.fields),
                f"{row.key}.fields",
                scales=ctx.cd.scales,
            )
            if problems:
                raise SheetSeedError(f"{row.key}: {problems}")
            change.entries.append(
                {
                    "id": str(did(f"sheet-row:{sheet.id}:{row.key}")),
                    "field": row.field,
                    "kind": live["kind"],
                    "ref": {
                        "pack_id": live["pack_id"],
                        "entry_id": live["entry_id"],
                        "slug": live["slug"],
                        "name": live["name"],
                        "kind": live["kind"],
                        "pack_name": live["pack_name"],
                        "licence_id": live["licence_id"],
                    },
                    "name": row.name or live["name"],
                    "snapshot": sheet_service._snapshot(live, at),
                    "fields": {k: v for k, v in clean.items() if v is not None},
                    "overrides": {},
                    "added_at": at.isoformat(),
                    "added_by": str(user.id),
                }
            )
            change.summary.append(f"inventory: added {row.name or live['name']}")
        await sheet_service._save(
            self.db, ctx, change, kind="save", summary="; ".join(change.summary)
        )

    # ── wave B: dice, a level reached, a character begun ─────────────────────

    async def _roll(self, ctx, body: dict, dice: list[int], at: datetime) -> dict:
        """Route #23: the server rolls *dice* (the seed's, through the
        service's own injectable RNG) and keeps them with the sheet. The
        kept roll gets a stable id and its moment."""
        from app.services import sheet_creation

        ours, before = _Dice(dice), sheet_creation.RNG
        sheet_creation.RNG = ours
        try:
            await sheet_creation.roll(
                self.db, ctx, RollIn.model_validate(body).model_dump()
            )
        finally:
            sheet_creation.RNG = before
        if ours.values:
            raise SheetSeedError(f"A seeded roll left {len(ours.values)} dice unrolled")
        log = copy.deepcopy(ctx.sheet.rolls_log or [])
        index = len(log) - 1
        log[index] = {
            **log[index],
            "id": str(did(f"sheet-roll:{ctx.sheet.id}:{index}")),
            "at": at.isoformat(),
        }
        ctx.sheet.rolls_log = log
        await self.db.flush()
        return log[index]

    async def _level_up(
        self,
        sheet: CharacterSheet,
        up: sheets.LevelUp,
        spec: sheets.SheetSpec,
        campaign_id: uuid.UUID,
        user: User,
        at: datetime,
    ) -> None:
        """Reach level n (routes #23 and #28), as the Level up page does it:
        the hit-point die rolled and kept, then the level — the version
        before it, the level's own, and the milestone (D210)."""
        from app.models.content_pack import utcnow
        from app.services import sheet_levelup, sheet_service

        body: dict = {"to_level": up.to, "choices": copy.deepcopy(up.choices)}
        if up.hp_roll is not None:
            ctx = await sheet_service.open_sheet(
                self.db, campaign_id, sheet.id, user, for_update=True
            )
            hp = sheet_levelup.level_spec(ctx, up.to, None).get("hp") or {}
            if not isinstance(hp, dict) or not hp.get("generator"):
                raise SheetSeedError(f"{spec.key}: level {up.to} rolls no hit points")
            kept = await self._roll(
                ctx,
                {
                    "generator": hp["generator"],
                    "method": "roll",
                    "level": up.to,
                    "step": "hp",
                },
                [up.hp_roll],
                at,
            )
            body["hp"] = {"method": kept["method"], "roll_id": kept["id"]}
        ctx = await sheet_service.open_sheet(
            self.db, campaign_id, sheet.id, user, for_update=True
        )
        body["expected_version"] = ctx.sheet.version
        milestone_id = self.did(f"milestone:level:{spec.key}:{up.to}")
        self._following.milestone = milestone_id
        await sheet_levelup.apply(
            self.db, ctx, LevelApplyIn.model_validate(body).model_dump()
        )
        # When it happened: the milestone, the level's own note, and both of
        # the versions the level made (the sheet as it was, then the level).
        milestone = await self.db.get(Milestone, milestone_id)
        if milestone is None:
            raise SheetSeedError(f"{spec.key}: level {up.to} made no milestone")
        milestone.created_at = milestone.milestone_date = at
        levels = copy.deepcopy((ctx.sheet.source_ref or {}).get("levels") or {})
        levels[str(up.to)] = {**levels.get(str(up.to), {}), "at": at.isoformat()}
        ctx.sheet.source_ref = {**(ctx.sheet.source_ref or {}), "levels": levels}
        made = (
            (
                await self.db.execute(
                    select(CharacterSheetVersion)
                    .where(CharacterSheetVersion.sheet_id == sheet.id)
                    .order_by(CharacterSheetVersion.number.desc())
                    .limit(2)
                )
            )
            .scalars()
            .all()
        )
        for version in made:
            self._sheet_dates[("version", version.id)] = at
            version.created_at = version.updated_at = utcnow() - timedelta(days=1)
        self._sheet_dates[("updated", sheet.id)] = at
        await self.db.flush()

    async def _started(
        self,
        begun: sheets.Started,
        campaign_id: uuid.UUID,
        records: dict[tuple[str, str], uuid.UUID],
        gm: uuid.UUID,
    ) -> None:
        """A character begun and left (routes #22, #5 and #23): started by
        its player, its steps' choices saved as the page saves them, the dice
        rolled by the server — and not finished, so it has no page (D202)
        and waits on Members (D249)."""
        from app.services import sheet_creation, sheet_service
        from app.services.sheet_service import SheetError

        user = await self._user(self._who(begun.for_, gm))
        at = self.when(begun.at)
        self._following.started = self.did(f"sheet-started:{begun.key}")
        try:
            answer, _made = await sheet_creation.start(
                self.db,
                campaign_id,
                user,
                CreationStart(name=begun.name).model_dump(exclude_unset=True),
            )
            sheet_id = uuid.UUID(str(answer["sheet"]["id"]))

            async def opened(for_update: bool = False):
                return await sheet_service.open_sheet(
                    self.db, campaign_id, sheet_id, user, for_update=for_update
                )

            ctx = await opened()
            data = copy.deepcopy(begun.data)
            creation: dict = {}
            flaws: list[str] = []
            for path, slug in begun.content.items():
                record_id = records.get((path, slug))
                record = (
                    await self.db.get(ReferenceEntry, record_id) if record_id else None
                )
                if record is None:
                    raise SheetSeedError(f"No {path} {slug!r} in the mini pack")
                found = record.fields or {}
                data[path] = record.name
                data.update(
                    {
                        k: v
                        for k, v in _from_content(path, found).items()
                        if k in ctx.fields
                    }
                )
                flaws += [str(k) for k in found.get("flaws") or []]
                creation.setdefault("picked", {})[path] = {
                    "entry_id": str(record.id),
                    "name": record.name,
                    "kind": record.kind,
                    "fields": {
                        k: found[k]
                        for k in ("boosts", "flaws", "key_attribute")
                        if k in found
                    },
                }
            if begun.boosts:
                generator = next(
                    (
                        key
                        for key, methods in sheet_creation.generators(
                            ctx.definition
                        ).items()
                        if any(m.get("kind") == "boosts" for m in methods)
                    ),
                    None,
                )
                if generator is None:
                    raise SheetSeedError(f"{begun.key}: this system has no boosts")
                creation["boosts"] = {
                    generator: {**copy.deepcopy(begun.boosts), "flaws": flaws}
                }
            body: dict = {"expected_version": ctx.sheet.version}
            if data:
                body["data"] = data
            if begun.rows:
                body["entries"] = {
                    "add": [self._row_item(row, records) for row in begun.rows]
                }
            if creation:
                body["creation"] = creation
            if len(body) > 1:
                await sheet_service.patch_sheet(
                    self.db, ctx, _as_the_api_takes(SheetPatch, body)
                )
            for generator, method, step, dice in begun.rolls:
                kept = await self._roll(
                    await opened(for_update=True),
                    {"generator": generator, "method": method, "step": step},
                    [value for roll in dice for value in roll],
                    at,
                )
                totals = [result["total"] for result in kept["results"]]
                given = {path: totals[i] for path, i in begun.assigned.items()}
                if given:
                    ctx = await opened()
                    await sheet_service.patch_sheet(
                        self.db,
                        ctx,
                        _as_the_api_takes(
                            SheetPatch,
                            {"expected_version": ctx.sheet.version, "data": given},
                        ),
                    )
        except SheetError as exc:
            raise SheetSeedError(
                f"{begun.key}: {exc.detail} {json.dumps(exc.errors or [])}"
            ) from None
        await self._dated(sheet_id, at, made=True)

    async def _project(
        self,
        spec: sheets.SheetSpec,
        pages: dict[str, uuid.UUID],
        page_key: str,
        at: datetime,
    ) -> None:
        """Make a block (route #18, IS-421): *spec*'s character sheet copied
        into the NPC page made for it, exactly as the route copies it — the
        creature definition's ``project_from.character`` over the sheet as it
        is — onto a page the seed made (so its id is stable)."""
        from app.services import sheet_reveal, sheet_service
        from app.services import sheet_definitions_service as defs

        character_page = pages.get(spec.page)
        if character_page is None:
            return
        gm = await self._user(self.gm)
        ctx = await sheet_service.open_page_sheet(
            self.db, self.main_id, character_page, gm
        )
        ref = await defs.active_definition(self.db, ctx.ref.system_id, "creature")
        creature_cd = await defs.compiled(self.db, ref)
        resolved = await sheet_service.resolve_entries(
            self.db, self.main_id, ctx.sheet.entries or []
        )
        data, _skipped = sheet_reveal._projected(ctx, creature_cd, resolved)
        page = await self.db.get(LoreEntry, pages[page_key])
        sheet = await sheet_service.make_sheet(
            self.db,
            page,
            ref,
            data=data,
            field_visibility={},
            source_ref={
                "projected_from": {
                    "sheet_id": str(ctx.sheet.id),
                    "lore_entry_id": str(ctx.entry.id),
                    "version": ctx.sheet.version,
                    "at": at.isoformat(),
                }
            },
            author_id=gm.id,
            summary=f"Made from {ctx.entry.title}'s sheet",
        )
        await self._dated(sheet.id, at, made=True)

    async def _convert(self, page_id: uuid.UUID | None) -> None:
        """D205: an old stat block becomes its page's creature sheet, as the
        upgrade does it, and is left as it came out."""
        from app.services import sheet_service

        if page_id is None:
            return
        entry = await self.db.get(LoreEntry, page_id)
        sheet = await sheet_service.convert_legacy_page(self.db, entry)
        if sheet is None:
            raise SheetSeedError(f"{entry.title} had no old block to convert")
        await self._dated(sheet.id, self.when(sheets.UPGRADE), made=True)

    async def _dated(
        self, sheet_id: uuid.UUID, at: datetime, *, made: bool = False
    ) -> None:
        """Note that the sheet's latest version — and the sheet, if it was
        just made — happened at *at*; :meth:`_settle` moves them there once
        every save is done.

        Until then the version is dated a day before the real clock, so the
        next save (by the same author, a moment later in real time) is never
        folded into it (L4's ten-minute window) — whatever the run's own
        ``now`` is, even one in the future."""
        from app.models.content_pack import utcnow

        latest = await self.db.scalar(
            select(CharacterSheetVersion)
            .where(CharacterSheetVersion.sheet_id == sheet_id)
            .order_by(CharacterSheetVersion.number.desc())
            .limit(1)
        )
        dates = self._sheet_dates
        if latest is not None:
            dates[("version", latest.id)] = at
            latest.created_at = latest.updated_at = utcnow() - timedelta(days=1)
        if made:
            dates[("made", sheet_id)] = at
        dates[("updated", sheet_id)] = at
        await self.db.flush()

    async def _settle(self) -> None:
        """Every sheet and version :meth:`_dated` noted, moved to its moment."""
        dates, self._sheet_dates = self._sheet_dates, {}
        for (what, row_id), at in dates.items():
            if what == "version":
                version = await self.db.get(CharacterSheetVersion, row_id)
                version.created_at = version.updated_at = at
                continue
            sheet = await self.db.get(CharacterSheet, row_id)
            if what == "made":
                sheet.created_at = at
            else:
                sheet.updated_at = at
        for sheet_id in {row_id for what, row_id in dates if what == "made"}:
            await self._stable_rows(sheet_id)
        await self.db.flush()

    async def _stable_rows(self, sheet_id: uuid.UUID) -> None:
        """A row's id is minted when it is added (``uuid4``); here each
        becomes ``did("sheet-row:<sheet>:<n>")``, *n* the order the rows
        first appeared in — the same in the sheet and in every version that
        holds it — and ``added_at`` the moment of the version that first
        held it. So a rebuild writes the same sheet, row for row."""
        sheet = await self.db.get(CharacterSheet, sheet_id)
        versions = (
            (
                await self.db.execute(
                    select(CharacterSheetVersion)
                    .where(CharacterSheetVersion.sheet_id == sheet_id)
                    .order_by(CharacterSheetVersion.number)
                )
            )
            .scalars()
            .all()
        )
        first: dict[str, str] = {}
        for holder in (*versions, sheet):
            when = getattr(holder, "created_at", None)
            for row in holder.entries or []:
                first.setdefault(str(row.get("id")), when.isoformat())
        ids = {
            old: str(did(f"sheet-row:{sheet_id}:{n}")) for n, old in enumerate(first)
        }

        def renamed(entries: list) -> list:
            out = []
            for row in entries or []:
                old = str(row.get("id"))
                out.append({**row, "id": ids.get(old, old), "added_at": first.get(old)})
            return out

        for version in versions:
            version.entries = renamed(version.entries)
        sheet.entries = renamed(sheet.entries)


def _as_the_api_takes(schema, body: dict) -> dict:
    """*body* as the route hands it to the service: parsed by the route's own
    request schema, then dumped as the route dumps it."""
    return schema.model_validate(body).model_dump(exclude_unset=True)


def _from_content(field: str, found: dict) -> dict:
    """What choosing *field* from the loaded content sets beside the name, as
    Start a character's picker does (``creation.js``'s ``valuesFromContent``):
    an ancestry's hit points, size, speed, languages, senses and traits; a
    class's hit points and its key attribute when it has one; a background's
    trained skill and Lore. Without these a sheet has a class's name and not
    its numbers."""
    out: dict = {}
    if field == "ancestry":
        languages = found.get("languages")
        if isinstance(languages, dict):
            languages = languages.get("given")
        out = {
            "ancestry.hp": found.get("hp"),
            "size": found.get("size"),
            "speed.base": found.get("speed"),
            "languages": languages,
            "senses": [found["vision"]] if found.get("vision") else None,
            "traits": found.get("traits"),
        }
    elif field == "class":
        key = found.get("key_attribute")
        out = {
            "class.hp": found.get("hp"),
            "class.key_attribute": key[0]
            if isinstance(key, list) and len(key) == 1
            else None,
        }
    elif field == "background":
        out = {f"skills.{skill}.rank": 1 for skill in found.get("skills") or []}
        out["lores"] = [{"name": name, "rank": 1} for name in found.get("lore") or []]
    return {k: v for k, v in out.items() if v not in (None, [], "")}


def _field_kind(field: str) -> str:
    """The pack kind a sheet's entries field takes (both definitions)."""
    return {
        "inventory": "item",
        "feats": "feat",
        "class_features": "feat",
        "spells": "spell",
        "cantrips": "spell",
        "focus_spells": "spell",
        "class": "class",
        "species": "ancestry",
        "background": "background",
    }[field]


def _with(step: sheets.Step, **changes) -> sheets.Step:
    from dataclasses import replace

    return replace(step, **changes)
