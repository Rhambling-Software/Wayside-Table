# Character sheets and Foundry (#1249, #14; pf2e first)

The design for a linked character: what travels between a Wayside Table pf2e
sheet and its Foundry actor, in which direction, when, and what never moves.
It builds on member sync (`foundry-members.md`: the link from a character to an
actor), the push queue (`foundry-push.md`: commands, links, the holder), the
play record (`foundry-play-record.md`: the module's hooks and batching) and the
sheets spec (`character-sheets-spec.md` §4.1, §4.6, §5.8, §7: hot and source
halves, `imports`/`exports`, versions). **Stage 1: this is the design, nothing
is built.** #14 ("write back to Foundry") is folded in: it is the Send half.

Decided by the owner on 2026-11-23, and not reopened here (marked **[S1]**
to **[S7]** where a section depends on one):

- **[S1] Three kinds of data.** (1) *Build*, versioned: ancestry, class, level,
  abilities, skills, feats, spells known, equipment. (2) *Play state*, "hot",
  no versions: current and temporary HP, conditions, hero points, spell slots,
  focus, expended items. (3) *Party ledgers* (gold, loot, XP), outside the
  sheet.
- **[S2] Foundry to Wayside Table is automatic, for play state only,** whenever
  the world is open (not only in session). For a linked character Foundry owns
  play state: it is written to the sheet's `resources` with no version and
  bumps `resources_rev` (`app/services/sheet_rest.py`, "the hot half").
- **[S3] A build change in Foundry is not pulled.** The sheet says "Foundry's
  build differs" and offers "Update from Foundry", which saves a **new sheet
  version** (undoable), a level-up done in Foundry included.
- **[S4] Wayside Table to Foundry is a button,** "Send to Foundry", for the
  character's own player or a GM. The first send **creates** the actor; later
  sends update its build and **never touch play state**.
- **[S5] First link of an existing character:** a one-time choice, "Use Wayside
  Table's sheet" (send) or "Use Foundry's character" (read in as a new version).
- **[S6] Session start (D209):** pf2e hero points reset to 1. For a linked
  character Wayside Table **sends** that reset and the pull brings it back.
- **[S7] Later (v5.1+), designed for, not built:** automatic push of
  inventory, effects, resources, weapons, gold, level and picture; the party
  ledger as the source of truth for treasure, mirrored into Foundry as
  changes; gold spent in Foundry becomes a ledger entry.

## What exists today (read from the code and the live data, 2026-11-23)

**In Wayside Table.**
- A sheet (`character_sheets`) has a **source half** (`data`, `entries`,
  `overrides`, versioned in `character_sheet_versions`) and a **hot half**
  (`resources`, with `resources_rev`, never versioned). The hot half of the
  pf2e definition is: `hp` `{current, temp}`, `hero`, `focus`, the tracks
  `dying` and `wounded`, `slots.<rank>.left`, `conditions.<slug>` `{value}`, and
  one hot *column* in `entries`, a spell row's `expended` (the definition's
  `rests` name it, `sheet_service.hot_columns`). Everything is written by
  `sheet_service.apply_resources` under the row lock; a rest writes through
  `sheet_rest` the same way. `sheet_rest.session_started` applies the
  definition's `rests.session` (`hero` set to 1) once per session, from
  `session_service` and `reminder_tasks`, and stamps `resources["_rests"]`.
- The build half is: `name`, `level`, `ancestry`, `heritage`, `background`,
  `class` (+ `class.hp`, `ancestry.hp`, `class.key_attribute`,
  `class.subclass`), `deity`, `abilities.<k>.mod` (+ `partial`), `skills.<k>.rank`,
  `perception.rank`, `saves.<k>.rank`, `class_dc.rank`, `proficiency.<k>.rank`,
  `lores` rows, `languages`, `senses`, `traits`, `size`, `speed.base`, the
  spellcasting block (`spellcasting.tradition|type|attribute|rank`,
  `slots.<n>.count`, `focus.max_points`), `wealth.*`, and the lists
  `feats`, `class_features`, `inventory`, `spells`, `cantrips`, `focus_spells`
  (rows of `{ref, fields}`: a feat has `slot` and `level`, an item has `qty`,
  `where`, `invested`, a spell has `rank`, `prepared`, `expended`). Prose
  (`appearance`, `backstory`, `personality.*`, `campaign.*`, `notes.private`)
  lives on the page.
- **There is already a reader for another tool's character:**
  `app/sheets/importers/pathbuilder.py` (pure: JSON in, `ImportResult` out, the
  pack's `imports.pathbuilder` map) and `app/services/sheet_import.py` (preview
  and commit, a new sheet or an update of the page's sheet, `source_ref`
  provenance so a second import updates, names matched to the campaign's rules
  records, a report of what was and was not read, the version kind `import`).
  The pf2e definition has `imports.pathbuilder` and no `imports.foundry` or
  `exports.foundry` yet; the model accepts both keys already
  (`definition_model.py`: `imports`, `exports`). `sheet_levelup.py` applies
  `advancement.on_level` (pf2e spends the 1,000 XP) and writes the milestone
  "reached level n" when a level is taken in Wayside Table.
- **The link and the snapshot** (member sync, D355/D356):
  `campaign_characters.foundry_document_id` + `foundry_link_source`
  (`auto | gm`), and `foundry_actors` (the world's player characters, replaced
  as a whole on each snapshot, `values` holding the adapter's paths). The
  adapter has `member_fields`/`actor_to_member` and `play_fields`/`play_event`
  (`app/foundry/adapters/pf2e.py`), `compendium_ref`, and `npc_actor`.
- **The queue** (`foundry_commands`: kinds `create_actor`, `update_actor`,
  `create_journal`, `update_journal`; `source_type` ∈ generation_result,
  lore_entry, reference_entry; at most one queued-or-sent command per source;
  14 days) and `foundry_links` (`source_type/source_id/source_index` →
  `document_id`, `last_pushed_at`, `last_push_hash`; unique per world and
  source). Results commit the command and the link together
  (`foundry_push.apply_result`).
- **The module** (`webapp/backend/app/foundry/module/scripts/`): `apply.js`
  applies commands once each (by `flags["quest-board"].command`, and the actor
  by `flags["quest-board"].link`); `create` takes a compendium reference first
  (`payload.compendium = {pack, id}` → `pack.getDocument(id).toObject()`,
  with our name over it; the fallback is our document); `update_actor`
  writes only `name`, `img`, the token picture and `system`, and **refuses an
  actor that carries no `flags["quest-board"]`**; `type` must be `npc`;
  `planHpUpdate` keeps a damaged NPC's HP when its max moves. `members.js`
  answers the server's `actors` request with the paths the server sent
  (`PATH_RE`, 20 fields, 50 actors, 64 KiB frame budget). `play.js` batches
  hook events once a second, only for the holder. Never ownership, never a
  logged name.

**In Foundry** (foundry-dev on docker-test: Foundry 14.369, pf2e 8.7.0, world
the-amberwake-accord). Read **without touching the live store**: a copy of the
system's `iconics` compendium and of the world's `actors` database in the
container's `/tmp`, `LOCK` removed, read with Foundry's own `classic-level`, then
deleted. What the data showed:
- The compendium holds **complete characters** at levels 1, 3, 5 and 7
  (Feiya, Seelah and Samo at 1 and 5; Kyra at 7; Seoni, Ezren, Lini and others
  as casters; a few, such as Droogami, are nearly bare): from 3 items (Droogami)
  to 83 (Feiya, level 5). Item types across all of them: feat 1224,
  spell 474, equipment 699, consumable 321, weapon 210, action 137, treasure
  152, backpack 81, background 81, heritage 81, ancestry 87, class 87, lore
  117, spellcastingEntry 86, shield 13, armor 78, ammo 45, deity 7.
- **Every embedded item remembers where it came from:**
  `_stats.compendiumSource` ("Compendium.pf2e.feats-srd.Item.AmP0qu7c5dlBSath")
  and `system.slug` ("toughness"). Only `lore` and `spellcastingEntry` have
  neither (they are the actor's own).
- **The stored actor is sparse; the *prepared* actor is complete.** The
  stored Feiya has `system.abilities: null`, `saves: {}`, and no perception,
  AC or HP max: pf2e derives them from the class, ancestry, background and
  feat items and from `system.build.attributes.boosts` (keys `1`, `5`, `10`…
  each a list of attribute keys; `ancestry`, `background`, `class` boosts live
  on those items as `system.boosts.<n>.selected`). The module must therefore
  read **prepared** values (`actor.system.abilities.str.mod`,
  `actor.system.saves.fortitude.rank`), as member sync already does.
  `system.build.attributes.manual: true` turns that off and uses
  `system.abilities.<k>.mod` as typed (read from pf2e.mjs, `prepareBuildData`:
  with `manual` false each boost adds 1, or ½ at a modifier of 4 or more, so a
  **partial boost is a half point** in the prepared modifier).
- **Granted items.** An item another item put on the actor carries
  `flags.pf2e.grantedBy = {id, onDelete: "cascade"}` (Shield Block, Champion's
  Aura, Justice, Deific Weapon…). Adding a class or ancestry item from the
  compendium makes pf2e grant its features; deleting it removes them. Class
  features the class lists have `system.location = <the class item's id>`;
  chosen feats have `system.location = "<category>-<level>"` (`ancestry-5`,
  `class-2`, `skill-4`, `general-3`) with the feat's own level in
  `system.level.value`. Spells sit in a `spellcastingEntry` by
  `system.location.value = <entry id>`.
- **Spellcasting entries.** Feiya has three: "Occult Prepared Spells"
  (`prepared.value: "prepared"`, `slots.slot0..slot3.{max, prepared:[{id}]}`),
  "Occult Focus Spells" (`prepared.value: "focus"`, no slots) and "Mentalist's
  Staff Spells" (an item's, `spontaneous`, `slot1: {max: 3, value: 3}`). The
  sheet has one spellcasting block.
- **Equipment.** `equipped.carryType` (`worn | held | stowed | dropped`),
  `equipped.handsHeld`, `equipped.inSlot` (armour, accessories),
  `equipped.invested` (true, false, null for not investable), `containerId`
  (a backpack item's id), `quantity`, `runes.potency|striking|property`,
  `price.value.{gp,sp,cp}`. A coin is a `treasure` item with `category:
  "coin"` and a `quantity`. A consumable has `uses.{value,max,autoDestroy}`.
  Shields (`shield` type: `acBonus`, `hardness`) are not armour.
- **Level-up pairs are real diffs.** Seelah level 1 → 5 (compared by type and
  slug): **added** haughty-obstinacy, blessing-of-the-devoted, divine-grace,
  weapon-expertise, intimidating-glare, hefty-hauler, toughness, mercy,
  blessed-shield (feats), half-plate (armour), sturdy-shield-minor (shield),
  longbow (weapon), copper-pieces (coin), demoralize (action); **removed**
  scale-mail, steel-shield, shortbow. Actor values that moved:
  `details.level.value` 1 → 5, `skills.intimidation.rank` 0 → 2,
  `skills.thievery.rank` 0 → 2, `build.attributes.boosts.1` reordered,
  `boosts.5` added, `hp.value` 20 → 78. That is the level-up fixture below.
- **The world's one player character** (Ossian Vale, level 6) has no items, `abilities: null`,
  `ownership: {default: 1, <user>: 3, <user>: 3}`, `hp {value 0}`. A bare
  actor is a legal state; a freshly created actor has `hp.value: 0` until
  something sets it.

## Rules that hold everywhere

- **One owner of each kind of data** ([S1]–[S4]): build is Wayside Table's
  (versioned, Foundry's differences are *offered*); play state is Foundry's
  (written, never versioned); ledgers are neither's yet.
- **A change in Foundry is read, never executed:** the module reads declared
  paths from actor documents and sends numbers, strings and slugs. Nothing
  from Foundry is rendered as HTML. The server validates every value against
  the sheet's definition before it is written.
- **Send never deletes what it did not make.** An item Wayside Table created in
  Foundry carries `flags["quest-board"].row = <entry id>`. Items without it (added
  in Foundry, or on an actor Wayside Table adopted) are matched, updated in the
  few properties Wayside Table owns, and otherwise left alone; only a flagged
  item whose row left the sheet is deleted.
- **Send never writes play state after the first send,** and never writes
  ownership, folders, macros or another module's flags (the module's standing
  rule).
- **What a player may read of their own sheet is what is sent.** The build is
  projected as the character's player reads it, even when a GM presses the
  button: a field the GM keeps GM-only (`field_visibility`) is left out. The
  actor is owned by the player in Foundry.
- **No name or value is logged**, here or in the module: counts, ids and kinds
  only (the rule of every other Foundry slice).
- **D36:** the buttons are absent, not greyed, when there is no paired world,
  no pf2e adapter, or the world runs another system. A module older than the
  one that speaks these frames reads as "update the module" (below).

## 1. The field map, pf2e actor ⇄ sheet

The adapter owns the map (`app/foundry/adapters/pf2e_character.py`, new, beside
`pf2e.py`); the **sheet definition** carries the names that are the sheet's own,
as an `imports.foundry` and an `exports.foundry` map (spec §5.8: "a pack's
imports map turns an actor into a sheet… `exports.foundry` its inverse"),
beside the existing `imports.pathbuilder`, so a pack author can correct a path
without code. Paths below are on the **prepared** actor/item unless marked
*stored*; the module evaluates them with `foundry.utils.getProperty`, as member
sync does.

### 1a. Build (versioned; sent by the button; offered, not pulled)

| Foundry | Sheet | Notes |
|---|---|---|
| `name` | `name` | the page's title follows the sheet as today |
| `system.details.level.value` | `level` | |
| the `ancestry` item (`actor.ancestry`): `_stats.compendiumSource`, `system.slug`, `name`; `system.hp` | `ancestry` (entry-backed enum), `ancestry.hp` | the item is the source; a size and base speed come from it |
| the `heritage`, `background` items | `heritage`, `background` | `skip_feat_types` in the Pathbuilder map already says a heritage is the field, not a feat |
| the `class` item; `system.hp`; `system.keyAbility.selected` or `system.details.keyability.value` | `class`, `class.hp`, `class.key_attribute` | `class.subclass` has no stable path (pf2e records a witch's patron or a champion's cause as a choice on a class feature): **left as it is, noted in the report** |
| the `deity` item, else `system.details.deity.value` | `deity` (text) | Seelah has a deity item (Iomedae); Feiya has none |
| `system.abilities.<k>.mod` (prepared; a half point is `.5`) | `abilities.<k>.mod`, `abilities.<k>.partial` | floor to the integer; `.5` sets `partial` |
| `system.skills.<k>.rank` (14 skills) | `skills.<k>.rank` | `rank` 0–4 is the sheet's scale |
| `system.perception.rank`, `system.saves.<fortitude\|reflex\|will>.rank`, `system.proficiencies.classDCs.<slug>.rank`, `system.proficiencies.defenses.<unarmored\|light\|medium\|heavy>.rank`, `system.proficiencies.attacks.<unarmed\|simple\|martial\|advanced>.rank` | `perception.rank`, `saves.<k>.rank`, `class_dc.rank`, `proficiency.<k>.rank` | what Pathbuilder's `ranks` map already lists; read from prepared data because they are granted by class and feats |
| `system.traits.size.value` | `size` | `sm`→Small… (the inverse of `SIZE_BY_CODE`) |
| the ancestry item's `system.speed` | `speed.base` | the actor's total (`system.attributes.speed.value`) is *compared*, not read (below) |
| `system.details.languages.value` | `languages` | slugs → labels |
| `system.traits.value`, `system.perception.senses` | `traits`, `senses` | free tags |
| items `lore`: `name`, `system.proficient.value` | `lores` rows `{name, rank}` | the lore's `mod` is derived |
| items `feat` with `category` ∈ ancestry, class, skill, general, archetype, bonus and `location` `"<cat>-<n>"` | `feats` rows: `slot` = category, `level` = n | the entry matches the campaign's rules records **by compendium id first** (`_stats.compendiumSource` → `reference_entries.source_ref.id`), then slug, then name (Pathbuilder matched by name only); no match: kept as text, listed in the report |
| items `feat` with `category: "classfeature"` and `location` = the class item | `class_features` rows (`slot: "feature"`) | |
| items `feat` with `flags.pf2e.grantedBy` | **not read** | derived: pf2e puts them back when the granting item is there |
| `spellcastingEntry` (the first entry that is not `focus` and not an item's): `system.tradition.value`, `system.prepared.value`, `system.ability.value`, `system.proficiency.value` | `spellcasting.tradition\|type\|attribute\|rank` | the sheet has **one** entry |
| spells with `location.value` = that entry; cantrips by `traits.value` containing `cantrip` | `spells`, `cantrips` rows (`rank` = `slotN` it is prepared in, or `location.heightenedLevel`, or the spell's `level`) | `prepared` = the spell's id is in `slots.slotN.prepared` |
| `slots.slotN.max` | `slots.<n>.count` | |
| the focus entry's spells; `system.resources.focus.max` | `focus_spells`; `focus.max_points` | |
| items `weapon`, `armor`, `shield`, `equipment`, `backpack`, `treasure` (not coins) | `inventory` rows: `qty` ← `quantity`; `where` ← `carryType` (`worn` with `inSlot` or not, `held`, `stowed`, or any item with a `containerId`, `dropped`); `invested` ← `equipped.invested` | runes and materials: see "no counterpart" |
| items `consumable`, `ammo` | **play state, see 1b** | |

The **build projection** is the unit everything else uses: a canonical,
sorted JSON of the rows above (scalars by sheet path; each row as `{kind, key,
slug, name, source, fields}` with `key` = the compendium id, else the slug,
else the normalised name, plus an occurrence number for duplicates), at most
**48 KiB**. The module builds it from the paths the server sends; the server's
adapter normalises it; the importer turns it into an `ImportResult`.

### 1b. Play state (hot; pulled automatically; never sent after the first send)

| Foundry | Sheet resource | Notes |
|---|---|---|
| `system.attributes.hp.value`, `.temp` (and `.max`) | `hp.current`, `hp.temp` | `max` is only used to bound `current`: accepted up to the larger of the sheet's max and Foundry's, never below 0; a disagreement of maxima is a report line, not a rewrite |
| `system.resources.heroPoints.value` | `hero` | the pf2e cap of 3 is the sheet's |
| `system.resources.focus.value` | `focus` | |
| condition items `dying`, `wounded` (`system.value.value`) | tracks `dying`, `wounded` | |
| every other condition item (`slug`, `system.value.value`; `system.references.parent` ignored) | `conditions.<slug>` `{value}` | a slug the sheet's definition does not know is kept (conditions are open) but only slugs matching `^[a-z0-9-]{1,60}$` |
| spontaneous entries: `slots.slotN.value` | `slots.<n>.left` | |
| prepared entries: `slots.slotN.prepared[i].expended` (true only when spent) | the spell row's `expended` | the slot's spell id gives the spell's name, which is why `spell` items are watched; matched to the prepared rows by name and rank. A row standing for several copies is spent when none is left. A report whose slots name a spell it doesn't hold changes no marks (#1771) |
| `consumable` and `ammo` items: `quantity`, `uses.value` | the inventory row's `qty` (hot for **consumable rows**) | several rows of one name share out Foundry's stacks and always add up to its total (#1771). **expended items.** Their presence and count after the first send follow Foundry. See "Open questions" 3 |
| `system.exploration`, effects (`effect` items), `system.details.xp.value` | **not read** | effects are v5.1; XP is the ledger's (D204) |

Hot writes go through the same code as the table's own, in a system context:
`sheet_foundry.apply_play(db, sheet, play)` builds ops of the shapes
`apply_resources` takes (`set` hp current/temp, `set` a track, `set`/`reset` a
condition, a row's hot column) and calls it, so the clamps, the row lock, the
projection refresh and `resources_rev` are the existing ones. It writes only
when something changed, so a quiet table does not bump the poll.

### 1c. Neither: what has no counterpart, and what happens to it

| Thing | Wayside Table → Foundry | Foundry → Wayside Table |
|---|---|---|
| **Derived numbers** (AC, saves totals, HP max, class DC, spell DC, bulk) | not sent (Foundry derives them) | not read; **compared** after a send and in the differs check: "Wayside Table works out AC 23, Foundry 21" is shown in the send report, never written |
| **Spell rows past the first entry** (an item's staff spells, a second tradition) | not sent | listed in the read-in report: "Mentalist's Staff Spells: an item's, not on the sheet" |
| **Runes, materials, specific magic items** | the compendium item is sent as is; a rune the sheet does not record is not added | kept on the sheet row's `notes` as text ("+1 striking") on a read-in; never written back |
| **Actions** (`action` items), **effects**, **rules elements**, **`flags.pf2e.*`** | not sent | not read; a feat's actions come with the feat from the compendium |
| **Prose** (biography, appearance, backstory, personality, notes) | **not sent** in this slice (the page's prose is audience-graded and Foundry's biography is shown to the actor's observers) | not read |
| **Gold and coins** (`wealth.*`, `treasure` coins) | not sent | not read. [S1]: gold is the ledger's; [S7] mirrors it |
| **Portrait and token** | not sent (a picture is v5.1, [S7]) | not read (#1382 item 19 owns portraits) |
| **Pets, familiars, companions, formulas, rituals** | not sent | listed in the report as not read (the sheet has none of these; Pathbuilder's map says the same) |
| **XP and milestones** | not sent | not read; a level read in from Foundry does what a level-up does to the sheet (below) |
| **A class, feat or spell the rules records do not have** (a third-party class, a pack not loaded) | an unresolvable row is skipped in the send and listed ("not in Foundry's compendium") | kept as a text row and listed in the report, as Pathbuilder's are |

The report is a **list of lines**, kept on the link (`report`, ≤ 4 KiB) and
shown under "See what's different". It is never a block on the action.

## 2. Send to Foundry

**One command kind per act, built on the server** (the push rule: the
payload is a whole document the adapter built; the browser builds nothing).

| Kind | Payload | Effect |
|---|---|---|
| `create_character` | `{document: {name, type: "character", flags: {quest-board: {link, sheet}}, system: {details: {level}, build: {attributes: {manual: true}}, abilities: {str: {mod}…}, details.keyability…}}, items: [ItemSpec…], play_init: {…}}` | creates the actor, then its items, then sets the starting play state, once |
| `update_character` | `{document_id, document: {name, system (build paths only)}, items: [ItemSpec…], remove: [row ids]}` | reconciles the build; **no play paths exist in this payload by construction** |
| `set_play` | `{document_id, values: [{path, value}…]}` | writes a short allow-listed set of play paths (v5.0: only `system.resources.heroPoints.value`); the module re-checks the path against its own list |

`ItemSpec` is `{row, type, compendium: {pack, id} | null, name, system?}`:
- **By compendium reference** (the NPC push's rule, D344). Wayside Table's rules
  records imported from Foundry keep `source_ref = {format: "foundry", id,
  path}`; the adapter's `compendium_ref` already turns that into `{pack:
  "pf2e.<pack>", id}`. For a character's rows it does so for **feats, spells,
  equipment, weapons, armour, shields, deities, ancestries, heritages,
  backgrounds and classes** (the iconics' `compendiumSource` values show the
  packs: `feats-srd`, `classfeatures`, `spells-srd`, `equipment-srd`,
  `ancestries`, `heritages`, `backgrounds`, `classes`, `deities`). The module
  does `pack.getDocument(id)`, `toObject()`, drops `_id`, `folder`,
  `ownership`, `_stats`, `sort`, `flags` except ours (the NPC code's list),
  then overlays only what the sheet owns (below), and creates it embedded.
  Pack and id must match the existing `PACK_RE` and `ID_RE`.
- **By name, when Wayside Table has no reference (#1440).** A row, or a class,
  ancestry, heritage, background or deity, that the campaign's rules records
  don't cover (a hand-built sheet, a campaign without the pf2e rules pack) is
  sent as `{compendium: null, lookup: true, type, name}`. The module looks for
  an entry of that name (any case, either apostrophe) in the system's own pack
  for the type (`ancestries`, `heritages`, `backgrounds`, `classes`,
  `deities`, `feats-srd`, `spells-srd`, `equipment-srd`) and then treats it as
  a compendium reference. A feat or spell it can't find is not made; its name
  comes back in the result's `missing` (at most 50), the server adds it to the
  send report, and the sheet says "Not found in Foundry's compendium, so not
  sent: …". The re-test of rc2 found that without this, a hand-built
  character sent almost nothing and said nothing about it.
- **Raw is the fallback and is small:** a row with no reference (text-only
  from a Pathbuilder import, a custom item) is sent raw as `{type: "equipment",
  name, system: {quantity, equipped…}}` for gear only, never a feat, spell,
  weapon, armour or class: a feat with no compendium entry is
  *skipped and reported*, because a hollow feat item has no rules and would
  look like one that works. Lore skills are always raw (`{type: "lore", name,
  system: {proficient: {value: rank}}}`).
- **What the sheet owns on an item** (the overlay, nothing else): `quantity`;
  `equipped.{carryType, handsHeld, inSlot, invested}`; `containerId` (resolved
  from the sheet's `where: stowed` into the backpack row that holds it, else
  null); a feat's `location` (`"<slot>-<level>"`); a spell's `location.value`
  (the entry's id) and, for a prepared entry, its place in
  `slots.slotN.prepared` (written on the entry item, not the spell).
- **Order, on create:** the actor (with `type`, `level`, and manual
  abilities), then ancestry, heritage, background, class (pf2e grants their
  features: the module waits for the actor's `items` to settle by resolving
  `Actor#createEmbeddedDocuments` before the next group), then feats (placed by
  `location`), then the spellcasting entry and its spells, then equipment,
  then the **starting play state** (below). Then it reads the build back.

**Create versus update.** The route looks at `foundry_links` (below) and the
member link: no actor id → `create_character`; an actor id with a link row →
`update_character`; an actor id with **no** link row is the first-link case
(section 5), which ends in `update_character` with `adopt: true`. Every later
build and portrait for an actor Wayside Table did not make carries `adopt` too,
because the choice may have been "Keep Foundry's" (which writes nothing to
Foundry) and the one adopting command may have failed (#1765). If the
actor has vanished in Foundry, `update` falls back to the link flag, then to a
create and answers `created: true` (the existing fall-through), and the server
moves the link.

**Abilities.** An actor Wayside Table **created** is `build.attributes.manual:
true` with `abilities.<k>.mod` typed (the sheet stores only modifiers, and
pf2e's boost-tracking cannot be reconstructed from modifiers). On an actor
that is **not** manual (made in Foundry's builder, or adopted), Send **does not
write abilities**: a difference between the sheet and the prepared modifiers
is a report line ("Strength: Wayside Table +4, Foundry +3; change it in
Foundry's builder"), because writing `system.abilities` onto a boost-built
actor is silently ignored by pf2e. Open question 5 asks whether to flip an
adopted actor to manual.

**How an update avoids play state.**
1. The payload has **no play paths**: `system.attributes.hp`,
   `system.resources.*`, `system.slots`/spell `expended`, `system.details.xp`,
   `consumable` quantities and uses, condition and effect items are not in the
   adapter's output, and the module's update allow-list names the build
   paths it may write (`name`, `system.details.level.value`,
   `system.details.keyability.value`, `system.build.attributes.manual` and
   `system.abilities` only for a flagged-manual actor, `system.skills.<k>.rank`,
   `system.details.languages.value`, `system.traits.size.value`; everything
   else in `update_character.document` is refused `not_allowed`).
2. HP is never in an update. When a level-up send raises the maximum, the
   actor shows 53/78, and a player takes the rest at the table. (This is the
   deliberate difference from `planHpUpdate`, which exists because an NPC
   push *sets* `hp`.)
3. Consumables and ammunition are **created if absent and otherwise left**
   (count, uses): the pull owns them (1b).
4. Conditions, effects, `action` items and every unflagged item are not
   touched. Items are matched by `flags.quest-board.row`, then by `(compendium
   id, slug)`, then by name for a `lore`; a match gets the overlay, a flagged
   item whose row left the sheet is deleted, nothing else is.

**Items the sheet does not know about.** An item added in Foundry is neither
touched by Send nor deleted, and appears as a *difference* (the banner,
section 4). When the GM presses Update from Foundry it becomes a row; if it is
still unwanted they delete it in Foundry.

**Idempotency.**
- `create_character` is **applied once**, as `create_actor` is: the module
  looks for an actor whose `flags["quest-board"].command` equals the command id
  (then the `link` flag) before creating. Its items carry
  `flags["quest-board"].row`, so a retry after a half-done create resumes: it
  finds the actor, brings it to the payload as an update would, finds which
  rows are already there by flag, and makes the rest. A new actor carries
  `flags["quest-board"].building: true` until its last step, and only an actor
  still carrying it is given the starting play state, so a character that has
  been played is never healed by a send (#1766). The actor's `flags["quest-board"].sheet = {hash, at}` records the last
  applied build hash.
- `update_character` is **convergent**: applying it twice changes nothing the
  second time. The server also short-circuits an unchanged send:
  `foundry_links.last_push_hash` (sha256 of the canonical command payload, as
  for NPCs) equal to the new payload's, with the link done, answers `200
  {"command": null, "delivery": "unchanged"}`; `force` skips it (a deleted item
  in Foundry that the GM wants back).
- `set_play` for the hero reset is idempotent by value.
- A build stops before its next write when its browser no longer holds the
  link, and sends no result: the browser that holds it now has been sent the
  same command and carries on from what is there (#1766).
- The queue's existing guarantees hold: a unique partial index allows **one
  queued-or-sent command per source**, so a double click is one command. A
  character has two sources, `(character_sheet, <sheet id>, 0)` for the build
  and `(…, 1)` for play commands, so a hero reset waiting for a closed world
  does not block a Send.

**New kinds** (needs a migration, `ck_foundry_commands_kind`): `create_character`,
`update_character`, `set_play`. New source type: `character_sheet`
(`ck_foundry_commands_source_type`, `ck_foundry_links_source_type`). The
module's `KINDS` gains the three; a module that does not know them answers
`not_allowed` and the command fails, which is why the server checks the
module's version (below).

**Result.** `{document_id, created, duplicate, items: {created, updated,
deleted, skipped}, build: <the read-back build projection>}`. The server, in
the one transaction that commits the command and the link: stores `document_id`
on the character (`foundry_link_source = "sent"` on a create), sets
`last_pushed_at`/`last_push_hash`, stores the read-back as both the **observed**
and the **baseline** build (section 4), and writes the **send report** (what
Foundry derived differently, what was skipped and why). A `skipped` row is not
a failure.

**The module's version.** The hello frame already carries `module_version`
(`foundry_worlds.module_version`). A constant `CHARACTER_MIN_MODULE` in
`app/foundry/` is the first module that speaks `create_character`; below it
every route in this document answers 409 "Update the Wayside Table module in
Foundry to send characters." and the UI shows that one line (not a greyed
button).

## 3. The automatic pull of play state

**What tells the module what to watch.** The server sends (holder only, like
`actors` and `events`) `{"type": "request", "name": "watch", "actors":
[{"id": "<Foundry id>", "link": "<link uuid>"}…], "play": [{key, path}…],
"item_types": ["condition", "spellcastingEntry", "consumable", "ammo"], "item_play":
[{key, path}…]}`: the linked characters of this campaign, and the **adapter's
declared paths** (the same pattern as `play_fields`: the module reads only the
paths the server sent, after the `PATH_RE` shape check; the regexp gains
a leading `_` for `_stats`, which a build item's source needs). At most 20
actors, 30 paths. Sent on becoming the holder, after a link or an unlink, and
when a character is added to the campaign's linked set.

**Hooks (the module's `character.js`, new):**
- `updateActor(actor, change)`: if the actor is watched and `change` touches
  `system.attributes.hp`, `system.resources`, `system.attributes.dying`,
  `.wounded` (a diff check on the keys, not a read of the values), mark it dirty.
- `createItem`, `updateItem`, `deleteItem` where the item's `parent` is a
  watched actor and its `type` is in `item_types`: a condition arriving or
  changing value, a spellcasting entry's slots, a consumable's `quantity` or
  `uses`. (An embedded `updateItem` is a separate hook from `updateActor`, so
  expended slots and used potions would be missed with `updateActor` alone.)
  A changed `spell` marks the build as well: play reads only its name.
  An item that is added or deleted marks both: a potion more or fewer is a
  change of build, while a count that moved is play alone (#1770).
- `deleteActor`: tells the server (`character_gone`), which marks the link
  "not in the world" (the existing wording), and stops watching. An actor on
  the watch list that the world doesn't have is reported the same way, which
  covers one deleted while no GM was connected (#1776).

**Who is watched (#1776).** Of more than 20 linked characters, the ones being
played come first. The sheet of a linked character that isn't watched, or that
isn't in the world, says so and keeps its own hot controls: they are locked only
while Foundry really reports on it.

**Pointing a character at another actor** ends everything that belonged to the
old one: the sheet's choice is asked about again, waiting commands are
cancelled, and the party ledger starts again from the new actor's coins. Items
the ledger put on the old actor stay on it, as everything in Foundry does when
a link ends. The GM removes them there.

**Batching and throttling.** A dirty actor is flushed after **2 s of quiet**
(trailing debounce, per actor) and at most once every **2 s per actor**; one
frame carries up to 20 actors and stays under **16 KiB** (the cap is far
under the 64 KiB transport limit, so a play frame can never be refused for
size): actors that don't fit go in another frame, and an actor over the cap by
itself goes without its spells. A frame is
`{"type": "event", "name": "character_play", "data": {"actors": [{"id",
"play": {key: primitive}, "rows": [{"item": "<id>", "kind": "...", "values":
{...}}]}]}}`. A combat's worth of HP changes is a few frames, not a flood.
Whatever is buffered while disconnected is **collapsed to the latest state
per actor**, not queued as events: play state is a state, not a log (the
difference from the play record's 200-event buffer).

**Full snapshot.** On becoming the holder, and after a watch request, the module
sends one `character_play` for every watched actor regardless of hooks. That
is what covers the time between sessions in a world where players were
playing with no GM's browser open (the world can be live in Foundry's server
with no holder), and the closed world below. A GM's **Refresh** on Members
asks for it too (the `actors` request's existing Redis key).

**Holder only.** Only the elected holder watches and sends, so one change is
one frame (the rule of the play record). A frame from a non-holder is dropped
and logged at debug.

**Server (`app/services/foundry_sheets.py`, new; `FoundrySession._on_play_state`
in `foundry_link.py`).** The frame's actor ids are matched to
`campaign_characters.foundry_document_id` **of this campaign only**; an id with
no linked character, a link whose sheet choice is still pending (section 5), a
sheet in another system, or a sheet without a page is ignored. For each:
validate types and bounds (numbers finite, `hp` within the bounds above, a
track within its size, a condition's value 0–99, a slug's shape, counts and
lengths), map through the adapter (`play_ops(values) -> ops`), take the
sheet's row lock, and call `apply_resources`. A bad actor is dropped and
counted, never the socket (the #1398 lesson); the log line is counts only.

**Conflicts with Wayside Table's own hot writes.** Foundry wins for a linked
character, at two levels:
1. **UI:** while the character is linked, its actor is in the latest snapshot
   and **a holder is connected**, the sheet's and the table card's hot
   controls (HP, temp HP, conditions, slots, focus, hero, a spell's expended)
   are read-only and say so: "Foundry keeps this up to date." A rest button
   on a linked character is replaced by the same line. With no holder
   connected the controls stay usable (the GM at the table with the laptop
   shut) and a note says "Foundry will replace this when the world opens."
2. **Server:** the hot routes still accept a write for a linked character (an
   old tab, the bot's card), and the next pull overwrites it. No error: the
   write is not wrong, it is superseded. Open question 2.

The pull is a **last-writer** per resource: it sets values, it does not diff
against Wayside Table's. `resources_rev` bumps only when a value changed.

**While the world is closed.** Nothing flows, and the last reported state
stays on the sheet. `foundry_links.play_at` (the time of the last accepted
frame) shows as "From Foundry, 3 days ago" under the hot block of a linked
character. On the next holder the full snapshot arrives and replaces
everything the pull covers, including whatever was typed in Wayside Table
meanwhile. Commands queued meanwhile (a hero reset, a Send) are delivered
first, then the watch request: the order is the holder's `hello` handling
(drain, then `watch`), and a pull that lands before a queued `set_play`
merely shows the old value for the seconds until the next frame.

**Per-sheet bookkeeping:** `resources["_foundry"] = {"at": ..., "rev": n}`
(a key no reader is sent, like `_rests`), so the sheet page can say how
fresh the play state is without a column.

## 4. "Foundry's build differs"

**Detection by comparing Foundry with itself.** The server keeps, per linked
character, on the link row: `foundry_build` (the **observed** projection: the
module's latest report), `foundry_build_hash`, `foundry_build_at`, and
`baseline_build` / `baseline_hash` (the projection at the last sync, either
direction). The sheet **differs** when `foundry_build_hash != baseline_hash`.
Comparing Foundry's projection with Foundry's earlier projection (never with
Wayside Table's own derivations) means a rule difference between the two
evaluators cannot make the banner permanent: after a Send, the read-back
becomes the baseline, and the *disagreements* (Wayside Table AC 23, Foundry 21)
are shown once, as the send report.

**How the module reports.** `character_build` events, one actor per frame
(≤ 48 KiB of projection, under the transport cap; an actor over it is reported
as `too_large` and the banner says so): sent on the server's `build` request
(on becoming the holder, after a Send, and when the sheet page asks), and from
a **debounced hook** on the *build* kinds only: `createItem`/`deleteItem`/
`updateItem` for non-play item types, and `updateActor` touching
`system.details.level`, `system.build`, `system.skills`, `system.abilities`,
`system.details.languages` — **30 s of quiet**, then one frame. This is
*reporting*, not *pulling*: it changes only `foundry_build`; the sheet's
`data` and `entries` are untouched ([S3]).

**What is in the projection and what is not.** The rows of 1a, with
`consumable` and `ammo` excluded (they are play state), coin treasure excluded
(ledger), granted items excluded, and every number the player cannot
change by play. HP, hero points, conditions, expended slots and uses are not in it,
so none of them can raise the banner; a potion drunk in combat does not either.

**How it is shown** (sheet page, linked character, choice made):
`Foundry's build differs` with a one-line summary built from the diff of
baseline and observed ("Level 5 → 6 · 2 feats added · Climb: trained →
expert") and two actions: **See what's different** (the list, from the
importer's preview, section below) and **Update from Foundry**. To the
character's player and to GMs. With the world closed the banner shows what was
last reported ("as of Tuesday") and **Update from Foundry** still works on that
snapshot (no round trip).

**Update from Foundry.** `POST .../foundry/update` `{expected_version,
expected_hash}` (409 if `expected_hash` is no longer the observed hash, the
page reloads the diff; 409 `SheetChanged` as today if the sheet moved).
**It reads in only what changed in Foundry since the baseline** (#1440,
`changed_since`): a value Foundry still has as it was is left out, so the
sheet keeps its own; a list row goes only when it is new or its fields
changed; a row removed is one in the baseline Foundry no longer has; lores
and new consumables likewise. What it writes is therefore what See what's
different listed. The rc2 re-test found it read Foundry's whole build: a
"Level 6 → 7" diff wrote 28 values after a partial send. The first-link
choice "Keep Foundry's" still reads the whole build, as it says.
1. A **pure importer**, `app/sheets/importers/foundry.py`, turns the
   observed projection and the `imports.foundry` map into an `ImportResult`
   (the Pathbuilder importer's shape: `data`, `entries` as `EntryDraft`s,
   `report`), using the same `fit` against the definition.
2. `sheet_import.run` is generalised from `SOURCE = "pathbuilder"` to a source
   argument, so the preview, the `_apply` of data and entries, the matching of
   names to rules records (now **by compendium id first**), the report, the
   `expected_version` check and the provenance already work. `source_ref` gets
   `{kind: "foundry", id: <document id>, world: …}`. A Pathbuilder sheet
   updated from Foundry is `replace` in that module's words; the player is
   asked once ("This sheet came from Pathbuilder"), exactly as for a second
   Pathbuilder file today.
3. **Lists are merged three ways** (baseline, observed, sheet), because
   `source == foundry` alone cannot tell "removed in Foundry" from "added in
   Wayside Table and not sent yet": a row in the baseline and not in the observed
   projection is **removed**; a row in neither that Wayside Table has is
   **kept** (it goes at the next Send); a row in the observed projection and
   not on the sheet is **added**; a changed row is updated. Scalars are
   simple: **Foundry's value wins** (a conflicting edit made in Wayside Table
   since the last sync is in the version that is saved first, and Put back
   restores it).
4. The save is a **new version**, kind `foundry` (summary "From Foundry: level
   5 → 6, 2 feats", the same clipped summary the importer writes), with a
   `level_before` version first when the level changes, as level-up does
   (`sheet_levelup`); Versions lists it with the label "From Foundry", and
   **Put back works** exactly as for any version (a restore writes a new
   version and does not touch the hot half).
5. **A level gained in Foundry** is applied as a level-up is: the
   definition's `advancement.on_level` (pf2e spends the XP) runs for each
   level crossed so `xp.ready` does not claim a level that was already taken,
   and the milestone "{name} reached level n" is written. A level *lost* is
   just a value. (This reuses the application half of `sheet_levelup` and not
   its steps; open question 6.)
6. The baseline becomes the observed projection; `foundry_build_hash ==
   baseline_hash`; the banner clears.

**Send is the other direction:** after a Send the read-back is both the new
baseline and the new observed build, so a send never leaves "differs" up.

## 5. The first link of an existing character

A character is **linkable** once it has an actor id: either member sync linked
it by name (`auto`), or a GM linked it (`gm`), or a Send created the actor
(`sent`). The sheet link row is created only by a *choice* (or a create), so
"linked on Members, no choice yet" is an explicit state: **pending**.

While pending: nothing is pulled, nothing is sent, the hot controls stay
Wayside Table's (the pull is off until the choice, [S2] applies to a *linked
character*, and a character is linked for this purpose when its choice is
made), and the sheet page shows the choice card in place of the Foundry
strip:

> **This character is in Foundry as {actor}.** Which one is right?
> **Use Wayside Table's sheet** · Foundry's actor will be changed to match it.
> **Use Foundry's character** · The sheet will be updated from Foundry. It
> keeps the old sheet as a version you can put back.

Both show **what would change** before anything does, from the observed
snapshot (so it works with the world closed; the server requests a fresh
`character_build` first when a holder is connected, and says "as of 2 days
ago" when not):
- **Use Wayside Table's sheet:** the server dry-runs `update_character` against
  the observed build and lists "Foundry will change: level 3 → 5; 4 feats
  added; Dagger → …". Nothing is removed that Wayside Table did not make.
  Confirm queues the command with `adopt: true` (the module may then update an
  actor that carries no Wayside Table flag **only when the command says so and
  the actor is type `character`**, and puts the link flag on it); the link row
  is created `done` when the result arrives.
- **Use Foundry's character:** `sheet_import.run` preview with the Foundry
  importer and the report (what lands, what does not). Confirm commits a new
  version (kind `foundry`), creates the link row, sets baseline = observed. For
  a character with **no sheet or page yet** this is the "new character from a
  build" path (`character_id`, #1388): the choice card says "Make this
  character's sheet from Foundry's", offers no other choice, and the page and
  sheet are made in the one transaction.

**Server.** `GET /api/campaigns/{id}/characters/{character_id}/foundry/sheet`
→ `{state: "none" | "pending" | "linked" | "differs", actor: {name, in_world},
observed_at, play_at, differs: {summary: [..], count} | null, report: [..],
send: {waiting: bool, last_pushed_at}, can_send, controls_locked}`.
`POST …/foundry/choose` `{choice: "quest_board" | "foundry", expected_version,
confirm: false}` → the preview (`confirm: false`) or the act (`true`). The
choice is **once**: after it the route answers 409. Unlinking and relinking the
character on Members clears the link row (and its baseline), so the choice
is asked again for the new actor.

**Who:** a GM, or the character's player (`campaign_characters.user_id`).
A player who sees the card for a character a GM linked can choose; a GM may
choose for anyone.

## 6. The hero-point reset ([S6], D209)

`sheet_rest.session_started` is called when a session goes `in_progress`
(from `session_service` and the reminder task) and applies `rests.session` to
every character sheet once per session, stamping `_rests`. For a sheet whose
character is **linked, choice made, and whose actor is not known to be gone**:
- it does **not** write `hero` locally ("Foundry owns play state"), and
- it **queues one `set_play` command** `{document_id, values:
  [{path: "system.resources.heroPoints.value", value: 1}]}`, built by the
  adapter from the definition's own `rests.session` op (`set hero 1`; the
  adapter maps the sheet path `hero` to the actor path, so a definition that
  changes the session rest changes the command), `source_type
  character_sheet`, `source_index 1`, with the same 14-day expiry;
- it still stamps `_rests[session]`, so the reset is once per session however
  often the code runs.

The rows are inserted in the same transaction as the session's start
(`session_started` "does not commit"); delivery is by the holder's 10-second
drain, with no nudge (the call sites have no Redis handle, and 10 s is
nothing at a session start). The holder applies it; the pull's next frame
sets the sheet's `hero` back to 1. If the world is closed it waits and
applies when the world opens; if the session is over by then the command is
**dropped without applying** when the command's session is no longer the
campaign's last started one (the payload carries `session_id`, so a reset from
three weeks ago cannot fire on a world's opening). Any sheet that is not
linked is reset locally, as today.

## 7. Permissions, privacy, erasure, logging

| Act | Who | Check |
|---|---|---|
| Send, Update from Foundry, the first-link choice | the character's player, or a GM of the campaign | `campaign_characters.user_id == user.id` or `require_gm`; the character belongs to the campaign in the path (no IDOR: 404 otherwise) |
| Read the Foundry strip, the differs summary and the report | the same two | other members get no `foundry` block at all (the members rule, [FM1]), enforced in the serialiser |
| Hot controls locked, the "From Foundry" line | whoever may write hot state today | the lock is a UI state derived from `controls_locked`; the server does not refuse |
| The pull | the holder's token | an actor id of **this campaign's** linked characters only |

- **What a player may see of another's sheet stays as today:** no new route
  returns another member's sheet data. The differs summary names items (a feat
  name, a rank) from the **observed** build, which is the actor the character's
  player and the GM already see in Foundry; nobody else reads it. It is
  built from the build projection **as the reading user may read the sheet**:
  a field the GM keeps GM-only is not named to the player (the diff is
  computed on the visible paths).
- **Foundry's side:** Wayside Table never writes ownership. A created actor is
  the GM's until the GM gives the player Owner. The module whispers that to
  GMs ("{character} was added to Foundry. Give {player} Owner so they can play
  it.", GM whisper only, the existing channel). Member sync learns a flagged
  actor by its link flag even with no player owner (`members.js` keeps an
  actor that has `flags["quest-board"].link`, so a just-created character
  reads "in the world" and not "gone"). Open question 1.
- **Erasure (D94).** Whatever deletes a `campaign_characters` row (the
  player leaves or is removed, the character or the account is deleted) also
  deletes the link rows with `source_type = 'character_sheet'` for it (the
  observed and baseline projections hold names of feats and items of that
  character) and cancels its queued `character_sheet` commands. Erasing a
  member's recordings keeps their character and its sheet, so it keeps the
  link too. **The actor in Foundry is the table's, not Wayside Table's, and is
  left in place**; the erasure confirmation says so for a linked character
  (the existing rule: Wayside Table does not reach into Foundry to delete).
  `foundry_actors` rows already go with the world.
- **Logging.** Counts, ids, kinds and error *codes* only: never a character
  or item name, never a value, never a projection. The module logs `quest-board |
  character_play 3 actors` and not what. The projections are stored, not
  logged, and capped (48 KiB observed, 48 KiB baseline, 4 KiB report).
- **Consent and recording** are untouched. No audio, no bot change: no
  `/api/bot/*` route changes, so **no `BOT_CONTRACT_VERSION` bump** and the
  bot is not involved.

## 8. Data, commands, module, frontend, wording

### Data (one migration, revising the head at build time)

- **`foundry_links`:** CHECK `source_type` gains `character_sheet` (source id
  = the sheet's id, no FK, as before: deleted with the character's erasure
  step above); new nullable columns `foundry_build jsonb`,
  `foundry_build_hash text`, `foundry_build_at timestamptz`,
  `baseline_build jsonb`, `baseline_hash text`, `play_at timestamptz`,
  `report jsonb` (default `[]`). No new table.
- **`foundry_commands`:** CHECKs gain the kinds `create_character`,
  `update_character`, `set_play` and the source type `character_sheet`.
- **`campaign_characters.foundry_link_source`:** CHECK gains `sent`. A
  snapshot never overrides it, as for `gm`.
- **`character_sheet_versions.kind`:** CHECK gains `foundry`.
- **`character_sheets`:** nothing. Provenance is `source_ref.foundry`,
  freshness of play state is `resources["_foundry"]`.
- **The definition:** `imports.foundry` and `exports.foundry` in
  `app/sheets/builtin/pf2e/character.json` (paths, enum maps, the feat
  slot rule, the hot rows). This is a content change to a built-in definition:
  `ensure_builtin` keys on a digest, so **before building, check that an
  additive `imports`/`exports` edit does not demand "Update to version 2" on
  every existing sheet** (it should not: no field changes); if it does, the map
  moves into the adapter and the definition stays untouched.
- Downgrade deletes `character_sheet` links and commands of the new kinds,
  maps `sent` → `gm` and `foundry` → `import`, then restores the CHECKs.
  Tests use `create_all`, so nothing a migration seeds is assumed; the
  migration seeds nothing.

### Commands and frames (all additive to the socket)

- Commands: `create_character`, `update_character`, `set_play` (above).
- server → module requests: `watch` (actors + play paths + item types),
  `build` (actor ids + the build paths: scalar paths and per-item-type field
  lists, ≤ 40 paths per request, `PATH_RE` shaped).
- module → server events: `character_play`, `character_build`,
  `character_gone`. The server accepts them from the holder only, and treats
  an unknown `name` as today (debug log, dropped).
- Existing results (`result`) carry the new `items` and `build` fields.

### Module (`webapp/backend/app/foundry/module/scripts/`)

- `character.js` (new, with `node --test` tests): the watcher, the hooks, the
  debounce, the projection reader, the caps. **No Foundry globals**; the world
  is reached through injected functions like `members.js`.
- `apply.js`: three kinds; `create_character` (type `character`, our flag
  scope only, compendium resolution per item, order of creation, starting
  play state, read-back), `update_character` (the build allow-list, matching
  and the removal of only flagged items, `adopt` for an actor with no flag
  and only if its type is `character`), `set_play` (a fixed list of two or
  three paths, `Number.isInteger` and a range). `checkDocument` accepts type
  `character` for these kinds only. The `type: npc` rule stays for the NPC kinds.
- `members.js`: keeps an actor that carries our link flag even with no player
  owner; `PATH_RE` allows a leading underscore.
- `main.js`: wiring, `fromCompendium`, the whisper strings; `lang/en.json`.

### Server

`app/foundry/adapters/pf2e_character.py` (build/play maps, `project_build`,
`character_document`, `play_ops`, `session_play_command`),
`app/foundry/adapters/base.py` (optional methods, so an adapter without them
means no Send, D36), `app/sheets/importers/foundry.py` (pure),
`app/services/foundry_sheets.py` (send, choose, differs, update, apply_play),
`app/services/foundry_push.py` (source type, link by sheet, result handling),
`app/services/foundry_link.py` (the three events and two requests),
`app/services/sheet_import.py` (the source argument), `app/services/sheet_rest.py`
(the linked branch of `session_started`), `app/services/sheet_service.py` (the
hot-row list gains the definition's Foundry rows), `app/routers/foundry.py` and
`app/routers/sheets.py` (routes below), the erasure routine.

Routes (errors `{"detail": …}`; the campaign's character is always looked up
in the path's campaign):
- `GET   /api/campaigns/{id}/characters/{cid}/foundry/sheet` (state above)
- `POST  /api/campaigns/{id}/characters/{cid}/foundry/send` → 202
  `{command, delivery: "now" | "waiting" | "unchanged"}`; 409 for no world,
  system mismatch, a pending choice (use the choice), an old module, a send
  already waiting (returns that command, 200)
- `POST  /api/campaigns/{id}/characters/{cid}/foundry/choose` (above)
- `GET   /api/campaigns/{id}/characters/{cid}/foundry/diff` → the list for
  "See what's different" (`{lines: [{label, from, to, kind}]}`)
- `POST  /api/campaigns/{id}/characters/{cid}/foundry/update` (above)
- Rate limit: the existing push limiter, 30 a minute.

### Frontend

- `pages/sheet/FoundryStrip.jsx` (new), in the sheet header under the title:
  **none** (absent) | "Send to Foundry" | the choice card | "In Foundry" with
  last-heard, **Send to Foundry** and (when it differs) the banner with **See
  what's different** and **Update from Foundry**; states **Sending…**,
  **Waiting for Foundry**, **Couldn't send** with **Try again**, and the one
  line for an old module.
- `pages/sheet/FoundryChoice.jsx` (new) and `FoundryDiff.jsx` (the list; a
  `<details>`-free plain list, phone-first).
- `pages/sheet/Hot.jsx`, `HotBits.jsx`, the table card: the read-only state and
  the one line when `controls_locked`.
- `pages/sheet/Versions.jsx`: the `foundry` kind's label.
- `pages/Members.jsx`: the Foundry line gains one link, "Open sheet", when a
  choice is pending, and nothing else (the choice lives on the sheet).
- `api/foundry.js`: the five calls; polling `GET …/sheet` every 2 s for up to
  30 s after Send (the NPC button's pattern), and the existing sheet poll
  for `resources_rev` carries the pull.
- `docs/design/redesign-surfaces/CATALOGUE.md`: new rows under WIKI-19
  (the strip, the choice, the banner) and CAMP-8 (the pending marker), and a
  note on TABLE-1's locked controls. A D-number for each of the owner's
  answers below.

### Wording (a new Wording Review part, "al"; all proposed)

- Strip: "Send to Foundry" · "Adds this character to the Foundry world." ·
  "Sending…" · "Sent to Foundry." · "Waiting for Foundry. It goes when a GM opens
  the world." · "Foundry couldn't take it: {error}" · "Try again" · "In
  Foundry as {name}" · "From Foundry, {when}" · "Update the Wayside Table
  module in Foundry to send characters."
- Choice: "This character is in Foundry as {name}. Which one is right?" · "Use
  Wayside Table's sheet" · "Foundry's actor will be changed to match it." ·
  "Use Foundry's character" · "The sheet will be updated from Foundry. The old
  sheet is kept as a version you can put back." · "Make this character's sheet
  from Foundry's" · "Foundry will change:" · "As of {when}, the last time
  Foundry was open."
- Differs: "Foundry's build differs" · "Update from Foundry" · "See what's
  different" · "Level {from} → {to}" · "{n} feat added" / "{n} feats added" ·
  "Updated from Foundry" (version label) · "{name} reached level {n}" (the
  milestone, as for a level-up).
- Locked controls: "Foundry keeps this up to date." · "Foundry will replace
  this when the world opens."
- Send report: "Foundry works this out differently: {label}. Wayside Table {a},
  Foundry {b}." · "Not sent: {name} isn't in Foundry's compendium." ·
  "{name} is an item's spells, not on the sheet."
- Module whispers (GMs only): "{name} was added to Foundry from Wayside Table. Give
  {player} Owner permission so they can play it." · "{name} was updated from
  Wayside Table." · "{name} couldn't be sent: {error}"
- Erasure: "This character's actor stays in Foundry. Delete it there if it
  should go."

## 9. Tests

**Fixtures from the iconics, structure only.** A committed fixture is
**stripped to structure**: ids, slugs, numbers, types and names, **never a
description, a rules array, a publication block or any text Paizo wrote**. The
stripper is an **allowlist**, not a denylist (a key not named is dropped), kept
as `scripts/foundry_strip_actor.mjs` and run on the container's *copy* of the
pack with Foundry's own `classic-level` exactly as the investigation did (the
live store is never opened). Kept: per actor `name`, `type`, `system.details.level.value`,
`system.details.keyability.value`, `system.build.attributes.{manual,boosts}`,
`system.skills.*.rank`, `system.resources.*`, `system.attributes.hp`,
`system.details.languages.value`; per item `type`, `name`, `_stats.compendiumSource`,
`system.slug`, `system.level.value`, `system.category`, `system.location`,
`system.quantity`, `system.equipped`, `system.containerId`, `system.traits.value`
(trait slugs), `system.slots` (ids and counts), `system.prepared`,
`system.tradition`, `system.ability`, `system.uses`, `system.hp` (class and
ancestry hit points as numbers), `system.speed`, `flags.pf2e.grantedBy`.
Everything is in `webapp/backend/tests/fixtures/foundry_pf2e/<actor>.json`.
The set (seven actors, about 50 KiB): **Feiya 1 and 5, Seelah 1 and 5, Samo 1
and 5** (the level-up pairs; Feiya is the prepared caster with a focus entry
and an item's entry), **Kyra 7**, and **Seoni 5** (a spontaneous caster; her
entry's shape is read when her fixture is made, not assumed here). A test fails if any fixture holds a key outside the
allowlist or a string over 80 characters, so a later refresh cannot leak text.
`Ossian Vale` (the world's own, no items) is a hand-written fixture. The
existing `## Synthetic audio fixtures` rule is untouched; these are JSON.

**Backend (pure first).**
- `pf2e_character`: `project_build` for each fixture: counts per list, the
  half-point ability, granted items skipped, spellcasting entry choice (Feiya
  gets the prepared one; the focus entry feeds `focus_spells`; the staff's
  spells are reported), coins excluded, consumables excluded from the
  projection but present in the play rows.
- **Level-up fixture:** the projection of Seelah 1 against Seelah 5 must be
  exactly the diff recorded above (nine feats, three equipment adds and
  removes, the level, two skill ranks) as a `differs` summary, and
  `update from Foundry` applied to a sheet built from Seelah 1 gives a
  sheet equal to the one built from Seelah 5 (feat rows, `slot`/`level` from
  `location`), a `level_before` version and a `foundry` version, the XP spent
  once, and **Put back** restores the Seelah 1 sheet.
- Importer: `ImportResult` for each fixture against the pf2e definition with
  `fit`; unmatched names kept as text and reported; compendium id before slug
  before name; a fixture row with no rules record.
- Send (`character_document`): create for Seelah 5 (items by reference, lore
  raw, feats with `location`, no play paths except the starting state),
  update for the same (no `system.attributes.hp`, no `resources`, no
  `consumable` quantity, no condition item; an unflagged item is not in
  `remove`), idempotent unchanged hash, a GM-only field is left out for a
  player's read.
- Play: `play_ops` for Feiya (hp, hero, focus, a prepared slot `expended`,
  dying/wounded as conditions) and bounds; a frame with a foreign actor id, a
  pending-choice character, another campaign's id; `apply_play` bumps
  `resources_rev` only on change; a write for a locked path; "Foundry wins"
  (a Wayside Table write, then a frame, then the Foundry value).
- Socket: `watch` and `build` on becoming the holder and after a link change;
  a `character_play` from a non-holder is ignored; oversize and malformed
  frames are refused without storing and without closing the socket.
- Routes: Send, choose, update, diff: GM, own player, another player (403),
  another campaign's character (404), no world, system mismatch, pending
  choice, old module, double click (one command), choose twice (409), stale
  `expected_hash` (409), stale `expected_version` (409).
- Session start: a linked sheet gets one `set_play` and no local write; an
  unlinked sheet is reset as today; the command carries the session id and
  expires; a replay of `session_started` queues nothing.
- Erasure: the link rows and the waiting commands go with the member.
- Migration: upgrade, downgrade `-1`, upgrade, with rows of the new kinds and
  of `sent` and `foundry` present.
- Logging: a test captures log output through a full pull, Send and update and
  asserts no fixture name or value appears.

**Module (`node --test`, fake Foundry globals).** `character.js`: only watched
actors; the diff check on `updateActor`; embedded `updateItem` on conditions,
spellcasting entries and consumables; debounce and the 2 s ceiling; collapse
while disconnected; the 16 KiB and 48 KiB caps; holder only; `deleteActor`;
paths re-checked; a value that is not a primitive is dropped. `apply.js`:
create order, applied once and a resumed half-done create, the update
allow-list (a `system.attributes.hp` path is refused), removal of flagged
items only, `adopt` only for type `character`, `set_play` with a path off the
list refused, an actor not made by Wayside Table refused without `adopt`,
`manual` flag only on our own actors, never logs a payload.

**Frontend (vitest).** The strip's every state; the choice card (both
previews, confirm, the no-sheet variant); the banner and the list; locked
controls with and without a holder; the phone layout; singular and plural.

**Live, on foundry-dev with the owner** (the D337 pattern; the dev bot has no
Discord, and the dev host has real users and nothing outbound): create Seelah 5
from a Wayside Table sheet and compare the actor with the compendium's;
send again (no changes); damage her in Foundry and watch the sheet follow;
spend a slot and a potion; level her up in Foundry and see the banner,
update, and put back; the first-link choice both ways on an existing actor;
close the world, change HP in Wayside Table, open it; start a session and see
hero points come back to 1. **The CHECK list** (things this document reads
from pf2e's code but has not seen run, each confirmed on foundry-dev before
the build is called done): that adding a class item grants its features and a
level change grants the next level's (else the module calls the class's
`ensureClassFeatures`); that `item._stats.compendiumSource` reads through a
path the module can evaluate; that `system.abilities.<k>.mod` prepared is
floored and the half is exposed; that a created `character` with
`manual: true` shows the typed modifiers; that a prepared entry's
`expended` is true only when spent.

## Decided (Q279 (a), owner, 2026-11-24: all seven as recommended, D369)

The seven questions below were answered exactly as recommended, and are recorded
as **D369**; the requirements at the top of this document are **D367**. The text
is kept as it was asked.

1. **Who owns the actor Wayside Table creates?** The module never writes
   ownership (a standing rule), so a created character is the GM's until
   someone gives the player Owner in Foundry.
   - (a) **Recommended:** keep the rule; whisper the GM "Give {player} Owner",
     and keep the actor visible to member sync by our flag.
   - (b) Let the module give Owner to the Foundry user whose name equals the
     member's display name, when exactly one matches (and say so in the
     whisper). Faster, and it writes ownership, which this module has never done.
2. **Wayside Table's own hot controls for a linked character.** Foundry owns
   play state, so a write in Wayside Table is overwritten by the next pull.
   - (a) **Recommended:** read-only while a holder is connected and the actor
     is in the world; usable (and overwritten when the world next opens) when
     it is closed, with a line saying so.
   - (b) Always read-only for a linked character.
   - (c) Always usable; the pull overwrites without a word.
3. **Consumables and ammunition.** "Expended items" are play state, but an
   inventory row's `qty` is a versioned column.
   - (a) **Recommended:** consumables and ammo are created on the first send
     and then Foundry's: their counts are pulled into the row's `qty` as a hot
     column (no version), they are not in the "build differs" check, and a
     used-up one (deleted by `autoDestroy`) leaves a row at 0, not a banner.
   - (b) They are ordinary equipment: a potion drunk raises "Foundry's build
     differs" and every use makes a version after Update.
4. **Coins on the first send.** Gold is the ledger's (and v5.1 mirrors it).
   - (a) **Recommended:** none travel in either direction in this slice; a
     created actor starts with no coins.
   - (b) The first send creates the sheet's `wealth.*` as coin items once, then
     the ledger takes over. Risk: counted twice when v5.1 lands.
5. **An adopted actor built with boosts.** Send can only write modifiers to an
   actor in manual mode (pf2e ignores them otherwise).
   - (a) **Recommended:** never flip it; a difference is a report line and the
     player changes it in Foundry's builder.
   - (b) Flip it to manual on adoption: Wayside Table's modifiers win, and
     Foundry's boost builder stops working for that actor.
6. **A level taken in Foundry and the XP ledger.** "Update from Foundry" with a
   higher level spends the XP and writes a milestone, as a level-up does.
   - (a) **Recommended:** yes, so the sheet does not claim a waiting level it
     already has, and the campaign's story shows the level.
   - (b) Change only the level: XP and milestones are the GM's to set by hand.
7. **Version limits.** The sheet side needs the first Wayside Table module that
   speaks these frames (`CHARACTER_MIN_MODULE`). Recommended: ship it with
   v5.0.x's module and let a campaign on an older one see the one-line "Update
   the module"; no compatibility shim for the NPC-only module.

## As built (2026-11-24)

Where the build differs from the design above, and what was confirmed.

- **The link's source id is the character's, not the sheet's.** A character with
  no page can still be linked and read in (the sheet is made from Foundry's),
  and erasure follows the character. `foundry_links.source_type =
  'character_sheet'`, `source_id` = `campaign_characters.id`, `source_index` 0
  for the build and 1 for play commands.
- **The migration is `e9007a1b2c3d`, revising `c9006a1b2c3d` (the #1428 branch's; merge order #1431, #1428, this).** Besides the
  columns listed it widens the two `source_type` CHECKs, the command `kind`
  CHECK, `foundry_link_source` (`sent`) and the version `kind` (`foundry`).
- **The fixtures are eight actors, about 245 KB** (Feiya 1 and 5, Seelah 1 and
  5, Samo 1 and 5, Kyra 7, Seoni 5), not 50 KB. Not every item has a compendium
  source (Kyra's feats and spells carry none), so matching falls back to the
  slug and then the name, as designed.
- **Seelah 1 to 5, as the importer reads it:** six chosen feats, two class
  features (Blessing of the Devoted, Weapon Expertise), plus Blessed Shield,
  which another feature granted and is therefore derived and not read; a
  half-plate, a shield and a longbow added, a scale mail, a steel shield and a
  shortbow removed. A deity can itself be a granted item (Seelah's is), and is
  read all the same.
- **The three sources of truth in pf2e were read from `pf2e.mjs` on foundry-dev
  (8.7.0):**
  1. a level change on an actor with a class runs `class.createGrantedItems({level})`
     in the actor's `_preUpdate` and creates the class features of the levels
     gained, so a module `update({"system.details.level.value": n})` needs no
     fallback;
  2. `_stats.compendiumSource` is a real property of every embedded item
     (pf2e's own `sourceId` getter reads `_stats.duplicateSource ??
     _stats.compendiumSource`), so the module's path works;
  3. `system.abilities.<k>.mod` keeps the half point (`.5`) and clamps to -5..10,
     with `base` the truncated value, so "floor, and `.5` is partial" is right.
- **Watch frame.** One request, `watch`, carries both specs (`play` and
  `build`), and is re-sent on becoming the holder and on a Refresh. The create
  command carries its own `read` spec so its result can report the actor back
  without a prior watch.
- **A stale hero reset is dropped.** Before a claimed batch goes to the holder
  (`foundry_sheets.drop_stale_resets`), a `set_play` whose session is no longer
  `in_progress` is cancelled (`error_code "stale"`), never sent; the module also
  ignores a `set_play` marked `stale`. A newer session's reset replaces a still
  queued older one.
- **`inventory.qty` is hot only for a sheet whose character is linked to an
  actor** (`Ctx.foundry_linked`, `hot_columns(..., linked=True)`). On an unlinked
  sheet it stays a versioned column and the hot-write route refuses it.
- **A class or ancestry that differs from the actor's is skipped and reported,
  not replaced.** That is the v5.0 rule: replacing one would delete the items it
  granted; the GM changes it in Foundry.
- **How long a send takes, and why (#1443, measured on the dev world with Ossian's 23 items).**
  - rc3 took about 2½ min: one `getDocument` per compendium entry (about 6.4 s each on pf2e) and one `createEmbeddedDocuments` per item (1–5 s each, one actor preparation each).
  - Now: names resolve against the in-memory indexes (milliseconds), every entry is fetched a pack at a time with `getDocuments({_id__in})` (2.7 s for 21), the class, ancestry, heritage, background and deity are made one by one (one call for all of them measured slower: 90 s against 48), and every other new item goes in one call, spells in one more.
  - End to end: 80 s cold, 45 s once pf2e has its compendiums loaded.
  - Almost all of what remains is pf2e building its ChoiceSet prompts (a rogue's racket, Natural Ambition's feat, Versatile Human's general feat): 10–70 s each, before the prompt shows.
  - Pre-answering a choice did not work for the racket: the Rogue class grants its features through `system.items`, not a GrantItem rule, so neither `rulesSelections` on the class nor a `preCreateItem` hook nor `preselectChoices` reaches it.
  - The owner's goal is under 10 s; a send with no choices to make, or a re-send, can approach it; a first send of a class with choices cannot, while pf2e builds those lists.
- **Answering from the sheet (v5.1, measured 2026-11-28).** Presetting
  `flags.pf2e.rulesSelections` on an item's data does not stop pf2e asking,
  whether the ChoiceSet is the item's own (Versatile Human
  `versatileHeritage`, Natural Ambition `naturalAmbition`) or granted (the
  rogue's `roguesRacket`). pf2e builds the list and prompts anyway, and the
  build time is the same with or without (cold about 48 s, warm 12–15 s). What
  works is answering the prompt: the payload carries `answers` (the sheet's
  subclass, feats and class features by name), and while it is applied the
  module hooks `renderPickAThingPrompt` and clicks the `.select-button` whose
  text matches one. The prompt resolves and the choice is granted (the Thief
  racket, measured). A prompt with no match, or a searchable-dropdown one
  (Versatile Human's general feat), is left for the GM. This saves the GM's
  clicks, not pf2e's list-building, so under 10 s for a class with choices
  stays out of reach.
- **Foundry's questions (D370, Q280 (a)).** The module answers what the sheet records where it can (`answerSubclass`, a class's own single ChoiceSet; it does not reach the rogue's racket, above). Foundry asks the GM the rest, behind the notice "Wayside Table is adding {name}'s build. Foundry may ask you a few questions." While it applies, the module sends `{type: "progress", id}` every 15 s and the server restarts that command's 60 s wait (`touch_command`), so a long apply is neither resent nor failed. A result that arrives after a `no_answer` failure is still taken.
- **`CHARACTER_MIN_MODULE` is `"5.0.0-rc3"`**: the name lookup (#1440) is in the
  rc3 module, and an rc2 module would refuse a payload that carries one.
- **The first-link preview says only what "Keep Wayside Table's" writes**
  (#1440, `what_a_send_changes`): abilities of a boost-built actor (D369), a
  class, ancestry, heritage, background or deity Foundry already has, and
  Foundry's own items are left out of the list, each with a note.
- **Play state from an actor with no maximum hit points is not pulled**
  (#1440): an actor not built yet in Foundry reports 0 / 0, which zeroed the
  sheet's current HP in the re-test.
- **Not done:** a prepared spell's `expended` flag and a consumable's count follow
  the design but were not seen on a live actor: see the owner's re-test list.

### The strings as built (Wording Review part "al")

Sheet page, the Foundry strip (`pages/sheet/FoundryStrip.jsx`, `SAYS`):
"Send to Foundry" · "Adds this character to the Foundry world." · "Sending…" ·
"Sent to Foundry." · "Waiting for Foundry. It goes when a GM opens the world." ·
"Foundry couldn't take it: {error}" · "Try again" · "In Foundry" ·
"From Foundry, {when}" · "Update the Wayside Table module in Foundry to send
characters." · "{name} is in Foundry as well, and the two may differ. Which
version should be used?" · "Keep Wayside Table's" · "Update Foundry to match." ·
"Keep Foundry's" · "Update this sheet to match. The old sheet is kept as a
version you can put back." · "Make this character's sheet from Foundry's" ·
"Foundry will change:" · "As of {when}, the last time Foundry was open." ·
"Foundry's build differs" · "See what's different" · "Hide what's different" ·
"Update from Foundry" · "Updating…" · "Updated from Foundry." · "Foundry keeps
this up to date." · "Foundry will replace this when the world opens." ·
"Confirm" · "Cancel". Banner summary lines: "Level {a} → {b}", "{n} feat added" /
"{n} feats added", "{n} item added" / "{n} items added", "{n} proficiency
changed" / "{n} proficiencies changed", "{n} thing changed" / "{n} things
changed". Diff lines: "{Label}: {from} → {to}", "Feats added: {name}", "Items
removed: {name}", "Lore {name}: {from} → {to}".

Server refusals (`foundry_sheets.py`): "Pair a Foundry world in Settings first." ·
"Foundry sheets are currently only supported for Pathfinder 2e." · "Update the Wayside Table module
in Foundry to send characters." · "Choose first: which one is right, Wayside Table's
sheet or Foundry's?" · "That choice is made already." · "This character isn't
linked to a Foundry actor." · "Only a GM or the character's player can do that." ·
"This character has no sheet to send yet." · "Foundry hasn't reported this
character yet. Open the world and try again." · "Foundry's build changed. Look at
what's different again." · "That character is too large to send."

Module whisper to GMs (`lang/en.json`, `QUESTBOARD.Whisper.CharacterArrived`):
"{name} was added to Foundry from Wayside Table. Give its player Owner permission so
they can play it." An update reads the existing "{name} was updated from Wayside
Table."; a hero point reset is silent.

Version label ("From Foundry") and the milestone ("{name} reached level {n}") are
the version kind `foundry` and the existing level-up milestone.
