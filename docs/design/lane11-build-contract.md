# Lane 11 survey and build contract — stat blocks and character sheets (#737, WIKI-19)

Surveyed 2026-09-30 against main `655e3233`. Sources: `docs/design/character-sheets-spec.md` (spec), the
decisions in `docs/design/redesign-surfaces/sources/intro.md` (**D73–D85, D198, D200–D210, D220, D233** — the
D2xx rows post-date the spec and override it where they differ), the drawing
`tools/feedback-site/static/prototype/lane9.html`, `coverage/lane9.py`, the build plan, #737 (+3 comments), #364.

**Four overrides of the spec to carry into every delegate spec:**

| Spec says | Decision now | Effect on the contract |
|---|---|---|
| §4.1 `subject_kind lore_entry \| campaign_character` | **D202**: every sheet belongs to its wiki page; Start a character makes the page | `character_sheets.lore_entry_id` only; no `campaign_character` subject |
| §4.1 `game_system_schemas` rows explode into definitions | **D220**: PF2e, 5e and generic definitions are **built in as data files**; a pack may ship a newer version, which wins | builtin rows self-heal from `app/sheets/builtin/`; only *non-builtin* schemas are exploded |
| §7 puts Prep "Save with a block" and Rules "Add to a sheet" in phase 2 | **D200**: both are built now; Foundry, Pathbuilder, convert-another-system and Update-to-version-n are deferred | IS-423/424/427/429 deferred; IS-428 keeps Wayside Table JSON + Print |
| §4.3 a gone row keeps "name and kind" | IS-411: "its name and **last numbers**" | entry rows carry a `snapshot` |

Also binding: **D201** two waves (A: sheet/block/table/packs typed by hand; B: Start a character + Level up,
J7 green at the end; ships as v4.5.1 unless done with lanes 0–10). **D204** XP comes from the ledger;
milestone campaigns say so in Settings → General. **D205** existing blocks convert automatically on upgrade,
keeping who could see them. **D206** Show the table is for good (party), also a live reveal during play, with
Take it back. **D207** a rules-monster card keeps its own HP/conditions on the card. **D208** no product
explanations on the sheet page or table card (the game's printed reminders stay; one-off flows exempt).
**D209** Notes & actions lists Actions (cost + full text, no roll buttons) and the header gains **Rest…**; hero
points refill at session start — *not yet drawn*, must be drawn first. **D210** reaching a level adds a
milestone; the drawing's "Session 15's recap will say…" line is dropped. **D85** no roll buttons anywhere.
**D233** in "Players suggest" a player's writing waits for a GM (see Q3). **#737 comment 3**: CAMP-8/CAMP-16
Foundry rows belong to v5.0.0 #5/#6/#8, not here.

---

## 1. What exists, and what each becomes

### Backend

| Thing | Where | Today | Becomes |
|---|---|---|---|
| `game_systems` | `app/models/game_system.py`; builtin ids in `app/services/game_system_service.py:28-31` (`5e5e…`, `2e2e…`, generic `0000…0001`), self-healed by `ensure_builtin_systems` | registry; `foundry_system_id` | unchanged. The **generic** system owns the generic definitions |
| `game_system_schemas` | `app/models/game_system_schema.py`; files `app/game_systems/{pf2e,dnd5e}/schema_v1.json` (npc+creature, 12 fields: armor_class, hit_points, creature_level/challenge_rating…, perception, speed, 6 abilities, size) | one version per system; drives `validate_stats_values`, the import pipeline's `_validate_stats` (`app/reference/import_service.py:528`), `GET /api/game-systems/{id}/schema` (`app/routers/game_systems.py:51`), drafts' `_validate_staged_stats` | **read-only for one release**, then dropped (cleanup migration next release). Builtin rows superseded by `sheet_definitions` builtin creature v1 (whose `legacy_map` covers all 12 keys). Non-builtin rows (from a pack's `system.json`) are **exploded** into a generated creature definition (source `generated`) |
| `lore_entries.stats` | `app/models/lore_entry.py:608-617`; envelope `{system, schema_version, values, visibility: public\|gm\|player_private}`; filtered by `_filter_stats` (`app/routers/campaigns.py:929`); written by `LoreEntryCreate/Update.stats` via `validate_entry_stats` (`game_system_service.py:395`) | a flat block, one visibility | **the published projection** (§3.4), written only by `sheet_service`; legacy envelopes read as before until rebuilt |
| `LoreType` | `lore_entry.py:417` | includes `player_character`, `npc`, `creature` | sheet kinds: `player_character` → character; `npc`, `creature` → creature; every other kind: no sheet (IS-426) |
| `campaign_characters` | `app/models/campaign_character.py` | `lore_entry_id`, `sheet_url`, `sheet_notes`, `is_active`; deleted with the membership | who a character's **owner** is: `user_id` of any `campaign_characters` row whose `lore_entry_id` = the sheet's page. `sheet_url` (IS-276) stays for external sheets |
| `reference_entries` | `app/models/reference_entry.py`; `KINDS` in `app/reference/adapters/base.py:10` (creature, spell, item, condition, action, rule, feat, hazard, class, background, other) | `stats` envelope + `extra`; no structured fields | **+ `fields` JSONB** (structured per kind, §3.3); **+ kinds `ancestry`, `heritage`** (PF2e ancestry/heritage; 5e species → `ancestry`). A creature's `fields` is a creature-definition `data` document |
| Content packs | `app/models/content_pack.py`, `app/reference/import_service.py`, adapters `questboard.py` (`.qbpack` = `manifest.json` + `records.jsonl` + optional `system.json`), `foundry.py` + `foundry_maps/{pf2e,dnd5e,generic}.py`, `open5e.py`, `orcbrew.py`, `fivetools.py` | `system.json` may **create** a system + v1 schema, never update (`import_service.py:917`) | **pack format v2**: `sheets/*.json` + `sheets/fixtures/*.json` listed in `manifest.sheet_definitions`; instance packs only (Q9); validated; errors stop the definition, content still imports |
| Starter packs | `scripts/content/build_pf2e_starter.py` (Foundry pf2e packs: monster core, howl, conditions, actions, glossary, spells; ORC filter; flavour stripped), `build_5e_starter.py` (Open5e srd-2014 **and** srd-2024) | **`STARTERS = ()` (`app/routers/content_packs.py:59`) — none published**; no classes/ancestries/backgrounds/feats/gear | D203: add Player Core character content (classes, ancestries, heritages, backgrounds, feats, equipment), **5e SRD 5.2.1 only** (drop srd-2014). Publishing is a release step (Q1) |
| `fivetools` adapter | `app/reference/adapters/fivetools.py` | imports a user's own homebrew | untouched; **never** a first-party source (§8) |
| Drafts | `app/services/draft_service.py:264` `start_generate_statblock_draft`, `:303` `start_convert_stats_draft`; router `campaigns.py:6634-6915`; convert queue `:6789` | fill the 12 fields | retargeted to the creature definition's `draft_fields`; approval writes the **sheet** (via the Builder/service), not `stats`. Convert *between systems* is phase 2 |
| Reveal | `app/models/shelf_reveal.py` (targets `players`, `discord`; `lore_entry_id`, `piece_label`, audience), `app/services/handout_service.py:128 create_reveal`, `:218 dispatch_discord`; wiki route `POST /api/campaigns/{cid}/lore/{eid}/reveals` (`campaigns.py:6374`), revoke `:6470`; shelf `POST /api/sessions/{sid}/shelf/{card}/reveal` | handouts and cards | **Show the table** = field visibility → party (for good, D206) **plus**, while a session is being played, a `ShelfReveal` with `piece_label="Stat block"` and the shown lines as `player_text`, via `handout_service` |
| Audience | `app/services/audience_service.py` (`Audience`, `Viewer.can_see`, `from_wire`, `to_wire`, `sql_can_see`, `load_roster`); kinds in `app/models/audience.py` | the one rule; its docstring already names lane 11 | used verbatim for per-field visibility; add `audience_to_json`/`audience_from_json` for JSONB storage |
| Shelf | `shelf_cards.snapshot.stats` for lore and rule cards (`shelf_service.py:125,166`); polling refresh (`GmTable.jsx:259`) | 12 values on the card | card face = the block; **+ `shelf_cards.resources`** for rules-monster cards (D207) |
| XP ledger | `app/models/loot.py` `xp_awards` (scope party/member, `character_id`, `party_id`, soft delete) | per character (D198) | feeds `@ext.xp_awarded` (D204) |
| Milestones | `app/models/milestone.py`, `milestone_service` | campaign history | D210: "Ossian Vale reached level 7", tied to the last played session |
| Prep autosave | `PATCH /api/sessions/{sid}/prep` (`app/routers/prep.py:72`): `expected_version` int, 409 `{detail, current}` | D40 | **the pattern the sheet copies** |
| Demo seed | `webapp/backend/demo/` (all 4 campaigns are PF2e; 9 Amberwake PCs incl. Ossian Rogue, Wren Druid, Bastian Fighter, Hollis Investigator = owner's); README "Not built yet: Character sheets (#737)"; `lore_entries.stats` from `## Stats` (2) | — | extended (§4, PR 17) |
| Journeys | `webapp/frontend/e2e/` (j0…j6), seed `e2e/seed/seed.py` (imports a campaign pack via API at `:1400`) | no J7 | `j7-a-character.spec.js` |

Current alembic head: **`10e5f6a7b8c9`** (`10e5f6a7b8c9_test_usage.py`). No `jsonschema`/YAML dependency in `requirements.txt` → validate with **Pydantic** (already present) and publish the JSON Schema from `model_json_schema()`; JSON only in phase 1 (YAML is phase 3).

### Frontend

| Thing | Where | Becomes |
|---|---|---|
| `StatBlockEditor.jsx` | `src/components/`, used by `pages/wiki/Editor.jsx:72,346,963` (GM, npc/creature only) | **deleted** in PR 13; the editor shows "Open the sheet" / "Make a block" instead (WIKI-7 seam) |
| Article margin "Stat block" | `pages/wiki/Article.jsx:297,314` (KV of `stats.values`) | the block (IS-419) in the article; "Open the sheet" for a character page |
| Card face / Find preview | `pages/table/CardFace.jsx:104-119`, `cardKinds.js:106 statsOf`, `Preview.jsx:35,48` | `Block` renders `stats.block`; resources on the card |
| Rules | `pages/wiki/Rules.jsx:100-124` (reference `stats.values`) | + "Add to a sheet ▾" (IS-433); creature block from `fields` |
| Members | `pages/Members.jsx:482-491` (IS-276 typed link) | + "Open the sheet" / "Start a character" (CAMP-8 seam) |
| Instant NPC | `pages/prep/tools/Npcs.jsx`, `ResultActions.jsx:46 SaveToWiki` | + "Save as a page, with a block" (IS-432) |
| Admin packs | `pages/admin/AdminPacks.jsx` | + definitions list and upload report (IS-430) |
| `ui/` | lane 0 library: AudiencePicker, Banner, Busy, Button, Card, Chip, Choices (+`Check`), Columns, Contents, Doc, Field, Fold, Form, InlineError, LeavePrompt, List, Menu, Meter, Modal, OnThisPage, SaveState, Search, SectionBoundary, Segmented, Stop, Table, Tabs, Target, Toggle, `useAsync`, `useLeaveGuard` | + the eight sheet pieces (PR 1) |
| Tests | vitest 4 + jsdom 30 (`npm test`), CI `working-directory: webapp/frontend` from a full checkout | + conformance test reading backend fixtures |

---

## 2. The drawing, screen by screen (lane9.html), grouped by the PR that builds it

38 rows. **Build: 33** drawn rows (37 drawn − IS-423, 424, 427, 429 deferred by D200) + IS-428 in part.
`lane9.py` does **not yet** reflect D200 — PR 0 reclassifies. No row is classified `behaviour`, but IS-405,
IS-414, IS-431, IS-435 carry behaviour that must be **tested** (listed per PR). Seams on other surfaces are
`elsewhere` in lane2.py (IS-416), lane4.py (IS-414/420/422), lane5.py (IS-432), lane6b.py (IS-419/420),
lane6c.py (IS-415), lane6d.py (IS-433), lane7.py (IS-430) — they point here.

| Screen (lane9.html section → still) | Shows | Rows | PR |
|---|---|---|---|
| **The sheet** → Ossian Vale, Statistics (GM view) | header (label, name, class·ancestry·background·level/XP·size·played by), SaveState, Edit / Open the page / Export… / Project to a block (GM); pages strip Statistics · Abilities & inventory · Notes & actions · Spells; Attributes; Defenses (AC 23 = 10+Dex 4+Prof 8 (Trained, light)+Item 1; saves with RankPips); HP 51/68 with −/+ and temp, derivation "Ancestry 8 + (Class 8 + Con 2) × 6", Dying 0/4, Wounded 0/3, Hero points 2/3; Perception +12; Class DC 22; Skills (18, armour-penalty marks); Strikes from inventory (+13 / 2d6+4 P …, From) | IS-400, 404, 405 | 9 |
| → Abilities & inventory | feats by level (with category), class features, inventory (item, qty, where, bulk), Bulk 4.6 · encumbered 5 · max 10, wealth, invested 1 of 10, "Add from the loaded content" (edit) | IS-410 | 9 (read), 11 (add) |
| → Notes & actions | From the page (Appearance, Backstory, Edit on the page); Personality (edicts, anathema, likes); Campaign notes (party pill); "Just Priya and the GM" group in GM colour | IS-402, 415, 407 | 9; **+Actions (D209)** in 11 |
| → On a phone | one column; pages in the Contents sheet; derivation on tap | IS-404 | 9 |
| → A second definition: 5e (Tam Ridley) | scores + modifiers + save ●; AC 18 = Chain mail 16 + Shield 2; HP 24/31 = 10 + 2×(d10→6,5) + Con 2×3; hit dice 2 of 3; death saves; prof bonus +2 = 2+⌊(3−1)/4⌋; skills with passive | IS-400, 431 | 5b (data), 9 |
| → Reminders | proficiency table, action icons, hero points; licence line | IS-434 | 9 |
| **Editing** → Priya, editing (Saving…) | attributes, HP, strikes as inputs; computed stays text and recomputes live | IS-406, 408 | 10 |
| → A field locked by the GM | Level & XP locked | IS-407 | 10 |
| → Not yours to edit | quiet banner "You can read what the party sees…" | IS-408 (+426) | 9 |
| → Changed elsewhere | "Dana changed this sheet a minute ago. See what changed"; both shown before merging | IS-406 | 10 |
| → Choosing who sees a field | five-choice AudiencePicker on a group | IS-407 | 10 |
| → Not saved | "Not saved. Your changes are still here, and on this device. Try again" | IS-406 | 10 |
| → Versions | list: when · who · summary · Put back | IS-435 | 10 |
| **From the loaded content** → Add to the sheet | modal: search, results with kind, the entry's card (damage, traits, category, bulk, price, From + licence), Quantity, Where, "Add the longsword" | IS-401, 409 | 11 |
| → A row whose pack is gone | row with warn chip "no longer in the loaded content", From "Tidal Press pack, removed 14 Sep" | IS-411 | 11 |
| → Spells by rank (Wren) | tradition · prepared · DC · attack; slots "n of m left", expended, Cast; cantrips; focus 1/2, Refocus | IS-412 | 11 |
| → Conditions | Frightened 1 (−/+), Off-guard (until…), Add a condition; Reflex derivation shows −1 status; AC shows −2 circumstance | IS-413 | 11 |
| **Start a character** → PF2e attributes by boosts | StepStrip (Concept…Details); boost grid by source (ancestry, background, class, four free), cap +4, partial | IS-416, 417 | 15 |
| → 5e standard array / point buy / roll 4d6 drop lowest | array chips to slots (drag or tap both); point-buy table 27 pts with cost row; six rolls with dropped die struck, "Assign to", no re-roll | IS-417, 403 | 15 |
| → Finished | "Ossian Vale is on the sheet… His page is made too… level 1 with 15 gp", Open the sheet / Write the page | IS-416 | 15 |
| **Levelling up** → Level 7 is waiting | header chip + Level up / Not yet | IS-437 | 16 |
| → class's own, then a general feat | grants listed (nothing to choose), Picker over content with the entry card | IS-437 | 16 |
| → Skill increase | one rank, capped by level (master from 7) | IS-437 | 16 |
| → What changes | table Level 6 / Level 7 / Why; version kept first; ~~recap line~~ (D210) | IS-437 | 16 |
| → 5e HP at a new level | roll d10 or take 6; Con +2; "Rolled: +9 HP. Max HP 31 → 40"; Keep the roll | IS-418 | 16 |
| → 5e improvement or feat | +2 one / +1 two, or a feat; effect preview; cap 20 | IS-437 | 16 |
| **The block** → Odile Marsh on her page | Show the table… / Edit the block / Put on the shelf / Export… ; "Block: Pathfinder 2e creature, definition v1"; legend (GM only until shown / the party may see); the block in Monster Core order | IS-419 | 12 |
| → Show the table | checklist by group (name/level/traits; perception & senses; languages; skills; attributes; AC, saves, HP; strikes names only; strikes attack & damage; each ability; GM notes never), Where (D36 targets) | IS-420 | 12 |
| → Project a character to a block | modal, one-way copy | IS-421 | 12 |
| **At the table** → Find with the block in the preview | tabs Tonight's cards · The wiki · The rules; result "NPC · has a block"; card GM side: HP 44/58 −/+, Frightened 1, Condition, Spotlight/Show/Add | IS-422, 414 | 12 |
| → The player side | only what Show the table ticked | IS-422 | 12 |
| → Ossian's HP from his phone | 44/68 −5 −1 +, hero points, dying, Frightened 1 | IS-414 | 11 |
| **The states** → older version | Update to version 2 | IS-423 **deferred** | — |
| → another system | Convert / Keep | IS-424 **deferred** | — |
| → the generic sheet (Vasko, Mothership) | rows: attributes (Add a row), resources, saves & skills as tags, inventory, formulas as text | IS-425 | 9 (read) / 10 (edit) |
| → a kind with no sheet (Kettlebridge) | says so | IS-426 | 9 |
| → Import from Foundry / Pathbuilder | — | IS-427, 429 **deferred** | — |
| → Export | Wayside Table JSON; ~~Foundry actor~~; Print the sheet | IS-428 (split) | 9 |
| → Loading, would not load | spinner line; warn banner + Try again | IS-404 | 9 |
| **Packs** → a pack with definitions | Player Core card: definitions + versions + sheets on each, content counts, fixtures verdict | IS-430 | 14 |
| → the upload report | ok / error (with did-you-mean) / warnings / fixtures n of m | IS-430, 431 | 8 (server), 14 (UI) |
| → the definition excerpt | (documentation still) | IS-431 | 2 (the language itself) |
| **Prep and the rules** → Instant NPC, with a block | Save as a page, with a block → a draft to check | IS-432 | 14 |
| → a rules result: Add to a sheet ▾ | characters and blocks the reader may edit | IS-433 | 14 |
| (not drawn) | group/party sheet | IS-436 deferred (phase 3) | — |
| **To draw first (D209)** | Actions list; header "Rest…" (5e short/long; PF2e daily preparations, Refocus) | new IS-459, IS-460 | 0 (draw), 11 (build) |
| **To catalogue (D204, D210)** | Settings → General "levels by XP / by milestone"; "reached level n" milestone | new IS-461, IS-462 | 0 (catalogue), 16 |

IS numbers: next free is **IS-459** today (max IS-458); re-check at PR time (other lanes add rows).

---

## 3. The contracts

### 3.1 Database

One schema migration (PR 3) + one data migration (PR 7). Types: `uuid` = `UUID(as_uuid=True)`, JSONB =
`JSONB(astext_type=Text())`, TEXT + CHECK (house rule, no PG enums), timestamps `DateTime(timezone=True)` with
Python-side `default=utcnow` as `content_pack.py` explains.

**`sheet_definitions`** (`app/models/sheet.py: SheetDefinition`)

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| system_id | uuid NOT NULL FK `game_systems.id` ON DELETE RESTRICT | |
| entity_kind | text NOT NULL CHECK IN ('character','creature','group') | `group` reserved (IS-436) |
| version | int NOT NULL CHECK (version >= 1) | |
| status | text NOT NULL DEFAULT 'active' CHECK IN ('draft','active','deprecated') | never deleted (D83) |
| source | text NOT NULL CHECK IN ('builtin','pack','generated') | `generated` = exploded legacy schema |
| pack_id | uuid NULL FK `content_packs.id` ON DELETE SET NULL | |
| key | text NOT NULL | the definition's `sheet.id` (`pf2e-character`) |
| name | text NOT NULL | |
| licence | JSONB NULL | `{id, name, url, notice}` |
| definition | JSONB NOT NULL | §3.2 document |
| digest | text NOT NULL | sha256 of canonical JSON (sorted keys, no whitespace) |
| fixtures_report | JSONB NOT NULL DEFAULT '{}' | `{passed, failed, failures:[{file,path,expected,got}]}` |
| created_at, updated_at | timestamptz NOT NULL | |

`UNIQUE (system_id, entity_kind, version)` (`uq_sheet_definitions_version`); `INDEX (system_id, entity_kind, status)`.
**Active definition** for (system, kind) = highest `version` with `status='active'` (so a pack's newer version
wins, D220). Systems with none (and campaigns with no linked system) resolve to the **generic** system's
definitions. Builtin rows self-heal in `sheet_definitions_service.ensure_builtin(db)` (the
`ensure_builtin_schemas` pattern — the test harness uses `create_all`): insert if missing; if present with a
different digest and `source='builtin'`, update in place (a non-breaking fix; a breaking change needs a new
version, and version-update UI is phase 2).

**`character_sheets`** (`CharacterSheet`)

| Column | Type | Notes |
|---|---|---|
| id | uuid PK | |
| campaign_id | uuid NOT NULL FK campaigns ON DELETE CASCADE, index | |
| lore_entry_id | uuid NULL FK lore_entries ON DELETE CASCADE | NULL only while `status='creating'` from Members (D202) |
| definition_id | uuid NOT NULL FK sheet_definitions ON DELETE RESTRICT, index | the version it was made under |
| system_id | uuid NOT NULL FK game_systems RESTRICT | denormalised |
| entity_kind | text NOT NULL CHECK IN ('character','creature','group') | denormalised |
| definition_version | int NOT NULL | denormalised |
| status | text NOT NULL DEFAULT 'active' CHECK IN ('creating','active') | |
| data | JSONB NOT NULL DEFAULT '{}' | **flat map keyed by field path** (`"abilities.dex.mod": 4`, `"lores": [{…}]`) |
| entries | JSONB NOT NULL DEFAULT '[]' | rows, §3.3 |
| resources | JSONB NOT NULL DEFAULT '{}' | hot half: `{"hp": {"current": 51, "temp": 0}, "dying": 0, "hero_points": 2, "slots.1": {"current": 2}, "conditions": {"frightened": {"value": 1, "ref": {…}, "until": "…"}}}` |
| overrides | JSONB NOT NULL DEFAULT '{}' | `{path: {value, reason}}` for `overridable` computed fields |
| field_visibility | JSONB NOT NULL DEFAULT '{}' | `{path \| "*": audience_json}` |
| locked_paths | JSONB NOT NULL DEFAULT '[]' | GM locks (IS-407) |
| rolls_log | JSONB NOT NULL DEFAULT '[]' | §3.5 |
| source_ref | JSONB NOT NULL DEFAULT '{}' | phase 2 import provenance; `{"legacy": {...}}` for D205 |
| version | int NOT NULL DEFAULT 1 | autosave concurrency; bumps on every versioned save, **not** on hot writes |
| resources_rev | int NOT NULL DEFAULT 0 | bumps on every hot write (poll change detection) |
| created_by, updated_by | uuid NULL FK users SET NULL | |
| created_at, updated_at | timestamptz NOT NULL | `created_at` is D204's "since the sheet was made" |

`CHECK (status = 'creating' OR lore_entry_id IS NOT NULL)` (`ck_character_sheets_page`);
`UNIQUE INDEX uq_character_sheets_lore_entry ON (lore_entry_id) WHERE lore_entry_id IS NOT NULL`.
`audience_json` = `{"kind": "table"|"party"|"mine"|"chosen"|"gm", "user_id"?, "party_id"?, "user_ids"?: [], "character_ids"?: []}` — the `Audience` dataclass as JSON (new helpers in `audience_service`).

**`character_sheet_versions`** (`CharacterSheetVersion`)

id uuid PK; sheet_id uuid NOT NULL FK ON DELETE CASCADE; number int NOT NULL; kind text NOT NULL CHECK IN
('save','creation','level_before','level_up','restore','conversion','import','migration'); summary text NOT NULL
DEFAULT '' ("inventory: added a longsword"); definition_version int NOT NULL; data, entries, overrides,
field_visibility, locked_paths JSONB NOT NULL; author_id uuid NULL FK users SET NULL; created_at, updated_at.
`UNIQUE (sheet_id, number)`; `INDEX (sheet_id, created_at DESC)`. Snapshot is the state **after** the save.
**Coalescing** (Q4): a `save` by the same author within 10 minutes of that author's last `save` version updates
that row (summary appended, capped 200 chars); every other kind is always its own row. `resources` and
`rolls_log` are never snapshotted.

**Other columns (same migration)**

- `reference_entries.fields` JSONB NOT NULL DEFAULT '{}'.
- `reference_entries` CHECK `ck_reference_entries_kind` recreated with `ancestry`, `heritage` added (and `KINDS` in `base.py`).
- `shelf_cards.resources` JSONB NULL (D207: `{"hp": {"current", "max"}, "conditions": {...}}` on a rule card).
- `campaigns.advancement` text NOT NULL DEFAULT 'xp' CHECK IN ('xp','milestone') (D204; used by PR 16).

**Migration ledger (one chain)**

| Id | PR | Down revision | Does |
|---|---|---|---|
| `11a1b2c3d4e5` | 3 | current head at merge (`10e5f6a7b8c9` today) | creates the three tables + the four column/constraint changes above. No data |
| `11b2c3d4e5f6` | 7 | `11a1b2c3d4e5` | **D205**: (1) inserts builtin rows for pf2e/dnd5e/generic character+creature v1 from `app/sheets/builtin/**` (digest computed); (2) explodes each **non-builtin** `game_system_schemas` row's `creature`/`npc` section into one `generated` creature v1 definition (groups → fields, int/str/enum map 1:1; `views.block` = one `property` per field); (3) for every `lore_entries` row with `stats IS NOT NULL`, `deleted_at` any, `entry_type IN (npc, creature)` and a legacy envelope (`schema_version` key present): inserts a creature sheet with `data` from an **inline frozen copy** of the 12-key legacy map, `field_visibility {"*": public→table, gm→gm, player_private→gm}` (D259), `source_ref {"legacy": <old envelope>}`, version 1 + one `conversion` version row. Leaves `stats` untouched (projection rebuilt lazily, §3.4). Downgrade: deletes `source='generated'` definitions and sheets with `source_ref ? 'legacy'` |
| `11c3d4e5f6a7` | reserved | — | only if Wave B finds it needs a column |
| `11d4e5f6a7b8` | 12 | `11c3d4e5f6a7` | `shelf_reveals.kind` TEXT NOT NULL DEFAULT 'handout' CHECK IN ('handout','stat_block'): a stat block's live showing (D206) opens nothing else on its page; `piece_label` "Stat block" is display only |
| next free | next release | — | cleanup: drop `game_system_schemas`, the legacy envelope shim (was reserved as `11d4e5f6a7b8`) |

Parallel lanes may add migrations tonight: every lane-11 PR re-points `down_revision` at the head it merges onto.

### 3.2 The definition document (validated by Pydantic; JSON Schema published)

Files: `webapp/backend/app/sheets/definition_model.py` (Pydantic v2 models, `extra="forbid"`), and the committed
`webapp/backend/app/sheets/definition.schema.json` generated from `model_json_schema()`; a test fails if the
committed file is stale.

```jsonc
{
  "sheet": { "id": "pf2e-character", "system": "pf2e", "entity_kind": "character", "version": 1,
             "name": "Pathfinder 2e character (Remaster)",
             "licence": { "id": "orc", "name": "ORC License", "url": "…", "notice": "…" } },
  "scales":  { "pf2e": { "names": ["untrained","trained","expert","master","legendary"], "bonus": [0,2,4,6,8] } },
  "tables":  { "xp_per_level": { "1": 0, "2": 1000 }, "…": {} },           // map; numeric keys as strings
  "repeat":  { "abilities": { "keys": ["str","dex","con","int","wis","cha"],
                              "labels": { "str": "Strength" }, "params": { "str": { "short": "Str" } },
                              "fields": { "mod": { "type": "modifier", "min": -5, "max": 7, "label": "$label" } } } },
  "fields":  { "<path>": FieldDef, … },
  "entries": { "<kind>": { "row": { "<name>": FieldDef } } },          // per-row sheet-owned fields, §5.4
  "modifiers": [ Modifier, … ],
  "generators": { "<path or glob>": { "methods": [ Method, … ] } },
  "steps": [ { "id": "ancestry", "label": "Ancestry", "fields": ["ancestry"], "choose": [ Choose, … ] } ],
  "advancement": { "kind": "xp" | "milestone", "mode": "reset" | "cumulative",
                   "current": "xp.current", "next": "xp.next", "level": "level",
                   "on_level": [ { "op": "add", "path": "xp.spent", "value": "1000" } ] },
  "levels": { "<n>": Level, … },
  "rests":  { "long": { "label": "Long rest", "hint"?: "8 hours", "ops": [ ResourceOp, … ] }, "session": { "ops": [ … ] } },
  "actions": { "basic": [ { "name": "Stride", "cost": "one", "text": "…" } ] },   // D209, plus entries' own
  "views": { "sheet": [ Page, … ], "sheet_editions"?: { "<edition>": [ Page, … ] }, "block": [ BlockItem, … ] },
  "reveal": [ { "id": "identity", "label": "Name, level and traits", "fields": ["name","level","rarity","size","traits"] },
              { "id": "strikes_names", "label": "Strikes: names only", "fields": ["strikes[*].name"] } ],
  "reminders": [ { "title": "Proficiency", "text": "Untrained +0 · Trained 2 + level · …" } ],
  "project_from": { "character": { "<creature path>": "<expr over the character>" } },   // creature defs only
  "legacy_map": { "armor_class": "ac", "hit_points": "hp.max", "creature_level": "level", "…": "…" },
  "draft_fields": ["level","traits","perception","skills","abilities.*.mod","ac","saves.*.value","hp.max","speed","strikes","abilities_text"],
  "imports": {}, "exports": {}, "migrations": []                        // accepted, ignored until phase 2
}
```

**FieldDef** common keys: `type` (the §5.1 list + `derived_rows`), `label`, `hint`, `group`, `when` (expr),
`audience` (`table|party|gm`), `locked` (bool), `generator` (id into `generators`), `selectors` (list of dotted
names, e.g. `["checks.save","checks.reflex"]`), `required` (creation). Per type: `int|number` min max step default;
`modifier` min max default; `str|text` max_length; `richtext` **wiki_section** (read-only on the sheet, D81);
`bool` default; `enum` `choices` | `from` (a pack kind) + `free: true` (Q10); `tags` choices|from; `quantity`
unit min; `die` steps; `percentile` derive; `dice_expr` (kept as text; never rolled in play); `resource`
`max_expr` | `max` source, `min`, `reset`; `track` size labels segments; `rank` `scale`; `dots` max;
`action_cost`; `rows` `row` (FieldDef map) min max sort; `entries` `kinds` `row`? `filter` (expr, `entry.*`/`row.*`);
`computed` `expr` `round` (`down|up|nearest`) `overridable` `derivation` (list of `label` or `{label, note}`)
`stack` (`bonus|flat`); `derived_rows` `over` (list path) `where` (expr) `columns` {name: `{expr, derivation?}`}.

**Modifier**: `{ "id", "label", "target": glob, "mode": "add|multiply|override|upgrade|downgrade|cap",
"value": expr, "when": expr?, "stack": "status|circumstance|item|untyped|<any>", "source"? }`. Sources:
the definition, a resolved entry's `fields.modifiers` (same shape; `when` may use `row.*`, `entry.*`), a
condition's resolved entry. `target` glob (`*` = one segment) matched against each field path **and** its
`selectors`.

**Method** kinds: `array {values, assign:"free"}`, `point_buy {budget, floor, ceil, cost}`,
`roll {expr (dice), times, assign, reroll:"none"|"once"|"any", per_level?}`, `boosts {steps, free, cap, partial_above}`,
`fixed {expr}`. **Choose**: `{ "choose": N, "from": "<list path>" | {"kind","category","level_max"} }`.
**Level**: `{ "hp"?: expr|{"generator": id}, "grants"?: [slug…], "boosts"?: N, "choose"?: [ {kind:"feat",category}|{kind:"skill_increase",max_rank}|{kind:"asi_or_feat"} ] }`;
the class entry's `fields.levels[n]` is **merged** into `levels[n]` (class features and class-specific
choices live on the class entry, where Foundry's class items already carry them).

**Views.sheet**: `[{ "page": "Statistics", "id": "stats", "when"?: expr, "layout"?: "flow"|"sheet", "columns"?: 1..3 (a "sheet" page; default 3), "groups": [{ "title", "columns"?, "column"?: 1..3, "span"?: 1..3 (a "sheet" page; column + span - 1 <= the page's columns), "audience_group"?: bool, "blocks": [{ "field": path|glob, "layout"?: "row" } | { "text": "…" }] }] }]`.

**Paper pages, group styles, rules editions (#1513).** Owner's direction: a character sheet is laid out as the system's own paper sheet, without its artwork, so a player moving from pen and paper is not confused.
- A page's `layout` may be `"paper"`: one CSS grid of `columns` (1..12, default **12**; a `"sheet"` page stays 1..3). A group on a paper page sets `"area": { "col": 1..12, "span"?: 1..12 (default 1), "row"?: int >= 1, "rows"?: int >= 1 (default 1) }`. Without `row` groups flow in definition order (`grid-auto-flow: row dense`); a group with no `area` takes the full width. Validator: `area` only on a paper page; `col + span - 1 <= columns`; `column`/`span` stay valid only on a `"sheet"` page. The DOM is definition order (authors list groups in reading order) and on a phone the grid is one column in that order. Edit mode keeps the flow layout.
- A group's `style` (sheet and paper pages): `"default" | "compact" | "box" | "boxes"`; `compact: true` is an alias of `style: "compact"`. `box` draws the group's figure as a paper stat box (value large, label small under it, hairline border, derivation behind the value as in compact rows); a group holding exactly `X.mod` and `X.score` is one tile, the modifier big and the score in a small oval. `boxes` is a wrapping row of such tiles, one per field. Each tile is a `group` named by its label; the group's `title` stays for screen readers.
- `views.sheet_editions` maps a rules edition to a replacement page list. For D&D 5e the frontend uses `sheet_editions[campaign.dnd5e_rules]` ("2014" or "2024") when present, else `sheet`. Each edition's pages are validated exactly like `sheet` (error paths read `views.sheet_editions.<edition>[i]…`); server-side readers that enumerate view fields (audience groups, level-up "what changed") consider every edition.
- The rules footer (reminders) is a `<details>` closed by default ("Rules on this sheet"); the licence notice stays visible outside it.
**Views.block** (Fantasy Statblocks vocabulary): items of `type` `heading|traits|inline|property|table|saves|list|text|rule`,
each with `field`/`fields`, `label`, `conditioned` (absent when empty), `group` (a `reveal` id — ties the line to Show the table).
D208: views carry **no product explanations**; `hint` renders only in creation/level-up/dialogs.

**Validator** (`app/sheets/validator.py: validate(definition, *, existing_versions, fixtures) -> Report`),
errors stop the definition, warnings do not:

| # | Check | Severity |
|---|---|---|
| 1 | Pydantic structure; `sheet.system`/`entity_kind` match the pack; size ≤ 512 KiB; ≤ 2,000 fields after repeat expansion; expr ≤ 2,000 chars; depth ≤ 64 | error |
| 2 | every expression parses (computed, when, max_expr, filter, modifiers value/when, derivation notes, derived_rows, project_from, levels.hp, advancement) | error, with offset |
| 3 | every `@path` resolves (after `$` expansion) to a declared field, `@tables.*`, `@ext.*`, `@entries.<entries field>…`, `@conditions.<slug>.value`; `lookup`/`step` name a table; `rank`/`rank_name` take a `rank` field; unknown → did-you-mean (Levenshtein ≤ 2 over paths) | error |
| 4 | no dice in computed/when/max_expr/modifiers/filter/derived_rows | error |
| 5 | no cycles among computed + `when` + modifier edges (value/when deps → target) | error, names the cycle |
| 6 | `derivation` length == number of top-level `+`/`-` terms of `expr` | error |
| 7 | views/reveal/generators/steps/levels reference existing fields/generators | error |
| 8 | pack version > every existing version for (system, kind) | error |
| 9 | block view has a `heading`; `reminders` non-empty; no `imports.generic` (for a system with generic sheets); licence missing a notice when id ∈ orc, cc-by-* | warning |
| 10 | fixtures evaluate to their expected values | error (definition refused) |

### 3.3 Entries and reference `fields`

Sheet `entries` row:

```json
{ "id": "uuid", "field": "inventory", "kind": "item",
  "ref": { "pack_id": "…", "entry_id": "…", "slug": "longsword", "name": "Longsword", "kind": "item",
           "pack_name": "Pathfinder Player Core", "licence_id": "orc" } | null,
  "name": "Longsword",
  "snapshot": { "fields": { … }, "level": 0, "traits": ["versatile-p"], "summary": "…", "at": "iso" },
  "fields": { "qty": 1, "where": "held", "equipped": true, "invested": false, "prepared": false, "expended": false, "notes": "" },
  "overrides": { }, "added_at": "iso", "added_by": "uuid" }
```

Resolution on read (server, `sheet_service.resolve_entries`): by `entry_id` if the record exists, its pack is
`active`, and the pack is instance-scope or this campaign's; else by `(pack_id, kind, slug)` (re-imports replace
ids); else **gone** → the row reads from `snapshot` + `name`, flagged `gone: {reason: "disabled"|"removed"|"missing", pack_name, when}`
(IS-411). `snapshot` is refreshed whenever resolution succeeds on a save. `ref: null` = a hand-typed row.
Effective entry fields = `snapshot.fields` or live `fields`, with row `overrides` merged over.

`reference_entries.fields` per kind (filled by adapters; what an adapter cannot map stays in `extra`):

| kind | PF2e (`foundry_maps/pf2e.py`, Foundry `system.*`) | 5e (`open5e.py`, SRD 5.2.1) |
|---|---|---|
| item | `category` (weapon/armor/shield/gear/consumable/worn), `price_cp`, `bulk` (L = 0.1), `level`, `usage`, weapon `{group, category, damage {dice, die, type}, traits, range, reload, hands}`, armor `{ac_bonus, dex_cap, check_penalty, speed_penalty, strength}`, `runes {potency, striking, property[]}`, `modifiers[]` | `category`, `cost_cp`, `weight_lb`, weapon `{category, damage {dice, type}, properties, range}`, armor `{base_ac, dex_cap, str_min, stealth_disadvantage}`, `modifiers[]` |
| spell | `rank`, `traditions`, `actions` (action_cost), `range`, `area`, `targets`, `duration`, `defense`, `cantrip`, `focus` | `level`, `school`, `casting_time`, `range`, `components`, `duration`, `concentration`, `ritual`, `classes` |
| feat | `level`, `category` (ancestry/class/general/skill/archetype/classfeature), `prerequisites[]`, `actions`, `traits`, `modifiers[]`, `grants[]` | `category` (origin/general/fighting_style/epic_boon), `prerequisites` |
| class | `hp`, `key_attribute[]`, `perception`, `saves {fortitude, reflex, will}`, `skills {trained[], additional}`, `attacks`, `defenses`, `spellcasting`, `levels {n: {grants, choose}}` (from `classFeatLevels`, `skillFeatLevels`, `skillIncreaseLevels`, `generalFeatLevels`, `ancestryFeatLevels`, items' levels) | `hit_die`, `primary_ability`, `saves[]`, `skill_choices {choose, from}`, `levels {n: {grants, choose}}`, `subclass_level` |
| ancestry / heritage | `hp`, `size`, `speed`, `boosts[]`, `flaws[]`, `languages`, `traits`, `vision`; heritage: `ancestry`, `modifiers[]` | species: `size`, `speed`, `traits[]` (as grants) |
| background | `boosts[]`, `skills[]`, `lore`, `feat` | `ability_scores[]`, `feat`, `skills[]`, `tool`, `equipment` |
| condition | `value` (bool/valued), `modifiers[]` (e.g. frightened: `{target:"checks.*", mode:"add", value:"-row.value", stack:"status"}`) | `modifiers[]`/text |
| action | `actions`, `traits`, `trigger`, `requirements` | `casting_time`-like cost, text |
| creature | a **creature-definition `data` document** (the block's source values) | same |

The native `.qbpack` record gains an optional top-level `fields` object (passed through, validated against the
system's definition `entries.<kind>` shape where one exists; failures go to `extra.unvalidated_fields` with a warning, as `stats` does today).

### 3.4 The expression language (one grammar, two implementations)

Python: `webapp/backend/app/sheets/expr.py` (lexer, Pratt parser → AST, compile/check) + `evaluator.py`.
JS: `webapp/frontend/src/sheets/expr.js` + `evaluate.js`. No `eval`, no regex-to-code, no dependency.

**Lexical**

| Token | Pattern | Notes |
|---|---|---|
| NUMBER | `[0-9]+(\.[0-9]+)?` | no exponent, no leading `.` |
| STRING | `"…"` or `'…'`, escapes `\\ \" \' \n` | |
| IDENT | `[A-Za-z_][A-Za-z0-9_]*` | keywords: `and or not true false null row entry it` |
| PATH | `@` seg ( `.` seg \| `[*]` )* ; seg = IDENT \| INT \| `$` \| `$`IDENT | `$`/`$name` only inside `repeat` templates; substituted at **compile** time (`$`=key, `$name`=param, `$label`=label) |
| LOCAL | `row` \| `entry` \| `it`, then ( `.` seg )* | only where bound (§ below) |
| OP | `+ - * / % ( ) , == != < <= > >=` | |
| DICE | NUMBER immediately followed by `d`+digits, or an IDENT matching `^d[0-9]+$` in operand position | always a compile error `dice_not_allowed` in expressions |

**Grammar** (precedence low → high; binary ops left-assoc; comparison non-associative):

```
expr    := or
or      := and ( "or" and )*
and     := not ( "and" not )*
not     := "not" not | cmp
cmp     := add ( ("=="|"!="|"<"|"<="|">"|">=") add )?
add     := mul ( ("+"|"-") mul )*
mul     := unary ( ("*"|"/"|"%") unary )*
unary   := ("-"|"+") unary | primary
primary := NUMBER | STRING | "true" | "false" | "null" | PATH | LOCAL
         | IDENT "(" [ expr ( "," expr )* ] ")" | "(" expr ")"
```

**Values and null rules.** Types: number (IEEE-754 double on both sides — Python evaluates with `float`), string,
boolean, null, list (only from `[*]` paths and `derived_rows`). A missing path → `null`. Arithmetic coerces:
number → itself, `true/false` → 1/0, `null` → 0, string → 0. `a / 0` → 0. `a % b` is **floored**
(`a - b*floor(a/b)`; JS must not use `%` directly); `% 0` → 0. Any comparison with a `null` side → `false`
(including `!=`); mixed-type comparisons → `false`; strings compare by code point. Truthiness (for `not`, `and`,
`or`, `if`): `false`, `null`, `0`, `""` are false. `and`/`or` short-circuit and return booleans. String `+`
string concatenates; string `+` anything else → the arithmetic rule. Output normalisation: a number whose value is
integral is emitted as an int; others rounded to 6 decimals for comparison (fixtures compare with 1e-9 tolerance).

**Functions** (unknown name or wrong arity = compile error):

| Function | Semantics |
|---|---|
| `floor(x)`, `ceil(x)`, `abs(x)` | as usual |
| `round(x)` | half **away from zero**: `sign(x)*floor(abs(x)+0.5)` (never Python's banker's `round`, never JS `Math.round`) |
| `min(a, …)`, `max(a, …)` | ≥1 arg; `null` args ignored; all null → `null`; a single list arg reduces the list |
| `clamp(x, lo, hi)` | `min(max(x, lo), hi)` |
| `if(c, a, b)` | lazy |
| `lookup("table", key, default?)` | exact key (`key` number → `str(int)` when integral); missing → `default` or `null` |
| `step("table", key)` | value of the greatest numeric table key ≤ key (level → proficiency bonus, XP thresholds) |
| `rank(@p)` | `scales[p.scale].bonus[ordinal]`; `@p` must be a `rank` field (static) |
| `rank_name(@p)` | the scale name, for derivation notes |
| `sum(list, per?)`, `count(list, cond?)`, `any(list, cond)`, `all(list, cond)` | per-element `per`/`cond` evaluated with `it`, `row`, `entry` bound |
| `has("kind", "slug")` | any entry row or condition of that kind and slug, resolved or gone |
| `concat(a, …)`, `str(x)`, `signed(x)` | strings; `null` → `""`; `signed(3)` = `"+3"`, `signed(0)` = `"+0"` |

**Paths.** `@a.b.c` reads the flat `data` key `a.b.c`, or the evaluated value of computed `a.b.c`, or a resource
sub-value (`@hp.current`, `@hp.max`, `@hp.temp`, `@dying`), or `@conditions.<slug>.value`, `@tables.<t>.<k>`,
`@ext.<name>` (server-injected: `xp_awarded`, `milestone`, `level_waiting`). Effective values reflect
modifiers of mode `upgrade|downgrade|override` on source fields (rank upgrades). **List paths**:
`@entries.<entries field>[*]` → rows (each exposing `id, kind, name, fields, entry`), so
`@entries.inventory[*].fields.qty` is a list; `@<rows field>[*].<col>` likewise; `@<derived_rows>[*].<col>`.
**Bindings**: `row.x` = the row's sheet-owned `fields.x`; `entry.x` = the effective entry fields; `it` = the
element. Bound in `sum/count/any/all` per-args, an `entries` field's `filter`, `derived_rows.where/columns`, and
modifiers carried on an entry.

**Evaluation order.** Compile once per `(definition_id, digest)` (LRU cache, both sides). Topological order over
computed fields; `when` gates presence (absent → `null` to dependents); modifiers collected, then per field:
base expr → `add` stacked → `multiply` → `cap` → `override`; then a manual `overrides[path]` wins if the field is
`overridable`. **Stacking**: `stack:"bonus"` (PF2e) — per stack type the highest bonus and the lowest penalty
apply, `untyped` all apply; `stack:"flat"` (5e) — all sum. `round` applies last.

**Errors.** Compile-time only (validator): `{code: parse|unknown_function|arity|dice_not_allowed|bad_path|unknown_path|not_a_rank|unknown_table|cycle|derivation_terms, message, at: offset, path}`.
Runtime **never throws**: anything unexpected yields `null` and appends `{path, code: "runtime"}` to `errors`.

**Dice grammar** (generators/rolls only, server-side, `app/sheets/dice.py`, no library): after substituting
`@paths` with numbers: `term := INT? "d" INT ( ("kh"|"kl"|"dh"|"dl") INT )?  |  INT`, `expr := term (("+"|"-"|"*") term)*`.
RNG `secrets.SystemRandom`, injectable for tests. Each roll records every die with `dropped`.

**Evaluator signature (both languages)**

```
evaluate(definition, sheet={data, entries, resources, overrides}, reference={entry_id: {kind, slug, name, fields}}, ext={})
  -> { "values": { path: value },            // computed + effective source + resource maxes; derived_rows as lists
       "derivations": { path: { "total": 23,
                                "terms": [{"label":"10","value":10},{"label":"Dex","value":4},
                                          {"label":"Prof","value":8,"note":"Trained"},{"label":"Item","value":1}],
                                "modifiers": [{"label":"Frightened 1","value":-1,"stack":"status","applied":true}],
                                "override": null | {"value": 25, "reason": "…", "computed": 23} } },
       "absent": [ path, … ],                // fields whose `when` is false
       "errors": [ {path, code} ] }
```

### 3.5 The shared fixture format and where it lives

**Location: `webapp/backend/app/sheets/`** — not a repo-root `shared/`. Reasons: the builtin definitions
must ship in `backend-prod` (D220) and the Dockerfile copies only `webapp/backend/` there
(`Dockerfile:89`); the frontend image never runs tests (`frontend-builder` just builds); CI runs both suites from a
full checkout (`.forgejo/workflows/ci.yml:61-71,146-155`), so the frontend test reads the backend directory by a
relative path. **Local-loop caveat**: the frontend container must mount `webapp/` (e.g. `-v <repo>\webapp:/w -w /w/frontend`
+ the `qb-fe-modules` volume at `/w/frontend/node_modules`), not `webapp/frontend` alone; say so in the delegate spec.

```
webapp/backend/app/sheets/
  builtin/pf2e/character.json  creature.json  fixtures/*.json
  builtin/dnd5e/character.json creature.json  fixtures/*.json
  builtin/generic/character.json creature.json fixtures/*.json
  conformance/expr/*.json      # expression-level
  conformance/sheet/*.json     # whole-sheet
```

Python: `tests/test_sheet_conformance.py` parametrises over every file. JS:
`src/sheets/conformance.test.js` reads the same files with `fs` via
`fileURLToPath(new URL("../../../backend/app/sheets/", import.meta.url))`; **no skipping** if missing — a
missing dir fails the test.

Expression case file:

```json
{ "name": "arithmetic and nulls",
  "cases": [
    { "expr": "1 + 2 * 3", "expect": 7 },
    { "expr": "-7 % 3", "expect": 2 },
    { "expr": "round(-2.5)", "expect": -3 },
    { "expr": "@a.b + 1", "context": { "data": {}, "tables": {}, "ext": {} }, "expect": 1 },
    { "expr": "@a.b > 0", "context": { "data": {} }, "expect": false },
    { "expr": "4d6 + 1", "error": "dice_not_allowed" },
    { "expr": "min(", "error": "parse" } ] }
```

(`context` = `{data, tables, scales, ext, locals?: {row, entry, it}}`; paths resolve against `data` only.)

Sheet case file (also the pack `sheets/fixtures/*.json` format; `definition` may be omitted inside a pack/builtin dir):

```json
{ "name": "Ossian Vale, Rogue 6 (the drawing)",
  "definition": "pf2e/character" | { …inline… },
  "data": { "level": 6, "abilities.dex.mod": 4, "proficiency.armor.light": 1, "…": "…" },
  "entries": [ … ], "resources": { "hp": { "current": 51 }, "conditions": { "frightened": { "value": 1 } } },
  "overrides": {}, "reference": { "<entry_id>": { "kind": "item", "slug": "leather-armor", "name": "Leather armor", "fields": { … } } },
  "ext": { "xp_awarded": 340 },
  "expect": { "values": { "ac": 23, "saves.reflex.total": 15, "hp.max": 68, "perception.total": 12 },
              "derivations": { "ac": [["10", 10], ["Dex", 4], ["Prof", 8], ["Item", 1]] },
              "absent": ["spellcasting"] } }
```

Minimum conformance set (PR 2): ≥ 80 expression cases (every operator, precedence, every function, every null
rule, floored `%`, `round` halves ±, division by zero, short-circuit, list paths, bindings, `$` expansion, each
error code) and ≥ 6 generic sheet cases; PR 5a/5b add ≥ 6 fixtures each for PF2e and 5e built from the drawing's
numbers (Ossian: AC 23, Fort +12, Ref +16 → +15 frightened, Will +12, Perception +12, Class DC 22, HP 68, rapier
+13 / 2d6+4 P; Tam: AC 18, HP 31, prof +2, Athletics +5; Odile as a creature block).

### 3.6 The generic definition (`builtin/generic/character.json`, `creature.json`)

Fields: `name` str; `concept` text; `attributes` rows `{label str, value str}`; `resources` rows
`{label str, current int, max int}`; `tracks` rows `{label str, size int, filled int}`; `saves_skills` tags (free);
`inventory` rows `{name str, qty int, notes text}`; `formulas` rows `{label str, formula dice_expr}` (text, never
rolled); `notes` richtext `wiki_section: "Notes"`. No computed fields, no modifiers. Creature: same fields,
`audience: gm` by default. Views: one page "Sheet". Generic rows are **source** (versioned); only the definition's
`resource`/`track` types are hot.

### 3.7 Visibility and permissions

- Roles (`sheet_service.access(db, sheet, user) -> Access`): **gm** (campaign GM), **owner** (plays a character
  whose `lore_entry_id` = the page; characters only), **member**, **none**. Admins get nothing inside a campaign.
  The page's own audience gates everything first (a sheet on a page you cannot read is 404).
- Edit: character — owner edits source, entries, resources, visibility of their own fields; GM edits all and may
  lock; creature — GM only. Locked paths refuse non-GM writes with 403 `{"detail": "Level & XP are locked by the GM."}`.
- Effective audience of a path: `field_visibility[path]` → `field_visibility[<its view group id>]` →
  `field_visibility["*"]` → FieldDef `audience` → kind default (character **party**; creature **gm**). Intersected
  with the page audience. **The owner always reads every field of their own sheet** (Q5): the owner's picker
  offers table/party/mine(= "just you and the GM")/chosen; the GM's adds gm but not on a character's fields.
- Server filtering (`sheet_service.filter_for(viewer)`) removes hidden paths from `data`, `values`,
  `derivations`, `resources`, entries (by their field) and `derived_rows` columns before sending; derived values
  whose sources are hidden are shown if their own audience allows (documented; the GM hides the result, not only
  the input).
- **Projection** (`LoreEntry.stats`), written by `sheet_service.write_projection(sheet)` synchronously on every
  versioned save **and** hot write (evaluation is milliseconds; measure in PR 3 — if p95 > 20 ms, debounce via a
  Celery countdown task):

```json
{ "kind": "sheet", "system": "pf2e", "entity_kind": "creature", "definition_version": 1,
  "sheet_id": "…", "computed_at": "iso",
  "summary": "Creature 4 · Unique · Medium · Human · AC 21 · HP 44/58",
  "block": [ { "type": "heading", "text": "Odile Marsh", "level": "Creature 4", "group": "identity", "fields": ["name","level"] },
             { "type": "property", "label": "Perception", "text": "+11; low-light vision", "group": "perception", "fields": ["perception.total","senses"] } ],
  "values": { "level": 4, "ac": 21, "hp.max": 58, "hp.current": 44 },
  "visibility": { "<path or group>": audience_json } }
```

  **PR 12** adds `definition_id`, `definition_name` and `hot: {hp: {path, label, current, max, temp}, conditions: [{slug, name, value, until?}]}`
  (the table card's; dropped by `for_viewer` for anyone but the GMs and the owner); a `table`/`list` line over one rows field keeps
  `rows` (each row's printed cells) and `columns`, and `visibility` carries `<field>[*].<column>`, so a reader shown some columns
  (Strikes: names only) reads those; block items' `*` globs expand to the fields they name.
  Every reader goes through `sheet_projection.for_viewer(stats, viewer)` (drops lines/values the viewer can't see;
  legacy envelopes keep today's `_filter_stats` rule). `values` is kept so today's readers (Article margin,
  `CardFace.statsOf`, `Preview`) keep working until PRs 9/12 move them to `block`. The summariser and
  generation pipeline (GM scope) read it unfiltered; search indexes only lines visible to `table`/`party`.
  A legacy envelope is rebuilt lazily on first read of the entry, plus `python -m app.cli sheets rebuild-projections`
  (idempotent) run by the worker at start-up.

### 3.8 The API

All errors `{"detail": "…"}` (validation may add `"errors": [{path, message}]`). New router
`app/routers/sheets.py` mounted at `/api/campaigns` (like `parties`), schemas in `app/schemas/sheets.py`, service
`app/services/sheet_service.py`, definitions `app/services/sheet_definitions_service.py`.

**SheetOut** (every read/write returns it, filtered for the reader):

```jsonc
{ "id", "lore_entry_id", "campaign_id", "status": "active"|"creating",
  "system": {"id","key","short_name"}, "entity_kind",
  "definition": {"id","version","status","latest_version","name","licence"},
  "data", "entries": [row + {"entry": {...effective...}|null, "gone": null|{reason, pack_name, when}}],
  "resources", "overrides", "values", "derivations", "absent",
  "visibility": {path: audience_wire} | null,          // editors only (to_wire, with names)
  "locked_paths", "rolls_log": [...] | null,           // editors only
  "prose": { "<wiki_section>": "markdown" },           // D81, read from the page, filtered like the page
  "advancement": {"mode":"xp"|"milestone","xp_current","xp_next","level","level_waiting": bool,"level_why": str|null} | null,
  "access": {"role","can_edit","can_edit_visibility","can_lock","can_level","can_project","can_reveal","can_rest"},
  "version", "resources_rev", "updated_at", "updated_by": {"id","name"} | null,
  "notices": [ {"licence_id","text"} ] }               // definition + entries' licences (D64)
```

| # | Method, path | Auth | Request | Response | Wave / PR |
|---|---|---|---|---|---|
| 1 | GET `/api/sheet-definitions/{definition_id}` | signed in | — | `{id, system_key, entity_kind, version, status, source, name, licence, definition}`; `Cache-Control: private, max-age=31536000, immutable` (by id+digest ETag) | A / 3 |
| 2 | GET `/{cid}/sheet-definitions` | member | — | `{character: DefSummary, creature: DefSummary, generic: bool}` for the campaign's system | A / 3 |
| 3 | GET `/{cid}/lore/{eid}/sheet` | reads the page | — | SheetOut, or 404 `{"detail":"This page has no sheet."}` | A / 3 |
| 4 | POST `/{cid}/lore/{eid}/sheet` | GM; or owner of a `player_character` page | `{data?, entries?}` (kind from page type; others 422 "A settlement has no sheet: a person or a creature does.") | 201 SheetOut; 409 if one exists | A / 3 |
| 5 | PATCH `/{cid}/sheets/{sid}` (autosave, D40) | editor | `{expected_version, data?: {path: value\|null}, entries?: {add?: [{field, ref?: {entry_id}, name?, fields?}], update?: [{id, fields?, overrides?}], remove?: [id]}, overrides?: {path: {value, reason}\|null}, visibility?: {path: AudienceIn\|null}, locks?: {path: bool}, resources_rev?, summary_hint?}`. A list in `data` is saved whole; unless `resources_rev` is the sheet's own, its rows keep the *hot columns* (uses spent) the sheet has now (#1708) | 200 SheetOut; **409 `{detail, current: SheetOut}`**; 422 unknown path/type/range (`errors`); 403 lock / not editor | A / 3 |
| 6 | POST `/{cid}/sheets/{sid}/entries` | editor | `{field?, ref: {entry_id}, fields?}` (no version: append-only; used by the picker and "Add to a sheet") | 201 SheetOut (versioned save) | A / 3 |
| 7 | POST `/{cid}/sheets/{sid}/resources` (hot) | GM; owner (character) | `{ops: [{path, op: "set"\|"add"\|"reset", value?, part?: "current"\|"temp"}]}`; conditions: `{path:"conditions.frightened", op:"set", value:{value:1, ref?:{entry_id}, until?}}` / `null` removes; **PR 11:** one row's *hot column* `{path:"spells", row:"<row id>"\|<rows index>, column:"expended", op, value, name?}` (`name` is the row's name, for a list whose rows have no id: the row is found by it if the list has moved since, 409 if it can't be, #1708) — only a column some rest's `rows` op resets | `{resources, resources_rev, values, derivations, absent, rows: {list: {row id or index: {column: value}}}}` (filtered). Row lock `SELECT … FOR UPDATE`; no version; projection refreshed | A / 3, 11 |
| 8 | GET `/{cid}/sheets/{sid}/resources?since_rev=` | reads the sheet | — | 200 same as #7, or 304 when unchanged (table poll) | A / 3 |
| 9 | GET `/{cid}/sheets/{sid}/versions` | editor | — | `[{id, number, kind, summary, created_at, updated_at, author: {id,name}}]` | A / 3 |
| 10 | POST `/{cid}/sheets/{sid}/versions/{vid}/restore` | editor | `{expected_version}` | SheetOut (new `restore` version). What happened at the table since stays: hot columns, and damage (current hit points move with the maximum). Each field keeps the more private of its two audiences (#1708, D408) | A / 3 |
| 11 | GET `/{cid}/sheets/{sid}/export` | reads the sheet | `?format=questboard` | `{format:"questboard-sheet", format_version:1, system, entity_kind, definition_version, data, entries (with ref), resources, overrides, rolls_log?, exported_at}` filtered; `Content-Disposition` attachment. Print = `@media print` CSS, no route | A / 3 |
| 12 | GET `/{cid}/sheets/{sid}/picker` | editor | `?q=&kind=&field=&level_max=&limit=20` | `{accepts: [kinds], results: [{entry_id, pack_id, name, kind, level, traits, summary, fields, source: {pack_name, licence}}]}` via `search_service` scoped to the campaign's system + visible packs | A / 3 |
| 13 | GET `/{cid}/sheets/editable` | member | `?kind=item` | `[{sheet_id, lore_entry_id, title, entity_kind, fields: [entries fields accepting kind]}]` (IS-433 menu) | A / 14 |
| 14 | POST `/{cid}/sheets/{sid}/rest` | GM; owner | `{rest: <a key of the definition's rests, not "session">, preview?: bool, spend?: {count, rolled}}` (`rolled` = what the table's dice came to; the server rolls nothing, D85) | as #7 + `{rest, label, hint, available, why, changes: [{path, label, before, after, max?, note?, none?, unchanged?, gone?}]}`; 422 unavailable (`why`, e.g. "Ossian has no focus points") or a bad `spend`; no version | A / 11 |
| 14a | GET `/{cid}/sheets/{sid}/rests` | GM; owner | — | `[{rest, label, hint, available, why, changes, spend: {path, label, left, die, each, into} \| null}]` — the Rest… dialog (additive, PR 11) | A / 11 |
| — | hook | — | session status → in progress (`session_service.start_by_recording`, the auto-start task): apply every campaign character sheet's `rests.session` ops (hero points → 1), once per session (`resources._rests.session` = session id, never sent) | — | A / 11 |

**Rest ops (PR 11)**, `definition_model.ResourceOp` (strict): `restore {path, value?}` (a resource or a glob of them, to max or +value, never past max) ·
`set {path, value}` (a resource's current, `<resource>.temp`, or a track) · `rows {path, column, value, where?}` (a column of every matching row of an
`entries`/`rows` list; that column becomes hot) · `condition {slug, add? | remove?}` · `spend {path, into, die, each?}` (5e Hit Point Dice: `count` spent,
`rolled` + `count × each` into `into`, at least `count` — SRD 5.2.1's 1 per die, applied to the typed total). Any op may carry `label` (a glob's line) and `note` (an expression the dialog prints).
| 15 | GET `/{cid}/sheets/{sid}/reveal` | GM | — | `{groups: [{id, label, shown: bool, gm_only: bool}], targets: [{id: "players"\|"discord", can: bool, why?}], playing_session_id}` **PR 12:** + `live_reveal_ids`; a gm-only group is `never:<path>` (a field `audience: gm` in no `reveal` group) | A / 12 |
| 16 | POST `/{cid}/sheets/{sid}/reveal` | GM | `{groups: [id], targets: ["players","discord"]}` | `{shown_groups, reveal_id?}` — sets those groups' fields to **party** for good (D206); if a session is in progress, `handout_service.create_reveal(entry, party, piece_label="Stat block", player_text=<rendered shown lines>)` + dispatch. **PR 12:** stored under the group's id in `field_visibility` (a hand-set audience on a field inside the group gives way); `player_text` = `sheet_projection.lines_text(table_lines(stats))`; Discord through the shelf's `shelf_reveal` event (it carries `player_text`); the live reveal (`shelf_reveals.kind = stat_block`, migration `11d4e5f6a7b8`) opens nothing else on the page and the bell goes only to party members who can read the page | A / 12 |
| 17 | POST `/{cid}/sheets/{sid}/reveal/take-back` | GM | `{groups?: [id]}` (all if omitted) | `{shown_groups, revoked: [reveal id]}`; groups → gm; **every** live stat-block reveal of the page revoked (D238 notifications as for handouts) | A / 12 |
| 18 | POST `/{cid}/sheets/{sid}/project` | GM | `{title?}` | 201 `{lore_entry_id, sheet_id}` — new `npc` page (audience gm) + creature sheet from `project_from.character` evaluated over the character; a copy (IS-421). **PR 12:** + `skipped` (paths whose value did not fit); a definition with no `project_from.character` (generic) copies the source fields both share by path; `source_ref.projected_from` records the sheet and version | A / 12 |
| 19 | POST `/api/sessions/{sid}/shelf/{card_id}/resources` | GM | as #7 | `{resources, hp_max}` on `shelf_cards.resources` (D207 rule cards); ops `hp` (current/temp) and `conditions.<slug>` (no `ref`); max from the record's `stats.values` `hp.max`\|`hit_points`\|`hp`; `ShelfCardOut.resources` | A / 12 |
| 20 | POST `/{cid}/lore/{eid}/sheet/draft` | GM | `{mode: "generate_statblock", note?}` | 201 draft (existing draft pipeline; `draft_fields`; lands in Suggested wiki updates; approval writes the sheet) | A / 7 (server), 14 (Instant NPC UI) |
| 21 | GET `/api/admin/sheet-definitions` | admin | — | `[{id, system_key, entity_kind, version, status, source, pack: {id,name}\|null, sheets_count, fixtures}]` | A / 8 |
| — | pack import response (existing routes) | — | — | + `sheet_definitions: [{file, entity_kind, version, status: "activated"\|"refused", errors, warnings, fixtures: {passed, failed, failures}}]` | A / 8 |
| 22 | POST `/{cid}/sheets/creations` | member (self) or GM (`for_user_id`) | `{character_id?, for_user_id?, name?, lore_entry_id?}` (an existing empty sheet's page) | 201 `{sheet: SheetOut(status creating), steps: [{id, label, fields, choose, done: bool, blocking?: why}]}` | B / 15 |
| 23 | POST `/{cid}/sheets/{sid}/roll` | editor | `{generator, method, step?, level?}` | `{roll: {id, generator, method, expr, results: [{dice: [{sides, value, dropped}], total}], at, by}, reroll_allowed}`; appended to `rolls_log`; 409 `{"detail":"This method allows one roll."}` | B / 15 |
| 24 | POST `/{cid}/sheets/{sid}/finish` | editor | `{expected_version}` | SheetOut + `lore_entry_id` — 422 lists unfinished steps; creates the `player_character` page (title = `data.name`, body = empty `## <wiki_section>` headings, audience table) when none, links `campaign_characters.lore_entry_id` (creating the character if `character_id` was null), status → active, `creation` version | B / 15 |
| 25 | DELETE `/{cid}/sheets/{sid}` | editor | — | 204; only `status='creating'` (409 otherwise) | B / 15 |
| 26 | GET `/{cid}/sheets/{sid}/options` | editor | `?kind=feat&category=general&level=7&step=&q=` | `[{entry_id, name, kind, level, summary, fields, eligible: bool, why?}]` (prerequisites, level, rank rules) | B / 16 |
| 27 | POST `/{cid}/sheets/{sid}/level-up/preview` | GM; owner if `level_waiting` | `{to_level, choices: {step_id: value}, hp?: {method: "roll"\|"fixed", roll_id?}}` | `{steps: [{id, kind, label, options?, chosen?, done}], changes: [{path, label, before, after, why}], valid, missing: [step_id]}` | B / 16 |
| 28 | POST `/{cid}/sheets/{sid}/level-up/apply` | same | preview body + `expected_version` | SheetOut — `level_before` version, apply (incl. `advancement.on_level` ops), `level_up` version, milestone "X reached level n" on the last played session (D210) | B / 16 |
| — | `LoreEntryResponse` | — | — | + `sheet: {id, entity_kind, system_short_name, status, can_edit} \| null`; `stats` = filtered projection | A / 3 |
| — | Members response | — | — | + per character `sheet_id` | A / 14 |
| — | `PATCH /api/campaigns/{cid}` | GM | + `advancement: "xp"\|"milestone"` | | B / 16 |
| — | `LoreEntryCreate/Update.stats` | — | until PR 13: legacy values translated through `legacy_map` into the page's creature sheet (compat shim); after: 422 "Stats are edited on the sheet." | | A / 7→13 |

`@ext.xp_awarded` (D204) = Σ `xp_awards.amount` where `deleted_at IS NULL`, `created_at ≥ sheet.created_at`,
and (`character_id` = a character whose page is this one, or `scope = party` and `party_id` ∈ that character's
current parties, NULL = main). `xp.current` / `xp.next` are definition computed fields (PF2e reset mode
subtracts `xp.spent`; 5e cumulative `step("xp_thresholds", level+1)`); `xp.start` is a GM-locked source field.

**As built in PR 16** (`app/services/sheet_levelup.py`): a NULL-party award also counts for a character in
no party at all (PR 17: one who has never been in any; a character who left their party gets none); `xp.start` was not added (PF2e's `xp.current` is overridable, 5e keeps `xp.base`).
`advancement` gains `next_level`, `max_level` and `level_why` (the sentence for why this reader can't level
the sheet now, the same one route #27 refuses with; null when they can — the page shows it instead of asking
#27 when `access.can_level` is false); `level_waiting` = XP campaign ∧ `xp_current ≥ xp_next` ∧
below the last level, and is not an `@ext` input. Route #27's `hp` step carries `before`, `after` and `gain`
(the sheet's `hp.max` before the level and after all of it, the working What changes reads) and, for a
formula, `why` = the after sum as the sheet words it (D253). `access.can_level` is live: a GM always (a character), the
owner only while waiting and `level` is not GM-locked. Route #23 on an active sheet rolls only `level =
current + 1`, only the level's `hp.generator`, only for someone who may level; once rolled, that roll is the
level's (`hp.method` fixed is refused). Route #27's step ids: `hp`, `features` (class `grants`), then per
`choose` item `feat_<category>` / `skill_increase` / `asi_or_feat` / `boost` (suffixed `_2`… on repeats),
`boost` for `levels[n].boosts`, and `review`; the class entry's `fields.levels[n].choose` replaces the
definition's (its skill increase keeps the definition's `max_rank`, else `tables.skill_rank_max`). Choice
values: a feat `{entry_id}` or `{name}` (Q8), a skill key, boost keys, `{mode:"asi", plus:{key:n}}` or
`{mode:"feat", entry_id|name}`. A general slot takes skill feats; an improvement-or-feat takes its category
and general. `changes` rows are `{path, label, before, after, why}` as printed text, a glob's ≥ 4 rows moving
alike are one "Every other …" row, and a `New` row lists what the level added. Route #28 raises
`hp.current` by the rise in `hp.max`, and the milestone is on the session in progress, else the last completed.

**After lane 11: a milestone campaign's GM hands the level over (D255, #1007).** Two routes, both GM-only and
both answering SheetOut with no version: **#29** PUT `/{cid}/sheets/{sid}/level-waiting` marks the character's
next level as waiting (409 in an XP campaign, at the last level, or for a character nobody plays) and puts a
`level_waiting` row in its player's bell (the bell only); **#30** DELETE the same path takes it back. The
mark is `character_sheets.level_waiting_to` / `_at` / `_by` (migration `c1007a1b2c3d`): table state, not in
`character_sheet_versions` and not in any export. It names the level and counts only while that is the level
after the sheet's own. `level_waiting` is now XP campaign ∧ the XP is there, **or** milestone campaign ∧ the
mark; everything downstream (`level_why`, `access.can_level`, routes #23, #27, #28) reads that one answer, so
the player's path is the XP campaign's. A lock on Level still refuses the player (D256). Route #28 clears the
mark whoever runs it. `access` gains `can_offer_level` (a GM, a milestone campaign, an active character
someone other than a GM plays, below the last level).

### 3.9 Frontend routes, pages and components

| Route | Page | Uses |
|---|---|---|
| `/campaigns/:id/wiki/:entryId/sheet` | `pages/sheet/SheetPage.jsx` (pages = Contents sub-list; `?page=stats\|abilities\|notes\|spells`) | Doc, Contents/OnThisPage, Columns, SaveState, Banner, Busy, Stop, SectionBoundary, Button (`why`), Field, Toggle, Chip, Table, Fold, Menu (Export…, Rest…, Project), Modal, AudiencePicker, useLeaveGuard, useAsync; **Derivation, RankPips, Track, Resource, Dice, Picker** |
| (same, generic definition) | `pages/sheet/GenericSheet.jsx` | Table, Field, Button "Add a row" |
| `/campaigns/:id/wiki/:entryId/sheet/versions` | `pages/sheet/Versions.jsx` | List, Button "Put back", Modal (tier confirm) |
| `/campaigns/:id/characters/new` and `/campaigns/:id/sheets/:sheetId/start` | `pages/sheet/StartCharacter.jsx` | **StepStrip, Dice, Picker**, Choices/Check, Table (point buy), Busy, Banner |
| `/campaigns/:id/wiki/:entryId/sheet/level-up` | `pages/sheet/LevelUp.jsx` | **StepStrip, Picker, Dice, WhatChanges**, Modal |
| Article (`/campaigns/:id/wiki/:entryId`) | `pages/wiki/Article.jsx` + `pages/sheet/Block.jsx` | Block (projection), legend, Button "Show the table…", `RevealByField` Modal (Target), "Open the sheet" |
| Table | `pages/table/CardFace.jsx`, `Preview.jsx`, `TableCard.jsx` | Block, **Resource**, **Track**, Chip (conditions) |
| Rules | `pages/wiki/Rules.jsx` | Menu "Add to a sheet ▾" |
| Members | `pages/Members.jsx` | links "Open the sheet", "Start a character" |
| Instant NPC | `pages/prep/tools/Npcs.jsx` | "Save as a page, with a block" |
| Admin packs | `pages/admin/AdminPacks.jsx` | Table, Banner, Fold (report) |
| Settings → General | `pages/CampaignSettingsGeneral.jsx` | Choices "Levels by XP / by milestone" |

The **eight lane-0 pieces** (`src/ui/<Name>/index.jsx, <Name>.css, states.jsx, <Name>.test.jsx`, CSS ported from
lane9.html lines 69–160):

| Component | Props | Drawn as |
|---|---|---|
| `Derivation` | `total, terms: [{label, value, note?}], modifiers?, override?, collapsible` (a button with `aria-expanded` on a phone — "derivation on tap") | `.der` |
| `RankPips` | `value, scale: string[]` — `aria-label` = rank name; pips decorative | `.rank` |
| `Track` | `value, size, labels?, onChange?, label` — buttons ≥ 44 px when interactive; state in `aria-label` (#364: never via `::before`) | `.track` |
| `Resource` | `current, max, temp?, steps?: [-5,-1,+1], onChange?, label, busy` | `.res` |
| `Dice` | `dice: [{sides, value, dropped}], total?` — dropped die struck + `aria-label` "dropped" | `.dice` |
| `StepStrip` | `steps: [{id, label, state: "done"\|"on"\|"todo"}], onStep?` — done state in `aria-label`, `✓` glyph `aria-hidden` | `.wiz` |
| `WhatChanges` | `rows: [{label, before, after, why}], beforeLabel, afterLabel` | table |
| `Picker` | `query, onQuery, kinds, results, selected, onSelect, renderCard, footer` (list + card beside, one column on a phone) | `.picker` |

JS evaluator: `webapp/frontend/src/sheets/{expr.js, evaluate.js, dice-display.js, index.js}`; used for live
recompute while editing (editors always hold full data, Q5); every save response's server `values` replace the
client's.

---

## 4. The PR plan

Sizes: **S** < 300 changed lines, **M** 300–1,000, **L** 1,000–2,500, **XL** > 2,500 (definitions are mostly JSON).
Every PR: main-deployable, names its coverage rows, adds a `changelog.d/737-lane11-<slug>.<section>.md`
fragment (never `CHANGELOG.md`), runs `ruff==0.4.4 check` + `format --check`, the backend suite, the frontend suite.

| PR | Title | Contents | Rows / tests | Depends on | Size |
|---|---|---|---|---|---|
| **0** | Drawing and coverage follow the decisions | lane9.html: draw **Actions** on Notes & actions and **Rest…** in the header menu (D209); remove D208 lines ("Wayside Table does not roll these…", "Each opens its pack entry", "A field a player keeps…", "Sneak Attack… (D85)"), D210 recap line; Export menu without Foundry. `lane9.py`: IS-423/424/427/429 → deferred (D200), IS-428 note "JSON and Print; Foundry half deferred"; catalogue rows IS-459 Actions, IS-460 Rest…, IS-461 XP-or-milestone choice (CAMP-9/WIKI-19), IS-462 level milestone; rebuild (`sources/build.ps1`), render-check in headless Edge; prototype index tracker. Orchestrator also opens the **phase-2 issue** (D200: Foundry, Pathbuilder, conversion, version-update, CAMP-8/16 note → v5.0.0) | 0 build rows | — | S |
| **1** | Lane 0: the sheet's pieces (#364) | the 8 components above with states + tests; `/design` shows them | — | — | M |
| **2** | The expression language and the evaluator (Python) | `app/sheets/{expr.py, evaluator.py, dice.py, definition_model.py, validator.py, definition.schema.json}`; `builtin/generic/*` + fixtures; `conformance/expr/*`, `conformance/sheet/*`; tests. **No DB** | IS-405 (server), IS-431 (validator), IS-425 (definition) | — | L |
| **3** | Sheets on the server | migration `11a1b2c3d4e5`; models; `sheet_definitions_service` (builtin self-heal, active resolution, cache); `sheet_service` (access, visibility, filter, read, write/validate, entries resolve/snapshot, resources, versions+coalescing, projection, export, picker); router routes #1–12; `LoreEntryResponse.sheet`; `audience_to_json/from_json`; tests incl. visibility per role, 409, locks, hot writes create no version (IS-414), projection filtering for every reader | IS-407/408/414/435/419 (server) | 2 | XL |
| **4** | The evaluator in the browser | `src/sheets/*` + `conformance.test.js` over the backend fixtures | IS-405 (browser) | 2 | M |
| **5a** | Pathfinder 2e definitions | `builtin/pf2e/character.json` (every drawn field: attributes, defenses, HP/dying/wounded/hero, perception, class DC, 16 skills + lores, strikes (derived_rows), feats by level, inventory + bulk, spells page (`when`), conditions modifiers (frightened, off-guard, sickened, clumsy, enfeebled, drained…), levels 1–20 generic table, rests, actions.basic, reminders, reveal groups, advancement reset/1000) + `creature.json` (Monster Core order, `legacy_map`, `project_from`, `draft_fields`); ≥ 6 fixtures from the drawing. ORC notice; no Golarion nouns (deity = free `str`) | IS-431, 434, 412, 413 (data) | 2 | XL (JSON) |
| **5b** | D&D 5e (SRD 5.2.1) definitions | same for 5e (scores → mods, saves, prof by level, skills + passive, hit dice, death saves, spell slots by level, ASI-or-feat at 4/8/12/16/19, cumulative XP, short/long rest, standard array / point buy 27 / 4d6kh3 no re-roll, HP roll-or-fixed); CC BY 4.0 attribution sentence | same | 2 | XL (JSON) |
| **6** | Content with fields | `reference_entries.fields` filled by `foundry_maps/pf2e.py`, `open5e.py` (SRD 5.2.1 document only), `questboard.py` (native `fields` passthrough); kinds `ancestry`/`heritage`; starter scripts extended (D203: Player Core classes/ancestries/heritages/backgrounds/feats/equipment, ORC filter, setting prose stripped; 5e `srd-2024` only); `demo/packs/` + `e2e` + `tests/fixtures` **mini character pack** per system (≈ 60 entries: 3 classes, 3 ancestries, 3 backgrounds, 15 feats, 20 items, 10 spells, 6 conditions), mechanics only, with the licence notice | IS-401 (content), D203 | 3 | L |
| **7** | Today's stat blocks become blocks (D205) and drafts target the block | migration `11b2c3d4e5f6`; lazy projection rebuild + CLI + worker-start task; `validate_entry_stats` → compat shim; import `_validate_stats` → creature definition; drafts `generate_statblock`/`convert_stats` + route #20 over `draft_fields`, approval writes the sheet | D205, IS-432 (server) | 3, 5a, 5b | L |
| **8** | Pack format v2: definitions in packs | importer reads `manifest.sheet_definitions` + `sheets/fixtures`; validator report in the import response; instance scope only; disable/remove a pack → its definitions `deprecated`; export writes them back; route #21 | IS-430, 431 (server) | 3 | M |
| **9** | The sheet page, read | SheetPage (four pages, phone, Contents sub-list, loading / would not load, Not yours, kind with no sheet, reminders + licence foot, prose from the page with Edit on the page, Export JSON, Print CSS), GenericSheet read, Block component; Article "Open the sheet" | IS-400, 402, 404, 405, 415, 425 (read), 426, 428, 434 | 1, 3, 4, 5a | L |
| **10** | Editing | inputs where editable, live recompute, autosave (debounced 800 ms, `expected_version`, SaveState: Saving/Saved at/Not saved + local draft in `localStorage`/Changed elsewhere + See what changed merge), AudiencePicker per group, GM lock, Versions + Put back, generic Add a row, "Make a sheet" on a page with none | IS-406, 407, 408, 425, 435 | 9 | L |
| **11** | From the loaded content, and the hot half | Add to the sheet (Picker), entry rows with From/gone, strikes from inventory, spells by rank (slots, expended, Cast, cantrips, focus, Refocus), conditions (add/remove/value, penalties in derivations), HP −5/−1/+ temp, hero, dying/wounded from the sheet, **Actions** + **Rest…** + session-start refill (D209) | IS-401, 409–414, IS-459, IS-460 | 10 | L |
| **12** | The block, the reveal, and the table | Block on the article (legend, GM lines), Show the table by field + Take it back (routes #15–17, D206), Project to a block (#18), CardFace/Preview/TableCard render `block`, HP/conditions on the card (lore → #7; rule → #19, D207), player side = party-visible lines only | IS-419–422, IS-414 (card) | 9, 11, 7 | L |
| **13** | Old stat block out | delete `StatBlockEditor.jsx` and its schema fetch; Editor.jsx shows "Open the sheet"/"Make a block"; remove the `stats` compat shim (422); `GET /game-systems/{id}/schema` answers from the creature definition or is removed if unused | WIKI-7 seam | 12 | S |
| **14** | Seams and Admin | ADMIN-11 definitions list + upload report UI; WIKI-15 "Add to a sheet ▾" (#13, #6); PREP-2 "Save as a page, with a block" (#20); CAMP-8 "Open the sheet"/sheet_id; **demo seed wave A** (below) + README "Seeded" | IS-430, 432, 433 + demo | 8, 11, 12 | M |
| **15** | Start a character (wave B) | routes #22–25; StartCharacter UI: steps, boosts grid, standard array (drag **and** tap-both), point buy, 4d6 with Dice + kept rolls, fixed, Finished (page made, D202); "Carry on with…" on Members (Q7) | IS-403, 416, 417 | 11, 6 | L |
| **16** | Level up (wave B) | routes #26–28; `@ext.xp_awarded` (D204); Settings → General XP/milestone (IS-461); header "Level n is waiting" (+ GM can always); steps, options with disabled-why, HP roll/fixed (IS-418), skill increase, ASI-or-feat, What changes, version first, milestone (D210, IS-462) | IS-418, 437, 461, 462 | 15 | L |
| **17** | J7 and the demo, wave B | `e2e/j7-a-character.spec.js` (Priya starts a PF2e character: boosts, no dice; Dana shows Odile's block by field at the table, player side checked; Dana awards XP, Priya levels up, What changes, Reach level 2) × desktop/phone/keyboard + axe; e2e seed imports the mini pack; demo seed wave B; README | J7 | 16 | M |

**Parallelism**: `0 ∥ 1 ∥ 2` → `3 ∥ 4 ∥ 5a ∥ 5b` (5a/5b need only the validator) → `6 ∥ 7 ∥ 8 ∥ 9` (9 needs 5a) →
`10` → `11` → `12` → `13 ∥ 14` → **wave A done** → `15` → `16` → `17`. Critical path: 2 → 3 → 9 → 10 → 11 → 12 → 15 → 16 → 17.
Seventeen PRs (plus PR 0). Wave A = 0–14; Wave B = 15–17.

**Demo seed** (`webapp/backend/demo/`, written through the ORM Builder; ≥ 5 of each):
Wave A — PF2e sheets for **Ossian** (Rogue 6, exactly the drawing), **Wren** (Druid, spells page, focus), **Bastian**
(Fighter), **Quill** (Cleric), **Hollis** (the owner's; a "just you and the GM" group and a GM-locked Level & XP),
**Aldous** (retired, still readable); creature blocks for **Odile Marsh** (drawing), 4 more Amberwake NPC/creature
pages (one partly shown to the party, one fully GM-only, one projected from Hesper's old sheet, one converted
legacy block); a gone row (the disabled Salt Crown marginalia pack's item); conditions and hurt HP on two; a rules
creature card on Session 24's shelf with its own HP (D207); version histories of 3–8 rows. A **5e** set needs a 5e
campaign (Q6): **Hollow & Ash** (the prototype's), thin, with Tam Ridley (Fighter 3) + 4 more, the owner a player.
Wave B — a `creating` sheet waiting ("Carry on"), rolls kept on a 5e sheet (4d6 with dropped dice, an HP roll),
Ossian with "Level 7 is waiting" (XP awards reach 1,000), a level-up milestone on Tam.

**As built in PR 17.**

*J7* (`e2e/j7-a-character.spec.js`, six acts × desktop / phone / keyboard, axe on every page and dialog it
reaches, no baseline entry needed). It runs in a campaign of its own, **The Blackfen Warrant** (`identities.json`
`sheets`), not in The Amberwake Accord: Reach level 2 adds a milestone (J6 counts the timeline), showing a block at
the table needs an evening in progress (J0/J2/J6 assert that calendar), and a party award would be Ossian's too.
The seed gives it the PF2e mini pack through the GM's import (read from `tests/fixtures/packs/`, one source) and
Odile Marsh's page and block (the built-in fixture, through route #4), nothing shown. Each project makes its own
character and evening; J7 puts the campaign back before and after (take-back, characters, the XP it awarded, the
evening). The evening is started through the API (J4 walks Start). The brief's J7 says "its dice kept"; the
journey follows this contract's risk table instead (PF2e, no dice) and asserts `rolls_log == []`; the dice are
the backend suites'.

*Found by J7, fixed here* (frontend, with unit tests): **a kept draft the server already holds was sent again.**
Leaving a sheet while its autosave was on the way (or within the 800 ms before it, since leaving sends what is
waiting) left the draft in `localStorage` on the old version; on return it was restored, PATCHed with the stale
`expected_version`, and refused 409 — "Someone else changed this sheet", by the person's own save.
`editState.unsavedOf` now drops from a restored draft whatever the server's sheet already says (values, locks,
row fields, removed rows, a step's choices) and starts from the server's version when nothing is left; a draft
that still differs keeps its old base, so a real change elsewhere is still said. A leave-save that lands also
clears the device's copy. And each of a step's "Choose from the loaded content" buttons now says what it chooses
in its accessible name ("…: Ancestry", "…: Heritage", "…: ancestry feat"): the Ancestry step had three with one name.

*Found by the demo seed, fixed here* (`sheet_levelup.xp_awarded`, with a unit test): PR 16's "a character in no
party at all still gets the NULL-party awards" also caught a character who **had been** in a party and left it
(retired Aldous kept collecting the party's XP: "Level 5 is waiting"). The fallback is now only for a character
who has never been in any party.

*Demo seed wave B* (`demo/sheets.py`, `demo/engine_sheets.py`), each through the service the route calls:
- **XP from the ledger**: with PR 16's `@ext.xp_awarded` every PF2e sheet read the whole ledger (2,700+) and all
  of them were waiting. Each now carries `xp.spent` 1,800; one more member award (Session 23, 60 XP) takes Ossian
  to exactly 1,000 — "Level 7 is waiting" — and nobody else (Wren 900, Bastian/Quill 930, Hollis 980 and locked).
- **Tam's level 3** is `sheet_creation.roll` (level 3's d10, the seed's die through the injectable RNG: 7) then
  `sheet_levelup.apply`: `level_before` + `level_up` versions, the roll in `rolls_log`, the granted feature, and the
  milestone "Tam Ridley reached level 3" — with `session_id` NULL, since Hollow & Ash has no sessions.
- **Two `creating` sheets** (`sheet_creation.start`, then route #5's `creation` choices as the page sends them):
  Perrin Loake in Amberwake (PF2e, from the loaded content, two free boosts left) and Corwin Hale in Hollow & Ash
  (5e, 4d6kh3 × 6 rolled and kept, three placed). So the 4d6 and the HP roll are on two 5e sheets, not one: the
  only place the product *shows* kept 4d6 is a character still being started, and Tam is the drawing's finished
  sheet. Both are cleared 30 days after the seed's date by the product (D249); `--reset` puts them back.

*Not changed: a converted public block is the **table**'s, not the party's.* §3.1's migration row says
`public→party`; PR 7 built `public→table` on purpose (`app/sheets/legacy.py` `AUDIENCE_OF`, mirrored in
migration `11b2c3d4e5f6`, and `test_stat_block_conversion.py` asserts members outside the party still read a
public block): the old `public` envelope was readable by every member, and `party` would take a block away from a
member with no active character at upgrade. Changing it now means changing a merged migration's behaviour and a
visibility rule, so it was left as built and put to the owner, who confirmed it on 2026-10-01 (D259); the
contract's row is corrected.

---

## 5. Questions for the owner (the build proceeds on the recommendation)

**Answered 2026-09-30, every one as recommended:** Q1–Q10 are recorded as **D243–D252**, and the Hit Points
wording question (L11 on the morning page) as **D253** (`docs/design/redesign-surfaces/sources/intro.md`).

**Answered 2026-10-01:** the later build questions L12–L19 are recorded as **D254–D261**. Two went against what
was built: L13 (D255, built in #1007) and L19 (D261, built in #1008).

| # | Question | Options | Recommendation |
|---|---|---|---|
| Q1 | **Character content on real servers.** `STARTERS` is empty, so no server has classes, ancestries, feats or gear, and D203 asks the starters to carry them. | (a) extend the build scripts and ship a small committed pack only for tests/demo/journeys; the full Player Core + SRD 5.2.1 starters are built and published as release assets by the owner; (b) commit the full starters into the repo; (c) leave content to each admin | **(a)**. Tonight: scripts + adapters + a ~60-entry mechanics-only pack per system. Publishing (pinned upstream, release asset URL into `STARTERS`) is a release step for you, before v4.5.1. |
| Q2 | **The generic sheet's reach.** | (a) any system with no definition **and** any campaign with no linked system; (b) linked systems only | **(a)** — a group is never blocked (spec §9). |
| Q3 | **Start a character under "Players suggest" (D233).** Finishing makes the character's page. | (a) the page is made at once with only its title and empty named sections — nothing the player wrote — and the sheet is theirs (D77); anything they then write on the page waits as usual; (b) the whole character waits for a GM | **(a)**. |
| Q4 | **Versions of an autosaved sheet.** "Every save is a version" would make hundreds a night. | (a) one version per author per 10 minutes of editing, plus one for every creation, level up, restore and conversion; (b) literally every save | **(a)**. |
| Q5 | **Can the GM hide a field of a character from its own player?** | (a) no — the player always reads their whole sheet; GM secrets about a character go in the page's GM block; (b) yes, "GMs only" per field | **(a)**. It also keeps the browser's arithmetic honest (the editor always holds every input). |
| Q6 | **5e in the demo.** All four demo campaigns play PF2e. | (a) add a thin 5e campaign, *Hollow & Ash* (the prototype's), with Tam Ridley and four others, you a player; (b) no 5e demo | **(a)**. |
| Q7 | **An unfinished Start a character.** | (a) kept as "Carry on with …" on Members & characters, cleared after 30 days; (b) discarded when you leave | **(a)**. |
| Q8 | **Typing a class or ancestry that isn't loaded.** With no character content loaded (Q1), a hand-typed sheet (wave A) couldn't name its class. | (a) choice fields from content also take free text, kept as a name the way a removed pack's row is; (b) loaded content only | **(a)**. |
| Q9 | **Who may bring a sheet definition in a pack.** | (a) administrators' (instance) packs only in v4.5.1; a GM's campaign pack keeps its content and its definitions are ignored with a note; (b) GMs too, for their own campaign | **(a)**; (b) with the phase-3 community work. |
| Q10 | **Show the table "for good" (D206) reaches whom.** D206 says the party; a member with no active character is outside "the party". | (a) the party (D206 as written); (b) everyone at the table | **(a)**, as decided — flagging only because a player between characters won't see it. |

---

## 6. Risks and how the plan handles them

| Risk | Handling |
|---|---|
| **Two evaluators drift** (JS `%`, `Math.round`, Python banker's `round`, float vs int) | One grammar with numeric semantics spelled out (§3.4); ≥ 80 expression + all sheet fixtures run by **both** suites in CI from one directory; the server is authoritative — every save response replaces client `values` |
| **Definition authoring volume and correctness** (PF2e and 5e are the largest single artefacts) | Validator lands first (PR 2), definitions in parallel (5a/5b) with fixtures taken from the drawing's own numbers; scope limited to the drawn fields; class specifics live on class entries (adapters), not hand-written per class |
| **No character content anywhere** (`STARTERS` empty) | Q1/Q8: free-text fallback, committed mini packs for tests/e2e/demo; publishing starters is an explicit release step |
| **Licensing** | ORC (Player Core) and SRD 5.2.1 (CC BY 4.0) only; 5e starter drops `srd-2014`; the `fivetools` adapter is never a source; deity/place are free `str`; notices on the sheet foot (D64); reviewer checks the mini packs for setting nouns |
| **Visibility leaks** (derived values from hidden inputs; projection read by search, LLM, bot, card) | One filter (`sheet_service.filter_for`, `sheet_projection.for_viewer`) with tests per role and per reader; search indexes only table/party lines; player side of the card = party-visible lines only; Q5 removes the hardest case |
| **D205 conversion loses or exposes a block** | Data migration keeps the old envelope in `source_ref.legacy`, is idempotent, maps visibility conservatively (`player_private` → gm); `stats` untouched until the projection rebuild; downgrade deletes only what it made |
| **Migration chain collisions** with lanes running tonight | Only two migrations; ids prefixed `11…` (free); `down_revision` re-pointed at merge; `alembic heads` single-head check in the PR |
| **Rollout rule** (main deployable) | Old readers keep working through `stats.values` until PRs 9/12; the page's `stats` input becomes a compat shim (PR 7) and is removed with the old editor (PR 13) |
| **Autosave vs. a second editor** (GM and player together) | Prep's `expected_version` + 409 with `current`; hot resources outside the version; SaveState's four states; local copy on "Not saved" |
| **Performance at the table** | Compiled-definition cache by id+digest; hot writes row-locked, no snapshot; `resources_rev` + 304 for polls; projection write measured (debounce fallback) |
| **Accessibility** (#364: `::before` glyphs change the accessible name in Chromium, not jsdom; drag-only array; small −/+) | State in `aria-label`, glyphs `aria-hidden`; array assignable by tapping both; `Resource`/`Track` buttons ≥ 44 px; derivation behind a real button; axe in J7 |
| **Randomness in J7** | J7 uses PF2e (boosts, no dice, no HP roll); server RNG injectable for unit tests |
| **Scope creep into phase 2** | D200 list is closed; deferred rows are absent, not drawn dead (D36); the phase-2 issue is opened in PR 0's step |
| **Local test loop** (fixtures live under `webapp/backend`) | Delegate specs say to mount `webapp/` for the frontend suite; CI is unaffected |
