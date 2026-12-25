# Content packs

Wayside Table ships no monsters, no spells and no rulebook. The one exception is
its built-in character sheets: their fields, sums and short rule texts come
from open material (for D&D 5e, the SRD 5.2.1 under CC-BY-4.0), and each
sheet carries its own license notice. For everything else it has an importer. You load content **you** hold, in a format
you already have it in. Wayside Table records where it came from, shows the
license notice it carries, searches it locally, and exports only what may be
exported.

This is a deliberate choice about liability, not a limitation waiting to be
lifted. Bundling a bestiary would make the operator of every Wayside Table
instance a distributor of it. Importing one makes the operator a host of
something that somebody else affirmed they were entitled to load. An operator
can act from that position when a rightsholder writes in.

---

## Contents

- [What a pack is](#what-a-pack-is)
- [Scope: instance and campaign](#scope-instance-and-campaign)
- [The affirmation](#the-affirmation)
- [The native format (`questboard`)](#the-native-format-questboard)
  - [Shape 1: a `.qbpack` zip](#shape-1-a-qbpack-zip)
  - [Shape 2: a bare JSON array](#shape-2-a-bare-json-array)
  - [Shape 3: a CSV](#shape-3-a-csv)
- [Other formats it reads](#other-formats-it-reads)
  - [Foundry VTT (`foundry`)](#foundry-vtt-foundry)
  - [5etools homebrew (`fivetools`)](#5etools-homebrew-fivetools)
  - [Dungeon Master's Vault and OrcPub2 (`orcbrew`)](#dungeon-masters-vault-and-orcpub2-orcbrew)
  - [Open5e (`open5e`)](#open5e-open5e)
- [Starter packs](#starter-packs)
- [The record fields](#the-record-fields)
- [What happens on import](#what-happens-on-import)
- [Searching](#searching)
- [Browse definitions](#browse-definitions)
- [Export, and what it withholds](#export-and-what-it-withholds)
- [Disabling and removing](#disabling-and-removing)
- [Limits](#limits)

---

## What a pack is

A **content pack** is a unit of provenance: one source (a file or a URL), one
license declaration, one affirmation by one person, one scope. It holds
**reference entries** (a creature, spell, item, condition, action, rule, feat,
hazard, class, background, or *other*), all normalized to a single shape
whatever they arrived as.

A pack is the unit you act on. Disabling a pack takes every record in it out of
search at once, and removing a pack takes its records with it. That granularity
makes "taking it down" one action, and you can say exactly what it affects.

## Scope: instance and campaign

| Scope | Loaded by | Visible to | Key is unique across |
|---|---|---|---|
| `instance` | an administrator | every campaign using that game system | the whole instance |
| `campaign` | a campaign's GM | that campaign only | that campaign |

Two campaigns can each load a pack keyed `bestiary` without a clash. An instance pack and a campaign pack can both define `creature/gloomfen-warden`. Search returns both, with the campaign's first, and each row says which pack it came from. Nothing is silently replaced.

Records default to `members` visibility in an instance pack and `gm` in a campaign pack. An administrator who loads a monster manual wants everyone to have it, and a GM who loads their own notes usually doesn't. A record that explicitly
says `"visibility": "gm"` is GM-only regardless of the pack default.

**Administrators can disable, enable and remove campaign packs as well as instance packs.** A host has to be able to act on any content on their server. When an administrator has disabled a campaign's pack, the campaign's GM can't replace, export or remove it until an administrator enables it again.

## The affirmation

Every import, including a starter pack fetched from a Wayside Table release, must carry the current affirmation. `GET /api/content-packs/affirmation` serves the exact text, so what you read is provably what the server records the hash of. Version `2026-12` reads:

> I confirm that I am allowed to load this content into Wayside Table, because I
> made it, because its license permits it, or because I am otherwise entitled
> to use it here, and that I am responsible for it. I understand that the
> operator of this Wayside Table may remove content in response to a
> rightsholder's request.

Wayside Table refuses an import without it, with a `422`. The message is in `detail`, as in every other error Wayside Table returns. The wording to agree to comes back beside it under `affirmation` (`{version, text}`), so a client can show exactly what needs agreeing to without hard-coding the text. The pack stores the version, the time, the user id and the SHA-256 of the text:

```json
{
  "version": "2026-12",
  "accepted_at": "2026-12-28T19:04:11.481293+00:00",
  "user_id": "…",
  "text_sha256": "…"
}
```

Revising the wording bumps the version. It invalidates nothing already imported. Each pack's record says which wording *its* importer agreed to, which is the reason for storing the hash.

Wayside Table parses, fetches and writes nothing before it checks the affirmation. A URL import with no affirmation never makes the request, so the endpoint can't be used as a blind fetcher.

## The native format (`questboard`)

Wayside Table reads three shapes as format `questboard`. Use whichever suits what you have. They carry the same records and differ only in how much metadata they can express.

### Shape 1: a `.qbpack` zip

The full format, and what Wayside Table writes on export.

```
emberhollow-bestiary.qbpack
├── manifest.json      required
├── records.jsonl      required, one record per line
├── system.json        optional, a game system to add (admin imports only)
└── assets/            optional, images referenced from body_md
```

**`manifest.json`**

```json
{
  "format": "questboard-pack",
  "format_version": 1,
  "key": "emberhollow-bestiary",
  "name": "Emberhollow Bestiary",
  "version": "1.0",
  "system_key": "dnd5e",
  "publisher": "The Emberhollow Table",
  "description": "Creatures and customs of the Emberhollow marshes.",
  "language": "en",
  "licence": {
    "id": "cc-by-4.0",
    "name": "Creative Commons Attribution 4.0",
    "url": "https://creativecommons.org/licenses/by/4.0/",
    "notice": "Emberhollow Bestiary by The Emberhollow Table, CC BY 4.0.",
    "redistributable": true
  },
  "created_at": "2026-09-08T00:00:00+00:00",
  "generator": "hand-written",
  "counts": {},
  "withheld": []
}
```

`key` is the pack's stable identity. **Re-importing the same key replaces the pack's records and keeps the pack id.** A record with the same `kind` and `slug` as before keeps its id too, so wiki pages, prep and pinned cards linked to it stay linked. That's how you ship version 1.1 of your own pack without breaking anything that references it. A record that's no longer in the file is deleted. A disabled pack stays disabled when it's imported again. If the new file is for another game system, the pack moves to that system and the import warns. `system_key` is a game system key (`dnd5e`, `pf2e`, `generic`, or one you've added). If the importer also chooses a system, the choice wins.

`licence.redistributable` is the field that decides export. Set it to `true` only when the license genuinely permits onward sharing. If you leave it out, it means "unknown", and nothing exports.

**`records.jsonl`** has one JSON object per line, with no commas and no wrapping array:

```jsonl
{"kind":"creature","slug":"gloomfen-warden","name":"Gloomfen Warden","level":4,"traits":["aberration","bog"],"summary":"A patient fen-dweller that drowns what it catches.","body_md":"The warden waits under the reeds until the water goes still.\n\n**Drag Under.** On a hit, the target is pulled prone into the water.","stats":{"values":{"armor_class":15,"hit_points":84}},"visibility":"members"}
{"kind":"spell","slug":"lantern-of-quiet-hours","name":"Lantern of Quiet Hours","level":2,"traits":["light","ritual"],"summary":"A lamp that shines only for the one who lit it.","body_md":"The light cannot be seen by anyone else, and casts no shadow."}
```

It uses JSON Lines instead of one big array, so each record stands alone and a bad one is reported by its line number.

**`system.json`** (optional, **administrator imports only**) describes a game system the pack needs:

```json
{
  "key": "emberhollow-rules",
  "name": "Emberhollow Rules",
  "short_name": "Emberhollow",
  "aliases": ["emberhollow"],
  "schema": { "creature": { "groups": [ … ] } }
}
```

It **creates** a system that doesn't exist yet, with its v1 stat schema if one is given. The pack that brought a system can update it by being imported again: its names, publisher and aliases follow the file, and a changed schema is added as a new version. Any other existing system is left alone and the import warns. Every campaign on the instance shares a game system's stat schema, and so does every wiki stat block already validated against it, so an uploaded file doesn't get to redefine one. A GM's campaign-scope import ignores `system.json` and warns.

Wayside Table reads **`assets/`** and notes its filenames on the pack, but it **doesn't store the image data yet**. Reference an image from `body_md` only if you also host it somewhere the browser can reach.

### Shape 2: a bare JSON array

No manifest and no zip, only the records. The pack key and name come from the filename, so `Marsh Notes.json` becomes the pack `marsh-notes`.

```json
[
  {
    "kind": "creature",
    "name": "Cinder Moth",
    "level": 0.25,
    "traits": ["beast", "ember"],
    "summary": "A palm-sized moth whose wings glow when it is frightened.",
    "body_md": "Swarms mark where the peat is still burning."
  },
  {
    "kind": "rule",
    "name": "Bog Travel",
    "summary": "Crossing the marsh costs an extra hour per mile.",
    "body_md": "A group that hurries rolls for exhaustion at nightfall."
  }
]
```

**Put `kind` first, as the example does.** Format detection reads the first 512 bytes. It recognizes a bare array as Wayside Table's own by finding `kind` in the first record. That stops a Foundry or Open5e export, which also starts with `[`, from being read as native records and imported empty. If a hand-written array has `kind` after a long `body_md` in its first record, Wayside Table refuses it with "could not tell what format". Add `format` (`questboard`) to the upload to import it anyway. Everything Wayside Table exports already leads with `kind`.

Wayside Table also accepts an object with a `records` array and manifest fields beside it, which is the obvious thing to write by hand:

```json
{ "key": "marsh-notes", "name": "Marsh Notes", "system_key": "dnd5e", "records": [ … ] }
```

A pack imported this way declares no license, so it exports nothing. That's correct, because nobody told Wayside Table it may be shared.

### Shape 3: a CSV

For homebrew written in a spreadsheet. It has six columns, `name` is required, and traits are separated by `;`:

```csv
kind,name,level,traits,summary,body
creature,Cinder Moth,1/4,beast;ember,A palm-sized moth whose wings glow when it is frightened.,Swarms mark where the peat is still burning.
spell,Lantern of Quiet Hours,2,light;ritual,A lamp that shines only for the one who lit it.,The light cannot be seen by anyone else.
rule,Bog Travel,,travel,Crossing the marsh costs an extra hour per mile.,A group that hurries rolls for exhaustion at nightfall.
```

| Column | Required | Notes |
|---|---|---|
| `kind` | no | One of the kinds below. Blank or unrecognised imports as `other`, with a warning |
| `name` | **yes** | A row without one stops the import and says which row |
| `level` | no | A number, or a fraction such as `1/4` for a low 5e challenge rating |
| `traits` | no | Semicolon-separated. `beast;ember` becomes `["beast", "ember"]` |
| `summary` | no | One line, plain text, capped at 200 characters |
| `body` | no | Markdown, or HTML (Wayside Table converts it). Capped at 64 KiB |

Wayside Table keeps any **extra columns** you add in the record's `extra`, and they travel with the record through export. Slugs come from the name, and a repeated name gets the suffix `-2`, `-3` instead of overwriting.

## Other formats it reads

Besides its own, Wayside Table reads content in the formats people already keep it in. They all follow one rule: a field that can't be read costs that field and a warning, never the record. `GET /api/content-packs/formats` is the authoritative list for your instance.

### Foundry VTT (`foundry`)

A compendium export: the folder of document JSON, a zip of it, or the single
JSON array people share.

- **Pathfinder 2e** and **D&D 5e** are mapped in full, so creatures arrive as stat blocks instead of prose. A system with no map still imports, as text records with the document's `system` block kept whole in `extra`.
- HTML descriptions become Markdown. The rest of the stat block follows them under these headings. **Statistics** holds perception and senses, languages and skills (for 5e, the save and skill *proficiencies*, because that's what the file stores, not a computed bonus). **Defenses** holds armor class with the saves, and hit points with immunities, weaknesses and resistances (for 5e, the damage and condition immunities). The actor's own `items[]` follow as its **Strikes** or **Attacks**, **Abilities** or **Features**, and **Spells**.
- Wayside Table renders Foundry's own markup into prose instead of leaving it as arguments. `@Check[fortitude|dc:26|basic:true]` reads "DC 26 basic Fortitude", `@Template[emanation|distance:30]` reads "30-foot emanation", and `@Damage[(4d6)[fire]]` reads "4d6 fire". A link with a label (`@UUID[…]{Dazzled}`) keeps the label its author chose.
- **Text that Foundry shows only to the GM is left out**, because everyone who can read an entry sees all of it. That means secret blocks that haven't been revealed, and text marked as visible to the GM only. The import warns with how many were left out. A secret that has been revealed is kept.
- **Licenses are per record.** Wayside Table reads them from the four places Foundry keeps them: `system.publication` and `system.source` for items, and `system.details.publication` and `system.details.source` for actors. The `source` spellings are what exports made before the Pathfinder remaster use.

### 5etools homebrew (`fivetools`)

A `.json` file with a `_meta` block and one array per content type, the shape the 5etools homebrew repository uses.

- `monster` becomes creatures, with armor class, hit points, speed, challenge rating, the six ability scores, size and creature type filled in. `spell` becomes spells, `item` and `baseitem` become items, `condition` becomes conditions, `action` becomes actions, `feat` becomes feats, `trap` and `hazard` become hazards, `variantrule` becomes rules, `class` and `subclass` become classes, and `background` becomes backgrounds. **An array that Wayside Table doesn't recognize still imports**, as `other` records with the original objects kept in `extra`, and the import warns.
- Wayside Table renders 5etools' inline markup to plain text, because the number inside a tag is usually the only place it appears. `{@hit 7}` becomes "+7 to hit", `{@damage 2d8+4}` becomes "2d8+4", and `{@dc 14}` becomes "DC 14". A tag Wayside Table has never seen keeps its text and loses only the markup.
- The pack's name, key, publisher and URL come from `_meta.sources[0]`. **Wayside Table records a license only if `_meta` states one.** It assumes nothing. The license notice is kept complete, as written.
- Detection reads the first 512 bytes, so `_meta` needs to be near the top of the file, where 5etools itself writes it. Otherwise name the format on upload.

### Dungeon Master's Vault and OrcPub2 (`orcbrew`)

A `.orcbrew` file, which is EDN. It's the export Dungeon Master's Vault produces.

- `:orcpub.dnd.e5/monsters` becomes creatures, `…/spells` becomes spells, `…/magic-items`, `…/weapons` and `…/armor` become items, `…/feats` becomes feats, `…/classes` and `…/subclasses` become classes, and `…/backgrounds` becomes backgrounds. Races, subraces, selections, languages and invocations import as `other` text records, and so does **any content type Wayside Table doesn't recognize**.
- Hit points come from `:mean` where the export has it. Otherwise Wayside Table computes them from `:die-count`, `:die` and `:modifier`, which is the figure the site itself displays. A fractional `:challenge` such as `1/4` is kept as the text "1/4" and as the number 0.25, so it reads right and sorts right.
- The format has no header block, so **Wayside Table names the pack after the most common `:option-pack` value** across its entities, and falls back to the filename. A file with more than one homebrew pack imports as one pack and warns.
- Wayside Table records no license, because the format carries none and guessing one would defeat the point of the affirmation.

### Open5e (`open5e`)

Open5e's v2 data, in any of the forms people keep it in: a saved API page (`{"count", "next", "previous", "results": [...]}`), a bare JSON array, a single record, the project's data-export layout (`{"creatures": [...], "spells": [...]}`), or a zip or folder of any of those.

- Everything Open5e publishes is D&D 5e, so the pack's system is always `dnd5e`, and Wayside Table ignores any system you choose.
- A creature's bonus actions, reactions, legendary, mythic and lair actions each go under their own heading, with their recharge, uses per day or cost. A spell's text includes what it does at a higher level.
- Open5e has no license field on a record. A record's license is its document's license, and Wayside Table knows only the documents it lists (the SRD 5.1 and 5.2.1, and others). A document it doesn't recognize imports as unlicensed, and export withholds it.

## Starter packs

Wayside Table can fetch starter packs that are published with its releases. Each needs the affirmation like any other import. The version of Wayside Table you run decides which ones it offers. In 5.4.0 they are:

- **Pathfinder 2e core reference (ORC):** the Player Core's classes, ancestries, heritages, backgrounds, feats and equipment, with the remaster's creatures, spells, actions and conditions. Setting text is left out.
- **D&D 5e SRD 5.2.1 (2024):** the 2024 rules' classes, species, backgrounds, feats and equipment, with their creatures, spells, conditions and rules.
- **D&D 5e SRD 5.1 (2014):** the same for the 2014 rules. A D&D 5e campaign chooses its edition in Settings → General, and its rules library puts that edition first (D371).

An administrator lists and loads them from `GET /api/admin/content-packs/starters`. A release that has none answers the fetch with a 404.

## The record fields

| Field | Type | Notes |
|---|---|---|
| `kind` | string | `creature`, `spell`, `item`, `condition`, `action`, `rule`, `feat`, `hazard`, `class`, `background`, `ancestry`, `heritage`, `other` |
| `slug` | string | Stable within the pack and kind. Derived from `name` if absent |
| `name` | string | Required |
| `level` | number \| null | PF2e level, 5e challenge rating as a number, or null |
| `traits` | string[] | Short facet labels |
| `summary` | string | One line, ≤ 200 characters |
| `body_md` | string | Markdown, ≤ 64 KiB. HTML is converted; see below |
| `stats` | object \| null | A Wayside Table stat envelope, `{"values": {…}}` |
| `fields` | object | The kind's structured properties, such as a spell's traditions. One of the wrong shape moves to `extra` with a warning |
| `extra` | object | Anything the source carried that does not map. Kept for export |
| `visibility` | string | `members` or `gm` |
| `source_ref` | object | `{"format", "id", "path"}` back into the source file |
| `licence` | object \| null | A per-record license, when the source carries one |

Wayside Table validates **stats** against the game system's stat schema for that kind (`creature` for `dnd5e` and `pf2e`). A record whose numbers fail validation still imports. The numbers are kept as they were under `extra.unvalidated_stats`, `stats` is null, and the import warns. Wayside Table never drops a record for being odd.

## What happens on import

1. **Receive:** an upload, or a URL Wayside Table fetches. Wayside Table stores only the filename or URL, the SHA-256 and the byte count. It doesn't keep the file.
2. **Affirm:** see above. Nothing else happens until this passes.
3. **Detect:** by extension and by the first bytes, unless you name the format.
4. **Read:** through the format's adapter.
5. **Normalize:** HTML is sanitized to Markdown, summaries and bodies are capped, kinds are checked, stats are validated, duplicate slugs get a suffix, and warnings are collected.
6. **Write:** the pack, its records and one audit entry, in a single transaction. Nothing is ever half-imported.

**Sanitization.** Descriptions arrive as arbitrary third-party HTML, and Wayside Table renders `body_md` as Markdown, which passes raw HTML through. So Wayside Table cleans text that contains tags against a small allowlist, then converts it to Markdown. It removes `<script>`, `<style>` and `<iframe>` with their *contents*, and removes event handlers and `javascript:` URLs. Text with no tags is left exactly as written, because a converter would escape your `**bold**` and eat the blank lines between your paragraphs. On both paths, Wayside Table strips `javascript:` and `data:` targets from Markdown links. A picture stored somewhere else becomes a link, so reading an entry never contacts another site. Very long text is cut before it's cleaned, and text with more than 100 tags inside each other keeps its words and loses its tags.

**Size.** A pack of 2 MiB or less imports inside the request, and the response carries the warnings. For a larger pack, Wayside Table reads its metadata, gives it a pack row with `status: "importing"`, and hands it to a background worker. Poll `GET /api/admin/content-packs/{id}` (or the campaign equivalent) until `status` becomes `active` or `failed`. A new pack that fails is left with `status: "failed"`, the reason in `status_detail` and no records. It never leaves a partial pack.

Importing a large file over a pack that's already in use doesn't interrupt it. The old records stay in use while the worker reads the new file, and `pending_update` on the pack says `reading`. When the file has been read, the new records take their place and `pending_update` becomes `null`. If the file fails, `pending_update` says `failed` with the reason, and the pack carries on as it was.

A zip can unpack to at most 256 MiB and hold at most 25,000 files.

**Fetching a URL** has limits. Wayside Table accepts only `http` and `https`, and no embedded credentials. It follows at most 3 redirects and re-checks **every hop**. It stops after 30 seconds, and enforces a 50 MiB cap while streaming. It refuses any host that resolves to a private, loopback, link-local or reserved address, and checks the address again as it connects. It connects directly, and doesn't use a proxy set in the server's environment. The response must be JSON, zip or `application/octet-stream`. Wayside Table refuses an HTML sign-in page by its content type, so it doesn't turn into a confusing parse error. Upload a CSV instead of fetching one, because `text/csv` isn't an accepted content type.

## Searching

`GET /api/game-systems/{system_key}/reference?q=…` searches the packs the
caller may see:

- active **instance** packs for that game system, always;
- the campaign's own active packs, when `campaign_id` is given and the caller is
  a member;
- records marked `gm` only for that campaign's GM.

Results are ordered name-prefix first, then by full-text rank over name (weight A), traits and summary (B) and body (C), then by name. Where a campaign pack and an instance pack both define the same kind and slug, Wayside Table keeps the two together with the campaign's first. It returns both, each with its `source`, because hiding one silently would leave "why can't I find it" unanswerable.

A disabled pack disappears from search and from `GET /api/reference/{id}` at once.

## Browse definitions

The rules browser filters each kind by the game system's own properties: a PF2e spell's tradition and rank, a creature's size, an item's price, a 5e spell's classes (#1242). Which filters a system has is **data**, in `webapp/backend/app/sheets/builtin/<system>/browse.json`. It's checked against `app/sheets/browse.schema.json`, which `python -m app.reference.browse_defs` generates from `app/reference/browse_defs.py`. A test fails when the schema is stale. A third system needs a file, not a release. `docs/design/browse-filters.md` has the reasoning.

```json
{
  "browse": { "id": "pf2e-browse", "system": "pf2e", "version": 1 },
  "kinds": {
    "spell": {
      "filters": [
        { "key": "tradition", "label": "Tradition", "type": "multi",
          "from": "fields.traditions", "values": ["arcane", "divine", "occult", "primal"] },
        { "key": "rank", "label": "Rank", "type": "range",
          "from": "fields.rank", "replaces": "level" }
      ],
      "sorts": [ { "key": "name", "label": "A\u2013Z" }, { "key": "rank", "label": "Rank" } ]
    }
  }
}
```

A filter has a `key` (its name in `facets` and in `f_<key>`), a `label`, a
`type` (`range`, `choice`, `multi` or `flag`) and `from`, where the value is: a
column (`level`, `traits`) or a path (`fields.rank`, `stats.values.size`).
Optional:

- `values`: the choices, in order, as strings or `{"value", "label"}`. Without
  it the choices are the values the loaded packs hold, most records first.
- `absent`: what a record without the field has (PF2e marks rarity only when it
  is not common, so `"absent": "common"`).
- `only` / `exclude`: for a `multi` or `choice` over a list such as `traits`,
  the entries that count, and the ones that never do.
- `scale` and `unit`: a stored number times `scale` is what the page shows (a
  price stored in copper, `0.01`, shown as `gp`).
- `replaces`: `"level"`, when the system's own range takes the generic level
  filter's place.

A kind's `sorts` may be `name`, `level` (the column) or the key of one of its
range filters. Text is stored lower-case.

**Facets.** The import writes each record's filter values to
`reference_entries.facets` (JSONB, one GIN index) with `_v`, the definition's
`version`. Raise `version` when a definition changes. The worker refills the stale rows at start (`app.tasks.content_pack_tasks.refill_facets`), and `python -m app.cli refill_facets [--system pf2e]` does the same by hand. Wayside Table doesn't offer a filter that no visible record of the kind can fill.

**The API.** `GET /api/game-systems/{key}/reference/filters?kind=…` (and, for
one pack, `GET /api/admin/content-packs/{id}/browse/filters`) returns the
filters with their choices and counts. `/reference/page` and the admin
`/browse/page` take `f_<key>` (`a,b` for a choice or multi, `lo..hi` for a
range in the units the page shows, `1` for a flag) and `sort=<key>`. An unknown
filter or a malformed value is a 400.

**What fits (#1243, D314).** The character sheet's pickers open on what fits
the character at that step, by the same filters. A kind may carry a `fits` list
saying, per filter, a value taken from a *fact* the sheet gives:

```json
"fits": [
  { "filter": "type", "is": "step.category" },
  { "filter": "class_or_ancestry", "is": "step.owner" },
  { "filter": "level", "range_to": "step.level" },
  { "filter": "rank", "range_from": 1, "range_to": "character.highest_rank" }
]
```

`is` makes the value (a choice or multi filter); `range_to` makes `from..to`
(`range_from` is a number, open when left out) in the units the page shows (gold,
for a price). `filter` is one of the kind's filter keys, or `level` for the
generic level when no range filter replaces it. A rule whose fact the sheet does
not have is left out of the answer, never guessed. The facts
(`browse_defs.FACTS`; the sheet side is `sheet_service.fit_facts`):

| Fact | Where it comes from |
|---|---|
| `character.level` | the sheet's level field |
| `step.level` | the level being reached at Level up; else `character.level` |
| `step.category` | the feat step's category (a general slot also takes skill), or the list field's `category` |
| `step.owner` | the class (class step) or ancestry (ancestry step), lower-case; none at another step |
| `character.class`, `character.ancestry` | the class or ancestry record on the sheet (an `entries` row, or the enum's record), lower-case name |
| `character.tradition` | `spellcasting.tradition` (PF2e) |
| `character.highest_rank` | the highest `slots.N.count` above 0, else `spellcasting.cantrip_rank` (PF2e, with a tradition) |
| `character.highest_slot` | the highest `spell_slots.N.max` above 0, or `pact_slot_level` (5e) |
| `character.gold` | `wealth.pp`/`gp`/`sp`/`cp`, in gold pieces |

`GET /api/campaigns/{cid}/sheets/{sid}/picker` and `.../options` answer `fits`, `fits_label` (the character's name), `filters` and `sorts` (as `/reference/filters`, counted against the current selection) and `total`. With no `f_<key>` and no `all=1`, they list what belongs to the character (D291). With either, they skip that narrowing and apply the selection (`f_level` is the generic level range, and `all=1` is every record of the kind the sheet takes). Both take `page`, `per_page` (default 20, at most 100) and `sort`.

## Export, and what it withholds

`GET …/content-packs/{id}/export` writes a native `.qbpack`. It isn't a backup. It answers "may I take this somewhere else?", and the default answer is no. Wayside Table includes a record when:

- its **own** license says `redistributable: true`, or
- it is in a **`questboard`-format** pack whose manifest license says `redistributable: true`.

Everything else goes in the manifest under `withheld`, with a reason:

```json
"withheld": [
  {"kind": "creature", "slug": "hollow-king", "name": "Hollow King",
   "reason": "its license doesn't permit redistribution"}
]
```

The three reasons are "the source declared no license, so there is no basis for redistributing it", "its license doesn't permit redistribution", and "its license doesn't say whether it may be redistributed". The export writes them exactly as quoted. The last one covers a record extracted from somebody else's file into a pack that declares itself shareable. The pack's word doesn't extend to that record.

Wayside Table copies every license notice that covers anything included into the manifest under `notices`, word for word, so a pack that leaves carries its attribution. In Wayside Table, a record that carries its own license shows that license beside its text, and the pack lists each one. The response header `X-Content-Pack-Withheld` gives the withheld count without unpacking the zip.

## Disabling and removing

- **Disable** (`POST …/{id}/disable` with a `reason`) takes the pack out of every search result and every record fetch, stops its sheet definitions being offered for new characters, keeps the rows, and records who did it and why. It stays disabled if its file is imported again. Use it when you get a notice.
- **Enable** (`POST …/{id}/enable`) puts it back, sheet definitions included. Only a disabled pack can be enabled.
- **Remove** (`DELETE …/{id}`) deletes the pack and its records.

All three are written to the audit log with the pack id, key, scope and counts,
as are import, re-import and export.

## Limits

| | |
|---|---|
| Upload or fetched body | 50 MiB |
| Zip, unpacked | 256 MiB and 25 000 files |
| Synchronous import | 2 MiB (a larger pack goes to a worker) |
| Records per pack | 20 000 |
| `summary` | 200 characters |
| `body_md` | 64 KiB |
| Warnings kept on a pack | 200 (the true total is in `counts.warnings`) |
| Redirects followed | 3 |
| URL fetch timeout | 30 seconds |

`GET /api/content-packs/formats` always lists what this instance can read.
