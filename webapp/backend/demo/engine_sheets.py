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
  playing Tam Ridley, four more characters and two blocks.

**Through the sheet services, not around them.** Unlike the rest of the seed,
which writes rows, every sheet here is made and changed by the functions the
routes call — ``create_sheet`` (route #4), ``patch_sheet`` (#5, autosave),
``apply_resources`` (#7, the hot half), ``sheet_reveal.show`` (#16),
``convert_legacy_page`` (D205) and ``make_sheet`` — so each value passes the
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
from app.models.party import Party, PartyMember
from app.models.reference_entry import ReferenceEntry
from app.models.sheet import CharacterSheet, CharacterSheetVersion
from app.models.user import User
from app.schemas.sheets import ResourcesIn, SheetCreate, SheetPatch
from demo import sheets, world
from demo.ids import did


class SheetSeedError(RuntimeError):
    """A seeded sheet the services refused: the seed's data is wrong."""


@contextlib.contextmanager
def stable_sheet_ids(report):
    """While open, every sheet and sheet version inserted gets a stable id
    (see the module docstring) and is recorded in *report*."""

    def sheet_id(_mapper, _connection, target: CharacterSheet) -> None:
        if target.lore_entry_id is not None:
            target.id = did(f"sheet:{target.lore_entry_id}")
        report.ids["character_sheets"].add(target.id)

    def version_id(_mapper, _connection, target: CharacterSheetVersion) -> None:
        target.id = did(f"sheet-version:{target.sheet_id}:{target.number}")
        report.ids["character_sheet_versions"].add(target.id)

    event.listen(CharacterSheet, "before_insert", sheet_id)
    event.listen(CharacterSheetVersion, "before_insert", version_id)
    try:
        yield
    finally:
        event.remove(CharacterSheet, "before_insert", sheet_id)
        event.remove(CharacterSheetVersion, "before_insert", version_id)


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
        with stable_sheet_ids(self.report):
            for spec in sheets.CHARACTERS:
                await self._sheet(spec, self.main_id, pages, records, self.gm)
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
        with stable_sheet_ids(self.report):
            for spec in (*sheets.HOLLOW_CHARACTERS, *sheets.HOLLOW_BLOCKS):
                await self._sheet(spec, HOLLOW_ID, pages, records, gm)
        await self._settle()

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
        """One autosave (route #5) by one person, dated to its moment."""
        from app.services import sheet_service

        user = await self._user(self._who(step.by, gm))
        at = self.when(step.at)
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
