# Foundry member sync (v5.0.0, slice 3: Members)

The build contract for #7 (`actor_to_member`) and #8 (Members shows each
character's Foundry actor). It replaces those issues' original plan, which
assumed Wayside Table calling a Foundry REST API with a server URL and key. Since
D333 the connection runs the other way: our module, in the GM's browser, holds a
socket to Wayside Table (`docs/design/foundry-connection.md`), and Wayside Table
sends it commands (`docs/design/foundry-push.md`). Member sync rides on the same
socket, as a request and an event, not as a queued command.

Owner answers: Q263 (FM1, who sees the line) and Q264 (FM2, when it
refreshes) were answered (a) on 2026-11-13 and are recorded as D355 and D356.
They are marked **[FM1]** and **[FM2]** below.

## What it does

- The holder's module sends the world's **player characters** (actors of type
  `character` with at least one non-GM owner) to Wayside Table: id, name, the
  names of their Foundry owners, and a few values the campaign's adapter asked
  for.
- Wayside Table keeps the latest snapshot per world, and links each actor to a
  `campaign_characters` row: automatically when exactly one character's name (or
  one of its "heard as" names) matches the actor's name, ignoring case and
  surrounding spaces; otherwise by the GM's choice.
- Members shows, under a linked character, one line: level, class and ancestry,
  HP and AC, and when it was refreshed. **[FM1]** GMs and the character's own
  player see it; nobody else does.
- **[FM2]** The module sends the snapshot when it becomes the holder (the world
  opens) and when the GM presses **Refresh** in Wayside Table.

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
    # MemberSummary(level=8, class="Investigator", ancestry="Skeleton",
    #   heritage="Sturdy Skeleton", hp={"value": 106, "max": 106}, ac=23)  # as JSON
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
  [{"id", "name", "owners": ["Ryan", ...], "values": {"level": 8, ...},
  "img": "..."}]}}`. `img` (at most 300 characters, optional) is not stored; it
  is read once, to fetch a portrait.
  - The module checks each `path` against `^[A-Za-z][A-Za-z0-9_.]{0,99}$` and
    rejects the whole request otherwise. It never reads a path the server did
    not send, never runs anything, and keeps only values that are strings (cut
    to 200 characters), finite numbers, booleans or null. The server drops the
    booleans.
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

## Foundry users (#1427, D368)

Wayside Table did not know which Foundry user is which member. Now it does, and
a GM can correct it (D368, Q278 (a)).

**The snapshot** gains the world's users: `users: [{id, name, isGM}]` (the id a
plain alphanumeric Foundry id, the name cut to 100 characters, at most 50),
and each actor gains `owner_ids` (the plain ids of its non-GM owners, in step
with `owners`). Nothing else about a user is sent. The server validates both
again; an event with no `users` (an older module) leaves the stored users alone.

**Data** (migration `d9006a1b2c3d`, revising `c8005a1b2c3d`):
- `foundry_users`: `id`, `campaign_id` and `world_id` (both ON DELETE CASCADE, so
  unpairing drops them), `user_id` text (Foundry's id), `name`, `is_gm`,
  `member_user_id` (FK users, ON DELETE SET NULL), `link_source` (`auto` or `gm`,
  CHECK), `synced_at`; unique `(world_id, user_id)`. A snapshot replaces the
  world's users and keeps each remaining user's link.
- `foundry_actors.owner_ids` jsonb, default `[]`.
- A link is read only while the person is still a member of the campaign.

**Linking** (`relink_users`, run after every snapshot and after a character is
linked or unlinked):
- A non-GM Foundry user who owns an actor linked to a campaign character is the
  member whose character it is. Only a one-to-one tie counts: an actor with
  more than one non-GM owner links none of them, owning characters of two
  members links to nobody, and a member who would get more than one automatic
  Foundry user gets none (a GM says which is theirs; a user a GM linked counts toward that).
- A GM's Foundry user is matched to a GM member by casefolded display name, only
  when exactly one GM member has it.
- `auto` links are recomputed every time, so one that stopped holding is
  cleared. A `gm` link (set with `PUT /api/campaigns/{id}/foundry/users/{user_id}`,
  body `{"member_id": uuid | null}`, GM only) is never touched by a refresh.
  Unlinking clears the link, so the automatic rule may find it again, as for a
  character's link. One member may have several Foundry users.

**A Foundry GM's user never opens a whisper (`is_gm`):** a GM user linked to a
non-GM member (by a GM's choice) may attribute and erase, but `whisper_access`
stays false, and ingest never counts it among a whisper's parties.

**Which links may open a whisper (`foundry_users.whisper_access`).** A link
made from names alone (an automatic character link by name, then an automatic
user link through it; or a GM user matched by name) is good enough to erase a
member's own words and to attribute typed chat, and erasing more of a member's
own words is the safe direction. It must not grant *reading* what others
whispered. So whisper access is true only for a link a GM set, or an automatic
user link, unambiguous, derived entirely through character links whose
`foundry_link_source` is `gm`. It is recomputed with the links.

**HTTP.** `GET .../foundry/actors` gains `users: [{user_id, name, is_gm,
member_id, link_source}]`. `PUT .../foundry/users/{user_id}` is `require_gm`;
404 for a person who is not a member, 422 for a user not in the world now.

**UI.** The GM's "Foundry characters" block lists the Foundry users under
"Foundry users" with the member each is linked to (or "not linked") and
**Change** and **Unlink**, using the same picker as a character's link.

**Never logged:** names and ids; only counts.

**Ambiguous candidates (`foundry_users.erasure_member_user_ids`).** Records every member whose character a Foundry user owns, even when the link is ambiguous. It is used for one thing: counting the lines an erase withheld, and (with the actor) the ones spoken as the member's own character. It never links a user, attributes a line or grants reading, and a user linked to a different member is never a candidate. `member_foundry_user_ids` returns the users linked now (the enqueue-time snapshot); `ambiguous=True` the candidates. See the play record doc, "Erasure".

**A member who leaves** has their Foundry users' member, link source, whisper access and candidacy cleared in the same transaction as the removal.

## A portrait the module sends (#1494)

A world behind a sign-in (a reverse proxy with SSO, Foundry's own access key)
serves its pictures only to a signed-in browser, so the server's fetch of a
portrait (#1428) gets a login page and stores nothing. From module
`5.2.0-rc1` (`foundry_members.PORTRAIT_MODULE_MIN`, compared with the world's
stored `module_version`) the server asks the holder's module instead. Older
modules keep the fetch, unchanged.

- **Who is asked about:** exactly the `portrait_jobs` list (the #1428 rules:
  a GM link always; an automatic link only in a campaign that lets editors add
  pictures and only when the player owns the actor; a page with no picture;
  a path on the paired origin with a picture extension). The same retry key
  and fetch budget apply.
- **server → module (holder only):** `{"type": "request", "name": "portrait",
  "actor": "<id>", "token": "<random>", "url": "<the checked address>",
  "max_bytes": 45000}`. `url` is the address `portrait_url` built and checked,
  and the one recorded as the source. The request is
  remembered in Redis DB 0 at `qb:foundry:portrait-ask:<campaign>:<actor>`
  (page id, the server-built address, the token, the session's token id), TTL
  120 s.
- **module → server:** `{"type": "event", "name": "portrait", "data": {"actor",
  "token", "url", "type": "image/webp", "data": "<base64>"}}` (`url` echoed
  exactly), or
  `{"type": "event", "name": "portrait_unavailable", "data": {"actor",
  "token", "reason"}}` with `reason` one of `not_linked`, `no_image`,
  `off_origin`, `changed`, `not_image`, `unreadable`, `too_large`, `bad_type`.
- **The module** answers only for an actor it listed in its last `actors`
  snapshot, is watching, or that carries Wayside Table's link flag. It reads
  **only the address the server sent**, only while it is still the actor's
  picture (the decoded paths compared; otherwise `changed`, so the stored
  source always names what was read), only with a picture extension (the
  server's list; otherwise `not_image`), only on Foundry's own origin (signed
  in, no redirects). It sends PNG,
  JPEG, WebP or GIF; and keeps the frame under the 64 KiB cap by **downscaling
  and re-encoding to WebP**, never by chunking. A picture it cannot fit in
  45,000 bytes is `too_large`. Chunking was rejected: reassembly would need
  per-socket state on the server that a client could fill, for a picture the
  server re-encodes anyway.
- **Receiving:** only from the holder; only as the answer to a pending request
  (the token compared in constant time, the session's own token id, the
  echoed address equal to the one asked for); only
  while that token still works for the paired world. The base64 must decode to
  at most 45,000 bytes of a declared allowed type. The worker
  (`store_character_portrait`) then requires the actor still linked to that
  page in that campaign and the page still without a picture, and passes the
  bytes through `image_service.stage_picture` (sniffed type, pixel cap, decode
  and re-encode, metadata stripped) and the same claim as a fetched portrait.
- **Marking:** the page's `image_source_url` is the address the server built
  from the paired origin, as for a fetch, so `foundry_sheets._from_foundry`
  still recognises the picture as Foundry's and never sends it back.
- **Never logged:** the address, the bytes or a name; only the outcome and
  the module's reason.
