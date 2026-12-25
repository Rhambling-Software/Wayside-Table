# The Foundry push (v5.0.0, slice 2: Push)

The build contract for sending things from Wayside Table to a paired Foundry world:
the command queue (D335), applied once each, GM whispers in Foundry's chat
(D342), document links so a second send updates instead of duplicating (#146),
the adapter package keyed by the campaign's one game system (#7, #151), the pf2e
NPC actor (#9, #148), and **Send to Foundry** on a conjured NPC (IS-277, IS-285).
It builds on slice 1 (`docs/design/foundry-connection.md`), whose reserved
`command` / `result` / `event` frames it fills in. Nothing in slice 1's pairing,
holder election or close codes changes.

**Not in this slice:** the article split button (IS-281) and "Push update"
(IS-286), both v5.1. They need only a button: the routes below already take a
wiki page as a source, and a linked source already updates. Member sync (#8),
journals (#13), the live scene (#152) and sheets as actors (#1249) come later.

## What exists today (read from the code, 2026-11-08)

- **Conjure is `instant_npc`** (`app/services/generation_service.py`). A draw is
  a Workbench run of its own (`generation_results`, `tool_id = "instant_npc"`)
  whose `output` is `{"npcs": [{name, pronouns, occupation, want, secret,
  voice_cue}]}`, one NPC. **It has no stats.** Its actor is a named NPC with a
  biography and nothing more. That is correct for an improvised NPC, and the
  wording below says so.
- **A wiki page's stats** (`lore_entries.stats`) come in two shapes:
  - the old envelope `{system: "pf2e", schema_version: 1, values, visibility}`;
  - a sheet projection (`kind: "sheet"`, `app/services/sheet_projection.py`),
    whose creature form carries `legacy`: the same block in the old keys,
    readable by GMs.

  Either way the adapter reads one set of keys: the pf2e `schema_v1` fields
  `armor_class`, `hit_points`, `creature_level`, `perception`, `speed`
  (text), `strength` … `charisma` (modifiers, −10…10), and `size`. Pages also
  carry `sidebar_fields` (`{label, value, visibility}` rows, #130).
- **A rules-library creature** (`reference_entries`, `kind = "creature"`)
  imported from Foundry keeps:
  - `stats` in the same keys;
  - `extra.system`: the whole pf2e `system` except `description` and
    `publication`;
  - `extra.img` and `extra.foundry_type`;
  - `source_ref = {format: "foundry", id, path}`.

  It does **not** keep the document's embedded `items` (strikes, actions,
  spells): `pf2e.py` reads them into `fields` text and drops them. Sending one
  back as an actor therefore loses its attacks unless the world already has the
  same compendium (Open question 1).
- **The pf2e NPC actor** (pf2e 8.7, Foundry 14) is read by
  `foundry_maps/pf2e.py` from these paths, which this slice writes:
  - `system.attributes.ac.value`;
  - `system.attributes.hp.{value,max}`;
  - `system.details.level.value`;
  - `system.perception.mod`;
  - `system.abilities.{str,dex,con,int,wis,cha}.mod`;
  - `system.traits.size.value`;
  - `system.attributes.speed.value`;
  - `system.details.publicNotes`.

  The D337 test created a level 3 npc with `{name, type: "npc", system:
  {details: {level: {value}}}, flags}`, which pf2e accepted and filled out.

## Pieces

| Piece | Where |
|---|---|
| Queue, links, delivery | `app/models/foundry.py` (two more tables), `app/services/foundry_push.py`, one migration |
| Delivery inside the socket | `app/services/foundry_link.py` `FoundrySession` (a fourth task for the holder) |
| Adapters | `app/foundry/adapters/` (`base.py`, `pf2e.py`, `__init__.py` registry) |
| Routes | `app/routers/foundry.py` |
| Module | `webapp/backend/app/foundry/module/scripts/` (`apply.js`, new; `link.js` and `main.js` extended), `lang/en.json` |
| UI | `pages/prep/tools/Npcs.jsx` (Send to Foundry), `pages/CampaignSettingsFoundry.jsx` (the waiting line) |

## Data

One migration, revising `f5001a1b2c3d`. Plain text columns with CHECK
constraints, not PG enums.

**`foundry_commands`**: what Wayside Table has asked the world to do.
- `id` uuid pk. This is also the command id on the wire.
- `campaign_id` fk → campaigns `ON DELETE CASCADE`, indexed with `status`.
- `kind` text, CHECK `kind IN ('create_actor', 'update_actor', 'create_journal', 'update_journal', 'create_character', 'update_character', 'set_play', 'view_scene', 'show_journal')`. This slice added the first two; later ones added the rest.
- `payload` jsonb: the built document, at most 256 KiB, checked before insert.
- `source_type` text, CHECK `IN ('generation_result', 'lore_entry', 'reference_entry', 'character_sheet', 'scene', 'shelf_reveal', 'session_recap')`, and `source_id` uuid (no FK; the source may be deleted while the command waits). Plus `source_index` int, default 0: which NPC of a run.
- `link_id` fk → foundry_links `ON DELETE SET NULL`, null on a first send.
- `label` text: the name shown in Wayside Table and in the whisper, at most 200 characters.
- `status` text, CHECK `IN ('queued', 'sent', 'done', 'failed', 'cancelled')`.
- `attempts` int, default 0; `sent_at`, `done_at` timestamptz null.
- `result` jsonb null: what the module returned.
- `error_code` text null, `error` text null (at most 500 characters, shown to the GM).
- `created_by_user_id` fk → users `ON DELETE SET NULL`; `created_at`.
- `expires_at` timestamptz: created plus 14 days.

**`foundry_links`** (#146): which Foundry document a Wayside Table thing became.
- `id` uuid pk; `campaign_id` fk `ON DELETE CASCADE`; `world_id` fk → foundry_worlds `ON DELETE CASCADE`. Unpairing drops the links, because a new world shares none of the old world's documents.
- `source_type`, `source_id`, `source_index`: as above.
- `document_type` text, CHECK `IN ('Actor', 'JournalEntry')`; `document_id` text, the Foundry id.
- `last_pushed_at`, `last_push_hash` text (sha256 of the canonical payload JSON, so an unchanged re-send is skipped).
- Unique `(world_id, source_type, source_id, source_index, document_type)`.

## Commands

Every command payload is a whole document the module can hand to Foundry, built
on the server by the adapter, never by the browser. The module checks `kind`
and `document_type` against its own allow-list. It never runs code from a
payload. The two commands below are this slice's; journals
(`foundry-journals-images.md`), sheets (`foundry-sheets.md`) and play
(`foundry-sync.md`) added their own.

- **`create_actor`:** `{"document": {name, type: "npc", img?, system: {...}, flags: {"quest-board": {link: "<link uuid>"}}}, "compendium": null | {"pack": "pf2e.pathfinder-bestiary", "id": "<_id>"}}`.
- **`update_actor`:** `{"document_id": "<Foundry id>", "document": {...as above...}}`. It updates `name`, `img`, the token's picture and `system` only, never ownership or permissions.

`compendium` is set only for a rules-library creature whose `source_ref.path`
names a pf2e system pack (Open question 1). The module tries
`pack.getDocument(id)` first and imports it, then applies Wayside Table's name
over it. If the pack or entry isn't in this world, it falls back to `document`.

## States

```
queued ──deliver──▶ sent ──result ok──▶ done
   ▲                 │ └──result error──▶ failed
   └──no result in 60 s, or the holder left (attempts < 5)
queued/sent ──expires_at passed──▶ failed (error_code "expired")
queued ──the GM cancels──▶ cancelled
```

- **Delivery:** only the holder delivers. A command moves `queued → sent` with
  `attempts + 1` in one `UPDATE … WHERE status = 'queued' RETURNING`, so two
  workers can't both send it.
- **Retry:** a `sent` command with no result within 60 s goes back to `queued`.
  So does every `sent` command of a holder that closes. After 5 attempts it is
  `failed`, with `error_code "no_answer"`.
- **After no answer (#1776):** a command that went out and then failed with
  `no_answer` or `expired` may have been applied. A late answer is still taken,
  and sending the source again names the same link and goes as an update, which
  the module turns into a create if it finds nothing: never a second document.
- **Expiry:** a command not done within 14 days fails with `expired`. D335
  queues for a closed world, but not forever. A daily Beat task does it.
- **Order:** commands go oldest first, at most 10 in flight per campaign.
- **Content:** a page, creature or generated NPC is read again when its command
  is claimed, so it goes out as it is then, not as it was when the GM pressed
  Send. A page that is in the bin by then is not sent. Pressing Send again while
  one waits only starts its 14 days again (and adds the open map, if asked). A
  changed page whose earlier try got no answer goes as an update under a new id,
  because the module does nothing for an id it has applied (`freshen_claimed`).

**Applied once, by construction.** The module looks for an actor whose
`flags["quest-board"].command` equals the command id. If one exists, it answers
with that actor and `duplicate: true` and changes nothing; the D337 test proved
this survives a reload. The flag is world data, so it also survives a handoff to
another GM's browser. Every actor the module makes also carries
`flags["quest-board"].link`. An `update_actor` whose `document_id` is gone tries
that link flag, then creates a new actor and answers `created: true`. The server
then moves the link to the new id: a GM who deleted the actor in Foundry still
gets one by sending again.

**How a command reaches the holder's worker.** The queue lives in Postgres, the
source of truth across two workers and restarts. Two triggers:
1. after inserting, the route publishes the campaign id on Redis DB 0, channel
   `qb:foundry:nudge`. Each worker holds one subscriber and wakes the matching
   holder session within about a second;
2. the holder also drains on every 10 s heartbeat tick, so a lost nudge (a
   worker that missed it during a restart) costs at most 10 s.

Polling alone would mean a 10 s wait on every send; a nudge alone would lose
commands in a restart. Redis DB 0 is the app's own, never Celery's DB 1 or 2.

## The socket (fills slice 1's reserved frames)

- server → module: `{"type": "command", "id": "<uuid>", "kind": "create_actor", "payload": {...}, "label": "Aldous Pellow", "created_at": "<ISO 8601 UTC, the command row's created time>"}`. The module uses `created_at` to batch the Backlog whisper (D342).
- module → server: `{"type": "result", "id": "<uuid>", "ok": true, "result": {"document_id": "…", "duplicate": false, "created": false, "from_compendium": false}}`, or `{"type": "result", "id": "…", "ok": false, "error_code": "invalid | not_allowed | foundry_error", "error": "<Foundry's message, at most 500 characters>"}`
- module → server: `{"type": "event", "name": "scene_activated", "data": {"id": "…", "name": "…"}}`. Wayside Table keeps it on the world (`active_scene`) to offer that map at the GM's table. A result for an unknown id, or one from a non-holder, is ignored and logged at debug level.
- server → module: `{"type": "notice", "kind": "<whisper kind>", "data": {...}}`. These are the whispers the server asks for (below), so their text lives in the module's `lang/en.json`, not on the server.

A result commits the command and the link in one transaction:
- on `done`, the link is created or moved, and `last_pushed_at` and `last_push_hash` are set;
- `duplicate: true` counts as done.

## Whispers (D342)

`ChatMessage.create({content, whisper: ChatMessage.getWhisperRecipients("GM")})`,
sent only by the holder's browser, so one message reaches all GMs. Never sent to
players. The strings are `QUESTBOARD.Whisper.*` in `lang/en.json`:
- **Arrived:** "Wayside Table added {name}." (create_actor done)
- **Updated:** "Wayside Table updated {name}." (update_actor done)
- **Backlog:** "{count} things from Wayside Table arrived while the world was closed." When the holder drains more than one command that waited longer than a minute, those get this one whisper instead of one each.
- **Failed:** "Wayside Table couldn't add {name}. Send it again from Wayside Table. Details: {error}"
- **By what was done (#1776):** a handout taken back, an update that failed, a
  map that couldn't be shown and a handout that couldn't be hidden each have a
  line of their own, and a command answered a second time says nothing.
- **Paired:** "This world is now paired with Wayside Table ({campaign})." (after `paired`)
- **Unpaired:** "This world is no longer paired with Wayside Table." (on 4401 `unpaired`)
- **Down:** "The module hasn't reached Wayside Table for {minutes} minutes. Anything Wayside Table sends waits until it's back." Once, after 5 minutes of not connected while this browser was the holder; not repeated until it reconnects.

Not whispered: reconnects, handoffs, standby, and events going out.

## Adapters (#7)

`app/foundry/adapters/base.py`:
```python
class FoundryAdapter(Protocol):
    system_key: str                     # game_systems.key, e.g. "pf2e"
    def npc_actor(self, source: NpcSource) -> ActorDoc | None: ...   # None: can't
    # member_to_actor, journal_entry, item ... later slices; absent means unsupported
```
- `NpcSource` is a plain dataclass the service fills from any of the three
  sources: `name`, `pronouns`, `occupation`, `want`, `secret`, `voice_cue`,
  `summary_md`, `body_md`, `gm_notes_md`, `values` (schema_v1 keys),
  `sidebar` (rows), `img`, `foundry_system` (a reference entry's
  `extra.system`) and `compendium`. A field a source doesn't have is empty.
- **Registry:** `{"pf2e": Pf2eAdapter, "dnd5e": Dnd5eAdapter}` (the 5e one is in
  `docs/design/foundry-dnd5e.md`; a 5e campaign paired with a world that does
  not run dnd5e falls back to the generic adapter, no mismatch). The campaign's adapter is
  `campaigns.game_system_id → game_systems.key` (#151: one identity, no
  Foundry-only system field). No adapter means Send to Foundry is not shown
  (D36, IS-278).
- **World system mismatch:** the paired world reports `system_id` (slice 1
  stores it on `foundry_worlds`). If it isn't the campaign's adapter key, every
  push route answers 409 "This campaign plays {system}, but its Foundry world
  runs {world_system}." and Send to Foundry isn't shown. Status says so too (UI
  below).

### pf2e `npc_actor`

| Wayside Table | Actor path | Notes |
|---|---|---|
| name | `name` | at most 200 characters |
| (always) | `type: "npc"` | |
| `img` (reference `extra.img`, page `image_url` if same-origin-safe) | `img` | only an `https:` URL or a `systems/`/`modules/` path; otherwise omitted |
| `creature_level` | `system.details.level.value` | |
| `armor_class` | `system.attributes.ac.value` | |
| `hit_points` | `system.attributes.hp.value` and `.max` | |
| `perception` | `system.perception.mod` | |
| `strength`…`charisma` | `system.abilities.{str…cha}.mod` | |
| `size` | `system.traits.size.value` | Tiny→`tiny`, Small→`sm`, Medium→`med`, Large→`lg`, Huge→`huge`, Gargantuan→`grg` (inverse of `SIZE_BY_CODE`) |
| `speed` (text) | `system.attributes.speed.value` | the first number in the text; the whole text also goes into the notes |
| reference `extra.system` | `system` (merged under the mapped values) | only for a Foundry-imported creature; mapped values win |
| occupation, want, voice cue, summary, body, unmapped sidebar rows, unparsed speed | `system.details.publicNotes` | HTML: Markdown rendered, then `sanitize_markdown` / `clean_html` (`app/reference/sanitize.py`), at most 64 KiB |
| secret, `gm_notes`, `visibility: gm` sidebar rows that fill no field | `system.details.privateNotes` | the same sanitising. GM-only in pf2e; Foundry restricts npc actors to GMs by default |

**Sidebar rows (#148):** a row whose label matches a schema field's label or
key, case and spacing aside ("AC", "Armor Class", "HP", "Level", "Perception",
"Speed", "Str"…), and whose value parses (the first signed integer), fills that
field when `values` lacks it. Everything else goes, as "**Label:** value",
into the notes for its visibility. A row that fills a field also goes into the
notes when it says more than a number; a size row does not. A GM-only row's
value goes into the field itself, on an actor only GMs see.

**Visibility:** the push is GM-made and lands in a GM-only actor, so it reads
the source as a GM reads it (`sheet_projection.for_viewer` with a GM viewer for
a projection). Player-private values (`visibility: player_private`) are left
out.

## HTTP (all GM, `require_gm`; errors `{"detail": "..."}`)

`POST /api/campaigns/{id}/foundry/push` → 202
```json
// request
{ "source_type": "generation_result | lore_entry | reference_entry", "source_id": "uuid", "source_index": 0 }
// response
{ "command": { "id": "uuid", "kind": "create_actor | update_actor", "label": "Aldous Pellow",
               "status": "queued", "created_at": "…" },
  "delivery": "now | waiting" }
```
- The source must belong to this campaign: a run's `campaign_id`, a page's
  campaign (not trashed), or a reference entry visible to the campaign (its
  pack enabled for the campaign and its visibility GM or public). Otherwise 404.
- No paired world: 409 "Pair a Foundry world in Settings first."
- System mismatch: 409 as above.
- No adapter, or the adapter returns None: 422 "Foundry can't take this as an actor."
- An existing link makes it `update_actor`. An identical `last_push_hash` with
  the link done answers 200 `{"command": null, "delivery": "unchanged"}` and
  queues nothing.
- A command already queued or sent for the same source answers 200 with that
  command: a double click doesn't double-send.
- `delivery` is `now` when a holder is connected.
- Rate limit (the existing limiter): 30 a minute.
- **As built:** the request also takes an optional `force` (default false) that
  skips the unchanged short circuit, so "deleted in Foundry, send again" works
  for a source that has not changed. The response carries an optional `warning`
  for a rules-library creature sent without its attacks. Unpairing cancels the
  commands still waiting for that world.

`GET /api/campaigns/{id}/foundry/commands?status=waiting|recent` → 200
`{"commands": [{id, kind, label, status, attempts, error_code, error, created_at, done_at}]}`.
`waiting` means `queued` or `sent`; `recent` means the last 20, any status.

`DELETE /api/campaigns/{id}/foundry/commands/{command_id}` → 204. Cancels a
`queued` one; anything else gives 409.

`GET /api/campaigns/{id}/foundry` (slice 1) gains `"waiting": <count>` and
`"world_system_mismatch": null | {"campaign": "pf2e", "world": "dnd5e"}`.

`GET /api/campaigns/{id}/foundry/push-status?source_type=…&source_id=…&source_index=…`
→ `{"linked": bool, "last_pushed_at": "… | null", "command": null | {...as above...}}`,
for the button's state after a reload.

## UI

**Send to Foundry on a conjured NPC (IS-277, lane 5 `npcs` drawer).** It's
shown only when the campaign has a paired world, an adapter, and no system
mismatch (D36: absent, not greyed). Proposed strings:
- Button: "Send to Foundry"; the sub-line under it: "To Foundry's actors".
- After pressing, with a holder connected: "Sending…" then "In Foundry" (with the good icon), from polling `push-status` every 2 s for up to 30 s.
- With no GM in the world: "Waiting for Foundry. It goes when a GM opens the world."
- Failed: "Foundry couldn't add it: {error}" with "Try again".
- Already sent (linked): the button reads "Send again"; the result says "Updated in Foundry". IS-286's "Push update" is the v5.1 wording for articles.
- A conjured NPC has no stats, so under the button, once: "A name and notes only: conjured NPCs have no stat block." (D20: a fact, not a tutorial; candidate to drop at review.)

**Settings → Foundry.** Under the status line:
- "{n} thing waiting for Foundry" / "{n} things waiting for Foundry" with
  "See them", which opens the list: label, when, status, and Cancel on a queued
  one. Hidden at 0.
- A failed one in the last 7 days: "{name} couldn't be added: {error}".
- A mismatch: "This campaign plays {Pathfinder 2e}, but the paired world runs
  {dnd5e}. Sending to Foundry is off until they match."

New user-facing features get CATALOGUE rows: IS-277 and IS-285 move from
"deferred" to "built in #9"; add the waiting list as a new IS row under CAMP-16.

## Security

- Every route is `require_gm` on the campaign, and every source is checked
  against the campaign before anything is built (no IDOR through `source_id`).
- Commands are delivered only to the holder of **this campaign's** socket; the
  holder's identity comes from its token's `campaign_id`, never from a frame.
- Documents are built on the server. Kinds and document types are allow-listed
  on both sides. `update_actor` writes only `name`, `img`, the token's picture
  and `system`; never
  `ownership`, folders, scripts or macros.
- Size caps: payload 256 KiB (checked at insert); notes 64 KiB each; label 200
  characters; error 500. uvicorn's `--ws-max-size 65536` (slice 1) limits frames the
  server **receives**, so results and events stay under 64 KiB; a command frame the
  server sends may be up to the 256 KiB payload cap, which the browser accepts.
- HTML in notes is rendered from Markdown and passed through
  `app/reference/sanitize.py`. Never raw model output.
- `img` accepts only `https:` URLs, or Foundry-relative `systems/` and `modules/`
  paths. Not `javascript:` or `data:`.
- Results are trusted only from the current holder's session, matched to a
  command that session was sent.
- Nothing about a command (payload, label, error) is logged beyond its id and
  kind.

## Tests

- **Backend:**
  - queue transitions, including the atomic claim across two sessions, retry after 60 s, holder close requeues, 5 attempts then failed, expiry, cancel;
  - nudge and heartbeat delivery;
  - results commit the link; duplicate results; a result from a non-holder is ignored;
  - links: update on a second send, unchanged-hash short circuit, a moved document id, unpair drops links;
  - push routes: auth (GM, player, other campaign), each source type, source in another campaign gives 404, no world, mismatch, no adapter, double click;
  - the pf2e adapter: each mapped field from each source shape (envelope, projection `legacy`, reference with `extra.system`, sidebar rows only, instant NPC), size codes, speed parsing, unmapped rows land in the right notes, player-private left out, HTML sanitised, img filter, size caps.
- **Module (`node --test`, fake Foundry globals):**
  - applies create and update;
  - dedups by command flag;
  - update falls back to the link flag, then creates;
  - the compendium path and its fallback;
  - rejects unknown kinds and document types;
  - whispers go to GMs only, once per backlog, Down after 5 minutes once;
  - never logs a payload.
- **Frontend:** Send to Foundry's states (hidden without a world, a mismatch or an adapter; sending; in Foundry; waiting; failed with Try again; Send again), the waiting line and list with Cancel, and singular and plural.
- **Live, on foundry-dev with the owner:**
  - a conjured NPC arrives;
  - a wiki NPC with stats arrives with the right AC, HP and level;
  - a second send updates;
  - deleting it in Foundry then sending again makes a new one;
  - sent while the world is closed, it arrives with one Backlog whisper on opening.

## Open questions for the owner

**Answered 2026-11-09:** all three as recommended (D343 where the button goes, D344 compendium first, D345 14 days). The button also appears on a rules-library creature.


1. **A rules-library creature (bestiary) as an actor.** Our copy has its stats,
   but not its strikes or spells.
   - (a) **Recommended:** if the world has that pf2e compendium, import it from
     there (complete, nothing re-sent); otherwise send our copy without attacks
     and say so.
   - (b) Start keeping the full Foundry document on import, so a re-import is
     needed but every creature round-trips.
   - (c) Leave bestiary creatures out of this slice.
2. **The note under Send to Foundry on a conjured NPC** ("A name and notes only:
   conjured NPCs have no stat block."): keep it, or rely on the actor looking
   like what it is? Recommended: keep it. Otherwise a GM will expect stats.
3. **How long things wait for a closed world:** 14 days, then failed with a
   reason. Recommended: 14 days, the gap between most groups' sessions plus a
   week.

## Generic fallback (#10, D357)

**The rule (owner, Q265, D357):** every game system Wayside Table supports gets a
full adapter (NPCs with stats, member sync, sheet import and export); pf2e is
the first, D&D 5e is #1399. The **generic** adapter is only for a campaign whose
system has no adapter yet. It sends what every Foundry system shares: an actor
with the NPC's name and portrait, in the world's NPC type, plus a **journal
entry** with the description, linked from the actor, so nothing is lost.

**Server**
- `app/foundry/adapters/generic.py`: `GenericAdapter`, `system_key = "generic"`.
  `adapter_for(key)` returns the named adapter when there is one, else the
  generic one. It has no `member_fields`, so member sync stays off (D36), and
  `compendium_ref` returns None.
- `npc_actor(source)` returns `{"name", "type": "@npc", "img"?, "journal":
  {"title": name, "html": "..."}}` and **no `system`**. The HTML is built with
  `markup.py` (every text escaped; only tags we write): the summary and the
  table's text, then "GM notes" with the `:::gm` text, then the facts as
  "Label: value" lines (public and GM rows). Players' blocks and private values
  are never sent, as for pf2e. The journal is GM-only in Foundry (below), which
  is why GM text may go in it.
- **No world-system check for generic.** `Readiness.mismatch` is None when the
  campaign's adapter is the generic one: any world may take a generic actor. A
  named adapter still requires the world to run its system.
- `GET /foundry` status gains `"adapter": "pf2e" | "generic" | null`, so the UI
  can say how much a send carries.
- No migration: the kinds stay `create_actor` / `update_actor`; the journal
  rides in the payload (the 256 KiB cap applies to the whole payload).

**Module (`apply.js`)**
- A document whose `type` is `"@npc"` gets the world's NPC type: `"npc"` when
  `game.documentTypes.Actor` has it, otherwise the first type that isn't
  `"base"`; with none, the command is refused (`not_allowed`). A `"@npc"`
  document must not carry `system` (refused `invalid` if it does).
- `journal`, when present, must be `{title: string 1–200, html: string up to
  200 KiB}`. The module creates a `JournalEntry` named `title`, with
  `ownership: {default: 0}` (GMs only), in a folder named "Wayside Table" (made
  once, type JournalEntry), one text page named "Wayside Table" with `html`, and
  `flags["quest-board"] = {link, command}`. It passes `html` through Foundry's
  own HTML cleaning when the core offers it. The actor gets
  `flags["quest-board"].journal = <journal uuid>`.
- **Applied once:** the journal is found by its `command` flag first, then the
  actor, so a retry after a half-done create neither duplicates the journal nor
  the actor.
- `update_actor` with `journal`: updates the actor's name and image, and the
  linked journal's page (found by the actor's flag, and only if that journal
  carries our `link` flag); a journal that is gone is created again.
- Nothing else widens: the module still creates only Actors and, now,
  JournalEntries carrying our flags, in our folder, GM-only.

**UI:** Settings → Foundry, when `adapter` is `"generic"`: one line, "This game
system doesn't have full Foundry support yet: Send to Foundry adds the name and
a journal page with the description." (wording part "ai").

## Wiki links (#1415, D365)

Wayside Table's `[[Page]]` links used to reach Foundry as the raw brackets. Owner
decision Q273 (a), 2026-11-23:

- A link to a page that **the same world already holds** (a `foundry_links`
  row for that world, source `lore_entry`, with its `document_id` and
  `document_type` Actor or JournalEntry) becomes `@UUID[Actor.<id>]{shown}` or
  `@UUID[JournalEntry.<id>]{shown}`.
- **Every other link** becomes its shown text: the `|display` text, else the
  title, never the `#section`. A page not yet sent, a page that does not exist
  and a name two pages share are all just words.
- **An embed** (`![[x]]`) is a plain mention: its words, never a link.
- **A link the reader cannot see is always plain.** The reader of "For the
  table" and of an actor's public notes is "everyone at the table": a member in
  no party and on no chosen list, so only pages the whole table reads can be
  links there. The reader of GM notes and an actor's private notes is a GM, so a
  GM-only page can be a Foundry link in GM-only text, and only there.

Resolution is `wiki_links.visible_links` (names, aliases, qualified names, the
GM's chosen targets, unidentified items) for the reader, then the world's
`foundry_links`; nothing else resolves a name. The push service
(`foundry_push.link_maps`) builds two maps, `key(title) -> (document_type,
document_id)`, one per reader, and the pure converter (`markup.foundry_links`,
through `markdown_to_html(raw, links)`) only substitutes: with no map every
link is its words. `shown` has `[ ] { } < >` and control characters removed, so
it cannot leave its `{}` or start a tag, and the document type and id are
checked before they are written. The result is ordinary text to `clean_html`,
which keeps it. Because the maps are in the document, sending a page's target
later and sending the page again changes the document (the unchanged check
sees it). Generic actors keep one facts list for both readers, which uses the
players' map.

## A scene and its Foundry map (#689, D383, D386)

Pairing a Wayside Table scene with a Foundry Scene document. **Nothing here moves a
player.** Contract in `app/services/foundry_scenes.py`.

- **The world's maps.** The holder's module sends `event scenes` with
  `{scenes: [{id, name}]}` on connect and (debounced) after a Scene is made,
  renamed or deleted. Stored whole on `foundry_worlds.scenes` (JSONB; NULL until
  first reported). A paired scene's last-seen name (`scenes.foundry_scene_name`)
  follows a rename.
- **The pairing.** `scenes.foundry_scene_id` / `.foundry_scene_name`; a partial
  unique index (live scenes) makes a map belong to one scene of a campaign.
  `PUT /campaigns/{id}/scenes/{id}/foundry-map {map_id}` moves it if another
  scene had it, in one transaction under a per-campaign advisory lock; `DELETE`
  unpairs. A restored scene whose map was taken meanwhile comes back unpaired.
  The pairing is not exported (a Foundry id is the server's own, like a token).
- **Showing a map to the GM.** `POST /sessions/{id}/foundry/view-scene
  {scene_id}` queues one `view_scene` command (source type `scene`, two minutes
  to live, a newer one replaces one still waiting). The module calls
  `Scene#view()` on the holder's client, never `activate()`, and says nothing in
  chat. With no world open, or an unpaired scene, it answers `{queued: false}`.
- **The offer.** `scene_activated` is stored on `foundry_worlds.active_scene`
  (`{id, name, at}`); `GET /sessions/{id}/foundry/scene-offer` answers the live
  paired scene it names, for six hours and only while a world is open. The
  table polls it, offers "Show {scene}" or "Not now", and never switches itself.
- `GET /campaigns/{id}/foundry/maps` is the chooser's list; `connected: false`
  hides every map control (D36).

## Send to the live scene (#152, #154, D384)

An actor send may also put its token on the GM's open map. **It never activates a
scene and never moves a player.**

- **The request.** `POST /campaigns/{id}/foundry/push` gains
  `target: "directory" | "active_scene"` (default `directory`). `active_scene` rides
  on the ordinary `create_actor` / `update_actor` command as `payload.place_token:
  true`, so the `foundry_commands.kind` CHECK is unchanged. A token is new on every
  send, so the "nothing changed" short circuit does not apply to it.
- **When it is allowed.** The source is an actor (never a journal, 409 with "Foundry
  can't take this as an actor."), the campaign has a session `in_progress`, and a
  GM's Foundry is connected (the holder key). Otherwise 409 with "Foundry didn't
  answer. Open the world and send it again." Both facts are read by
  `foundry_push.live_session`, which `GET /campaigns/{id}/foundry` reports as
  `live_session: {number} | null` for the button.
- **The module.** After the actor is made or updated it takes `canvas.scene` (the
  map this GM is viewing), makes a Token from the actor's prototype with
  `hidden: true`, centred on `scene.dimensions` (the scene rectangle, inside its
  padding), and flags it `quest-board.command` so a retry of the same command adds
  no second one. The result carries `placed`, `scene_id`, `scene_name`; with no
  scene viewed it is `placed: false` and the actor is in the actors list only.
- **The answer.** `apply_result` keeps `placed`/`scene_id`/`scene_name` on
  `foundry_commands.result` (a claimed placement with no scene is stored as not
  placed); `push-status` returns them as `command.placement` for a done command
  that asked for a token, and nowhere else. An older module ignores the flag, makes
  the actor, and so reads as "no map open".

## The clock, handouts and "Previously on…" (#1382, D387–D390)

**Clock (read only).** The holder's module sends `event clock` `{world_time, date_label}`
on connect and on `updateWorldTime` (the first at once, then at most one per 10 s,
the last change of a burst always). `world_time` is core's `game.time.worldTime`,
seconds. `date_label` is, in order: pf2e's `game.pf2e.worldClock.dateAsString`
(pf2e 8.7 `WorldClock`: `worldCreatedOn` + `worldTime`, `"{weekday}, {day} of
{month}, {year} {era}"`; null when `playersCanView` is false); else core's
`game.time.calendar` as `"{weekday}, {day} {month} {year}"` when a system or module
configured one (not the default "Simplified Gregorian"); else null. Stored on
`foundry_worlds` (`world_time`, `date_label`, `clock_reported_at`). Wayside Table
sends nothing that sets the time. `foundry_session_clock` keeps the world time
when a session went in progress and when it completed, from which the review
offers the span (≥ 1 h; whole hours under a day, else whole days);
`span_dismissed_at` is "Keep".

**Handouts.** One command kind, `show_journal`, source types `shelf_reveal`
(one journal per reveal) and `session_recap` (one per campaign). Payload:
`{document_type: "JournalEntry", document: {name, html, ownership: {default: 0|2,
users: {foundryUserId: 2}}, flags: {quest-board: {link}}}, document_id?, show,
show_users, revoke}`. The module makes or finds the journal by its link, sets
exactly that ownership (users no longer named are removed), writes its one page
and, when `show`, calls core's `Journal.show(journal, {force: false, users})`.
`revoke` only takes the ownership back. Only an open world is sent a reveal
(it waits 10 minutes at most); a take-back waits as long as any command.
Foundry → Wayside Table: `event handout_shown` `{kind: journal|image, title, text,
image}`, reported only for a show to everyone, only for pages whose effective
default ownership is at least OBSERVER, never for a journal carrying our link,
and without the parts of a page the players can't see (an unrevealed secret
block, an element marked for the GM or an owner: `publicText.js`);
stored only while a session is in progress.
