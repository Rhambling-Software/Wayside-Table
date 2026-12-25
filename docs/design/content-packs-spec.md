# Content packs: specification (phase 1 of #553)

The importer-first design for rules and bestiary lookup, as decided by the
owner on 2026-09-08: Wayside Table ships no game content of its own; people load
content they have, in formats already in use, affirming at import that they
may; the app records provenance, shows licence notices, searches locally,
exports what may be exported, and gives a host the tools to act on a
rightsholder's notice (#555). This document is the contract the phase 1
lanes build against. Where it and the investigation report differ, this wins.

## 1. Vocabulary

- **Content pack** ("pack"): a unit of imported content with one source, one
  licence declaration, one affirmation, one scope. Removed or disabled as a
  unit.
- **Reference entry** ("record"): one creature, spell, item, condition,
  action, rule, feat, hazard, class, background, or other thing in a pack,
  normalised to one shape whatever it came from.
- **Scope:** `instance` (loaded by an admin; visible to every campaign of that
  game system) or `campaign` (loaded by a GM; visible in that campaign only).
- **Format:** the file shape an adapter reads. Phase 1: `questboard` (native),
  `foundry`, `fivetools`, `orcbrew`, `open5e`.
- **Starter pack:** a native pack built by a repo script from a source whose
  licence allows redistribution (ORC, CC-BY), published as a release asset,
  fetched by an admin on request. Never bundled in the image.

## 2. The normalised record and the adapter contract

Every adapter produces the same Python objects. The code below is the file as merged (`webapp/backend/app/reference/adapters/base.py`, ruff-formatted; CI enforces the formatter, so a verbatim copy of an unformatted block fails the format gate). `PackMeta.licence` is optional: a pack that declares nothing carries `None`, never an invented licence.

```python
"""Adapter contract for content packs (#553)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, Protocol

KINDS = (
    "creature",
    "spell",
    "item",
    "condition",
    "action",
    "rule",
    "feat",
    "hazard",
    "class",
    "background",
    "other",
)


@dataclass(frozen=True)
class Licence:
    id: (
        str | None
    )  # "orc", "cc-by-4.0", "ogl-1.0a", "proprietary", "custom", None if unknown
    name: str | None  # human name, e.g. "ORC License"
    url: str | None
    notice: str | None  # the attribution / notice text to display, verbatim
    redistributable: (
        bool | None
    )  # True only when the licence itself permits onward sharing


@dataclass(frozen=True)
class PackMeta:
    key: str  # stable slug for the pack; adapters derive it from the source
    name: str
    version: str | None
    system_key: str | None  # a game_systems.key ("pf2e", "dnd5e") or None when unknown
    publisher: str | None
    description: str | None
    language: str  # BCP 47, default "en"
    licence: Licence
    source_format: str  # the adapter's format_id
    extra: dict = field(
        default_factory=dict
    )  # anything the adapter wants to keep for export


@dataclass
class NormalizedRecord:
    kind: str  # one of KINDS
    slug: str  # stable within the pack and kind; ASCII, lowercase, dashes
    name: str
    level: float | None  # PF2e level, 5e CR as a number, or None
    traits: list[str] = field(default_factory=list)
    summary: str = ""  # one line, plain text, <= 200 chars
    body_md: str = ""  # Markdown, already sanitised, <= 64 KiB
    stats: dict | None = (
        None  # a Wayside Table stat envelope {"system","schema_version","values"} when a schema exists
    )
    extra: dict = field(
        default_factory=dict
    )  # unmapped source fields, kept for export and round-trip
    visibility: str = "members"  # "members" | "gm"
    source_ref: dict = field(
        default_factory=dict
    )  # {"format","id","path"} pointing back into the source
    licence: Licence | None = (
        None  # a per-record licence when the source carries one (Foundry does)
    )


class AdapterError(ValueError):
    """The file is not readable as this format; the message is shown to the importer."""


class Adapter(Protocol):
    format_id: str  # "questboard" | "foundry" | "fivetools" | "orcbrew" | "open5e"
    display_name: str
    extensions: tuple[str, ...]

    def sniff(self, filename: str, head: bytes) -> bool:
        """Cheap: does this look like my format? Never raises."""

    def read(
        self, path: Path, *, system_hint: str | None
    ) -> tuple[PackMeta, Iterator[NormalizedRecord]]:
        """Parse the file at `path` (a single file or a zip). Raise AdapterError with a
        message a person can act on. Records are yielded lazily; the pipeline enforces
        limits, sanitises, validates stats and de-duplicates slugs."""
```

`webapp/backend/app/reference/adapters/__init__.py` holds `ADAPTERS: dict[str, Adapter]`
and `detect(filename, head) -> Adapter | None` (first `sniff` that answers
yes, in the order questboard, foundry, fivetools, orcbrew, open5e).

**Stats.** When a game-system schema exists for the record's kind (today:
`npc`/`creature` for pf2e and dnd5e), the adapter fills `stats.values` with
the schema's field keys and the pipeline validates them with
`game_system_service.validate_stats_values`; a record whose numbers fail
validation keeps them in `extra` and imports with `stats = None` plus a
warning, never a rejection. Kinds without a schema import as text.

**Slugs.** Derived from the source's own id where it has one, otherwise from
the name; the pipeline suffixes duplicates (`-2`, `-3`) rather than dropping.


**Conventions settled during the build (2026-09-08).**

- **Registry.** `app/reference/adapters/__init__.py` exposes `register(adapter)`, `ADAPTERS`, `detect()` and a fixed `DETECT_ORDER` independent of registration order. Each adapter module exposes a module-level instance `adapter = XAdapter()` and is registered with one line under the "Registrations" banner.
- **Warnings.** An adapter reports non-fatal problems by appending strings to `meta.extra["warnings"]` (the record iterator may append as it goes, so the list is complete only after the iterator is drained); the pipeline merges that list into the import's warnings after draining, de-duplicated and capped.
- **Text.** Adapters convert source HTML with `app.reference.sanitize.to_markdown`; Foundry's enricher syntax (`@UUID[...]{Label}`, `@Check[...]`) is stripped before that call because the converter escapes brackets. The pipeline sanitises again on write.
- **Publication blocks in Foundry data.** Items carry `system.publication`; actors carry `system.details.publication`; pre-remaster exports use `source` in both places. An adapter reads all four.
- **`system.json` creates, never updates.** A pack may add a game system and its first stat schema; it may not redefine an existing one, because a schema is shared by every campaign and every validated stat block on the instance. Campaign-scope imports ignore `system.json`.
- **Assets are recorded, not stored,** in phase 1: `assets/` entries are listed on the pack, their bytes are not kept. Storing them is a later phase.
- **Search visibility.** A GM searching without naming a campaign sees members-only records; GM-only records require `campaign_id` naming a campaign the caller runs.
- **Starter manifests** may carry an aggregate `withheld` (`[{reason, count}]`) and a `source` block; the native adapter ignores keys it does not know.

## 3. Data model (one migration, chained on `0b1c2d3e4f5a`)

`content_packs`

| column | type | notes |
|---|---|---|
| id | uuid pk | |
| scope | text CHECK in (instance, campaign) | |
| campaign_id | uuid FK campaigns ON DELETE CASCADE, nullable | required when scope = campaign |
| system_id | uuid FK game_systems ON DELETE RESTRICT | the system the pack is for; `generic` allowed |
| key | text | from PackMeta; unique with (scope, campaign_id) |
| name, version, publisher, description, language | text (version/publisher/description nullable) | |
| format | text | adapter format_id |
| source | jsonb | `{"filename"|"url", "sha256", "bytes"}` |
| licence | jsonb | the Licence dataclass as a dict |
| counts | jsonb | `{"records": n, "by_kind": {...}, "warnings": n}` |
| status | text CHECK in (importing, active, failed, disabled) | |
| status_detail | text nullable | failure message, or the disable reason |
| default_visibility | text CHECK in (members, gm) | instance default members, campaign default gm |
| affirmation | jsonb | `{"version": "2026-09", "accepted_at": iso, "user_id": uuid, "text_sha256": hex}` |
| imported_by | uuid FK users ON DELETE SET NULL | |
| imported_at, created_at, updated_at | timestamptz | |
| disabled_at, disabled_by | timestamptz nullable, uuid nullable | set by an admin action, including a notice action (#555) |

Unique partial indexes: `(key)` where scope = instance; `(campaign_id, key)`
where scope = campaign. Re-importing the same key replaces the pack's records
in one transaction and keeps the pack id.

`reference_entries`

| column | type | notes |
|---|---|---|
| id | uuid pk | |
| pack_id | uuid FK content_packs ON DELETE CASCADE | |
| system_id | uuid FK game_systems | denormalised from the pack for the search filter |
| kind | text CHECK in KINDS | |
| slug | text | unique with (pack_id, kind) |
| name | text | |
| level | numeric nullable | |
| traits | jsonb list | |
| summary | text | |
| body_md | text | |
| stats | jsonb nullable | Wayside Table stat envelope |
| extra | jsonb | |
| visibility | text CHECK in (members, gm) | |
| source_ref | jsonb | |
| licence | jsonb nullable | per-record licence |
| search_vector | tsvector GENERATED ALWAYS | `setweight(to_tsvector('english', name), 'A') \|\| setweight(to_tsvector('english', array_to_string(traits)), 'B') \|\| setweight(to_tsvector('english', summary), 'B') \|\| setweight(to_tsvector('english', body_md), 'C')` |
| created_at, updated_at | timestamptz | |

Indexes: GIN on `search_vector`; btree on `(system_id, kind)`; btree on
`lower(name) text_pattern_ops` for prefix matching.

`audit_log` (existing model): one row for import, re-import, disable, enable,
remove, export, with the pack id and counts.

The notices table for #555 comes in a second migration once this one is
merged, chained on it.

## 4. The import pipeline (`app/reference/import_service.py`)

1. **Receive:** a multipart upload (single file or zip, ≤ 50 MiB) or a URL to
   fetch (httpx, 30 s, ≤ 50 MiB streamed, follow ≤ 3 redirects, refuse hosts
   that resolve to private or loopback ranges, content-type must be json, zip,
   or octet-stream). Store nothing but the sha256 and the size in `source`.
2. **Affirm:** the request must carry `affirmation_version` equal to the
   current `AFFIRMATION_VERSION` and `affirmed: true`; otherwise 422 with the
   affirmation text in `detail`. The server stores the version, the sha256 of
   the text, the user and the time. The text lives in one place
   (`app/reference/affirmation.py`) and is served by `GET /api/content-packs/affirmation`
   so the client shows exactly what the server records. Version 1:

   > I confirm that I am allowed to load this content into Wayside Table — because I made it, because its licence permits it, or because I am otherwise entitled to use it here — and that I am responsible for it. I understand that the operator of this Wayside Table may remove content in response to a rightsholder's request.
3. **Detect** the format (or honour an explicit `format` field), **read** the
   pack through its adapter, and **normalise**: sanitise HTML to Markdown
   (`nh3.clean` with a small allowlist, then `markdownify`), strip anything
   executable, cap `summary` at 200 chars and `body_md` at 64 KiB, cap records
   at 20 000 per pack, validate stats, de-duplicate slugs, collect warnings.
4. **Write** in one transaction: create or replace the pack row, replace its
   records, write the audit row. Packs ≤ 2 MiB import synchronously; larger
   ones go through a Celery task (`import_content_pack`) with `status =
   importing` and a poll endpoint; failure leaves `status = failed` with
   `status_detail`, never a half-imported pack.
5. **Answer** with the pack row and the warnings.

## 5. Search (`app/reference/search_service.py`)

`search(db, *, system_key, q, kind, level_min, level_max, campaign_id, user, limit=20)`:

- Packs considered: `status = active` instance packs for the system, plus the
  campaign's own active packs when `campaign_id` is given and the caller is a
  member. Records with `visibility = gm` only for the campaign's GM.
- Ranking: name-prefix matches first (`lower(name) LIKE lower(q) || '%'`),
  then `ts_rank_cd(search_vector, websearch_to_tsquery('english', q))`; ties
  by name. Campaign-pack records rank above instance-pack records with the
  same kind and slug, and both are returned with their `source`.
- Result rows: id, kind, slug, name, level, traits, summary, `source`
  (`{pack_id, pack_name, publisher, licence}`), `has_stats`.

## 6. Endpoints

Members (any authenticated user, campaign membership checked where a
`campaign_id` is given):

- `GET /api/game-systems/{system_key}/reference?q=&kind=&level_min=&level_max=&campaign_id=&limit=`
- `GET /api/reference/{entry_id}` — the full record (`body_md`, `stats`,
  `licence`, `source`)
- `GET /api/content-packs?scope=instance|campaign&campaign_id=` — listing,
  read-only
- `GET /api/content-packs/affirmation` — the current text and version
- `GET /api/content-packs/formats` — the adapters: id, name, extensions

Admin (`require_admin`), instance scope:

- `POST /api/admin/content-packs` — multipart `file` or JSON `{url}`, plus
  `format?`, `system_key`, `affirmed`, `affirmation_version`,
  `default_visibility?`
- `GET /api/admin/content-packs/{id}` (status polling), `DELETE` (remove),
  `POST …/disable` `{reason}`, `POST …/enable`, `GET …/export` (native zip)
- `GET /api/admin/content-packs/starters` — the starter list (name, system,
  licence, URL pinned to a release tag); `POST …/starters/{key}` fetches and
  imports one (affirmation still required: the admin affirms the starter's
  licence terms)
- Admins may also disable, enable and remove **campaign** packs by id: a
  host must be able to act on any content on the instance.

GM (`get_campaign_for_gm`), campaign scope:

- `POST /api/campaigns/{id}/content-packs`, `GET …/{pack_id}`, `DELETE`,
  `GET …/export`

Export (`GET …/export`) writes a native `.qbpack` zip. Records whose licence
is `redistributable = True`, and records authored in a `questboard`-format
pack whose declared licence is redistributable, are included; others are
listed in `manifest.json` under `withheld` with the reason. The export
carries every licence notice it includes.

## 7. The native format (`questboard`)

A `.qbpack` is a zip:

```
manifest.json
records.jsonl          one NormalizedRecord per line (the dataclass as JSON)
system.json            optional: {"key","name","short_name","aliases","schema": {...}} to create or update a game system and its stat schema on import (admin scope only)
assets/                optional images referenced from body_md as assets/<file>
```

`manifest.json`: `{"format": "questboard-pack", "format_version": 1, "key",
"name", "version", "system_key", "publisher", "description", "language",
"licence": {...}, "created_at", "generator", "counts", "withheld": []}`.

Also accepted as `questboard` format: a bare JSON array of records (no
manifest; key and name derived from the filename), and a CSV with columns
`kind,name,level,traits,summary,body` (traits separated by `;`), for homebrew
written by hand. Both are documented in `docs/CONTENT-PACKS.md` with a worked
example, which the foundation lane writes.

## 8. Adapters in phase 1

| format_id | reads | maps to stats | notes |
|---|---|---|---|
| `questboard` | `.qbpack`, `.json` array, `.csv` | as given | the reference implementation |
| `foundry` | a zip or folder of Foundry document JSON (one per file, or a JSON array), any system | `foundry_maps/pf2e.py`, `foundry_maps/dnd5e.py`; other systems import as text with the raw `system` block in `extra` | reads `system.publication.license` (pf2e) into the per-record licence; HTML descriptions → Markdown; `items[]` on actors become strikes/abilities in `body_md` |
| `fivetools` | 5etools homebrew JSON (`_meta`, `monster`, `spell`, `item`, …) | dnd5e map | the published schema is the guide; unknown arrays import as `other` |
| `orcbrew` | `.orcbrew` EDN | dnd5e map for monsters, spells, items | needs `edn_format`; character-option constructs (races, classes, subclasses, backgrounds, feats) import as `class`/`background`/`feat`/`other` text records |
| `open5e` | the Open5e data export (per-document JSON) or a saved v2 API page | dnd5e map | `document` → per-record licence |

Every adapter ships with a **fixture written for the test** (invented names,
invented numbers, no licensed text, per the fixtures policy in CLAUDE.md), a
sniff test, a read test, a mapping test against the real stat schema, and a
malformed-file test that produces an `AdapterError` with a usable message.

## 9. Starter packs (`scripts/content/`)

`build_pf2e_starter.py` (Foundry pf2e packs at a pinned commit, ORC-licensed
records only, creature flavour paragraphs excluded, the ORC Notice and
Paizo's attribution as the pack notice) and `build_5e_starter.py` (Open5e
`srd-2014` and `srd-2024` documents, CC-BY-4.0, the SRD attribution as the
notice). Each writes a `.qbpack` and a `SOURCES.md`. Publishing them as
release assets and pointing the starters list at the tagged URLs is a release
step, not code.

## 10. Frontend, phase 1 (minimal; restyled by the v4.4.0 rebuild)

One component, `ContentPacks.jsx`, mounted twice: an **Admin → Content packs**
tab (instance scope, plus the starters list) and a **campaign page panel**
for GMs (campaign scope). Upload or URL, system, format auto-detected with an
override, default visibility, the affirmation text with a required checkbox,
progress and warnings, the list with status, licence, counts, and
disable/enable/remove/export. Player-facing search comes in phase 2.

## 11. Tests that define done

- Migration applies on a fresh database; one head.
- Import without the affirmation is refused with the text; with it, the
  affirmation is recorded with version, hash, user, time.
- Each adapter's fixture imports; counts and one mapped record are asserted;
  a malformed file fails with a message and leaves no pack.
- Sanitisation: a `<script>` in a description does not survive; HTML becomes
  Markdown.
- Search: name prefix outranks body match; GM-only records hidden from
  players; campaign pack beats instance pack for the same slug; disabled packs
  vanish from results.
- Re-import replaces records and keeps the pack id.
- Export withholds non-redistributable records and lists them.
- URL fetch refuses a private address and an oversized body.
- Admin can disable and remove a campaign pack.

## 12. Lanes

| lane | scope | depends on |
|---|---|---|
| 1 foundation | `app/reference/` (base, registry, questboard adapter incl. JSON array and CSV, import pipeline, sanitiser, search), models, migration, endpoints, audit, `docs/API.md`, `docs/CONTENT-PACKS.md`, tests | nothing |
| 2 Foundry adapter | `adapters/foundry.py`, `foundry_maps/{pf2e,dnd5e}.py`, fixtures, tests | base.py as written here |
| 3 5etools and orcbrew adapters | `adapters/fivetools.py`, `adapters/orcbrew.py`, `edn_format` dependency, fixtures, tests | base.py |
| 4 Open5e adapter and starter scripts | `adapters/open5e.py`, `scripts/content/*.py`, fixtures, tests | base.py |
| 5 notices (#555) | `content_notices` model and migration, admin endpoints, disable/remove actions across scopes, audit, tests | lane 1 merged |
| 6 frontend | `ContentPacks.jsx`, the admin tab, the campaign panel, api module, tests | lane 1 merged |

Lanes 2–4 register their adapter with one line in `adapters/__init__.py`;
the merge order is 1, then 2–4 in any order (rebase over the registry line),
then 5 and 6.
