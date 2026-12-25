# The Foundry connection (v5.0.0, slice 1: Connect)

The build contract for #5 (pair a world) and #6 (connection status). Decisions:
D333–D338, the #143 design note, and the #4 test results (7/7 on Foundry 14.369,
pf2e 8.7.0). Commands, member sync and NPC push (#7, #8, #9, #146) build on this
in later slices; the message shapes they will use are reserved below so this
slice does not have to change for them.

## Pieces

| Piece | Where | Owner of the files |
|---|---|---|
| The module (browser JS, runs in the GM's Foundry world) | `webapp/backend/app/foundry/module/` | module build |
| Serving it (manifest and zip, per server, D334) | `webapp/backend/app/routers/foundry.py` | backend build |
| Pairing, the socket, holder election, status | `webapp/backend/app/routers/foundry.py`, `app/services/foundry_link.py`, `app/models/foundry.py`, one migration | backend build |
| Settings → Foundry (CAMP-16) | `webapp/frontend/` | after the drawing is approved |
| nginx: upgrade headers for the socket | `webapp/frontend/nginx.conf` | backend build |

## Data

One migration, revising the current head.

**`foundry_worlds`**: one per campaign.
- `id` uuid pk; `campaign_id` fk → campaigns, `ON DELETE CASCADE`, **unique**
- `world_id` text (Foundry's `game.world.id`), `world_title` text
- `system_id` text, `system_version` text, `core_version` text, `module_version` text (as last reported)
- `paired_at` timestamptz, `paired_by_user_id` fk → users `ON DELETE SET NULL`
- `last_seen_at` timestamptz null
- Added by later slices: `picture_tag`; `origin` and the administrator's local
  network trust (`local_network_trusted_at`, `_origin`, `_by_id`); the maps
  (`scenes`, and `active_scene`, the one last activated); and the clock
  (`world_time`, `date_label`, `clock_reported_at`)

**`foundry_tokens`**: one per Foundry GM who paired (the test's "token per user").
- `id` uuid pk; `world_id` fk → foundry_worlds `ON DELETE CASCADE`; `campaign_id` fk (denormalised, indexed)
- `token_hash` text **unique**: sha256 hex of the token. The token itself is never stored or logged.
- `foundry_user_id` text, `foundry_user_name` text
- `paired_by_user_id` fk → users `ON DELETE SET NULL` (the Wayside Table GM whose code was used)
- `created_at`, `last_seen_at` null, `revoked_at` null

Unpairing the world deletes the `foundry_worlds` row (tokens cascade). Removing
one GM sets `revoked_at`.

## Pairing codes

- Made by `POST /api/campaigns/{id}/foundry/pairing-code` (`require_gm`).
- 8 characters from `ABCDEFGHJKMNPQRSTUVWXYZ23456789`, shown as `XXXX-XXXX`; the
  module accepts it with or without the dash, any case.
- Redis DB 0, `qb:foundry:pair:<CODE>` → JSON `{campaign_id, user_id}`, TTL 600 s,
  used once (`GETDEL`). A new code for the same campaign does not cancel an older
  one still in its 10 minutes.

## HTTP (Wayside Table's own pages; all errors `{"detail": "..."}`)

`GET /api/campaigns/{id}/foundry` (`require_gm`) → 200:
```json
{
  "world": null | {
    "world_id": "the-amberwake-accord", "world_title": "The Amberwake Accord",
    "system_id": "pf2e", "system_version": "8.7.0", "core_version": "14.369",
    "module_version": "4.8.0", "paired_at": "…", "last_seen_at": "… | null"
  },
  "link": { "state": "connected | not_connected", "holder": null | { "foundry_user_name": "Ryan", "since": "…" }, "standby": 0 },
  "gms": [ { "id": "uuid", "foundry_user_name": "Ryan", "paired_by": { "id": "uuid", "display_name": "…" } | null,
             "created_at": "…", "last_seen_at": "… | null" } ],
  "module": { "manifest_url": "https://<app_url>/api/foundry/module.json", "version": "<APP_VERSION>" },
  "can_unpair": true
}
```
`can_unpair` is true for the campaign owner (D336). `standby` counts other GMs'
connections waiting behind the holder.

`POST /api/campaigns/{id}/foundry/pairing-code` (`require_gm`) → 201
`{"code": "ABCD-EFGH", "expires_at": "…"}`. Rate-limited per user (the existing
limiter): 10 a minute.

`DELETE /api/campaigns/{id}/foundry/gms/{token_id}` → 204. The campaign owner, or
the Wayside Table user whose code paired it. Else 403.

`DELETE /api/campaigns/{id}/foundry` (`require_owner`) → 204. Unpairs the world:
every token goes, and any open socket for the campaign is closed with 4401 within
one heartbeat.

`GET /api/foundry/module.json` (public) → the Foundry manifest, built per request
from `settings.app_url`: `id: "quest-board"`, `version: APP_VERSION`,
`compatibility: {minimum: "14", verified: "14.369", maximum: "14"}`,
`manifest` and `download` as absolute URLs under `app_url`, `esmodules: ["scripts/main.js"]`,
`languages: [{lang: "en", name: "English", path: "lang/en.json"}]`.

`GET /api/foundry/quest-board.zip` (public) → the module directory zipped, with
`module.json` (as above) and a generated `scripts/config.js`:
```js
export const QB = { server: "wss://<host of app_url>/api/foundry/ws", version: "<APP_VERSION>" };
```
`https` → `wss`, `http` → `ws`. Built in memory and cached per process.

## The socket: `wss://<app_url host>/api/foundry/ws`

JSON text frames, at most 64 KiB each (larger: close 1009). The server accepts
any `Origin` and records it; the token is the authentication. The first message
must arrive within 10 s, or the server closes with 4400.

**Pair** (first message, when the GM has no token yet):
```json
{"type": "pair", "code": "ABCD-EFGH",
 "world": {"id": "…", "title": "…", "system_id": "pf2e", "system_version": "8.7.0", "core_version": "14.369"},
 "user": {"id": "…", "name": "Ryan", "role": 4}, "module_version": "4.8.0"}
```
- `role` must be 4 (Gamemaster). Else close 4403 "Only a Gamemaster can connect this world to Wayside Table."
- A wrong, used or expired code: send `{"type":"error","code":"bad_code","message":"That code didn't work. Make a new one in Wayside Table."}` and close 4401.
- The campaign already paired with another world id: `{"type":"error","code":"other_world","message":"This campaign is paired with another world (<title>). Its owner can unpair it in Wayside Table."}`, close 4409.
- Otherwise: create the world row if there is none, create a token for this Foundry user (replacing any earlier unrevoked token of the same `foundry_user_id` in this world), reply `{"type":"paired","token":"<secrets.token_urlsafe(32)>","campaign":{"id":"…","name":"…"}}`, then continue exactly as after a `hello`.

**Hello** (first message, when the GM has a token):
```json
{"type": "hello", "token": "…", "world": {…as above…}, "user": {…as above…}, "module_version": "4.8.0"}
```
- Unknown or revoked token: `{"type":"error","code":"unpaired","message":"This world isn't paired with Wayside Table any more. Pair it again from the campaign's settings."}`, close 4401. The module clears its token.
- `world.id` not the paired world: as `other_world`, close 4409.
- Updates the world row's versions and title, and the token's `foundry_user_name`.

**Holder election** (one holder per campaign across both uvicorn workers):
- Redis DB 0, `qb:foundry:holder:<campaign_id>` → JSON `{conn, token_id, foundry_user_name, since}`, `SET NX EX 30`.
- Won: send `{"type":"holder"}`. Refresh the key every 10 s (compare-and-set on `conn`, Lua).
- Lost: send `{"type":"standby","held_by":"<foundry_user_name>"}`, and try `SET NX` again every 2 s. On winning, send `{"type":"holder"}`.
- A holder's clean close deletes the key with a compare-and-delete, so a standby takes over within 2 s. A crashed holder's key expires within 30 s.
- Standby count: `qb:foundry:standby:<campaign_id>`, a Redis set of `conn` ids, each refreshed on the same 10 s tick, with a 30 s TTL on the set.

**Heartbeat:** every 10 s each connection, holder or standby, re-checks its token
in the database (revoked or deleted: send `unpaired`, close 4401), and every
30 s the server sends `{"type":"ping"}`. The module answers `{"type":"pong"}`.
`last_seen_at` on the token and the world is written at most once a minute. A client that freezes without closing (no FIN or RST) is caught by uvicorn's own WebSocket keepalive (20 s ping, 20 s timeout): the live check on docker-test saw it close `1011` about 29 s after the freeze, and the standby took over. The text ping only keeps proxies from timing the connection out.

**Reserved for later slices** (this slice ignores them and logs their type at
debug level, never their content):
- server → module: `{"type":"command","id":"<uuid>","kind":"create_actor | …","payload":{…}}`
- module → server: `{"type":"result","id":"<uuid>","ok":true,"result":{…}}` and `{"type":"event","name":"scene_activated | updateActor | …","data":{…}}`

Close codes: 4400 protocol, 4401 unpaired or bad code, 4403 not a GM, 4409 other
world, 1009 too big, 1001 server going away.

## The module (`quest-board`)

From the #4 test module, with the two findings applied:
- **GMs only.** Settings are registered with `game.settings.registerMenu(..., {restricted: true})`: one menu, "Wayside Table", opening a small form. A non-GM loads nothing beyond `init`, and never opens a socket.
- **The token** is a `scope: "user"` setting (`config: false`), falling back to `client` if `user` is unavailable, as in the test. The pairing code is never stored: it is typed into the form and sent once.
- **The form** shows the status line, the paired campaign's name, a code field with "Pair", and "Forget this pairing" (clears the token on this user only).
- **A lasting indicator** for GMs: a small dot and word under the players list (the players-list render hook in v14): Connected, Waiting (held by Ryan), Not connected. It is also the status line in the form.
- **A refused code (#1776):** a GM who is already paired and mistypes a new code
  keeps the pairing they have. The 4401 is shown on the form and, 8 seconds
  later, the module goes back to its own token.
- **A refused address (#1776):** a browser on https won't open a plain
  connection. The form says so, and the module doesn't try again.
- **Reconnect:** backoff 1, 2, 4, 8, 16, 30 s (cap), reset after a connection has held for 60 s. No reconnect after 4401, 4403 or 4409 until the GM pairs again.
- **Wording:** every string in `lang/en.json`, reviewed on the Wording Review page before merge.

## Not in this slice

Commands and their queue (D335), member sync (#8), NPC push (#9), document links
(#146), Settings → Foundry UI (waits on the CAMP-16 drawing), and the
foundryvtt.com listing (D334, later).
