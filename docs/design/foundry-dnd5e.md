# D&D 5e in Foundry: the full adapter (#1399, D357)

Status: design, 2026-11-28. Built against **dnd5e 6.0.6 on Foundry 14** (the
system installed on foundry-dev), read from its `system.json`, `dnd5e.mjs` and
its compendium packs. Nothing here comes from a real session.

D357 (owner, 2026-11-13): every game system Quest Board supports gets a full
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

| Quest Board (dnd5e schema v1) | Actor path | Notes |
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

Quest Board's own SRD 5.2.1 starter pack is not from Foundry, so its creatures
have no ref and are built from stats, which is fine: the stat block is the
same. A by-name lookup in `actors24`, then `monsters`, as characters do on
pf2e, is a later improvement and needs the module (section 5).

**Two rule sets.** dnd5e 6.x ships the 2014 SRD packs (`monsters`, `spells`,
`classes`, …) and the 2024 packs (`actors24`, `spells24`, `classes24`,
`origins24`, `feats24`, `equipment24`). SRD 5.2.1 is the 2024 rules, so
lookups try the `*24` pack first, then the 2014 one.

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

## Questions for the owner

None for slices 1–3. Slice 4 asks two, when it comes:
- which rule set a 5e campaign's Foundry world is assumed to use when a name
  exists in both, recommended 2024 first;
- whether a send should fill in hit points as the class's average or ask, recommended average, as dnd5e's own default.
