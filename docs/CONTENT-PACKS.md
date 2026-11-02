# Content packs

Quest Board ships no game content of its own — no monsters, no spells, no
rules. What it has instead is an importer: you load content **you** hold, in a
format you already have it in, and Quest Board records where it came from,
shows the licence notice it carries, searches it locally, and exports back only
what may be exported.

This is a deliberate choice about liability, not a limitation waiting to be
lifted. Bundling a bestiary would make the operator of every Quest Board
instance a distributor of it. Importing one makes them a host of something
somebody else affirmed they were entitled to load — which is a position an
operator can actually act from when a rightsholder writes in.

---

## Contents

- [What a pack is](#what-a-pack-is)
- [Scope: instance and campaign](#scope-instance-and-campaign)
- [The affirmation](#the-affirmation)
- [The native format (`questboard`)](#the-native-format-questboard)
  - [Shape 1 — a `.qbpack` zip](#shape-1--a-qbpack-zip)
  - [Shape 2 — a bare JSON array](#shape-2--a-bare-json-array)
  - [Shape 3 — a CSV](#shape-3--a-csv)
- [Other formats it reads](#other-formats-it-reads)
  - [Foundry VTT (`foundry`)](#foundry-vtt-foundry)
  - [5etools homebrew (`fivetools`)](#5etools-homebrew-fivetools)
  - [Dungeon Master's Vault / OrcPub2 (`orcbrew`)](#dungeon-masters-vault--orcpub2-orcbrew)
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
licence declaration, one affirmation by one person, one scope. It holds
**reference entries** — a creature, spell, item, condition, action, rule, feat,
hazard, class, background, or *other* — normalised to a single shape whatever
they arrived as.

A pack is the unit you act on. Disabling a pack takes every record in it out of
search immediately; removing a pack takes its records with it. That granularity
is chosen so that "we have taken that down" is one action with a blast radius
you can state.

## Scope: instance and campaign

| Scope | Loaded by | Visible to | Key is unique across |
|---|---|---|---|
| `instance` | an administrator | every campaign using that game system | the whole instance |
| `campaign` | a campaign's GM | that campaign only | that campaign |

Two campaigns may each load a pack keyed `bestiary` without colliding. An
instance pack and a campaign pack may both define `creature/gloomfen-warden`;
search returns both, with the campaign's first, and each row says which pack it
came from. Nothing is silently replaced.

Records default to `members` visibility in an instance pack and `gm` in a
campaign pack, because an admin loading a monster manual means everyone to have
it and a GM loading their own notes usually does not. A record that explicitly
says `"visibility": "gm"` is GM-only regardless of the pack default.

**Administrators can disable, enable and remove campaign packs as well as
instance ones.** A host has to be able to act on any content on their server.

## The affirmation

Every import — including a starter pack fetched from a Quest Board release —
must carry the current affirmation. The exact text is served by
`GET /api/content-packs/affirmation` so that what you read is provably what the
server records the hash of. Version `2026-09` reads:

> I confirm that I am allowed to load this content into Quest Board — because I
> made it, because its licence permits it, or because I am otherwise entitled
> to use it here — and that I am responsible for it. I understand that the
> operator of this Quest Board may remove content in response to a
> rightsholder's request.

An import without it is refused with `422`. The message is in `detail`, as in
every other error Quest Board returns, and the wording to agree to comes back
beside it under `affirmation` (`{version, text}`) — so a client can show exactly
what needs agreeing to without hard-coding the text. What is stored on the pack
is the version, the time, the user id and the SHA-256 of the text:

```json
{
  "version": "2026-09",
  "accepted_at": "2026-09-08T19:04:11.481293+00:00",
  "user_id": "…",
  "text_sha256": "…"
}
```

Revising the wording bumps the version. It invalidates nothing already
imported — each pack's record says which wording *its* importer agreed to,
which is the whole reason for storing the hash.

Nothing is parsed, fetched or written before the affirmation is checked. In
particular, a URL import with no affirmation never makes the request, so the
endpoint cannot be used as a blind fetcher.

## The native format (`questboard`)

Three shapes are all read as format `questboard`. Use whichever suits what you
have; they carry the same records and differ only in how much metadata they can
express.

### Shape 1 — a `.qbpack` zip

The full format, and what Quest Board writes on export.

```
emberhollow-bestiary.qbpack
├── manifest.json      required
├── records.jsonl      required — one record per line
├── system.json        optional — a game system to add (admin imports only)
└── assets/            optional — images referenced from body_md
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

`key` is the pack's stable identity. **Re-importing the same key replaces the
pack's records and keeps the pack id** — that is how you ship version 1.1 of
your own pack without anything that references it breaking. `system_key` is a
game system key (`dnd5e`, `pf2e`, `generic`, or one you have added); the
importer's explicit choice wins over it when both are given.

`licence.redistributable` is the field that decides export. Set it to `true`
only when the licence genuinely permits onward sharing. Leaving it out means
"unknown", and unknown means nothing exports.

**`records.jsonl`** — one JSON object per line, no commas, no wrapping array:

```jsonl
{"kind":"creature","slug":"gloomfen-warden","name":"Gloomfen Warden","level":4,"traits":["aberration","bog"],"summary":"A patient fen-dweller that drowns what it catches.","body_md":"The warden waits under the reeds until the water goes still.\n\n**Drag Under.** On a hit, the target is pulled prone into the water.","stats":{"values":{"armor_class":15,"hit_points":84}},"visibility":"members"}
{"kind":"spell","slug":"lantern-of-quiet-hours","name":"Lantern of Quiet Hours","level":2,"traits":["light","ritual"],"summary":"A lamp that shines only for the one who lit it.","body_md":"The light cannot be seen by anyone else, and casts no shadow."}
```

JSON Lines rather than one big array so a 20 000-record pack can be written and
read a line at a time.

**`system.json`** (optional, **administrator imports only**) describes a game
system the pack needs:

```json
{
  "key": "emberhollow-rules",
  "name": "Emberhollow Rules",
  "short_name": "Emberhollow",
  "aliases": ["emberhollow"],
  "schema": { "creature": { "groups": [ … ] } }
}
```

It **creates** a system that does not exist yet, with its v1 stat schema if one
is given. It never modifies a system that already exists — an existing key is
left alone and the import warns. A game system's stat schema is shared by every
campaign on the instance and by every wiki stat block already validated against
it, so redefining one is not something an uploaded file gets to do. A GM's
campaign-scope import ignores `system.json` entirely, with a warning.

**`assets/`** is read and its filenames are noted on the pack, but **phase 1
does not store the image data**. Reference an image from `body_md` only if you
also host it somewhere the browser can reach.

### Shape 2 — a bare JSON array

No manifest, no zip — the records and nothing else. The pack key and name come
from the filename, so `Marsh Notes.json` becomes the pack `marsh-notes`.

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

**Put `kind` first, as the example does.** Format detection reads the first
512 bytes, and a bare array is recognised as Quest Board's own by finding
`kind` in the first record — that is what stops a Foundry or Open5e export,
which also starts with `[`, from being read as native records and imported
empty. A hand-written array whose first record buries `kind` after a long
`body_md` is refused with "could not tell what format"; adding `format`
(`questboard`) to the upload imports it anyway. Everything Quest Board exports
already leads with `kind`.

An object with a `records` array and manifest fields alongside it is accepted
too, which is the obvious thing to write by hand:

```json
{ "key": "marsh-notes", "name": "Marsh Notes", "system_key": "dnd5e", "records": [ … ] }
```

A pack imported this way declares no licence, so it exports nothing. That is
correct: nobody told Quest Board it may be shared.

### Shape 3 — a CSV

For homebrew written in a spreadsheet. Six columns, `name` required, traits
separated by `;`:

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
| `body` | no | Markdown (or HTML — it is converted). Capped at 64 KiB |

Any **extra columns** you add are kept in the record's `extra` and travel with
it through export. Slugs are derived from the name, and a repeated name is
suffixed `-2`, `-3` rather than overwriting.

## Other formats it reads

Besides its own, Quest Board reads content in formats people already keep it
in. They all follow the same rule as everything else here: a field that cannot
be read costs that field and a warning, never the record.
`GET /api/content-packs/formats` is the authoritative list for your instance.

### Foundry VTT (`foundry`)

A compendium export: the folder of document JSON, a zip of it, or the single
JSON array people share.

- **Pathfinder 2e** and **D&D 5e** are mapped in full, so creatures arrive as
  stat blocks rather than as prose. A system with no map still imports, as text
  records with the document's `system` block kept whole in `extra`.
- HTML descriptions become Markdown, and the rest of the stat block follows
  them under headings: **Statistics** (perception and senses, languages,
  skills — for 5e, the save and skill *proficiencies*, since that is what the
  file stores rather than a computed bonus), **Defences** (armour class with
  the saves, hit points with immunities, weaknesses and resistances; for 5e
  the damage and condition immunities), and then the actor's own `items[]` as
  its **Strikes**/**Attacks**, **Abilities**/**Features** and **Spells**.
- Foundry's own markup is rendered into prose rather than left as arguments:
  `@Check[fortitude|dc:26|basic:true]` reads "DC 26 basic Fortitude",
  `@Template[emanation|distance:30]` reads "30-foot emanation",
  `@Damage[(4d6)[fire]]` reads "4d6 fire", and a link with a label
  (`@UUID[…]{Dazzled}`) keeps the label its author chose.
- **Licences are per record**, read from the four places Foundry keeps them —
  `system.publication` and `system.source` for items, `system.details.publication`
  and `system.details.source` for actors, the `source` spellings being what
  exports made before the Pathfinder remaster use.

### 5etools homebrew (`fivetools`)

A `.json` file with a `_meta` block and one array per content type — the shape
the 5etools homebrew repository uses.

- `monster` → creatures, with armour class, hit points, speed, challenge
  rating, the six ability scores, size and creature type filled in.
  `spell` → spells, `item`/`baseitem` → items, `condition` → conditions,
  `action` → actions, `feat` → feats, `trap`/`hazard` → hazards,
  `variantrule` → rules, `class`/`subclass` → classes, `background` →
  backgrounds. **Any array it does not recognise still imports**, as `other`
  records with the original objects kept in `extra`, and says so in a warning.
- 5etools' inline markup is rendered to plain text — `{@hit 7}` becomes
  "+7 to hit", `{@damage 2d8+4}` becomes "2d8+4", `{@dc 14}` becomes "DC 14" —
  because the number inside the tag is usually the only place it appears. A tag
  Quest Board has never seen keeps its text and loses only the markup.
- The pack's name, key, publisher and URL come from `_meta.sources[0]`. **A
  licence is recorded only if `_meta` states one**: nothing is assumed.
- Detection reads the first 512 bytes, so `_meta` needs to be near the top of
  the file — where 5etools itself writes it. Otherwise name the format
  explicitly on upload.

### Dungeon Master's Vault / OrcPub2 (`orcbrew`)

A `.orcbrew` file, which is EDN — the export Dungeon Master's Vault produces.

- `:orcpub.dnd.e5/monsters` → creatures, `…/spells` → spells,
  `…/magic-items`, `…/weapons`, `…/armor` → items, `…/feats` → feats,
  `…/classes` and `…/subclasses` → classes, `…/backgrounds` → backgrounds.
  Races, subraces, selections, languages and invocations import as `other`
  text records, as does **any content type it does not recognise**.
- Hit points come from `:mean` where the export has it and are otherwise
  computed from `:die-count`/`:die`/`:modifier`, which is the figure the site
  itself displays. A fractional `:challenge` such as `1/4` is kept as the text
  "1/4" and as the number 0.25, so it both reads right and sorts right.
- There is no header block in the format, so **the pack is named after the
  most common `:option-pack` value** across its entities, falling back to the
  filename. A file containing more than one homebrew pack imports as one pack
  and warns that it did.
- No licence is recorded: the format carries none, and guessing one would
  defeat the point of the affirmation.

## The record fields

| Field | Type | Notes |
|---|---|---|
| `kind` | string | `creature`, `spell`, `item`, `condition`, `action`, `rule`, `feat`, `hazard`, `class`, `background`, `other` |
| `slug` | string | Stable within the pack and kind. Derived from `name` if absent |
| `name` | string | Required |
| `level` | number \| null | PF2e level, 5e challenge rating as a number, or null |
| `traits` | string[] | Short facet labels |
| `summary` | string | One line, ≤ 200 characters |
| `body_md` | string | Markdown, ≤ 64 KiB. HTML is converted; see below |
| `stats` | object \| null | A Quest Board stat envelope, `{"values": {…}}` |
| `extra` | object | Anything the source carried that does not map. Kept for export |
| `visibility` | string | `members` or `gm` |
| `source_ref` | object | `{"format", "id", "path"}` back into the source file |
| `licence` | object \| null | A per-record licence, when the source carries one |

**Stats** are validated against the game system's stat schema for that kind
(today: `creature` for `dnd5e` and `pf2e`). A record whose numbers fail
validation still imports — the numbers are kept verbatim under
`extra.unvalidated_stats`, `stats` is null, and the import warns. A record is
never dropped for being odd.

## What happens on import

1. **Receive** — an upload, or a URL Quest Board fetches. Only the filename or
   URL, the SHA-256 and the byte count are stored; the file itself is not kept.
2. **Affirm** — see above. Nothing else happens until this passes.
3. **Detect** — by extension and by the first bytes, unless you name the format.
4. **Read** — through the format's adapter.
5. **Normalise** — HTML sanitised to Markdown, summaries and bodies capped,
   kinds checked, stats validated, duplicate slugs suffixed, warnings collected.
6. **Write** — the pack, its records and one audit entry, in a single
   transaction. Nothing is ever half-imported.

**Sanitisation.** Descriptions arrive as arbitrary third-party HTML, and Quest
Board renders `body_md` as Markdown — which passes raw HTML through. So text
containing tags is cleaned against a small allowlist (`<script>`, `<style>`,
`<iframe>` and their *contents* are removed, as are event handlers and
`javascript:` URLs) and then converted to Markdown. Text with no tags is left
exactly as written, because running it through a converter would escape your
`**bold**` and eat the blank lines between your paragraphs. `javascript:` and
`data:` targets are stripped from Markdown links on both paths.

**Size.** A pack at or below 2 MiB imports inside the request and the response
carries the warnings. A larger one is read for its metadata, given a pack row
with `status: "importing"`, and handed to a background worker; poll
`GET /api/admin/content-packs/{id}` (or the campaign equivalent) until `status`
becomes `active` or `failed`. A failure leaves `status: "failed"` with the
reason in `status_detail` and no records — never a partial pack.

**Fetching a URL** is bounded: `http`/`https` only, no embedded credentials, at
most 3 redirects with **every hop** re-checked, 30-second timeout, 50 MiB cap
enforced while streaming, and any host that resolves to a private, loopback,
link-local or reserved address is refused. The response must be served as JSON,
zip or `application/octet-stream` — an HTML sign-in page is refused by content
type rather than becoming a confusing parse error. (Upload a CSV rather than
fetching one; `text/csv` is not an accepted content type.)

## Searching

`GET /api/game-systems/{system_key}/reference?q=…` searches the packs the
caller may see:

- active **instance** packs for that game system, always;
- the campaign's own active packs, when `campaign_id` is given and the caller is
  a member;
- records marked `gm` only for that campaign's GM.

Results are ordered name-prefix first, then by full-text rank over name (weight
A), traits and summary (B) and body (C), then by name. Where a campaign pack and
an instance pack both define the same kind and slug, the two are kept together
and the campaign's is first — both are returned, each with its `source`, because
silently hiding one would make "why can't I find it" unanswerable.

A disabled pack disappears from search and from `GET /api/reference/{id}`
immediately.

## Browse definitions

The rules browser filters each kind by the game system's own properties: a
PF2e spell's tradition and rank, a creature's size, an item's price, a 5e
spell's classes (#1242). Which filters a system has is **data**, in
`webapp/backend/app/sheets/builtin/<system>/browse.json`, checked against
`app/sheets/browse.schema.json` (generated from `app/reference/browse_defs.py`
with `python -m app.reference.browse_defs`; a test fails when it is stale). A
third system needs a file, not a release. `docs/design/browse-filters.md` has
the reasoning.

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
`version`. Raise `version` when a definition changes; the worker refills the
stale rows at start (`app.tasks.content_pack_tasks.refill_facets`), and
`python -m app.cli refill_facets [--system pf2e]` does the same by hand. A
filter that no visible record of the kind can fill is not offered.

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

`GET /api/campaigns/{cid}/sheets/{sid}/picker` and `.../options` answer `fits`,
`fits_label` (the character's name), `filters` and `sorts` (as
`/reference/filters`, counted against the current selection) and `total`. With
no `f_<key>` and no `all=1` they list what belongs to the character (D291); with
either, that narrowing is skipped and the selection applies (`f_level` is the
generic level range; `all=1` is every record of the kind the sheet takes). Both
take `page` and `per_page` (default 20, at most 100) and `sort`.

## Export, and what it withholds

`GET …/content-packs/{id}/export` writes a native `.qbpack`. It is not a
backup — it answers "may I take this somewhere else", and the default answer is
no. A record is included when:

- its **own** licence says `redistributable: true`; or
- it is in a **`questboard`-format** pack whose manifest licence says
  `redistributable: true`.

Everything else is listed in the manifest under `withheld`, with a reason:

```json
"withheld": [
  {"kind": "creature", "slug": "hollow-king", "name": "Hollow King",
   "reason": "its licence does not permit redistribution"}
]
```

The three reasons are "the source declared no licence, so there is no basis for
redistributing it", "its licence does not permit redistribution", and "its
licence does not say whether it may be redistributed". The last covers a record
extracted from somebody else's file into a pack that declares itself shareable:
the pack's word does not extend to it.

Every licence notice covering anything included is copied into the manifest
under `notices`, verbatim, so a pack that leaves carries its attribution with
it. The response header `X-Content-Pack-Withheld` gives the withheld count
without unpacking the zip.

## Disabling and removing

- **Disable** (`POST …/{id}/disable` with a `reason`) takes the pack out of
  every search result and every record fetch, keeps the rows, and records who
  did it and why. This is the response to a notice.
- **Enable** (`POST …/{id}/enable`) puts it back.
- **Remove** (`DELETE …/{id}`) deletes the pack and its records.

All three are written to the audit log with the pack id, key, scope and counts,
as are import, re-import and export.

## Limits

| | |
|---|---|
| Upload or fetched body | 50 MiB |
| Synchronous import | 2 MiB — larger goes to a worker |
| Records per pack | 20 000 |
| `summary` | 200 characters |
| `body_md` | 64 KiB |
| Warnings kept on a pack | 200 (the true total is in `counts.warnings`) |
| Redirects followed | 3 |
| URL fetch timeout | 30 seconds |

Open5e is added by a later phase; `GET /api/content-packs/formats` always lists
what this instance can actually read.
