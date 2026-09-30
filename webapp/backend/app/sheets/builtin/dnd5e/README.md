# D&D 5e (SRD 5.2.1) — built-in definitions

`character.json` and `creature.json` are data (D220), validated by
`app/sheets/validator.py` and pinned by `fixtures/*.json` and
`tests/sheets/test_dnd5e_definitions.py`. Rules text is from the SRD 5.2.1
under CC BY 4.0; the attribution sentence is `sheet.licence.notice`. Never
5etools; no setting proper nouns.

## What the definitions read from a pack entry's `fields`

The adapters (`open5e.py`, the mini pack, hand-typed rows' `overrides`) must
write these shapes, lower-case where a value is matched:

| kind | fields read |
|---|---|
| `class` | `hit_die` — the die's sides as a number (`10`, not `"d10"`); `skill_choices {choose, from}` |
| `item`, armor | `category: "armor"`; `armor {category: "light" \| "medium" \| "heavy" \| "shield", base_ac, dex_cap?, str_min?}` — medium caps Dex at 2 and heavy at 0 whatever `dex_cap` says; a shield adds `base_ac` (2 when missing) |
| `item`, weapon | `category: "weapon"`; `weapon {category: "simple_melee" \| "simple_ranged" \| "martial_melee" \| "martial_ranged", damage {dice: "1d8", type}, properties: ["finesse", "light", …], bonus?}` |
| `item` | `weight_lb` (carried weight) |

A character's `weapon_training` tags are `simple`, `martial`, and the partial
trainings `martial_light` and `martial_finesse` (SRD 5.2.1 Monk and Rogue).
Species rows use the `ancestry` kind.
