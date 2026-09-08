# Rules and bestiary lookup: investigation (2026-09-08)

For #553, requested by the owner in the v4.4.0 checkpoint A feedback. This is
the investigation the issue asked for: what exists, what the data sources are
and under which licences, how a lookup would fit the codebase, and a phased
plan with a recommendation. It reverses one earlier decision, deliberately, and
says why.

## Summary

> **Direction change, 2026-09-08 (owner's decision).** After reviewing this
> report the owner chose an **importer-first** design: Quest Board ships no
> game content; people load content they have, in formats already in use
> (Foundry VTT documents for every system they play, 5etools JSON, Dungeon
> Master's Vault `.orcbrew`, Open5e JSON, and a native Quest Board format that
> doubles as the export format), affirming at import that they may. Starter
> packs built from ORC and CC-BY sources are published as release assets and
> fetched on request, never bundled. A host can act on rightsholder notices
> (#555). Sections 3.1 and 4 below are superseded by
> **`content-packs-spec.md`**, which is the contract for phase 1; everything
> else here (what exists, the licence findings, the surfaces, the search
> design, "ask the rules") stands.


- **Bundle a licensed snapshot; search it locally; never depend on a third
  party at the table.** Pathfinder 2e's remaster line is under the ORC
  licence and D&D's SRD 5.1 and 5.2.1 are under CC-BY-4.0. Both allow
  copying game mechanics into software, commercially, with attribution. The
  2026-07 decision to ship only *schemas* and no *content* was made before
  the ORC licence and SRD 5.2 existed as usable facts; it no longer holds for
  those two sources. It still holds for anything under the Paizo Community
  Use Policy (Archives of Nethys, pf2ools), which forbids commercial use and
  is therefore unusable for a product other people pay to run.
- **The codebase is closer than it looks.** The game-system registry with
  versioned stat schemas, the stat-block renderer, the Shelf card and reveal
  pipeline, the Prep tool registry, and the LLM call surface are all reusable
  as they are. What is missing is content, a table to hold it, a real search,
  and one snapshot shape on the Shelf.
- **Three phases.** Data and search (backend only, can start now beside the
  redesign); the surfaces (Prep tool, Ctrl-K section, Shelf card, licences
  page); the table and "ask the rules" (with the v4.4.0 Table mode, and a
  structured-citation Q&A). An optional fourth phase adds operator-managed
  content packs for OGL third-party books.

## 1. What exists today

Facts from the codebase inventory taken for this investigation (paths relative
to the repo root; the full inventory with line numbers is in the issue thread).

| piece | where | what it gives a lookup |
|---|---|---|
| Game-system registry | `app/models/game_system.py`, `app/services/game_system_service.py` | three builtin systems (`dnd5e`, `pf2e`, `generic`) with stable keys, a `Campaign.game_system_id` link, aliases for fuzzy matching (unused), `prompt_hint`, `foundry_system_id` |
| Versioned stat schemas | `app/game_systems/{dnd5e,pf2e}/schema_v1.json`, `GameSystemSchema.definition` | per `entry_type` (`npc`, `creature`) groups of typed fields; `validate_stats_values` is the one choke point; pf2e v1 has `armor_class, hit_points, creature_level, perception, speed`, six ability modifiers, `size`; dnd5e v1 has `armor_class, hit_points, speed, challenge_rating`, six scores, `size`, `creature_type` |
| Stat-block renderer | `webapp/frontend/src/components/StatBlockEditor.jsx` | schema-driven, entry-type-agnostic field rendering with version- and system-mismatch states |
| Stat envelope on wiki entries | `LoreEntry.stats` `{system, schema_version, values, visibility}` | the shape a reference creature's numbers should take, so a creature can become an NPC entry without a second format |
| Draft review rail | `draft_service`, `WikiDraftReview.jsx` (`convert_stats`, `generate_statblock`) | the path by which a reference hit can become a reviewed wiki entry |
| Shelf | `ShelfCard` (`card_kind` generation/lore/note, `snapshot`, `player_text`), `add_card`, `AddToShelf.jsx`, `ShelfPalette.jsx` (Ctrl-K: tonight's cards plus a wiki search), `reveal_card` (freezes title and player text, dispatches to players and Discord) | a card kind and a reveal path that a creature or a condition can use unchanged |
| Prep tools | `GENERATOR_TOOLS` (`ToolDef` with a custom `runner`), `WORKBENCH_TOOL_CONFIGS`, one generic `/workbench/{tool_id}/generate` route | a "Look up" tool is one registry entry each side, no new route |
| Search | wiki: Python substring over title, body, visible sidebar rows, aliases (not `stats`); sessions: Postgres `tsvector` generated columns with `websearch_to_tsquery` and `ts_headline` on `Session.summary` and `transcript` (the only real full-text search) | the session search is the pattern to copy for a reference table |
| `/ask` | `answer_question`: summaries plus lore ranked by word overlap, prose-only citations, aggregate counts in the response | the shape of a rules Q&A, minus retrieval and structured citations |
| LLM | `generate_structured_text(json_schema=…)` honoured on every provider (grammar-constrained on Ollama and llama.cpp), `preflight_prompt` against `context_tokens` | constrained output for an answer-with-citations schema |
| Packaging | schemas are the only bundled game knowledge; no seed data directories; no admin-triggered download into a volume | a bundled pack is new but small; an admin download is new architecture |

What is absent: any game content; any index over lore beyond substring
matching; any embedding or vector infrastructure; structured citations.

## 2. Data sources and licences

### Pathfinder Second Edition

The remaster line (Player Core, GM Core, Player Core 2, Monster Core, Monster
Core 2, Howl of the Wild, War of Immortals, and the Adventure Paths from #201)
is published under the **ORC License** (Library of Congress TX 9-307-067). A
downstream tool may copy, redistribute, adapt and integrate the *Licensed
Material* (game mechanics, rules, statistics) into software, commercially or
not, with two obligations: the ORC Notice, and an attribution naming each
upstream licensor and the products used; adaptations of licensed material are
themselves ORC-licensed. *Reserved Material* is excluded: trademarks, proper
nouns (characters, deities, locations, organisations), plots, art, dialogue,
trade dress. Pre-remaster books are under OGL 1.0a.

**Not usable for a hosted product:** the Paizo Community Use Policy, under
which Archives of Nethys and pf2ools reproduce Paizo material, forbids
commercial use beyond donations, ad revenue and sponsorships. Fine for a
personal self-host; the wrong basis for a product.

| source | shape | licence of the data | coverage | verdict |
|---|---|---|---|---|
| Foundry VTT `foundryvtt/pf2e` packs (GitHub) | one JSON per record, `packs/<pack>/<slug>.json`; creatures carry `system.details.level.value`, `system.traits.{value,rarity,size}`, `system.attributes.{ac,hp,speed}`, `system.abilities.<str..cha>.mod`, `system.saves.*`, `system.perception`, `system.skills.*`, strikes and abilities as `items[]`; conditions and actions carry `system.description.value` (HTML); every record carries `system.publication.{title,license,remaster}` | per record: `"license": "ORC"` for remaster, `"OGL"` for older; the repo ships Paizo's full ORC attribution block (`static/licenses/ORCLicense.md`) | remaster: `pathfinder-monster-core`, `howl-of-the-wild-bestiary`; rules: `conditions`, `actions`, `spells`, `equipment`, `feats`, `journals`, `bestiary-ability-glossary-srd`; plus every older bestiary | **the source.** Per-record licence flags make an ORC-only filter trivial. We take records under their stated licence and reproduce the ORC notice ourselves; we do not redistribute the Foundry system |
| `Pf2ools/pf2ools-data` | `{type, name, data, tags}` JSON, bundles and indexes | scripts MIT; Paizo content under the Community Use Policy | everything | cross-check only |
| Archives of Nethys Elasticsearch | unofficial endpoint, no terms | OGL and Community Use Policy | everything | not a foundation |

### Dungeons & Dragons 5th edition

SRD 5.1 (2014 rules) and SRD 5.2 / 5.2.1 (2024 rules) are under
**CC-BY-4.0**, irrevocably; attribution to Wizards of the Coast is required;
named characters, settings and some classes, species and monsters are
excluded. Wizards publishes PDFs; the machine-readable forms are community
projects.

| source | shape | licence of the data | coverage | verdict |
|---|---|---|---|---|
| Open5e (`api.open5e.com/v2/`, code `open5e/open5e-api`) | 35 resources: `creatures`, `spells`, `conditions`, `rules` (markdown `desc`, grouped by `ruleset`), `items`, `feats`, `species`, `classes`, `documents`, `licenses`, …; a creature carries `ability_scores`, `armor_class`, `hit_points`, `hit_dice`, `speed_all`, `saving_throws_all`, `skill_bonuses_all`, `challenge_rating`, sense ranges, `actions[]`, `traits[]`, `document` | per document: `srd-2014` and `srd-2024` CC-BY-4.0; Kobold Press books OGL 1.0a; Black Flag SRD CC-BY-4.0; the repo's own images CC-BY-NC (not used) | both SRDs and 22 third-party documents | **the source**, imported from the project's `/data` at build time, CC-BY documents by default |
| `5e-bits/5e-database` | JSON per resource | SRD 5.1 CC-BY | 2014 only | superseded |

### What both give us

A per-record licence; creatures as structured numbers plus prose for
abilities; rules as prose sections; and no search API worth depending on live
from a table (Archives of Nethys is unterms'd, Open5e v2 has no search
endpoint). Search must be local.

### Obligations

- The **ORC Notice** and Paizo's attribution block, on a licences page in the
  app, and a source line on every rendered PF2e hit ("Pathfinder Monster Core,
  Paizo Inc., ORC").
- The **CC-BY-4.0 attribution** for the SRD, in the substance of the wording
  the SRD itself prescribes (verify the exact sentence against the SRD when
  implementing): "This work includes material taken from the System Reference
  Document 5.2.1 by Wizards of the Coast LLC, available at
  https://www.dndbeyond.com/srd, licensed under the Creative Commons
  Attribution 4.0 International License."
- **Reserved material is a content rule, not a footnote.** Mechanics stay;
  Golarion proper nouns as content do not. Practically: import a creature's
  mechanical fields and ability text; import rules, conditions and actions
  text; leave out creature flavour paragraphs, which is where deities,
  nations and named NPCs live; keep an allowlist of what was taken and a
  manifest saying so, in the same spirit as the fixtures policy in CLAUDE.md
  (what is in the repo is deliberately authored, and its provenance is
  written down).

## 3. Design

### 3.1 Content packs, built from sources, committed as data

A repo script per source (`scripts/reference/import_pf2e.py`,
`scripts/reference/import_open5e.py`) pulls a pinned upstream commit, filters
by licence (ORC only; CC-BY documents only), normalises records, drops
reserved material by the rule above, and writes one gzipped JSON pack per
system under `webapp/backend/app/game_systems/<key>/content/` with a
manifest: upstream, commit, date, licence, notice text, counts. The packs are
committed, like the schemas beside them; a few megabytes. Re-importing is a
reviewable diff.

Normalised record:

```
kind         creature | spell | condition | action | rule | item | feat
slug         stable, per system and kind
name
level        integer (PF2e level, or 5e CR as a number) for filtering and sort
traits       list of strings (PF2e traits; 5e type, size, alignment)
summary      one line (creature: "Level 3 humanoid goblin"; rule: first sentence)
body         markdown (abilities, strikes, spell text, rule text)
stats        the Quest Board stat envelope for creatures, in the system's schema
source       {title, publisher, license, notice}
```

### 3.2 Table and search

`reference_entries`: the fields above plus `system_id` (FK), a `search_vector`
generated `tsvector` over `name`, `traits`, `summary`, `body` (the pattern the
session search already uses), a unique `(system_id, kind, slug)`, and a
`pack_version`. Seeded on startup the way `ensure_builtin_schemas` seeds
schemas: idempotent, from the committed packs, with the manifest version as
the change detector. No migration per content update; one migration for the
table.

Search: `websearch_to_tsquery` on the vector for body matches, plus a name
prefix match ranked first (a GM typing "gob" wants Goblin Warrior before a
rule that mentions goblins), filtered by `kind` and `level`. One endpoint:
`GET /api/game-systems/{system_key}/reference?q=&kind=&level_min=&level_max=`,
and `GET /api/game-systems/{system_key}/reference/{kind}/{slug}` for a full
record. Readable by any authenticated user: this is public rules text, not
campaign content.

### 3.3 Mapping onto the stat schema

The pf2e v1 schema already holds exactly a Monster Core creature's headline
numbers (AC, HP, level, perception, speed, six modifiers, size); the dnd5e v1
schema holds an SRD creature's (AC, HP, speed, CR, six scores, size, type).
A creature's `stats` field is filled at import time, validated by
`validate_stats_values`, so "Create an NPC from this creature" is a stat
envelope copy plus a body paste, through the existing draft rail. Saves,
skills, senses, strikes and spells stay in `body` as markdown; a schema v2
that promotes some of them is a later, separate change and the versioning
already exists for it.

### 3.4 Surfaces

1. **Prep: a "Look up" tool.** One `ToolDef` with a custom `runner` that
   queries the table (no LLM), one `WORKBENCH_TOOL_CONFIGS` entry with a
   search box, kind and level filters, results, and a detail view that renders
   a creature with the stat-block renderer (read-only) and the body as
   markdown, with the source line. Actions: **Add to shelf**, **Save as NPC**
   (draft rail), copy.
2. **Ctrl-K on the Shelf:** a third section, "Rules and creatures", beside
   tonight's cards and the wiki, hitting the same endpoint.
3. **The Shelf card:** a new `card_kind` `reference` whose snapshot carries
   the normalised record including `stats`, so it renders as a stat block on
   the board. Default `player_text`: for a condition, action or rule, the
   text itself (it is the players' rules too, and revealing "Frightened" to
   the table is exactly the point); for a creature, the name and summary
   only, never the stat block.
4. **The redesign's Table mode** (v4.4.0, C6 is the owner's favourite): the
   same search component in the mode's search, with the "wiki search from
   inside Table mode" the owner asked for on the players' page. This is why
   the search component is built once and mounted three times.
5. **A licences page** (Help → Licences): the ORC Notice and attribution
   block, the CC-BY statement, and the pack manifests.
6. **Wiki provenance:** an NPC created from a reference creature keeps a
   `source` on its stats envelope, shown as "From Pathfinder Monster Core" on
   the article.

### 3.5 Ask the rules

A second tool, `ask_rules`: top-k reference entries by the same search,
budgeted with `preflight_prompt`, sent with `json_schema` for
`{answer, citations: [{kind, slug, name, source}]}`. Structured citations are
new and worth adding to `/ask` too, later. Not in phase 1: the lookup must be
good without a model, and most table questions are "what does Frightened do",
which is a search, not a conversation.

## 4. Phases

| phase | scope | depends on | size |
|---|---|---|---|
| **1. Data and search** | importers, packs, manifest, `reference_entries` + migration + seeding, the two endpoints, tests (licence filter drops non-ORC and non-CC-BY records; reserved-material rule applied; name-prefix ranking; seeding idempotent; the pf2e and dnd5e creatures validate against their schemas) | nothing; backend only, can run beside the redesign | M |
| **2. Surfaces** | the Look up tool, the Ctrl-K section, the `reference` card kind and reveal defaults, Save as NPC, the licences page, the source line | phase 1; the v4.4.0 design system for the components' look | M |
| **3. Table and ask** | the search in Table mode; `ask_rules` with structured citations; provenance on wiki articles | phase 2; the v4.4.0 Table mode | M |
| **4. Operator packs** (optional) | an admin page listing installed packs and licences; opt-in download of OGL third-party documents (Open5e's Kobold Press books) into a volume; the first admin-triggered download in the codebase | phase 1 | M, new architecture |

Milestone: v4.5.0 Table & Safety Tools for phases 2 and 3; phase 1 can be
built now without touching any surface the redesign will change.

## 5. Risks and the calls made here

- **Licence compliance is the whole risk.** Mitigated by per-record licence
  filtering at import, a committed manifest, the reserved-material rule, and
  attribution on every hit. The decision to bundle ORC and CC-BY content
  reverses the 2026-07 exclusion; the exclusion was right about the
  Community Use Policy and remains in force for it.
- **Upstream drift.** Foundry's packs change weekly. The importer pins a
  commit and the manifest records it; updates are deliberate re-imports.
- **Search quality.** `tsvector` with the English configuration stems oddly
  on invented names; the name-prefix match covers the common case. No
  embeddings: nothing in the codebase needs them and a few thousand records
  do not justify the dependency.
- **Image size.** A few megabytes of gzipped JSON; acceptable. If it grows,
  phase 4's download path exists.
- **Players seeing reference content.** It is public rules text; the
  campaign's own content stays gated as before. Creature stat blocks are
  never the default reveal.

## 6. Decisions to confirm

1. Bundle ORC and CC-BY content in the image (this report), rather than
   download-on-demand only.
2. Start phase 1 now, in parallel with the redesign, as backend-only work.
3. The reserved-material rule: mechanics and rules text in, creature flavour
   text out, until a curated pass says otherwise.
