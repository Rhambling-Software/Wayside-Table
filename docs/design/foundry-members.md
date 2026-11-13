# Foundry member sync (v5.0.0, slice 3: Members)

The build contract for #7 (`actor_to_member`) and #8 (Members shows each
character's Foundry actor). It replaces those issues' original plan, which
assumed Quest Board calling a Foundry REST API with a server URL and key. Since
D333 the connection runs the other way: our module, in the GM's browser, holds a
socket to Quest Board (`docs/design/foundry-connection.md`), and Quest Board
sends it commands (`docs/design/foundry-push.md`). Member sync rides on the same
socket, as a request and an event, not as a queued command.

Owner questions Q263 (FM1, who sees the line) and Q264 (FM2, when it
refreshes) are open; this contract builds to the recommended answers, marked
**[FM1]** and **[FM2]**, and each is one switch to change.

## What it does

- The holder's module sends the world's **player characters** (actors of type
  `character` with at least one non-GM owner) to Quest Board: id, name, the
  names of their Foundry owners, and a few values the campaign's adapter asked
  for.
- Quest Board keeps the latest snapshot per world, and links each actor to a
  `campaign_characters` row: automatically when exactly one character's name (or
  one of its "heard as" names) matches the actor's name, ignoring case and
  surrounding spaces; otherwise by the GM's choice.
- Members shows, under a linked character, one line: level, class and ancestry,
  HP and AC, and when it was refreshed. **[FM1]** GMs and the character's own
  player see it; nobody else does.
- **[FM2]** The module sends the snapshot when it becomes the holder (the world
  opens) and when the GM presses **Refresh** in Quest Board.

## Not in this slice

- Writing back to Foundry (#14), sheet import or export (#1249), portraits
  (`img` is a path on the Foundry server, which the frontend's `img-src 'self'`
  cannot load; #1382 item 19 will fetch it server-side), HP over time (#1382).

## Data

One migration, revising the current head (slice 2's `a5002b3c4d5e`).

**`foundry_actors`**: the latest snapshot of one world's player characters.
- `id` uuid pk; `campaign_id` fk → campaigns `ON DELETE CASCADE` (indexed);
  `world_id` fk → foundry_worlds `ON DELETE CASCADE`. Unpairing drops them.
- `document_id` text not null (Foundry's actor id, at most 64 characters).
- `name` text not null (at most 200); `owners` jsonb not null default `[]`
  (Foundry user **names** only, at most 10, each at most 100 characters; never
  Foundry user ids); `values` jsonb not null default `{}` (key → string, number
  or null, as the adapter's fields; nothing else).
- `synced_at` timestamptz not null.
- Unique `(world_id, document_id)`.

**`campaign_characters`** gains `foundry_document_id` text null and
`foundry_link_source` text null with CHECK `IN ('auto', 'gm')`. A link
whose actor is not in the current snapshot reads as "not in Foundry" (it may
come back on the next refresh); unpairing clears both columns for the campaign.

A snapshot **replaces** the world's rows in one transaction: actors no longer
sent are deleted, the rest upserted. Links are never removed by a snapshot.

## The adapter (#7)

`app/foundry/adapters/base.py` gains two optional methods:

```python
def member_fields(self) -> list[MemberField]: ...
    # MemberField(key="level", path="system.details.level.value")
def actor_to_member(self, values: dict[str, Any]) -> MemberSummary | None: ...
    # MemberSummary(level=8, class_name="Investigator", ancestry="Skeleton",
    #               heritage="Sturdy Skeleton", hp=(106, 106), ac=23)
```

pf2e fields (the module evaluates each `path` on the Actor document with
`foundry.utils.getProperty`, so pf2e's `class`/`ancestry`/`heritage` getters work):

| key | path |
|---|---|
| `level` | `system.details.level.value` |
| `class` | `class.name` |
| `ancestry` | `ancestry.name` |
| `heritage` | `heritage.name` |
| `hp` | `system.attributes.hp.value` |
| `hp_max` | `system.attributes.hp.max` |
| `ac` | `system.attributes.ac.value` |

An adapter without these methods means no Foundry line and no Refresh (D36).
`actor_to_member` is pure and tolerant: a missing or wrongly typed value is left
out of the summary, never an error.

## The socket

- **server → module (holder only):** `{"type": "request", "name": "actors",
  "fields": [{"key": "level", "path": "system.details.level.value"}, ...]}`.
  At most 20 fields. Sent (a) right after this session becomes the holder
  **[FM2]**, and (b) when a Refresh was asked for.
- **module → server:** `{"type": "event", "name": "actors", "data": {"actors":
  [{"id", "name", "owners": ["Ryan", ...], "values": {"level": 8, ...}}]}}`.
  - The module checks each `path` against `^[A-Za-z][A-Za-z0-9_.]{0,99}$` and
    rejects the whole request otherwise. It never reads a path the server did
    not send, never runs anything, and keeps only values that are strings (cut
    to 200 characters), finite numbers, booleans or null.
  - At most 50 actors. The whole frame stays under the 64 KiB transport cap;
    the module drops actors past the cap rather than sending an oversized frame.
- **Refresh across workers:** the route sets `qb:foundry:want-actors:<campaign>`
  (Redis DB 0, TTL 300 s) and publishes the existing nudge. The holder's drain
  `GETDEL`s the key and, if it was set, sends the request. A lost nudge costs at
  most one 10 s heartbeat, as for commands.
- **Receiving:** only from the holder; anything else is logged at debug and
  dropped. The data is validated server-side again (types, counts, lengths) and
  stored in one transaction, then auto-linking runs. Nothing from the event is
  logged except counts.

## HTTP (errors `{"detail": "..."}`)

- `GET /api/campaigns/{id}/foundry/actors` (GM): `{"synced_at": ... | null,
  "connected": bool, "supported": bool, "actors": [{"document_id", "name",
  "owners", "summary": {...} | null, "character_id": uuid | null}]}`.
- `POST /api/campaigns/{id}/foundry/actors/refresh` (GM): `202 {"detail":
  "Asked the world for its characters."}` when a holder is connected; `409
  {"detail": "The Foundry world isn't open. Open it, and the characters
  refresh by themselves."}` otherwise; `409` too when the adapter has no member
  fields.
- `PUT /api/campaigns/{id}/characters/{character_id}/foundry` (GM): body
  `{"document_id": "<id>" | null}`. Links (source `gm`) or unlinks. 404 for a
  character of another campaign; 422 for a document id not in the current
  snapshot. One actor links to at most one character: linking it elsewhere
  unlinks the old one.
- `GET .../members` (existing): each `CharacterResponse` gains
  `foundry: {"document_id", "summary": {...}, "synced_at", "in_world": bool} |
  null`, filled **[FM1]** only for GMs and the character's own player.

## UI (Members, CAMP-8)

- Under a linked character, visible per [FM1]: `Foundry: Level 8 Investigator ·
  Skeleton · HP 106/106 · AC 23 · refreshed 5 min ago`. Parts that are missing
  are left out. A link whose actor is not in the latest snapshot: `Foundry: not
  in the world now`.
- GM only, above the member list when the campaign has a paired world whose
  adapter supports members: `Foundry characters · refreshed 5 min ago ·
  Refresh`, and, when some actors match no character, `2 Foundry characters
  aren't linked: Skell Eton, Brenna` each with **Link to…** (a select of the
  campaign's characters). Each linked character's own line offers the GM
  **Change** and **Unlink**.
- No new route; strings go to the Wording Review as part "ah".

## Security

- Owner names and values come from a GM's browser and are shown back to GMs and
  one player, as text (React escapes them). They are capped and type-checked on
  the server; nothing is rendered as HTML.
- The request's paths are chosen by the server's adapter, not by anyone's
  browser, and the module re-checks their shape.
- [FM1] is enforced in the members serialiser, not the frontend.
- The refresh and link routes are `require_gm`; the members field follows the
  reader.

## Tests

- Adapter: pf2e `member_fields` and `actor_to_member` (full values, missing,
  wrong types, strings for numbers).
- Service: snapshot replace and upsert; auto-link (exact, case and spaces, heard
  as, two matches means no link, never overrides a `gm` link); unpair clears
  links and rows; link and unlink routes; one actor one character.
- Socket: the request is sent on becoming holder and after a Refresh (key set,
  then gone); an `actors` event from a non-holder is ignored; oversize and
  malformed events are refused without storing.
- Members: the field for a GM, the character's player, another player (null).
- Module (node tests): path check, value filtering, the 50-actor and frame caps,
  only characters with a player owner.
