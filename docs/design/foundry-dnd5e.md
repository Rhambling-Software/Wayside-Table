# D&D 5e in Foundry: the full adapter (#1399, D357)

Status: design, 2026-11-28. Built against **dnd5e 6.0.6 on Foundry 14** (the
system installed on foundry-dev), read from its `system.json`, `dnd5e.mjs` and
its compendium packs. Nothing here comes from a real session.

D357 (owner, 2026-11-13): every game system Wayside Table supports gets a full
Foundry adapter, Pathfinder being only one. Until this lands, a 5e campaign
gets the generic fallback (#10): an NPC's name and picture in the world's own
NPC type, and a GM-only journal with the rest.

The adapter mirrors the pf2e one (`app/foundry/adapters/pf2e.py`) and writes
exactly the paths the 5e **import** map reads
(`app/reference/adapters/foundry_maps/dnd5e.py`), so a creature imported from
Foundry and sent back lands where it came from. The queue, links, journals,
pictures, whispers, users and the play record are system-neutral already and
do not change.

## Slices

1. **NPCs and creatures** (`npc_actor`, `compendium_ref`): a 5e `npc` actor
   from a conjured NPC, an NPC or creature wiki page, or a rules-library
   creature.
2. **Members** (`member_fields`, `actor_to_member`): level, class and
   subclass, species, HP and AC on Members.
3. **The play record** (`play_fields`, `play_event`, `is_system_message`):
   attacks with hit or miss, damage with its type, saves, checks, typed chat.
4. **Character sheets** to and from Foundry, through the 5e definition's
   `imports.foundry` / `exports.foundry` maps, with everything the pf2e work
   taught (section 5). Last, because it is the largest and needs a live 5e
   world.

Each slice is its own PR. Slices 1–3 can be built and unit-tested against
fixtures; all four want a live check on a 5e world before release.

## 1. The NPC actor (`type: "npc"`)

| Wayside Table (dnd5e schema v1) | Actor path | Notes |
|---|---|---|
| `strength` … `charisma` | `system.abilities.{str,dex,con,int,wis,cha}.value` | **Scores**, not modifiers (pf2e writes `.mod`) |
| `armor_class` | `system.attributes.ac.flat`, with `system.attributes.ac.calc = "flat"` | `ac.value` is derived: never written. `"flat"` so armour items do not override it |
| `hit_points` | `system.attributes.hp.value` and `.max` | NPCs store max. A formula, when the source has one, goes in `.formula` |
| `speed` (free text, "30 ft., fly 60 ft.") | `system.attributes.movement.speeds.walk` (and `.fly`, `.swim`, `.climb`, `.burrow`) | 6.x paths. The old `movement.walk` still loads with a warning: never write it. What does not parse goes to the notes |
| `challenge_rating` ("1/4", "2") | `system.details.cr` as a number: 0.125, 0.25, 0.5, then integers | The import map reads it back as a fraction |
| `size` | `system.traits.size`: `tiny`, `sm`, `med`, `lg`, `huge`, `grg` | The import map's `SIZE_BY_CODE` inverse |
| `creature_type` ("humanoid (goblinoid)") | `system.details.type.value` and `.subtype`; an unknown type goes to `.custom` | |
| Senses (sidebar row) | `system.attributes.senses.ranges.darkvision` etc.; free text in `.special` | 6.x paths |
| Languages (sidebar row) | `system.traits.languages.value` (slugs) and `.custom` (free text) | |
| Alignment (sidebar row) | `system.details.alignment` | Free text |
| Page text | `system.details.biography.public` | What the table may read (the reader's audience rules, as pf2e's `publicNotes`) |
| GM blocks, GM notes | `system.details.biography.value` | GM-facing in the sheet. Players' blocks are never sent |

**Never written**, because 6.x derives them:
- `ac.value` and `ac.formula`;
- each ability's `.mod`;
- `init.total`;
- `spell.dc` and `spell.attack`;
- `details.level`;
- proficiency bonus;
- `hp.bloodied`.

**Nothing is dropped:** as in pf2e, a field with no actor path goes into the
biography as readable text, under the audience it was given.

**Compendium first** (`compendium_ref`). A rules-library creature imported
from a Foundry pack keeps `source_ref = {format: "foundry", id, path}`, and
the ref is `{pack: "dnd5e.<pack>", id}` from the path:
- `monsters` for 2014;
- `actors24` for 2024.

Wayside Table's own SRD 5.2.1 starter pack is not from Foundry, so its creatures
have no ref and are built from stats, which is fine: the stat block is the
same. A by-name lookup in `actors24`, then `monsters`, as characters do on
pf2e, is a later improvement and needs the module (section 5).

**Two rule sets.** dnd5e 6.x ships the 2014 SRD packs (`monsters`, `spells`,
`classes`, …) and the 2024 packs (`actors24`, `spells24`, `classes24`,
`origins24`, `feats24`, `equipment24`). Which set a lookup tries first is
the campaign's rules edition (D371, section 7); the other set is the
fallback.

## 2. Members

Read off each player character:

| Member line | Path |
|---|---|
| Level | the sum of the class items' `system.levels` (`details.level` is derived and not stored on the source) |
| Class and subclass | the `class` items' names, and `subclass` items' names. "Fighter 3 / Rogue 2" for multiclass |
| Species | the item `system.details.race` points at (the type is still `race` in 6.x) |
| HP | `system.attributes.hp.value` and `.max`. `max` is derived on characters, so the module reads the prepared actor, as it does for pf2e |
| AC | `system.attributes.ac.value` (prepared) |

`MemberSummary.ancestry` carries the species, and `heritage` stays empty.

## 3. The play record

6.x **types its chat messages**. `message.type` and `message.system` replace
`flags.dnd5e.roll`, which survives only on migrated old messages. The fields
to read:

| Message | What to read |
|---|---|
| `attack` | `system.ability`, `system.targets[]` (`{name, ac, actor}`), `rolls[0]` (a D20Roll) |
| `damage` | the rolls; each roll's `options.type` (or `options.types`), and `options.isCritical` |
| `save` | `system.ability`, `system.type` (ability, concentration or death), `system.outcome` |
| `check` | `system.ability`, `system.skill`, `system.tool` |
| `base` (no rolls) | typed chat |

- **Hit or miss:** total ≥ the target's `ac`. **Critical** and **fumble:** the d20 natural against `options.criticalSuccess` (default 20), and a natural 1.
- **Not a person** (`is_system_message`): `usage` (item cards), `rest`, `turn`, `request`, `prompt`, `timePassed`, `hitPoints`, `bastion*`.
- **Hidden names (D366):** a target in `system.targets` is a token UUID, checked with the module's existing `nameSeen`, exactly as pf2e's target is.

## 4. What the module needs

Slices 1–3 need **no module change**. The module already creates any actor
type, reads member and play paths the server names, and checks names.

Slice 4 does, see below.

## 5. Character sheets (slice 4): what is different from pf2e

The pf2e lessons carry over:
- the send's per-pack fetch;
- batched creates;
- name lookup;
- the progress frames;
- Update from Foundry's three-way read-in;
- the unchanged short circuit;
- rune-like overlays.

Two 5e facts change the design:

- **No questions asked, but nothing granted either.** A class created by
  `createEmbeddedDocuments` runs no Advancement: no prompts (unlike pf2e's
  ChoiceSets), and also no class features, no hit points and no subclass link.
  HP max then derives to 0. So the module must:
  - write the class's HitPoints advancement value, e.g. `{"1": "max", "2": "avg", …}`;
  - create the features the sheet lists, stamping `flags.dnd5e.advancementOrigin`;
  - add the subclass item.

  dnd5e's own AdvancementManager renders an application and is not headless,
  so it can't be used.

  The upside: no stalls, and a send should come in far under pf2e's times.
- **Spells changed shape in 6.x:** `system.method` and `system.prepared` (0, 1 or 2) replace `preparation.mode`, and `activities` replace `actionType`.

Play state paths for the pull:
- `attributes.hp.value` and `.temp`;
- `attributes.death.success` and `.failure`;
- `attributes.inspiration`;
- `attributes.exhaustion`;
- `spells.spellN.value`;
- items' `uses.spent` and consumable `quantity`;
- conditions as ActiveEffects with `statuses`.

Coins (`currency.*`) stay out, as in pf2e (D369 (d)).

**This slice needs a live 5e world on foundry-dev before it is built**, as
the pf2e sheets needed the iconics, and a 5e character fixture of
owner-invented content.

## 6. Slice 4 plan (after the test bed, 2026-11-28)

Measured on the "[test] 5e" world (foundry-dev, dnd5e 6.0.6) with an
invented level-3 Ranger, "[test] Wren Ashby" (Human, Soldier, Hunter), built
in code. A class created by `createEmbeddedDocuments` arrives with level 3,
**`hp.max` 0 and no features**, although it defines 32 advancements. Setting
the HitPoints advancement value (`{"1":"max","2":"avg","3":"avg"}`) gives
`hp.max` 28. Creating the ItemGrant items for levels 1–3 with
`flags.dnd5e.advancementOrigin` gives the seven features. **Nothing prompts.**

### What a send writes

- **Build values straight onto the actor, not through advancements.** That
  covers ability scores, save and skill proficiencies, armour, weapon and
  tool training, languages and size. They all come from the sheet, which
  already records every choice the advancement steps would ask for:
  - Size and Skillful (species);
  - ability improvements and tool choices (background);
  - skills, ItemChoice and Subclass (class).

  The fixed Trait grants (a class's saves, its armour and weapon training)
  are on the sheet too.
- **Items, looked up by name:** class, subclass, species, background, feats,
  weapons, armour, gear and spells. The campaign's rules edition's pack is
  tried first, then the other's (D371, section 7). The pack map is `classes24`/`classes`, `origins24`/`races`
  and `backgrounds`, `feats24`, `spells24`/`spells`, `equipment24`/`items`.
  - Fetched a pack at a time, created in one batch after the class, species
    and background, as on pf2e.
  - Armour and weapons the sheet marks as worn or held are created equipped.
- **The class's HitPoints advancement value**, from the sheet's "Hit points
  by level" (`hp_levels`: `roll` or `fixed`, with the value). Level 1 is
  `"max"`. A level with no row is `"avg"` and is noted on the sheet (D372).
- **Class and subclass features:** the module reads the ItemGrant
  advancements of the class and subclass compendium docs. For each level up
  to the class level, it creates the granted items, stamped with
  `flags.dnd5e.advancementOrigin` (`<class item id>.<advancement id>`), as
  dnd5e itself does. A feature already on the actor is updated, not created
  again.
  - dnd5e adds a spell a feature casts (Favored Enemy → Hunter's Mark) by
    itself. A spell row that already exists from that is matched, not
    duplicated.
- **Spells** with `system.method` (`"spell"`, or `"pact"` for a warlock) and
  `system.prepared` (1 prepared, 2 always), and `sourceClass` set to the
  class identifier.
- **The first send** sets current HP to the new maximum, as pf2e's
  `play_init` does. Inspiration starts at the sheet's value.
- **Coins:** none (D369 (d)).

### What is read back (the build projection, Update from Foundry)

The mirror of pf2e's `project_build`, from the same paths:
- the class items' `levels` and identifier;
- subclass, species and background names;
- ability scores, save and skill proficiencies, training and languages;
- items with their compendium source, quantity and equipped state;
- spells with method and prepared.

Play state is read separately: HP value and temp, death saves, inspiration,
exhaustion, spell slots left (`spells.spellN.value`), items' `uses.spent`,
consumable quantities, and conditions (ActiveEffects with `statuses`).
`changed_since`, the three-way read-in and the unchanged short circuit work
as on pf2e.

### Where it lives

- **Server:** `app/foundry/adapters/dnd5e_character.py`, the counterpart of
  `pf2e_character.py`: `build_request`, `project_build`, `play_state`,
  `character_payload`, `sheet_projection` and `diff_lines`.
  `foundry_sheets.py` picks the module by the campaign's system instead of
  importing pf2e's directly.
- **The sheet definition:** `app/sheets/builtin/dnd5e/character.json` gains
  an `imports.foundry` map, so `sheet_import` can read a projection into a
  5e sheet.
- **Module:** `sheets.js` dispatches on the payload's `system`: pf2e as
  today, and a `dnd5e` applier. The dnd5e applier does the lookup, the
  per-pack fetch, the batched create, the HitPoints value, the feature
  grants with origin flags, and spells. It keeps the progress frames, the
  missing list and the D370 notice. **It never runs the AdvancementManager.**
- **Fixture:** a copy of Wren with all descriptions stripped, so it carries
  only names, structure and numbers. It's built from SRD 5.2.1 content
  (CC-BY-4.0), so it's committed with an attribution note beside it.

### As built (slice 4, 2026-11-29)

Where the build differs from the plan above:

- **Grants come from four items, not two.** The module applies the ItemGrant
  advancements of the species and the background as well as the class and
  subclass. Species traits are features the sheet doesn't list, and a
  background's origin feat is matched to the sheet's feat of the same
  compendium entry, so it is never made twice. A feat is read back as the
  character's even when a background granted it. Features (type `class`,
  `race`, `background`) are not read back.
- **Not sent:**
  - speed, which comes from the species;
  - tool proficiencies, which the sheet keeps as free text and dnd5e as keys;
  - limited uses;
  - the 2024-only partial weapon trainings.
- **Multiclass:** the sheet has one class. On an actor with more than one, a
  send leaves the class levels and hit points to Foundry and says so.
- **Weapon and armor proficiencies:** only the groups are sent and read. A
  single weapon's proficiency (a longsword) stays on the actor and never
  reaches the sheet.
- **Not read back:** the class's HitPoints value. The advancement map is too
  big for the build frame, so Update from Foundry leaves "Hit points by
  level" as the sheet has it.
- **Inspiration** is sent on the first send and read in the play state, but
  not written to the sheet. The sheet keeps it as a build value, not a
  resource, so writing it would make a version.
- **Rows** in the projection are keyed by kind and name, as the sheet's
  are, so the first-link preview lines up. The compendium id travels as
  the row's `source`.
- **Gear Foundry doesn't have** is made as `loot` of that name, so it is
  carried. A feat, spell, class or species Foundry doesn't have is listed
  as not found.
- **2014 feats:** dnd5e ships no 2014 feats pack, so a 2014 game looks for
  feats in `feats24`, and the send says so.
- The module needs to be **5.1.0-rc1** or later for a 5e character
  (`DND5E_MIN_MODULE`). pf2e is unchanged at 5.0.0-rc3.

### After the rc1 live check (2026-11-30)

- **Read back in:** "Use Foundry's character" and Update from Foundry work for
  5e. `sheet_import.run` took Foundry projections for pf2e only. It now takes
  any system in `FOUNDRY_SYSTEMS`, through the definition's `imports.foundry`
  map. Pathbuilder stays pf2e-only.
- **A spell a feature casts** (Favored Enemy's Hunter's Mark, flagged
  `flags.dnd5e.cachedFor`) matches the sheet's row of that spell and is left
  to its feature: not made a second time, never rewritten.
- **Spell slots start full** on a created actor (`play_init.full_slots`). A
  later send, or an adopted actor's first, never touches them: they are play
  Foundry holds.
- **Lookups use the pack's default index** (`scripts/packs.js`). Asking
  `getIndex({fields: ["type"]})` rebuilt `equipment24`'s index from every
  document, 44–50 s on a cold send. Foundry 13+'s default index carries
  `type`, and an entry without one is checked by fetching that document.
- **Hit points pulled back** are bounded by Foundry's maximum while the
  builds are in step (D367), so a sheet whose own maximum is wrong, as in a
  campaign with no rules pack, no longer cuts them down. Out of step (a
  level-up not brought in), the sheet's maximum still bounds them (#1443).

### After the rc2 live check (2026-11-30)

- **The first send was still slow** (123 s after a world restart, 63 s in a
  fresh browser session; 4.7 s once warm). The default index of `equipment24`
  alone took about 54 s to load the first time in a session. The module now
  warms the lookup packs' indexes in the background, 5 s after `ready`, one at
  a time with a short pause between them (`packs.js`: `lookupPackIds`,
  `warmPacks`). It covers both editions for 5e (2024 first), and pf2e's packs
  and subclass pack. Each index loads once per session (`packIndex`). A send
  that comes while a pack is warming waits for the same load, and a pack that
  fails to warm is tried again by the lookup that needs it.

### After the rc3 live check (2026-11-30)

- **Warm sends are fast now** (6.1 s after 2 minutes with the world open,
  0.5 s for a second send). A send started within seconds of the world opening
  still waits for the warm-up (68 s).
- **An item picked up in Foundry made a send crawl** (334 s), and would have
  been made a second time. "[test] Rope" was picked up in Foundry and brought
  onto the sheet by Update from Foundry, so the actor held it without Wayside
  Table's flag. Each send still looked it up by name in both editions'
  packs, and with no compendium entry it would have been created again as
  loot.
  - A row the actor already has is matched before any lookup
    (`existingFor`): by the row flag, then by name and item type, never the
    ledger's item. Such a row needs no compendium at all.
  - The by-name search stays limited to the lookup packs of that kind
    (`LOOKUP_PACKS_5E`, the campaign's edition first), never every pack.
  - A name a pack doesn't have is remembered for the session, for pf2e too,
    and a search that failed is tried again.

### Checks before release

On the "[test] 5e" world, with the v5.1 rc:
- send Wren from a sheet, and check level, HP, AC, features and spells;
- level up in Foundry, then Update from Foundry;
- check play state pulls back;
- check the play record reads 5e rolls;
- check Members shows the class line.

## 7. The rules edition, per game (D371)

The owner's choice (Q281 (c), 2026-11-29): **a GM chooses, per campaign,
which D&D rules the game uses, the 2024 rules (SRD 5.2.1) or the 2014 rules
(SRD 5.1). That choice covers the content pack too.**

- **The setting.** A campaign whose system is D&D 5e gets "Rules: 2024
  (SRD 5.2.1) / 2014 (SRD 5.1)" beside the game system in its settings.
  - It's stored on the campaign as `dnd5e_rules` (`"2024"` or `"2014"`).
  - Existing and new campaigns start at 2024, which is what everything
    assumes today.
  - Only a GM changes it. A change affects the next lookup and send. Nothing
    already in Foundry or on a sheet changes, and the setting says so.
- **Content packs.** There are two 5e starters, each one edition, never
  mixed:
  - the existing "D&D 5e SRD 5.2.1 (2024)";
  - a new "D&D 5e SRD 5.1 (2014)", built from Open5e's `srd-2014` document
    and stripped as D203 strips the 2024 one. The SRD 5.1 is CC-BY-4.0, and
    its notice is already in `open5e.py`.

  Settings → Packs offers the starter that matches the campaign's rules first,
  and labels every 5e pack with its edition, read from the pack's
  `documents` (2014, 2024 or mixed). A pack of the other edition isn't
  blocked, since that's the GM's call, but it's labelled. This narrows D203's
  "dropping the 2014 document": the 2024 starter stays 2024-only, and 2014
  gets its own starter.
- **The rules library.** Where the same entry exists in both editions, the
  campaign's edition is shown first:
  - a condition's per-ruleset descriptions (`_PREFERRED_DESCRIPTIONS` follows
    the setting);
  - two enabled packs both naming a "Longbow".
- **The sheet.** One definition serves both editions. Only a few things
  depend on the edition:
  - the word "Species" or "Race";
  - the 2024-only partial weapon trainings;
  - the background's origin feat.

  The builder's lists show the campaign's edition's entries first.
- **Foundry.** A send or an NPC lookup tries the edition's packs first
  (`classes24` or `classes`, and so on), then the other edition's. A thing
  found only in the other edition is still used, and the send report lists
  it ("Found only in the 2014 rules: …").

**Order.** The setting and the Foundry lookup come with slice 4. The 2014
starter is a build-script change, published as a release step like the
other starters (D243). The library and builder ordering follow it.

## Questions for the owner

None open. Q281 → D371 (section 7), Q282 → D372 (the class's average for a
level with no row, noted on the sheet).
