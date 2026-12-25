# Mini character packs (lane 11, #737)

One small, **mechanics-only** character pack per system, in the native pack
format unzipped (`manifest.json` + `records.jsonl`, one record per line):

| directory | system | licence | entries |
|---|---|---|---|
| `pf2e-characters/` | Pathfinder 2e | ORC (Player Core mechanics; ORC Notice + attribution in the manifest) | 68: 3 classes, 3 ancestries, 3 heritages, 3 backgrounds, 17 feats, 21 items, 10 spells, 8 conditions |
| `dnd5e-characters/` | D&D 5e, SRD 5.2.1 | CC-BY-4.0 (the SRD attribution sentence in the manifest) | 63: 3 classes, 3 species (`ancestry`), 3 backgrounds, 15 feats, 20 items, 10 spells, 9 conditions |

Every record carries the structured `fields` the built-in sheet definitions
read (contract §3.3; `app/sheets/builtin/dnd5e/README.md` and the PF2e
fixtures are the shapes), and the items include every weapon and armour the
definitions' fixtures name — rapier, shortbow, dagger, leather armour, chain
mail, longsword, shield… — with the same numbers, which
`tests/test_reference_fields.py` checks by evaluating the fixtures against the
imported pack.

**One source.** The tests zip these in memory
(`tests/content_pack_support.mini_pack_bytes`); the demo seed and the journeys'
seed read the same files rather than keeping copies. The backend image carries
`tests/`, so the journeys' seed (which runs in an image built from it) can too.

**What may go in.** Rules mechanics under their open licence, with names from
the rules and short descriptions written for Wayside Table — never a book's
prose, and **no setting proper nouns** (no deities, places or organisations;
`test_a_mini_pack_names_no_setting` keeps a list of the likely ones). A diff to
`records.jsonl` is reviewed as code.
