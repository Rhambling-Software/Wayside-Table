# Character sheets and stat blocks: the design (lane 9, D73, #720)

**What this is.** The shape of the feature the owner asked for on 2026-09-21: a stat block that
is a full, system-specific character sheet — every field of the standard and extended sheet,
for NPCs and player characters; items, weapons and spells from the loaded content; prose kept
on the wiki page; rolling at creation — that **works for any game system a group uses**, the way
rules and bestiary content packs already do. It records the research behind it, the decisions
(D74 to D85), the data model and the definition language, and what each phase builds. The
drawings are lane 9 of the prototype (`/feedback/prototype/lane9`, surface WIKI-19).

**Where it comes from.** Three surveys made for this design on 2026-09-21: the anatomy of
sheets and blocks across eight systems (Pathfinder 2e Remaster, D&D 5e SRD 5.2.1, Call of
Cthulhu 7e, Blades in the Dark, Savage Worlds, Dungeon World, Cypher, Fate); how existing tools
model sheets generically (Foundry VTT, Roll20, Fantasy Grounds, Alchemy, Let's Role, Kanka,
World Anvil, Obsidian's Fantasy Statblocks, and the open data formats and dice libraries); and a
read-only survey of what Wayside Table has today. Their findings are summarised in §2; the full
notes are on #720.

---

## 1. Goals, and what is out

**Goals**
1. A player character has a sheet a player would recognise from the game's own sheet, with every field, and it does the arithmetic.
2. An NPC or creature has a stat block in the system's own canonical order, and a GM can look one up, put it on a card, and show it to the table.
3. Items, weapons, spells, feats, conditions and the rest come from the loaded content with their full text and numbers, and go onto the sheet and the page.
4. A backstory, appearance and the like live on the wiki page, written once, and the sheet shows them.
5. A character can be started from the system's own creation rules, including its rolls.
6. **Any game system.** A system's sheet is a definition shipped in a content pack; adding a system means writing data, never code. A system with no definition still gets a usable sheet.
7. Nothing on a sheet leaks: per-field visibility uses the one audience picker (#593), and a creature's block is the GM's until shown.

**Out.** Rolling attacks, checks and saves during play — that is the table's own dice, or Foundry's, not Wayside Table's (D85, the owner's call on review); a party or crew sheet as a third kind (allowed by the model, not drawn); anything that reproduces a system's rules text the licence does not allow (§8).

## 2. What the research settled

1. **Source and derived are different layers.** Every serious engine (Foundry, pf2e) stores only source values and computes the rest from the same definition; Roll20 materialises derived values and it is the root of its worst problems. Wayside Table stores source values plus the definition version and computes on read, on server and client alike, from one definition. A published projection is kept only as a cache for the wiki page, search, the LLM and Discord.
2. **A creature is not a lighter character.** In PF2e and 5e alike an NPC is the same shape as a monster: a stored, precomputed block in a fixed canonical order, with creature-only fields (level or CR, rarity, immunities, senses, gear, limited-use notation) and none of the character's bookkeeping (XP, hero points, feats by level, bulk, the dying track). The model therefore has **two definitions per system** that share one vocabulary, and a one-way projection from a character to a block.
3. **Things a character has are entries, not fields.** Foundry's owned items and Let's Role's repeater rows are the right model: a sheet carries embedded rows for its weapons, spells, feats and gear, each pointing at the pack entry it came from. Foundry copies without provenance and pays for it with mandatory migrations; Wayside Table keeps the provenance.
4. **Modifiers are declarative.** pf2e's rule elements and Foundry's active effects — target, mode, value, predicate, stacking type — let a pack say what a +1 longsword or the frightened condition does without code. That is what removes the last reason for code in packs.
5. **Almost every number is a formula plus a lookup table**, and the conditional cases are only three kinds: a cap (armour's Dex cap, +4 at level 1), a threshold that switches a penalty on (armour's Str requirement, encumbrance), and a mode switch (finesse, prepared or spontaneous). A computed field needs a lookup primitive, a rounding rule and a typed bonus stack, so it can show its derivation the way the PF2e sheet prints `10 + Dex + Prof + Item`.
6. **Rolling at creation is a per-field generator, not a mode.** Only 5e and Call of Cthulhu roll anything at creation, and both offer an array instead. Point buy, arrays, boosts and dice are four generator kinds on a field.
7. **Two views over the same fields**: a full sheet and a compact block. Fantasy Statblocks' layout-as-JSON-blocks is a proven declarative vocabulary for the block view across five systems; its JavaScript block and string callbacks are the parts to leave out.
8. **A tiny, total expression language** over `@a.b.c` paths, with no eval, no dice in computed fields, and cycles rejected at pack validation, is the formula layer; dice go through a dice library after path substitution. rpg-dice-roller (JS, MIT) and d20 (Python, MIT) exist for that.
9. **What Wayside Table has today** is twelve flat numbers per system with seven scalar field types, one version per system rather than per sheet kind, one visibility for the whole block, GM-only editing on `npc` and `creature` pages only, packs that can create a schema once and never revise it, no system-to-system conversion, and no Foundry actor import or export. Spells and items are prose. The pack format, the reference entries and their search are sound and are kept.
10. **Licensing splits the pack list.** PF2e Remaster (ORC), 5e SRD 5.2.1 (CC BY 4.0, one subclass per class), Blades, Dungeon World and Fate (CC BY 3.0) and Cypher (its own open licence, with a mandatory notice) can ship as first-party packs with sheet definitions and content. Call of Cthulhu 7e and Savage Worlds have no open rules text, so they ship as a definition authored from the game's public vocabulary with the content loaded by the administrator. Even ORC and CC BY packs keep setting proper nouns (deities, places) as a separate optional list. 5etools data is DMCA'd verbatim text and is never imported; Pathbuilder's JSON is an importer, never a storage format.

## 3. Decisions

| # | Decision |
|---|---|
| **D74** | **A sheet is its own document.** It stores source values, embedded entries with provenance, and hot resources; derived values are computed from the definition on read, identically on server and client, and never stored as truth. The wiki page keeps the prose and shows a published projection of the sheet. The sheet has its own editor and its own autosave (as Prep does, D40); lane 6c's one Save covers the page's own parts. |
| **D75** | **Two definitions per system**: the character sheet and the creature block, sharing one vocabulary of field types, traits, action costs and dice. A character can be projected to a block, one way. Today's `npc` and `creature` schemas become the block definition. |
| **D76** | **Definitions are data, in packs.** A content pack ships a system's sheet and block definitions — fields, tables, entry schemas, modifiers, generators, views, imports, migrations — validated on upload, with no code. First-party packs for Pathfinder 2e Remaster and D&D 5e (SRD 5.2.1) ship with Wayside Table; Blades in the Dark, Dungeon World, Fate and Cypher follow; Call of Cthulhu and Savage Worlds ship as definitions only. A system with no definition gets the **generic sheet**. |
| **D77** | **Visibility per field, with the audience picker.** A creature's block is GMs only until the GM shows it to the table, whole or by field; a character's sheet is the party's to read except fields its player marks "just you and the GM"; the GM sees everything. A character's own player edits their sheet; the GM edits any. |
| **D78** | **Creation is the system's own.** Each field that the system fills at creation carries a generator — dice, an array to assign, point buy with a cost table, boosts, or a fixed value — and the sheet walks the steps in the system's order. Every roll is shown and kept with the sheet; re-rolling is allowed only where the method allows it. **Levelling up is the same machinery** (added on the owner's review): the definition's `levels` table says what each level brings — hit points, features, feats and choices, skill increases, boosts — and Level up walks it in order, shows What changes, keeps a version first, then applies (`IS-437`). |
| **D79** | **Entries come from the loaded content with provenance.** A weapon, spell, feat or condition on a sheet is a row pointing at the pack entry (pack, entry, slug) with the entry's name and kind copied beside it, so a disabled or removed pack degrades the row to its name rather than breaking the sheet. "Make it mine" copies an entry's data into the campaign's own page (`IS-068`, `IS-123`). |
| **D80** | **Modifiers are declarative** — target, mode (add, multiply, override, upgrade, downgrade, cap), value, when, stack — and ride on entries and conditions. Every computed value can show its derivation. |
| **D81** | **Prose stays on the page.** Backstory, appearance, personality and the like are named sections of the wiki page, written once; the sheet shows them read-only with "Edit on the page". |
| **D82** | **Foundry both ways, Pathbuilder in.** A pack's `imports` map turns an actor's Export Data into a sheet (`IS-062`) and a sheet back into an actor where the pack ships the reverse map; provenance is kept so a re-import updates rather than duplicates. Pathbuilder JSON is an importer for PF2e. |
| **D83** | **Versioning per definition, migrations offered and never forced.** A sheet carries the version it was made under; a pack update ships migrations, the GM applies them when ready, and a sheet on an old version stays readable because definitions are deprecated, never deleted. |
| **D84** | **At the table, the block is the card's face.** Find's preview and a shelf card show the block; the GM shows it to the table whole or by field through the reveal (D36's targets); HP, conditions and other resources change from the card, and those are hot writes with no version snapshot. |
| **D85** | **Rolling during play is not Wayside Table's.** Attacks, checks and saves during play are rolled at the table or in Foundry (the owner, on review, 2026-09-21). The sheet rolls only where creation and levelling roll (D78), shows every static number, and has no roll buttons; nor does the card at the table. |

## 4. The model

### 4.1 Entities

**Sheet definition** — one per `(system, entity_kind, version)`; `entity_kind` is `character`, `creature`, or later `group`. Columns: `system_id`, `entity_kind`, `version`, `status` (`draft | active | deprecated`), `pack_id` (the pack that owns it; null for a definition seeded by Wayside Table before packs carried them), `licence`, `definition` (the JSON of §5), `created_at`. `UNIQUE (system_id, entity_kind, version)`. Today's `game_system_schemas` rows are migrated by exploding each into one row per entry type, `npc` and `creature` both becoming `creature`.

**Sheet** — `character_sheets`: `id`, `campaign_id`, `subject_kind` (`lore_entry | campaign_character`), `subject_id`, `system_id`, `entity_kind`, `definition_version`, `data` (source values, keyed by field path), `entries` (the embedded rows, §4.3), `resources` (current values of every resource, track and condition — the hot half), `overrides` (manual values for computed fields the definition marks overridable, each with a reason), `field_visibility` (field path → audience), `rolls_log` (creation rolls, §5.6), `source_ref` (Foundry or Pathbuilder provenance), `updated_by`, timestamps. A player character's sheet hangs off `campaign_characters.id`; an NPC's or creature's off `lore_entries.id`; the wiki page is the prose half in both cases.

**Sheet version** — `character_sheet_versions`: a snapshot of `data`, `entries`, `overrides` and `field_visibility` on every save, with who and when. `resources` are not snapshotted: HP changing twelve times in a fight is not twelve versions.

**Published projection** — `LoreEntry.stats` keeps its envelope shape, `{system, entity_kind, definition_version, block, summary}`, refreshed on save and, debounced, on resource change. It is the cache the infobox, search, the LLM pipeline and the Discord bot read. Nothing else reads a sheet's `data` directly.

### 4.2 Source, derived, and the projection

- **Source** is what a person typed or chose or rolled: `data`, `entries`, `resources`, `overrides`. It is validated against the definition on write; unknown paths are rejected.
- **Derived** is everything the definition computes: modifiers, proficiency, saves, AC, bulk, the block's lines. It is computed on read by one evaluator with two implementations (Python on the server, TypeScript in the browser) run against the same fixtures in CI, so the two never disagree.
- **The projection** is derived data written down for readers that cannot evaluate: the wiki page's infobox, full-text search, the summariser, the bot's card. It carries the version it was computed from and is rebuilt whenever source changes.

### 4.3 Entries

A row in `entries`: `{ id, kind, ref: { pack_id, entry_id, slug, name, kind }, fields: { qty, equipped, invested, prepared, expended, notes, ... }, overrides: { ... }, added_at }`. `kind` is one of the pack kinds (`item`, `spell`, `feat`, `condition`, `class`, `background`, `action`, `other`). `ref` is a hint: the entry's current data is read from `reference_entries` when it resolves; when it does not (the pack is disabled, removed under a notice, or the entry is gone), the row keeps its `name` and `kind` and whatever `overrides` it had, and the sheet says so. Per-row `fields` are the sheet's own and their schema comes from the definition's `entries.<kind>` (§5.4).

### 4.4 Permissions

| Who | Character sheet | Creature block |
|---|---|---|
| The character's own player | edit source, entries, resources, visibility of their own fields | — |
| Other members | read what the audience allows | read only what the GM has shown |
| GM | everything, including lock a field the player may not change | everything |
| Administrator | nothing inside a campaign (as everywhere) | nothing |

Field visibility is the audience picker's five choices (everyone at the table, the party, just you and the GM, chosen people, GMs only). Defaults: a character sheet's fields are **the party's**; a creature block's are **GMs only**; a definition can set a different default per field (a PF2e character's edicts are the table's; a creature's "Recall Knowledge" line is the GM's).

### 4.5 Packs

A `.qbpack` gains `sheets/character.json` and `sheets/creature.json` (JSON, or YAML converted on import), optional `sheets/fixtures/*.json` (sample characters with expected derived values — the pack's golden tests), and `manifest.json` lists them under `sheet_definitions`. `system.json` may create **or update** the definitions of a system the pack itself introduced (`game_systems.created_by_pack_id`); for a built-in system, an update comes from the first-party pack's next version, on the same path. The validator (`questboard pack validate <dir>` and the same code on upload) checks the JSON Schema, that every `@path` and `ref` resolves, that computed fields have no cycles and no dice, that every `when` parses, and that the fixtures evaluate to their expected values; the upload page shows the report before anything is activated (ADMIN-11).

Content entries gain structured `fields` per kind, declared by the definition's `entries` section and filled by the adapters: an item's damage, bulk, price, traits, armour values; a spell's rank, tradition, actions, range, duration; a feat's level and prerequisites. What an adapter cannot map stays in `extra`, as today.

### 4.6 Pipelines

- **Foundry actor import** (`IS-062`): the pack's `imports.foundry` map (source paths to fields; item types to entry kinds) turns an actor's Export Data into a sheet; the existing `foundry_maps` are the seed. `source_ref` records the actor id, so importing again updates.
- **Export**: a sheet exports as Wayside Table's own JSON always, and as a Foundry actor where the pack ships `exports.foundry`.
- **Drafts** (`generate_statblock`, `convert_stats`): unchanged in shape; the target is the block definition's fields, and a draft can carry entries. **Conversion between systems** becomes real: a sheet from another system is converted by the LLM into the campaign's definition and reviewed as a draft (D5).
- **The summariser** reads the projection; the bot's card reads the projection's `block`.
- **Search**: the projection's level, traits and names are indexed; "which characters carry a longsword" is a query over `entries`.

## 5. The definition language

One JSON document per definition. Every key below is data; nothing is executed.

```json
{
  "sheet": { "id": "pf2e-character", "system": "pf2e", "entity_kind": "character", "version": 1,
             "name": "Pathfinder 2e character (Remaster)", "licence": { "id": "ORC", "notice": "…" } },
  "tables": { "proficiency": { "untrained": 0, "trained": 2, "expert": 4, "master": 6, "legendary": 8 } },
  "fields": { … },
  "entries": { … },
  "modifiers": [ … ],
  "generators": { … },
  "rolls": { … },
  "views": { "sheet": [ … ], "block": [ … ] },
  "reminders": [ … ],
  "imports": { "foundry": { … } }, "exports": { "foundry": { … } },
  "migrations": [ … ]
}
```

### 5.1 Field types

| Type | Holds | Options | Examples |
|---|---|---|---|
| `int`, `number` | a number | `min`, `max`, `step`, `default` | level, XP, a CoC characteristic |
| `modifier` | a signed integer, shown with its sign | `min`, `max`, `default` | a PF2e attribute, a 5e modifier |
| `str` | one line | `max_length` | name, deity |
| `text` | a short block of prose | `max_length` | edicts, notes |
| `richtext` | prose that **lives on the wiki page** | `wiki_section` (the heading it reads) | backstory, appearance, personality |
| `bool` | a tick | `default` | heroic inspiration, invested, Shaken |
| `enum` | one of a list | `choices` (inline), or `from` (a pack kind: `class`, `background`) | ancestry, class, alignment, tradition |
| `tags` | several from a vocabulary | `choices` or `from` | languages, traits, armour training |
| `quantity` | a number with a unit | `unit`, `min` | speed 30 ft, bulk |
| `die` | a die type | `steps` (d4…d12, +n) | a SWADE attribute, a DW damage die |
| `percentile` | 1–100 with derived halves | `derive: ["half", "fifth"]` | a CoC skill |
| `dice_expr` | a rollable expression | — | weapon damage, a monster's HP formula |
| `resource` | `{ current, max, temp }` | `max_expr`, `min`, `reset` (short rest, long rest, session, refocus) | HP, spell slots per rank, focus points, luck, bennies |
| `track` | N boxes, some labelled | `size`, `labels`, `segments` (a clock) | death saves, dying and wounded, stress, trauma, harm, fatigue, a Blades clock |
| `rank` | an ordinal on a named scale | `scale` (untrained…legendary, none/proficient/expertise, Fate's ladder), `bonus` (a table) | a PF2e proficiency, 5e proficiency |
| `dots` | 0–N filled circles | `max` | a Blades action |
| `action_cost` | one, two, three actions, free, reaction | — | a PF2e action |
| `rows` | a list of structured rows | `row` (a field map), `min`, `max`, `sort` | Lore skills, strikes, friends and rivals, attacks written by hand |
| `entries` | a list of rows that reference pack entries | `kinds` (which pack kinds), `row` (per-row sheet-owned fields), `filter` (an expression over the entry) | inventory, prepared spells, feats, conditions, class features |
| `computed` | a value from an expression | `expr`, `lookup`, `round` (`down`, `up`, `nearest`), `overridable`, `derivation` (a list of named terms to show), `stack` | everything in §5.3 |

Every field also takes `label`, `hint`, `group` (for the sheet view), `when` (an expression; the field is absent when false — the spells page for a caster, the partial-boost tick above +4), `audience` (the default visibility: `table`, `party`, `gm`), `locked` (only the GM changes it), and `generator` (§5.5). Field paths are dotted (`abilities.str.mod`, `saves.fortitude.rank`); a definition may declare a `repeat` group (the six abilities, the six saves) so the same field appears once per key.

### 5.2 The expression language

Total, side-effect free, and identical on server and client. It has numbers, strings and booleans; `+ - * / %`, parentheses, comparisons, `and or not`; `if(cond, a, b)`; `floor ceil round abs min max clamp`; paths `@a.b.c`; list paths `@entries.inventory[*].fields.qty` with `sum count any all max min`; `lookup(table, key)`; `rank(@saves.will.rank)` for a rank's numeric bonus from its scale; `has(kind, slug)` over entries; `entry.*` inside an entry row's own expressions (the entry's fields) and `row.*` (the sheet-owned fields of that row). A missing path is `null`; arithmetic on `null` is `0`; comparison with `null` is `false`. **Dice terms are rejected in `computed`, `when` and `max_expr`**, and allowed only in `generators` and `rolls`, where a literal is produced by substituting paths first and rolling second, on the server, with the individual dice kept.

### 5.3 Computed values and their derivation

```json
"ac": { "type": "computed", "label": "Armor Class",
        "expr": "10 + min(@abilities.dex.mod, @armor.dex_cap) + rank(@proficiency.armor.current) + @level_if_trained + @armor.item_bonus",
        "derivation": ["10", "Dex", "Prof", "Item"], "overridable": true, "stack": "bonus" }
```

`derivation` names the terms the sheet prints under the value (`10 + Dex + Prof + Item`); `stack: "bonus"` means modifiers targeting this field are stacked by type, so only the best item bonus and the best status bonus apply (PF2e), where `stack: "flat"` sums them (5e). `lookup` covers the tables every system has (level to proficiency bonus, STR plus SIZ to Build, die to half value). The three conditional kinds of §2.5 are `min`/`max` for caps, `if` for thresholds and mode switches.

### 5.4 Entries and their schemas

```json
"entries": {
  "item":  { "row": { "qty": { "type": "int", "default": 1 }, "equipped": { "type": "bool" }, "invested": { "type": "bool" }, "notes": { "type": "text" } } },
  "spell": { "row": { "prepared": { "type": "bool" }, "expended": { "type": "bool" }, "rank": { "type": "int" } } },
  "feat":  { "row": { "level": { "type": "int" } } },
  "condition": { "row": { "value": { "type": "int" } } }
}
```

and on the sheet, `"inventory": { "type": "entries", "kinds": ["item"], "group": "Inventory" }`, `"spells.prepared": { "type": "entries", "kinds": ["spell"], "filter": "entry.rank <= @spellcasting.max_rank" }`. The pack's own item, spell and feat records carry the structured fields the definition names under `entries` (§4.5).

### 5.5 Generators: creation and levelling

```json
"generators": {
  "abilities.*.score": { "methods": [
    { "id": "array",     "kind": "array",     "label": "Standard array", "values": [15, 14, 13, 12, 10, 8], "assign": "free" },
    { "id": "point_buy", "kind": "point_buy", "label": "Point buy",      "budget": 27, "floor": 8, "ceil": 15, "cost": { "8": 0, "9": 1, "10": 2, "11": 3, "12": 4, "13": 5, "14": 7, "15": 9 } },
    { "id": "roll",      "kind": "roll",      "label": "Roll 4d6, drop the lowest", "expr": "4d6kh3", "times": 6, "assign": "free", "reroll": "none" } ] },
  "abilities.*.mod": { "methods": [ { "id": "boosts", "kind": "boosts", "steps": ["ancestry", "background", "class", "free"], "free": 4, "cap": 4, "partial_above": 4 } ] },
  "hp.max": { "methods": [ { "id": "fixed", "kind": "fixed", "expr": "…" }, { "id": "roll", "kind": "roll", "expr": "@class.hit_die + @abilities.con.mod", "per_level": true } ] }
}
```

plus `"steps"`: the system's creation order (concept, ancestry, background, class, abilities, skills, equipment, details), each naming the fields and the `choose N from` choices it involves (`{ "choose": 2, "from": "@class.skill_choices" }`, the 5e SRD shape). The sheet walks the steps; every roll's dice are kept in `rolls_log` and shown; `reroll` says whether a method allows another go.

Levelling uses the same pieces. A `levels` table says what each level brings; `advancement` says when the sheet offers it:

```json
"advancement": { "kind": "xp", "thresholds": "@tables.xp_per_level", "or_gm": true },
"levels": {
  "5": { "boosts": 4, "choose": [ { "kind": "feat", "category": "ancestry" }, { "kind": "feat", "category": "skill" }, { "kind": "skill_increase" } ] },
  "7": { "hp": "@class.hp + @abilities.con.mod", "grants": ["evasion", "vigilant_senses", "weapon_specialization"],
         "choose": [ { "kind": "feat", "category": "general" }, { "kind": "feat", "category": "skill" }, { "kind": "skill_increase", "max_rank": "master" } ] }
}
```

Level up keeps a version of the sheet, walks `levels[n]` in order (HP by its generator, `grants` with nothing to choose, each `choose` as a picker over the loaded content or a list within the rank rules), shows What changes — every derived value before and after, with why — and applies on Reach level n. `advancement.kind` is `xp` (offered at the threshold; the GM may always) or `milestone` (the GM says when). 5e's `levels` carry the ability score improvement or feat at 4, 8, 12, 16 and 19 the same way.

### 5.6 Rolls: creation and levelling only

The only dice the sheet rolls are the generators' (§5.5), at creation and at a new level, kept in `rolls_log`. Rolling during play — attacks, checks, saves — is the table's own dice or Foundry's, not Wayside Table's (D85). The sheet shows every static number (a strike's +7, a save's total) and offers no button for it; nor does the card at the table.

### 5.7 Views

`views.sheet` is pages of groups of blocks — `{ "page": "Statistics", "groups": [ { "title": "Defenses", "columns": 2, "blocks": [ { "field": "ac" }, { "field": "saves.*", "layout": "row" }, { "text": "Use armor's Dex cap if lower" } ] } ] }` — and `views.block` uses the Fantasy Statblocks vocabulary in the system's canonical order: `heading`, `traits`, `inline`, `property`, `table`, `saves`, `list`, `text`, `rule`, each with `field`/`fields`, `label`, `conditioned` (absent when empty) and `dice` (turn "+7" and "(1d6+2)" into roll affordances). A `reminders` list carries the printed rules a sheet shows once (the proficiency table, the action-icon key) — static, never per character.

### 5.8 Imports, exports, migrations

`imports.foundry` maps `system.abilities.str.mod → abilities.str.mod`, item types to entry kinds, and names what is dropped; `exports.foundry` is its inverse where the pack provides one. `migrations` is a list of `{ from, to, ops: [ { rename }, { move }, { default }, { drop }, { compute } ] }` applied only when the GM chooses **Update to version n** on a sheet.

### 5.9 The generic definition

Shipped with Wayside Table for any system without a pack: name; concept; **attributes** as free rows of `{ label, value }`; **resources** as rows of `{ label, current, max }`; **tracks** as rows of `{ label, size }`; tags; inventory as rows of `{ name, qty, notes }`; a rolls list of free formulas; notes on the page. No computed fields, no modifiers. When a pack for the system arrives, its `imports.generic` map promotes the sheet.

## 6. The design within Wayside Table

Drawn on lane 9 (`lane9.html`, WIKI-19) and, where they change, on the surfaces they touch.

- **The sheet page** (WIKI-19): reached from the article's "Open the sheet" and from Members & characters. A document at reading width with the sheet's pages as its Contents sub-list; on desktop the groups sit in two or three columns, on a phone one. Computed values show their derivation on tap. The sheet autosaves with its state in the header (D40). GM-only and "just you and the GM" fields wear the GM colour (lane 6a's rule).
- **Editing**: the same page; fields are inputs where the reader may edit, text where they may not. Entries open a picker over the loaded content (search, kind, level; the entry's own card beside the results), and a row shows the entry's numbers with the sheet's own qty/equipped/prepared beside them. A removed pack's row reads as a name with "no longer in the loaded content".
- **Start a character**: from Members & characters or an empty sheet; the system's steps one at a time; each generator as the method's control (an array to drag into slots, a point-buy grid with the budget, boosts as ticks, a Roll button that shows the dice); Finish writes the sheet and opens it. **Level up** from the sheet header when XP reaches the threshold or the GM says so: the level's steps in order, What changes, Reach level n; a version kept first.
- **The block** (creature): on the article, in the system's canonical order, with GM-only lines marked; "Show the table" opens the reveal with fields to tick; **Project to a block** on a character; the LLM's draft as today, over more fields.
- **At the table** (TABLE-1): Find's preview and a card show the block; HP and conditions change from the card (hot writes); no roll buttons — rolling during play is Foundry's (D85).
- **Prep** (PREP-2): Instant NPC gains **Save with a block**; the NPC tool drafts into the block definition.
- **Rules & bestiary** (WIKI-15): a result gains **Add to a sheet**.
- **Content packs** (ADMIN-11): a pack lists its sheet definitions; the upload report shows the validator's result and the fixtures' verdicts; a system's definitions and versions are listed with which sheets are on which.
- **States**: a sheet on an older version (Update to version 2, with what changes); a sheet from another system (Convert into the campaign's, as a draft); a system with no definition (the generic sheet, with "a pack can promote this"); a page kind with no sheet; a player who may not edit; a pack removed under a notice; the phone reading view; import from Foundry and Pathbuilder; export.

## 7. Phases

| Phase | Builds | Server changes |
|---|---|---|
| **1 · The sheet** | the model (§4), the evaluator in both languages with shared fixtures, the definition validator, the PF2e and 5e first-party definitions, the sheet page and editor, creation and levelling, entries from the loaded content, the block and its reveal, per-field visibility, the projection, the generic definition | `sheet_definitions`, `character_sheets`, `character_sheet_versions`, `rolls_log`; the evaluator; pack format v2 with `sheets/`; entry `fields` per kind; adapters filling them |
| **2 · The edges** | Foundry import and export, Pathbuilder import, conversion between systems as a draft, migrations UI, Save with a block from Prep, Add to a sheet from the rules | `imports`/`exports` maps; draft modes |
| **3 · The community** | the CLI validator with fixtures, Admin's dry-run report, the four CC BY packs and Cypher, the definition author's guide in the project wiki, `amend` overlays on official packs | pack ownership and update rules; the guide |

## 8. Licensing rules for packs

- A first-party definition ships only for a system whose rules text is under an open licence: PF2e Remaster (ORC, with Paizo's notice), 5e SRD 5.2.1 (CC BY 4.0, with the attribution sentence), Blades, Dungeon World, Fate (CC BY 3.0), Cypher (its open licence and mandatory notice).
- Setting proper nouns — deities, places, organisations — are never in a first-party definition or pack; a deity field is a free `str`, and a pack may ship an optional `names` list the administrator can choose not to load.
- Call of Cthulhu 7e and Savage Worlds: a definition from the game's public vocabulary only (field names and shapes), no skill lists with base values, no edges; the administrator loads content they hold.
- The attribution each licence requires appears where the content is read (D64): the foot of the rules chapter, Content packs, and a sheet's own foot when its definition or entries carry a notice.
- 5etools data is never imported; the 5e SRD API, Open5e (per-document licence field) and Foundry's pf2e packs are the sources for first-party content.

## 9. Risks, and the calls made here

- **Two evaluators drift.** Mitigated by one grammar, shared fixtures in CI, and the server as the authority for anything kept (creation rolls, the projection).
- **Rows inline in JSONB make cross-character queries clumsy.** Accepted for phase 1: sheets are tens of kilobytes, and the projection carries what search needs; if "who has a longsword" matters, `entries` can be indexed later without changing the shape.
- **A pack removed under a notice.** Rows degrade to names by design (D79); nothing on a sheet depends on a pack staying loaded.
- **Definitions are a lot of data to author.** The two first-party definitions are the worked examples and the fixtures are the tests; the generic sheet means a group is never blocked on a pack.
- **Performance at the table.** Resources are a separate JSONB column with no version snapshot, and the projection is debounced.
- **Scope.** The sheet is the largest single ask of the redesign. Phase 1 is the sheet and the block for two systems; everything else is a phase, drawn as a seam now.
