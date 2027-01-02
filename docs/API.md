# Wayside Table API reference

All API routes are served under the `/api` prefix (proxied by Nginx to the FastAPI backend). Authentication routes live under `/auth`. Bot routes live under `/api/bot/`. Public routes live under `/public`.

Authentication is via an `HttpOnly` session cookie (`qb_session`) set when someone signs in, with an emailed code or through an OIDC provider. Most `/api/*` endpoints require this cookie. These don't:

- Bot endpoints (`/api/bot/*`) require an `X-Bot-Key` header instead.
- A shared screen (`GET /api/screens/me`) sends an `X-Screen-Token` header. `POST /api/screens` needs no credential. See [Shared screens](#shared-screens).
- Public routes: `/public/*`, `/api/invites/*`, `/api/email/*`, the calendar feed, `/api/meta`, `/health` and `/ready`.

Each section names the dependency that guards a route: `get_current_user` (any signed-in user), `require_campaign_member`, `require_gm`, `require_owner`, `require_admin`, or `require_bot_auth`. A route that lists none needs a signed-in user.

Some routes answer `429` when they are asked too often, with a `Retry-After` header in seconds. A section says so where the limit is its own. These are counted for each person, over all the routes of the kind (`app/auth/limits.py`):

| What | At most |
|---|---|
| Sending a picture, a map, a file or a character export | 60 a minute, 1,000 an hour |
| Getting a picture from another site | 30 a minute, 300 an hour |
| Asking for something written by AI, a generator, or a recording to be processed again | 60 a minute, 600 an hour |
| Searching a campaign or for a person | 120 a minute |

---

## Table of Contents

- [Authentication](#authentication)
- [Pagination](#pagination)
- [Users](#users)
- [Notifications](#notifications)
- [The add-on's pages](#the-add-ons-pages)
- [Platform links](#platform-links)
- [Campaigns](#campaigns)
- [Campaign members](#campaign-members)
- [Availability](#availability)
- [Sessions](#sessions)
- [Recurring series](#recurring-series)
- [Session notes](#session-notes)
- [Session shelf](#session-shelf)
- [Scenes](#scenes)
- [Discussions](#discussions)
- [Prep sheets](#prep-sheets)
- [Planning](#planning)
- [Table rules & safety](#table-rules--safety)
- [Attendance](#attendance)
- [RSVP](#rsvp)
- [Time slots](#time-slots)
- [Votes](#votes)
- [Milestones](#milestones)
- [Pages](#pages)
- [Recording](#recording)
- [Room recording](#room-recording)
- [Shared screens](#shared-screens)
- [Turns](#turns)
- [Handout printing](#handout-printing)
- [The in-world calendar](#the-in-world-calendar)
- [Calendar](#calendar)
- [Party ledger](#party-ledger)
- [Parties](#parties)
- [Reputation and downtime](#reputation-and-downtime)
- [Maps and atlases](#maps-and-atlases)
- [Character sheets](#character-sheets)
- [Stored files](#stored-files)
- [Setup](#setup)
- [Admin](#admin)
- [Content packs](#content-packs)
- [Rightsholder notices](#rightsholder-notices)
- [Foundry](#foundry)
- [Bot API](#bot-api)
- [Public site](#public-site)
- [Email links](#email-links)
- [Health](#health)
- [Error responses](#error-responses)

---

## Pagination

List endpoints accept optional `limit` and `offset` query parameters and return
the total number of matching rows in the **`X-Total-Count`** response header. The
response body is always a plain JSON array; pagination adds a header only, so
existing clients that ignore it keep working unchanged.

| Parameter | Type | Default | Notes |
|-----------|------|---------|-------|
| `limit`   | integer | `200` | Maximum items to return. Values above `500` are **clamped** to `500` (not rejected). Must be ≥ 1. |
| `offset`  | integer | `0`   | Number of items to skip. Must be ≥ 0. |

- Invalid values (negative, zero `limit`, or non-integer) return **`422 Unprocessable Entity`**.
- Every paginated query uses a stable `ORDER BY` with a unique tiebreaker, so
  pages never overlap or shuffle between requests.
- With no query parameters, behavior matches the pre-pagination API for result
  sets of 200 rows or fewer (the default `limit` is 200).

**Example**

```
GET /api/campaigns/{campaign_id}/sessions?limit=50&offset=100

200 OK
X-Total-Count: 237
[ { … }, { … }, … ]   // up to 50 items
```

To page through a list, request successive `offset` values (`0`, `limit`,
`2 × limit`, …) until `offset + items_returned >= X-Total-Count`.

**Paginated endpoints:** `GET /api/campaigns/{id}/sessions`,
`GET /api/campaigns/{id}/members`,
`GET /api/campaigns/{id}/lore`, `GET /api/campaigns/{id}/lore/proposals`,
`GET /api/campaigns/{id}/planning/arcs`,
`GET /api/sessions/{id}/votes`, and `GET /api/bot/sessions/upcoming`.

> Note: on `GET /api/campaigns/{id}/lore`, the `?search=` filter is applied in
> the application layer (it spans structured fields and aliases), so
> `X-Total-Count` reflects the post-filter total and pagination slices that
> filtered result set. The filtered set is ordered before it is sliced; see
> [Search order](#search-order): so the page a query names is on the first
> page whatever `limit` is.

### Search order

Every search a person types into answers in the same order (#1020), written
once in `app/services/search_rank.py`:

1. the name **is** the query;
2. the name starts with it;
3. a word in the name starts with it;
4. an alias is the query, starts with it, or has a word that starts with it,
   in that order;
5. everything else: a match in the text, the summary or the facts.

Inside a tier the rows keep the order that search had before: the wiki's kind
then title, a session's date, the rules' full-text rank. Case, accents and
extra spaces are ignored on both sides (`odile marsh` is `Odilé  Marsh`).

It applies to `GET /api/campaigns/{id}/lore?search=`, to every kind of
[`search-all`](#get-apicampaignscampaign_idsearch-all) and to
[`GET /api/game-systems/{system_key}/reference`](#get-apigame-systemssystem_keyreference),
and it is applied **before** any limit, cap or page.

"The name" is the one the reader knows. An unidentified item is matched and
ranked by what the party calls it for a player, and by its true name only for
a GM; its aliases are a GM's too. A page the reader may not see isn't in the
results, and nothing about the order or the counts says it matched.

---

## Authentication

People sign in with an emailed code, through an identity provider, or either (`SIGN_IN`, #1148). See [INTEGRATIONS.md](INTEGRATIONS.md#signing-in).

### `GET /auth/ways`

How people sign in to this server. Needs no session.

**Response `200`:**
```json
{"email": true, "provider": true, "provider_name": "Amberwake ID", "passkeys": true, "terms_url": null, "privacy_url": null}
```

`terms_url` and `privacy_url` are this server's own, from Admin → About this server, or `null`.

`provider_name` is `OIDC_NAME`, or empty. `passkeys` is `true` on a server that emails codes and whose `APP_URL` has a name, not an IP address.

---

### `POST /auth/code`

Emails a sign-in code, and marks this browser as the one that can use it (`qb_code`, an HTTP-only cookie on `/auth` that lasts 10 minutes). A new code replaces this browser's last one. The answer is the same whether or not the address has an account.

**Rate limit:** 10 requests/minute per IP. Codes have limits of their own: 3 in 15 minutes and 10 a day to one address, 20 an hour from one IP, and `sign_in_codes_an_hour` from the whole server.

**Request body:** `email`; optional `next` and `invite_code`, as for `GET /auth/login`.

**Response `200`:** `{"email": "priya@example.com", "in_log": false}`. `in_log` is `true` when this would be the server's first account and it has no mail server: the code is in the backend's log.

**Errors:** `400` the address isn't complete; `404` this server doesn't email codes; `429` too many codes, with `Retry-After`; `502` the email couldn't be sent; `503` Redis can't be reached.

---

### `POST /auth/code/check`

**Rate limit:** 20 requests/minute per IP.

**Request body:** `{"code": "4821 7703"}`. Spaces don't matter.

**Response `200`:** `{"state": "...", "redirect": null, "offer_passkey": false}`. The code is used up. `offer_passkey` is `true` with `signed_in` until the person has been offered a passkey once.

| `state` | Meaning |
|---------|---------|
| `signed_in` | The `qb_session` cookie is set. `redirect` is where to go, by the rules of `GET /auth/callback` |
| `name` | No account has this address. `POST /auth/code/account` makes one, within 10 minutes |
| `invite` | The same, and this server needs an invite for a new account |
| `paused` | The same, and an administrator has paused new accounts (#1152). A campaign's invite link still lets its reader in |
| `provider` | An account shows this address, but is signed in to through the identity provider. The two are never joined |

**Errors:** `400` the code is wrong (5 tries in all); `404`; `410` it has expired, or its tries are used up; `503`.

---

### `POST /auth/code/account`

Makes the account for the address this browser has just confirmed, and signs in. A campaign invite in `next` is redeemed in the same transaction.

**Rate limit:** 10 requests/minute per IP.

**Request body:** `{"name": "Priya"}`, at most 100 characters.

**Response `200`:** as `POST /auth/code/check`, with `signed_in`.

**Errors:** `400` no name, or one that is too long; `403` the invite no longer admits anyone; `404`; `409` the address has an account by now; `410` the 10 minutes are up; `503`.

---

### `GET /auth/address`

How the signed-in user signs in.

**Response `200`:**
```json
{
  "email": "priya@example.com",
  "confirmed_at": "2026-12-27T18:00:00Z",
  "provider": false,
  "provider_used_at": null,
  "by_provider": false,
  "restorable": true
}
```

---

### `POST /auth/address/code`, `POST /auth/address`

Sign in with another address from now on, or add a first one. `POST /auth/address/code` with `{"email": "..."}` sends it a code, as `POST /auth/code` does (same limits, same answer and errors). `POST /auth/address` with `{"code": "..."}` uses it, and answers what `GET /auth/address` does. The old address is emailed a link that restores it for 7 days, if it was the account's for at least 24 hours (`restorable`) and this session didn't confirm with the identity provider (`by_provider`). With the provider, replacing an address takes the account back: earlier restore links stop working, the passkeys are removed, and every other device is signed out.

The first needs a [recent code](#a-recent-code). A code asked for here can't sign anyone in, and only the person who asked can use it.

**Errors:** as `POST /auth/code/check`, and `409` when another account signs in with the address.

---

### `POST /auth/address/restore`

The link in that email. Needs no session. **Request body:** `{"token": "..."}`. Puts the old address back, signs out every device and removes the passkeys. Links sent after this one stop working. With `?look=true` it changes nothing.

**Response `200`:** `{"email": "..."}`, the address it puts back. **Errors:** `409` another account signs in with it now; `410` the link has run out, or an administrator has set the address since.

---

### Passkeys

On a server without them, every one of these answers `404`. Each use starts with options for the browser's `navigator.credentials`, which set `qb_passkey` (an HTTP-only cookie on `/auth`) and work once, for 10 minutes, in that browser. The device must check who the person is (`userVerification: "required"`). `credential` below is what the browser made, in the form its `toJSON()` gives.

| Endpoint | |
|---|---|
| `GET /auth/passkeys` | The signed-in user's: `[{"id", "name", "created_at", "last_used_at"}]` |
| `POST /auth/passkeys/options` | To make one. Needs a [recent code](#a-recent-code). `409` at 20 |
| `POST /auth/passkeys` | `{"credential", "name"}`. `201` with the passkey. The account's addresses are told. `400` it can't be used, or the name is empty or over 60 characters |
| `PATCH /auth/passkeys/{id}` | `{"name"}` |
| `DELETE /auth/passkeys/{id}` | `204`. Needs a [recent code](#a-recent-code) |
| `POST /auth/passkeys/offered` | `204`. The person has seen the offer made after signing in |
| `POST /auth/passkey/options` | To sign in. Needs no session |
| `POST /auth/passkey/check` | `{"credential", "next"}`. Signs in and answers as `POST /auth/code/check` does. `400` for every refusal |
| `POST /auth/confirm/passkey/options`, `POST /auth/confirm/passkey` | To confirm who the signed-in user is. `{"credential"}` answers `204` |

---

### A recent code

These need a code or a passkey used in this browser in the last 10 minutes: `POST /auth/address/code`, `POST /auth/passkeys/options`, `DELETE /auth/passkeys/{id}`, `DELETE /api/me`, `POST /api/campaigns/{id}/ownership/offer`, `POST /api/admin/server-owner/offers`, `PUT /api/admin/users/{id}/sign-in-address`, `PATCH /api/admin/users/{id}/admin`, `DELETE /api/admin/users/{id}`, `PUT /api/admin/campaigns/{id}/owner`, and `PUT /api/admin/settings/notifications` when it changes the mail server. Whoever confirms gets `qb_proof`, an HTTP-only cookie that lasts 10 minutes and goes with their session, so a copy of the session alone isn't enough. Without one they answer `403` with `{"detail": "...", "confirm": true, "ways": ["code"], "provider_name": "..."}`. Signing in with either counts. `ways` lists `passkey` and `code` as the account has them. When `ways` has `provider` too, so does `GET /auth/login?again=true`, which has the identity provider check who it is again. The provider's ID token must then have an `auth_time`. Someone with neither an address nor a passkey isn't asked, except by the first two (to add an address or a passkey), where `ways` is `["provider"]`. Nor is anyone on a server that doesn't email codes.

- `POST /auth/confirm/code` emails a code to the user's own address (as `POST /auth/code`; `409` if there is none).
- `POST /auth/confirm` with `{"code": "..."}` answers `204`. Then send the refused request again. For a passkey, see [above](#passkeys).

---

### `POST /auth/sign-out-everywhere`

Ends every session of the signed-in user, this one too. **Response `200`:** `{"redirect": "<APP_URL>/login"}`.

---

### `GET /auth/login`

Initiates the OIDC PKCE authorization flow. Redirects the browser to the identity provider. On a server without one, redirects to `{APP_URL}/login` with `next` and `invite_code`.

**Rate limit:** 10 requests/minute per IP.

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `invite_code` | string | No | The instance `INVITE_CODE`, if set. Admits a first-time user by itself. Not needed when `next` is a campaign invite link that can still be redeemed (#643). |
| `next` | string | No | Path to redirect to after login. Allowlisted, not merely same-origin checked: either a path starting with `/auth/` (the Discord linking flow, returning to `/auth/link?token=…`) or exactly `/join/<code>` (the invite link, returning to the acceptance page). Anything else is dropped and login falls back to `/dashboard`. For a `/join/<code>` next, the code is also kept in the OIDC state, because with `INVITE_CODE` set it is what admits a new user. A code anywhere else (a query string, a refused `next`) is ignored. |

**Response:** `302 Redirect` to the provider's authorization endpoint. Also sets `qb_sign_in`, an HTTP-only cookie on `/auth` that lasts ten minutes and marks the browser that started this sign-in.

---

### `GET /auth/callback`

Handles the redirect from the OIDC provider after successful authentication.

**Rate limit:** 10 requests/minute per IP.

**Query parameters:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `code` | string | Authorization code from the provider. Missing when the provider refused |
| `state` | string | CSRF state token |
| `error` | string | The provider's reason for sending the person back without signing them in, such as `access_denied` |

The provider has to answer the token exchange with an ID token: it names the person. Its signature, issuer, audience, expiry and nonce (sent by `/auth/login`) are checked. When none of the provider's kept keys matches the signature, the keys are fetched again once. A profile answer whose `sub` differs from the ID token's is refused.

**Response:** `302 Redirect` with the `qb_session` cookie set, to:
- `/campaigns/<id>` for a new user admitted by a campaign invite, which the callback redeems in the same transaction that creates the account;
- `/join/<code>?requested=1` for the same, when the campaign needs the GM's approval (the account exists; the membership doesn't yet);
- otherwise `next` (if provided and valid) or `/dashboard`.

**Registration gate (#643).** When `INVITE_CODE` is set, a first-time user is created only if the `invite_code` passed to login matches it, or the `/join/<code>` they followed is a campaign invite that can be redeemed right now. A refused sign-up creates no `users` row. Existing users are never gated.

**Errors.** Handled failures are a `302 Redirect` to `{APP_URL}/auth-error?message=…`, not a 4xx status; the browser is mid-redirect from the identity provider and has nowhere to show a JSON body. That includes an invalid or expired `state`, a browser other than the one that started the sign-in (its `qb_sign_in` cookie is missing or different), a sign-in canceled or refused at the provider ("You weren’t signed in…"), a provider that can't be reached, a failed token exchange, a missing or invalid ID token, a failed profile fetch, and the registration gate: "Signing up to this Wayside Table needs an invite…" when nothing admits a new user, and "That invite link is no longer valid…" when the invite they followed is revoked, expired, used up, or its campaign is archived or deleted.

---

### `POST /auth/logout`

Deletes the server-side session and clears the cookie. A POST since #1163: a GET that signs you out is one any link, image or prefetch can follow. The session cookie is `SameSite=Lax`, so a cross-site POST arrives without it and ends nothing. Works with no session (idempotent).

**Rate limit:** 10 requests/minute per IP.

**Response:** `200` with `{"redirect": "<APP_URL>/login"}` and the cookie deleted. The frontend navigates there.

### `GET /auth/logout`

Ends nothing (#1163). Answers `302 Redirect` to `<APP_URL>/`, so an old bookmark or a cached link lands on the app rather than an error.

---

### `GET /auth/link`

Asks the signed-in user to confirm linking a Discord account, in the flow the bot starts. The page names the Discord account behind the one-time token (generated by the bot and stored via `POST /api/bot/linking-tokens`) and the Wayside Table account it would be linked to, and says so when it would replace another Discord account. Nothing changes until the user presses the button, which sends `POST /auth/link`.

If the user is **not logged in**, they are redirected to `/auth/login?next=/auth/link?token=<token>` (or to `{APP_URL}/login` with the same `next`, on a server that emails codes) and returned here automatically after authenticating.

**Rate limit:** 10 requests/minute per IP.

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `token` | string | Yes | One-time linking token generated by the Discord bot |

**Response:** `200` with the page, or `303 Redirect` to sign in if not authenticated.

Two outcomes render a small self-contained HTML page instead, because a browser opened this and `{"detail": "..."}` isn't an answer a player can act on (#392):

| Status | Page | Says |
|--------|------|------|
| `400` | Link expired | The token was already used or its ten minutes ran out; run `/link` again in Discord |
| `409` | Already linked | This Discord account belongs to another Wayside Table account; sign in as that account, run `/unlink`, then try again |

Both outcomes are also recorded for the bot, so its poller reports the right one (see `GET /api/bot/link-status/{token}`) rather than waiting out the window and calling every failure an expiry.

**Error responses:**
- `400`: Token missing, expired (10-minute TTL), or already used
- `409`: The Discord ID in the token is already linked to a different Wayside Table account

---

### `POST /auth/link`

Uses the one-time token: links its Discord ID to the signed-in user, in place of any Discord account they had linked. Sent by the page above as a form (`application/x-www-form-urlencoded`) with one field, `token`.

**Rate limit:** 10 requests/minute per IP.

**Response:** `303 Redirect` to `{APP_URL}/profile?linked=discord`, or to `/auth/login` if not authenticated (the token isn't used). The `400` and `409` pages are the same as for `GET /auth/link`.

---

## Users

### `GET /api/me`

Returns the authenticated user's profile.

**Response `200`:**
```json
{
  "id": "uuid",
  "display_name": "string",
  "display_name_override": "string | null",
  "effective_display_name": "string",
  "email": "string | null",
  "avatar_url": "string | null",
  "pronouns": "string | null",
  "timezone": "string | null",
  "is_admin": false,
  "is_server_owner": false,
  "recap_email_opt_in": false,
  "calendar_invite_opt_in": false,
  "last_login_at": "datetime | null",
  "created_at": "datetime"
}
```

`is_server_owner` (D68, IS-397) is `true` for at most one account on the whole
instance; narrower than `is_admin`. See "The server's own owner" under Admin.

`pronouns` is free text of at most 40 characters, or `null` for "not said"
(#653). It is shown wherever the person is named.

`calendar_invite_opt_in` controls whether the user additionally receives an
emailed iCalendar (iTIP) invite when a session is confirmed, rescheduled, or
canceled (#189); independent of the subscribable feed below.

`recap_email_opt_in` is the `(sessions, email)` cell of the notification grid
under its older name (#655). It is still read and written here for the Profile
page; `PATCH` writes both, so the two can never disagree.

---

### `PATCH /api/me`

Updates the current user's profile. Only provided fields are changed.

**Request body:**
```json
{
  "display_name_override": "string | null",
  "pronouns": "string | null",
  "timezone": "string | null",
  "recap_email_opt_in": "boolean | null",
  "calendar_invite_opt_in": "boolean | null"
}
```

`pronouns` longer than 40 characters is rejected with `422`; the column has a
CHECK to match.

**Response `200`:** Updated `UserResponse`.

---

### `DELETE /api/me` and `DELETE /api/admin/users/{user_id}`

Deletes an account (#117): personal data is removed and authored history is
reassigned to the reserved "Deleted user". The admin route runs the same
cascade on someone else's account.

Refused while the user **owns** any campaign, trashed ones included (#644):
ownership has to move first, by transfer or by
`PUT /api/admin/campaigns/{id}/owner`. On `DELETE /api/me` they can go with the
account instead (#1872): `?delete_campaign=<id>`, repeated for each. Every
campaign they own has to be named. Each moves to the trash, owned by "Deleted
user". An administrator can give it to one of its members with the same `PUT`, and
the new owner can restore it. Before #644 the block was being a
campaign's *only GM*; that no longer blocks, and the campaign is left
with no GM. Also refused while the user is the only administrator (#835), or
is the server's owner (D68): the owner has to hand the server on first (see
"The server's own owner" below), whether or not another administrator exists.
And refused while a campaign import the user started is waiting or being read
(#1054): it is making a campaign they will own, and it ends within the hour.

**Response `204 No Content`**

**Error responses:**
- `409`: The user owns campaigns. Body:
  ```json
  {
    "detail": "You own one or more campaigns. Transfer ownership of each to another member first.",
    "campaigns": [{ "id": "uuid", "name": "string", "other_members": 4, "in_trash": false }],
    "trash_days": 30
  }
  ```
  `campaigns` lists all of them, also those that were named.
- `409`: The user is the only administrator, is the server's owner, or has
  an import in progress (`"This account has a campaign import in progress.
  Wait for it to finish before deleting the account."`). Body:
  `{ "detail": "string" }`

---

### `GET /api/me/attention`

Everything waiting on the signed-in user, across every campaign they
belong to (#368). One aggregate rather than a call per campaign per kind; the
dashboard has to know whether *anything* is pending before it can decide to
render a section at all.

Archived and trashed campaigns contribute nothing.

**Response `200`:**
```json
{
  "items": [
    {
      "kind": "in_progress | vote | rsvp | approve_transcript | wiki_suggestions | question_for_you | question_for_party | rumours_to_decide | questions_waiting | server_owner_offer | archive_one_shot",
      "campaign_id": "uuid | null",
      "campaign_name": "string | null",
      "session_id": "uuid | null",
      "title": "string",
      "href": "/sessions/{id}",
      "count": "integer | null",
      "when": "datetime | null"
    }
  ]
}
```

| Kind | Who sees it | Meaning | `when` |
|------|-------------|---------|--------|
| `in_progress` | any member | A session is being played right now | session time |
| `vote` | any member | A vote-mode proposed session this user hasn't voted on | earliest proposed slot |
| `rsvp` | any member | A confirmed session in the next 14 days with no RSVP from this user | session time |
| `approve_transcript` | GM only | A summary awaiting sign-off (`content_approved_at` null) whose audio is `ready`, or `trashed` and still in the trash (a retention mode can move the audio to the trash) before the GM has looked | when the transcript landed |
| `wiki_suggestions` | GM only | Pending suggested wiki updates, one row per campaign with a `count` | null |
| `question_for_you` | a player | A GM's open question chosen for them (by name or by character), that they haven't posted in; `title` is the question, `href` the thread (IS-152) | when it was asked |
| `question_for_party` | a player | The same, for a question to the table or the party | when it was asked |
| `rumours_to_decide` | GM only | Rumors not yet confirmed or denied, one row per campaign with a `count`; `href` the board filtered to them | null |
| `questions_waiting` | GM only | Players' open questions no GM has posted in, one row per campaign with a `count` | null |
| `server_owner_offer` | the offer's recipient | D68/D141: the server itself has been offered to this administrator; `href` is `/admin`, where the index draws the accept/decline banner | null |
| `archive_one_shot` | GM only | A one-shot has been played and its campaign isn't archived; `href` is the campaign's Archive settings | null |

`title` is the *subject* (a session title, or the campaign name for
`wiki_suggestions`), not a rendered sentence; the per-kind label is the
client's, so that the app keeps one name per concept (#379).

`campaign_id`/`campaign_name` are `null` only for `server_owner_offer`: every
other kind is a campaign's own. It isn't scoped by campaign membership, so it
can appear even for an administrator in no campaigns at all.

`href` is a client-side route, not an absolute URL.

An empty `items` is the ordinary answer, not an error.

---

### `GET /api/me/home`

Everything Home draws about the signed-in person's campaigns (#727, HOME-1 and
HOME-4): a card per active campaign, the archived ones, and the trash. A read
model shaped to the page rather than to the tables.

It replaces `GET /api/campaigns` + one
[`GET /api/campaigns/{id}/next-session`](#get-apicampaignscampaign_idnext-session)
per campaign + `GET /api/campaigns/trash/mine`; N+2 round trips that still
couldn't say "being played now" or "voting on a time", because next-session
only ever answers about confirmed sessions.

**Response `200`:**
```json
{
  "campaigns": [
    {
      "id": "uuid",
      "name": "string",
      "game_system": "string | null",
      "rules_linked": "boolean",
      "member_count": "integer",
      "my_role": "gm | player",
      "is_one_shot": "boolean",
      "created_at": "datetime",
      "this_week": {
        "session_id": "uuid",
        "title": "string | null",
        "status": "proposed | confirmed | in_progress",
        "confirmed_time": "datetime | null",
        "timezone": "string | null",
        "live": "boolean",
        "vote": { "options": "integer", "closes_at": "datetime | null" }
      },
      "last_time": {
        "session_id": "uuid",
        "title": "string | null",
        "recap_line": "string | null"
      }
    }
  ],
  "archived": [
    {
      "id": "uuid",
      "name": "string",
      "game_system": "string | null",
      "member_count": "integer",
      "my_role": "gm | player",
      "archived_at": "datetime | null",
      "can_unarchive": "boolean"
    }
  ],
  "bin": [
    {
      "id": "uuid",
      "name": "string",
      "deleted_at": "datetime | null",
      "purge_at": "datetime | null",
      "can_restore": "boolean",
      "owner_name": "string | null"
    }
  ]
}
```

Three empty lists is the ordinary answer for somebody who has signed up,
and isn't an error.

**Membership is the whole of the permission.** Every list is scoped to the
campaigns the caller belongs to; nothing here is GM-only. The trash is listed to
every member who was in a trashed campaign, not only to its owner (a player
whose campaign vanished is owed the name of the person who can bring it back)
and `can_restore` is true only for the owner, which
[`POST /api/campaigns/{id}/undelete`](#archive-un-archive-and-the-trash)
enforces again.

`campaigns` holds the active ones only: an archived campaign is in `archived`
and none of its sessions is looked at (#479). `can_unarchive` is the owner's,
matching [`POST /api/campaigns/{id}/restore`](#archive-un-archive-and-the-trash),
so the fold draws Un-archive only where it can work rather than where it would
answer `403`. An instance admin may also un-archive and isn't counted here.

`this_week` is **one** session chosen by priority, not a list:

| Priority | Chosen when | `live` | `vote` |
|---|---|---|---|
| 1 | a session is `in_progress` | `true` | null |
| 2 | the soonest `confirmed` session still ahead of now | `false` | null |
| 3 | the oldest open vote (`proposed` + `scheduling_mode = vote`) | `false` | set |
| — | none of those | — | `this_week` is null |

`timezone` is the *campaign's*, not the reader's: the card says "Mon 22 Sep,
8:00 PM CDT" because that is the night the table agreed, and a player
traveling should still read the same one.

`vote.closes_at` is when this vote closes by itself: the campaign's
`vote_auto_close_hours` measured from when the vote opened, settled then, so
changing the setting counts from the next vote on. When it passes, the time
still to come that most people can make is confirmed (the earliest on a tie).
It is null when the campaign
doesn't auto-close (the default), and once that time has passed: a vote still
open then had nobody free at any time still to come, so it stays open and its
GMs are told (`vote_undecided`, D405).

`last_time` is the most recent `completed` session, with `recap_line` set to
the **first sentence** of its summary, or null when it has none ("No recap
yet"). The summary is read ungated, exactly as
[`GET /api/sessions/{id}`](#get-apisessionssession_id) already returns it to
every member: showing a player the first line of a recap whose whole text is
one click away would be an odd place to draw a line.

---

### `GET /api/me/star-wish`

The one session Home should ask the signed-in person about, or nothing (#727,
IS-213). *"Session 13, last night: one star, one wish? A line each, for Dana.
Not required, and gone from here tomorrow either way."*

**Response `200`:**
```json
{
  "prompt": {
    "session_id": "uuid",
    "session_title": "string | null",
    "campaign_id": "uuid",
    "campaign_name": "string",
    "gm_name": "string | null",
    "completed_at": "datetime"
  }
}
```

`prompt` is `null` whenever there is nothing to ask, which is the ordinary
answer; Home renders nothing at all rather than an empty card. At most one
prompt is ever returned. A session qualifies when **all** of these hold:

| Condition | Why |
|-----------|-----|
| `status = completed` | It has to have happened |
| Held within the last **36 hours** | "Gone from here tomorrow either way" |
| The person is a member of the campaign | |
| The person is **not** a GM of it | A GM is asked nothing about their own session |
| The campaign is neither archived nor trashed | A group that has stopped playing stops being prompted |
| No `session_feedback` row from this person | Asked once (IS-216); an answer *or* a decline ends it |

"Held" is `end_time`, falling back to `confirmed_time`. There is no
`completed_at` column and this is deliberately not `updated_at`: any unrelated
edit moves that, so a GM fixing a typo a fortnight later would re-open a window
that had closed. A played session with no time at all is therefore never
asked about.

Newest first, so a group that played twice in a day is asked about the one they
have finished. `gm_name` is the longest-standing GM, and `null` for a
campaign with no GM (#644), never the owner, who may not have run anything.

The prompt is never re-raised and has no notification kind: nothing chases it.
Answering it is [`POST /api/sessions/{id}/feedback`](#post-apisessionssession_idfeedback).

### `GET /api/settings/instance`

Returns instance switches any signed-in user may know about. The campaign settings page uses it to know whether bringing your own AI providers is allowed here, rather than guessing from a `403`.

**Auth:** `get_current_user`.

**Response `200`:**
```json
{ "allow_campaign_ai_overrides": true }
```

---


---

## Notifications

The bell (#655). Not the same thing as `GET /api/me/attention`, and the two are
not merged: *attention* is what is still waiting on you and goes away when you
deal with it; a *notification* is the record that something happened and stays
whether or not you act on it.

Every sentence is built **at read time, for the person asking**, against their
permissions as they are now. A notification about a session in a campaign they
have since left reads `"No longer available"` with `unavailable: true` and a
null `href`; nothing of the subject leaks. The store holds a reference to the
subject, never rendered text.

### `GET /api/me/notifications`

A page of the caller's notifications, newest first.

| Parameter | Type | Default | Meaning |
|---|---|---|---|
| `limit` | integer 1–50 | 20 | How many rows |
| `before` | ISO datetime | — | Return rows older than this (keyset paging) |

**Response `200`:**
```json
{
  "items": [
    {
      "id": "uuid",
      "kind": "session_scheduled | session_confirmed | session_cancelled | vote_opened | rsvp_requested | transcript_ready | transcript_failed | summary_ready | wiki_suggestions | member_joined | ownership_offer | ownership_answered | calendar_invite | safety_waiting | thread_started | thread_reply | rumour_decided | thread_widened | session_reminder | session_at_risk | audio_deletion_pending | level_waiting | erasure_finished | erasure_incomplete | vote_undecided | server_filling_up | added_to_campaign",
      "what": "A transcript to review · The Amberwake Accord",
      "meta": "The Amberwake Accord · 2 hours ago",
      "href": "/sessions/{id}",
      "unread": true,
      "unavailable": false,
      "created_at": "datetime",
      "campaign_id": "uuid | null"
    }
  ],
  "unread": 3,
  "next_before": "datetime | null"
}
```

`unread` is the badge number for the whole account, not the count in `items`.
It leaves out rows in muted campaigns and rows in campaigns the caller has left
or that have been trashed, so the badge can always be got back to zero.

`next_before` is `null` on the last page. Paging is by `created_at` rather than
an offset, because the list grows at the head while somebody is reading it.

`href` is a client-side route, not an absolute URL. Times are ISO 8601 UTC; the
relative time in `meta` may be re-rendered by the client from `created_at`.

---

### `GET /api/me/notifications/unread`

Just the badge number. Polled by the shell while the tab is visible.

**Response `200`:** `{ "unread": 3 }`

---

### `POST /api/me/notifications/{id}/read`

Marks one row read. Idempotent. **Response `204`.** `404` for a row belonging to
somebody else.

### `POST /api/me/notifications/read-all`

**Response `200`:** `{ "marked": 7 }`: every unread row, including ones the
badge doesn't count.

---

### `GET /api/me/notification-settings`

**Response `200`:**
```json
{
  "categories": ["sessions", "recaps", "discussions", "wiki", "gm_tasks"],
  "channels": [
    { "id": "email", "available": true, "why": null, "warning": null, "warning_kind": null, "warning_at": null },
    { "id": "discord_dm", "available": false, "why": "Link your Discord under Connected accounts", "warning": null, "warning_kind": null, "warning_at": null }
  ],
  "grid": {
    "sessions": { "email": true, "discord_dm": false },
    "recaps": { "email": true, "discord_dm": false },
    "discussions": { "email": false, "discord_dm": false },
    "wiki": { "email": false, "discord_dm": false },
    "gm_tasks": { "email": false, "discord_dm": false }
  },
  "calendar_invites": { "email": false },
  "mutes": [{ "campaign_id": "uuid", "campaign_name": "string", "muted_at": "datetime" }]
}
```

Kind → category: **sessions** = `session_*`, `vote_opened`, `rsvp_requested`,
`calendar_invite`, `ai_turned_on`, `ai_turned_off`, `added_to_campaign`; **recaps** = `summary_ready`; **wiki** = `wiki_suggestions`;
**gm_tasks** = `transcript_ready`, `transcript_failed`, `member_joined`,
`ownership_*`, `safety_waiting`, `vote_undecided`; **discussions** = `thread_started`,
`thread_reply`, `rumour_decided`, `thread_widened` (the settings row's "new
threads, replies to you, and questions for you").

The discussion kinds (#654, lane 7) are about a thread (`subject_type:
"discussion_thread"`) or a post (`"discussion_post"`), and each is rendered
through the thread's audience and the post's: a row about something the reader
can no longer see (narrowed, deleted, a note not for them) reads "No longer
available". Who hears (T5(a)):

| Kind | To | Sentence |
|---|---|---|
| `thread_started` | everyone who can see the new thread | "Priya asked you something: …" (a player's question to the GMs), "A question for you from Dana: …" (a GM's question chosen for the reader), "Dana asked a question: …", "Tomás started a thread: …", "Marcus posted a rumor: …" |
| `thread_reply` | the thread's followers who can see that post | "Dana replied to Did anyone keep the brass split-key?" (`href` ends `#post-{id}`) |
| `rumour_decided` | the rumor's followers | "Confirmed: …" / "Denied: …"; unavailable once the verdict is taken back |
| `thread_widened` | the one who started it, when a GM lets more people see it | "More people can see … now" |

Followers are the explicit Follows plus, by default, the starter, everyone who
has posted and the GMs, less explicit Unfollows. Nobody is told of their own
action. Email and Discord DM follow the grid, whose Discussions row is off by
default.

`safety_waiting` (#121) is "Something is waiting in Table rules & safety",
about the campaign (`subject_type: "campaign"`), to every GM of it and nobody
else. It carries nothing of what was sent or who sent it; see
[Table rules & safety](#table-rules--safety). A GM with an unread one isn't
sent another, and every GM's unread row is marked read once the queue is empty.

`transcript_failed` (D96) is a recording that couldn't be transcribed or
summarized, or never got a turn on the transcriber. It goes to the campaign's
GMs only. Until D96 it was a notice in the campaign's Discord channel.

`recaps` is the post-session write-up on its own row (D48, #727). It was inside
`sessions` until migration `b8c9d0e1f2a3`, which moved every
`(sessions, email)` row into it; every such row was the carried-over
`recap_email_opt_in` and nothing else, so nobody's mail changed.

In-app isn't a channel and has no column: writing the row isn't optional. Only
what leaves the instance is configurable.

Every cell is returned with its default resolved. The default is off, except
`(recaps, email)`, whose default is the older `users.recap_email_opt_in`, so
an instance upgrading to #655 keeps mailing exactly the people it mailed before.

`available: false` means the channel can't be used and `why` says so. Email is
the instance's answer alone (SMTP configured or not).

**`discord_dm`** (lane 10, #736) is the instance's answer *and* the caller's,
and `why` names the first thing missing: `"The bot is not configured"`, `"The
bot isn't answering"` (it has never answered this server process), `"The bot
needs updating to send DMs"` (its `/identity` does not list `dm` in
`features`), or `"Link your Discord under Connected accounts"`. D36: a control
exists only where it can work, so the grid draws no DM column while it is
unavailable, and `PUT` refuses to switch a cell on with the same sentence. A
client should read `available` and `why` rather than assuming either shape.

`warning` is set on an **available** channel that went wrong last time: for
`discord_dm`, a sentence for the refusal the bot reported. `warning_kind` says
which (`"closed"`: DMs closed to the server’s members; `"no_shared_server"`: no
server shared with the bot; `"unknown"`: a failure with no recorded reason, which
gets the generic "Discord couldn't deliver your last message" sentence), and
`warning_at` is when, as ISO 8601. All three are `null` when there is nothing to
say, and on every other channel. The next DM that lands clears them.

Two defaults aren't "off" (#736): `(gm_tasks, discord_dm)` is on (D151), so a
GM who links Discord gets their warnings privately; and for a campaign with no
Discord channel, its session news (`vote_opened`, `session_confirmed`,
`session_reminder`, `session_cancelled`) is emailed to every member unless they
have an explicit `(sessions, email)` row saying otherwise (D153). The second
depends on the campaign, so the grid can't show it; it shows the person's own
choice.

Lane 10's kinds: `session_reminder` (sessions; "Tomorrow: Session 14 at 8:00 PM ·
You said you're in", or "· Are you in?" to someone with no answer (only the
last reminder before a session is in the bell), `feedback_requested` (sessions;
the star-and-wish ask, D161, never in the bell), and the GM-only
`session_at_risk` and `audio_deletion_pending` (gm_tasks, D151).
`audio_deletion_pending` also carries the warning for a transcript in the
trash (#680): one row per session, whose sentence names what is about to go:
“…'s recording”, “…'s transcript” or “…'s recording and transcript will be
deleted soon”.

`vote_undecided` (gm_tasks, GM-only, D405, #1636) says a time vote came to its
closing time with nobody free at any time still to come: “Nobody is free at any
of the times for Session 14. The vote is still open”.

`erasure_finished` and `erasure_incomplete` (gm_tasks, #1582) answer whoever
asked for a member's recordings to be erased: “Ade's recordings were erased”,
or “Not all of Ade's recordings could be erased” when a file wouldn't delete, a
name could have been somebody else's, lines under their name came from another
Discord account, a recording that may hold them was still waiting, or the
erasure kept
failing. The audit
log has the detail.

`calendar_invites` is the grid's mail-only row (SH-133): the self-updating
`.ics` a confirmed or rescheduled session sends, stored as
`users.calendar_invite_opt_in` because it attaches a file to an email rather
than raising a notification. It is `null` on an instance that can't send mail
(there is no choice to offer then) and has no in-app or Discord form.

---

### `PUT /api/me/notification-settings`

**Request body:** `{ "grid": { "wiki": { "email": true } } }`: partial; only
the cells present, and of those only the ones whose value **changes**, are
written (#736). An echoed default isn't a decision: saving the whole grid back
doesn't turn D153's "emailed unless you've turned Sessions email off" into an
explicit off. `calendar_invites` may ride along in the same body
(`{ "calendar_invites": { "email": true } }`) and is likewise left alone when
absent.

**Response `200`:** the same shape as `GET`.

**Errors:** `400` for a category or channel that doesn't exist, and `400` with
the channel's `why` for switching **on** a channel this instance can't use.
Switching one *off* is always allowed, and a cell sent back unchanged is never
refused (GM tasks × Discord DM is on by default whether or not DMs are
available), so a client may echo the whole grid back.
`calendar_invites` accepts `email` only; anything else is `400`.

---

### `PUT /api/me/notification-settings/mutes/{campaign_id}`

Go quiet on one campaign. Members only; idempotent. **Response `204`.**

A muted campaign still writes its in-app rows (the history is the truth) but
sends nothing on any external channel and doesn't raise the bell's badge.
Muting isn't unsubscribing.

### `DELETE /api/me/notification-settings/mutes/{campaign_id}`

Un-mute. **Response `204`.** Deliberately not membership-gated: somebody who has
left a campaign can still tidy up the setting they left behind.

### `GET /api/email/answer?t=<token>` and `POST /api/email/answer`

Public (no session): the "Are you in?" buttons in a session email. The token
names a reader and a session; a `GET` only describes and never records.

**`GET` response `200`:**
```json
{
  "session_id": "uuid",
  "session_number": 14,
  "title": "The Amberwake Council",
  "campaign_name": "The Amberwake Accord",
  "when": "Mon 21 Sep, 8:00 PM BST",
  "state": "open",
  "cancelled_by": null,
  "cancel_reason": null,
  "current_answer": null
}
```

`state` is `open` (the time is still ahead), `started` (it has passed) or
`cancelled`. `cancelled_by` (a display name) and `cancel_reason` are set only
when canceled. `when` is `null` for a session with no time set.

`404` (`"This link has run out. ..."`) is kept for a link that can't be
trusted: a bad or old token, a missing user or session, a reader who is no
longer a member of the campaign (checked before any state is revealed), or a
session with no time that isn't canceled.

**`POST` body** `{"t": "<token>", "rsvp": "yes|maybe|no"}` records the answer
only while `state` is `open` (`200`, `{"session_number", "rsvp"}`). A started or
canceled session answers `409` (`"Session 14 has started, so Wayside Table didn't record your answer."` /
`"The GM canceled session 14, so Wayside Table didn't record your answer."`) and records nothing. `400` for an unknown `rsvp`.

---

## The add-on's pages

### `GET /api/addon`

What a [server add-on](design/add-on-seam.md) adds to the app's menus (#1143). Any signed-in user; pages in the `admin` slot are listed only for administrators.

**Response `200`:**
```json
{
  "pages": [{"slot": "account", "path": "things", "label": "Your things"}],
  "script": "/api/addon/ui/index.js?v=1a2b3c4d",
  "style": null,
  "notices": false
}
```

`notices` says whether the add-on has anything to say on the app's pages (below). Without an add-on, `pages` is empty, `notices` is `false` and the rest is `null`. A page opens at `/addon/<path>`. The files under `/api/addon/ui/` need no sign-in, and the add-on's own routes are under `/api/addon` too.

### `GET /api/addon/notices/{page}`

What the add-on says to the signed-in user on `home`, `new-campaign` or `delete-account` (#1145). Any other page answers `422`.

**Response `200`:**
```json
[
  {
    "kind": "hint | quiet | warn",
    "title": "Your things are ready",
    "text": null,
    "action": {"label": "See them", "href": "/addon/things"},
    "blocks": false
  }
]
```

`blocks` asks the page not to offer what it is for, such as starting a campaign. `action` is `null` unless its address is a path in the app. The list is empty without an add-on.

### `GET /api/addon/notices/campaign/{campaign_id}`

The same, for one campaign's pages. The campaign's members only; anyone else gets `403`.

### `GET /api/addon/notices/campaign-ai/{campaign_id}`

Why the campaign's AI features can't be used now, though they are on (#1857). The campaign's members only.

**Response `200`:**
```json
{
  "writing": {"kind": "warn", "title": "AI features aren't ready", "text": null, "action": null, "blocks": true},
  "recording": null
}
```

`writing` is for everything a language model writes. `recording` is for recording, which needs a transcript and a summary too. `null` means that nothing is in the way. The pages keep those features and gray them out, with the notice beside them. Only a notice with `blocks` counts. A campaign that uses its own models for a part is never told that part can't be used.

---

## Platform links

### `GET /api/me/platform-links`

Returns all platform accounts linked to the current user.

**Response `200`:**
```json
[
  {
    "platform": "discord | matrix",
    "platform_user_id": "string",
    "linked_at": "datetime",
    "verified_at": "datetime | null"
  }
]
```

`verified_at` is set when the link was completed via the bot's `/auth/link` flow rather than entered manually.

---

### `POST /api/me/platform-links`

Links (or re-links) a platform account to the current user. If the platform is already linked, the existing entry is replaced.

**Request body:**
```json
{
  "platform": "discord | matrix",
  "platform_user_id": "string"
}
```

**Response `201`:** `PlatformLinkResponse` for the created/updated link.

---

### `DELETE /api/me/platform-links/{platform}`

Unlinks the given platform account from the current user.

**Path parameters:** `platform`: `discord` or `matrix`

**Response `204 No Content`**

**Error responses:**
- `400`: Unknown platform value
- `404`: No link exists for this platform

---

## Campaigns

### `GET /api/campaigns`

Lists all campaigns the authenticated user belongs to.

**Response `200`:** Array of campaign summaries:
```json
[
  {
    "id": "uuid",
    "name": "string",
    "game_system": "string | null",
    "description": "string | null",
    "created_at": "datetime",
    "my_role": "gm | player",
    "is_owner": "boolean",
    "prep_session": { "id": "uuid", "number": "integer", "title": "string | null" }
  }
]
```

`is_owner` is relative to the caller, as on the detail response. Ownership and the GM
role are orthogonal (#644), so an owner may be a `player` here; the shell's Contents
reads the pair to decide which Settings sections to list (D93).

`prep_session` is the Contents' "Prep · Session n" (lane 6): the session a GM would
prep next, which is always the first of
[Planning](#get-apicampaignscampaign_idplanning)'s `sessions_ahead` (being played,
else the soonest dated, else the oldest undated). `null` for a player, for an
archived campaign, and when nothing is ahead.

---

### `POST /api/campaigns`

Creates a new campaign. The creator becomes its owner and is assigned the GM role (#644).

**Request body:**
```json
{
  "name": "string (required)",
  "game_system": "string | null",
  "description": "string | null",
  "discord_webhook_url": "string | null",
  "timezone": "string | null",
  "reminder_offsets_minutes": "[integer] | null",
  "vote_notification_mode": "each_vote | all_voted | null",
  "vote_auto_close_hours": "number | null",
  "guild_id": "string | null",
  "notification_channel_id": "string | null",
  "recap_email_enabled": "boolean | null",
  "journal_entry_enabled": "boolean | null",
  "transcription_language": "string | null",
  "template": "weekly | biweekly_vote | null",
  "one_shot": "{\"when\": \"datetime | null\", \"when_text\": \"string | null\"} | null"
}
```

- `discord_webhook_url` must start with `https://discord.com/api/webhooks/` or the request will be rejected with `422`.
- `guild_id` and `notification_channel_id` must be numeric Discord snowflake strings if provided.
- `reminder_offsets_minutes` is an array of integers (minutes before session); up to 4 values, each at most 43200 (30 days).
  `null` means the usual three (7 days, 24 hours and 1 hour), and `[]` means no reminders (#1638).
- `timezone` must be a zone name Wayside Table knows (`Europe/London`), or empty for none; anything else is a `422` (#1637).
- **Every setting listed above is applied** (#743). Seven of them (
  `guild_id`, `notification_channel_id`, `vote_notification_mode`,
  `vote_auto_close_hours`, `recap_email_enabled`, `journal_entry_enabled`,
  `transcription_language`) were accepted and validated but
  silently dropped until this release, so a GM who set the notification channel
  on the create form had to set it again in Settings. Each is validated by the
  same rules `PATCH` uses. An explicit `null` for `recap_email_enabled` or
  `journal_entry_enabled` means "I did not choose" (their columns are
  `NOT NULL`), not "store nothing".

**Response `201`:** Full `CampaignResponse` (see GET below).

#### Starting from a template or the one-shot preset (#727)

`template` and `one_shot` are optional and **mutually exclusive** (`422` if
both are sent): "How do you want to start?" is a set of radio buttons, and
there is no one-shot weekly campaign. With neither, creation behaves exactly
as it always has.

A preset is applied first and **anything the request names explicitly then
overrides it**; a field you send is a field you get.

| `template` | Sets |
|-----------|------|
| `"weekly"` | `reminder_offsets_minutes = [1440, 120]`, `default_scheduling_mode = "direct"` |
| `"biweekly_vote"` | `reminder_offsets_minutes = [1440]`, `default_scheduling_mode = "vote"`, `vote_auto_close_hours = 48` |

A template **never creates the recurring series**, even the weekly one. A
series needs a day and a time, the New campaign form asks for neither, and
inventing "Thursdays at 8" would be a guess the GM then has to find and undo.
Setting up the recurrence is a step in Settings, against
[`POST /api/campaigns/{campaign_id}/series`](#post-apicampaignscampaign_idseries).

"The setup of one of yours" isn't a `template` any more (#1223): New campaign
opens the copy dialog and calls
`POST /api/campaigns/{campaign_id}/clone`
instead, which copies the same settings and whatever else the GM ticks.
A `template` object naming `from_campaign_id` is now a `422`.

`one_shot` is the preset behind "A one-shot". It sets `is_one_shot = true`,
`reminder_offsets_minutes = [120]`, `journal_entry_enabled = false` ("no arcs")
and `default_scheduling_mode = "tentative"`: **and creates one session
immediately**, pencilled in:

- `when` given → a `tentative` session holding that time.
- otherwise → a `tentative` session with no time at all, and `when_text` kept
  verbatim in its description as `"When, roughly: Sat 4 Oct, afternoon"`. A
  free-text date isn't a date, and storing a guessed timestamp would put a
  reminder on the calendar for a moment nobody chose. The GM fills the real
  time in later with the ordinary `proposed_times` PATCH.

Either way the session is `proposed`: "pencilled in, not fixed: the table can
still move it"; titled after the campaign, and created through the ordinary
session path, so it notifies the campaign like any other.

---

### `GET /api/campaigns/{campaign_id}`

Returns full details for a campaign. Requires campaign membership.

**Response `200`:**
```json
{
  "id": "uuid",
  "name": "string",
  "owner": { "id": "uuid", "display_name": "string" },
  "is_owner": "boolean",
  "has_gm": "boolean",
  "game_system": "string | null",
  "description": "string | null",
  "discord_webhook_url": "string | null",
  "timezone": "string | null",
  "reminder_offsets_minutes": "[integer] | null",
  "vote_notification_mode": "each_vote | all_voted | null",
  "vote_auto_close_hours": "number | null",
  "guild_id": "string | null",
  "notification_channel_id": "string | null",
  "join_requires_approval": "boolean",
  "quorum_min_players": "integer | null",
  "default_scheduling_mode": "vote | direct | tentative | null",
  "is_one_shot": "boolean",
  "created_at": "datetime"
}
```

`is_one_shot` is true for a campaign created from the one-shot preset (#727).
It is also on each row of `GET /api/campaigns`, so the dashboard can say what a
campaign is without a second request.

`default_scheduling_mode` is what a *new* session in this campaign should
default to. Sessions carry their own `scheduling_mode` and always have: this
is the campaign's preference, written by the templates above. `null` means "no
preference", which is every campaign created before #727. **Nothing in the
backend reads it yet**, and there is no way to set it on its own until the New
session form does; it is returned so that form can.

`owner` is the campaign's owner (#644), visible to every member. `is_owner` is
relative to the caller. `has_gm` is `false` when nobody holds the GM role, which
is allowed: GM-only routes then answer `403` to everyone until the owner
appoints a GM.

`quorum_min_players` is the minimum number of confirmed attendees the GM
expects for a session to go ahead; it drives the `at_risk` flag on
`SessionResponse` (see [Sessions](#sessions)) and is only settable via
`PATCH`, not on creation.

---

### `PATCH /api/campaigns/{campaign_id}`

Updates campaign fields. Requires GM role. Only supplied fields are changed (partial update).

**Request body:** Same settings as `POST /api/campaigns`, all optional, plus:
```json
{
  "quorum_min_players": "integer >= 1 | null",
  "recording_start_window_minutes": "integer 0–1440",
  "summary_length": "short | standard | long",
  "summary_instructions": "string, at most 500 characters | null",
  "voice_channel_id": "string | null"
}
```

`summary_length` and `summary_instructions` (#1869) are how the campaign's
summaries are written: new ones, and one rewritten from its events. Empty
instructions are none. `summary_instructions` comes back to GMs only and is
`null` for everyone else. They replace `narrative_style`, which nothing read.

A setting that always has a value, such as `name` or `recording_chime`, can be
left out but not sent as `null` (`422`). Changing `guild_id` or
`notification_channel_id` clears the Discord delivery status, which was about
the old channel.

`voice_channel_id` (D159, #736) is the campaign's Discord voice channel, a
numeric snowflake like `notification_channel_id` (anything else is `422`;
`null` clears it). It comes back on `CampaignResponse` to GMs only, like the
other Discord ids, and is `null` for everyone else. It is stored and shown
only, for now: "Where" on posts, DMs and calendar events, and which channel a
recording started from the web joins, are built by later lane 10 PRs.

`recording_start_window_minutes` (D123, #731) is how many minutes before a
session's confirmed start a recording may begin; see
[`POST /api/sessions/{session_id}/record/start`](#post-apisessionssession_idrecordstart).
Default `30`; `0` means not before the start; at most a day. Outside 0–1440, or
`null`, is a `422`. It comes back on `CampaignResponse` as
`recording_start_window_minutes` (always an integer), and copies when a campaign is cloned.

`template` and `one_shot` are creation-time choices and aren't accepted here;
a campaign is started from something once. `default_scheduling_mode` isn't
settable here either; see `GET` above.

**Retention is capped (D24, `IS-312`).** A retention override that would keep
audio or transcripts longer than the instance's cap is refused with `400` and a
sentence naming the cap, rather than being quietly narrowed to fit. The check
is on the pair the campaign would end up with, so a lone `audio_retention_days`
over a stored mode is refused too. Only a field whose value **changes** is
checked (#778): one sent equal to what the campaign stores isn't a change, so
a campaign whose override predates the cap can still save everything else
(the stored value is clamped on read, and that is what the sweep obeys). An
instance that hasn't set a cap refuses
nothing; an absent cap means "keep it as long as you like", which is what
every instance did before D24. `audio_retention_days` is at most 36500 and
`transcript_retention_months` at most 1200 (a hundred years); more is a `422`
(#1587). The cap itself comes back read-only on
`CampaignResponse.retention_caps`:

```json
{ "retention_caps": { "audio_mode": "retain_days", "audio_days": 30,
                      "transcript_mode": "retain_indefinitely",
                      "transcript_months": null } }
```

**Response `200`:** Updated `CampaignResponse`.

---

### `GET /api/campaigns/{campaign_id}/retention-preview`

What a retention pair would take **before it is saved** (#778, `IS-313`). GM
only. The query is the four retention fields exactly as the PATCH above would
carry them (`audio_mode`, `audio_days`, `transcript_mode`,
`transcript_months`) and one left out means "the instance's", as a null does
on the campaign. `audio_days` is at most 36500 and `transcript_months` at most
1200. Nothing is written.

The answer is the nightly `enforce_retention` sweep's **own selection**, run
with that pair (resolved and clamped to the cap exactly as the sweep resolves
a stored one): the sessions whose audio would go to the trash, and those whose
transcript would (#680), the next time it runs. Audio or a transcript already
in the trash, and transcripts already gone, aren't in it. `bin_days` is how
long either trash keeps what goes into it before the sweep deletes it for good:
the instance's `audio_trash_retention_days`, one grace for both. Under `trash_after_approval` the
audio side is every already-approved recording regardless of age (#834); a
recording nobody has approved yet is in it only once it is older than the
instance's own limit in days (never, when there is none; D414). A failed run
is in it only once it is past its usual `audio_days` debug grace. Newest first; `date` is when the session was played, or when it was
made if it never had a time.

```json
{ "audio": [ { "id": "…", "title": "Kettlebridge", "date": "2019-05-04T19:00:00Z" } ],
  "transcripts": [],
  "bin_days": 7 }
```

**Error responses:** `400`: the pair is over the instance cap; the `detail` is
the same sentence the PATCH gives · `403`: not a GM · `422`: an unknown mode

---

### `DELETE /api/campaigns/{campaign_id}?confirm_name=…`

Moves the campaign to the trash (#405); it is purged once the grace period
ends. **Owner only** (#644): any GM could before. `confirm_name` must match the
campaign's name exactly (`400` otherwise).

**Response `204 No Content`** · `403` for anyone but the owner.

---

### Archive, un-archive and the trash

| Route | Who |
|---|---|
| `POST /api/campaigns/{campaign_id}/archive` | **Owner** (was any GM). Returns `CampaignArchiveResponse`, a `CampaignResponse` plus `silenced_future_sessions`. |
| `POST /api/campaigns/{campaign_id}/restore` | **Owner or instance admin** (was admin only). Un-archives. |
| `GET /api/campaigns/trash/mine` | Trashed campaigns the caller **owns** (was: is a GM of). |
| `POST /api/campaigns/{campaign_id}/undelete` | **Owner or instance admin** (was any GM). Takes a campaign out of the trash. |

---

### Read-only campaigns (#1143)

A server add-on can make a campaign read-only. `read_only_reason` in
`CampaignSummary` and `CampaignResponse` then holds a sentence for its members;
otherwise it is `null`. Every route that would change the campaign answers `403`
with that sentence, for the app and for the bot. The bot's dry run of
`recording-started` answers `409`, so that it doesn't start. Someone who isn't in
the campaign gets the usual `403`. `purge_at` in its trash is `null`, because
the trash isn't emptied meanwhile. Reading, exporting, leaving,
handing over, archiving, deleting, a person's own privacy choices and safety
messages still work. An invite link answers as a used-up one does.

---

### Ownership: `/api/campaigns/{campaign_id}/ownership` (#644)

The owner is a property of the campaign, not a role: always a member, as a GM
or a player, and owning grants no content access. Ownership moves only when the
recipient accepts an offer. At most one offer is open per campaign; an offer
expires 7 days after it is made, and an expired offer is resolved as `expired`
the moment it is read or acted on. Every offer, cancellation, decline and
transfer is written to the audit log.

**Offer object:**
```json
{
  "id": "uuid",
  "campaign_id": "uuid",
  "from_user": { "id": "uuid", "display_name": "string" },
  "to_user": { "id": "uuid", "display_name": "string" },
  "created_at": "datetime",
  "expires_at": "datetime"
}
```

#### `GET /api/campaigns/{campaign_id}/ownership/offer`

The pending offer, for the owner and the recipient. **Response `200`:** the
offer, or `null`: also `null` for any other member, so the page can ask on
every load.

#### `POST /api/campaigns/{campaign_id}/ownership/offer`

**Owner only.** `{ "user_id": "uuid" }`. **Response `201`:** the offer.
`400` if the recipient isn't a member or is the owner; `409` if an offer is
already open (cancel it first).

#### `DELETE /api/campaigns/{campaign_id}/ownership/offer`

**Owner only.** Cancels the open offer. **Response `204`.** `404` if none.

#### `POST /api/campaigns/{campaign_id}/ownership/accept`

**The recipient only.** Sets the owner in the same transaction, under a row
lock, so a double accept transfers once. Roles aren't changed.
**Response `200`:** the updated `CampaignResponse`. `404` if there is no open
offer to the caller; `409` if it has expired, if the caller is no longer a
member, or if the offer was made by someone who no longer owns the campaign.

#### `POST /api/campaigns/{campaign_id}/ownership/decline`

**The recipient only.** **Response `204`.** Same `404`/`409` as accept.

---

### `GET /api/invites/{code}`

Resolves an invite code to the campaign it opens, so a `/join/<code>` link can
say what it is an invite *to* before the visitor signs in.

**No authentication.** The only unauthenticated route under `/api`: the code is
the secret, exactly as the public analytics share token is. Rate limited to 30
requests/minute per IP so the code space can't be walked.

**Response `200`:**
```json
{
  "campaign_id": "uuid",
  "campaign_name": "string",
  "gm_display_name": "string | null",
  "member_count": 0
}
```

Nothing else is exposed: no member list, no session history, no Discord IDs.
`gm_display_name` is the founding GM, not any co-GM added later.

**Only a redeemable invite resolves (#643).** An invite that is revoked,
expired or used up, or whose campaign is archived or soft-deleted, answers
exactly as an unknown code does. The `archived` flag this used to return is
gone for the same reason: telling the holder of a dead link *why* it is dead
confirms it once opened something, and names the campaign.

**Error responses:**
- `404`: `{"detail": "This invite link is no longer valid. Ask your GM for a new one."}`
  for every code that doesn't open anything, whatever the reason.

---

### `POST /api/campaigns/join`

Redeems an invite code (#643). The dashboard Join box and the `/join/<code>`
page both call this; so, internally, does the OIDC callback when an invite
admits a new user. All three share `invite_service.redeem_invite`, which locks
the invite row so two people can't both take its last use.

**Request body:**
```json
{ "invite_code": "string (1–64 chars; surrounding whitespace ignored)" }
```

**Response `200`:**
```json
{
  "outcome": "joined | requested | already_member",
  "campaign_id": "uuid",
  "campaign_name": "string"
}
```

- `joined`: now a player. One use of the invite is consumed and a redemption recorded.
- `requested`: the campaign's GM approves new members. A join request is queued
  and one use consumed; the caller is **not** a member and gets no campaign details.
  Redeeming again while still waiting consumes nothing.
- `already_member`: nothing happened and no use was consumed.

An invite never makes anyone a GM.

**Error responses:**
- `400`: the same generic dead-invite `detail` as the preview, for unknown,
  revoked, expired and used-up invites and for archived or deleted campaigns.

---

### Invite links (GM): `/api/campaigns/{campaign_id}/invites`

Issued, listed and revoked by whoever may manage the campaign's membership;
its GMs and its owner, even when the owner is a player (#644). Every route
below, the join-request routes after them, and `POST /members` and
`GET /members/search`, are authorized by the one helper
`invite_service.can_manage_membership`, and answer `403` otherwise.

#### `GET /api/campaigns/{campaign_id}/invites`

Every invite not revoked, newest first: dead ones included, so a GM can see
that a link has stopped working.

**Response `200`:** a list of
```json
{
  "id": "uuid",
  "code": "string",
  "label": "string | null",
  "created_at": "datetime",
  "expires_at": "datetime | null",
  "max_uses": "integer | null (null = unlimited)",
  "use_count": 0,
  "is_live": true
}
```

#### `POST /api/campaigns/{campaign_id}/invites`

**Request body** (all optional):
```json
{ "label": "string ≤ 100 | null", "expires_in_days": "1–30, default 7", "max_uses": "1–100 | null (default null = unlimited)" }
```

The UI offers 1, 7 or 30 days and 1, 5, 10 or unlimited uses. Rate limited to 60/hour.

**Response `201`:** the new invite, as above.

#### `DELETE /api/campaigns/{campaign_id}/invites/{invite_id}`

Revokes the invite: it stops working at once and leaves the list. The row is
kept, because redemptions point at it. **Response `204`.** `404` if the invite
belongs to another campaign.

---

### Join approval: `/api/campaigns/{campaign_id}/join-approval` and `/join-requests`

#### `PUT /api/campaigns/{campaign_id}/join-approval`

```json
{ "join_requires_approval": true }
```

The "New members need my approval" setting. Its own route, not a `PATCH` field,
because it is authorized as membership management rather than GM-only.
Requests already waiting stay waiting when it is turned off.
**Response `200`:** updated `CampaignResponse`.

#### `GET /api/campaigns/{campaign_id}/join-requests`

People waiting for approval, oldest first.

**Response `200`:** a list of
```json
{
  "id": "uuid",
  "user_id": "uuid",
  "display_name": "string",
  "avatar_url": "string | null",
  "requested_at": "datetime",
  "invite_label": "string | null"
}
```

#### `POST /api/campaigns/{campaign_id}/join-requests/{request_id}/approve`

Adds the requester as a player and clears the request. **Response `204`.**

#### `POST /api/campaigns/{campaign_id}/join-requests/{request_id}/decline`

Clears the request without adding anyone. The use it consumed stays consumed.
**Response `204`.** Both return `404` for a request belonging to another campaign.

A requester isn't in `campaign_members`, so every campaign, session, transcript
and wiki read refuses them with `403` until they are approved.

---

### `GET /api/campaigns/{campaign_id}/next-session`

Returns the next upcoming confirmed session for this campaign, or `null` if none.

**Response `200`:** `SessionListItem` or `null`.

---

### `GET /api/campaigns/{campaign_id}/live`

What is happening in this campaign right now (SH-6). Members only. Cheap enough
to poll: the recording state is read from the status the bot publishes into
Redis and **never** by calling the bot.

**Response `200`:**
```json
{
  "session": {
    "id": "uuid",
    "number": 14,
    "title": "string | null",
    "status": "in_progress",
    "started_at": "datetime | null"
  },
  "recording": {
    "state": "recording | stale | mic | none",
    "since": "datetime | null",
    "last_heard_at": "datetime | null"
  }
}
```

`session` is the campaign's session with status `in_progress`, or `null`.
`started_at` is when it began (D116, #731): the moment the GM started the
recording, or its confirmed time when the lifecycle poller put it in progress,
and the confirmed time for a session live before the stamp existed. `number` is
the session's own number, "Session 14" (#760, D86): given when the session is
created, never changed or reused, so it isn't an ordinal and a canceled
session leaves a gap rather than shifting the rest.

`recording` is:

- **`recording`**: the bot said so within the last 90 seconds.
- **`stale`**: it said so, but not recently enough to believe, *or* it stopped
  saying anything at all while a recording was running. `last_heard_at` is when
  it last said something; `since` is when that recording started.
- **`mic`**: the bot isn't recording this session and a microphone in the room
  is (#1757). `since` is when that microphone's part began and `last_heard_at`
  the moment its audio reaches to. One that has sent nothing for two minutes
  doesn't count.
- **`none`**: nothing is being recorded, or nothing is known.

It is always about the session in `session`: with none, it is `none`, and a bot
recording another campaign's session on the same Discord server isn't recording
this one (#1661). Every member reads the same answer.

`stale` is the state that matters, and it is why the backend keeps its own memo
of the last active status (`qb:bot:recording:last_active:<guild_id>`, 10-minute
TTL, written whenever the backend sees an active payload and deleted the moment
it sees an inactive one). The bot's own status key lives 15 seconds and is
republished every two, so a bot that dies mid-recording would otherwise be
indistinguishable from one that stopped cleanly, and the live bar would say
nothing is being recorded over a session nobody is capturing; the one answer
IS-001 forbids when the answer isn't known.

The memo isn't part of the bot contract: the bot neither writes nor reads it,
and it can only record what the backend actually saw. One residual gap, erring
the safe way, if the bot publishes its stop while nobody has the app open,
that payload expires unseen and the memo survives its ten minutes, so a clean
stop can read as `stale` for a few minutes.

---

### `GET /api/campaigns/{campaign_id}/search-all`

One search box over a whole campaign (SH-9, #667). Members only.

> **The name is transitional.** `GET /api/campaigns/{id}/search` is taken by the
> older session-memory search, which returns a bare JSON array. This endpoint supersedes it: its `session` kind
> with `transcripts=1` covers everything that one does, but two response shapes
> can't share a path. The web app no longer calls the old one; once it is
> removed, this can move to `/search`.

| Parameter | Type | Default | Meaning |
|---|---|---|---|
| `q` | string | — | At least 2 characters after trimming |
| `kinds` | string | all | Comma-separated: `session,person,wiki,rule` |
| `transcripts` | 0 or 1 | 0 | Also search transcripts. **GM only** |
| `full` | 0 or 1 | 0 | Every match of each kind, up to **200** a kind, instead of 10; `limit` isn't applied. The results page's (#1033) |
| `limit` | integer 1–50 | 20 | Cap on the returned list |

**Response `200`:**
```json
{
  "q": "amberwake",
  "items": [
    {
      "id": "uuid",
      "kind": "session | person | wiki | rule",
      "title": "string",
      "line": "string",
      "href": "/sessions/{id}",
      "gm": false,
      "spoken": false
    }
  ],
  "total": 4,
  "by_kind": { "session": 1, "person": 1, "wiki": 2, "rule": 0 }
}
```

Each kind is capped at **10** rows in `items`; `by_kind` reports the true counts,
so a client can say "all 40 in Sessions". Inside a kind the rows are in the
[search order](#search-order), best name match first, and the cap is applied
after it: the ten shown are the ten best. A client should draw them in the
order given.

`full=1` is the same search with the cap at **200** a kind and no `limit`
(#1033): the same sources through the same permissions, the same order, the
same transcript rule. The capped list is always the start of the full one. A
kind with more than 200 matches returns its first 200, and `by_kind` still
carries how many there are, so a client can say "the first 200 of 340".

- **session**: title and summary. `line` is the date and the first matching
  phrase.
- A **session** or **wiki** hit found by its own title doesn't repeat the
  title in `line` (#1020): the phrase is how its text starts instead (the
  summary's first words, or the page's text as this reader may read it) and
  is left out when there is none, so `line` can be only the date or the kind.
- **person**: members, their characters, the names a character is heard as, and
  their wiki aliases. `line` is `"Tidecaller · he/him · played by Priya"`.
- **wiki**: pages by title, body, aliases and the structured fields the
  reader may see, through the same helper the wiki page uses. Pending bot
  suggestions are in nobody's search. `gm: true` marks a hit found only in
  material a GM can read.
- **rule**: content-pack entries the campaign's game system has loaded, through
  the reference search (#553), so pack visibility and GM-only records are that
  module's rules and not a second copy of them. `href` is `null`: the app has no
  page for a rules entry, and opens one in place from its `id`
  ([`GET /api/reference/{id}`](#get-apireferenceentry_id)).

`transcripts=1` adds `kind: "session"` rows with `spoken: true` and `gm: true`,
`line` = the spoken phrase, the speaker and the timestamp, and
`href` = `/sessions/{id}#t=<seconds>`.

**Errors:**
- `400` `{"detail": "Type at least 1 more letter."}` for a query under two characters
  (CA-095).
- `400` for an unknown value in `kinds`.
- `403` for a player asking for `transcripts=1`.

---

### `GET /api/campaigns/{campaign_id}/analytics`

Returns aggregated analytics for a campaign. Accessible to all campaign members.

**Response `200`:**
```json
{
  "total_sessions": 12,
  "proposed_sessions": 1,
  "confirmed_sessions": 2,
  "completed_sessions": 8,
  "cancelled_sessions": 1,
  "average_gap_days": 14.5,
  "sessions_last_30_days": 2,
  "sessions_last_12_months": 21,
  "members": [
    {
      "user_id": "uuid",
      "display_name": "string",
      "role": "gm | player",
      "sessions_eligible": 8,
      "sessions_attended": 7,
      "attendance_rate": 0.875,
      "vote_sessions_eligible": 4,
      "vote_sessions_participated": 3,
      "vote_participation_rate": 0.75
    }
  ]
}
```

`attendance_rate` and `vote_participation_rate` are `null` when there are no eligible sessions yet. Only sessions created after a member joined are counted as eligible.

`sessions_last_12_months` is the same count over a 365-day window (D89, #728).
Both figures are here rather than one replacing the other: the drawn sentence
reads over twelve months, and the 30-day figure is what today's page shows.

---

### `GET /api/campaigns/{campaign_id}/this-week`

Everything the campaign's front page draws, in one read (#729, CAMP-1): when,
who is coming, and what still needs doing. Requires campaign membership.

Replaces five or six requests (the next session, its RSVP roster, the at-risk
evaluation, the open vote's options, and the last session played): none of
which the page could draw without.

**Response `200`:**
```json
{
  "session": {
    "id": "uuid",
    "title": "string | null",
    "status": "proposed | confirmed | in_progress",
    "scheduling_mode": "vote | direct | tentative",
    "confirmed_time": "datetime | null",
    "end_time": "datetime | null",
    "timezone": "string | null",
    "live": "boolean",
    "vote": { "options": "integer", "closes_at": "datetime | null" }
  },
  "roster": [
    {
      "user_id": "uuid",
      "display_name": "string",
      "pronouns": "string | null",
      "role": "gm | player",
      "character_name": "string | null",
      "character_pronouns": "string | null",
      "status": "yes | maybe | no | null",
      "responded_at": "datetime | null"
    }
  ],
  "at_risk": { "likely_attendance": 3, "quorum_min_players": 4 },
  "last_time": {
    "session_id": "uuid",
    "title": "string | null",
    "recap_line": "string | null"
  },
  "gm": {
    "title_suggestions": 3,
    "prep": {
      "has_beat_notes": "boolean",
      "generation_results": "integer",
      "shelf_cards": "integer",
      "beats": "integer",
      "plan_drafted": "boolean",
      "has_sheet": "boolean"
    },
    "has_any_session": "boolean",
    "rsvp_nudged_at": "ISO-8601 | null",
    "unanswered_players": "integer"
  }
}
```

- `gm.rsvp_nudged_at` and `gm.unanswered_players` feed the GM's "Remind who
  hasn't answered" button (#1158, D302): when the last reminder for the
  session went (the 12-hour limit), and how many players are unanswered, counted
  as the reminder counts them (not the GM, not anyone who muted the campaign;
  0 unless the session is confirmed). A player's payload has `gm: null`, so
  neither is ever sent to one.
- `gm.prep` is the session's prep sheet, counted exactly as Planning's Sessions
  ahead counts it (lane 6): `beats` is the non-blank lines of the beat notes,
  `plan_drafted` whether the sheet has a plan, `has_sheet` whether it has been
  saved yet ("Continue" rather than "Start its sheet"; the sheet is
  `/api/sessions/{session_id}/prep`, so it needs no id of its own).
  `shelf_cards` leaves out cards taken off the shelf and counts a pin riding
  the shelf even if nobody has opened it since.

- `session` is chosen exactly as Home chooses it: being played now, then the
  next confirmed one, then an open vote. `null` when the campaign has none of
  the three; a new campaign, or an archived one, whose sessions are
  deliberately not looked at (#479).
- `session.timezone` is the **campaign's** zone, for the line that reconciles a
  reader whose day differs from the table's (D17). The time itself is an
  instant; the reader's own zone is the client's.
- `roster` is every member, answered or not: `status: null` is "hasn't
  answered", which is not "no". With no session, every `status` is `null`.
- `at_risk` is present only when the session actually is; the same evaluation
  the at-risk Discord warning is sent on. `null` when the campaign has set no
  quorum, which is the default.
- `gm` is `null` for a player. Nothing in it is available anywhere else on this
  response.
- The campaign's own name, system and description are
  [`GET /api/campaigns/{campaign_id}`](#get-apicampaignscampaign_id); the full
  "Previously on" recap is `GET /api/sessions/{session_id}/shelf/cold-open`;
  whether the bot is recording is
  [`GET /api/campaigns/{campaign_id}/live`](#get-apicampaignscampaign_idlive).
  None of the three is repeated here.

---

### `GET /api/campaigns/{campaign_id}/my-notes`

The old campaign journal (D47 retired it), kept until the old campaign page stops asking. Since D97 it is answered from the new notes: per session, the reader's own "just me and the GM" note (`my_notes`) and the table note as the one `gm_public_notes` entry, credited to whoever saved it last, ordered chronologically by session time.

**Response `200`:**
```json
[
  {
    "session_id": "uuid",
    "session_title": "string | null",
    "confirmed_time": "datetime | null",
    "notes": [
      {
        "id": "uuid",
        "content": "string",
        "visibility": "private | public",
        "author_id": "uuid",
        "author_name": "string",
        "updated_at": "datetime"
      }
    ]
  }
]
```

### `GET /api/campaigns/{campaign_id}/setup`

Returns what "Start a new campaign from this one" and "Save the setup as a file" offer.

**Auth:** `require_gm`. `403` `"Only a GM of this campaign can do this."` for anyone else. A player who owns the campaign can't read it.

**Response `200`:**
```json
{
  "source_name": "string",
  "groups": [
    {
      "kind": "string",
      "pages": [
        { "id": "uuid", "title": "string", "kind": "string", "audience": "string", "default_ticked": true }
      ]
    }
  ],
  "has_maps": true,
  "map_count": 3,
  "safety_entries": 2,
  "packs": [{ "id": "uuid", "name": "string" }],
  "affirmation": {},
  "members": { "players": 4, "gms": 1 }
}
```

`groups` lists the live pages by kind, the world first. `default_ticked` is `true` for world pages (places, organizations, deities, creatures, artifacts, concepts, historical events, documents and NPCs). Player characters, quests and pages made from a session start unticked. `audience` is the page's audience kind, such as `table`, `party` or `gm`. `safety_entries` counts the table's lines and veils. `packs` lists the campaign's own content packs. `affirmation` is the wording and version to show beside the packs tick, which a clone with `include_packs` must send back. `members` counts everyone but the caller, and leaves out system accounts.

---

### `POST /api/campaigns/{campaign_id}/setup-file`

Builds "Save the setup as a file": a zip that any Wayside Table 4.6 or later starts a campaign from with "Start from a file". It holds the settings, game system, calendar, the wiki's templates and reputation levels, the chosen pages and maps, and, if asked, the table's lines and veils. It holds no content packs, which travel as their own `.qbpack`. The change is audited as `campaign.setup.file_saved`.

**Auth:** `require_gm`. `403` `"Only a GM of this campaign can do this."` for anyone else. Limited to 20 requests an hour (`429`).

**Request body:**
```json
{ "pages": ["uuid"], "maps": false, "include_safety": false }
```

`pages` names the pages to copy (up to 20,000). A page not named isn't copied. `maps` adds the campaign's maps. `include_safety` adds the table's lines and veils.

**Response `200`:** the zip as an attachment (`application/zip`, with a `Content-Disposition` filename).

**Errors:**
- `422`: `"A page you chose isn't in this campaign."` (a page that isn't a live page of this campaign)

---


### `GET /api/campaigns/transcription-languages`

Lists the languages a campaign can pin its transcription to, plus the "detect automatically" choice.

**Auth:** `get_current_user`.

**Response `200`:**
```json
{
  "detect": { "value": null, "label": "Detect automatically", "description": "string" },
  "languages": [{ "code": "en", "name": "English" }]
}
```

`languages` is sorted by `name`. A language outside this list is never accepted for a campaign.

---

### `GET /api/campaigns/{campaign_id}/ai-features`

The campaign's switch for AI features (#1857).

**Auth:** `require_gm_or_owner`.

**Response `200`:** `{"on": true, "recordings": false}`. `recordings` is whether the campaign has any recording or transcript.

---

### `PUT /api/campaigns/{campaign_id}/ai-features`

Turns AI features on or off, and tells every other member. While they are off, nothing from the campaign goes to any AI, nobody can record, and every route that needs a model refuses. AI work that is waiting is canceled. Transcripts, summaries and pages stay.

**Auth:** `require_gm_or_owner`.

**Request body:** `{"on": false}`

**Response `200`:** `{"on": false}`

**Errors:**
- `409`: `"Session 14 is being recorded. Stop the recording first, then turn off AI features."`, with `session: {id, name}`.

---

### `GET /api/campaigns/{campaign_id}/ai-settings`

Returns the campaign's own AI provider settings for transcription and summaries. It never returns a key. It answers even when an admin has turned per-campaign AI off, so a GM can still see what is stored.

**Auth:** `require_gm`.

**Response `200`:**
```json
{
  "llm_endpoint_url": "string",
  "llm_api_key_set": false,
  "llm_model": "string",
  "llm_provider": "string",
  "llm_provider_choices": ["string"],
  "llm_context_tokens": "integer | null",
  "llm_using_instance_default": true,
  "asr_endpoint_url": "string",
  "asr_api_key_set": false,
  "asr_provider": "string",
  "asr_provider_choices": ["string"],
  "asr_model": "string",
  "asr_using_instance_default": true,
  "updated_at": "datetime | null",
  "overrides_allowed": true
}
```

A campaign with no settings gets blank fields and both `*_using_instance_default` set to `true`. `overrides_allowed` is whether the instance allows per-campaign AI now.

---

### `PUT /api/campaigns/{campaign_id}/ai-settings`

Replaces the campaign's AI provider settings. Both sides are written each time and independently. A blank endpoint URL sends that side back to the instance default. The change is written to the audit log, without any values.

**Auth:** `require_gm`. An admin must have turned per-campaign AI on.

**Request body:**
```json
{
  "llm_endpoint_url": "",
  "llm_api_key": "",
  "clear_llm_key": false,
  "llm_model": "",
  "llm_provider": "",
  "llm_context_tokens": "integer | null",
  "asr_endpoint_url": "",
  "asr_api_key": "",
  "clear_asr_key": false,
  "asr_provider": "",
  "asr_model": ""
}
```

Every field is optional. The URLs, models and providers are replaced by what is sent. A blank provider means "detect it from the URL". A blank key keeps the stored key while the address is still the same service (scheme, host and port), and `clear_llm_key` or `clear_asr_key` deletes it. A blank key with an address for another service removes the stored key. A `llm_context_tokens` of `0` or `null` means "work it out from the model". Endpoint URLs go through the instance's URL policy: no private or local address, however it is written, unless `ALLOW_PRIVATE_SERVICE_URLS` or `TRUSTED_INTERNAL_SERVICE_HOSTS` allows it, and never a cloud-metadata address. The policy is applied again to the address the host name leads to, each time Wayside Table connects (see `test-asr` below).

**Response `200`:** the settings, in the shape of `GET`, with `overrides_allowed: true`.

**Errors:**
- `403`: `"Per-campaign AI providers are turned off on this instance. An admin must enable them in Admin → AI models."`
- `400`: `"LLM endpoint URL: {reason}"` or `"Transcription endpoint URL: {reason}"` for an address the URL policy refuses.
- `400`: `"Wayside Table doesn't know the {LLM|ASR} provider “{name}”. Choose one of: {list}, or leave it blank to detect it from the endpoint URL."`
- `400`: a message that the transcription provider needs a model, from the same check the admin settings use.

---

### `DELETE /api/campaigns/{campaign_id}/ai-settings`

Removes the campaign's AI settings on both sides, including the stored keys. It succeeds when there are none.

**Auth:** `require_gm`. An admin must have turned per-campaign AI on.

**Response `204`:** no body.

**Errors:**
- `403`: `"Per-campaign AI providers are turned off on this instance. An admin must enable them in Admin → AI models."`

---

### `POST /api/campaigns/{campaign_id}/ai-settings/test-asr`

Tests the campaign's own transcription endpoint with 1 second of silence. It never tests the instance's. Limited to 10 requests a minute.

**Auth:** `require_gm`. An admin must have turned per-campaign AI on.

**Response `200`:** a failed test is still a `200`.
```json
{
  "ok": true,
  "transcript": "string",
  "elapsed_ms": 0,
  "provider": "string | null",
  "gaps": ["string"]
}
```

On failure, `ok` is `false` and `error` holds the reason, for example `"Could not reach the transcription service — check Endpoint URL"`. If the saved URL is no longer accepted, `error` is `"Wayside Table refused this campaign's transcription endpoint. Check the URL."` If its host name leads to an address the URL policy refuses, `error` is `"This campaign's own AI address leads to a private or local address, which this server doesn't connect to. Check it in the campaign's AI settings."`, and nothing is sent.

**Errors:**
- `403`: `"Per-campaign AI providers are turned off on this instance. An admin must enable them in Admin → AI models."`
- `400`: `"This campaign has no endpoint of its own, and it uses the instance default. An admin can test the endpoint in Admin → AI models."`

---

### `POST /api/campaigns/{campaign_id}/ai-settings/test-llm`

Tests the campaign's own summary model endpoint. It never tests the instance's. Limited to 10 requests a minute.

**Auth:** `require_gm`. An admin must have turned per-campaign AI on.

**Response `200`:** a failed test is still a `200`.
```json
{
  "ok": true,
  "response": "string",
  "elapsed_ms": 0,
  "provider": "string | null",
  "provider_pinned": "boolean | null",
  "gaps": ["string"]
}
```

On failure, `ok` is `false` and `error` holds the reason (at most 300 characters), with `provider`, `provider_pinned` and `gaps` alongside. If the saved URL is no longer accepted, `error` is `"Wayside Table refused this campaign's LLM endpoint. Check the URL."` and `gaps` is empty. If its host name leads to an address the URL policy refuses, `error` is `"This campaign's own AI address leads to a private or local address, which this server doesn't connect to. Check it in the campaign's AI settings."`, and nothing is sent.

**Errors:**
- `403`: `"Per-campaign AI providers are turned off on this instance. An admin must enable them in Admin → AI models."`
- `400`: `"This campaign has no endpoint of its own, and it uses the instance default. An admin can test the endpoint in Admin → AI models."`

---

### `POST /api/campaigns/{campaign_id}/analytics/share-token`

Creates a public analytics share token for the campaign, or replaces the current one. The old link stops working.

**Auth:** `require_gm`.

**Response `200`:**
```json
{ "share_token": "string", "share_url": "string" }
```

`share_url` is `{app_url}/analytics/share/{share_token}`.

**Errors:**
- `404`: `"Wayside Table can't find that campaign. Check the link and try again."`

---

### `DELETE /api/campaigns/{campaign_id}/analytics/share-token`

Revokes the public analytics share token. The link stops working at once.

**Auth:** `require_gm`.

**Response `204`:** no body.

**Errors:**
- `404`: `"Wayside Table can't find that campaign. Check the link and try again."`

---

### `GET /api/campaigns/{campaign_id}/discord-guilds`

Lists the Discord servers the bot shares with the signed-in GM's verified Discord link, for the server picker.

**Auth:** `require_gm`. The list depends on the caller's own Discord link, never on the campaign.

**Response `200`:**
```json
{
  "linked": true,
  "guilds": [{ "id": "string", "name": "string", "member_count": "integer | null" }]
}
```

A GM with no verified Discord link gets `{ "linked": false, "guilds": [] }`.

**Errors:**
- `502`: `"No Discord bot URL is set for this instance. An admin sets it in Admin → Discord."`
- `502`: `"Wayside Table couldn't reach the Discord bot. Check that the bot is running. Details: {details}"`
- `502`: `"The bot is older than this Wayside Table instance, and has no server picker. Upgrade it, or manually specify the server ID."`
- `502`: `"The bot answered with an error. Try again. Details: HTTP {status}"`

---

### `GET /api/campaigns/{campaign_id}/discord-guilds/{guild_id}/channels`

Lists the text and voice channels the bot can see in one of the GM's Discord servers, for the channel pickers.

**Auth:** `require_gm`. The bot checks that the caller's own linked Discord account is in that server.

**Path:** `guild_id` is the Discord server ID, as a string.

**Response `200`:**
```json
{
  "linked": true,
  "text_channels": [{ "id": "string", "name": "string" }],
  "voice_channels": [{ "id": "string", "name": "string" }]
}
```

A GM with no verified Discord link gets `{ "linked": false, "text_channels": [], "voice_channels": [] }`.

**Errors:**
- `404`: `"That server isn't one the bot can see you in."`
- `502`: the same four messages as `discord-guilds`, except the "older bot" one.

---

### `POST /api/campaigns/{campaign_id}/discord-test`

Tests one half of a campaign's Discord setup, the notification channel or the webhook, and reports the result. Limited to 10 requests a minute.

**Auth:** `require_gm`.

**Request body:**
```json
{
  "target": "channel | webhook",
  "guild_id": "string | null",
  "channel_id": "string | null",
  "webhook_url": "string | null"
}
```

`guild_id` and `channel_id` are at most 30 characters, `webhook_url` at most 500. A field left out falls back to the value stored on the campaign, so a GM can test an edit before saving it.

**Response `200`:** `{ "ok": true }` when the test message was sent, otherwise `{ "ok": false, "error": "string" }`. A failed test is still a `200`. For `channel`, the result is also saved as the campaign's Discord delivery status when the channel tested is the campaign's saved one, except when the bot can't be reached.

Messages in `error`:

- `target: "webhook"`: `"No Discord webhook URL to test."`, `"That is not a Discord webhook URL."`, `"Discord rejected the webhook (HTTP {status})."`, `"Wayside Table couldn't reach Discord. Try again in a minute."`.
- `target: "channel"`: `"No notification channel ID to test."`, a message that the ID must be digits only, `"No Discord bot URL is configured for this instance."`, `"Wayside Table couldn't reach the Discord bot. Check that the bot is running."`, a message that the bot is older than Wayside Table and has no channel test, `"The bot returned HTTP {status}."`, `"The bot returned an unreadable response."`, or the bot's own message.

**Errors:**
- `404`: `"Wayside Table can't find that campaign. Check the link and try again."`

---

### `GET /api/campaigns/{campaign_id}/highlights`

Lists the campaign's quote board: every approved quote across its sessions, newest first. Moments aren't included.

**Auth:** `require_campaign_member`.

**Query parameters:** `limit` and `offset` as in [Pagination](#pagination), and:

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `speaker` | string | No | Only this speaker's quotes (max 200 chars) |
| `best_only` | boolean | No | Only the lines of the night, default `false`. A vote that hasn't closed has no line yet |

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "session_id": "uuid",
    "session_title": "string | null",
    "speaker": "string | null",
    "text": "string",
    "timestamp_ref": "string | null",
    "created_at": "datetime",
    "is_best": false
  }
]
```

The `X-Total-Count` header carries the total. `is_best` is `true` for the session's line of the night, and `false` for every quote of a session whose vote is still open.

---

### `GET /api/campaigns/{campaign_id}/session-title-suggestions`

Returns the campaign's stored title suggestions for the next session. It never calls the language model, so it answers at once.

**Auth:** `require_campaign_member`.

**Response `200`:**
```json
{
  "suggestions": [{ "title": "string", "description": "string" }],
  "generated_at": "datetime | null"
}
```

`suggestions` is empty when none have been made.

**Errors:**
- `404`: `"Wayside Table can't find that campaign. Check the link and try again."`

---

### `POST /api/campaigns/{campaign_id}/session-title-suggestions/generate`

Queues a new set of next-session title suggestions. It runs in the background. Read the results with `GET .../session-title-suggestions`.

**Auth:** `require_gm`.

**Response `202`:**
```json
{ "detail": "Generation queued." }
```

**Errors:**
- `503`: `"No LLM endpoint is set. An admin sets one in Admin → AI models."`

---

### `GET /api/campaigns/{campaign_id}/storyline`

Returns the campaign's storyline.

**Auth:** `require_campaign_member`.

**Response `200`:**
```json
{
  "id": "uuid",
  "campaign_id": "uuid",
  "body": "string | null",
  "last_updated_session_id": "uuid | null",
  "generated_at": "datetime | null",
  "manually_edited_at": "datetime | null",
  "updated_at": "datetime",
  "body_links": [{ "target": "string", "id": "uuid", "campaign_id": "uuid" }]
}
```

`manually_edited_at` is set once a GM has edited the body by hand, which stops the automatic rebuild after each session. `body_links` lists only the `[[links]]` in `body` that the caller can open.

**Errors:**
- `404`: `"No storyline yet."`

---

### `PATCH /api/campaigns/{campaign_id}/storyline`

Replaces the storyline's body with the GM's own text. It creates the storyline if there isn't one. A hand edit stops the automatic rebuild.

**Auth:** `require_gm`.

**Request body:**
```json
{ "body": "string | null" }
```

A `null` or missing `body` changes nothing.

**Response `200`:** the storyline, as above.

---

### `POST /api/campaigns/{campaign_id}/storyline/append`

Queues a new chapter for each session with a summary that the storyline doesn't cover yet. A storyline a GM has edited keeps its text, and the chapter goes after it. One that nobody has edited is written again from every summary.

**Auth:** `require_gm`.

**Response `202`:**
```json
{ "detail": "Storyline chapter append queued." }
```

**Errors:**
- `409`: `"No session in this campaign has a summary yet."`

---

### `POST /api/campaigns/{campaign_id}/storyline/regenerate`

Queues a rebuild of the whole storyline from scratch, from the latest played or confirmed session that has a summary.

**Auth:** `require_gm`.

**Response `202`:**
```json
{ "detail": "Full storyline regeneration queued." }
```

**Errors:**
- `409`: `"No session in this campaign has a summary yet."`

---

### `GET /api/campaigns/{campaign_id}/unlinked-members`

Lists the imported member stubs that no user account has claimed yet.

**Auth:** `require_gm`.

**Response `200`:** a list.
```json
[
  {
    "id": "uuid",
    "display_name": "string",
    "role": "string",
    "character_name": "string | null",
    "character_pronouns": "string | null",
    "character_lore_entry_id": "uuid | null",
    "owner_assignments": [
      { "lore_entry_id": "uuid", "lore_entry_title": "string", "owner_role": "string" }
    ]
  }
]
```

`owner_assignments` is sorted by page title, then role.

---

### `POST /api/campaigns/{campaign_id}/unlinked-members/{unlinked_member_id}/assign`

Gives an imported member to a real account, with their character and wiki page ownership.

**Auth:** `require_gm`.

**Request body:** `{"user_id": "uuid"}`

The person joins with the imported role only when the campaign's **owner** assigns them. Assigned by any other GM, they join as a player.

**Response `201`:** the member, as in the members list.

- `400`: `"That user is already a member of this campaign"`
- `404`: `"Imported member stub not found"`, or `"Wayside Table can't find that person. Search for them again."` for somebody the member search couldn't offer this GM

---


---

## Campaign members

### `GET /api/campaigns/{campaign_id}/members`

Lists all members of a campaign. Requires campaign membership.

`email` is a member's account address and isn't every reader's to see (#677,
D275, amended by D285): it is present for a campaign's **GMs** (the GM role),
for its **owner** (`campaigns.owner_id`, whatever their role; a former owner
no longer) and for each person's **own** row, and `null` for every other
member when any other player reads the list. The same rule applies to the member
returned by `POST /members`, `PATCH /members/{user_id}`,
`PUT /members/{user_id}/role` and `POST /unlinked-members/{id}/assign`. No
other campaign or session response carries an address.

**Response `200`:**
```json
[
  {
    "user_id": "uuid",
    "display_name": "string",
    "email": "string | null",
    "avatar_url": "string | null",
    "role": "gm | player",
    "character_name": "string | null",
    "joined_at": "datetime"
  }
]
```

---

### `GET /api/campaigns/{campaign_id}/members/search?q=`

Finds accounts not yet in the campaign, for "Add someone" and "Attach to an
account". The campaign's GMs and owner only (`403` otherwise). Which accounts
it can find follows the instance's `member_search_scope` (`anyone` or
`played_with`).

`q` is a fragment of a display name, at most 200 characters (`422` beyond
that). Under two characters after trimming it answers `200` with `[]`, in either
scope, so a one-letter query never lists accounts; `%` and `_` match
themselves. At most 10 results, each
`{user_id, display_name, avatar_url, shared_campaign}`.

---

### `PATCH /api/campaigns/{campaign_id}/members/{user_id}`

Updates a member's character name. Members can only update their own record.

**Request body:**
```json
{ "character_name": "string | null" }
```

**Response `200`:** Updated `MemberResponse`.

**Error responses:**
- `403`: Attempting to update another member's record

---

### Characters

A member can run more than one character (#330). The list is embedded on
`MemberResponse.characters`, and these endpoints write it. All four are open to
the GM of the campaign or to the member themselves; a GM acting on somebody
else's character may set `lore_entry_id` but not `sheet_url` / `sheet_notes`,
and the member themselves is the reverse.

- `GET /api/campaigns/{campaign_id}/members/{user_id}/characters`
- `POST /api/campaigns/{campaign_id}/members/{user_id}/characters`
- `PATCH /api/campaigns/{campaign_id}/members/{user_id}/characters/{character_id}`
- `DELETE /api/campaigns/{campaign_id}/members/{user_id}/characters/{character_id}`
- `POST /api/campaigns/{campaign_id}/members/{user_id}/characters/{character_id}/activate`

**Character object:**
```json
{
  "id": "uuid",
  "name": "string",
  "pronouns": "string | null",
  "lore_entry_id": "uuid | null",
  "sheet_url": "string | null",
  "sheet_notes": "string | null",
  "heard_as": ["Vic", "Vick", "Nick"],
  "is_active": true,
  "position": 0
}
```

`heard_as` is what the transcriber writes when somebody says this character's
name (#579). Every whole-word, case-insensitive match in a session's transcript
is snapped to `name` after transcription, possessives included ("Vic's" becomes
"Viq's"); a word that merely starts with an alias isn't touched, so "Victor"
survives "Vic". It exists because the campaign vocabulary can't fix this:
Whisper won't overturn a common English word the audio genuinely matches,
whether the names are sent as an initial prompt or as hotwords. What each run
corrected is reported as `name_snaps` on its summarization run.

Always a list, never null: `[]` means nothing is listed. On `PATCH`, omitting
it or sending `null` leaves the stored list alone and `[]` clears it. Rejected
with `422` for more than 20 entries, an entry that is blank or longer than 50
characters after trimming, or the same entry twice (case-insensitively); with
`400` for an entry equal to the character's own name, or to another character's
name in the same campaign: that is a typo, not a rule, and honouring it would
rewrite every mention of the other character.

---

### `PUT /api/campaigns/{campaign_id}/sheets/{sheet_id}/level-waiting`

A GM of a campaign that levels by milestones marks a character's **next level as
waiting**, so its player can run Level up themselves (#1007). One level at a
time: the mark names the level after the sheet's own and counts only while it
does. No request body.

It is table state, not sheet content: the sheet's `version` doesn't move, no
sheet version is recorded, and no export carries it. The character's player
gets a `level_waiting` notification in the bell and nowhere else (no email, no
Discord). Calling it again while that level is already waiting changes nothing
and notifies nobody. There is at most **one** such row per player and
character: marking again after a take-back (or for a later level) makes the
existing row unread and dates it now, rather than adding another.

**Response `200`:** the sheet, as the reader sees it. `advancement.level_waiting`
is `true` for the GM and for the player; the player's `access.can_level` is then
`true` unless the GM has locked Level, and `advancement.level_why` says why not
when it isn't. `access.can_offer_level` tells a client whether this reader may
call this route at all.

Reaching the level clears the mark, whether the player does it or a GM does
(`POST …/level-up/apply`).

**Error responses:**
- `403`: not a GM: `"Only a GM says when a character can level up."`
- `409`: the campaign levels by XP; the character is at its last level; nobody
  plays the character; or the sheet isn't a finished character's

### `DELETE /api/campaigns/{campaign_id}/sheets/{sheet_id}/level-waiting`

The GM takes the mark back. Nothing is waiting, the player's Level up is
refused again (`403`, `"In this campaign the GM says when a character reaches a
level."`), and the bell's unread row about it is marked read. Taking back what
isn't waiting is a `200` too.

**Response `200`:** the sheet.

**Error responses:**
- `403`: not a GM

---

### `POST /api/campaigns/{campaign_id}/lore/{entry_id}/sheet/import/pathbuilder`

Import a Pathfinder 2e character from **Pathbuilder's build JSON** onto a
player character's page (#958, IS-429, D82). The page's sheet is made, or
updated: the same people who may make the page's sheet may import (a GM, or the
player of that character's page). The campaign must play Pathfinder 2e.

The server **never fetches Pathbuilder**: `pathbuilder2e.com` answers a server
with a Cloudflare challenge (403, `cf-mitigated: challenge`). The browser
fetches `https://pathbuilder2e.com/json.php?id=<code>` and posts what it got.
The browser's CSP allows that origin for the fetch: `connect-src 'self'
https://pathbuilder2e.com` in `webapp/frontend/nginx.conf`, the only origin
added.

**Request body (JSON, up to 1 MB):**

```json
{ "json": { "success": true, "build": { "...": "..." } }, "code": "484225" }
```

`json` is the build, as an object or its text. `code` (optional) is the short
Pathbuilder code, kept as provenance: `^[A-Za-z0-9_-]{1,40}$`.

**Query:** `commit=1` saves; without it nothing is saved (a **preview**).
`expected_version` (the `version` the preview answered) is required to commit
over an existing sheet. `replace=1` confirms replacing a sheet that didn't come
from this character (see `mode`).

**Response `200`:**

```json
{
  "mode": "create | update | replace",
  "committed": "boolean",
  "format": "json | sheet",
  "name": "string",
  "source_ref": { "kind": "pathbuilder", "id": "string | null", "name": "string", "format": "json | sheet" },
  "sheet_id": "uuid | null",
  "version": "integer | null",
  "needs_confirmation": "boolean",
  "data": { "<field path>": "value" },
  "values": { "ac": 21, "hp.max": 106 },
  "changes": [ { "path": "string", "label": "string", "from": "any", "to": "any" } ],
  "report": {
    "read": [ { "path": "string", "label": "string", "value": "any", "source": "string" } ],
    "not_read": [ { "source": "string", "value": "any", "reason": "string" } ],
    "warnings": [ "string" ],
    "entries": [ { "field": "feats", "label": "Feats", "name": "string", "status": "matched | text", "match": { "name": "string", "pack_name": "string" } } ],
    "checks": [ { "path": "ac", "label": "Armor Class", "theirs": 23, "ours": 21, "ok": false } ],
    "counts": { "read": 0, "not_read": 0, "warnings": 0, "entries": 0, "matched": 0, "text": 0 }
  },
  "sheet": "the sheet, as route #3 answers it (only when committed)"
}
```

- `mode`: `create` (the page has no sheet); `update` (the sheet's `source_ref`
  is this Pathbuilder character: same `id` when both have one, else the same
  name); `replace` (the page has a sheet from somewhere else: it needs
  `replace=1` to commit, and its earlier state stays in the sheet's history).
- An update replaces the rows an earlier import made and every value the
  import reads, and leaves rows a person added and everything the import does
  not read. The notes, place, invested and prepared state on a replaced row
  carry over to the new one. The hot half (current hit points, conditions)
  isn't touched.
- Feats, class features, items and spells are matched **by name** to the
  campaign's rules records (its system, the packs it may use, what the reader
  may see). `status: "matched"` rows carry the record's `ref`; `text` rows are
  kept as typed.
- `checks` hold the numbers Pathbuilder worked out against what Wayside Table
  works out from the imported sheet; a difference is also one `warnings` line.
- Parts of the sheet the GM has locked, and rows in a locked list, are left as
  they are and listed in `not_read` (a GM is never locked out).

**Error responses:**
- `403`: not a GM or the character's player
- `404`: no such page
- `409`: `replace=1` is needed (`detail` says so); or a stale
  `expected_version` (`{detail, current}`, as autosave's)
- `413`: the JSON is over 1 MB
- `422`: not JSON; not a Pathbuilder 2e build (`detail` says what is missing);
  the page isn't a player character's; the campaign doesn't play Pathfinder 2e
  (`detail` says which game it does); `expected_version` missing on a commit
- `503`: the server is busy reading other files; try again

### `POST /api/campaigns/{campaign_id}/lore/{entry_id}/sheet/import/pathbuilder/pdf`

The same import from **Pathbuilder's fill of the official fillable Pathfinder 2e
character sheet**. `multipart/form-data`, field `file`, a name ending `.pdf`, up
to 10 MB (judged on `Content-Length` and as the body arrives). The optional
Pathbuilder `code` is a query parameter; `commit`, `expected_version` and
`replace` are as above, and so is the response (`format` is `sheet`).

Only the PDF's form fields are read: nothing is rendered, no script runs, an
encrypted file is refused, and the file must have the official sheet's field
names. The sheet has room for two Lore skills; a build with more should be
imported from its JSON.

**Error responses:** as above, and
- `413`: over 10 MB
- `422`: not a PDF, an encrypted PDF, or a PDF that isn't a filled-in
  Pathfinder character sheet (`"This PDF isn't a filled-in Pathfinder character sheet."`)

---

### `POST /api/campaigns/{campaign_id}/characters/import/pathbuilder`

Makes a **new character** from Pathbuilder's build JSON (#1388): the same body and preview as the page's import. `commit=1` makes the page, the character and the sheet together. Requires campaign membership. `POST .../characters/import/pathbuilder/pdf` does the same from the filled-in PDF.

**Query:** `commit`; `for_user_id` (a GM's choice; the caller otherwise); `character_id` (a character with no page yet); `request_id` (uuid, the client's own id for this import: sent again after a lost answer, it answers with the character the first request made).

**Response `200`:** the page import's answer, with `new_page: true` and, once committed, `lore_entry_id` and `character_id`.

**Error responses:** as the page's import, and `409` when the named character already has a page.

---

### `GET /api/campaigns/{campaign_id}/sheets/{sheet_id}/upgrade?to=N`

**Update to version n** (#958, D83): what the definition's migrations would do
to this sheet. Saves nothing. **GM only** (`403` for anyone else, the sheet's
player included: "the GM applies them when ready"). Definitions are versioned
and never deleted, so a sheet on version 1 keeps reading with version 1 until
a GM chooses this; `SheetOut.definition.latest_version` says a newer one
exists, and `SheetOut.access.can_upgrade` says the reader may apply it.

`to` is a whole number from 2. A chain runs in order (v1 to v2 to v3, or a
direct v1 to v3 if the pack ships one: the fewest steps).

**Response `200`:**
```json
{
  "from_version": 1,
  "to_version": 2,
  "definition": { "id": "uuid", "name": "string", "version": 2 },
  "steps": [{ "from_version": 1, "to_version": 2, "note": "string | null" }],
  "changes": [
    {
      "op": "rename | move | default | drop | compute",
      "path": "background",
      "label": "Background",
      "from_path": "concept | null",
      "from_label": "Concept | null",
      "before": "value | null",
      "after": "value | null",
      "rows": 0,
      "dropped": false,
      "note": "string | null",
      "from_version": 1,
      "to_version": 2
    }
  ],
  "dropped": ["the changes with dropped: true"],
  "summary": "1 renamed, 1 dropped",
  "sheet_version": 7
}
```
Only what applies to this sheet is listed: an op with nothing to do here isn't.
`rows` counts list rows that move or go. A value that a rename or move would put
on one that is already there isn't written over: it is listed as `dropped`.

**Error responses:**
- `403`: not a GM (`"Only a GM can update a sheet to a new version."`)
- `404`: no active version `to` of this sheet's rules
- `422`: `to` isn't above the sheet's version; the definition doesn't say
  how to update from the sheet's version (the sheet reads as it is); the sheet
  is still being started; or an expression in a migration can't be worked out
  on this sheet (`errors: [{path, message}]`)

---

### `POST /api/campaigns/{campaign_id}/sheets/{sheet_id}/upgrade?to=N&expected_version=V`

Does it. The sheet as it was is kept as a `migration` version first (so a
value a `drop` removes is recoverable), then the migrated source half, the new
definition, and a second `migration` version summarized as "Updated to version
n: …". Putting either back from the versions list puts the old definition back
too (`POST …/versions/{id}/restore`; **GM only** across a definition version,
`403` for a player). Migrations touch the source half (`data`, `entries`,
`overrides`, audiences, locks); the table's hot half isn't versioned and is
left as it is.

The ops, in a definition's `migrations: [{from, to, note?, ops: [...]}]` (a
definition carries those that arrive at its own version, so `to` is its
`sheet.version`):

| `op` | Keys | Does |
|---|---|---|
| `rename` | `from_path`, `to_path` | the value, override, audience, lock and listed rows follow the field |
| `move` | `from_path`, `to_path`, `kinds?` | a value to another path, or only the rows of those entry kinds to another list |
| `default` | `path`, `value` | set only if the sheet has no value there |
| `drop` | `path` | the value leaves; it is listed and kept in the version made first |
| `compute` | `path`, `expr` | an expression (no dice) over the stored values as the ops before it left them |

Each op may carry a `note`. Paths are checked when a definition is uploaded:
writes against the new definition, reads against the version it migrates from.

**Response `200`:** the sheet (`SheetOut`), now on the new definition.

**Error responses:** as above, and
- `409`: `{detail, current}`: the sheet moved on since `expected_version`;
  `current` is the sheet as it is now

---

### Convert a sheet from another system (#958, IS-424, D5)

A page's sheet is saved for the game system of its definition. When the campaign
plays another system (`SheetOut.other_system` is then
`{ "campaign_system": { "id", "key", "short_name" } }`, sent only to a reader who
may edit the sheet, else `null`), the campaign's own AI can convert it into the
campaign's definition, as a **draft** the person reviews. A GM, or the player of
the character, may; the permission is the sheet's edit permission and never the
model's. Three routes, all under `/api/campaigns/{campaign_id}/lore/{entry_id}/sheet/convert`.

#### `GET …/sheet/convert`

Whether to offer it. `200`:

```json
{
  "offered": true,
  "reason": null,
  "detail": null,
  "from": { "id": "uuid", "key": "dnd5e", "short_name": "D&D 5e" },
  "to":   { "id": "uuid", "key": "pf2e",  "short_name": "PF2e" },
  "kind": "character | creature",
  "ai_configured": true
}
```

`offered: false` carries `reason` (`not_allowed`, `no_system`, `same_system`,
`no_target`: the campaign's game has no sheet of this kind) and a `detail`
sentence. With no AI, `offered` is true, `ai_configured` is false and `detail`
says AI is needed. `404` when the page has no sheet.

#### `POST …/sheet/convert/draft`

Asks the campaign's AI (its own model, `Admin → AI models` or the campaign's
AI settings) and answers the draft. **Saves nothing.** The prompt carries the old
sheet's values with labels from its definition, the numbers it worked out, its
lists, and the new definition's writable fields (key, label, what each takes:
type, range, choices, rank names) and lists (the kinds each takes). The request
asks for a `json_schema`: `values` (`path` limited to the new fields, `value` as
text, `confidence` high/medium/low, `note`, `from`) and `entries` (`field`,
`kind`, `name`, `confidence`, `note`, `from`). A model answer that can't be read
is asked for once more with the reason, then refused.

`200`:

```json
{
  "from": { "system": {…}, "definition": { "id", "version", "name" } },
  "to":   { "system": {…}, "definition": {…} },
  "sheet_id": "uuid",
  "version": 7,
  "needs_confirmation": true,
  "committed": false,
  "report": {
    "converted": [{ "path", "label", "value", "display", "spec": {"type", "choices?", "min?", "max?"},
                    "confidence": "high|medium|low|null", "note": "string|null", "from": ["label"],
                    "from_keys": ["old field"] }],
    "kept": [{ "path", "label", "value" }],
    "not_converted": [{ "source": "label", "value", "reason" }],
    "entries": [{ "field", "label", "kind", "name", "fields": {},
                  "status": "matched|text", "match": { "name", "pack_name" } | null,
                  "confidence", "note", "from", "from_keys" }],
    "hidden": ["label"],
    "warnings": [],
    "counts": { "converted", "not_converted", "entries", "matched", "text" },
    "locks": { "lost": ["label"], "blocked": false, "detail": "string|null" }
  },
  "usage": { "calls": 1, "prompt_tokens": 0, "completion_tokens": 0, "model": "string", "seconds": 0.0 }
}
```

Every value is held to the new definition with the importer's `fit`: what its
field refuses (type, range, choices, an unknown field, a list that takes no such
kind) is in `not_converted` with the reason, never saved. A value for a field
the GM locked isn't taken for anyone but a GM (`kept` has the locked values as
they were). Old values nothing took are in `not_converted` too. Entries are
matched by name to the new system's loaded rules (`status: matched`) or kept as
text. `locks.blocked` is true when a **non-GM** would shed a lock the new sheet
can't keep (see apply); the draft is still shown.

`from_keys` are the old fields and lists a value or entry was made from, empty
when that isn't known. `hidden` names the new fields that would get a narrower
audience because of them (#1704).

**Error responses:** `403` not the GM or the character's player; `404` no sheet;
`422` no AI (`"Converting a sheet needs the campaign's AI, and none is set up. …"`),
the sheet is already for the campaign's system, the campaign has no system or
the system has no sheet of this kind; `503` the model is unavailable or its
answer couldn't be read (`"The AI could not convert this sheet. Nothing has changed. Try again."`).

#### `POST …/sheet/convert/apply`

Converts the page's sheet to the draft the person accepted. **The model isn't
asked again**: every value and entry is checked afresh.

**Request body:** `{ "data": {path: value}, "sources": {path: [old field]}, "entries": [{field, kind, name, fields, from_keys}], "expected_version": 7, "replace": true }`

`sources` and each entry's `from_keys` are the draft's `from_keys`, sent back.
Both are optional.

The page's sheet row is moved to the new definition in place (a page has one
sheet): its values and entries replaced, its hot half (resources, rolls) and
overrides cleared, audiences and locks kept where the new definition has the
path or group. A value also takes the narrowest of its new field's audience and
those of the old fields it was made from (GMs only when none is narrowest); one
whose sources aren't known counts as made from everything the old sheet had an
audience for (#1704). The sheet as it was is written as a `conversion` version stamped
with the old system, then the new one as another; versions carry `system_id`,
and `GET …/versions` marks the old system's `{ "system": {id, short_name},
"restorable": false }`. Restoring one is `409`. `source_ref.converted_from`
keeps the old definition, sheet version, who and when, the old `source_ref`, the
original `locked_paths` and `locks_not_kept`.

**Response `200`:** `{ "committed": true, "sheet": SheetOut, "sheet_id", "version", "counts" }`

**Error responses:** `403`; `409` `{detail, current}` when `expected_version` is
stale; `409` when `replace` isn't true (`"…Confirm to go on."`); `409` when a
non-GM would shed a GM lock the new sheet can't keep (a locked path or group
the new definition lacks, a whole-sheet lock, or a definition-level lock the new
definition doesn't declare): `"A GM locked parts of this sheet (…) that a … sheet
can't keep. Ask your GM to convert it."` (a GM may); `422` a value no longer
fits (`errors: [{path, message}]`) or nothing is left to convert.

---

### `PUT /api/campaigns/{campaign_id}/members/{user_id}/role`

Makes a member a GM or a player (#644). **Owner only**, including on
themselves. Removing the last GM is allowed; the campaign then has no GM. A
change is written to the audit log (`campaign.member.role_changed`, with
`from` and `to`); setting the role a member already has is a no-op.

**Request body:** `{ "role": "gm | player" }`

**Response `200`:** the updated `MemberResponse`. `403` for anyone but the
owner; `404` if the user isn't a member.

---

### `DELETE /api/campaigns/{campaign_id}/members/me`

Leave a campaign voluntarily. Anyone but the owner may leave: the last GM
included, since #644. An open ownership offer to the leaver is canceled.

**Response `204 No Content`**

**Error responses:**
- `400`: Caller owns the campaign (transfer ownership first)

---

### `DELETE /api/campaigns/{campaign_id}/members/{user_id}`

Removes a member from the campaign (#644):

- **The owner** may remove any other member, GMs included.
- **A GM** may remove players only.
- **Nobody** removes the owner, or themselves (use `members/me`).

There is no last-GM rule. An open ownership offer to the removed member is
canceled.

**Response `204 No Content`**

**Error responses:**
- `400`: Removing yourself, removing the owner, or not a member
- `403`: Caller is neither a GM nor the owner, or a GM removing another GM

---

### `POST /api/campaigns/{campaign_id}/members/{user_id}/erase-recordings`

Queues the erasure of one member's recordings, transcript lines and quotes in
this campaign. This campaign's GM, or an instance admin. No body.

**Response `202 Accepted`.** The work happens in the worker, and whoever asked
gets an `erasure_finished` or `erasure_incomplete` notification at the end. A
failure is retried four times first.

- **Ask before they leave.** The member must still be in the campaign. Who they
  were is read at the request, so removing them, or deleting their account,
  while the erasure waits doesn't change what it reaches.
- **A recording still to be transcribed**, or being transcribed as this runs,
  leaves them out: the session keeps a note that the pipeline reads before it
  saves anything. For a recording in progress that means their whole track.
- **The words go first.** Files are deleted only once the redacted text is
  saved. One that won't delete is counted in the audit log
  (`wavs_not_deleted`), and running the erasure again finishes it. So is a
  Discord nickname that couldn't be taken out of a recording's list of speakers
  (`nicknames_not_removed`).

**Error responses:** `403`: not the GM or an admin · `404`: not a member

---

### `GET /api/campaigns/{campaign_id}/members/{user_id}/recordings`

What `POST …/members/{user_id}/erase-recordings` would remove if it ran now
(#778, `CA-203`), counted by **the erase's own plan**; the erase applies that
same plan, so this is its number rather than an estimate. Counts only. Same
authorization as the erase: this campaign's GM, or an instance admin.

```json
{
  "sessions": 12, "recordings": 11, "room_recordings": 1, "transcripts": 9,
  "quotes": 2, "foundry_chat": 0, "quotes_withheld": 0, "sessions_to_review": 0,
  "foundry_chat_withheld": 0, "recordings_not_ready": 0
}
```

`sessions` is every session the erase would change at all; `recordings` (the
member's per-speaker WAV is on disk), `room_recordings` (they are in a recording
of the whole room, whose audio goes with everybody's voices in it) and
`transcripts` (their lines would be redacted, in the transcript or in an earlier
version of it) split it, and one session can be in several. `quotes` is the quote
highlights it would delete, `foundry_chat` the Foundry messages it would clear.
The rest is what it would leave: `quotes_withheld`, `sessions_to_review` and
`foundry_chat_withheld` stand under a name of theirs but may be somebody else's,
and `recordings_not_ready` still hold their audio but aren't transcribed yet. A member with no verified Discord link has no WAV
that is theirs, so `recordings` is `0`; the erase skips audio for them too.

**Error responses:** `403`: not the GM or an admin · `404`: not a member

---

## Availability

Standing weekly availability and dated absences (#104), used to compute
per-member verdicts for candidate session times and to flag confirmed
sessions likely to fall below a campaign's `quorum_min_players`.

### `GET /api/campaigns/{campaign_id}/availability`

Returns per-member availability verdicts for a set of candidate session times. Requires campaign membership.

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `times` | array of datetime | Yes | Absolute instants (ISO-8601), repeated as `?times=...&times=...`. 1–50 values. |

Each verdict is computed in the member's own timezone against their declared
weekly availability windows and dated absences.

**Response `200`:**
```json
{
  "times": ["2026-08-03T19:00:00Z"],
  "members": [
    {
      "user_id": "uuid",
      "display_name": "string",
      "verdicts": ["available"]
    }
  ]
}
```

`verdicts` is aligned positionally with `times`. Each entry is one of:

| Verdict | Meaning |
|---------|---------|
| `available` | Inside a declared weekly window |
| `absent` | A dated absence overlaps the session's local date |
| `unavailable` | Has weekly windows declared, but none cover this instant |
| `unknown` | No weekly availability declared: no constraint |

**Error responses:**
- `422`: No `times` values provided, or more than 50

---

### `GET /api/me/availability`

Returns the caller's recurring weekly availability windows.

**Response `200`:**
```json
{
  "windows": [
    { "weekday": 0, "start_time": "18:00:00", "end_time": "22:00:00" }
  ]
}
```

`weekday` is `0`=Monday .. `6`=Sunday. Times are in the caller's own timezone.

---

### `PUT /api/me/availability`

Replaces the caller's entire weekly availability set (up to 100 windows).

**Request body:**
```json
{
  "windows": [
    { "weekday": 0, "start_time": "18:00:00", "end_time": "22:00:00" }
  ]
}
```

- An `end_time` before `start_time` is on the next day: `20:00` to `01:00` runs past midnight. The two can't be the same.

**Response `200`:** Updated `WeeklyAvailabilityResponse` (same shape as GET).

---

### `GET /api/me/absences`

Returns the caller's recorded absences, earliest first.

**Response `200`:**
```json
[
  { "id": "uuid", "start_date": "2026-08-01", "end_date": "2026-08-10", "note": "string | null" }
]
```

---

### `POST /api/me/absences`

Records a dated absence for the caller.

**Request body:**
```json
{
  "start_date": "2026-08-01",
  "end_date": "2026-08-10",
  "note": "string | null"
}
```

- `end_date` must be on or after `start_date`.
- `note` is optional, max 500 characters.

**Response `201`:** Created `AbsenceResponse`.

---

### `DELETE /api/me/absences/{absence_id}`

Deletes one of the caller's absences.

**Response `204 No Content`**

**Error responses:**
- `404`: Absence not found (or belongs to another user)

---

## Sessions

### `GET /api/campaigns/{campaign_id}/sessions`

Lists all sessions for a campaign. Requires campaign membership.

**Response `200`:** Array of `SessionListItem` objects:
```json
[
  {
    "id": "uuid",
    "campaign_id": "uuid",
    "title": "string | null",
    "scheduling_mode": "vote | direct | tentative",
    "status": "proposed | confirmed | completed | cancelled",
    "confirmed_time": "datetime | null",
    "created_at": "datetime"
  }
]
```

---

### `POST /api/campaigns/{campaign_id}/sessions`

Creates a new session. Requires GM role.

**Request body:**
```json
{
  "title": "string | null",
  "description": "string | null",
  "scheduling_mode": "vote | direct | tentative",
  "proposed_times": ["datetime"]
}
```

**`proposed_times` constraints:**
- `vote` mode: 2–5 datetime values
- `direct` mode: exactly 1 datetime value
- `tentative` mode: 0 or 1 datetime values

For `direct` mode, the session is immediately `confirmed` and Discord notifications are scheduled. For `vote` mode on a bot-connected campaign, the bot is notified to post a vote message.

`tentative` is the only mode that may be created with **no** time (#727): a
one-shot pencilled in as "Sat 4 Oct, afternoon" has a description of a date and
no date, and it still has to be a session on the board. It is `proposed` with
no time slots; `POST …/confirm` refuses it until a time exists, and the GM adds
one with the ordinary `proposed_times` PATCH. The other two modes can't:
`direct` confirms the session at `proposed_times[0]` as it creates it, and a
vote with nothing to vote on isn't a vote.

**Response `201`:** Full `SessionResponse` object.

---

### `GET /api/sessions/{session_id}`

Returns full session details including time slots and transcript data. Requires campaign membership.

**Response `200`:**
```json
{
  "id": "uuid",
  "campaign_id": "uuid",
  "title": "string | null",
  "description": "string | null",
  "scheduling_mode": "vote | direct | tentative",
  "status": "proposed | confirmed | completed | cancelled",
  "confirmed_time": "datetime | null",
  "recording_url": "string | null",
  "transcript": "string | null",
  "summary": "string | null",
  "transcript_updated_at": "datetime | null",
  "transcript_trashed_at": "datetime | null",
  "transcript_permanent_deletion_at": "datetime | null",
  "audio_processing_status": "processing | ready | failed | trashed | approved | null",
  "audio_processing_error": "string | null",
  "post_session_tasks": {
    "campaign_storyline": {
      "status": "queued | running | succeeded | failed | skipped",
      "error": "string | null",
      "at": "datetime"
    },
    "journal_entry": { "...": "same shape" },
    "title_suggestions": { "...": "same shape" },
    "recap_email": { "...": "same shape" }
  },
  "processing_wait": {
    "kind": "asr | llm",
    "position": 3,
    "estimated_seconds": 1200,
    "since": "datetime"
  },
  "transcript_feedback_counts": {
    "accurate": 0,
    "issues": 0,
    "wrong": 0
  },
  "at_risk": false,
  "created_by": "uuid",
  "created_at": "datetime",
  "time_slots": [
    { "id": "uuid", "proposed_time": "datetime", "created_at": "datetime" }
  ]
}
```

`post_session_tasks` (#380) carries a status for the four downstream tasks that
had none: the campaign-storyline rebuild, the journal entry, the next-session
title suggestions and the party-wide recap email. The other two of the six
report through `audio_processing_status` and `lore_generation_status`, and are
deliberately not duplicated here.

It is `null` when this session's fan-out predates the column, and a **missing
key** means "no record", never "failed". `skipped` is a deliberate no-op (the
campaign is archived, journal entries are off, the storyline was hand-edited)
and is distinct from `failed`, whose `error` says what went wrong.

`transcript_feedback_counts` is the table's answers to "Does this look right?"
about the summary (D96, see
[`PUT …/transcript-feedback`](#put-apisessionssession_idtranscript-feedback)).
It is **GM-only**: a counts object for a GM (zeros before anyone has answered)
and `null` for everyone else. `my_feedback` is the caller's own answer (
`"accurate" | "issues" | "wrong"`, or `null` if they haven't given one) for
any member. Both are set on the session **detail** endpoint only.

**A transcript in the trash (#680).** The retention sweep puts an expired
transcript in the trash instead of destroying it. While it is there `transcript`
is null for everyone, GMs included; a GM also gets `transcript_trashed_at`
(since when) and `transcript_permanent_deletion_at` (when the sweep destroys
it, unless it is restored or the campaign's window is lengthened first).
Both are null for anyone who isn't a GM of the campaign, and for a
transcript that isn't in the trash. A trashed transcript is in no search, no
export and no prompt, and `PATCH /api/sessions/{id}` answers `409` to a
non-null `transcript` while it is there. The summary, the highlights and the
event log are unaffected.

`processing_wait` is null except while this session's processing is queued
behind a provider's concurrency cap (#356); the ordinary case is null. It is
set only on the session **detail** endpoint, not in list responses. See
docs/OPERATIONS.md → "AI Concurrency Caps". With `"unanswered": true` the
recording waits for a transcription server that is off, and its place in the
queue means nothing (#1877).

`at_risk` is `true` when this session is `confirmed` and its projected
attendance (based on member availability and votes/absences) falls below the
campaign's `quorum_min_players`. Always `false` for non-confirmed sessions or
campaigns with no quorum configured. Computed by the `poll_session_at_risk`
Celery Beat task (#104), which also warns the GM once per confirmed time.

---

### `PATCH /api/sessions/{session_id}`

Updates editable session fields. Requires GM role.

**Request body (all optional):**
```json
{
  "title": "string | null",
  "description": "string | null",
  "proposed_times": ["datetime"],
  "reschedule_time": "datetime | null",
  "summary": "string | null",
  "transcript": "string | null"
}
```

- `proposed_times` replaces all slots on a non-confirmed session.
- `reschedule_time` moves a confirmed session to a new time and reschedules all reminder tasks.
- `summary` / `transcript` let a GM hand-edit the AI-generated text before approving it. See "Editing the transcript" below for what a hand edit does to the persisted `transcript_segments` rows.

**Response `200`:** Updated `SessionResponse`.

**Error responses:**
- `400`: Using `proposed_times` on a confirmed session, or `reschedule_time` on a non-confirmed session

---

**Editing the transcript.** Since #335, every transcribed utterance is also
persisted as its own row in `transcript_segments`; the `transcript` field
above is a rendered *view* of those rows
(`transcript_assembly.render_transcript_from_rows`). Writing `transcript` through
this endpoint doesn't write back to the rows; a GM's hand edit and the rows
can diverge, and nothing here reconciles them automatically.

That divergence is detected, not prevented, at the point where it matters: a
row-derived operation (member erasure) compares the stored
`transcript` byte-for-byte against a fresh render of the rows before it acts.
If they still match: nobody has hand-edited this transcript since it was
last generated or reprocessed; the rows are redacted and the transcript is
re-rendered from them, so the two stay identical. If a GM *has* edited the
transcript, the rows are still redacted (so they remain an accurate record for
any future query or reprocessing), but the visible text is redacted in place
instead of being overwritten by a fresh render; using the speaker labels
resolved from the rows, so a speaker renamed since the edit is still caught,
not only whatever label a plain string match against the current text would
find. Either way, both the rows and the visible text are updated by every
erasure; neither is authoritative and left to drift.

This is a deliberate third option, distinct from the two #335 originally
weighed; "edits write back to rows" and "the blob overrides the rows, which
are then frozen as provenance". The rows are never discarded to protect a
hand edit, and a hand edit is never silently thrown away by a re-render from
rows.

---

### `DELETE /api/sessions/{session_id}`

Cancels a session (sets status to `cancelled`). Requires GM role. A canceled session is no longer selected by the reminder poller, so no further reminders fire. A session that has been played is refused with `400`. On bot-connected campaigns, the bot is notified.

**Response `204 No Content`**

**Error responses:**
- `400`: Session is already canceled

---

### `POST /api/sessions/{session_id}/confirm`

Confirms a proposed session. Requires GM role. Schedules Discord reminder notifications.

**Request body:**
```json
{ "time_slot_id": "uuid | null" }
```

- **Any mode:** `time_slot_id` names the time to confirm. A GM can name any of the session's times, including one that isn't the leading time (#1567, v5.4.0).
- **Vote mode:** `time_slot_id` is required.
- **Direct and tentative modes:** omit `time_slot_id` and Wayside Table uses the single slot.

**Response `200`:** Updated `SessionResponse` with `status=confirmed` and `confirmed_time` set.

**Error responses:**
- `400`: the session isn't `proposed` (`"Cannot confirm a session with status '<status>'"`), the slot isn't one of the session's (`"Time slot not found for this session"`), a vote-mode session has no `time_slot_id` (`"Vote-mode sessions require a time_slot_id to confirm"`), or a tentative session has no time (`"No time slots found for this session"`)

---

### `POST /api/sessions/{session_id}/lore-proposals/generate`

Queues generation of AI page suggestions for a session from its stored
summary and transcript. Requires GM role. Wayside Table runs it in the background.
Poll `lore_generation_status` on the session to see when the suggestions are
ready.

This works on sessions already played, as long as transcript context is
available.

**Response `202`:**
```json
{ "detail": "Lore generation queued." }
```

**Error responses:**
- `400`: `"This session doesn't have a summary or transcript to analyze yet."`
- `409`: `"Wayside Table is already generating lore for this session."` A run is in progress.
- `503`: `"Wayside Table couldn't start lore generation. Nothing was lost. Try again in a few minutes."` The task queue was unreachable.
- `503`: `"No LLM endpoint is set. An admin sets one in Admin → AI models."`

---

### `GET /api/sessions/{session_id}/summarisation-runs`

Every summarization of this session, newest first, with the beats (extracted
events) each run produced and the code validator's verdict on each one
(#332, #333, #424). Requires GM role.

Reprocessing a session appends a new run rather than replacing the old one,
so a session can have more than one entry here; comparing two runs over the
same audio is a real use case, not noise to be collapsed away.

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "created_at": "datetime",
    "model": "string | null",
    "beats_extracted": 4,
    "beats_valid": 3,
    "extraction_passes": 1,
    "used_beats": true,
    "unsupported_sentences": 0,
    "schema_degraded": false,
    "hallucinations_dropped": 143,
    "hallucination_drops": {"artefact": 119, "prompt_echo": 24},
    "transcription_losses": {
      "clips": 2,
      "seconds": 41.5,
      "speech_seconds": 9120.0,
      "spans": [[3106.9, 3124.0], [3130.2, 3154.6]]
    },
    "name_snaps": {"Viq": 22, "Idani": 5},
    "vocabulary_style": "hotwords",
    "summary_length": "standard",
    "summary_instructions": "string | null",
    "summary_settings_changed": false,
    "windows_failed": [3],
    "truncated": false,
    "speaker_legend": [],
    "beats": [
      {
        "id": "uuid",
        "t_start": 12.0,
        "t_end": 34.0,
        "range_label": "string",
        "actors": ["string"],
        "kind": "string",
        "summary": "string",
        "narrated": false,
        "verified": true,
        "repairs": [],
        "problems": [],
        "evidence": [
          {
            "seconds": 12,
            "timestamp": "00:00:12",
            "speaker": "string | null",
            "text": "string | null"
          }
        ]
      }
    ]
  }
]
```

`used_beats: false` means this run fell back to prose: chronology and
attribution were trusted rather than checked, and `beats` is empty because
there were none, not because none were found. A beat's `problems` can quote
transcript content, including a line another member has since had erased, so
this isn't player-visible.

`hallucinations_dropped` is how many segments the hallucination filter removed
before this run read the transcript (#569): Whisper's caption credits, bare
"Thank you.", lone dots, decoder loops, and terms echoed back out of the
vocabulary prompt. `hallucination_drops` is the same figure split by rule
(`artefact`, `repetition`, `prompt_echo`, `script_mismatch`, `no_speech`); it is
`null` for a run that didn't transcribe, where `{}` would claim the filter ran
and found nothing. Counts only: the dropped lines are never stored or logged.

`transcription_losses` is the speech missing from the transcript because the
speech server refused it (#1609): how many clips, how many seconds of the
`speech_seconds` sent, and when the first 50 of them were (`spans`, in seconds
from the start of the recording). It names nobody. `null` when nothing was lost.
A run that loses more than a quarter of the speech fails instead.

`name_snaps` is which character names this run's transcript had to be corrected
to, and how often (#579); `{"Viq": 22}` means 22 mentions were written as one
of the misspellings listed in that character's `heard_as` and snapped back. A
large number is a name the transcriber never once got right; a name that stops
appearing is one it has learned to hear, or an alias worth deleting. `null` for
a run that didn't transcribe (a re-summarization reads a transcript that was
corrected on the run that produced it); `{}` means the step ran and found
nothing to fix.

`vocabulary_style` is which mechanism the campaign's proper nouns were sent to
the transcriber in (#577): `"initial_prompt"`, `"hotwords"`, or `"none"` for a
run that transcribed with no vocabulary bias at all. `null` means the run
recorded nothing (it predates the column, or it didn't transcribe, since a
re-summarization reads a transcript somebody else's ASR produced). Treat it as a
free-form string rather than a closed set: the styles belong to the provider
layer and a client written against three of them must not break on a fourth.
The count of terms isn't carried here, so a run whose campaign wiki was empty
records the style it would have used. Which style a deployment sends is set with
`QB_ASR_VOCABULARY_STYLE`: see `docs/OPERATIONS.md` → "Which field the campaign
names ride in on".

`windows_failed` is which extraction windows the summarizer never returned
anything for, by index (#572). Beat extraction reads a session in consecutive
windows, and one that failed every call in every pass is a stretch of the
session the summary doesn't cover: on the run that motivated this it was
window 4 of 5, the payoff, and the only trace was a worker log line ending in
the provider's empty error message. The summary itself now says so in a plain
sentence naming the time range; this is the same fact in a form a client can
count. `null` means the run recorded nothing: it predates the column, or its
summary was written as prose rather than from beats (`used_beats: false`), which
reads the whole transcript in one piece and so has no windows to lose. `[]` is
the stronger claim that every window was read.

**GM corrections (#424).** A run a GM recomposed (see `…/recompose` below)
carries `recomposed_from_run_id` (the run whose beats were corrected),
`corrected_by_id` (who asked) and `previous_summary` (the session summary it
replaced, hand edits included). Its beats are copies of that run's beats; each
one a GM corrected has `gm_action` (`"struck"` or `"rewritten"`) and
`gm_original_summary`, the model's wording. A rewritten beat keeps the
validator's `problems` and `verified` exactly as they were, even though it is
narrated: the GM vouched for it, the machine didn't. Struck beats appear in
`beats` but anchor nothing. All five fields are `null` on a pipeline run.

Two more per beat since #607, independent of `gm_action`: `gm_original_kind` is
the model's kind on a beat a GM relabeled (its `kind` is then the GM's; `null`
when the kind is the model's own), and `gm_emphasised` is `true` on a beat a GM
marked as one the summary must include; narrated whatever `verified` says,
like a rewrite, with its `problems` kept. `null` and `false` on a pipeline run.

Sessions summarized before beats were persisted (before #332) return an empty
list, not an error; nothing was recorded for them and a plausible
re-derivation would produce rows that look authoritative and aren't.

---

### `GET /api/sessions/{session_id}/summarisation-runs/latest`

The run behind the summary on the session; the common "what is
this summary made of" case, without a client fetching every historical run
to answer it. Requires GM role.

**Response `200`:** One run object, same shape as an entry in the list above.
`summary_settings_changed` is worked out here only: `true` when the campaign now
asks for another length or other instructions than this run was written with.

**Error responses:**
- `404`: No summarization run has been recorded for this session (sessions summarized before this was tracked have none)

---

### `GET /api/sessions/{session_id}/event-log`

Every **verified** event of this session's most recent summarization, timestamped
and in chronological order (#568). Requires campaign membership: see the
visibility note below.

This is the complete counterpart to `sessions.summary`. The summary is composed
from at most 36 events (14 for a short summary, 60 for a long one, #1869),
because `COMPOSE_SYSTEM_PROMPT` asks for both "3-7 paragraphs" and (since #423) "every event in the list must be represented", and
those only agree while a session yields a few dozen. On one measured session the
local model verified 59 events and compose left 12 out; hosted models verified 84
to 93 and wrote 10,000-character "summaries" nobody would skim. Capping the prose
is only acceptable because nothing is lost by it, and this is where the rest of
them are.

Computed on read from the stored `session_beats` rows rather than rendered once
and stored, so it can't drift from the beats the run actually recorded.

**Response `200`:**
```json
{
  "run_id": "uuid | null",
  "created_at": "datetime | null",
  "events": [
    {
      "timestamp": "00:12:03",
      "range_label": "00:12:03-00:12:40",
      "kind": "reveal",
      "actors": ["Kira"],
      "summary": "The amphora turned out to be a mimic"
    }
  ]
}
```

`timestamp` is the first transcript line the event cited, where to go and look,
not where the model claimed it was. After #333's re-anchoring the two usually
agree, and where they don't the citation is the value that was checked.
`range_label` covers the whole event and repeats `timestamp` on both sides for a
point event. `kind` is one of `combat`, `decision`, `reveal`, `travel`, `social`,
`other`; treat it as a presentation hint, since anything else the extractor
returned was normalized to `other`. `actors` is empty for an event with no
attributable actor, which a client should render as "unclear" rather than as
nobody.

**Never carries a beat the validator rejected.** That is the whole of the
difference in audience between this and `summarisation-runs`: a rejected beat's
`problems` quote transcript content, including a line another member may since
have had erased, which is why the run detail is GM-only. This endpoint surfaces
neither the rejected beats nor the run's internals.

**Visibility mirrors the summary's, deliberately.**
`build_session_response` returns `summary` to every campaign member with no gate;
unlike `transcript` and `beat_notes`, which it nulls for non-GMs, and unlike
`content_approved_at`, which gates the Discord repost and the published quotes
rather than the API read. So this endpoint is member-readable too. A rule that
showed a player the prose about an event but withheld the line saying when it
happened would be an accident rather than a policy.

`events: []` with a null `run_id` for a session that was never summarized,
including every session summarized before beats were persisted (#332); `events:
[]` with a `run_id` for a run whose every beat failed validation; there *was* a
summarization, it produced nothing anyone could confirm. Either way a client
should render nothing at all rather than an empty heading. Deliberately not a
404: "no log" is a fact about the session, and a client that had to catch a
rejection to learn it couldn't tell it from a request that went wrong.

**After a GM's corrections (#424)** the log is rendered for the reader. Every
entry carries `beat_id`, which is what a correction names. A player sees a
rewritten event as its corrected text and never receives a struck one, not
the event, and not the words a rewrite replaced. A GM additionally gets
`gm_action` (`"struck"`, `"rewritten"` or `null`) and `original_summary` (the
model's wording of a rewritten event); struck events are listed for a GM only
if they would have been listed before the strike. Both fields are always `null`
for a player. A rewritten event is listed even if the model's version failed
validation, because it is in the summary now.

**Relabels and emphasis (#607)** follow the same split. Everyone gets the
result: `kind` is the GM's label, so an event relabeled as a table note comes
back as `table_admin` (and is folded like any table note) and one relabeled as
story comes back as its story kind. An emphasized event is listed even if the
model's version failed validation. A GM additionally gets `original_kind` (the
model's kind, on a relabeled event, else `null`) and `emphasised` (`true` or
`false`); both are always `null` for a player.

---

### `POST /api/sessions/{session_id}/summarisation-runs/{run_id}/recompose`

Correct the events behind a summary and compose it again (#424). Requires GM
role.

For errors that are true to the transcript, which no model or detector can
catch. A GM who misspoke ("You're in Ironroot Hold", meaning "you were")
produced an event that verified because it was said; this is how they fix it.

**Request body:**
```json
{
  "corrections": [
    { "beat_id": "uuid", "action": "strike" },
    { "beat_id": "uuid", "action": "rewrite", "summary": "The party had left Ironroot Hold" },
    { "beat_id": "uuid", "action": "relabel", "kind": "table_admin" },
    { "beat_id": "uuid", "action": "emphasise" }
  ]
}
```

An empty `corrections` list is a plain regenerate from the same events.

**Or apply the saved corrections (D31):** `{"use_pending": true}` in place of
the list composes from the session's saved corrections
(`…/pending-corrections`, below). The job deletes them in the same transaction
as it writes the new summary, and only then; a failed, superseded or
overtaken job leaves them saved. `use_pending` with a non-empty `corrections`
list is a `422`, as is `use_pending` with nothing saved; saved corrections made
against a run other than this one, or other than the session's latest, are a
`409` (stale). A list sent in the body leaves any saved corrections untouched.

The actions:

- `strike`: keep the event out of the summary.
- `rewrite` (with `summary`, at most 500 characters): the event's corrected text.
- `relabel` (with `kind`, #607): switch the event between story and table note:
  `table_admin` makes it a table note, which is never narrated; any other kind
  in `combat`, `decision`, `reveal`, `travel`, `social`, `other` makes it story.
  The model's kind is kept as `gm_original_kind`.
- `emphasise` (#607): the summary must include this event. It is composed **on
  top of** the compose cap (it never takes one of the time-stratified slots),
  marked as essential in the compose input, and required by the dropped-event
  retry.
- `unemphasise` (#607): take off an emphasis carried over from an earlier
  regenerate.

One event may be named by several entries when they go together: **at most one
of each action**, a **`strike` alone** (it excludes every other action), and
**no emphasis on an event that ends up a table note** (whether this request
relabels it or it already is one) or on a struck event not rewritten back. A
`strike` or a relabel to `table_admin` drops an emphasis the event carried over,
since it can no longer be narrated. `summary` is for `rewrite` only and `kind`
for `relabel` only.

**Response `202`:** the job's status (same shape as `GET …/summary-recompose`
below), with `status: "pending"`.

What the job does, asynchronously in a Celery task:

- **The named run is never changed.** A new run is written: a copy of its beats
  with the corrections applied, `recomposed_from_run_id` and `corrected_by_id`
  set, and `previous_summary` holding the summary being replaced.
- **Compose only**: no re-extraction and no transcription, with the header
  built exactly as `process_audio` builds it, from the *source run's* stored
  speaker legend, through the same compose step the pipeline uses.
- Struck beats are copied with `gm_action: "struck"` and never reach compose. A
  rewritten beat is composed from its new text even if the original failed
  validation.
- A relabeled beat is copied with its new `kind` and `gm_original_kind`; an
  emphasized one with `gm_emphasised: true`, and it is composed even if it failed
  validation. Both carry over to the next regenerate, as strikes and rewrites do.
- On success `sessions.summary` is replaced, the status becomes `done` with the
  new run's id, and the same downstream tasks a hand edit fires (storyline,
  journal, title suggestions) are queued. On failure `sessions.summary` is left
  exactly as it was and the status becomes `failed` with the reason.
- If the session is summarized again (an admin reprocess) while the job runs,
  the job fails rather than overwriting the newer summary.

**Approval doesn't block this.** It mirrors a hand edit: `PATCH` can change an
approved summary without withdrawing approval, so a regenerate can too. As with
a hand edit, the summary already posted to Discord isn't changed; withdraw
approval (`POST …/unapprove`) and approve again to repost it.

**Error responses:**
- `404`: The run doesn't belong to this session
- `409`: A recompose is already pending for this session and isn't yet stale
  (30 minutes). A pending job older than that may be superseded; its worker
  discards its result if it ever finishes.
- `422`: A correction names a beat that isn't this run's, gives one beat the
  same action twice, pairs a strike with anything else, pairs `emphasise` with
  `unemphasise`, emphasizes an event that ends up a table note or stays struck,
  rewrites with empty text or more than 500 characters, sends `summary` on any
  action but `rewrite` or `kind` on any action but `relabel`, relabels to an
  unknown kind or the kind the event already has, emphasizes what is already
  emphasized or un-emphasizes what isn't, strikes a beat already struck, or
  leaves nothing narratable at all
- `503`: The task broker was unreachable; the status is set to `failed` and
  nothing else changes

---

### `GET /api/sessions/{session_id}/summary-recompose`

Where this session's summary recompose job is (#424). Requires GM role. The
session page polls this while `status` is `pending`.

**Response `200`:**
```json
{
  "status": "pending | done | failed | null",
  "error": "string | null",
  "requested_at": "datetime | null",
  "run_id": "uuid | null",
  "stale": false
}
```

`status` is `null` when no recompose was ever asked for. `run_id` is the run
the last successful job wrote. `stale` is `true` for a job pending longer than
30 minutes, which a new request may supersede.

Its own endpoint rather than fields on `SessionResponse` (where the lore run's
status lives) because the job is GM-only and `error` can quote a provider's
reply, while `SessionResponse` is read by every member.

---

### `POST /api/sessions/{session_id}/summarisation-runs/{run_id}/restore-previous-summary`

Put back the summary a recompose replaced (#424). Requires GM role. Sets
`sessions.summary` to that run's `previous_summary`; the run itself isn't
changed. Queues the same downstream tasks as a hand edit. The same approval
rule as the recompose: none. Recorded as a `put_back` summary version (below).
Kept for the old session page; `…/summary-versions/{id}/put-back` replaces it.

**Response `200`:** `{"detail": "The summary from before was restored."}`

**Error responses:**
- `404`: The run kept no earlier summary (every pipeline run), or isn't this session's
- `409`: A recompose is pending for this session

---

### `GET /api/sessions/{session_id}/pending-corrections`

The session's saved corrections (D31): the pending set a regenerate will
apply, kept on the server so a reload, another device or another GM of the
campaign sees the same list. One set per session, shared by every GM; each
correction says who made it. Requires GM role.

**Response `200`:**
```json
{
  "base_run_id": "uuid | null",
  "stale": false,
  "corrections": [
    {
      "beat_id": "uuid",
      "action": "strike | rewrite | relabel | emphasise | unemphasise",
      "summary": "string | null",
      "kind": "string | null",
      "created_by": { "id": "uuid", "name": "Dana Whitlock" },
      "created_at": "datetime",
      "updated_at": "datetime"
    }
  ],
  "updated_at": "datetime | null"
}
```

Oldest first. `base_run_id` is the run the corrections were made against; the
session's latest when the first was saved. `stale` is `true` once the session
has a newer run (a reprocess, or another regenerate): the corrections belong
to an older summary, and can be seen and discarded but not added to or
applied. `created_by` is `null` once the account has gone. Empty set:
`base_run_id` and `updated_at` are `null`.

---

### `PUT /api/sessions/{session_id}/pending-corrections/{beat_id}`

Replace one beat's saved corrections (D31). Requires GM role.

**Request body:**
```json
{ "corrections": [ { "action": "rewrite", "summary": "The party had left Ironroot Hold" } ] }
```

The same fields as a recompose correction, less `beat_id` (the URL's). An empty
list clears the beat, that is Undo. A correction already saved with the same
action and text keeps its maker and time; a changed one takes the editor as
its maker.

Every save validates the **whole** saved set, with this change, by the rules a
recompose applies, so the saved set is always one a regenerate would accept.

**Response `200`:** the whole set, as `GET` returns it.

**Error responses:**
- `404`: The session has no summarization run
- `409`: A recompose is running; or the saved set is stale (only clearing a
  beat, or `DELETE`, is allowed then)
- `422`: The set with this change is one a recompose would refuse; `detail`
  says why (the same sentences as the recompose's `422`)

---

### `DELETE /api/sessions/{session_id}/pending-corrections`

Discard every saved correction on the session (D31). Requires GM role.
Idempotent. **Response `204`.**

---

### `GET /api/sessions/{session_id}/summary-versions`

Every text the session's summary has held (IS-379, D51), newest first. Requires
GM role. `sessions.summary` stays the one text every reader uses; this is its
history. Every writer of it records a version in the same transaction: the
pipeline (`pipeline`), a regenerate (`rewrite`), a hand edit that changed the
words (`gm_edit`), a put-back (`put_back`), an import (`import`); texts from
before versions were kept are `legacy`. A member's erasure doesn't touch
versions (D94).

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "source": "pipeline | rewrite | gm_edit | put_back | import | legacy",
    "created_at": "datetime",
    "created_by": { "id": "uuid", "name": "Dana Whitlock" },
    "restored_from_id": "uuid | null",
    "correction_count": 2,
    "run_id": "uuid | null",
    "showing": true,
    "preview": "The first ~160 characters…"
  }
]
```

`showing` is `true` on the newest only. `created_by` is `null` for the
pipeline, an import's history and the upgrade's backfill. `correction_count`
is set on `rewrite` versions (0 for a plain regenerate); `run_id` on `pipeline`
and `rewrite`; `restored_from_id` on `put_back`, when the original is known.

---

### `GET /api/sessions/{session_id}/summary-versions/{version_id}`

One version, with the same fields plus its whole `text`. Requires GM role.
`404` if it isn't this session's.

---

### `POST /api/sessions/{session_id}/summary-versions/{version_id}/put-back`

Show an earlier version again (IS-379, D51). Requires GM role.

**Request body:** `{"expected_updated_at": "datetime"}`: required; the
session's `updated_at` as the page last saw it (#403).

Writes the version's text to `sessions.summary`, appends a `put_back` version
with `restored_from_id`, stamps `updated_at`, and queues exactly what a hand
edit queues. A version whose text already is the summary (the one showing, or
an older copy of the same words) is a no-op: nothing is written or queued.

**Response `200`:**
```json
{ "changed": true, "version": { "...": "the new put_back version" }, "updated_at": "datetime" }
```

`changed: false` and `version: null` for the no-op. `updated_at` is the token
for the page's next write.

**Error responses:**
- `404`: The version isn't this session's
- `409`: A recompose is running; or `expected_updated_at` is stale
- `422`: `expected_updated_at` is missing

---

### `GET /api/sessions/{session_id}/transcript-qa/speakers`

Per-speaker statistics read from this session's persisted `transcript_segments`
rows (#335): segment count, total spoken duration, and first/last timestamp,
one entry per `(track_owner_id, speaker_label)` pair. Requires GM role.

Answers "how much did each speaker's transcript contain": useful for
spotting a track with a suspiciously low segment count or spoken duration
next to the others. It does **not** answer "was this track transcribed at
all when it had speech": the audio duration captured per track isn't
stored alongside the rows, so confirming that requires listening to (or
reprocessing) the source audio; this endpoint can only raise the suspicion,
not resolve it on its own.

Returns an empty list for a session with no `transcript_segments` rows,
including every session recorded before #335 (rows were deliberately not
backfilled).

**Response `200`:**
```json
[
  {
    "track_owner_id": "string",
    "speaker_label": "string",
    "segment_count": 42,
    "spoken_seconds": 610.5,
    "first_seconds": 12.0,
    "last_seconds": 5400.0
  }
]
```

---

### `GET /api/sessions/{session_id}/calendar.ics`

Downloads an iCalendar (`.ics`) file for a confirmed session. Requires campaign membership.

The event spans 4 hours from the confirmed time (no actual end-time data is stored). Import into any calendar application or use the `webcal://` URL for Apple Calendar subscription.

**Response `200`:** `text/calendar` file download.

**Error responses:**
- `400`: Session isn't confirmed

### `DELETE /api/sessions/{session_id}/attendance-proposals`

Throws away a session's attendance suggestions and the list of speakers Wayside Table couldn't match to a member.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `204`.** Idempotent: with nothing to discard it still answers `204`.

---

### `GET /api/sessions/{session_id}/attendance-proposals`

Returns the attendance Wayside Table suggests from the recording, and the speakers it couldn't match to a member.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `200`:**
```json
{
  "proposals": [
    { "user_id": "uuid", "display_name": "string", "source": "spoke | in_channel_silent" }
  ],
  "unmatched_speakers": ["string"]
}
```

`unmatched_speakers` holds speaker names whose Discord account matched no verified member. Wayside Table never applies them. Both lists are empty when nothing was suggested.

---

### `POST /api/sessions/{session_id}/attendance-proposals/apply`

Records every suggestion as attended for members whose attendance isn't set yet, then deletes the suggestions. Attendance someone set by hand is never changed. An RSVP doesn't count as attendance, so a member who has only RSVPed is marked as attended and keeps their RSVP.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `200`:**
```json
{ "applied": 3, "skipped_existing": 1 }
```

`skipped_existing` counts members who already had a row. `unmatched_speakers` stays for separate handling.

---

### `GET /api/sessions/{session_id}/audio/reprocess`

Says whether the session's recording can be processed again, and why not when it can't.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `200`:**
```json
{ "allowed": true, "reason": "string | null", "estimate_minutes": 35 }
```

`reason` is the sentence a GM reads, and is `null` when `allowed` is `true`. `estimate_minutes` is about how long processing takes, rounded up to 5 minutes, or `null` when unknown. This is the same rule the `POST` applies, except the `POST` also checks that the files are on disk.

---

### `POST /api/sessions/{session_id}/audio/reprocess`

Processes the session's recording again. The current transcript and summary are kept as versions the GM can restore. Administrators use `POST /api/admin/sessions/{session_id}/audio/reprocess`.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `202`:**
```json
{ "detail": "Audio processing re-queued." }
```

**Errors:**
- `409`: the reason `GET` gives, as one of:
  - `"A recording from one microphone can't be transcribed again. Name its voices again to write a new summary."`
  - `"The recording has been deleted, so it can't be transcribed again."`
  - `"The recording is in the trash. Restore it from the trash to transcribe it again."`
  - `"There is no recording to transcribe again."`
  - `"This recording is already being processed."`
  - `"This session is approved. Withdraw the approval first."`
  - `"The transcript is in the trash. Restore it from the trash first."`
  - `"The recording's files can't be found, so it can't be transcribed again."`

---

### `GET /api/sessions/{session_id}/summary/from-transcript`

Says whether a new summary can be written from the session's transcript, and whether the transcript was edited since the events were found in it.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `200`:**
```json
{ "allowed": true, "reason": "string | null", "transcript_edited": false }
```

`reason` is the sentence a GM reads, and is `null` when `allowed` is `true`. `transcript_edited` is `true` when a GM changed the transcript after the events were made: the events and the summary then follow the earlier text.

---

### `POST /api/sessions/{session_id}/summary/from-transcript`

Finds the events again in the transcript as it is now, with a GM's edits, and writes a new summary from them. Nothing is transcribed. `POST …/recompose` is the other rewrite: it writes from the events there are. The current summary is kept as a version. If the run fails, `POST …/audio/retry` also starts from the transcript.

**Auth:** as `GET`.

**Response `202`:** `{"detail": "New summary queued."}`

**Errors:**
- `409`: the reason `GET` gives, as one of:
  - `"This recording is already being processed."`
  - `"The summary is being rewritten now. Wait until that is done."`
  - `"This session is approved. Withdraw the approval first."`
  - `"The transcript is in the trash. Restore it from the trash first."`
  - `"This session has no transcript to write a summary from."`
  - `"This session has no summary yet."`
  - `"The recording's last run failed. Choose Try again under The recording."`
  - `"The recording is no longer on this server, and a new summary needs it to know who was speaking."`
- `503`: `"Wayside Table couldn't summarize the transcript again just now. The recording is safe. Try again in a few minutes."`

---

### `POST /api/sessions/{session_id}/cancel`

Cancels a session, optionally with a reason, and tells the table. The reason goes in the cancellation email and in the bot's `session_cancelled` event. `DELETE /api/sessions/{session_id}` does the same with no reason.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Request body (optional):**
```json
{ "reason": "string | null" }
```

`reason` is at most 500 characters and is trimmed. A blank reason is stored as none. Cancelling a session that was canceled and reinstated replaces the earlier reason.

**Response `200`:** the full `SessionResponse`.

**Errors:**
- `400`: `"This session is already canceled."`

---

### `POST /api/sessions/{session_id}/canonical-names`

Saves a name the GM chose for something in the session (a tavern, an NPC) and makes a page for it in the campaign wiki. Later summaries use the name. The existing summary isn't rewritten.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Request body:**
```json
{
  "category": "string",
  "prompt": "string | null",
  "selected_name": "string",
  "selected_description": "",
  "options": [{ "name": "string", "description": "" }]
}
```

`category` is 1 to 50 characters, `prompt` at most 500, `selected_name` 1 to 120, `selected_description` at most 5,000. The page's type is `category` lowercased when it's a page type, otherwise `concept`. The page is linked to the session.

**Response `200`:** the full `SessionResponse`.

**Errors:**
- `404`: `"Wayside Table can't find that session. Check the link and try again."` (the session was removed while saving)

---

### `GET /api/sessions/{session_id}/character-overrides`

Lists, for each member with a character in the campaign, who they played at this session and who they could have played.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `200`:** array with one entry per member:
```json
{
  "user_id": "uuid",
  "character_id": "uuid | null",
  "pinned": false,
  "characters": [
    { "id": "uuid", "name": "string", "pronouns": "string | null", "is_active": true }
  ]
}
```

`character_id` is the character this session attributes to the member: the pin when there is one, otherwise their active character. It's `null` only when none of their characters is active. `pinned` is `true` when `character_id` is a pin made for this session. `characters` lists every character the member runs in this campaign, active first.

---

### `PUT /api/sessions/{session_id}/character-overrides/{user_id}`

Pins which character a member played at this session, or clears the pin. A pin keeps a later change of active character from relabeling this session, for example when it's processed again.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Path:** `user_id` is the member.

**Request body:**
```json
{ "character_id": "uuid | null" }
```

`null` clears the pin, and the session goes back to the member's active character.

**Response `204`.**

**Errors:**
- `400`: `"That character doesn't belong to this player."` (the character isn't this member's, or isn't in this campaign)

---

### `POST /api/sessions/{session_id}/complete`

Marks a confirmed or in-progress session as played. Wayside Table tells the bot when the campaign has a Discord server.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `200`:** the full `SessionResponse`.

**Errors:**
- `400`: `"Cannot complete a session with status '<status>'"`, for any status other than `confirmed` or `in_progress`.

---

### `POST /api/sessions/{session_id}/delete`

Deletes a session nothing has happened on, with no notice to anyone. `DELETE /api/sessions/{session_id}` cancels a session and tells the table. This route is for a session that was never announced, answered or used. The change is audited as `session.deleted`, and a series doesn't make the session again.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `204`.**

**Errors:**
- `409`: `"Something has happened on this session, so it can only be canceled, which tells the table."`

---

### `GET /api/sessions/{session_id}/event-people`

Lists names the Reword picker offers for who was involved in an event: the campaign's characters and members first, then NPC pages from the wiki, each group by name. Only pages the table can see are offered.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Query:** `q` (optional, at most 100 characters): a case-insensitive substring to narrow by. Empty offers the first of each group. At most 40 names come back in all.

**Response `200`:**
```json
{
  "people": [
    { "name": "string", "kind": "character | member | npc", "detail": "string | null" }
  ]
}
```

`detail` tells two names apart: "played by <name>" for a character, `null` for a member, "NPC page" for an NPC. Reading changes nothing. Saving the people is the Reword correction's `actors`.

---

### `GET /api/sessions/{session_id}/gold`

Lists the gold entries recorded for this session.

**Auth:** a member of the session's campaign (`get_session_for_member`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"You aren't a member of this campaign. Ask its GM for an invite link."` for anyone else.

**Response `200`:** array of `GoldResponse`:
```json
{
  "id": "uuid",
  "campaign_id": "uuid",
  "session_id": "uuid | null",
  "amount": "decimal",
  "currency": "string | null",
  "description": "string | null",
  "member_user_id": "uuid | null",
  "created_by_id": "uuid | null",
  "created_at": "datetime",
  "character_id": "uuid | null",
  "character_name": "string | null",
  "party_id": "uuid | null",
  "deleted_at": "datetime | null"
}
```

`amount` is signed: positive adds gold, negative takes it away.

---

### `GET /api/sessions/{session_id}/highlights`

Lists the session's highlights (quotes and moments).

**Auth:** a member of the session's campaign (`get_session_for_member`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"You aren't a member of this campaign. Ask its GM for an invite link."` for anyone else.

**Response `200`:** array of `HighlightResponse`, ordered by `kind`, then `created_at`:
```json
{
  "id": "uuid",
  "session_id": "uuid",
  "campaign_id": "uuid",
  "kind": "quote | moment",
  "speaker": "string | null",
  "text": "string",
  "timestamp_ref": "string | null",
  "approved": true,
  "created_at": "datetime",
  "is_best": false
}
```

A GM sees every highlight, drafts included. Everyone else sees only approved ones. `is_best` marks the line of the night. It's `false` for everyone while the table's vote for it is waiting or open.

---

### `POST /api/sessions/{session_id}/highlights`

Adds a highlight to the session. It starts as an unapproved draft.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Request body:**
```json
{
  "kind": "quote | moment",
  "speaker": "string | null",
  "text": "string",
  "timestamp_ref": "string | null"
}
```

`text` is 1 to 2,000 characters, `speaker` at most 200, `timestamp_ref` at most 20.

**Response `201`:** `HighlightResponse`.

---

### `DELETE /api/sessions/{session_id}/highlights/{highlight_id}`

Deletes a highlight.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `204`.**

**Errors:**
- `404`: `"Wayside Table can't find that highlight. Check the link and try again."`

---

### `PATCH /api/sessions/{session_id}/highlights/{highlight_id}`

Edits a highlight. Fields left out or `null` aren't changed.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Request body:** any of `kind`, `speaker`, `text`, `timestamp_ref`, with the limits `POST` has.

**Response `200`:** `HighlightResponse`.

**Errors:**
- `404`: `"Wayside Table can't find that highlight. Check the link and try again."`

---

### `GET /api/sessions/{session_id}/line-of-the-night`

Says what the caller may know about the session's line of the night: the state, the winner once it's known, and the caller's own vote.

**Auth:** a member of the session's campaign (`get_session_for_member`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"You aren't a member of this campaign. Ask its GM for an invite link."` for anyone else.

**Response `200`:** `LineOfTheNightResponse`:
```json
{
  "mode": "string",
  "state": "gm | waiting | open | closed",
  "closes_at": "datetime | null",
  "closed_at": "datetime | null",
  "best_highlight_id": "uuid | null",
  "my_vote_highlight_id": "uuid | null",
  "can_vote": false,
  "can_pick": false,
  "needs_gm_pick": false,
  "vote_counts": { "<highlight_id>": 3 },
  "total_votes": 5
}
```

`state` is `gm` (the GM picks), `waiting` (the table votes, and the summary isn't approved yet), `open` (voting is open) or `closed`. `vote_counts` and `total_votes` are `null` until voting closes, for everyone. `best_highlight_id` is `null` while a vote is yet to close, and for a player until the summary is approved. `my_vote_highlight_id` is set only while voting is open. `needs_gm_pick` is `true` for a GM when voting closed with a tie or no votes and nothing is chosen. Reading never writes.

---

### `PUT /api/sessions/{session_id}/line-of-the-night`

Sets the session's line of the night to one highlight, or clears it. Choosing another highlight moves it. Where the table votes, the GM picks only after voting closes.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Request body:**
```json
{ "highlight_id": "uuid | null" }
```

`null` clears the line.

**Response `200`:** `LineOfTheNightResponse`.

**Errors:**
- `404`: `"Wayside Table can't find that highlight. Check the link and try again."`
- `409`: `"The table is voting for the line of the night."` or `"Only an approved highlight can be the line of the night."` (a GM who picks the line themselves may pick a draft)

---

### `POST /api/sessions/{session_id}/line-of-the-night/close`

Closes voting early. Wayside Table stores the winner. A tie or no votes is left for the GM to decide.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `200`:** `LineOfTheNightResponse`.

**Errors:**
- `409`: `"Voting for the line of the night isn't open."`

---

### `DELETE /api/sessions/{session_id}/line-of-the-night/vote`

Takes back the caller's vote while voting is open.

**Auth:** a member of the session's campaign (`get_session_for_member`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"You aren't a member of this campaign. Ask its GM for an invite link."` for anyone else.

**Response `200`:** `LineOfTheNightResponse`.

**Errors:**
- `409`: `"Voting for the line of the night isn't open."`

---

### `PUT /api/sessions/{session_id}/line-of-the-night/vote`

Casts or changes the caller's vote for the line of the night. Every member votes, GMs included.

**Auth:** a member of the session's campaign (`get_session_for_member`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"You aren't a member of this campaign. Ask its GM for an invite link."` for anyone else.

**Request body:**
```json
{ "highlight_id": "uuid" }
```

**Response `200`:** `LineOfTheNightResponse`.

**Errors:**
- `404`: `"Wayside Table can't find that highlight. Check the link and try again."`
- `409`: `"Voting for the line of the night isn't open."` or `"Only an approved highlight can be the line of the night."`

---

### `GET /api/sessions/{session_id}/loot`

Lists the loot recorded for this session.

**Auth:** a member of the session's campaign (`get_session_for_member`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"You aren't a member of this campaign. Ask its GM for an invite link."` for anyone else.

**Response `200`:** array of `LootResponse`:
```json
{
  "id": "uuid",
  "campaign_id": "uuid",
  "session_id": "uuid | null",
  "name": "string",
  "qty": 1,
  "est_value": "string | null",
  "currency": "string | null",
  "holder_user_id": "uuid | null",
  "notes": "string | null",
  "created_by_id": "uuid | null",
  "created_at": "datetime",
  "updated_at": "datetime",
  "holder": { "kind": "string", "character_id": "uuid | null", "entry_id": "uuid | null", "name": "string | null" },
  "party_id": "uuid | null",
  "page": { "id": "uuid", "title": "string" },
  "deleted_at": "datetime | null"
}
```

`holder.name` and `page` are `null` for a page the reader can't see.

---

### `GET /api/sessions/{session_id}/play`

Lists what Foundry recorded while the session was played, in time order. An empty list means no Foundry play was recorded.

**Auth:** a member of the session's campaign (`get_session_for_member`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"You aren't a member of this campaign. Ask its GM for an invite link."` for anyone else.

**Response `200`:** array of:
```json
{
  "id": "uuid",
  "kind": "string",
  "at": "datetime",
  "offset_s": 12.5,
  "actor_name": "string | null",
  "user_name": "string | null",
  "summary": "string",
  "data": {},
  "audience": "public | gm"
}
```

Everyone sees what Foundry showed everyone. A GM also sees what it showed only GMs. A player also sees a whisper that named them. A creature the players can't see reads "a creature" to a player. `offset_s` counts seconds from the start of the recording, or from the session's start when there's no recording, and is `null` when neither is set.

---

### `POST /api/sessions/{session_id}/remind-unanswered`

Reminds the people who haven't answered "Are you in?". It posts once in the campaign's Discord channel naming only them, or emails each of them when the campaign has no Discord channel. A reminder can go once every 12 hours per session, shared with the automatic reminder. The change is audited as `session.rsvp_nudged`.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `200`:**
```json
{ "reminded": 2, "via": "discord | email | app", "at": "datetime" }
```

**Errors:**
- `409`, one of:
  - `"This campaign is in the trash."`
  - `"This campaign is archived, so it sends nothing."`
  - `"Only a confirmed session asks who is in."`
  - `"This session has already started."`
  - `"Somebody reminded these people recently. You can remind them again after <time>."`
  - `"Everyone has answered, so there is nobody to remind."`
  - `"The bot is an older version and can't post this yet. Ask whoever runs Wayside Table to update it."`
  - `"This campaign reaches Discord only through a webhook, which cannot ping people."`
  - `"Wayside Table can't email anyone who hasn't answered."`
- `503`: `"The bot isn't answering. Try again in a minute."`

---

### `POST /api/sessions/{session_id}/reopen-for-voting`

Puts a session to a new vote. It works from a confirmed or in-progress session, from a pencilled-in session, and from a vote already open. It replaces the time slots (which deletes their votes), clears every "Are you in?" answer, makes the session a proposed vote, and tells everyone. A time the session was confirmed for is withdrawn from members' calendars.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Request body:**
```json
{ "proposed_times": ["datetime"] }
```

Offer 2 to 5 times.

**Response `200`:** the full `SessionResponse`.

**Errors:**
- `400`: `"Cannot reopen a session with status '<status>' for voting"`
- `422`: `"Offer at least 2 times. To set one time, move the session instead."` or `"A vote can offer at most 5 times. Remove one first."`

---

### `GET /api/sessions/{session_id}/reschedule-preview`

Shows what moving the session to a new time would do, without saving anything. It uses the same plan as the move itself.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Query:** `to` (required, datetime): the new time. It needs a UTC offset.

**Response `200`:** `RipplePreview`:
```json
{
  "session_id": "uuid",
  "from": "datetime | null",
  "to": "datetime",
  "moves": [
    { "session_id": "uuid", "number": 4, "title": "string | null", "from": "datetime | null", "to": "datetime" }
  ],
  "stopped_at": {
    "session_id": "uuid", "number": 5, "title": "string | null", "when": "datetime | null",
    "reason": "moved_by_hand | cancelled | played | voting | pencilled"
  },
  "same_day": [
    { "session_id": "uuid", "number": 6, "title": "string | null", "when": "datetime | null" }
  ]
}
```

`moves` lists the later series sessions that would move with it, in date order, and is empty when nothing else moves. `stopped_at` is the session where the walk stopped without moving it, or `null`. `same_day` lists other sessions of the series on the day the move lands on.

**Errors:**
- `400`: `"This session has no confirmed time to move. Change the times in its vote instead."` (only a confirmed, in-progress or pencilled-in session can move)
- `422`: `"The time needs a timezone offset."`

---

### `GET /api/sessions/{session_id}/transcript-versions`

Lists the last 5 versions of the session's transcript, newest first. The first one is showing.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `200`:** array of:
```json
{
  "id": "uuid",
  "source": "pipeline | gm_edit | put_back | import | erasure | legacy",
  "created_at": "datetime",
  "created_by": { "id": "uuid", "name": "string" },
  "restored_from_id": "uuid | null",
  "showing": true,
  "preview": "string"
}
```

`created_by` is `null` for what the pipeline, an import or the upgrade wrote, and once the account has gone. `restored_from_id` is the version a `put_back` copied, when known. `preview` is the first 160 characters or so on one line. The list is empty for a session never transcribed.

**Errors:**
- `409`: `"The transcript is in the trash. Restore it to see its versions."`

---

### `GET /api/sessions/{session_id}/transcript-versions/{version_id}`

Returns one transcript version with its whole text.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `200`:** the list item above, plus `"text": "string"`.

**Errors:**
- `404`: `"That version of the transcript doesn't belong to this session."`
- `409`: `"The transcript is in the trash. Restore it to see its versions."`

---

### `POST /api/sessions/{session_id}/unapprove`

Withdraws a GM's approval of the session's summary, so it can be corrected. Highlights go back to GM-only drafts. In a campaign where the table votes on the line of the night, the vote is undone and the winner cleared (votes already cast stay). The audio's retention state doesn't change, and nothing already posted to Discord is recalled. Approving again posts the summary again. The change is audited as `session.content_unapproved`.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `200`:**
```json
{ "detail": "Session content approval withdrawn." }
```

**Errors:**
- `409`: `"A GM hasn't approved this session yet."`

---

### `POST /api/sessions/{session_id}/uncancel`

Reinstates a canceled session. It goes back to `confirmed` when it still has a confirmed time, otherwise to `proposed`. The cancellation record (reason, time, who) stays, and `uncancelled_at` is set. The cancellation notice already sent isn't recalled, but everyone except the GM who did it is told the session is back on: a confirmed session sends its confirmation notice and a new calendar invite, and a vote opens again with its votes kept and its closing time restarted. Nobody is told when every one of the session's times has passed. The change is audited as `session.uncancelled`.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `200`:** the full `SessionResponse`.

**Errors:**
- `409`: `"Cannot reinstate a session with status '<status>'"`

---

### `POST /api/sessions/{session_id}/uncomplete`

Moves a played session back to `confirmed`, to undo a mistake. The completion notice already sent to Discord and notes already added to pages from the shelf stay. The change is audited as `session.uncompleted`.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `200`:** the full `SessionResponse`.

**Errors:**
- `409`: `"Cannot un-complete a session with status '<status>'"`

---

### `GET /api/sessions/{session_id}/xp`

Lists the XP awards recorded for this session.

**Auth:** a member of the session's campaign (`get_session_for_member`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"You aren't a member of this campaign. Ask its GM for an invite link."` for anyone else.

**Response `200`:** array of `XpResponse`:
```json
{
  "id": "uuid",
  "campaign_id": "uuid",
  "session_id": "uuid | null",
  "amount": 100,
  "scope": "party | member",
  "member_user_id": "uuid | null",
  "note": "string | null",
  "created_by_id": "uuid | null",
  "created_at": "datetime",
  "character_id": "uuid | null",
  "character_name": "string | null",
  "party_id": "uuid | null",
  "deleted_at": "datetime | null"
}
```

---


---

## Recurring series

Recurring session series (#98). A series makes its sessions for the next 4
weeks when it is created or changed. The `materialize_session_series` Celery
Beat task then adds the later ones, every hour. Neither makes the same session
twice.

### `POST /api/campaigns/{campaign_id}/series`

Creates a recurring series for a campaign. Requires GM role.

**Request body:**
```json
{
  "cadence": "weekly | biweekly | monthly_by_weekday",
  "weekday": 0,
  "time_of_day": "19:00:00",
  "start_date": "2026-08-03",
  "until_date": "2026-12-01",
  "count": null,
  "default_duration_minutes": 240,
  "title_template": "string | null"
}
```

- `weekday` is `0`=Monday .. `6`=Sunday.
- `time_of_day` is interpreted in the campaign's configured timezone.
- Specify at most one of `until_date` or `count` (or neither, for an open-ended series).
- `until_date` must be on or after `start_date`.
- `title_template` is optional, max 200 characters.

**Response `201`:** Full `SeriesResponse`:
```json
{
  "id": "uuid",
  "campaign_id": "uuid",
  "cadence": "weekly | biweekly | monthly_by_weekday",
  "weekday": 0,
  "time_of_day": "19:00:00",
  "start_date": "2026-08-03",
  "until_date": "2026-12-01",
  "count": null,
  "default_duration_minutes": 240,
  "title_template": "string | null",
  "created_by": "uuid | null",
  "active": true,
  "created_at": "datetime",
  "updated_at": "datetime"
}
```

**Error responses:**
- `422`: Both `until_date` and `count` supplied, `until_date` before `start_date`, or the campaign has no `timezone`

---

### `GET /api/campaigns/{campaign_id}/series`

Lists all series for a campaign. Requires campaign membership.

**Response `200`:** Array of `SeriesResponse`.

---

### `GET /api/series/{series_id}/sessions`

The sessions a series has produced, newest first (`IS-368`, #729). Requires
**membership** of the series' campaign, not the GM role: a player already sees
these sessions one by one on the Sessions list.

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "title": "string | null",
    "status": "proposed | confirmed | in_progress | completed | cancelled",
    "confirmed_time": "datetime | null",
    "end_time": "datetime | null",
    "series_occurrence_date": "2026-09-22",
    "rescheduled": "boolean"
  }
]
```

`rescheduled` means this occurrence's time no longer matches the one the rule
computes for its date; somebody moved it by hand, and a `PATCH` with
`scope=future_all` will deliberately leave it alone. It is the one thing a GM
editing the rule can't work out from `status` and `confirmed_time`.

**Errors:** `404` if the series doesn't exist; `403` if the caller isn't a
member of its campaign.

---

### `PATCH /api/series/{series_id}`

Updates a series definition. Requires GM role of the series' campaign.

**Request body (all fields optional):**
```json
{
  "cadence": "weekly | biweekly | monthly_by_weekday",
  "weekday": 0,
  "time_of_day": "19:00:00",
  "start_date": "2026-08-03",
  "until_date": "2026-12-01",
  "count": null,
  "default_duration_minutes": 240,
  "title_template": "string | null",
  "scope": "future_unmaterialized | future_all"
}
```

- Unset fields leave the series definition unchanged.
- `scope` (default `future_unmaterialized`):
  - `future_unmaterialized`: only the series definition changes; already-materialized occurrences are left as-is, and only future materializations use the new rule.
  - `future_all`: also recomputes future materialized occurrences that haven't been individually rescheduled. An occurrence whose time changes is treated like any rescheduled session: its answers are cleared and everyone except the GM who did it is told. One whose new time has already passed stays where it is. A change of length alone keeps the answers and sends nothing.

**Response `200`:** Updated `SeriesResponse`.

---

### `DELETE /api/series/{series_id}`

Deactivates a series so no further occurrences are materialized. Requires GM role.

**Query parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `cancel_future` | boolean | `false` | If `true`, also cancels this series' materialized sessions that haven't happened yet, as `DELETE /api/sessions/{session_id}` would: everyone is told about each one, and calendar invites are withdrawn. |

**Response `204 No Content`**

---

### `POST /api/sessions/{session_id}/detach-series`

Detaches a single materialized session from its series, so future series edits or deactivation no longer affect it. Requires GM role.

**Response `200`:**
```json
{ "detail": "Session detached from series" }
```

---

## Session notes

One notes model with three audiences (D30, D97, D106). Nothing is ever hidden
from the GMs.

| Audience | Who writes it | Who reads it | How many |
|---|---|---|---|
| `mine`: "Just me and the GM" | a player | that player and every GM | one per player per session |
| `table`: "The table" | anyone at the table | everyone at the table | one per session |
| `gm`: "GMs only" | a GM | the GMs | one per session |

A GM has no `mine`. Every save of a `table` or `gm` note is kept as a version,
with who and when, and any version can be restored. `mine` keeps no history.

A note is `{content, updated_at, updated_by: {id, name} | null}`. `updated_by`
is who saved it last; it is null on a note the upgrade assembled from older
notes, and once that account has been deleted.

### `GET /api/sessions/{session_id}/notes`

Any member. Every note the reader may read.

**Response `200`** (a player):
```json
{ "mine": "Note | null", "table": "Note | null" }
```
A GM also gets `gm` and `players`, every player's own note that has something
in it, by name:
```json
{
  "mine": null,
  "table": "Note | null",
  "gm": "Note | null",
  "players": [
    { "user": { "id": "uuid", "name": "string" }, "content": "string", "updated_at": "datetime" }
  ]
}
```

---

### `PUT /api/sessions/{session_id}/notes/{audience}`

Replace one note; `audience` is `mine`, `table` or `gm`. Empty `content`
clears it (a shared note's history keeps the clear).

**Request body:**
```json
{
  "content": "string (<= 50000 chars)",
  "expected_updated_at": "datetime | null (required)",
  "source": "edit | moved (default edit)"
}
```
`expected_updated_at` is the `updated_at` the page loaded, or `null` for "there
was no note". `source: "moved"` marks the Sessions list's "Move these notes".

**Response `200`:** the note.

**Errors:**
- `403`: a player writing `gm`.
- `409`: someone saved it since; the body carries theirs:
  ```json
  { "detail": "Marcus saved this note while you were writing. Wayside Table didn't save over it.",
    "current": "Note | null" }
  ```
- `422`: a GM writing `mine`: `"A GM's notes are for GMs only or the table."`

---

### `GET /api/sessions/{session_id}/notes/{audience}/versions`

`table` for any member, `gm` for GMs (`403` otherwise); `mine` is a `422`.
Every save, newest (the one showing) first; `[]` when there is no note.

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "source": "edit | put_back | moved | legacy | migrated | quick_note",
    "created_at": "datetime",
    "created_by": { "id": "uuid", "name": "string" },
    "restored_from_id": "uuid | null",
    "showing": true,
    "preview": "string",
    "text": "string"
  }
]
```
`legacy` is a text from before versions were kept (the old session notes, or
an import); `migrated` is what the D97 upgrade assembled from older notes;
`quick_note` is lines added by the quick note (below); a run of them by one
person, each within 30 minutes of the last, is one version.

---

### `POST /api/sessions/{session_id}/notes/quick`

Table mode's quick note (IS-381, D112, #731). Any member. Adds one line to the
end of a note: a GM's to the GMs' note (`gm`), a player's to their own
(`mine`). No concurrency token: nothing already written is replaced.

**The server stamps it.** While the bot's status says it is recording *this*
session, the line is prefixed `[h:mm:ss] ` (hours always shown) with the time
into the recording; otherwise there is no stamp.

**Request body:** `{ "text": "string (max 2000)" }`. Line breaks and runs of
spaces become single spaces, so each quick note is one line of the note.

**Response `201`:**
```json
{
  "line": "[1:12:40] Wren wants a word after the ferry scene",
  "stamped_at_seconds": 4360,
  "audience": "gm | mine",
  "note": "Note"
}
```
`stamped_at_seconds` is null when the line has no stamp. `note` is the whole
note now (`{content, updated_at, updated_by}`), whose lines are the aside's
running log.

**Errors:** `403`: not a member; `422`: blank: `"Write something to note first."`

---

### `POST /api/sessions/{session_id}/notes/{audience}/versions/{version_id}/put-back`

Who may, as for the list. Shows that version again, recorded as a `put_back`
version by the caller.

**Request body:** `{ "expected_updated_at": "datetime" }` (required).

**Response `200`:**
```json
{ "changed": true, "version": "the new put_back version | null", "note": "Note" }
```
`changed: false` when the version already reads as the note does: nothing is
written.

**Errors:** `404`: no such note, or the version isn't its; `409`: as for
`PUT`, with `current`.

---

### `GET /api/sessions/{session_id}/my-notes`

Kept until lane 4's pages replace the old session page. Returns the reader's
notes in the old shape, mapped onto D97's audiences: a player's `private` is
their `mine`; a GM's `private` is the `gm` note and their `public` the `table`
note.

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "session_id": "uuid",
    "user_id": "uuid",
    "content": "string",
    "visibility": "private | public",
    "created_at": "datetime",
    "updated_at": "datetime"
  }
]
```

---

### `PUT /api/sessions/{session_id}/my-note`

Saves one of those, mapped as above. A player's `public` is saved as their
own note, as it always was. `expected_updated_at` is optional here (#403): a
mismatch is a `409`, and leaving it out writes anyway.

**Request body:**
```json
{
  "content": "string",
  "visibility": "private | public",
  "expected_updated_at": "datetime | null"
}
```

**Response `200`:** the note in the old shape.

`PATCH /api/sessions/{session_id}` with `session_notes` saves the table note
too, and `SessionResponse.session_notes` is the table note's text.

---

### `POST /api/sessions/{session_id}/feedback`

Answers this session's star-and-wish prompt (#727, IS-213). Any member of the
campaign, **once**. The prompt itself comes from
[`GET /api/me/star-wish`](#get-apimestar-wish).

**Request body:**
```json
{
  "star": "string | null (<= 500 chars)",
  "wish": "string | null (<= 500 chars)",
  "signed": "boolean (default false)"
}
```

- At least one of `star` / `wish` must be non-empty after trimming, or `422`.
  An empty submission isn't a refusal: `…/feedback/dismiss` is.
- `signed` is what puts a name on it. It defaults to `false`: a client that
  omits it hasn't opted in on the person's behalf.

**Response `201`:** `{"ok": true}`

`409` if the session is outside the 36-hour window (`"That session is no longer
asking."`) or if this person has already answered or declined, including a
second attempt after `…/dismiss`, because declining was an answer to the prompt
and the prompt is asked once. `403` for a non-member.

There is no `PATCH` and no `DELETE`. A star and a wish are a first reaction on
the day after, not a document; and withdrawing a row would put the prompt back,
which is the one thing IS-216 forbids.

---

### `POST /api/sessions/{session_id}/feedback/dismiss`

"Not this time." Writes the row that stops the asking. Any member of the
campaign.

**Response `204 No Content`**

Idempotent, and never an error: a second call, or one made after the 36 hours
have run out, is still `204` and leaves any existing row exactly as it was.
Saying no isn't something to be told off for. The refusal is *stored* rather
than forgotten because no row and a declined prompt would otherwise be
indistinguishable, and the card would come back on the next page load.

---

### `GET /api/sessions/{session_id}/feedback`

What the table said about this session. **GM of the campaign only** (`403`
otherwise).

**Response `200`:**
```json
{
  "items": [
    {
      "star": "string | null",
      "wish": "string | null",
      "signed_by": "string | null",
      "created_at": "datetime"
    }
  ],
  "count": "integer"
}
```

- `signed_by` is a display name **only** where the person set `signed: true`,
  and `null` otherwise. The prompt promises "without names, unless you put
  yours in", and that promise is kept here rather than left to the client.
  There is deliberately no `user_id` in the shape: an unsigned line must not be
  attributable by joining this response against the member list.
- Dismissals aren't listed. A refusal is feedback about the prompt, not about
  the session.
- Ordered by `created_at`.

---

### `PUT /api/sessions/{session_id}/transcript-feedback`

"Does this look right?": the caller's answer about this session's AI summary
(D96). Any member of the campaign; one answer per member, and answering again
replaces it.

Until D96 the question was 👍 / ⚠️ / ❌ reactions on a draft the bot posted to
the campaign's channel as soon as processing finished. Nothing reaches Discord
before the GM approves now, so the question is asked in Wayside Table. Answers
and the older reactions share one row per member, so a draft still in a channel
from before D96 and an answer here overwrite each other rather than counting
twice. The caller's answer comes back on the session as `my_feedback`, and the
tally, for GMs only, as `transcript_feedback_counts`.

A separate path from `…/feedback`, which is the star-and-wish prompt's.

**Request body:**
```json
{ "rating": "accurate | issues | wrong" }
```

**Response `200`:** `{"rating": "accurate | issues | wrong"}`

**Error responses:**
- `403`: not a member of the campaign
- `409`: the session has no summary yet (`"This session has no summary to
  rate yet."`), or the GM has approved it (`"The GM has already approved this
  summary."`): approval closes the question, and the tally stays as it was
  when the GM approved
- `422`: any other `rating`

---

### `DELETE /api/sessions/{session_id}/transcript-feedback`

Takes the caller's answer back. Only ever the caller's own.

**Response `204 No Content`**: also when there was no answer to take back.

`403` and `409` on the same terms as `PUT`.

---

## Session shelf

The Session Reference Shelf (v3.11.0) is a per-session board of reference cards a
GM keeps open during play. **Every endpoint here is GM-only** except
`GET /api/sessions/{session_id}/revealed`, which is the players' surface and is
open to any campaign member.

A card references a GM Workbench `GenerationResult`, a wiki `LoreEntry`, a
content pack's record (a `rule` card, from Find's rules lookup), or is a note
the GM writes, and always carries a self-sufficient `snapshot` captured at add
time, so it stays renderable if the source is later pruned, deleted or
re-imported.

Taking a card off the shelf keeps it (D12): it leaves every read of the shelf,
and `POST …/restore` is the undo. A carried card taken off stays off, however
often the shelf is read.

### `GET /api/sessions/{session_id}/shelf`

Returns the session's cards, oldest first, leaving out any taken off. Reading
the shelf also materializes any active carry-forward pins onto it (idempotent);
a pin never puts back a card the GM took off this shelf.

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "session_id": "uuid",
    "card_kind": "generation | lore | note | rule",
    "generation_result_id": "uuid | null",
    "lore_entry_id": "uuid | null",
    "reference_entry_id": "uuid | null",
    "snapshot": {},
    "position": { "x": 0, "y": 0, "w": 240, "h": 220 },
    "tonight_notes": "string | null",
    "scene_id": "uuid | null",
    "scene": "string | null",
    "player_text": "string | null",
    "default_player_text": "string | null",
    "revealed": false,
    "pinned": false,
    "pin_origin_session_id": "uuid | null",
    "created_at": "datetime",
    "updated_at": "datetime"
  }
]
```

For `lore` cards `snapshot` is rendered **live** from the current wiki page;
`generation` and `rule` cards stay frozen to the snapshot captured when they
were added. By kind, `snapshot` is:

| `card_kind` | `snapshot` |
|---|---|
| `lore` | `{kind, entry_type, title, summary, pronouns, stats}`: `pronouns` is the entry's (`null` when unset); `stats` its whole stat envelope `{system, schema_version, values, visibility}` or `null` |
| `rule` | `{kind, title, summary, entry_kind, level, traits, stats, system, source, pack_id, slug, scope, gm}`: `entry_kind` is the record's kind (`rule`, `condition`, `spell`, `creature`…), `system` the game system's short name, `source` the pack's name; `pack_id` + `slug` find the record again after a re-import; `scope` is the pack's (`campaign` or `instance`) and `gm` whether the record is GM-only (lane 6, for the prep sheet), both frozen with the rest |
| `note` | `{kind, title?, summary?}`: the note's title and text; its text is `summary`, the key a wiki card's text has |
| `generation` | `{kind, tool_id, title, output}` |

`summary` is at most 500 characters: a wiki page's or a record's summary,
falling back to the start of its body. The shelf is the GM's alone, so `stats`
is never filtered; a reveal shows only the card's player-safe text.

`pinned` is true while an open-ended carry-forward pin is riding the card
forward, and `pin_origin_session_id` differs from `session_id` when the card was
carried in from an earlier session.

`scene_id` is the [scene](#scenes) the card is filed in, and `scene` that
scene's name; both are `null` for an Unfiled card, including one whose scene has
been deleted (the scene's undo files it back). A carried card arrives in the
scene its pin carries.

---

### `POST /api/sessions/{session_id}/shelf`

Adds a card. The server captures the snapshot; clients never supply one.

**Request body:**
```json
{
  "card_kind": "generation | lore | note | rule",
  "generation_result_id": "uuid | null",
  "lore_entry_id": "uuid | null",
  "reference_entry_id": "uuid | null",
  "generation_tool_id": "string | null",
  "generation_output": {},
  "title": "string | null",
  "text": "string | null",
  "scene_id": "uuid | null",
  "position": { "x": 0, "y": 0 }
}
```

`generation` cards need either a `generation_result_id`, or
`generation_tool_id` + `generation_output` for draw-pool items that have no
persisted result. `lore` cards need a `lore_entry_id`.

`rule` cards need a `reference_entry_id`: a record the caller could read with
`GET /api/reference/{id}?campaign_id=`, from an active pack that is the
instance's or this campaign's own (what Find offers). A GM-only record is fine,
since the shelf is the GM's. The players see a rule card only as its name and
what the GM writes: it has no server-derived player-safe text, so its first
reveal needs `player_text`.

`note` cards are written by the GM (D119): `title` (up to 200 characters) and
`text` (up to 10,000), both optional and trimmed, a blank one left out. `title`
and `text` are refused for any other kind.

`scene_id` files the new card in a live [scene](#scenes) of this campaign;
"Add a card to it" in a scene, or Find's "Add to the shelf" while a scene is
showing. Leave it out for Unfiled.

Adding a wiki page or a rule already on this session's shelf is idempotent;
the existing card is returned, since a session holds at most one card per wiki
entry and one per record. If the GM had taken that card off the shelf, adding
it again puts it back as it was (filed in `scene_id` when one is sent); a card
already on the shelf keeps its filing.

**Response `201`:** `ShelfCard`.

**Error responses:**
- `422`: Missing source id; a source of a different campaign; a rule the caller
  can't read, from a disabled pack or from another campaign's pack
  (`"Rule not found for this campaign."`); `title`/`text` on a card that isn't a
  note; a scene of another campaign or a deleted one

---

### `PATCH /api/sessions/{session_id}/shelf/{card_id}`

Repositions a card, edits its tonight-notes, files it in a scene, or edits its
player-safe layer. Every field is optional; **`null` means "leave unchanged"**,
so `player_text` is cleared by sending an empty string; except `scene_id`, where
an explicit `null` unfiles the card and leaving the key out leaves it alone.

**Request body:**
```json
{
  "position": { "x": 0, "y": 0, "w": 240, "h": 220 },
  "tonight_notes": "string",
  "tonight_notes_was": "string",
  "scene_id": "uuid | null",
  "player_text": "string",
  "title": "string",
  "text": "string"
}
```

`tonight_notes_was` is the text `tonight_notes` was written over. When the card's
notes are neither that nor the new text, somebody else has changed them and
nothing in the request is saved (`409`). Leave it out to replace the notes
whatever they say.

`scene_id` must be a live scene of this campaign. **`scene`** (a name) is the
older way, kept while the current shelf page uses it: it files the card in the
campaign's scene of that name, ignoring case and spacing, making the scene if
there is none; an empty string unfiles. Send one or the other, not both.

`title` and `text` rewrite a **note** card (D119); an empty string clears
either. Any other kind of card refuses them.

A card taken off the shelf is a `404` until it is restored, here and on `pin`,
`unpin`, `reveal` and `promote`.

**Response `200`:** Updated `ShelfCard`.

**Error responses:**
- `404`: Not on this shelf, or taken off it
- `422`: A scene of another campaign or a deleted one, both `scene_id` and
  `scene`, or `title`/`text` on a card that isn't a note
  (`"Only a note card's title and text can be edited here."`)
- `409`: The notes are no longer `tonight_notes_was`. The body is
  `{"detail": "…", "card": ShelfCard}`, the card as it is now

---

### `DELETE /api/sessions/{session_id}/shelf/{card_id}`

Takes a card off the shelf (D12, TB-033); the sweep's "Let it go" is this too.
The card is kept, with its place, notes, scene, player-safe text and pin, so
`POST …/restore` can put it back. A carried card taken off stays off: its pin
counts it as this session's card and never makes another. The pin still
carries the card to later sessions (unpin to stop that). Taking off a card
already taken off changes nothing.

Reveals of the card are untouched: they stay on the players' surface, still
naming the card (see below).

**Response `204`.**

**Error responses:**
- `404`: The card was never on this session's shelf

---

### `POST /api/sessions/{session_id}/shelf/{card_id}/restore`

The undo of taking a card off (D12): the card is back as it was, including
whether it is revealed. Restoring a card that is on the shelf changes nothing.

**Response `200`:** `ShelfCard`.

**Error responses:**
- `404`: The card was never on this session's shelf

---

### `POST /api/sessions/{session_id}/shelf/{card_id}/pin`

Carries the card forward from this session onto every later session
automatically. A pin is an interval over the campaign's session timeline ordered
by scheduled date, so sessions created later are covered too.

A pin is shared with the [prep sheets](#prep-sheets) (D39), so it has two
starts: it rides every later **sheet** from the session it was pinned on, and
every later **shelf** only from its *shelf start* (P3). A pin made here, at the
table, starts both at this session, so it behaves exactly as it always has. A
pin made on a prep sheet ([`POST /api/prep-items/{id}/pin`](#prep-sheet-items)) reaches no shelf until the GM puts it
on one, and then only from that session on: earlier shelves never change.

**Response `200`:** Updated `ShelfCard` with `pinned: true`.

---

### `POST /api/sessions/{session_id}/shelf/{card_id}/unpin`

Ends carry-forward at this session. Later sessions lose the card; any tonight-notes
on those dropped cards are appended to the wiki page's GM notes rather than lost.

**Response `200`:** Updated `ShelfCard`.

---

### `POST /api/sessions/{session_id}/shelf/copy-from/{source_id}`

Copies another session's cards onto this shelf as one-off cards. Same campaign
only. Respects one card per wiki page and per rule, and skips generations
already present. Copies carry their notes but not their pin: a copy is a fresh
card. Cards taken off the source shelf aren't copied, and a source the GM took
off *this* shelf stays off: a bulk copy doesn't undo a removal.

**Response `200`:** This session's full merged shelf (`ShelfCard[]`).

**Error responses:**
- `422`: Source missing, in another campaign, or the target itself

---

### `POST /api/sessions/{session_id}/shelf/{card_id}/promote`

End-of-session sweep: promotes a card to the campaign wiki via an AI-cleaned
draft. A card matching an existing approved page drafts into it, merging the
card's material and tonight-notes; otherwise a stub page is created and the
draft cleans it up. Nothing is written to canon without the GM approving the
draft.

**Response `200`:**
```json
{ "entry_id": "uuid", "draft_id": "uuid" }
```

Link the GM to `/campaigns/{campaign_id}/wiki/{entry_id}/draft` to review.

**Error responses:**
- `422`: That wiki page already has an open draft, or a wiki card's page has
  gone. The body carries the page it is about, so the app can offer to open it:
  `{ "detail": "…", "entry_id": "uuid" }` (`entry_id` is `null` when there is no
  page to point at).

---

### `GET /api/sessions/{session_id}/shelf/cold-open`

What the GM needs to start the session warm. Entirely derived on read: nothing
is materialized, so it never goes stale against the campaign.

**Response `200`:**
```json
{
  "previously_on": {
    "session_id": "uuid",
    "title": "string | null",
    "confirmed_time": "datetime | null",
    "summary": "string",
    "truncated": false
  },
  "open_loops": [
    {
      "id": "uuid",
      "title": "string",
      "status": "rumored | active",
      "player_visible": true
    }
  ],
  "carried_count": 0
}
```

`previously_on` is `null` when no earlier session has a recap; it walks back in
play order, stepping over canceled and unsummarized sessions to find the last
one that has something to say. `summary` is capped at 1200 characters with
`truncated` flagging the cut. `carried_count` counts only cards that rode in from
an *earlier* session; a card pinned from this one originated here.

---

### `POST /api/sessions/{session_id}/shelf/{card_id}/reveal`

Shows a card's **player-safe layer** to the table. The rest of the card stays
GM-only.

**Request body:**
```json
{
  "player_text": "string | null",
  "targets": ["players", "discord"]
}
```

Omit `player_text` (or send `null`) to use the card's saved player-safe layer,
falling back to a conservative server-derived default: a wiki page's public
`summary` (never `gm_notes`), or a generation card's read-aloud fields only;
a note or rule card has none. That
derivation is a strict allowlist, when it yields nothing, the reveal is
**refused** rather than guessed at. The card's view carries it as
`default_player_text`. Whatever is shown is saved back onto the card as its
`player_text`, except a wiki page's own summary: a wiki card reads its page
afresh each time, title included, so a line the page has since hidden is not
shown.

`targets` names the surfaces to dispatch to and must be non-empty. Dispatch is
all-or-nothing: if any target fails, no reveal is recorded.

| target | effect |
|---|---|
| `players` | Appears in `GET …/revealed` for every campaign member |
| `discord` | Posts an embed to the campaign's notification channel via the bot |

**Response `201`:**
```json
{
  "id": "uuid",
  "session_id": "uuid",
  "shelf_card_id": "uuid | null",
  "title": "string",
  "player_text": "string",
  "targets": ["players"],
  "revealed_at": "datetime",
  "revoked_at": "datetime | null"
}
```

**Error responses:**
- `422`: No player-safe text to show, an unknown target, or a target that
  can't be dispatched to (e.g. `discord` with no channel configured)
- `409`: The shared screen was wanted and none is paired
- `503`: The post could not be handed to Discord. The reveal is taken back, so
  nothing stays shown anywhere

---

### `GET /api/sessions/{session_id}/revealed`

This session's live reveals, newest first. **Requires campaign membership, not
GM**: this is the players' surface, backing the "At the table" view. Only
explicitly revealed, un-revoked content appears; the shelf itself stays GM-only.

**Response `200`:** `ShelfReveal[]`.

The shown `title` and `player_text` are frozen at reveal time, so later edits to
the card never rewrite what the table has already read. A reveal also outlives
its card being taken off the shelf: it stays standing, and `shelf_card_id`
still names the card, which the undo can bring back. `shelf_card_id` becomes
`null` only if the card row itself is deleted: an unpin dropping a later
session's carried card, or a cancellation pruning an untouched carried one.

---

### `POST /api/sessions/{session_id}/revealed/{reveal_id}/revoke`

Takes a reveal back down. The row stays as history of it having been shown.
Idempotent: revoking again keeps the original timestamp. Requires GM role.

**Response `200`:** Updated `ShelfReveal` with `revoked_at` set.

### `POST /api/sessions/{session_id}/shelf/{card_id}/resources`

Changes a rules card's own hit points and conditions. Cards from a wiki page keep theirs on the page's sheet.

**Auth:** a GM of the session's campaign (`get_session_for_gm`). `404` `"Wayside Table can't find that session. Check the link and try again."` for a session that doesn't exist, `403` `"Only a GM of this campaign can do this."` for anyone else.

**Request body:**
```json
{
  "ops": [
    { "path": "hp", "op": "add", "value": -5, "part": "current" },
    { "path": "conditions.frightened", "op": "set", "value": { "value": 2, "until": "end of next turn" } }
  ]
}
```

`ops` holds 1 to 50 changes. Each has `path` (`hp` or `conditions.<slug>`, with a slug of letters, digits, `-` and `_`, at most 60 characters), `op` (`set`, `add` or `reset`), and optionally `value`, `part` (`current` or `temp`, for `hp`) and, unused on a card, `row` and `column`.

- `hp` with `set` or `add` takes a whole number. `current` stays between 0 and the card's maximum. `temp` is never below 0. `reset` clears the card's hit points.
- A condition with `set` takes `{ "value": 0 to 99 or null, "until": "string" }` (`until` is kept to 100 characters), or `null` to remove it. With `add` it takes a whole number, capped at 99, and the condition is removed when the total reaches 0. `reset` removes it.

Nothing is saved unless every change fits.

**Response `200`:**
```json
{
  "resources": { "hp": { "current": 12, "temp": 0 }, "conditions": { "frightened": { "value": 2, "until": "end of next turn" } } },
  "hp_max": 20
}
```

`resources` is `null` when the card has none left. `hp_max` is `null` when the card has no hit point maximum.

**Errors:**
- `404`: `"Wayside Table can't find that shelf card. Check the link and try again."`
- `422`: `{ "detail": "Some of that doesn't fit the card.", "errors": [{ "path": "ops[0].value", "message": "is a number" }] }`, or, for a card that isn't from the rules, `{ "detail": "Only a card from the rules keeps its own hit points; a page's are on its sheet.", "errors": [] }`

---


---

## Scenes

A campaign's scenes file the cards on its sessions' shelves (#689, D33). A scene
belongs to the campaign, so one scene files cards on every session, and it can
exist with no cards in it. **Every endpoint here is the campaign GM's.** Cards
are filed through `PATCH /api/sessions/{session_id}/shelf/{card_id}`
(`scene_id`).

Names are stored cleaned (trimmed, inner whitespace collapsed) and are unique
among a campaign's live scenes **ignoring case and spacing**. A taken name is a
`409` whose body carries the scene that has it, so a page can offer to use it:

```json
{ "detail": "There is already a scene called “The docks”.", "scene": { "...": "Scene" } }
```

**`Scene`:**
```json
{
  "id": "uuid",
  "campaign_id": "uuid",
  "name": "The coast road",
  "sort": 0,
  "card_count": "integer | null",
  "made_for_session_id": "uuid | null",
  "foundry_scene_id": "string | null",
  "foundry_scene_name": "string | null",
  "deleted_at": "datetime | null",
  "created_at": "datetime",
  "updated_at": "datetime"
}
```

`made_for_session_id` is the session the scene was made for, from that session's prep
sheet (lane 6: Planning's "Made for Session 14 · empty"). `foundry_scene_id` and
`foundry_scene_name` are the Foundry map the scene is paired with (#689), and the
map's name as Wayside Table last saw it. Both are `null` when the scene isn't paired.

### `GET /api/campaigns/{campaign_id}/scenes`

The live scenes, in the scene bar's order (`sort`, then when made).

**Query:** `session_id` (optional): each scene's `card_count` is then how many
of that session's cards are filed in it; without it `card_count` is `null`. The
count is of cards on the shelf now: carried cards are materialized by
`GET /api/sessions/{session_id}/shelf`, not here.

**Response `200`:** `Scene[]`. **`404`** if `session_id` isn't this campaign's.

### `POST /api/campaigns/{campaign_id}/scenes`

**Request body:** `{ "name": "string", "sort": "integer | null", "session_id":
"uuid | null" }`. Without `sort`, the scene goes at the end of the bar.
`session_id` is the session it is made for, when it is made from that session's
prep sheet.

**Response `201`:** `Scene`. **`404`** `session_id` isn't this campaign's;
**`409`** name taken; **`422`** blank, or longer than 120 characters.

### `PATCH /api/campaigns/{campaign_id}/scenes/{scene_id}`

Renames a scene or moves it in the bar. **Request body:**
`{ "name": "string | null", "sort": "integer | null" }`; `null` leaves a field
alone. The scene's own name in another case is a rename, not a clash.

**Response `200`:** `Scene`. **`404`** another campaign's or a deleted scene;
**`409`** name taken.

### `DELETE /api/campaigns/{campaign_id}/scenes/{scene_id}`

Deletes a scene and keeps its cards: they read as Unfiled until it is restored.
A deleted scene gives up its name. Deleting again changes nothing.

**Response `200`:** the deleted `Scene` (`deleted_at` set), for the undo.

### `POST /api/campaigns/{campaign_id}/scenes/{scene_id}/restore`

Undoes a delete: the scene comes back where it was in the bar, and every card
still pointing at it is filed there again. Restoring a live scene is a no-op.

**Response `200`:** `Scene`. **`409`** if a live scene has taken its name since.

### `DELETE /api/campaigns/{campaign_id}/scenes/{scene_id}/foundry-map`

Takes a scene's Foundry map pairing off. It works with no Foundry world open, and the scene keeps its cards.

**Auth:** `require_gm`. `403` `"Only a GM of this campaign can do this."` for anyone else.

**Response `200`:** `Scene`, with `foundry_scene_id` and `foundry_scene_name` now `null`.

**Errors:**
- `404`: `"Wayside Table can't find that scene. Check the link and try again."` (another campaign's scene, or a deleted one)

---

### `PUT /api/campaigns/{campaign_id}/scenes/{scene_id}/foundry-map`

Pairs a scene with one of the connected Foundry world's maps. A map paired with another scene moves to this one: one map, one scene.

**Auth:** `require_gm`. `403` `"Only a GM of this campaign can do this."` for anyone else.

**Request body:**
```json
{ "map_id": "string" }
```

`map_id` is 1 to 64 characters and is the id of a map in the connected world.

**Response `200`:** `Scene`, with `foundry_scene_id` and `foundry_scene_name` set (the map's name as last seen).

**Errors:**
- `404`: `"Wayside Table can't find that scene. Check the link and try again."`, or `"Wayside Table can't find that in this campaign."` (the connected world has no such map)
- `409`: `"Pair a Foundry world in Settings first."` (no world is open)

---


---

## Discussions

A campaign's questions, discussions and rumors (lane 7, #733, #654). The board
and starting a thread are campaign-scoped and need membership (`403` otherwise).
Everything about one thread or post is addressed by its own id, and **a thread or
post the caller can't see is a `404` with the same body as one that doesn't
exist** (`{"detail": "Thread not found"}` / `"Post not found"`), never a `403`,
which would say it exists. A `403` is only for something the caller can see but
may not do.

**Who can see what** is one rule (`app/services/audience_service.py`, #593),
worked out when read, never when written:

| `kind` | Who, besides every GM |
|---|---|
| `table` | every member |
| `party` | members with an active character |
| `mine` | one player (the one who chose it) |
| `chosen` | the named players, and whoever plays each named character now |
| `gm` | nobody else |

A post may carry a narrower audience of its own (a GM's note for fewer people);
a reader sees it only when inside **both** the thread's audience and the
post's. A player chooses from `table`, `party`, `mine` and `chosen`; a GM from
`table`, `party`, `chosen` and `gm`. A player's `chosen` always includes them.

**`AudienceIn`** (what a page sends):
```json
{ "kind": "chosen", "people": [{ "user_id": "uuid" }, { "character_id": "uuid" }], "by": "players | characters" }
```

**`Audience`** (what a page reads: `gms` is every GM, always included, but
never named in the words a page shows: "Just you and the GM", T10(b), D174):
```json
{
  "kind": "chosen",
  "user": { "user_id": "uuid", "name": "Priya" },
  "people": [
    { "user_id": "uuid", "name": "Tomás" },
    { "character_id": "uuid", "name": "Wren Halloway", "played_by": { "user_id": "uuid", "name": "Marcus" } }
  ],
  "by": "players | characters",
  "gms": [{ "user_id": "uuid", "name": "Dana" }]
}
```
`user` is set only for `mine`.

**`Thread`** (a board row, and the head of a thread):
```json
{
  "id": "uuid",
  "kind": "question | discussion | rumour",
  "state": "open | answered | confirmed | denied",
  "title": "Did anyone keep the brass split-key?",
  "started_by": "Author | null",
  "started_by_you": false,
  "created_at": "datetime",
  "last_post_at": "datetime",
  "reply_count": 2,
  "about": { "kind": "session | wiki | quest", "id": "uuid", "label": "Session 13", "title": "string | null" },
  "audience": "Audience",
  "following": true,
  "locked": { "at": "datetime", "by": { "user_id": "uuid", "name": "Dana" } }
}
```
`about` is `null` when the thread is about nothing, or about something this
reader can't see (a quest players can't see, a bot's suggestion, an article in
the trash). `reply_count` counts the posts this reader can see, less the
opening post. **`Author`** is
`{ user_id, name, pronouns, character: { name, pronouns } | null, is_gm }`;
`null` means the account is gone ("Deleted user"); an account deleted since reads as the "Deleted user" row itself, and a writer an import named has `user_id: null` and their name.

**`Post`:**
```json
{
  "id": "uuid",
  "author": "Author | null",
  "body": "string | null",
  "created_at": "datetime",
  "is_opening": false,
  "is_answer": true,
  "audience": "Audience | null",
  "hidden": { "at": "datetime", "by": { "user_id": "uuid", "name": "Dana" } },
  "edited": { "at": "datetime", "by": "{ user_id, name } | null" },
  "canon": { "lore_entry_id": "uuid", "title": "The Tidewatch Ledger", "at": "datetime" },
  "can_edit": true,
  "is_new": false
}
```
`is_new` (additive, #1020): the post was new to this reader as they opened the
thread: written after their read position, not their own, and not hidden from
them. Only `GET /api/discussions/{thread_id}` is meaningful (a write has
already moved the position, so its answer carries `false`). `audience` is `null` for a post that reaches the whole thread. A hidden post's
`body` is `null` for anyone but a GM; withheld by the server. `edited.by` is
`null` when the writer edited it ("Edited") and names the GM otherwise ("Edited
by Dana"); no history is kept (T9).

### `GET /api/campaigns/{campaign_id}/discussions`

The threads this member can see, newest activity first, as `Thread` rows plus
`unread` (posts this reader can see and hasn't read, not counting their own or,
for a player, hidden ones). The Talk tabs are this list filtered.

**Query:** `kind`, `state` (`open` also matches every discussion),
`session_id`, `lore_entry_id`, `plot_thread_id`, `limit` (1–100, default 50),
`cursor`. A filter on something the reader can't see returns no rows.

**Response `200`:** `{ "threads": [Thread & { "unread": 0 }], "next_cursor": "string | null" }`.

### `POST /api/campaigns/{campaign_id}/discussions`

**Request body:**
```json
{ "kind": "question | discussion | rumour", "title": "string", "body": "string",
  "audience": "AudienceIn | null", "about": { "kind": "session | wiki | quest", "id": "uuid" } }
```
Without `audience`, a player's thread is `mine` and a GM's is `table`. A
question or discussion may be about a session that isn't canceled (T1) or an
article; a rumor must be about a quest the writer can see (T6), and only a
rumor is about a quest.

**Response `201`:** the thread (as `GET /api/discussions/{id}`). **`422`** blank
title or body (title ≤ 200, body ≤ 20 000 characters), an audience the writer
can't choose, or an `about` that isn't allowed.

### `GET /api/campaigns/{campaign_id}/talk-counts`

**Query:** `session_id` or `lore_entry_id` (optional, not both).

**Response `200`:** `{ "discussions_unread": 3, "about": { "threads": 2, "open": 1 } | null, "safety_waiting": 2 | null }`.
`discussions_unread` is how many threads have something new for this reader
(the Contents count). `about`, given a session or article, counts its visible
threads and the open ones (an unanswered question, an undecided rumor, an
unlocked discussion). `safety_waiting` is how many things wait in Table rules &
safety, for a GM; `null` for a player (#121: a number, nothing else).

### `GET /api/discussions/{thread_id}`

The `Thread` plus
`{ campaign_id, answer_post_id, verdict: { verdict, at, by } | null, seen_by: [{ user_id, name }], you_are_gm, read_through: datetime | null, posts: Post[] }`,
posts oldest first. A read, nothing more: it doesn't mark the thread read
(#1163). `read_through` is the reader's position as they opened it (`null` if
they never had), and each post's `is_new` is judged against it (#1020).

### `POST /api/discussions/{thread_id}/read`

Marks the thread read for the caller (the page calls it when it shows the
thread). **Request body, optional:** `{ "up_to": "datetime | null" }`, the
`created_at` of the newest post shown, with a time zone: a post after it stays
unread. Without it, up to now. Idempotent. **Response `204`.** **`404`** for a
thread the caller can't see, the same as `GET`. Only the caller's own position
moves.

### `PATCH /api/discussions/{thread_id}`

**Request body:** `{ "title": "string | null", "audience": "AudienceIn | null" }`.
The title: its starter or a GM. The audience: a GM, either way; its starter may
only widen it. **Response `200`:** the thread. **`403`** otherwise.

### `POST /api/discussions/{thread_id}/audience-change`

**Request body:** `{ "audience": AudienceIn }`. Changes nothing: says who the
change would let in and who it would shut out, for the widen and narrow
dialogs. **Response `200`:** `{ "gains": [{ user_id, name }], "loses": [...] }`.

### `POST /api/discussions/{thread_id}/audience-check`

A GM only. **Request body:** `{ "audience": AudienceIn }`. **Response `200`:**
`{ "ok": false, "reason": "This thread is only Priya and you, so a post in it cannot reach further. …" }`
when a note for that audience would reach outside the thread (IS-145), so the
page can say so before posting.

### `POST /api/discussions/{thread_id}/posts`

**Request body:** `{ "body": "string", "audience": "AudienceIn | null" }`.
`audience` makes it a GM's note for fewer people (`403` for a player).
**Response `201`:** `Post`. **`409`** the thread is locked (for a GM too);
**`422`** the note would reach outside the thread, with the sentence
`audience-check` gives.

### `POST /api/discussions/{thread_id}/answer`

**Request body:** `{ "post_id": "uuid | null" }`. The asker or a GM, on a
question; `null` reopens it. Never the opening post, a note or a hidden post.
Deleting or hiding the answer reopens the question. **Response `200`:** the
thread.

### `POST /api/discussions/{thread_id}/verdict`

**Request body:** `{ "verdict": "confirmed | denied | null" }`. A GM, on a
rumor. The quest itself is never changed. **Response `200`:** the thread.

### `POST /api/discussions/{thread_id}/lock` · `POST /api/discussions/{thread_id}/unlock`

A GM. A locked thread can still be read; nobody posts or edits in it.
**Response `200`:** the thread. **`403`** `"Only a GM locks or unlocks a thread."`
**`404`** a thread the caller can't see.

### `DELETE /api/discussions/{thread_id}` · `POST /api/discussions/{thread_id}/restore`

A GM. The delete is soft, for Undo: a deleted thread is a `404` everywhere, the
GMs included, until restored. **Response `200`:** `{ "id", "deleted_at" }`, and
the thread on restore.

### `PUT /api/discussions/{thread_id}/follow`

**Request body:** `{ "following": true }`. Only an explicit choice is stored;
the starter, anyone who has posted and the GMs follow unless they say
otherwise. **Response `200`:** `{ "following": true }`.

### `PATCH /api/discussion-posts/{post_id}`

**Request body:** `{ "body": "string" }`. Its writer or a GM (T9). **Response
`200`:** `Post`. **`403`** anyone else, or the writer of a hidden post;
**`409`** the thread is locked.

### `POST /api/discussion-posts/{post_id}/hide` · `POST /api/discussion-posts/{post_id}/unhide`

A GM. Showing a post again doesn't mark it as the answer again. **Response
`200`:** `Post`. **`403`** `"Only a GM hides a post."` **`404`** a post the
caller can't see.

### `DELETE /api/discussion-posts/{post_id}`

A GM; for good. **Response `204`.** **`409`** the opening post (delete the
thread instead).

### `POST /api/discussion-posts/{post_id}/canon`

A GM makes a marked answer, or a confirmed rumor's opening post, canon (IS-146).
**Request body:** `{ "target": "new", "title": "The twelfth landing", "entry_type": "historical_event" }`:
a new article whose text is the post, or
`{ "target": "section", "lore_entry_id": "uuid", "heading": "The twelfth landing" }`:
appended to that article as `## heading` and the post, recorded as a version
through the wiki's own path. **Response `201`:** `{ "lore_entry_id": "uuid" }`;
the post then carries `canon`.

**T7(a):** only a thread the whole table can read (`audience.kind` `table`). The
article is read by everyone at the table, so a party answer would reach members
outside the party: the party's, and anything narrower, have to go in as a block
with the same audience (IS-148), which is the wiki lane's, so until then it is a
**`422`** rather than made public. **`422`** also for anything that isn't a
marked answer or a confirmed rumor, a missing title or heading, or an article
that isn't a live one of this campaign; **`409`** when it is canon already;
**`403`** a player.

---

## Prep sheets

A session's prep sheet (lane 6, #732, D38–D41) is the GM's document for that
session. **Both endpoints are for the campaign's GMs**, every one of them, not
only whoever wrote the sheet first (P7, "GMs only"): `404` if the session is
missing, `403` for anyone who isn't a GM of its campaign. Two GMs' saves meet
through the sheet's version, as two windows do.

A sheet is made on its first save. Until then it reads at `version` 0, with
nothing on it but the session's beats. It is kept for good (D39): a played
session's sheet stays readable and editable.

The **beats** stay in `sessions.beat_notes` (the same field
`GET /api/sessions/{id}` returns to a GM) and are saved here under the sheet's
version. The old Prep page's
`PATCH /api/campaigns/{campaign_id}/planning/sessions/{session_id}/beat-notes`
still works until that page goes; a save through it moves the sheet's version,
and a beats save here moves the session's `updated_at` (that endpoint's token),
so each editor meets the other's save as a conflict.

`version` counts only what the GM types (what they want, and the beats). What
the server writes (the plan) and what is put into the sheet (items, pins,
cards) never move it, so none of it can set off a conflict in another window;
a sheet the server makes first (by drafting its plan) is made at version 0.
A GM's edit of the plan is their typing, and does move it.

### `GET /api/sessions/{session_id}/prep`

**Response `200`:**
```json
{
  "session": {
    "id": "uuid",
    "campaign_id": "uuid",
    "number": 14,
    "title": "string | null",
    "status": "proposed | confirmed | in_progress | completed | cancelled",
    "confirmed_time": "datetime | null",
    "series_id": "uuid | null"
  },
  "want": "string | null",
  "beat_notes": "string | null",
  "plan": {
    "strong_start": "string",
    "scenes": [{ "text": "string", "shelf_card_id": "uuid | null", "on_shelf": false }],
    "secrets": [{ "text": "string", "shelf_card_id": "uuid | null", "on_shelf": false }],
    "npcs": [
      {
        "name": "string",
        "note": "string",
        "lore_entry_id": "uuid | null",
        "shelf_card_id": "uuid | null",
        "on_shelf": false
      }
    ],
    "loose_ends": ["string"]
  },
  "plan_run": {
    "id": "uuid",
    "status": "pending | ready | failed",
    "error": "string | null",
    "created_at": "datetime"
  },
  "plan_drafted_at": "datetime | null",
  "inputs_changed_at": "datetime | null",
  "plan_stale": false,
  "version": 3,
  "updated_at": "datetime | null",
  "updated_by": { "id": "uuid", "name": "string" },
  "where_we_left": "ColdOpenRecap | null",
  "items": ["PrepItem"],
  "carried": [
    {
      "pin_id": "uuid",
      "card_kind": "generation | lore | note | rule",
      "generation_result_id": "uuid | null",
      "lore_entry_id": "uuid | null",
      "reference_entry_id": "uuid | null",
      "snapshot": {},
      "scene_id": "uuid | null",
      "start": { "session_id": "uuid", "number": 11, "title": "string | null" },
      "end": "SessionRef | null",
      "shelf_start": "SessionRef | null",
      "pinned": true,
      "on_shelf": false
    }
  ],
  "history": ["GenerationResult"]
}
```

- `want` is "What I want from this session", at most 2,000 characters.
- `history` is the sheet's History section, "Made for this sheet and not kept":
  runs made for this session that no item keeps and that aren't its current
  plan, newest first, as [History](#generation-history) reads them (a replaced
  plan says `replaced`).
- `plan` is the drafted plan (D38), `null` until one lands; the worker writes
  it (see [`POST …/prep/plan`](#post-apisessionssession_idprepplan)). An NPC's
  `lore_entry_id` is the wiki article with that name (ignoring case), if there
  is one. `on_shelf` is whether that part's card is on this shelf now.
- `plan_run` is the run the sheet names for its plan: `pending` is "Drafting…",
  `failed` is "The plan could not be drafted" (any earlier `plan` is still
  there), `ready` is drafted. `null` before the first draft.
- `plan_stale` is true when `want` or the beats changed after the plan was
  drafted (IS-329). `plan_drafted_at` is when the worker began drafting, so a
  change made while it drafts leaves the plan stale; `inputs_changed_at` is
  when they last changed.
- `items` are what was put into this sheet, live only, in the sheet's order:
  section (`generated`, `rules`, `wiki`), then newest at the bottom. See
  [Items](#prep-sheet-items).
- `updated_by` is `null` until someone saves the sheet.
- `where_we_left` is the end of the last recap, the same object as the cold
  open's `previously_on` ([`GET …/shelf/cold-open`](#get-apisessionssession_idshelfcold-open));
  `null` before anything has been played and summarized.
- `carried` is every pin riding onto this sheet from an earlier session's (D39,
  IS-333–IS-335), oldest first. A pin rides every later sheet from its `start`
  whether or not it ever reached a shelf; one pinned on this session isn't
  *carried* here. `end` is where it was unpinned (so `pinned` is false: "pinned
  until Session 11"); `shelf_start` is where it reached the shelves (`null` for a
  pin on the sheets only, P3). `on_shelf` is whether this session's shelf has it
  now, as its carried card or a card of the same source; a card the GM took off
  the shelf isn't on it. A wiki pin's `snapshot` is live, as its card's is. A
  canceled session carries nothing.

Reading the sheet materializes the shelf's pins onto this session, as reading
the shelf does, so `on_shelf` is right even for a shelf nobody has opened.

### `PATCH /api/sessions/{session_id}/prep`

Autosave (D40). Only the fields sent are written; a field left out is left
alone.

**Request body:**
```json
{
  "want": "string | null",
  "beat_notes": "string | null",
  "plan": "PrepPlan | null",
  "plan_drafted_at": "datetime | null",
  "expected_version": 3
}
```

`expected_version` is **required**: the `version` the page loaded (0 for a sheet
nobody has saved). `want` is trimmed, and blank clears it. A save that changes
nothing keeps the version, so autosaving what is already there can't set off a
conflict in another window.

**Editing the plan** (D38). `plan` is the plan as the GM edited it: the five
parts, as `GET` returns them (`on_shelf` is ignored; `shelf_card_id` and an
NPC's `lore_entry_id` are kept as sent). A plan edit is the GM's typing, so it
saves under `version`; it isn't a change to what the plan was drafted from, so
it never makes it stale. It must also send **`plan_drafted_at`**, the draft it
was made on, as the page read it (`null` for a plan written by hand): a draft
that lands while the GM edits doesn't move the version (it isn't their typing),
so without it the edit would silently write over the new draft. Instead that is
a `409`, "A new draft of the plan arrived while you were editing it. Nothing was
saved over it.", carrying the new draft; "Keep mine" saves the edit again on
`current.version` and `current.plan_drafted_at`.

**Response `200`:** the sheet, as `GET` returns it, with the new `version`.

**Response `409`** when the sheet has moved on from `expected_version` (another
window, another GM, or the old beat-notes editor saved first). Nothing was saved,
and the body carries the sheet as it now is, so the page can offer "Keep mine"
(save again on `current.version`) or "Use the other window's":
```json
{
  "detail": "This sheet changed in another window since you opened it. Wayside Table didn't save over it.",
  "current": { "...": "the sheet, as GET returns it" }
}
```

**Response `422`** for a `want` over 2,000 characters, a missing
`expected_version`, or a `plan` without `plan_drafted_at`.

### Prep sheet items

An item is a block kept in a sheet for good (D39), or **For later** when its
`session_id` is `null` (IS-352). Where it lands is its kind's section (P10): a
run or a note under `generated`, a content pack's record under `rules`, a wiki
article under `wiki`.

```json
{
  "id": "uuid",
  "campaign_id": "uuid",
  "session_id": "uuid | null",
  "section": "generated | rules | wiki",
  "kind": "generation | lore | rule | note",
  "generation_result_id": "uuid | null",
  "lore_entry_id": "uuid | null",
  "reference_entry_id": "uuid | null",
  "snapshot": {},
  "sort": 0,
  "pin": {
    "pin_id": "uuid",
    "scene_id": "uuid | null",
    "start": { "session_id": "uuid", "number": 14, "title": "string | null" },
    "end": "SessionRef | null",
    "shelf_start": "SessionRef | null",
    "pinned": true
  },
  "on_shelf": false,
  "shelf_card_id": "uuid | null",
  "removed_at": "datetime | null",
  "created_at": "datetime"
}
```

`snapshot` is the source as a shelf card keeps it (see the table under
[`GET …/shelf`](#get-apisessionssession_idshelf)), so a swept run or a deleted
entry degrades to its last words; a wiki item's is live. `pin` is `null` until
it is pinned. `on_shelf` and `shelf_card_id` are its card on its session's
shelf now: its pin's, or one holding its source (a note with no pin never says
so).

Every route here is for the campaign's GMs. `404` for an item, session, scene
or pin that isn't there (or isn't on this sheet), `403` for anyone else, and
`422` with a sentence for what can't be done as asked.

#### `POST /api/sessions/{session_id}/prep/items` (Insert into sheet)

```json
{
  "kind": "generation | lore | rule | note",
  "generation_result_id": "uuid",
  "lore_entry_id": "uuid",
  "reference_entry_id": "uuid",
  "title": "string",
  "text": "string"
}
```

Each kind needs its own id; `title` and `text` are a note's only. A run must be
this campaign's and finished (`ready`); a rule must be one Find offers this
campaign. **One item per source per sheet:** inserting a run, article or rule
the sheet already has returns that item, put back if it had been removed.
**Response `201`:** the item.

#### `POST /api/campaigns/{campaign_id}/prep/later` (Keep for later)

The same body; the item has no session. Nothing made on Planning is kept unless
the GM keeps it (P11): an unkept run clears from History in 30 days like any
other. **Response `201`:** the item.

#### `GET /api/campaigns/{campaign_id}/prep/later`

What is kept For later, live only. **Response `200`:** `[PrepItem]`.

#### `PATCH /api/prep-items/{item_id}` (Move to a session's sheet)

`{"session_id": "uuid"}`, a session of the item's campaign. Only something kept
For later moves (`422` otherwise); it lands at the bottom of its section.

#### `DELETE /api/prep-items/{item_id}` and `POST /api/prep-items/{item_id}/restore`

Remove, with an undo. Both return the item (`removed_at` set, then cleared). A
**pinned** item's Remove takes it off this sheet only: its pin still carries it
to the later sheets (and shelves).

#### `POST /api/prep-items/{item_id}/pin` and `…/unpin`

**Pin** makes the item's one pin (D39), which rides every later sheet from
this one. It rides the later **shelves** only if the item is already on this
session's shelf: then that card becomes the pin's and the shelves start here
(P3). An item whose card a table pin already carries joins that pin. Pinning
an item whose pin was ended opens the same pin again ("Pin again").

**Unpin** ends the pin at this sheet: no later sheet or shelf has it, and the
later shelves' cards go (their wiki notes are kept in the entry's GM notes, as
the table's Unpin keeps them).

An item kept For later can't be pinned (`422`). **Response `200`:** the item.

#### `POST /api/prep-items/{item_id}/shelf` (Add to shelf)

`{"scene_id": "uuid | null"}`: the scene to file it in ("Add to the shelf, in",
TB-085), or none. A **pinned** item's card is its pin's: the pin rides the
shelves from here if it didn't already (P3), and the scene becomes the pin's,
so later cards arrive in it. An unpinned item's is one card here. Pressing it
again is the same card, put back if it was taken off. **Response `200`:** the
item, `on_shelf` true.

#### `POST /api/sessions/{session_id}/prep/pins/{pin_id}/unpin`, `…/pin-again`, `…/shelf`

The same three on a **Carried forward** block, at this sheet: `404` unless the
pin rides this sheet.

- `unpin` ends it here: "He stays on Sessions 11 to 14 and won't be carried
  to Session 15."
- `pin-again` is Unpin's undo: the same pin, open-ended again.
- `shelf` (`{"scene_id"}`) is Add to shelf: the pin rides the shelves from this
  session on if it didn't already, and no earlier shelf changes.

**Response `200`:** the sheet.

### The plan

#### `POST /api/sessions/{session_id}/prep/plan`

Draft the plan (and Redraft, and Try again). Queues the `session_prep` tool
with the sheet's `want` as its direction, and names the run on the sheet.
**The worker writes the plan into the sheet** when it finishes, if the sheet
still names that run: a GM who closes the tab finds it there, and a redraft
replaces the run before it. Poll `GET …/prep` (or the run) until
`plan_run.status` is no longer `pending`; nothing here moves `version`.

**Response `202`:** the sheet, with `plan_run` pending. **`503`** when no model
is configured, or when the queue can't be reached (the run is then marked
failed, so it never reads "Drafting…" for ever).

#### `POST /api/sessions/{session_id}/prep/plan/use` (Use this draft)

`{"result_id": "uuid"}`: a finished `session_prep` run made for this session.
Its plan goes back into the sheet, dated by the run, so it reads stale if the
beats changed since. **`422`** for anything else. **Response `200`:** the sheet.

#### `POST /api/sessions/{session_id}/prep/plan/shelf` (one part onto the shelf)

```json
{ "part": "scenes | secrets | npcs", "index": 0, "scene_id": "uuid | null" }
```

Puts one scene, secret or NPC onto this session's shelf (IS-330): an NPC with
a wiki article as that wiki card, anything else as a note (a scene or secret's
words, with its opening as the title; an NPC's name and note). The card's id is
kept in the plan, so pressing it again is the same card, put back if it was
taken off. **`422`** when nothing is drafted or the part isn't there.
**Response `200`:** the sheet.

### Generation history

Every Workbench run is a row of History (PREP-3), under
`/api/campaigns/{campaign_id}/workbench/history`, GM only. **A run is kept by
being in a sheet** (an item, For later, or the plan a sheet names; D39), and
anything else clears 30 days after it was made, or after it was taken out of a
sheet. History's old keep-pin is gone (P12): `…/pin`, `…/unpin` and the
`pinned` field and filter were removed with the column, and a run it held that
never finished clears like any other.

A row (`GenerationResult`) is the run (`id`, `tool_id`, `params`, `output`,
`status`, `error`, `session_id`, `created_at`, `token_usage`) plus
where it lives and when it clears (PR-150):

```json
{
  "label": "The assay yard at dusk",
  "kept_by": {
    "as": "item | plan",
    "item_id": "uuid | null",
    "session": { "session_id": "uuid", "number": 14, "title": "string | null" },
    "pin": "PinSpan | null"
  },
  "clears_at": "datetime | null",
  "replaced": false,
  "deleted_at": "datetime | null"
}
```

- `label` is what it was: the subject, "Settlement names", the NPC's name,
  "4 rumors", "Session 14", the proposed beat.
- `kept_by` is `null` for a run nothing keeps. `session` is `null` for For
  later; `pin` is the item's pin span ("pinned, Sessions 8–11").
- `clears_at` is when the sweep takes it: `null` while it is kept; a day after
  its deletion for a deleted run.
- `replaced` is a plan draft its sheet has since replaced ("Replaced · clears
  in 30 days").

A tool's own response (`…/{tool_id}/generate`) is the same shape with these left
at their defaults; read History for them.

#### `GET /api/campaigns/{campaign_id}/workbench/history`

Newest first, deleted runs left out. `tool_id` may repeat, for History's groups
(`?tool_id=names&tool_id=rumor`, PR-149); `session_id` narrows to one session's
runs.

#### `GET /api/campaigns/{campaign_id}/workbench/history/{result_id}`

One row, the polling read for async tools. `404` once deleted.

#### `DELETE /api/campaigns/{campaign_id}/workbench/history/{result_id}` and `POST …/restore`

Delete is soft (IS-344): the run leaves every read, and `POST …/restore` (a
`200` with the row) is the undo until the daily sweep purges it, a day later.
**`409`** for a run a sheet keeps: remove it from the sheet instead.

#### The sweep

Daily, it deletes a run older than 30 days that nothing keeps (no live item, no
removal from a sheet within 30 days, not a sheet's plan), and any run deleted
from History more than a day ago.

### The tools

Every Workbench tool declares the JSON it answers with and sends it as the
request's JSON schema: on llama.cpp and Ollama that is a decoding grammar, so a
small local model can't answer with prose, and the e2e fake AI answers from it.
The parsers stay tolerant, so a provider that ignores a schema still works.

- **`next_beat`**, "Suggest the next beat" (P5): `POST
  /api/campaigns/{campaign_id}/workbench/next_beat/generate?session_id={id}`
  with `{"session_id": "uuid"}`, inline. It reads what the GM wants from that
  session, the beats so far, the end of the last recap, and the open arcs and
  quests, and answers **one** beat: `{"beat": "string", "why": "string"}`.
  Nothing is written into the beats; the page adds it on Add, as a sheet save.
- **Names** (#1257, D330, D331) are drawn by a built-in generator, with no model
  and no tokens, so they work in a campaign with no AI. A set is a `names` run:
  `POST /api/campaigns/{campaign_id}/workbench/names/generate` (optional
  `?session_id=`) or `POST /api/sessions/{session_id}/name-options/generate`,
  both with `{"kind": "<lore type>", "style": "<style id>", "count": 10,
  "place": null}` (`count` 1 to 10; `place` is an optional place for the styles
  that name one: a guild's town, a house's seat, a company's region). Both answer
  options `[{"name": "...", "description": ""}]` and the run's id (`id` on the
  workbench route, `result_id` on the session route). A name already offered to
  the campaign, and any live wiki page's title or alias, is never drawn again
  (`name_offers`). `GET /api/campaigns/{campaign_id}/names/styles?kind=<lore
  type>` (GM only) answers `{"kind", "styles": [{"id", "label", "blurb"}],
  "ai_configured"}` in the order the Style list shows them, the campaign's game
  system's peoples first (400 for an unknown kind; an empty list for `concept`
  and `quest`). `POST /api/campaigns/{campaign_id}/names/describe` with `{"kind",
  "style", "name"}` answers `{"description": "..."}`, one line from the
  campaign's own AI; with none it answers 409 `{"detail": "No AI is set up for
  this campaign, so names come without a description."}`. The ready-made names
  routes (`POST`/`GET …/planning/names/{category}`, `POST …/planning/prefetch-names`)
  and their Redis cache are gone.
- **Instant NPC draws** (`POST
  /api/campaigns/{campaign_id}/workbench/instant_npc/draw`) take an optional
  `session_id` and answer `result_id`: every draw, warm or cold, is a one-NPC
  run. A cold draw's batch is still recorded as the run that spent the tokens.

### Prep without AI: NPCs, voices and random tables (#1858)

GM only. Drawn from lists that come with Wayside Table, so these work with no AI and use no tokens. An NPC, a voice or a kept table is a run like any other tool's: it can be put in a sheet, on the shelf, sent to Foundry (an NPC) and found in History. `npc`, `voice` and `keep` take an optional `?session_id=`.

| Route | Who | What |
|---|---|---|
| `POST /api/campaigns/{campaign_id}/prep-lists/npc` | GM | Makes an NPC: an `instant_npc` run with 1 NPC (`name`, `pronouns`, `occupation`, `want`, `secret`, `look`, `voice_cue`). |
| `POST /api/campaigns/{campaign_id}/prep-lists/voice` | GM | Makes a voice for the NPC page in `{"entry_id"}`: an `npc_voice` run (`speech`, `habit`, `says`, and the same as `cues`). |
| `POST /api/campaigns/{campaign_id}/prep-lists/runs/{result_id}/change` | GM | Replaces the line in `{"field"}` with another and keeps the rest. |
| `GET /api/campaigns/{campaign_id}/prep-lists/tables` | GM | `{"own", "written"}`: the campaign's own tables and the ones that come with Wayside Table, each `{"id", "name", "results"}`. |
| `POST /api/campaigns/{campaign_id}/prep-lists/tables` | GM | `201`. Adds a table: `{"name", "results"}`, up to 200 results of 300 characters, and 200 tables in a campaign. |
| `PUT /api/campaigns/{campaign_id}/prep-lists/tables/{table_id}` | GM | Saves a table of the campaign's own. |
| `DELETE /api/campaigns/{campaign_id}/prep-lists/tables/{table_id}` | GM | `204`. Deletes one. It can't be restored. |
| `POST /api/campaigns/{campaign_id}/prep-lists/tables/{table_id}/keep` | GM | The table as a `random_table` run, for a sheet or a shelf. |

An export carries the campaign's own tables as `random_tables`, and a copy of the campaign takes them.

### `POST /api/campaigns/{campaign_id}/workbench/{tool_id}/draw`

Draws one ready-made result from a tool's pool, with no wait for the model. When the pool runs low, Wayside Table queues a refill. When the pool is empty, it generates a batch right away, returns one, and keeps the rest. Every draw is recorded as a one-item run in Workbench history.

**Auth:** `require_gm`.

**Path:** `tool_id` is a tool that keeps a pool. Today that is `instant_npc`.

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `session_id` | uuid | No | The session's sheet the result is drawn for. It must be in this campaign |

**Response `200`:**
```json
{
  "item": "object | null",
  "cached": true,
  "result_id": "uuid | null"
}
```

`cached` is `true` when the item came from the pool. `item` and `result_id` are `null` when nothing was drawn.

**Errors:**
- `404`: `"The tool “{tool_id}” has nothing to draw from."`
- `404`: `"Wayside Table can't find that session in this campaign."`
- `503`: `"No LLM endpoint is set. An admin sets one in Admin → AI models."`
- `503`: the first 200 characters of the run's error, or `"Generation failed."`

---

### `POST /api/campaigns/{campaign_id}/workbench/{tool_id}/prefetch`

Warms the pool of ready-made results for a Workbench tool that supports it, in the background.

**Auth:** `require_gm`.

**Path:** `tool_id` is a tool that keeps a pool. Today that is `instant_npc`.

**Response `202`:**
```json
{ "detail": "Pool warm-up queued." }
```

**Errors:**
- `404`: `"The tool “{tool_id}” has nothing to draw from."`
- `503`: `"No LLM endpoint is set. An admin sets one in Admin → AI models."`

---


---

## Planning

The campaign-wide Planning page (lane 6, #732, PREP-4, D41). **Every endpoint
here is for the campaign's GMs**, every one of them (P7): `403` for anyone
else. Nothing about Foundry is stored or returned (P2): no map pairing, no
"Foundry connected", until the v5.0.0 connection exists.

### `GET /api/campaigns/{campaign_id}/planning`

The page in one read. **Reading it writes nothing**: a pin riding a shelf
nobody has opened is counted, not put there.

**Response `200`:**
```json
{
  "campaign": { "id": "uuid", "name": "string" },
  "sessions_ahead": [
    {
      "id": "uuid", "number": 14, "title": "string | null",
      "status": "in_progress | confirmed | proposed",
      "scheduling_mode": "direct | vote | tentative",
      "confirmed_time": "datetime | null",
      "beats": 3, "plan_drafted": true, "has_sheet": true,
      "items": 2, "shelf_cards": 5
    }
  ],
  "pins": ["PlanningPin"],
  "ended_pins": ["PlanningPin"],
  "scenes": [
    {
      "id": "uuid", "name": "The coast road", "sort": 0,
      "made_for": "SessionRef | null",
      "sessions": ["SessionRef"],
      "total_cards": 3,
      "created_at": "datetime", "updated_at": "datetime"
    }
  ],
  "arcs": ["Arc"],
  "quests": [
    {
      "id": "uuid", "title": "string", "status": "rumored | active",
      "notes": "string | null", "player_visible": false,
      "introduced_session_id": "uuid | null", "linked_lore_entry_id": "uuid | null"
    }
  ],
  "later": ["PrepItem"]
}
```

`PlanningPin`:
```json
{
  "pin_id": "uuid", "card_kind": "generation | lore | rule | note",
  "title": "string | null", "snapshot": {},
  "generation_result_id": "uuid | null", "lore_entry_id": "uuid | null",
  "reference_entry_id": "uuid | null", "scene_id": "uuid | null",
  "start": "SessionRef", "end": "SessionRef | null", "shelf_start": "SessionRef | null",
  "pinned": true, "on_shelf": false
}
```

`SessionRef` is `{"session_id": "uuid", "number": 14, "title": "string | null"}`.

- **`sessions_ahead`**: the sessions being played, confirmed or proposed.
  Being played first, then by date, soonest first, then the undated (a vote
  still open), oldest first. The first one is the campaign list's
  `prep_session`. `beats` counts the non-blank lines of the beat notes; `items`
  what was put into the sheet; `has_sheet` whether it has been saved yet
  ("Open the sheet" or "Start its sheet"). Every count nought is "Nothing yet".
- **`pins`**: everything pinned now, oldest start first. A pin rides the sheets
  from `start`; `on_shelf` is whether it rides the shelves too, from
  `shelf_start` (P3): "on the sheets" or "on the sheets and the shelf". A wiki
  pin's `title` and `snapshot` read live. **`ended_pins`** are the last five to
  end, most recent first: "Ended: …, carried Sessions 8–11" is `start`–`end`.
- **`scenes`**: the live scenes in the bar's order. `sessions` are the sessions
  whose shelves have live cards filed in the scene (a called-off session's
  aren't counted), in play order, and `total_cards` counts them. `made_for` is
  the session whose sheet it was made on.
- **`arcs`**: the live arcs, in their order. **`quests`**: the open quests
  (rumored or active). **`later`**: what is kept For later (the same
  `PrepItem` as `GET /api/campaigns/{campaign_id}/prep/later`).

### `POST /api/campaigns/{campaign_id}/pins/{pin_id}/unpin` (Unpin from Planning)

P8(a): the pin **stops at the last session played or being played**. The
played sessions keep it; every upcoming sheet and shelf drops it (the dropped
cards' wiki notes are swept into the article, as unpinning at the table does).
A pin made on a sheet ahead of every played session stops at that sheet, where
it was pinned: it rode nothing earlier, and what the GM put on that shelf stays.
A pin that has already ended keeps its end.

**Response `200`:**
```json
{ "stopped_at": "SessionRef", "pin": "PlanningPin" }
```

`stopped_at` is the session the undo banner names. **`404`** a pin that isn't
this campaign's.

### `POST /api/campaigns/{campaign_id}/pins/{pin_id}/pin-again` (Undo)

The same pin, carried forward again (D39's one pin). The later shelves get its
cards back when they are next read. **Response `200`:** `PlanningPin`.
**`404`** as above.

### Story arcs

`Arc`:
```json
{
  "id": "uuid", "campaign_id": "uuid", "title": "string",
  "status": "planned | active | concluded", "sort_order": 1,
  "notes": "string | null", "deleted_at": "datetime | null",
  "created_at": "datetime", "updated_at": "datetime"
}
```

- `GET /api/campaigns/{campaign_id}/planning/arcs`: the live arcs in their
  order (paginated). A deleted arc is left out, and so it is from the arc
  suggester's prompt.
- `POST /api/campaigns/{campaign_id}/planning/arcs`: `{title, status?, notes?}`;
  a new arc goes after every arc, deleted ones included, so an Undo never lands
  on top of it. **`201`:** `Arc`.
- `PATCH /api/campaigns/{campaign_id}/planning/arcs/{arc_id}`:
`{title?, status?, notes?, sort_order?, expected_updated_at?}`. `notes: null`
  clears them. Send the arc's `updated_at` as `expected_updated_at` to get a
  **`409`** instead of writing over someone else's change; moving an arc doesn't
  count as one. **`404`** a deleted arc.
- `DELETE /api/campaigns/{campaign_id}/planning/arcs/{arc_id}`: **a soft delete**
  (IS-351: undone from a banner, not confirmed first, PR-019). Deleting again
  changes nothing. **`204`**.

#### `POST /api/campaigns/{campaign_id}/planning/arcs/{arc_id}/restore`

Delete's Undo: the arc comes back where it was, with its notes. Restoring a live
arc changes nothing. **Response `200`:** `Arc`. **`404`** not this campaign's.

#### `PUT /api/campaigns/{campaign_id}/planning/arcs/order`

```json
{ "ids": ["uuid", "uuid", "..."] }
```

Puts the arcs in this order, either way (PR-053: the drag handle, and the
keyboard's Move up and Move down). Tolerant of another window: an arc deleted
since is skipped, and a live arc the list doesn't name keeps its place after
the ones it does. **Response `200`:** `Arc[]`, the live arcs in their new order.
**`422`** an id that isn't this campaign's arc, or one named twice.

---

## Table rules & safety

A campaign's **lines** ("not in this game at all") and **veils** ("can happen,
off-screen"), and the one queue of things sent to its GMs anonymously (CAMP-18,
#121). Everyone in the campaign reads the lists; only a GM changes them or works
the queue. Anyone in the campaign, a GM included, can send something.

**What "anonymous" means here, and what makes it true:**
- A submission is stored with **no user column and no request metadata** (not
  the sender, not an address, not a session id) so nothing can be recovered
  later by any query, export or backup.
- It is dated with a **day** in the campaign's timezone (`submitted_on`), never
  a time. Inside a day, rows are listed by their random id.
- The `POST` is **kept out of the access logs**: uvicorn's and slowapi's in the
  backend, and nginx's in the frontend image. An operator's own reverse proxy
  needs the same (see `docs/OPERATIONS.md` → "Anonymous submissions and your
  logs"). The request's own log context carries no user id.
- The GMs' bell row, `safety_waiting`, is written with **no actor**, to **every**
  GM (a co-GM who sent it is told like the others), and says only "Something is
  waiting in Table rules & safety".
- The response is `{"sent": true}`: not even the row's id.
- Nothing expires a submission; it waits until a GM adds it or dismisses it
  (T11). Account deletion leaves the queue untouched, since nothing in it could
  find the account. Export never includes it.

**`SafetyEntry`:**
```json
{
  "id": "uuid",
  "kind": "line | veil",
  "text": "Harm to children",
  "sort": 0,
  "created_at": "datetime",
  "updated_at": "datetime",
  "removed_at": "datetime | null"
}
```
There is no field saying whether an entry began as a suggestion, by design.

**`SafetySubmission`** (a GM's view of one waiting):
```json
{
  "id": "uuid",
  "kind": "line | veil | unsure | concern",
  "text": "string",
  "session": { "id": "uuid", "number": 13, "title": "string | null" },
  "submitted_on": "2026-09-22"
}
```
`session` is `null` except for a concern about a session.

### `GET /api/campaigns/{campaign_id}/safety`

Any member. **Response `200`:**
```json
{
  "lines": ["SafetyEntry"],
  "veils": ["SafetyEntry"],
  "can_edit": "boolean — a GM of this campaign",
  "waiting": ["SafetySubmission"]
}
```
Each list in its order (`sort`). `waiting` is newest day first for a GM and
**`null` for a player**, who sees neither the queue nor its size. **`403`** not a
member.

### `GET /api/campaigns/{campaign_id}/safety/waiting`

A GM's. Table mode's quiet count (T4): **Response `200`:** `{ "waiting": 2 }`:
a number, with no text, kind or day. **`403`** for a player.

### `POST /api/campaigns/{campaign_id}/safety/entries`

A GM's. **Request body:** `{ "kind": "line | veil", "text": "string", "sort":
"integer | null" }`. Without `sort`, it goes at the end of its list. Text is trimmed.

**Response `201`:** `SafetyEntry`. **`422`** blank, longer than 500 characters,
or an unknown kind.

### `PATCH /api/campaigns/{campaign_id}/safety/entries/{entry_id}`

A GM's. **Request body:** `{ "kind": "line | veil | null", "text": "string |
null", "sort": "integer | null" }`; `null` leaves a field alone. Changing `kind`
without `sort` puts it at the end of its new list.

**Response `200`:** `SafetyEntry`. **`404`** another campaign's, or removed
(restore it first).

### `DELETE /api/campaigns/{campaign_id}/safety/entries/{entry_id}`

A GM's. Removes it with an undo (D12). **Response `200`:** the `SafetyEntry`
with `removed_at` set.

### `POST /api/campaigns/{campaign_id}/safety/entries/{entry_id}/restore`

A GM's. Undoes a remove; the entry comes back where it was. Restoring a standing
entry is a no-op. **Response `200`:** `SafetyEntry`.

### `POST /api/campaigns/{campaign_id}/safety/submissions`

Any member, anonymously. **Request body:**
`{ "kind": "line | veil | unsure | concern", "text": "string", "session_id":
"uuid | null" }`. `session_id` is only for a concern ("About Session 13") and
must be one of the campaign's sessions.

**Response `201`:** `{ "sent": true }`. **`422`** blank, longer than 2000
characters, an unknown kind, or a `session_id` on anything but a concern;
**`404`** a session not in this campaign; **`403`** not a member; **`429`** more
than 30 an hour from one address (the limiter is in memory and keeps nothing
past the hour).

### `POST /api/campaigns/{campaign_id}/safety/submissions/{submission_id}/accept`

A GM's. Adds it to the lists and deletes it, in one transaction. **Request
body:** `{ "kind": "line | veil", "text": "string | null" }`: `text` is the
GM's wording; `null` uses the submission's own.

**Response `201`:** the new `SafetyEntry`, which carries nothing of where it came
from. **`404`** no longer waiting; **`422`** the wording is over 500 characters
(a long concern needs the GM's own words).

### `DELETE /api/campaigns/{campaign_id}/safety/submissions/{submission_id}`

A GM's. Dismisses it: the row is deleted, with no undo. **Response `204`.**
**`404`** no longer waiting.

---

## Attendance

### `GET /api/sessions/{session_id}/attendance`

Returns attendance status for all campaign members. Requires campaign membership.

**Response `200`:**
```json
[
  {
    "user_id": "uuid",
    "display_name": "string",
    "attended": "true | false | null"
  }
]
```

`attended: null` means not yet marked.

---

### `PUT /api/sessions/{session_id}/attendance/{user_id}`

Marks a member as attended or not attended. Requires GM role.

**Request body:**
```json
{ "attended": true }
```

**Response `200`:** Updated `AttendanceEntry`.

**Error responses:**
- `404`: User isn't a member of this campaign

---

## RSVP

Attendance above is the GM's retrospective record ("who turned up"). RSVP is the
prospective one ("who is coming"), owned by each member for themselves. Both live
on the same `session_attendance` row, and the RSVP field is also what a ✅ / ❌
reaction on the Discord `session_confirmed` embed writes, so the two paths never
diverge.

### `GET /api/sessions/{session_id}/rsvps`

Returns the RSVP roster: one entry per campaign member, including members who
haven't answered. Requires campaign membership. Readable whatever the session's
status.

**Response `200`:**
```json
[
  {
    "user_id": "uuid",
    "display_name": "string",
    "status": "yes | maybe | no | null",
    "responded_at": "datetime | null"
  }
]
```

`status: null` means that member hasn't answered yet.

---

### `PUT /api/sessions/{session_id}/rsvp`

Sets the **signed-in member's own** RSVP. Requires campaign membership; there is
no `{user_id}` in the path, so nobody can answer on another member's behalf.
Rate limited to 60/minute.

Open only on `confirmed` sessions and on `tentative`-mode sessions that are still
`proposed`. A vote-mode proposed session is excluded: its time-slot vote already
asks the same question.

Doesn't touch `attended`.

**Request body:**
```json
{ "status": "yes | maybe | no" }
```

**Response `200`:** The caller's `RsvpEntry`.

**Error responses:**
- `400`: RSVPs are only open on confirmed or tentative sessions
- `403`: Not a member of this campaign
- `404`: Session not found

---

## Time slots

### `GET /api/sessions/{session_id}/timeslots`

Lists all time slots for a session. Requires campaign membership.

**Response `200`:** Array of `TimeSlotResponse` objects.

---

### `POST /api/sessions/{session_id}/timeslots`

Adds a time slot to a vote-mode session. Requires GM role. Maximum 5 slots per session.

**Request body:**
```json
{ "proposed_time": "datetime" }
```

**Response `201`:** `TimeSlotResponse` for the created slot.

**Error responses:**
- `400`: Session not in proposed state, not vote mode, or already at 5 slots

---

### `DELETE /api/sessions/{session_id}/timeslots/{slot_id}`

Removes a time slot. Requires GM role. Session must still be in `proposed` state.

**Response `204 No Content`**

---

## Votes

### `GET /api/sessions/{session_id}/votes`

Returns all votes cast across all time slots of the session. Requires campaign membership.

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "time_slot_id": "uuid",
    "user_id": "uuid",
    "availability": "yes | maybe | no",
    "updated_at": "datetime"
  }
]
```

---

### `PUT /api/sessions/{session_id}/timeslots/{slot_id}/vote`

Creates or updates the authenticated user's vote for a time slot.

**Constraints:**
- Session must be `vote` mode and `proposed` status.
- One vote per user per slot; sending again replaces the previous vote.

**Request body:**
```json
{ "availability": "yes | maybe | no" }
```

**Response `200`:** `VoteResponse` for the created/updated vote.

---

### `DELETE /api/sessions/{session_id}/timeslots/{slot_id}/vote`

Removes the authenticated user's vote for a time slot. No-op if no vote exists.

**Response `204 No Content`**

---

## Milestones

### `GET /api/campaigns/{campaign_id}/milestones`

Returns all milestones for a campaign in chronological order. Requires campaign membership.

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "campaign_id": "uuid",
    "title": "string",
    "description": "string | null",
    "session_id": "uuid | null",
    "created_by": "uuid | null",
    "milestone_date": "datetime | null",
    "created_at": "datetime",
    "icon": "string | null"
  }
]
```

---

### `POST /api/campaigns/{campaign_id}/milestones`

Creates a new milestone. Requires GM role.

**Request body:**
```json
{
  "title": "string (required)",
  "description": "string | null",
  "session_id": "uuid | null",
  "milestone_date": "datetime | null",
  "icon": "xp | good | map | quests | people | places | loot | lore | null"
}
```

`icon` is the mark the milestone is drawn with on the
[timeline](#get-apicampaignscampaign_idtimeline) and must be one of those
eight; anything else is a `422`. A row written before that rule existed keeps
its value and reads back on the timeline as no mark at all.

`session_id` must be a session of this campaign, here and on `PATCH`; anything
else is a `400`, `"That session isn't in this campaign."`

**Response `201`:** `MilestoneResponse`.

---

### `PATCH /api/campaigns/{campaign_id}/milestones/{milestone_id}`

Updates a milestone. Requires GM role. Only provided fields are changed.

**Request body:** Same fields as POST, all optional.

**Response `200`:** Updated `MilestoneResponse`.

---

### `DELETE /api/campaigns/{campaign_id}/milestones/{milestone_id}`

Deletes a milestone. Requires GM role.

**Response `204 No Content`**

---

## The campaign timeline

### `GET /api/campaigns/{campaign_id}/timeline`

The campaign's sessions, milestones and wiki timeline events merged into one
list, newest first (#729, D47, `IS-094`/`IS-358`/`IS-359`). Requires campaign
membership.

**Query parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `kinds` | string | all three | Comma-separated: `session`, `milestone`, `wiki`. |

**Response `200`:**
```json
[
  {
    "kind": "session | milestone | wiki",
    "id": "string",
    "title": "string | null",
    "line": "string | null",
    "session_id": "uuid | null",
    "session_number": "integer | null",
    "at": "datetime",
    "mark": "xp | good | map | quests | people | places | loot | lore | null",
    "editable": "boolean",
    "source": {
      "entry_id": "uuid",
      "entry_title": "string",
      "chapter": "People | Places | Groups | Things | Events | Lore"
    }
  }
]
```

- `400` for an unknown value in `kinds`, as with
  [`search-all`](#get-apicampaignscampaign_idsearch-all).
- `at` is the thing's own date if it has one, else the time of the session it
  belongs to, else when it was created, so a milestone recorded against a
  session with no date of its own sits against that session.
- `id` is a string because only two of the three kinds have a primary key. A
  wiki event is `"{entry_id}:{event_id}"`; a *generated* milestone (an NPC's
  repeat appearance, which has no row at all) is `"npc:{npc_id}:{session_id}"`.
  Neither can be written back to, and neither is offered as if it could.
- `editable` is whether **this reader** can edit **this line here**: true only
  for a GM, and only for a stored milestone. Sessions and wiki events are
  edited on their own pages.
- `session_number` is always `null`. Wayside Table has no per-campaign session
  numbering (#760).
- `source` is present only for `wiki`.
- A wiki event whose `visibility` is `gm` is never returned to a player, and
  one whose visibility is `player_private` only to a GM or the entry's primary
  owner; the same rule the wiki itself applies.
- Sessions appear once they have been played (`completed` or `in_progress`).

---

## Pages

Campaign wiki pages (NPCs, locations, factions, items, events, etc.). All `/lore` endpoints require campaign membership; write operations require GM role.

### `GET /api/campaigns/{campaign_id}/lore`

Returns all approved pages for a campaign.

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `search` | string | No | Case- and accent-insensitive filter over the title, the text, the facts and the aliases the reader may see (max 200 chars). Results come back in the [search order](#search-order): best name match first |

**Response `200`:** Array of page objects:
```json
[
  {
    "id": "uuid",
    "campaign_id": "uuid",
    "entry_type": "location | faction | npc | item | event | other",
    "title": "string",
    "body": "string",
    "linked_session_id": "uuid | null",
    "proposed_for_entry_id": "uuid | null",
    "created_by": "uuid | null",
    "created_at": "datetime",
    "updated_at": "datetime",
    "proposed_by_bot": false,
    "bot_proposed_at": "datetime | null"
  }
]
```

---

### `POST /api/campaigns/{campaign_id}/lore`

Creates a new page. Requires GM role.

**Request body:**
```json
{
  "entry_type": "location | faction | npc | item | event | other",
  "title": "string",
  "body": "string",
  "linked_session_id": "uuid | null"
}
```

**Response `201`:** Created page object.

---

### `PATCH /api/campaigns/{campaign_id}/lore/{entry_id}`

Updates a page. Saves the previous version to history before applying changes. Requires GM role.

**Request body:** Any subset of `entry_type`, `title`, `body`, `linked_session_id`.

**Response `200`:** Updated page object.

---

### `DELETE /api/campaigns/{campaign_id}/lore/{entry_id}`

Deletes a page and its version history. Requires GM role.

**Response `204 No Content`**

---

### `GET /api/campaigns/{campaign_id}/lore/proposals`

Returns pages the bot suggested, awaiting GM review. Requires GM role.

**Response `200`:** Array of page objects (same shape as above, `proposed_by_bot: true`).

---

### `POST /api/campaigns/{campaign_id}/lore/{entry_id}/approve`

Approves a bot-proposed page, making it visible to all members. Requires GM role.

If `proposed_for_entry_id` is set, approval updates that existing page
and records the previous version in lore history instead of creating a
duplicate entry.

**Response `200`:** Updated page object (`proposed_by_bot` becomes `false`).

**Errors:**
- `409`: `"Someone changed this page while the suggestion was being merged into it. Approve the suggestion again."` Nothing was changed.
- `409`: `"The page this suggestion is for is in the trash. Restore the page first, or discard the suggestion."` The suggestion is kept.

---

### Fill it in: `/api/campaigns/{campaign_id}/wiki/fill/…` (#1328)

Dice for the wiki editor and the company template. Design: `docs/design/fill-it-in.md`.
All three routes are for **whoever may make pages** (`wiki_edit.create_right`): a GM
always; a player where the campaign lets players write, and where it says "players
suggest" Save makes **suggestions** for the GMs' queue, as a hand-made page does. Where
the GMs write the wiki, a player gets `403` with the campaign's sentence. Errors are
`{"detail": "..."}`. Rate limits (per client address, the app's limiter): rolls and
the company `60/minute`, save `10/minute` (`429`).

**`POST …/wiki/fill/roll`** → `200`. Stateless; nothing is written.

```json
{ "entry_type": "npc",
  "fact": "Status",                    // a suggested fact's label, or null = "Roll the rest"
  "filled": { "Role": "Harbourmaster" },  // what the editor has; never rolled over
  "known": ["Population"],             // optional: known values (D320), never rolled
  "context": { "title": "Brenna Hask" } }
```
```json
{ "facts": [
    { "label": "Status", "value": "Alive", "kind": "value" },
    { "label": "Home", "kind": "page",
      "new": { "key": "n1", "entry_type": "settlement", "title": "Ickhurst", "body": "",
               "facts": [ { "label": "Size", "value": "Village" } ] },
      "existing": [ { "id": "uuid", "title": "Kettlebridge" } ] } ] }
```
A value comes from the page type's table for the campaign's game system (a
`dependsOn` table, such as a settlement's Population, reads the Size in `filled`). A
link fact is a **new page** from the right name generator, with its own value facts
rolled and its own links empty (one level deep), and `existing` offers up to 8 of the
campaign's pages of the fitting types that the reader can see. `422` for an unknown
`entry_type`, a label the type doesn't suggest, a known value, or free text
(`player_character` Role).

**`POST …/wiki/fill/company`** → `200`. Stateless.

```json
{ "size": "small | medium | large | null", "trade": "smithy | … | null", "location_id": "uuid | null" }
```
`null` is "Surprise me". The magic trade is only offered where the game system sells
magic (`pf2e`, `dnd5e`), else `422`. `location_id` is a settlement the reader can see
(else `422`); without one a new settlement page is offered. The response is the
business page's draft:
```json
{ "size": "medium", "trade": "smithy", "title": "Hask & Kin", "body": "…",
  "facts": [ { "label": "Trade", "value": "Smithy" },
             { "label": "Owner", "value": "Hask Pennick", "page_key": "p1" },
             { "label": "Staff", "value": "…", "page_key": "p2" },
             { "label": "Location", "value": "Ickhurst", "page_key": "p5" },
             { "label": "Prices", "value": "Fair" }, { "label": "Hours", "value": "Dawn to dusk" } ],
  "does": ["…", "…"],
  "location": { "place": "Ickhurst", "need": "river", "text": "…", "existing_id": null },
  "pages": [ { "key": "p1", "entry_type": "npc", "title": "Hask Pennick", "body": ":::gm\nSecret: …\n:::",
               "facts": [ { "label": "Role", "value": "Master of the ironworks" },
                          { "label": "Trait", "value": "…" },
                          { "label": "Want", "value": "…", "visibility": "gm" },
                          { "label": "Fear", "value": "…", "visibility": "gm" } ] } ] }
```
What it does is the business page's text; the owner's secret and each rumor are
`:::gm` blocks on the page they are about; want and fear are GM-only facts on the
owner. A **player's** draft leaves the GM-only parts out (a player couldn't save
them). `Staff` is one fact per person.

**`POST …/wiki/fill/save`** → `201`. One transaction.

```json
{ "page": { "id": "uuid | null", "entry_type": "business", "title": "Hask's Forge", "body": "…",
            "facts": [ { "label": "Owner", "page_key": "p1" },
                       { "label": "Location", "related_entry_id": "uuid" },
                       { "label": "Trade", "value": "Smithy" } ] },
  "pages": [ { "key": "p1", "entry_type": "npc", "title": "Hask Pennick", "body": "",
               "facts": [ { "label": "Role", "value": "Owner and smith" } ] } ] }
```
- `page.id` null: the editor's page is made too. Set: the page exists, only its facts
  are added (a label the page already has filled is kept; `title`, `body` and
  `entry_type` are ignored), and only by someone who may edit it (`403`, `404`).
- **The editor's new page** (`page.id` null) also takes what a hand-made page takes, written in the same savepoint so the page is never stored with another audience: `audience` (a GM's; a player's is refused `403` except her own handout, as on `POST …/lore`), `pronouns`, `timeline_events`, `image_caption`, `image_map_id` and `facts_dismissed`. They are refused (`422`) on a page that exists.
- `page.base_version_id` (optional, with `page.id`): the version the editor started from. If the page has changed since, `409` with `{ "detail": "…", "current": {…the page as it now is…} }`, as `PATCH …/lore/{entry_id}` answers, and nothing is made.
- A fact points at another page of the save by `page_key` (its value is that page's
  title), or at a page the campaign has by `related_entry_id`. That page must be in
  this campaign and visible to the reader, else `422` (a page elsewhere and one the
  reader can't see aren't told apart).
- Limits: 12 new pages (counting the editor's own new page), 40 facts per page, the
  existing title (200) and value (300) lengths; the text goes through the wiki's text
  checks (a player can't write a `:::gm` block or a non-public fact: `403`/`422`).
  The new pages are for everyone at the table (D166).
- A fact takes `visibility`, or an `audience` (a party, chosen people) as `PATCH …/lore/{entry_id}`
  takes one, by the same rules.
- **D72:** every title is checked before anything is written (the same name a page the
  reader can see has, ignoring case and spacing, or two titles in the save alike). `409`:
  `{ "detail": "…", "clashes": [ { "key": "p1", "title": "Hask Pennick", "existing_id": "uuid | null" } ] }`
  (`key` is `"page"` for the editor's page; `existing_id` is null when the clash is
  between two pages of the save). Nothing is renamed.
- A page's one-line AI summary is queued after the commit, **only for a page the
  request gave text** (and not for a suggestion).

**Response `201`:** `{ "page": {…lore entry…}, "made": [ { "key": "p1", "id": "uuid", "title": "…" } ] }`.
Under "players suggest": **`202`** `{ "detail": "…", "suggested": true, "page_id": "uuid", "made": […] }`,
the pages being suggestions (`proposed_by_bot`), and `403` for facts on an existing page.

---

### `GET /api/campaigns/{campaign_id}/lore/{entry_id}/history`

The page's versions as its History draws them (#1825), newest first, starting
with the page as it is. For anyone who may edit the page, and starting where it
was last shared with them, as `GET …/versions` below.

Each version here is **the page a save made**, with that save's author and time.
(A row of `GET …/versions` is the page *before* a save, with the save's.) Every
version is cut for the reader before it is counted or compared. Saves that
changed nothing the reader can see are left out, and their versions are one.

**Query parameters:** `limit` (1 to 500, default 30).

**Response `200`:**
```json
{
  "title": "Odile Marsh",
  "entry_type": "npc",
  "total": 5,
  "version_id": "uuid",
  "can_restore": true,
  "versions": [
    {
      "id": "now",
      "saved_at": "2026-09-16T21:40:00Z",
      "saved_by": "Dana",
      "is_now": true,
      "is_first": false,
      "is_shared": false,
      "before_id": "uuid",
      "changes": {
        "renamed_from": null, "kind": false, "pronouns": false,
        "paragraphs_added": 1, "paragraphs_removed": 0, "paragraphs_changed": 0,
        "spacing": false, "facts": 0, "timeline": 0, "reordered": false, "stats": false
      },
      "same_as": null,
      "gm_only": true
    }
  ]
}
```

- `id` is `now` for the page as it is, else a version's id, which `POST …/versions/{version_id}/restore` takes.
- `version_id` is the page's own, to send as `if_version_id` with a restore.
- `is_first` is the page as it was made. `is_shared` is the page as it was when it was shared with this reader; its `saved_at` and `saved_by` are `null` when that isn't known.
- `changes` is against `before_id`, and `null` on the oldest version.
- `same_as` is the newest earlier version this one is the same as: a restore.
- `gm_only` is for GMs: no player who can open the page can see what this save changed.

**Errors:** `403` for someone who can't open or can't edit the page.

---

### `GET /api/campaigns/{campaign_id}/lore/{entry_id}/history/{version_id}`

One version as the page it was. `version_id` is an `id` from the list, or `now`.

**Response `200`:** the list's `id`, `saved_at`, `saved_by`, `is_now`, `is_first`
and `is_shared`, with `title`, `entry_type`, `pronouns`, `text`,
`sidebar_fields`, `timeline_events`, `links` (as `GET …/lore/{entry_id}` gives
them: where each name goes today), `older_id`, `newer_id`, `version_id` and
`can_restore`.

**Errors:** `404` for a version that isn't in this reader's list.

---

### `GET /api/campaigns/{campaign_id}/lore/{entry_id}/history/compare`

What changed from one version to another, for this reader.

**Query parameters:** `before` (required) and `after` (default `now`): any two ids
from the list, in either order.

**Response `200`:** `title`, `before` and `after` (as in the list), `version_id`,
`can_restore`, `versions` (every version there is to choose from), `same`, and:

- `name`, `kind`, `pronouns`: `{was, now}`, or `null` when unchanged.
- `text`: the steps in the page's order, or `[]` when unchanged. Each is
  `{op: "same", paragraphs: [{text, block}]}`, `{op: "added" | "removed", text, block}`,
  or `{op: "changed", words: [{op, text}], block, was_block}`. `block` is the block
  the paragraph is in, `{kind: "gm" | "party" | "for" | "unknown", who: [], party}`, or `null`.
  `spacing` is `true` when only the spacing differs.
- `facts`, `timeline`: `[{op, was, now, only_details}]`, each row whole.
  `only_details` means the words are the same, and what the row links to or who
  can see it isn't. A GM's rows have an `audience`. `facts_reordered` and
  `timeline_reordered` are `true` for the same rows in another order.
- `stats`: whether the page's own stat block changed. A sheet has its own versions.

**Errors:** `404` for a version that isn't in this reader's list.

---

### `GET /api/campaigns/{campaign_id}/lore/{entry_id}/versions`

Returns the edit history for a page, newest first, to anyone who may edit the
page. GMs get all of it. For anyone else it starts where the page was last
shared with them (D409, #1644): the newest version they could not have read,
and everything before it, is left out. A version from before Wayside Table
recorded who could read it is included only if they made the page or had edited
it by then. A name the page no longer goes by is given only if they can see it
among its other names. `POST …/versions/{version_id}/restore` takes the same
versions, and answers `404` for any other.

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `limit` | integer | No | Only the newest this many of the versions the reader gets. Without it, all of them |

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "entry_type": "string",
    "title": "string",
    "body": "string",
    "edited_by": "uuid | null",
    "created_at": "datetime"
  }
]
```

---

### Picture uploads: what is taken, and what is refused before it is opened

Three routes take a picture as `multipart/form-data` with one part, `file`:

| Route | Who | Size cap | Most pixels |
|-------|-----|----------|-------------|
| `POST /api/campaigns/{campaign_id}/lore/{entry_id}/image`: a page's picture. **`200`** `{ "image_url": "string" }` | anyone who may edit the page directly | `MEDIA_MAX_UPLOAD_BYTES` (8 MB) | 4080×3072, about 12.5 million; a JPEG over that is stored smaller (below) |
| `POST /api/campaigns/{campaign_id}/lore/{entry_id}/attachments`: a file on a page (an image, a PDF or plain text). **`201`** the attachment | the same | the same | the same, for an image |
| `POST /api/campaigns/{campaign_id}/maps/{map_id}/image`: a map's picture. **`200`** the map | GM | `MAP_MAX_UPLOAD_BYTES` (75 MB) | 8192×6144, about 50 million, and one frame |

`POST /api/campaigns/{campaign_id}/lore/{entry_id}/image/from-url` (GM only, body `{ "url": "https://…" }`) fetches a picture and puts it through the same check as the first row.

A JPEG, PNG, WebP or GIF is taken, by its first bytes and never by its name or `Content-Type`. It is re-encoded before it is stored, which strips every scrap of metadata on every path: EXIF (a phone photo's **GPS** above all), XMP, ICC profiles, JPEG and GIF comments, and PNG text chunks, keeping only what a format needs to render (transparency, and an animation's frame timing). Before the EXIF goes, the orientation it carries is applied to the pixels (#1079): a photograph a phone stored as landscape pixels with `Orientation` 6 is stored upright, as every viewer showed it, and so for each of the eight orientations in a JPEG, a PNG or a WebP. A size told in a refusal, and a map's `width` and `height`, are the upright ones. An orientation that isn't 1 to 8, or an EXIF block that can't be read, is ignored and the picture is stored as its pixels lie. A picture stored before this isn't changed: its orientation went with its EXIF, so one that is on its side is put right by uploading it again. A WebP is stored as a JPEG, or as a PNG if it has transparency or was stored without loss; the others keep their type.

**The pixels are counted from the picture's header, before anything is decoded (#1074).** Memory to decode a picture goes by its pixels and not by the size of its file: a 450 KB PNG of 12000×12000 in one flat color used to end the backend. The count is width × height × frames, and each side may be at most 16,384. Two kinds cost more to check and count for more, and an animated GIF has a rule of its own:

| Kind | Counts | Largest page picture or attachment | Largest map |
|------|--------|------------------------------------|-------------|
| JPEG (RGB or gray, baseline), PNG, a GIF of one frame | once | 12.53 million pixels; a JPEG over that is made smaller, up to 108 million (below) | 50.33 million |
| A CMYK JPEG | twice | 6.27 million as it is; over that, made smaller (below) | 25.17 million |
| A progressive JPEG | twice for a page picture or attachment; **once** for a map | 6.27 million as it is; over that, made smaller up to 8.95 million (below) | 50.33 million |
| An animated GIF | 6 × one frame + all its frames ÷ 4, and at most 1,000 frames | see below | not taken: a map is one picture |
| WebP | four times | 3.13 million (2040×1536) | 12.58 million |

A JPEG that says it holds more than one picture (a phone's HDR photograph, with its gain map behind it) counts once: only the first is read.

**A progressive JPEG** holds the whole image as coefficients and decodes it in several passes, about 2.4 times a baseline JPEG of the same size, so a page picture or an attachment may be 6.27 million pixels as a progressive JPEG against 12.53 million as a baseline. Over 6.27 million it is made smaller, up to 8.95 million (below). A map is decoded in the worker (1 GB), which has room, so a map progressive JPEG counts once. A JPEG with more than 32 scans (`SOS` markers) is refused whatever its pixels: a normal progressive has about ten, and a crafted file with hundreds would be slow to decode.

**A JPEG over the bound is made smaller, not refused (#1096).** A page's picture or an image attachment that is a JPEG with more pixels than the table above allows is decoded at a half, a quarter or an eighth of its size, whichever is the largest that is within the bound, and that is what is stored: a 24 MP photograph of 5712×4284 is stored as 2856×2142, a 48 MP one of 8064×6048 as 4032×3024. The JPEG decoder does this while it reads the file, so the picture is never held at full size and costs the server what the smaller picture costs. It applies on upload, from a web address and on import alike. What follows from how it is done:

- **The stored picture has between a quarter of the bound and the bound**, and its shape is the original's to within a pixel (each side is divided and rounded up). It is never made larger. The scales are powers of two, so a JPEG just over the bound comes out at a quarter of its pixels: 4096×3072 is stored as 2048×1536. A picture within the bound is stored exactly as before.
- **The orientation is applied after it is made smaller**, and the metadata is removed before it is opened, as for every picture.
- **Each kind of JPEG has a ceiling**, counted from the header like the bound, past which it is refused with nothing decoded:

| Kind of JPEG | Stored as it is, up to | Made smaller, up to | Decoded to |
|--------------|-----------------------:|--------------------:|------------|
| Baseline, RGB or gray | 12.53 million pixels | 108 million (12000×9000) | at most 12.53 million |
| Baseline, CMYK | 6.27 million | 108 million | at most 6.27 million (it is held twice) |
| Progressive, or with more than one scan | 6.27 million | 8.95 million | a half each way |
| Progressive and CMYK | 4.18 million (it counts three times) | 6.96 million | a half each way |

A progressive JPEG's ceiling is low because the decoder holds the whole picture as coefficients before it scales anything, whatever scale it is asked for. The same photograph saved as a baseline ("standard") JPEG may be 108 million pixels.

- **Only a JPEG.** The image library can't decode a PNG or a WebP smaller than it is, so one over the bound is refused as before, and the sentence says a JPEG of the same picture may be larger. An arithmetic-coded or lossless JPEG (no camera writes one) isn't made smaller either. **A map is never made smaller**: it has its own bound and is decoded whole in the worker.
- **Nothing in the response says the picture was made smaller.** The page-picture route answers `{ "image_url": "…" }` and the attachment route the attachment (`bytes` is the size of the stored file); neither carries a width or a height, and nothing stores one for a page's picture or an attachment. The picture served at `image_url`, or at the attachment's file route, is the smaller one.
- **The size cap comes first.** A JPEG over `MEDIA_MAX_UPLOAD_BYTES` (8 MB) is refused for its size whatever its pixels, and a phone's 48 MP photograph is often larger than that.

**A GIF's frames may not reach past the logical screen.** A GIF carries a screen size and a size and position per frame; a frame that reaches past the screen makes the image library grow its buffer and allocate at the larger size on decode. Every frame's extent is checked from the raw bytes before anything is decoded, and a GIF with a frame larger than the screen is refused.

**A picture's metadata is removed before it is opened, not only before it is stored (#1087).** Opening a picture makes the image library parse its metadata in full; a JPEG's EXIF is read to find the resolution, following every directory entry to the bytes it names, and that cost is the file's to set, not the picture's: a 70 kB JPEG could take the open alone to over a gigabyte, before the pixel check above. So every metadata segment (EXIF, the MPF multi-picture directory, ICC, Photoshop, XMP and comment segments in a JPEG; text, ICC and EXIF chunks in a PNG; EXIF, XMP and ICC chunks in a WebP; comment, plain-text and application extensions in a GIF) is stripped from the bytes before the library is handed them, leaving the structure and the pixels. The JFIF `APP0` and a 12-byte Adobe `APP14` are kept, because the JPEG decoder reads them (the Adobe transform byte tells YCCK from CMYK and RGB from YCbCr; dropping it would change the stored colors), not for any metadata they carry. A file built from more than a few thousand such segments is refused with `This picture is built from far more pieces than any ordinary one, which would be slow to read. It was not read.`; a picture's own image data (a PNG's `IDAT`/`fdAT`, a WebP's image chunks; an honest large picture has thousands) isn't counted towards that limit. Honest files keep working: a phone photo with an embedded thumbnail and a maker note, an HDR/MPO with a second image, and an edited photo with a large XMP block are all taken, and a photo's EXIF orientation is still honored (its tag is read as the metadata is dropped).

**An animated GIF** is held to what it costs to write again, which goes mostly by the size of one frame: `6 × width × height + width × height × frames ÷ 4` may be at most 12.53 million, and it may have at most 1,000 frames. Many small frames are cheap and two large ones aren't: 480×270 may have 362 frames, 800×600 may have 80, 1280×720 may have 30, and the largest frame an animation may have is 1.93 million pixels (1851×1041, with two frames). The total over all frames is at most 50 million pixels, which also keeps the check to a few seconds. A GIF is written again from its decoded frames, and one that would come out at more than twice the size cap (16 MB) is refused while it is being written. An animated PNG or WebP isn't kept as an animation (its first frame is stored), and is counted by the plain rule above.

**Refusals**, all `422` with `{ "detail": "…" }`, and all before the picture is decoded:

| When | `detail` |
|------|----------|
| Too many pixels | `This picture is 12000 × 12000 pixels, 144 million pixels in all. The largest picture taken here is 12.53 million pixels.` For a kind that counts for more: `… The largest WebP picture taken here is 3.13 million pixels. As an RGB JPEG or a PNG it may be 12.53 million pixels.` A PNG, a WebP or a GIF of one frame that a JPEG could be larger than is told so (#1096): `This picture is 5712 × 4284 pixels, 24.47 million pixels in all. The largest picture taken here is 12.53 million pixels. A JPEG of the same picture may be larger, up to 108 million pixels: it is made smaller as it is stored.` A JPEG past the ceiling of its kind: `This picture is 12000 × 9001 pixels, 108.01 million pixels in all. The largest JPEG taken here is 108 million pixels.` (`The largest CMYK JPEG …` for a CMYK one), and a progressive one: `This picture is 3600 × 2700 pixels, 9.72 million pixels in all. The largest progressive JPEG taken here is 8.95 million pixels. As a baseline JPEG it may be 108 million pixels.` A map's progressive or CMYK JPEG, and a JPEG of a kind that isn't made smaller, keep the earlier wording (`… The largest CMYK picture taken here is 25.17 million pixels. As an RGB JPEG or a PNG it may be 50.33 million pixels.`). With frames (an animated PNG): `This picture is 500 × 400 pixels in 80 frames, 16 million pixels in all. …` |
| A GIF with a frame larger than the screen | `This GIF has a frame larger than the picture itself, which no ordinary GIF does. It was not read.` |
| A JPEG with no picture in it, or whose header isn't one a decoder reads: no scan, an end-of-image or a second start-of-image before the scan, a segment whose length is under two or runs past the end of the file (#1096) | `Could not decode image: this JPEG has no picture in it`, `Could not decode image: bad JPEG segment length` or `Could not decode image: bad JPEG marker 0x…` |
| A JPEG over the bound whose smaller decode didn't take (not expected: it would mean the image library changed) | `This picture is larger than this server keeps, and it could not be made smaller on the way in. A smaller copy of it will be taken.` |
| A JPEG with too many scans | `This JPEG has more than 32 scans, which no ordinary one does and which would be slow to read. It was not read.` |
| An animated GIF with too many frames for its size | `This picture is 800 × 600 pixels in 100 frames, 48 million pixels in all. At 800 × 600 an animated GIF may have 80 frames here.` |
| An animated GIF whose frames are too large | `This picture is 1920 × 1080 pixels in 30 frames. The largest frame an animated GIF may have here is 1.93 million pixels.` |
| A GIF that would be stored at more than twice the size cap | `This animation would be stored as more than 16 MB. One with fewer frames, or smaller ones, will fit.` |
| A side over 16,384 | `This picture is 20000 × 300 pixels. The longest side taken here is 16,384 pixels.` |
| More pixels than the image library opens at all | `This picture has more than 178.96 million pixels, which is more than this server opens.` |
| A map with more than one frame | `A map is one picture, and this one has 3 frames. Save it as a still picture and add that.` |
| Over the size cap (refused by the size the upload arrived at, before it is read) | `Image exceeds maximum size of 8 MB` (`File exceeds …` for an attachment; `75 MB` for a map) |
| Not a picture this takes | `Unsupported image type: <type>. Allowed: JPEG, PNG, WebP, GIF.` |
| A page's picture or an attachment that is damaged | `This image is damaged or incomplete, so it could not be read.` |

**A map's picture is checked after the route has answered, in the worker.** Decoding a large map doesn't fit in the backend whatever its pixel bound. So the map route stores the upload on disk in pieces, refuses at once what the table above can tell from the header, and answers `200` with the map as it now stands:

```json
{ "id": "uuid", "tiles_status": "cutting", "tiles_failure_reason": null, "has_image": false, "width": null, "height": null, "…": "…" }
```

Poll `GET /api/campaigns/{campaign_id}/maps/{map_id}` until `tiles_status` is no longer `cutting`:

- `image_version` is a short string that changes when the picture does, and `null` while there is none. `parent_marker_id` is `null` for a reader who can't see that marker.
- `has_image` turns `true`, with `width` and `height`, as soon as the picture has passed; `tiles_status` turns `ready` when its tiles are cut. `GET …/maps/{map_id}/image` is `404` until the picture has passed.
- If the picture doesn't pass, `tiles_status` is `failed` and `tiles_failure_reason` says why, in a sentence for the GM: the pixel sentence above, `That picture couldn't be read as an image.`, `This image is damaged or incomplete, so it could not be read.`, `The server couldn't finish checking that picture.` (the check ended its worker; it isn't tried again) or `The server couldn't start checking that picture.` (the task couldn't be queued; this one is in the upload's own `200`). Each is followed by what the map has now: `The map has no picture. Add its picture again.` or `The map keeps the picture it had.` In the second case, with the old picture's tiles whole, `tiles_status` goes back to `ready` and the map is still served in tiles; `tiles_failure_reason` stays until the GM sends `PATCH` with `picture_refusal_seen: true`, or another picture.
- **A map that already had a picture keeps it, and keeps serving it and its size, until the new one has passed.** Only then are the old picture and the tiles cut from it removed. If the new one fails, nothing of the old one is touched.
- A second upload before the first has been checked takes its place; so does an upload over a picture that came in an import and is still waiting.

The worker must be running for a map to get its picture (`docs/OPERATIONS.md`, "Campaign exports and imports: size, time and disk").

---

### `GET /api/campaigns/{campaign_id}/export`

Downloads a zip archive of all campaign data. Requires GM role. No request body.

The archive contains:
- `data.json`: everything, for `POST /api/campaigns/import` (schema version 21: a sheet holds no id of a content pack or a record, and names each record it came from as `rule_ref`, described below (#1095); since 19, a rule names its content pack and its record in it, as `rule_ref` on a shelf card, a pin and a prep item and `based_on_rule` on a page, described below (#1070); since 18, each page's `attachments` and the map in `atlas`, with their files, described below (#991 part 2); since 17, each page's `quest` and `sheet`, and `sheet_definitions`, described below (#991); since 16, `wiki_bin`, the wiki pages in the trash, described below (#1009); since 15, `story_arcs`, `prep` and `shelf`, described below (#830); since 14, a wiki page's `body` holds its GM and private notes as blocks and each page carries its `audience`; since 13, `discussions`, the threads and posts with their audiences, answers, verdicts and canon references: not deleted threads, follows or reads; an import narrows every audience but `table` and `party` to the GMs and names writers who have no account (`imported_starter`, `imported_author`); since 12, `table_rules`, the campaign's standing lines and veils as `[{kind, text, sort}]` (#121): never anything waiting in the anonymous safety queue; since 11, a session's `notes` carry D97's audience in `visibility`: `mine`, `table` or `gm`: and there is no `session_notes`; since 21, the in-world calendar and its dates; the import takes versions 2–21, including 2–10's `private`/`public` notes and `session_notes`)
- `sessions/YYYY-MM-DD_<title>.md`: one file per non-canceled session (title, date, summary, transcript if present, the table note under `## Notes`). Where two would have one name, in any mix of capitals, the later one gets a number (`…_untitled_2.md`), here and under `wiki/` (#1652)
- `wiki/<type>_<title>.md`: one file per approved page that isn't in the trash. A quest's file has a `## Quest` section (status, main or side, who gave it, the reward, the sessions it started and ended in, and its objectives), and a page with a sheet a `## Stat block` section (the block as the page prints it). Both are the GM's own view: an objective or a line the table doesn't read is there, followed by `  - Visibility: <kind>`, as a fact is
- `media/lore/<key>.<ext>`: a live page's picture; `media/bin/lore/<key>.<ext>`: the picture of a page in the trash
- `media/files/<key>_<n>.<ext>`: a live page's attachments (a handout's PDF, an image, a text file), in the order they were added; `media/bin/files/<key>_<n>.<ext>`: those of a page in the trash (schema 18)
- `media/maps/<key>.<ext>`: each map's original image (schema 18). A map's tiles aren't in the archive: they are cut again on the server that imports it
- `milestones.md`: all milestones in chronological order
- `members.md`: member roster: each member's name and role on one line, and their character under it (`  - Character: *Name* (the character's pronouns: …)`), then sheet URL and notes. The pronouns are the character's and say so; a player's own pronouns are never in the archive
- `README.md`: campaign overview; it counts the live pages, says how many pages are in the trash, and under `## Files left out` lists each file the archive had no room for, with its page or its map (see "Files and the map", below)

The Workbench's run history (the prompts, the provider, the model and the cost of each run) isn't carried by an export (D283); what a GM kept from a run is.

**Response `200`:** `application/zip` with `Content-Disposition: attachment; filename="<campaign-name>_export.zip"` and a `Content-Length`. The archive is built in a temporary file on the server and sent from it (#991 part 2), so it is the server's disk that an export needs room on, not its memory: see `docs/OPERATIONS.md`, "Campaign exports and imports: size, time and disk". Pictures, attachments and maps are stored in the archive as they are, copied from their files and never held in memory; the text is deflated. **The archive is made to fit this server's own import limit** (`GET /api/admin/settings/import-limit`): a file that would take it past the limit is left out and listed, and so is `data.json`, which an import reads up to 24 MB of (#1652). A session's `summary_versions` and `transcript_versions` write a version that is the text showing now as `"current": true` in place of its `text`; if `data.json` would still be too large, the oldest versions are left out, transcripts before summaries, and the README lists them under `## Older versions left out`. An export can therefore be imported where it was made, unless what the campaign holds now is more than 24 MB by itself: then the archive is still complete, and its README says it can't be imported. The web app follows a link to this route, so the browser makes the download itself.

#### Importing: `POST /api/campaigns/import`

Any signed-in user. `multipart/form-data` with one field, `file`: the export's `.zip`. It always makes a new campaign, owned and run by whoever imports it. Rate limit: 5 a minute.

**The server takes the file and its worker reads it** (#1054, D281). The request receives the upload, checks what can be checked without reading it (it is a zip an export could have made: the first eight rows of the table below), stores it where the worker can read it, and answers at once. Everything else an import does (reading `data.json`, storing files, making the campaign) happens in the background, as one database transaction: an import either makes its whole campaign or nothing.

**Response `202`:** the import's job, `{ "id": "uuid", "status": "waiting", "created_at": "datetime", "result": null, "status_code": null, "detail": null }`. Follow it with `GET /api/campaigns/import/jobs/{id}`, below. (`status` is `waiting` unless the worker has already got to it by the time the answer is written.)

**What the import answers, once it is done** (the job's `result`; before #1054 this was the body of a `201`): `{ "id": "uuid", "name": "string", "unlinked_member_count": 0, "sheets_left_out": [{ "page": "string", "rules": "string" }], "files_left_out": [{ "kind": "picture|attachment|map", "name": "string", "reason": "export|limit|pixels|too_large|count", "size_bytes": 0 }], "rule_links": { "relinked": 0, "other_version": 0, "left_alone": 0, "no_pack": 0, "no_entry": 0 }, "clone": null }`. `clone` is only for `POST /clone` (what didn't come, above) and `null` for an import. `files_left_out` (schema 18) is each file that didn't come, with the page or the map it belongs to: see "Files and the map", below. Both lists are `[]` when everything came. `rule_links` (schema 19) counts the rules that found their content pack on this server and the ones that didn't: see "Rules and their content packs", below. Every count is `0` for a file with no rules and for a file older than schema 19.

**The file's size.** The largest file an import takes is an instance setting, **1 GB unless an administrator has changed it** (`GET|PUT /api/admin/settings/import-limit`, 100 MB to 4 GB). The limit is the file's own size, and the same number bounds what the archive may unpack to.

- `413` `{"detail": "This file is larger than the 1,024 MB limit on imports. An administrator can raise it in Admin → Import a campaign."}`: the file is over the limit. A request with a `Content-Length` over it is refused before any of the file is read; one without (a chunked upload) is refused the moment the bytes received pass it. Nothing over the limit is written to disk. The server may answer while the client is still sending.
- `507` `{"detail": "This server ran out of room while receiving the file. Nothing was imported."}`: the disk the upload is held on filled up.
- A job that ends `failed` with `status_code` `507` and `"This server ran out of room while storing the campaign's files. Nothing was imported."`: the media volume filled up as a picture, an attachment or a map was stored (schema 18). What the import had stored is removed.

**When the import is refused before its body is read** (#991 part 2, so that a slow or many-at-once upload can't exhaust the server's disk or memory):

- `503` `{"detail": "Another import is in progress on this server. Try again in a few minutes."}`, with a `Retry-After` header: two imports are already under way on this server. Retry shortly.
- `429` `{"detail": "You already have an import in progress. Wait for it to finish before starting another."}`: this user already has an import under way; one person has one at a time.

An import is **under way** from the moment its upload begins until its job ends: while the file arrives, while it waits for the worker, and while it is read. The two limits are counted from the jobs themselves, so they hold for the whole server however many backend processes it runs (before #1054 they were counted in each process, of uploads only). An upload that has sent nothing for five minutes no longer counts.

- `503` `{"detail": "This server could not start reading the file. Nothing was imported. Try again in a few minutes."}`: the file was received and the worker couldn't be asked to read it (its queue is unreachable). The file is removed.
- `408` `{"detail": "The upload stopped partway. Nothing was imported. Try again."}`: no bytes of the body arrived for 120 seconds while it was being received.
- `408` `{"detail": "Wayside Table stopped the upload because it was too slow. Nothing was imported. Try again on a faster connection, or later."}`: more than 120 seconds in, the upload had averaged under 64 KiB a second (about 0.5 Mbit/s) since it began. A floor on progress, not only on silence, so that a client sending a byte now and then can't hold one of the server's two places.

**What is refused, each in words and with nothing imported** (#1054). The file is held on disk and read one named entry at a time; an entry's declared size is checked before it is read, and the bytes it really unpacks to are counted as they are read, so a file that lies about a size is refused without being unpacked. The first eight rows are refused by the request itself, as a `422` `{"detail": "…"}`. The rest need the file read, so they are the job's end: `status` `failed`, `status_code` `422`, and the sentence in `detail`.

| The file | `detail` |
|----------|----------|
| Its name doesn't end in `.zip` | `Uploaded file must be a .zip archive.` |
| The form has no `file` | `No file was uploaded. Choose the export's .zip file.` |
| It isn't a zip, or is cut short | `Uploaded file is not a valid zip archive.` |
| It has no `data.json` | `This archive does not contain a data.json file. …` |
| It has more than 20,000 entries | `This archive has more than 20,000 files in it, which is more than a Wayside Table export holds. Nothing was imported.` |
| Two entries share a name (not the Markdown files under `sessions/` and `wiki/`, which an import doesn't read and which exports made before #1652 could repeat) | `This archive holds two files named '<name>'. A Wayside Table export never does. Nothing was imported.` |
| An entry is encrypted | `This archive is password-protected, and an import cannot read it. Import the export as Wayside Table made it.` |
| An entry is compressed with anything but store or deflate (e.g. bzip2 or LZMA) | `'<name>' in this archive is compressed in a way a Wayside Table export never uses. Nothing was imported.` |
| `data.json` unpacks to more than 24 MB | `'data.json' in this archive is larger than an import takes (24 MB). Nothing was imported.` |
| `data.json` holds more than 1,200,000 values (its commas, colons and opening brackets outside strings: every value and every key) | `data.json holds more than an import reads (1,200,000 values). Nothing was imported.` |
| It holds more of one kind of thing than an import takes: more than 5,000 sessions, 50,000 wiki pages, 500 members or 500,000 transcript lines, or more of a smaller thing than its own bound (#1105). Counted before anything is built, and the first kind over is the one named | `This file has 80,000 sessions; the most taken in one import is 5,000. Nothing was imported.` |
| Reading it grows the worker's process by more than 400 MB all the same: the backstop, for what a count doesn't see (the size of the text inside the rows). A file at the bounds above doesn't reach it | `This file holds more than this server can read in one import. Nothing was imported.` |
| `data.json` isn't JSON, or is nested too deeply to parse | `data.json is not valid JSON: …` / `data.json is nested too deeply to read.` |
| `data.json` is JSON but not an object | `data.json is not a Wayside Table export: it must hold one object.` |
| In a file older than schema 18, a page's picture unpacks to more than the picture limit (`MEDIA_MAX_UPLOAD_BYTES`, 8 MB). In a schema 18 file it is left out and listed instead (`too_large`) | `Lore entry '<title>' has an invalid bundled image: '<path>' in this archive is larger than an import takes (8 MB). Nothing was imported.` |
| Two files in `data.json` (attachments or maps' pictures) name one entry (schema 18) | `This archive names '<path>' as more than one file. A Wayside Table export never does. Nothing was imported.` |
| An attachment isn't an image, a PDF or plain text, or is one that can't be read (schema 18) | `Lore entry '<title>' has an invalid bundled file: Unsupported file type: <type>. Allowed: an image, a PDF or plain text.` (or the upload route's own words for a damaged image or PDF) |
| A map's picture isn't a JPEG, PNG, WebP or GIF, or its header can't be read (schema 18) | `Map '<name>' has an invalid bundled image: Unsupported image type: <type>. Allowed: JPEG, PNG, WebP, GIF.` |
| `data.json` names a file that isn't in the archive, and doesn't say it was left out | `Lore entry '<title>' references missing file '<path>'.` / `Map '<name>' references missing image asset '<path>'.` |
| An entry is larger than its header says, or doesn't match its checksum | `'<name>' in this archive is damaged and could not be read. Nothing was imported.` (or `… is not the size the archive says it is.`) |
| Everything read from it, together, is over the import limit | `This archive unpacks to more than the 1,024 MB this server takes in an import. Nothing was imported.` In a schema 18 file this is `data.json` alone going over: a picture, an attachment or a map that would go over is **left out and listed** instead (`files_left_out`), and the import goes on |

The fixed bounds (`data.json`'s 24 MB and 1,200,000 values, 20,000 entries, how many of each kind of thing one import takes, and the 400 MB an import may grow the worker by while it is read) aren't settings. Every kind and its bound is listed in `docs/OPERATIONS.md`, "How much one import takes"; the numbers live in `app/services/import_bounds.py`. `data.json` is the one part of the archive that is read into memory, and parsing it costs many times its size, so its bounds are set by the worker's 1 GB and not by how large an export might be: see `docs/OPERATIONS.md`, "Campaign exports and imports: size, time and disk". They were 8 MB and 400,000 values until the worker took over the reading from the backend, which has half the memory (#1054).

The `campaign` object carries `rsvp_nudge_minutes`, the lead time of the automatic "who hasn't answered" nudge (#1158); `null` is "off" and imports as off, and a file without the key (one made before it existed) imports with the default of 2880. It is an optional setting like the others in that object, so the schema version is unchanged.

**Settings, ledger and holders (#1653).** Every export carries `campaign.setup_settings`, all the settings a copy of the campaign takes (retention overrides, quorum, transcription language, scheduling and attendance defaults and the rest), and beside it `is_one_shot`, `join_requires_approval` and `media_add_mode`. The import reads them by the same rules as a setup file: a value that is not a valid one is ignored and the default stands. A loot entry adds `entry_key` (its wiki page), `party_key`, `holder_kind`, `holder_entry_key` (the page of an NPC or place that holds it) and `holder_character` (`{"name": …}`); a gold entry adds `party_key` and `character`. Loot, gold and milestones keep the `created_at` in the file, never later than the import. An import makes no characters, so what a character held goes to the party's pool with "Held by <name> before the import." added to its notes. A reveal shown on the shared screen keeps that target. All of these keys are optional, so the schema version is unchanged.

An import does not bring back who answered for a session, proposed times and their votes, how a standing changed over time, or who held an item before its present holder. The archive's README says so.

An import of a file whose `schema_version` is newer than this server reads is refused with a `422` that says so: `This archive was made by a newer Wayside Table (export schema version N); this one reads up to version M. Update this Wayside Table, then import it again.` (A server older than #1009 words it `Unsupported export schema version 'N'. Supported versions: …`.)

#### An import's job: `GET /api/campaigns/import/jobs/{id}`

Where an import has got to (#1054). **The person who started it, and an instance administrator.** To anyone else it is the same `404` as a job that doesn't exist (a refusal's sentence can name what is in the file), and so is a job whose file is still arriving.

**Response `200`:** `{ "id": "uuid", "status": "waiting|working|done|failed", "created_at": "datetime", "result": {…}|null, "status_code": 422|null, "detail": "string"|null }`.

| `status` | Means | Carries |
|----------|-------|---------|
| `waiting` | The file is on the server and the worker hasn't started on it. The worker reads one import at a time, and not while it is checking a map's picture | |
| `working` | The worker is reading it | |
| `done` | The campaign exists | `result`: what the import answers, above |
| `failed` | Nothing was imported | `detail`, the sentence for the person importing, and `status_code`, the HTTP status the import would have been refused with when it was one request |

A job that fails, beyond the `422`s and the `507` above:

| `status_code` | `detail` | When |
|---|---|---|
| `500` | `The server stopped while it was reading this file. Nothing was imported. Try again; if it stops again, the file holds more than this server can read.` | The worker process died while reading (out of memory, a restart). **The file isn't read a second time**; what it had stored is removed |
| `500` | `Reading this file took longer than this server allows an import. Nothing was imported.` | 45 minutes of reading, whatever the import was in the middle of |
| `500` | `Something went wrong on this server while it was reading the file. Nothing was imported. Try again.` | An error of the server's own |
| `500` | `The uploaded file was no longer on this server when it came to be read. Nothing was imported. Try again.` | The upload was removed from under the job |
| `503` | `This server was busy for too long to read the file. Nothing was imported. Try again.` | About an hour of asking for the worker's turn |
| `503` | `This server did not get to the file in time. Nothing was imported. Try again.` | Eight hours waiting with no worker taking it |
| `503` | `This server could not start reading the file. Nothing was imported. Try again in a few minutes.` | The job couldn't be queued (also the request's own `503`, above) |

A job's row is kept for seven days after it ends, then removed. The uploaded file is removed as soon as the job ends, however it ends.

`422` for an `id` that isn't a UUID.

#### My latest import: `GET /api/campaigns/import/jobs/latest`

The signed-in person's own newest import (#1054): one that is `waiting` or `working`, or one that ended in the last 24 hours. **Response `200`:** the job, as above, or `null` when there is none. Only ever the caller's own, an administrator's included. It is how the import form finds an import again when the page was left while it was read.

#### Starting a campaign from another one (#125)

A GM of a campaign (an archived one too; an owner who is only a player is refused, as ownership grants no content, #644) can copy its **setup and world, without its history**. Three routes under `/api/campaigns/{id}`, all `require_gm`:

- `GET /setup`: what the dialog draws. `{source_name, groups: [{kind, pages: [{id, title, kind, audience, default_ticked}]}], has_maps, map_count, safety_entries, packs: [{id, name}], affirmation: {version, text, text_sha256}, members: {players, gms}}`. The world's kinds (settlement, country, geography, organization, deity, business, historical_event, artifact, creature, concept, document, npc) come first and start ticked; `player_character`, `quest` and any page made from a session (`linked_session_id`, which the AI's suggestions keep once approved) start unticked. `members` counts everyone but the caller.
- `POST /setup-file`: "Save the setup as a file". Body `{pages: [uuid], maps: bool, include_safety: bool}`. Answers the zip (`<name>_setup.zip`). `422` `{"detail": "A page you chose isn't in this campaign."}` for any id that isn't a live page of this campaign. It holds no content packs (a pack travels as its own `.qbpack`).
- `POST /clone`: "Start a new campaign from this one". Body `{name, pages, maps, include_packs, affirmed, affirmation_version, include_safety, invite_same_people}`. Answers `202` with the import's job (`ImportJobResponse`); follow it with `GET /api/campaigns/import/jobs/{id}` until `done`, whose `result.id` is the new campaign. `result.clone` says what did not come with it: `packs_left_out` (the names of the packs that could not be copied) and `invitations_failed`. The job reads `working` until the packs and the invitations have been seen to; `result.clone` is `null` only if the worker stopped before it could say. The caller owns the new campaign and is its GM, and the import's one-at-a-time limits apply (`429`/`503`). `include_packs` copies the campaign's own content packs and needs the current affirmation, else `422` with `{"detail": …, "affirmation": {version, text}}` as the pack import answers; instance packs are untouched. `include_safety` (the table's lines and veils) is honored only together with `invite_same_people`.

With `invite_same_people`, each other member of the source gets an **ordinary invitation** in the new campaign (single use, 7 days, labeled with their name; listed by `GET /campaigns/{new}/invites`, whose items now carry `invited_role`). A GM of the source is invited as a GM (`invited_role: "gm"`, honored when the invitation is redeemed or approved); the invites page itself still only makes players. Nobody is added directly.

Each of the clone and the file writes `campaign.setup.copied_out` / `campaign.setup.file_saved` on the source and, for a clone, `campaign.setup.copied_from` on the new campaign (what was left unticked is counted there, not in the file).

**The file** is `data.json` of the same schema version (21) with `"setup_only": true`, `"setup": {"copied_from": name}` and `campaign.setup_settings` (the settings a template copies: reminder offsets, scheduling default, quorum, retention overrides and so on; every export carries this block, but a setup file leaves out the `is_one_shot`, `join_requires_approval` and `media_add_mode` beside it), so any 4.6 server's ordinary import reads it. It is built from an allowlist: the settings, the game system, the calendar's definition (no dates), the wiki's templates and reputation levels, the chosen pages (and the maps, without the trail or any reveal) and, if asked, the lines and veils. Inside a copied page GM-only text stays GM-only, the page starts at its current text with no history, links to pages that weren't copied are plain words, learned-in/appearances/timeline session links and footnotes citing a session or thread are dropped (a timeline event keeps its in-world date), a quest is `rumored` with no progress, and a character page carries no sheet.

**A one-shot** (`POST /api/campaigns` with `one_shot: true`, or the object form) has one pencilled-in session named from the campaign, one reminder a day before (`[1440]`), the nudge off (`rsvp_nudge_minutes: null`) and no series. Once its session is `completed` and the campaign isn't archived, `GET /api/me/attention` carries one item of kind `archive_one_shot` for its GMs (`href: /campaigns/{id}/settings/archive`); `POST /api/campaigns/{id}/archive-suggestion/dismiss` (`204`, GM only, idempotent) ends it for good, and archiving ends it too.

#### A wiki page in the trash travels, into the trash (schema 16, #1009)

A GM who moves a wiki page to the trash has 30 days (the instance's `trash_retention_days`) to restore it. Moving the campaign doesn't end that: the page is in the archive, and an import puts it **straight into the new campaign's trash**, for the GMs only until one restores it, with the days it had left.

**In the archive** a trashed page is in `data.json` and in nothing a person reads. It has no `wiki/*.md` file and is in no count; its picture is under `media/bin/lore/`. In `data.json` it is under `wiki_bin`, never under `lore_entries`:

```json
"wiki_bin": {
  "audience": {"kind": "gm"},
  "pages": [
    {
      "key": "12",
      "deleted_at": "2026-09-30T10:00:00+00:00",
      "deleted_by_member_key": "0",
      "entry_type": "document",
      "title": "…"
    }
  ]
}
```

Each page has every field a page in `lore_entries` has, plus `deleted_at` (when it went in the trash) and `deleted_by_member_key` (who put it there, or `null`). Its `key` is in the same space as the live pages' keys, so the rest of the file names it as it would a live page. A pending or rejected suggestion isn't a page and doesn't travel, in the trash or out of it.

**What hangs off a trashed page travels as it stands in the old campaign**, where trashing a page changes that one row and nothing else:

| Travels, naming the page by its key | Where |
|---|---|
| its text, blocks and all; its summary, audience, facts, timeline rows, stat block (`stats`), aliases, owners, session appearances and picture; its quest details (`quest`) and its sheet (`sheet`), since schema 17 | the page's own object in `wiki_bin.pages` |
| a relationship either end of which it is | `lore_relationships` |
| a name a GM pointed at it | `wiki.name_targets` |
| a fact's or a timeline row's related page, on a page that is live | that page's `related_entry_key` |
| a member's and a character's page | `character_lore_entry_key`, `characters[].lore_entry_key` |
| a thread about it, and an answer made canon in it | `about.lore_key`, `canon_lore_key` |
| a wiki card, a pin and a prep item of it; a plan NPC's page | `shelf.cards`, `shelf.pins`, `prep.items`, `plan.npcs[].lore_key` |
| a reveal of it, and a reveal of its card | `shelf.reveals` |

What a wiki page has that no page's export carries stays behind, for a trashed page as for a live one: its history, drafts and suggestions, attached files, map pins, the wiki's feed, and each person's own notes; and of its sheet, the sheet's own history and a character still being started (below).

**On import** every page in `wiki_bin.pages` is written with `deleted_at` already set, in the same INSERT as the row. It is never live and then in the trash, and the import is one transaction, so a failed import leaves no row at all, and no file: what it had written to the private store is removed with it (#991 part 2; before that a page's picture stayed there, with no row behind it). Then:

- **It keeps its time.** `deleted_at` is the file's, so the trash counts down from where it was. A time in the future, one that can't be read, or none at all, becomes the moment of the import: being listed in `wiki_bin` is what puts a page in the trash, and a file can't buy one longer in the trash than the trash gives. `deleted_by_member_key` is read by nobody: members come in as placeholders, so who in the trash it is `null`.
- **A page already past the trash's days when it arrives gets seven days from the import (#1055, D270).** One whose time is already up (`deleted_at` plus the instance's trash days is no later than the moment of the import) isn't destroyed by the import and isn't left to the next daily purge either: it is in the trash with a `purge_at` seven days away, and a GM can restore it until then. It is stored as `deleted_at` = the import's moment + 7 days - the trash's days (never later than the import, since the trash's days are never under 7), so the trash's list and `purge_trashed_lore_entries` both count `deleted_at` plus the trash's days and agree on the date; the list's `deleted_at` for such a page is therefore earlier than the day the page was really in the trash in either campaign. A page with any time left, even one day, keeps its own `deleted_at` and its own `purge_at`. Exporting an imported campaign writes the stored time as it stands, so an extended page imported again at once has about seven days left and isn't extended a second time, and no stored time is ever in the future.
- **Everything else is as it is beside a trashed page in the old campaign.** A link to its name finds no page; its own links are recorded for when it comes back. A relationship to it, a fact that points at it, a thread about it and an answer made canon in it are kept and read as they do there: a player is shown no relationship, a fact whose page they can't open, a thread about nothing. Its card and prep item read from their snapshot. A reveal of it opens nothing until the page is restored and isn't in a player's handouts list; but **what was shown at the table stays shown** until a GM takes it back (D265). That is a card shown from it, and also the page's own reveal when it has a session on it (a handout shown with a session, a stat block shown during play): `GET /api/sessions/{session_id}/revealed` lists it for the people it was shown to while the page is in the trash, in the old campaign and in the new one, by the title it was shown with (the table's name for it, never an unidentified item's true one).
- **Restore** is the ordinary `POST /api/campaigns/{campaign_id}/lore/{entry_id}/restore`, and brings back what it would have in the old campaign.
- A file from before schema 16 has no `wiki_bin`; a `wiki_bin` in a file that says it is older isn't read.

#### A page's quest details and its sheet (schema 17, #991)

Before schema 17 a quest came back as a plain page (no status, giver, reward or objectives, and so not in the quest log), and a character or a stat block as the block its page printed, with no sheet behind it. Both now travel **on the page's own object**, in `lore_entries` or, for a page in the trash, in `wiki_bin.pages`. So each goes where its page goes (into the trash with a trashed page, where no player reads it), and a page has one of each and never two.

```json
{
  "key": "4", "entry_type": "quest", "title": "…",
  "quest": {
    "status": "active", "main": true,
    "giver_lore_key": "9", "giver_note": "…", "reward": "…",
    "started_session_key": "2", "ended_session_key": null, "arc_key": "0",
    "posted_by": {"member_key": "3", "name": "Priya"},
    "objectives": [
      {"text": "…", "note": null, "done_session_key": "2",
       "audience": {"kind": "table", "member_keys": [], "characters": []}}
    ]
  },
  "sheet": null
}
```

```json
"sheet": {
  "definition": {"system": "pf2e", "system_name": "…", "entity_kind": "character",
                 "version": 1, "key": "pf2e-character", "name": "…",
                 "source": "builtin", "digest": "…"},
  "data": {}, "entries": [], "resources": {}, "overrides": {},
  "field_visibility": {"ancestry": {"kind": "mine", "member_keys": ["3"]}},
  "locked_paths": ["level"],
  "rolls_log": [{"id": "…", "generator": "hp", "results": [], "by": {"member_key": "3", "name": "Priya"}}],
  "source_ref": {},
  "version": 12, "resources_rev": 40,
  "created_at": "…", "updated_at": "…",
  "history": {"versions_left_behind": 9}
}
```

`quest` and `sheet` are `null` on a page that has none. Beside them, at the top of the file: `sheet_definitions`, one `{system, system_name, entity_kind, version, key, name, source, digest, licence, document}` for each definition a sheet in the file was made under (`document` is `null` for a built-in one, and the whole definition for a pack's or a generated one); and on `campaign`, `game_system_key` (the registry system it is linked to, or `null`) and `advancement` (`xp` or `milestone`).

**A quest.** Its giver, sessions and arc are named by the file's keys; a key that names nothing comes back as no link. A giver in the trash is kept: the quest reads as having no giver while that page is in the trash, and has it again when a GM restores the page. Whoever may read the page reads the quest's facts, in the old campaign and the new. **An objective keeps its own audience only if it was the table's or the main party's**; a hidden one comes back hidden, and one for named people or for one person comes back as `gm` (D263). `posted_by` (who started the rumor the quest was made from) is in the file and isn't imported: members arrive as placeholders with no account.

**A sheet.**

- **What travels**: the sheet as it stands (`data`, `entries`, `overrides`, the audiences and the locks), the hot half (`resources`: hit points, conditions, slots), the kept rolls (`rolls_log`), and where it came from (`source_ref`: an old stat block's envelope, what creation and each level-up chose, and the page a creature was made from, by its key). `created_at` travels because a character's XP is the ledger's awards since the sheet was made, and for the same reason an import of a schema 17 file keeps each XP award's `created_at` (never later than now).
- **Whose it is.** A character's sheet is its player's through the character's page, which a member's placeholder already carries (`characters[].lore_entry_key`): when the GM gives the placeholder to an account, that person owns the sheet again. Whoever added a row, made a roll or levelled the character is a member key in the file and nobody in the new campaign; `created_by` and `updated_by` are the importer.
- **Audiences are never widened.** A field's audience is `{kind, member_keys?, characters?}`. `table` and `party` (the main party) come back as they were, so what "Show the table" showed stays shown. `mine`, `chosen` and a party other than the main one come back as `gm` (D263). A narrowed audience is written as `gm`, never dropped: dropping it would hand the field back to its default, which for a character is the party's. The page's printed block (`stats`) carries each line's audience the same way and is narrowed the same way, in a file of any schema version; it is then written again from the sheet.
- **A sheet's version history doesn't travel.** The sheet arrives with one version, "Imported with the campaign" (kind `import`), and "Restore" has nothing older to offer. No history in a campaign's export travels (not a page's, a summary's or a note's); `history.versions_left_behind` says how many versions stayed on the old server.
- **A character still being started doesn't travel** (`status: creating`): it is its player's unfinished work and is tied to their account. Its player starts it again in the new campaign.
- **Rows from content** keep their `ref` and `snapshot`, and since schema 20 name their record instead of holding its id: see "A sheet's rows and their content packs", below. A row whose record this server doesn't have reads from its snapshot and its name, marked as removed, as it does when a pack is taken away.
- **The definition is matched, never substituted.** A built-in definition is found by system, kind, version and key. Any other is found by system, kind, version and **digest**: only the same document (a generated one is made first if this server has that system's schema). **The import installs no definition**: only an administrator's content pack may bring one to a server. A sheet whose definition isn't found is left out; its page arrives with the block it printed, as it did before schema 17, and the import's response names it:

```json
{"id": "…", "name": "…", "unlinked_member_count": 3,
 "sheets_left_out": [{"page": "The harbour pilot", "rules": "Saltmaw creature, version 2"}]}
```

  Loading those rules on this server and importing the file again brings the sheet. `sheets_left_out` is `[]` when every sheet came in.
- The new campaign is linked to the system `game_system_key` names when this server has it and it is active, and levels the way `advancement` says.

**Parties, and whose an XP award is.** A sheet's XP is its own awards plus its party's: an award to the party the character is in now, an award to no party for a character who has never been in one, and none of a party's for a character who has left. So a schema 17 file carries what that is worked out from, and an import no longer makes every award the one party's (which lit "Level n is waiting" on every sheet):

```json
"parties": [
  {"key": "0", "name": "The party", "is_main": true, "lore_key": null, "home_lore_key": null,
   "members": [
     {"character": {"member_key": "3", "name": "Ossian Vale", "lore_key": "7"}, "lore_key": null,
      "role": "member", "joined_session_key": null, "joined_at": "…", "joined_reason": "joined",
      "left_session_key": null, "left_at": null, "left_reason": null, "place_lore_key": null, "note": null}
   ]}
],
"xp_awards": [
  {"amount": 500, "scope": "party", "party_key": "1", "character": null, "created_at": "…"},
  {"amount": 80, "scope": "member", "party_key": null,
   "character": {"member_key": "3", "name": "Ossian Vale", "lore_key": "7"}, "created_at": "…"}
]
```

- **Every party comes back**, the main one as the new campaign's main party and each other by name, with every span of every member. An import makes no characters (members arrive as placeholders), so a character's spans are written against **the character's page**, which is what a sheet's total looks at. When the GM gives a placeholder to an account the character is made and those spans become the character's, *before* it is made active: it is in the party it was in, and a character who had left or retired isn't put back in the main party. A member with no page, or a second current span for one page, is left out.
- **An award to a party is that party's**, by `party_key` (`null`: no party's, as it was). One whose `party_key` names no party in the file is nobody's (`member` scope, nobody named), never the main party's.
- **An award to one character stays one character's** (`member` scope). Until the character's placeholder is claimed it names nobody and counts toward no sheet; on the claim it is the character's again, if the character's page has a sheet (the sheet keeps the list until then). An award to a character with no page, or to somebody not in the file, stays in the ledger as a `member` award to nobody.
- Being in a party as a page gives nobody anything to read. A page, post or field whose audience was a party other than the main one still comes back as `gm`.
- A file from before schema 17 has no `parties`, and its awards all come back as the party's, as they did.

**A part that isn't what it should be refuses the import** with the ordinary `422` `{"detail": "…"}` naming the page: a page's `stats` whose lines aren't lines or whose values aren't a map (in a file of any schema version: it is stored as it arrives, and used to come in and then fail whenever the page was opened); `parties` that isn't a list of named parties; a `quest` or `sheet` that isn't an object, a status no quest has, rows that aren't objects, two rows of a sheet with one `id`, text PostgreSQL can't hold (a NUL, half a surrogate pair), a number JSON can't (`NaN`, `Infinity`), or nesting deeper than 64. Each sheet that comes in is also read once, as a GM's page reads it, before the import answers; one that can't be read refuses the import. A file from before schema 17 has neither key, and a `quest` or `sheet` in a file that says it is older isn't read.

#### Files and the map (schema 18, #991 part 2)

Before schema 18 an export carried a page's picture and no other file. A handout came back without its PDF, and no part of the map traveled at all.

**A page's attachments** are on the page's own object, in upload order:

```json
"attachments": [
  {"kind": "pdf", "bytes": 482113, "pages": 3, "created_at": "…", "asset_path": "media/files/12_0.pdf"}
]
```

So they go where the page goes: a page in the trash is in `wiki_bin.pages` and nowhere else, and its files are under `media/bin/files/`. On import each file is read within the upload's cap (`MEDIA_MAX_UPLOAD_BYTES`) and put through the check its upload went through (type by content; an image re-encoded clean; a PDF's pages counted), which stores it under a new random name in the new campaign's **private** store. `kind`, `bytes` and `pages` in the file aren't trusted: the stored row says what the check found. `asset_path` is only the name of an entry to look up in the archive. It is never used as a path: where a file lands is built from ids the importing server has just made. **Who may read a file is its page's to say**, as it is for an upload: the page's audience, or a live showing of it. Both come back narrowed (a page for named people is the GMs'), so a file is never open to anyone its page isn't.

**The map** is one section, `atlas`, with five lists. Rows name each other by keys the export gives them; no id of the old server is in it.

| List | Each row |
|------|----------|
| `atlases` | `{key, name, audience: {kind}, root_map_key, created_at}` |
| `maps` | `{key, atlas_key, name, scale_label, audience: {kind}, parent_marker_key, created_at, image_asset_path}`. `image_asset_path` is the map's original image in the archive (`media/maps/<key>.<ext>`), or `null` for a map with none |
| `markers` | `{key, map_key, x, y, kind, label, line, lore_key, org_lore_key, child_map_key, audience: {kind}, revealed_at, created_at}`: the page it is about, its organization's page and the map it zooms into, by their keys |
| `links` | `{from_marker_key, to_marker_key, note, audience: {kind}}`: a travel link, which may join markers on two maps |
| `trail` | `{party_key, session_key, marker_key, map_key, x, y, days_on_road, created_at}`: each party's stops, oldest first |

What an import does with it:

- **Audiences narrow, and never widen.** `table` and `party` are kept. Everything else (`mine`, `chosen`, a kind this server doesn't know, and a row with no `audience` at all: the export always writes one) comes back as `gm`, for an atlas, a map, a marker and a link alike. A party other than the main one is already written as `gm` by the export.
- **A marker that comes back as the GMs' isn't revealed.** `revealed_at` means "widened from GM-only, and can be narrowed back"; a marker narrowed to `gm` has it dropped, whatever the file says. One the table or the party kept keeps it (never later than now), so its Undo still works.
- **References are remapped or dropped.** A marker's page, organization and child map, a map's parent marker, an atlas's first map, a stop's session and marker are looked up among the rows this import made; a key that finds nothing leaves the reference empty. A row that can't exist without what it names is left out: a map with no atlas, a marker with no map, a link missing an end, a stop with no party or no place. No reference is ever left pointing at a row of another campaign.
- **Tiles are cut again.** A map's picture is copied in, in pieces, and checked by the worker once the import has committed (it has the memory to decode a map; the backend doesn't: `docs/OPERATIONS.md`). Until then the map has no image and `tiles_status` is `cutting`, as it is after an upload. The worker puts the file through the upload's own check, makes it the map's image, and cuts its tiles. If the check fails there, the import has already answered: the map has no picture, `tiles_status` is `failed`, and `tiles_failure_reason` says why in words. A picture the map was given by an upload in the meantime is kept, and the import's is dropped. A map whose check was never queued or was lost (the server stopped between the import's commit and the hand-off) is failed the same way by the hourly sweep, once it has waited 8 hours.
- **A part that isn't what it should be refuses the import**, with the ordinary `422` naming it: `atlas` that isn't an object, a list in it that isn't a list of objects, a name that isn't text or is longer than the map's own forms allow (200 characters for a name, a scale or a marker's label, 2,000 for a marker's line, 500 for a link's note), a marker of no known kind, a position that isn't a finite number, days on the road that isn't a whole number of zero or more.
- **In a file that says it is older than 18**, `atlas` and every page's `attachments` aren't read, and no file of theirs is unpacked.

**A file with no room is left out, and listed.** Five things can leave a file out:

| `reason` | When | Where it is said |
|----------|------|------------------|
| `export` | The archive, with the file, would be larger than the exporting server's import limit. Files are asked in turn (pictures, then attachments, then maps), so a large file with no room doesn't keep out a smaller one after it. In `data.json` the file's object keeps its place with its path `null` and `"left_out": true` (`"image_left_out": true` for a page's or a map's picture) | The archive's `README.md`, under `## Files left out`, each with its page or its map and its size (a page in the trash isn't named); and `files_left_out` when the archive is imported |
| `limit` | The archive is within the importing server's limit as a file, but with this file the import would unpack to more than it. The file isn't read, so what is left of the limit stays for the files after it | `files_left_out` |
| `pixels` | A picture has more pixels than this server checks, counted over all its frames and read from its header, never by decoding it (memory to decode a picture goes by its pixels, not its file size). The bounds are the ones an upload has ("Picture uploads: what is taken", above; #1074). For a map's picture, which the worker checks: more than an 8K map export (8192×6144, about 50 million), or more than one frame. For a page's picture or an image attachment, which the backend checks: more than 4080×3072 (about 12.5 million), in a file of any schema version. A WebP counts four times and a CMYK JPEG twice, and an animated GIF has the rule it has on upload. **A JPEG over the bound that an upload would make smaller isn't left out** (#1096): it is restored made smaller, exactly as an upload of it is stored, and isn't listed. Only a JPEG past the ceiling of its kind is left out for its pixels | `files_left_out` |
| `too_large` | The file is larger than the server takes for one file of its kind (`MEDIA_MAX_UPLOAD_BYTES` for a page's picture or an attachment, `MAP_MAX_UPLOAD_BYTES` for a map's picture). A stored file can be over the cap its own upload passed, because what is stored is the upload re-encoded; and two servers' caps can differ. The export leaves such a file out by its own server's caps (`"left_out_reason": "too_large"`, or `"image_left_out_reason"`), and the import by the importing server's. Only for a size the entry declares honestly: one that holds more than it says is refused | The README, in a paragraph of its own; `files_left_out` |
| `count` | The file holds more than an import brings: a picture for at most **200 maps**, and at most **5,000 attachments**. The maps and pages past that still come, without those files | `files_left_out` |

```json
"files_left_out": [
  {"kind": "map", "name": "The Amber Coast", "reason": "limit", "size_bytes": 64312887},
  {"kind": "attachment", "name": "The harbourmaster's letter", "reason": "export", "size_bytes": 7340032}
]
```

`name` is the page's title or the map's name. `size_bytes` is `null` where the file doesn't say (a picture the export left out). The page or the map itself always comes; only the file doesn't. Raising the limit (Admin → Import a campaign) and exporting or importing again brings it.

**Left out is only for a file that is honestly too big.** An entry that is larger than it says, damaged, encrypted, compressed in a way an export never uses, named as more than one file, or not a file of an allowed type refuses the whole import, as before.

**A refused or failed import leaves no file behind.** Files are written as the import reads them, under the new campaign's id. If the import doesn't commit, for any reason and at any point (a refusal on the last map as much as on the first page, an error, the client going away), everything stored under that id is removed. Before this a page's picture written by a failed import stayed in the private store, with no row to serve it by.

#### Rules and their content packs (schema 19, #1070)

Four of a campaign's rows point at a record of a content pack: a shelf card, a pin and a prep item of kind `rule`, and a wiki page made from a record with "Make it ours" (the page's "Based on …"). Each keeps its own copy of what it shows (a card's `snapshot`, a page's text), so it reads without the record. The link is what opens the record again, and what tells a pin that a shelf already has its rule. Before schema 19 no link traveled and every rule came back standing alone.

A content pack is loaded per server by an administrator, so a record's id means nothing anywhere else. The file names the record the way a person would:

```json
"rule_ref": {
  "pack": {"key": "amberwake-bestiary", "scope": "instance", "system_key": "dnd5e",
           "version": "1.2", "sha256": "9f2c…"},
  "kind": "creature",
  "slug": "tide-drowner"
}
```

| Part | Says | Length |
|------|------|--------|
| `pack.key` | The pack's key: one per server for an instance pack, and the same whenever the same source is loaded | 200 |
| `pack.scope` | `instance` (an administrator's pack, which every campaign may search) or `campaign` (the campaign's own) | |
| `pack.system_key` | The game system the pack is loaded for | 100 |
| `pack.version` | What the pack calls its version; `null` when its format doesn't say | 100 |
| `pack.sha256` | The hash of the file the pack was loaded from; `null` when it wasn't recorded | 64 |
| `kind`, `slug` | The record in the pack: a kind (`creature`, `spell`, …) and a slug, unique together in a pack and unchanged when the pack is loaded again | slug 200 |

A shelf card, a pin and a prep item carry it as `rule_ref`, and a page as `based_on_rule`; each is `null` on a row that isn't a rule's. **No id is written, and none is read**: `entry_id`, `pack_id` or any other key beside these is ignored. (A rule card's `snapshot` still holds the old server's `pack_id`, as it did; nothing reads it, and an import that makes the link writes this server's over it.)

What an import does with one, looking only among this server's instance packs that are in use:

| This server has | The row |
|-----------------|---------|
| The pack, with a record of that kind and slug, and the same `sha256` (or, where either side has no hash, the same stated `version`) | Linked to that record. Counted in `relinked` |
| The pack at another version, or one that doesn't say, with a record of that kind and slug | Linked to that record, which may read differently. Counted in `relinked` and in `other_version` |
| The pack, without a record of that kind and slug | Stands alone. Counted in `left_alone` and `no_entry` |
| No such pack | Stands alone. Counted in `left_alone` and `no_pack` |

"No such pack" is also: a pack that is **disabled**, still loading or failed; a pack of that key loaded for another game system than the file names; a pack named by a rightsholder's notice that is **received or being reviewed** (one nobody has decided; a notice that was turned down, or one that has been acted on, leaves the pack's own status to say); and a **campaign's own pack** (`"scope": "campaign"`), which stays behind with the old campaign and is never matched to an instance pack of the same key. The answer doesn't say which of these it was, so it never says that a pack an administrator took down exists.

- **A row that stands alone is whole.** It is what every imported rule was before schema 19: the card shows what it kept, and its hit points and conditions are its own.
- **A reference that isn't one is ignored**, and the row stands alone without being counted: a part missing, text where an object belongs, a name longer than the lengths above, a kind that isn't a record's, text with a NUL or half a surrogate pair. It is never a reason to refuse the import. A reference on a card, a pin or an item that isn't a `rule` isn't read.
- **Nothing of a reference is stored.** It is compared with what this server holds, and that is all.
- **A shelf holds one card of a record.** If the file has two cards of one record on one session, the second comes in as a card of its own, standing alone (counted in `left_alone` with neither reason).
- **An import looks for at most 5,000 different records.** Rules past that stand alone.
- **A file older than schema 19 is read as it always was**: a `rule_ref` or `based_on_rule` in one isn't read, and every rule stands alone.

```json
"rule_links": {"relinked": 6, "other_version": 2, "left_alone": 3, "no_pack": 2, "no_entry": 1}
```

`relinked` and `left_alone` count rows (a card, a pin, an item, a page and, since schema 20, a row of a sheet that came from a pack), not records: one rule pinned across four sessions is five rows. Loading the pack on this server and importing the file again links what `no_pack` left alone.

#### A sheet's rows and their content packs (schema 20, #1095)

A character sheet or a stat block keeps the id of a content pack and of a record in it in four places, all of them JSON:

| Where | What it is |
|-------|------------|
| `sheet.entries[].ref` | A row that came from a pack (a feat, a dagger). The one a sheet is worked out from: a row reads its live record by this id, and its `snapshot` when there is none |
| `sheet.resources.conditions.<slug>.ref` | A condition picked from a pack |
| `sheet.data` | A choice made from content among the values: `{"name", "entry_id", "pack_id", "slug"}` |
| `sheet.source_ref.creation.picked`, `sheet.source_ref.levels.<n>.choices` | What creation and each level-up kept |

Until schema 20 the export wrote those ids and the import stored them as the file gave them. On another server they named nothing, so every row read as removed; and on any server they were ids a file had chosen. (A reader only ever followed one to a pack in use that is the instance's or the campaign's own, so no other campaign's content could be reached that way.)

**Since schema 20 there is no `entry_id` and no `pack_id` in a sheet.** In each of the four places the file has `rule_ref` where they were, in the words of "Rules and their content packs", above:

```json
{"id": "…", "field": "inventory", "kind": "item", "name": "Dagger",
 "ref": {"slug": "dagger", "name": "Dagger", "kind": "item",
         "pack_name": "Pathfinder 2e character essentials", "licence_id": "orc",
         "rule_ref": {"pack": {"key": "qb-pf2e-characters", "scope": "instance",
                               "system_key": "pf2e", "version": "1", "sha256": "9f2c…"},
                      "kind": "item", "slug": "dagger"}},
 "snapshot": {"fields": {"…": "…"}, "level": 0, "traits": [], "summary": "…", "at": "…"}}
```

A place has no `rule_ref` when the exporting server no longer has the record, or when the pack is another campaign's (an id an older import stored: the export says nothing of it).

**What an import does**, by the same look as the shelf's rules, in the same pass and under the same bound of 5,000 different records for the whole file (the shelf's and the pages' are looked for first):

- **The record is here** (an instance pack in use, of that key and game system, with a record of that kind and slug): the place gets **this server's** `entry_id` and `pack_id`. A row then reads its live record, and with the same pack every number the sheet works out is the one it was.
- **It isn't** (no such pack; a pack that is disabled, of another game system, under a notice that is received or being reviewed, or a campaign's own; a pack without that record; a `rule_ref` that isn't one): the place gets no id. A row keeps the rest of its `ref` and its `snapshot`, and reads from them, marked as removed. The sheet still works out, from the row's own copy.
- **`rule_ref` is never stored**, and **no id a file gives is ever stored**: an `entry_id` or `pack_id` that is an id, anywhere in a sheet's `data`, `entries`, `resources` or `source_ref`, is dropped, in a file of any version.
- **Only rows are counted** in `rule_links`. A condition and a kept choice name a record a row usually does too, and are linked without being counted.
- **The sheet's one version** (kind `import`) is written from the sheet as stored, so it holds this server's ids or none.
- Text the database can't hold (a NUL, half a surrogate pair) anywhere in a sheet still refuses the import, as it always has, a `rule_ref` included.

**A file older than schema 20** carries the old server's ids. They are dropped, a `rule_ref` in one isn't read, and every row comes in standing alone, with its name, kind, slug and snapshot. That is how such a row has always read on another server. **On the server the file came from it used to find its record again by the id, and no longer does**: export the campaign again from a Wayside Table with schema 20 to keep the links.

#### What is in the trash, other than a wiki page, does not travel (#990)

A soft-deleted row other than a wiki page is left out of the archive, `data.json` and the Markdown files alike, and so is everything in the file that hangs off it. An import can't put those rows in the trash, so one in a file could only come back live.

| Left out | And with it |
|----------|-------------|
| A deleted thread | its posts |
| A deleted story arc, a deleted scene | (a card filed in the scene goes unfiled) |
| A removed prep item, a removed line or veil | |
| A deleted loot, XP or gold entry | |
| A suggestion in the wiki's trash | every wiki card, pin and prep item of it, because their `snapshot` is a copy of its title, text and stat block |
| A transcript in the trash (#680) | (its session travels, with `transcript: null`) |

No key in the file names a row the file doesn't hold.

What is **ended but not in the trash** travels as what it is, and an import keeps it ended: a canceled session, a hidden post (as hidden), a reveal taken back (as taken back), a card taken off a shelf (with `removed_at`), a relationship or alias whose span has closed.

**On import**, a row that says it was deleted is skipped rather than imported live: any object carrying a truthy `deleted_at` or `deleted` (and `removed_at` on a prep item or a table rule; on a shelf card `removed_at` still means "off this shelf"). That includes a wiki page under `lore_entries`: `wiki_bin` is the only way into the trash. Whatever names the skipped row by key finds nothing, as a missing key always has. A thread whose opening post is marked deleted is skipped whole; `answer_post` counts posts as the file lists them, so skipping one doesn't move the answer. A post with a `hidden_at` comes in hidden whether or not `hidden` is set. The export never writes such a row: this is for a file made by hand.

> **Archives made before #990 (schema 15 and earlier, from a Wayside Table older than that fix) may contain wiki pages that are in the trash**, with nothing to mark them: such a page can't be told from a live one and **imports live**, with the audience it had when it was in the trash. Export the campaign again rather than importing an older archive; if the old archive is all there is, review the imported wiki and delete those pages before anyone joins.

#### Prep, story arcs and the shelf in `data.json` (schema 15, #830)

Three sections, each an object carrying `"audience": {"kind": "gm"}`. They are the GMs' in every Wayside Table, and the mark says so to whoever opens the file; an import can only write them where a GM reads them. They are in `data.json` only, not in the Markdown files.

| Section | Holds |
|---------|-------|
| `story_arcs.arcs` | `{key, title, status, sort_order, notes, created_at}` for each arc that isn't deleted. `key` (schema 17) is what a quest names its arc by |
| `prep.sheets` | one per session with a sheet or beats: `{session_key, want, beat_notes, plan, plan_drafted_at, inputs_changed_at, version, updated_at}`. `plan` is `{strong_start, scenes[], secrets[], npcs[], loose_ends[]}`; a part names its card as `shelf_card_key` and an NPC its page as `lore_key`. `version` is `null` for a session that has beats and no sheet yet |
| `prep.items` | every live item: `{session_key, section, kind, lore_key, snapshot, pin_key, sort, created_at}`. `session_key: null` is For later. An item of a wiki page in the trash travels with its page (#1009); one of a trashed suggestion doesn't (#990) |
| `shelf.scenes` | live scenes: `{key, name, sort, made_for_session_key, created_at}` |
| `shelf.pins` | `{key, card_kind, lore_key, snapshot, scene_key, start_session_key, shelf_start_session_key, end_session_key, created_at}`. A pin of a wiki page in the trash travels with its page (#1009); one of a trashed suggestion doesn't (#990) |
| `shelf.cards` | every card, on its session: `{key, session_key, card_kind, lore_key, snapshot, resources, position, tonight_notes, scene_key, player_text, pin_key, notes_harvested_at, removed_at, created_at}`. A card of a wiki page in the trash travels with its page (#1009); one of a trashed suggestion doesn't (#990) |
| `shelf.reveals` | `{session_key, card_key, lore_key, piece_label, kind, audience, title, player_text, targets, revealed_at, taken_back, taken_back_at}` |

Sessions, pages, scenes, pins and cards are named by the file's own keys, and an import gives each a new id. A key that names nothing comes back as no link.

What an import does with them:

- **A reveal is never wider than it was shown.** `audience` is `{kind, member_keys, characters}`. `table` and `party` (the main party) come back as they were; `chosen`, `mine`, and a party other than the main one come back as `gm`, because nobody they name has an account in the new campaign. `taken_back: true` comes back taken back. A page's reveal is dropped when its page isn't in the file (a reveal of a page in the trash comes back, beside its page in the trash: #1009), and a card's reveal marked for anybody but the table is dropped: a card's reveal is always read by the whole table.
- **A card taken off a shelf travels, with `removed_at`.** It still stands for its pin on that session, so the pin doesn't put it back.
- **A pin's three session keys are its whole span**, so it rides the later sheets and shelves as it did. Where a pin would have taken up a hand-added card of the same source on the next read of a shelf, that card's `pin_key` already says so.
- **A Workbench run doesn't travel.** A `generation` card, pin or item comes back with no live link and reads from its `snapshot`, as it does when a run is swept. The plan keeps its text, not the run that drafted it.
- **A content pack's record doesn't travel either, but its name does (schema 19, #1070).** A `rule` card, pin or item carries `rule_ref`, and is linked to the record again where this server has the pack and the record: see "Rules and their content packs", above. Otherwise, and in every file older than 19, it comes back with no live link and reads from its `snapshot`, as it does when a pack is re-imported. A rules creature's hit points and conditions (`resources`) are kept either way.

What is left out: Discord message and channel ids (a reveal comes back shown in Wayside Table only, with `discord` dropped from `targets`), Workbench runs and History, removed prep items, deleted arcs and deleted scenes (a card filed in one comes back unfiled).

An archive from before schema 15 has none of these sections and imports as it always did. A section that is missing, empty or malformed is skipped, row by row.

### `GET /api/campaigns/{campaign_id}/files/{attachment_id}`

Serves a page's attachment. Access is decided on every request: the page's own audience, or any live reveal of it. A revoked reveal stops granting access on the next request.

**Auth:** `require_campaign_member`.

**Response `200`:** an empty body with an `X-Accel-Redirect` header, which makes nginx serve the file from its internal location. `Cache-Control` is `private, no-store` for a page narrower than the table, otherwise `private, max-age=3600`.

**Errors:**
- `404`: `"Wayside Table can't find that. Check the link and try again."` A file the caller isn't allowed to see gets the same answer, so its existence doesn't leak.

---

### `GET /api/campaigns/{campaign_id}/lore-trash`

Lists the pages in the trash, with when each is gone for good.

**Auth:** `require_gm`.

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "title": "string",
    "entry_type": "string",
    "deleted_at": "datetime | null",
    "purge_at": "datetime | null"
  }
]
```

`purge_at` is when the page stops being recoverable, from the instance's trash retention.

---

### `GET /api/campaigns/{campaign_id}/lore/by-name/{name}`

Says what a name means to the caller: one page to open, or several for the disambiguation page. Only pages the caller can see count.

**Auth:** `require_campaign_member`.

**Path:** `name` is the name to look up. It can contain slashes.

**Response `200`:**
```json
{
  "name": "string",
  "pages": [{ "id": "uuid", "title": "string", "entry_type": "string", "summary": "string | null" }]
}
```

**Errors:**
- `404`: `"No page has that name."` A name that only means pages the caller can't see gets the same answer.

---

### `GET /api/campaigns/{campaign_id}/lore/name-targets`

Lists the names a GM has pointed at one page.

**Auth:** `require_gm`.

**Response `200`:** a list, ordered by name.
```json
[{ "name": "string", "entry_id": "uuid" }]
```

---

### `PUT /api/campaigns/{campaign_id}/lore/name-targets`

Sets which page a shared name opens, or, with `entry_id` set to `null`, points it back at the disambiguation page. Links in the campaign's pages are rebuilt.

**Auth:** `require_gm`.

**Request body:**
```json
{ "name": "string", "entry_id": "uuid | null" }
```

`name` is 1 to 200 characters. The page must be one the name can mean: its title, another of its names, or its title without the "(kind)".

**Response `200`:**
```json
{ "name": "string", "entry_id": "uuid | null" }
```

**Errors:**
- `422`: `"That page isn't one of the pages called {name}."`

---

### `GET /api/campaigns/{campaign_id}/lore/quests`

Lists the campaign's quests, as pages of the quest kind. A reader sees the quests their audience covers. A GM sees every quest, GM-only ones included.

**Auth:** `require_campaign_member`.

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "title": "string",
    "status": "rumored | active | completed | failed | abandoned",
    "player_summary": "string | null",
    "audience_kind": "string",
    "introduced_session_id": "uuid | null",
    "resolved_session_id": "uuid | null",
    "created_at": "datetime",
    "updated_at": "datetime"
  }
]
```

---

### `POST /api/campaigns/{campaign_id}/lore/quests`

Adds a quest, as a page of the quest kind. It's the quick add in the Quests drawer.

**Auth:** `require_gm`.

**Request body:**
```json
{
  "title": "string",
  "notes": "string | null",
  "player_summary": "string | null",
  "status": "rumored | active | completed | failed | abandoned",
  "audience_kind": "table | gm"
}
```

`title` is 1 to 300 characters. `status` defaults to `active` and `audience_kind` to `gm`.

**Response `201`:** the quest, in the shape of the list above.

---

### `GET /api/campaigns/{campaign_id}/lore/relationships`

Lists the approved relationships between pages. A reader sees only relationships inside their own audience and between two pages they can see.

**Auth:** `require_campaign_member`.

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `entry_id` | uuid | No | Only relationships of this page. A page the caller can't see, or one that doesn't exist, gives an empty list |

**Response `200`:** a list of relationships.
```json
[
  {
    "id": "uuid",
    "campaign_id": "uuid",
    "from_entry_id": "uuid",
    "to_entry_id": "uuid",
    "relation_label": "string",
    "inverse_label": "string | null",
    "proposed_by_bot": false,
    "bot_proposed_at": "datetime | null",
    "created_by": "uuid | null",
    "created_at": "datetime",
    "audience": "object | null",
    "start_session_id": "uuid | null",
    "end_session_id": "uuid | null"
  }
]
```

---

### `POST /api/campaigns/{campaign_id}/lore/relationships`

Creates a directed relationship between two pages. Who can create one is set by the "from" page's edit rules. Where players make suggestions, a player's relationship waits in the GMs' queue.

**Auth:** `require_campaign_member`.

**Request body:**
```json
{
  "from_entry_id": "uuid",
  "to_entry_id": "uuid",
  "relation_label": "string",
  "inverse_label": "string | null",
  "audience": "AudienceIn | null",
  "start_session_id": "uuid | null",
  "end_session_id": "uuid | null"
}
```

`relation_label` is 1 to 200 characters once trimmed. `inverse_label` is at most 200. `audience` is `{ "kind": "table | party | mine | chosen | gm", "people": [{ "user_id": "uuid" } or { "character_id": "uuid" }], "by": "players | characters | null", "party_id": "uuid | null" }`. The sessions must belong to this campaign.

**Response `201`:** the relationship, in the shape above.

**Response `202`:** when the caller's right is to suggest. The relationship waits for a GM.
```json
{
  "detail": "Sent to the GMs as a suggestion. Nothing changes until one of them accepts it.",
  "suggested": true,
  "relationship_id": "uuid"
}
```

**Errors:**
- `404`: `"Wayside Table can't find one or both pages in this campaign."`
- `400`: `"A page can't have a relationship with itself."`
- `403`: `"You can't edit this page's relationships."`
- `422`: `"A relationship can start and end only in this campaign's sessions."`
- `422` or `403`: an audience the caller can't choose.

---

### `GET /api/campaigns/{campaign_id}/lore/relationships/proposals`

Lists the relationships waiting for a GM, whether the bot or a player suggested them.

**Auth:** `require_gm`.

**Response `200`:** a list of relationships, in the shape above.

---

### `PATCH /api/campaigns/{campaign_id}/lore/relationships/{relationship_id}`

Updates a relationship's target page, labels, audience or sessions. A player needs edit rights on the "from" page.

**Auth:** `require_campaign_member`.

**Request body:** any subset of the fields below.
```json
{
  "to_entry_id": "uuid",
  "relation_label": "string",
  "inverse_label": "string | null",
  "audience": "AudienceIn | null",
  "start_session_id": "uuid | null",
  "end_session_id": "uuid | null"
}
```

An `audience` of `null` sets it back to the table. Labels are at most 200 characters.

**Response `200`:** the relationship, in the shape above.

**Errors:**
- `404`: `"Wayside Table can't find that relationship. Check the link and try again."` A suggestion from the bot gives a player the same answer.
- `404`: `"Wayside Table can't find the other page in this campaign."`
- `403`: `"You can't edit this page's relationships."`
- `400`: `"A page can't have a relationship with itself."`
- `422`: `"Enter a label for the relationship."`
- `422`: `"A relationship can start and end only in this campaign's sessions."`

---

### `DELETE /api/campaigns/{campaign_id}/lore/relationships/{relationship_id}`

Deletes a relationship. A GM can also delete a suggested one, which discards it.

**Auth:** `require_campaign_member`. A player needs edit rights on the "from" page.

**Response `204`:** no body.

**Errors:**
- `404`: `"Wayside Table can't find that relationship. Check the link and try again."`
- `403`: `"You can't edit this page's relationships."`

---

### `GET /api/campaigns/{campaign_id}/lore/suggestions`

Lists the edits players have suggested to existing pages, oldest first. Each is a draft, handled through the page's `/drafts/{draft_id}` routes.

**Auth:** `require_gm`.

**Response `200`:** a list of draft objects (see [`POST /api/campaigns/{campaign_id}/lore/{entry_id}/drafts`](#post-apicampaignscampaign_idloreentry_iddrafts)), each with these extra fields:
```json
{
  "entry_title": "string",
  "entry_type": "string",
  "suggested_by": { "user_id": "uuid | null", "name": "string" }
}
```

`suggested_by.name` is `"Deleted user"` when the account is gone.

---

### `PATCH /api/campaigns/{campaign_id}/lore/{entry_id}/aliases/{alias_id}`

Changes who can read a former name, or turns an alias into a former name and back. An alias belongs to the page, so only a former name keeps an audience.

**Auth:** `require_gm`.

**Request body:**
```json
{
  "audience": "AudienceIn | null",
  "kind": "alias | former"
}
```

Leave `audience` out to keep it. A `null` audience makes a former name GM-only. Changing `kind` to `alias` clears the audience.

**Response `200`:**
```json
{
  "id": "uuid",
  "name": "string",
  "kind": "alias | former",
  "audience": "object | null",
  "start_session_id": "uuid | null",
  "end_session_id": "uuid | null"
}
```

**Errors:**
- `404`: `"Wayside Table can't find that name. Check the link and try again."`
- `422` or `403`: an audience the caller can't choose.

---

### `DELETE /api/campaigns/{campaign_id}/lore/{entry_id}/aliases/{alias_id}`

Drops one of a page's other names, an alias or a former name.

**Auth:** `require_gm`.

**Response `204`:** no body.

**Errors:**
- `404`: `"Wayside Table can't find that name. Check the link and try again."`

---

### `POST /api/campaigns/{campaign_id}/lore/{entry_id}/append-draft`

Adds text that's already written, such as a GM Workbench result, to a page as a review draft. The draft holds the page's current text plus the new text, starts in `ready`, and makes no model call. It's never written to the page until a GM approves it.

**Auth:** `require_gm`.

**Request body:**
```json
{ "text": "string" }
```

`text` is 1 to 100000 characters.

**Response `201`:** the draft, as above.

**Errors:**
- `404`: `"Wayside Table can't find that page. Check the link and try again."`
- `400`: `"This page is itself a waiting suggestion. Approve or discard it first."`
- `409`: `"Entry {id} already has a draft"`

---

### `POST /api/campaigns/{campaign_id}/lore/{entry_id}/attachments/from-url`

Brings a picture in from a web address. Wayside Table downloads it once and stores it as a picture attached to the page. The editor then writes the returned `url` into the text in place of the outside address.

**Auth:** `require_campaign_member`, and the right to edit the page directly. The campaign's "Who can add pictures and files" setting applies as for any upload. A suggestion fetches nothing.

The fetch accepts `https` addresses on public hosts only, checks every redirect, caps the size, accepts JPEG, PNG, WebP and GIF (never SVG or HTML), and re-encodes the picture with its metadata removed. Limited to 30 a person and 60 a campaign in 10 minutes.

**Request body:**
```json
{ "url": "string" }
```

`url` is 1 to 2000 characters.

**Response `201`:**
```json
{
  "id": "uuid",
  "lore_entry_id": "uuid",
  "kind": "string",
  "bytes": 0,
  "pages": "integer | null",
  "created_at": "datetime",
  "url": "/api/campaigns/{campaign_id}/files/{id}"
}
```

**Errors:**
- `404`: `"Wayside Table can't find that page. Check the link and try again."`
- `403`: `"This page isn't shared with you."`
- `403`: the campaign's edit refusal, for example `"In this campaign the GMs write the wiki."`, `"You can't edit this page."`, or `"In this campaign players suggest changes, and a GM decides."`
- `403`: `"Only the GMs of this campaign can add pictures and files."`
- `429`: `"Too many pictures have been brought in from other sites just now. Try again in a few minutes."` The response carries a `Retry-After` header.
- `503`: `"Wayside Table can't bring in pictures right now. Try again in a few minutes."`
- the fetcher's own status and reason when it can't bring the picture in, usually `422`.

---

### `POST /api/campaigns/{campaign_id}/lore/{entry_id}/bring-pictures-in`

Wiki health's "Bring it in": downloads the page's pictures that sit on other sites, stores them as the page's files, and rewrites the text to the stored addresses as the GM's own edit. At most 10 pictures a call. A picture that can't be fetched stays a link.

**Auth:** `require_gm`.

**Request body:**
```json
{ "url": "string | null" }
```

`url` is one picture's address, at most 2000 characters. Without it, every outside picture on the page is brought in.

**Response `200`:**
```json
{
  "page": { "id": "uuid", "title": "string" },
  "brought_in": [{ "from": "string", "to": "string", "attachment_id": "uuid" }],
  "failed": [{ "url": "string", "detail": "string" }],
  "remaining": 0,
  "version_id": "uuid",
  "undo_version_id": "uuid"
}
```

**Errors:**
- `404`: `"Wayside Table can't find that page."`
- `409`: `"That picture is gone; the page has changed."`
- `422`: the reason the first picture failed, when none could be brought in. Also `"The page is too long to bring these in."`
- `429`: over the fetch limit, 30 a person and 60 a campaign in 10 minutes.

---

### `GET /api/campaigns/{campaign_id}/lore/{entry_id}/custody`

Lists the custody records of an item page's loot lines: "Who has had it".

**Auth:** `require_campaign_member`, and the page must be shared with the caller.

**Response `200`:** a list of custody records, in the shape of [`GET .../loot/{loot_id}/custody`](#get-apicampaignscampaign_idlootloot_idcustody).

**Errors:**
- `404`: `"Wayside Table can't find that page. Check the link and try again."`
- `403`: `"This page isn't shared with you."`

---

### `POST /api/campaigns/{campaign_id}/lore/{entry_id}/drafts`

Starts a draft of a page, written by the campaign's language model. A page has at most one draft. The draft starts in `generating` and moves to `ready` or `failed`.

**Auth:** `require_gm`.

**Request body:**
```json
{
  "mode": "rephrase | merge | expand_backstory | generate_statblock | convert_stats",
  "directives": "string | null",
  "source_proposal_id": "uuid | null"
}
```

`mode` defaults to `rephrase`. `directives` is at most 2000 characters. `expand_backstory`, `generate_statblock` and `convert_stats` are for NPC and creature pages only. `source_proposal_id`, with a mode that isn't one of those three, starts a merge of the waiting bot suggestion into the page.

**Response `201`:**
```json
{
  "id": "uuid",
  "lore_entry_id": "uuid",
  "source_proposal_id": "uuid | null",
  "status": "generating | ready | failed",
  "mode": "string",
  "current_title": "string",
  "current_pronouns": "string | null",
  "current_body": "string",
  "current_linked_session_id": "uuid | null",
  "current_sidebar_fields": "array of objects | null",
  "current_stats": "object | null",
  "current_stats_notes": "array of objects | null",
  "iteration_count": 0,
  "last_directive": "string | null",
  "last_error": "string | null",
  "requested_by": "uuid | null",
  "requested_at": "datetime",
  "updated_at": "datetime",
  "page_changed_since": false
}
```

`page_changed_since` is `true` when the page has been edited since the draft was written from it.

**Errors:**
- `404`: `"Wayside Table can't find that page. Check the link and try again."`
- `400`: `"This page is itself a waiting suggestion. Approve or discard it first."`
- `400`: `"Only NPC and creature pages have a backstory, stat block and stat conversion."`
- `400`: `"Stat conversion needs this campaign to be linked to a game system with a stat block for “{type}” pages."`
- `404`: `"Wayside Table can't find that suggestion. Check the link and try again."`
- `400`: `"That suggestion isn't one of the model's that is waiting for a GM."`
- `400`: `"That suggestion isn't for this page."`
- `409`: `"Entry {id} already has a draft"`

---

### `PATCH /api/campaigns/{campaign_id}/lore/{entry_id}/drafts/{draft_id}`

Applies the GM's own edits to a draft. It makes no model call.

**Auth:** `require_gm`.

**Request body:** any subset of the fields below.
```json
{
  "current_title": "string",
  "current_pronouns": "string | null",
  "current_body": "string",
  "current_sidebar_fields": [{}],
  "current_timeline_events": [{}],
  "current_stats": {}
}
```

`current_title` is at most 200 characters and can't be empty. `current_pronouns` is at most 100, `current_body` at most 100000. `current_stats` counts only for stat block and stat conversion drafts, and is checked against the campaign's game system.

For a player's suggestion, `current_sidebar_fields` and `current_timeline_events` are each the whole list, and approving publishes them as they were sent here:
- A row is matched to the player's by `id`. One left out is removed. A fact with no `id` is the GM's own; a timeline event can't be added.
- `audience`, sent back as it was read, keeps who the player chose. Without it, `visibility` (`public`, `gm` or `player_private`) is who sees the row. After a change the player's choice is kept in the row's `suggested_audience`, and can be sent back as `audience`.
- A timeline row's own words can't be changed here.

`current_timeline_events` is ignored for any other draft.

**Response `200`:** the draft, as above.

**Errors:**
- `404`: `"Wayside Table can't find that page. Check the link and try again."`
- `404`: `"Wayside Table can't find that draft. Check the link and try again."`
- `409`: `"Wayside Table is still writing this draft. Wait for it to finish."`
- `400`: for a player's suggestion, a message saying what can't be kept: a row that isn't in the suggestion, a fact with no name or value, or stats.
- `400`: `"A page needs a title."`, or a message that the stat block no longer exists or the stats aren't valid.

---

### `DELETE /api/campaigns/{campaign_id}/lore/{entry_id}/drafts/{draft_id}`

Discards a draft without saving any change to the page.

**Auth:** `require_gm`.

**Response `204`:** no body.

**Errors:**
- `404`: `"Wayside Table can't find that page. Check the link and try again."`
- `404`: `"Wayside Table can't find that draft. Check the link and try again."`

---

### `POST /api/campaigns/{campaign_id}/lore/{entry_id}/drafts/{draft_id}/iterate`

Sends the draft back to the language model with the GM's comments. The draft returns in the `generating` state.

**Auth:** `require_gm`.

**Request body:**
```json
{ "comments": "string" }
```

`comments` is 1 to 2000 characters.

**Response `200`:** the draft, as above.

**Errors:**
- `404`: `"Wayside Table can't find that page. Check the link and try again."`
- `404`: `"Wayside Table can't find that draft. Check the link and try again."`
- `409`: `"Wayside Table is still writing this draft. Wait for it to finish."`
- `400`: `"A player's suggestion isn't sent to the LLM. Change it, accept it, or discard it."`
- `400`: `"Say what the model should change."`

---

### `POST /api/campaigns/{campaign_id}/lore/{entry_id}/drafts/{draft_id}/reset`

Releases a draft stuck in `generating`, keeping the GM's work. The draft moves to `failed`. It works only once the draft has been generating for 15 minutes.

**Auth:** `require_gm`.

**Response `200`:** the draft, as above.

**Errors:**
- `404`: `"Wayside Table can't find that page. Check the link and try again."`
- `404`: `"Wayside Table can't find that draft. Check the link and try again."`
- `409`: `"Only a draft stuck generating can be reset"`
- `409`: `"Wayside Table may still be writing this draft. Give it a few more minutes."`

---

### `POST /api/campaigns/{campaign_id}/lore/{entry_id}/drafts/{draft_id}/approve`

Puts the draft on the page as a new version, then deletes the draft. A name, pronouns or text the draft only copied from the page are left as they are now, so an edit made to them in the meantime is kept.

**Auth:** `require_gm`.

**Query parameters:**

| Parameter | Type | Description |
|---|---|---|
| `if_version_id` | uuid | The page's `version_id` as the GM reviewed it. If the page has changed since then, the answer is `409` and nothing changes. Without it, the answer is `409` when the draft would replace an edit made since the draft was written |

**Response `200`:** the page, in the shape of the other page routes, with `stats_left_out`: the names of the drafted stat block's values that no longer fit the page's sheet, so were not saved (usually `[]`).

**Errors:**
- `404`: `"Wayside Table can't find that page. Check the link and try again."`
- `404`: `"Wayside Table can't find that draft. Check the link and try again."`
- `422`: `"This stat block no longer fits the page's sheet: {names}. The draft is still here. Change or clear those values, then approve it again."` — the draft holds nothing but a stat block; nothing is written
- `409`: `"Draft is {status} — cannot approve until status is 'ready'"`
- `409`: `"Someone changed this page after the draft was written. Read the page as it is now, then accept the draft again."`
- `422`: the draft's text can't be kept as it's written, or it merges two pages that can't be merged as they are now

---

### `PUT /api/campaigns/{campaign_id}/lore/{entry_id}/identity`

Makes a page an unidentified item, identifies it, or takes that back. Until it's identified, a player reads `player_title` wherever the page's title would be, and can't find the page by its own names.

**Auth:** `require_gm`.

**Request body:**
```json
{ "player_title": "string | null", "identified": false }
```

`player_title` is at most 300 characters. A `null` or blank one makes the page an ordinary page. `identified: true` marks it identified, and `false` takes that back.

**Response `200`:** the page, in the shape of the other page routes.

**Errors:**
- `404`: `"Wayside Table can't find that page. Check the link and try again."`

---

### `POST /api/campaigns/{campaign_id}/lore/{entry_id}/link-mention`

Wiki health's "Link it": links the first bare mention of another page in this page's text, as the GM's own edit. The page's history records it, and nothing changes on an error.

**Auth:** `require_gm`.

**Request body:**
```json
{ "to": "uuid" }
```

**Response `200`:**
```json
{
  "from": { "id": "uuid", "title": "string" },
  "to": { "id": "uuid", "title": "string" },
  "written": "string",
  "version_id": "uuid",
  "undo_version_id": "uuid"
}
```

`written` is the link text that went into the page. `undo_version_id` is the version to restore with `.../versions/{id}/restore?if_version_id=...`.

**Errors:**
- `404`: `"Wayside Table can't find that page."`
- `409`: `"That mention is gone; the page has changed."`
- `422`: `"Not shared with everyone. Link it in the editor."`
- `422`: `"More than one page has that name. Link it in the editor."`
- `422`: `"The page is too long to add a link."`

---

### `POST /api/campaigns/{campaign_id}/lore/{entry_id}/merge`

Starts a review draft that folds another page's text into this one. Approving the draft also moves everything that points at the other page onto this one, and moves the other page to the trash:

- its other names, links, relationships, references, appearances, owners (including people who haven't joined yet), personal notes, discussions and files
- its sheet, map markers, places in parties, treasure and reputation records
- its quest details and objectives, waiting fact suggestions, and shelf and prep items

Where both pages have the same thing, the two are joined: one quest, one note per person, one card per shelf. The other page's history, infobox facts, timeline and picture stay with it.

If a merge is refused, nothing is changed. The conditions are checked when the draft is started and again when it is approved, so approving a merge draft (`POST /api/campaigns/{campaign_id}/lore/{entry_id}/drafts/{draft_id}/approve`) can also answer `422`.

**Auth:** `require_gm`.

**Request body:**
```json
{ "from_entry_id": "uuid" }
```

**Response `201`:** the draft (see [`POST /api/campaigns/{campaign_id}/lore/{entry_id}/drafts`](#post-apicampaignscampaign_idloreentry_iddrafts)).

**Errors:**
- `404`: `"Wayside Table can't find that page. Check the link and try again."`
- `422`: `"A page can't be merged into itself."`
- `422`: someone who can read this page can't read the other one, or the other one has been shown to someone who can't read this one
- `422`: the pages have different primary owners, and each may hold something only its own can read
- `422`: both pages have a character sheet
- `422`: a player's suggestion is waiting on the other page
- `422` (approving only): the other page is in the trash
- `409`: `"Entry {id} already has a draft"`

---

### `GET /api/campaigns/{campaign_id}/lore/{entry_id}/quest`

Returns a quest page's own facts: status, main or side, who gave it, the reward, the sessions it started and ended in, and its objectives. An objective the caller's audience doesn't cover is left out.

**Auth:** `require_campaign_member`.

**Response `200`:**
```json
{
  "lore_entry_id": "uuid",
  "status": "rumored | active | completed | failed | abandoned",
  "main": false,
  "giver": { "id": "uuid", "title": "string" },
  "giver_note": "string | null",
  "reward": "string | null",
  "started_session_id": "uuid | null",
  "ended_session_id": "uuid | null",
  "objectives": [
    {
      "id": "uuid",
      "text": "string",
      "done_session_id": "uuid | null",
      "note": "string | null",
      "audience": "object"
    }
  ]
}
```

`giver` is `null` when the quest has none or the caller can't see that page.

**Errors:**
- `404`: `"Wayside Table can't find that page. Check the link and try again."`
- `403`: `"This page isn't shared with you."`
- `404`: `"That page isn't a quest."`

---

### `PATCH /api/campaigns/{campaign_id}/lore/{entry_id}/quest`

Changes a quest's status, facts or objectives. A status change is recorded on the quest's timeline and in recent changes.

**Auth:** `require_gm`.

**Request body:** any subset of the fields below.
```json
{
  "status": "rumored | active | completed | failed | abandoned",
  "main": false,
  "giver_entry_id": "uuid | null",
  "giver_note": "string | null",
  "reward": "string | null",
  "started_session_id": "uuid | null",
  "ended_session_id": "uuid | null",
  "objectives": [
    { "text": "string", "done_session_id": "uuid | null", "note": "string | null", "audience": "AudienceIn | null" }
  ]
}
```

`objectives`, when sent, replaces the whole list, in order. There are at most 50. `text` is 1 to 1000 characters, `note` at most 2000. An objective without an `audience` is for the table. `giver_note` is at most 1000 characters and `reward` at most 2000.

**Response `200`:** the quest facts, in the shape of `GET` above.

**Errors:**
- `404`: `"Wayside Table can't find that page. Check the link and try again."`
- `403`: `"This page isn't shared with you."`
- `404`: `"That page isn't a quest."`
- `400`: `"That session isn't in this campaign."`
- `422`: `"That page isn't in this campaign."` (for `giver_entry_id`)
- `422` or `403`: an objective audience the caller can't choose.

---

### `POST /api/campaigns/{campaign_id}/lore/{entry_id}/regenerate-summary`

Queues a new summary of a page with the campaign's language model.

**Auth:** `require_gm`.

**Response `202`:**
```json
{ "status": "queued" }
```

**Errors:**
- `503`: `"No LLM endpoint is set. An admin sets one in Admin → AI models."`
- `404`: `"Wayside Table can't find that page. Check the link and try again."`

---

### `GET /api/campaigns/{campaign_id}/lore/{entry_id}/reveals`

Lists who a handout has been shown to.

**Auth:** `require_gm`.

**Response `200`:** a list of reveals, in the shape of the `POST` response.

---

### `POST /api/campaigns/{campaign_id}/lore/{entry_id}/reveals`

Shows a handout to an audience. Members of that audience, except the GMs, get a "handout shown" notification.

**Auth:** `require_gm`.

**Request body:**
```json
{
  "audience": "AudienceIn",
  "discord": false,
  "piece_label": "string | null",
  "session_id": "uuid | null",
  "attachment_id": "uuid | null"
}
```

`piece_label` is at most 200 characters. With `discord: true`, a table audience is posted in the campaign's channel and a narrower audience gets a direct message. `session_id` must be a session of this campaign. `attachment_id` picks the file to send to Discord, and must be one of this page's own files.

A refusal means nobody was shown anything: the checks run before the reveal is saved, and a reveal that couldn't be sent to Discord is taken back. The audience is notified last.

**Response `201`:**
```json
{
  "id": "uuid",
  "lore_entry_id": "uuid",
  "piece_label": "string | null",
  "audience": "object",
  "session_id": "uuid | null",
  "revealed_at": "datetime"
}
```

**Errors:**
- `404`: `"Wayside Table can't find that. Check the link and try again."`
- `422`: `"That session isn't one of this campaign's."`
- `422`: `"This campaign has no Discord channel configured, so it cannot be posted there."`
- `422`: `"That file isn't one of this page's."`
- `422` or `403`: an audience the caller can't choose.
- `503`: `"Wayside Table couldn't send this to Discord, so nothing was shown. Try again."`

---

### `GET /api/campaigns/{campaign_id}/lore/{entry_id}/sections/{index}`

Returns one section of a page as the caller reads it. A phone edits one heading's section at a time. Save it back with `PATCH` on the page, sending `section` and the `version_id` as `base_version_id`.

**Auth:** `require_campaign_member`.

**Path:** `index` is the section's number, an integer.

**Response `200`:**
```json
{
  "index": 0,
  "level": 1,
  "title": "string",
  "text": "string",
  "version_id": "uuid"
}
```

**Errors:**
- `404`: `"Wayside Table can't find that page. Check the link and try again."`
- `403`: `"This page isn't shared with you."`
- `404`: `"That section isn't on this page."`

---

### `POST /api/campaigns/{campaign_id}/lore/{entry_id}/sheet/draft`

Drafts a stat block for a person or creature page with the campaign's language model. It uses the same draft flow as above. The draft waits in suggested wiki updates, and approving it writes the page's sheet.

**Auth:** `require_gm`.

**Request body:**
```json
{ "mode": "generate_statblock", "note": "string | null" }
```

`note` is at most 2000 characters.

**Response `201`:** the draft, as above.

**Errors:**
- `404`: `"Wayside Table can't find that page. Check the link and try again."`
- `422`: `"{A|An} {type}'s stat block isn't drafted: a person or a creature's is."`
- `422`: `"This campaign's game has no stat block to draft."`
- `409`: `"Entry {id} already has a draft"`

---

### `GET /api/campaigns/{campaign_id}/wiki/convert-stats/queue`

Lists the NPC and creature pages that can go through the stat conversion. A page is listed when the campaign's game system has a stat block for it and the page has no stats and no sheet yet. A bot suggestion or a page in the bin isn't listed.

**Auth:** `require_gm`.

**Response `200`:** a list ordered by title. It's empty when the campaign has no game system with a stat block.
```json
[{ "id": "uuid", "title": "string", "entry_type": "npc | creature" }]
```

---

### `GET /api/campaigns/{campaign_id}/wiki/fact-suggestions`

Lists the facts a played session may have changed, waiting for a GM. Only pending suggestions, newest session first, then by page name.

**Auth:** `require_gm`.

**Response `200`:**
```json
{ "suggestions": [FactSuggestion] }
```

A `FactSuggestion` is:
```json
{
  "id": "uuid",
  "label": "string",
  "old_value": "string | null",
  "value": "string",
  "quote": "string | null",
  "speaker": "string | null",
  "at_seconds": "number | null",
  "status": "string",
  "session": { "id": "uuid", "number": 1, "title": "string" },
  "entry": { "id": "uuid", "title": "string", "entry_type": "string", "type_label": "string" },
  "written": false
}
```

---

### `POST /api/campaigns/{campaign_id}/wiki/fact-suggestions/{suggestion_id}/dismiss`

Turns down a suggested fact.

**Auth:** `require_gm`.

**Response `200`:**
```json
{ "suggestion": FactSuggestion }
```

**Errors:**
- `404`: `"There is no such suggestion."`
- `409`: `"That suggestion has already been decided."`

---

### `POST /api/campaigns/{campaign_id}/wiki/fact-suggestions/{suggestion_id}/undo`

Puts a used fact back as it was.

**Auth:** `require_gm`.

**Response `200`:** the same shape as `use`.

**Errors:**
- `404`: `"There is no such suggestion."`
- `409`: `"That suggestion has not been used."`
- `409`: `"That page is no longer there."`
- `409`: `"This fact was changed after it was used, so it can't be undone."`
- `409`: `"A newer suggestion for this fact is waiting, so this one can't be restored."`

---

### `POST /api/campaigns/{campaign_id}/wiki/fact-suggestions/{suggestion_id}/use`

Writes a suggested fact to the page as the GM's own edit, with the suggested value or the one sent. The page's history records it.

**Auth:** `require_gm`.

**Request body (optional):**
```json
{ "value": "string | null" }
```

`value` is at most 1000 characters. Without one, the suggested value is used.

**Response `200`:**
```json
{
  "suggestion": FactSuggestion,
  "sidebar_fields": ["the page's rows the caller can see"],
  "version_id": "uuid"
}
```

**Errors:**
- `404`: `"There is no such suggestion."`
- `409`: `"That suggestion has already been decided."`
- `409`: `"That page is no longer there."`
- `422`: `"A fact needs a value."`
- `422`: `"A fact's value can be at most {max} characters."`
- `422`: `"Status is one of Alive, Dead, Missing or Unknown."`

---

### `GET /api/campaigns/{campaign_id}/wiki/health`

Returns Wiki health, 6 lists of pages that need attention. Each list holds at most 100 items.

**Auth:** `require_gm`.

**Response `200`:**
```json
{
  "wanted": [{ "title": "string", "wanted_by": ["uuid"], "count": 0 }],
  "unlinked_mentions": [{ "from": Page, "to": Page }],
  "possible_duplicates": [{ "a": Page, "b": Page, "exact": false }],
  "orphans": [Page],
  "stale": [{ "...Page": "", "appeared_in_session": 0 }],
  "outside_pictures": [
    { "...Page": "", "count": 0, "pictures": [{ "url": "string", "host": "string" }] }
  ]
}
```

A `Page` is `{ "id": "uuid", "title": "string", "entry_type": "string" }`. `wanted` is links to pages that don't exist yet, and `outside_pictures` is pages that show a picture from another site.

---

### `GET /api/campaigns/{campaign_id}/wiki/recent`

Lists recent changes to the wiki, newest first, filtered for the caller. A reader never learns of a change to a page they can't see.

**Auth:** `require_campaign_member`.

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `filter` | string | No | `all` (the default), `revealed`, `new`, `updated` (also renamed and merged) or `deleted` (nothing, for a player) |
| `cursor` | string | No | The `next_cursor` of the previous page (max 200 chars) |
| `limit` | integer | No | 1 to 50, default 50 |

**Response `200`:**
```json
{
  "items": [
    {
      "id": "uuid",
      "kind": "string",
      "lore_entry_id": "uuid",
      "title": "string",
      "actor_id": "uuid | null",
      "session_id": "uuid | null",
      "created_at": "datetime",
      "is_gm_only": false
    }
  ],
  "next_cursor": "string | null"
}
```

**Errors:**
- `422`: `"Wayside Table doesn't recognize that filter."`
- `422`: `"That cursor isn't one this list gave out."`

---

### `GET /api/campaigns/{campaign_id}/wiki/settings`

Returns the campaign's wiki settings: who can edit, who can add pictures and files, and the reputation levels.

**Auth:** `require_campaign_member`.

**Response `200`:**
```json
{
  "edit_mode": "gm_only | own_pages | everyone | suggest",
  "media_add_mode": "editors | gm_only",
  "reputation_levels": [{ "id": "uuid | null", "position": 1, "name": "string" }],
  "reputation_levels_are_default": true,
  "viewer_may_create": "edit | suggest | null"
}
```

`reputation_levels` is the campaign's own list, or the 7 Pathfinder levels (with `id: null`) when `reputation_levels_are_default` is `true`. `viewer_may_create` is what a new page from the caller does.

---

### `PATCH /api/campaigns/{campaign_id}/wiki/settings`

Changes who can edit the wiki, who can add pictures and files, or the reputation levels. A change to either mode is written to the audit log.

**Auth:** `require_gm`.

**Request body:** any subset of the fields below.
```json
{
  "edit_mode": "gm_only | own_pages | everyone | suggest",
  "media_add_mode": "editors | gm_only",
  "reputation_levels": [{ "id": "uuid | null", "name": "string" }]
}
```

`reputation_levels: null` goes back to the 7 default levels. `name` is at most 200 characters.

**Response `200`:** the settings, in the shape of `GET` above.

**Errors (`422`):**
- `"Keep at least one level."`
- `"A campaign can have up to {max} levels."`
- `"Every level needs a name."`
- `"A level's name can be up to {max} characters."`
- `"Two levels are called {name}."`

---

### `GET /api/campaigns/{campaign_id}/wiki/suggested-facts`

Returns the facts a page of one type starts with in the campaign's game system. The editor reads it when the type changes.

**Auth:** `require_campaign_member`.

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `type` | string | Yes | A page type (max 50 chars) |
| `entry_id` | uuid | No | A page the caller can read. Each fact then carries the value Wayside Table already knows for it, and facts the page removed are left out |

**Response `200`:**
```json
{
  "system": "string",
  "system_label": "string",
  "type_label": "string",
  "suggested": [{ "label": "string", "known": "value, only when Wayside Table knows it" }]
}
```

**Errors:**
- `422`: `"That isn't a page type. Use one of: {types}."`
- `404`: `"Wayside Table can't find that page. Check the link and try again."`
- `403`: `"This page isn't shared with you."`

---

### `GET /api/campaigns/{campaign_id}/wiki/templates`

Lists what a new page of each kind starts with, as the caller reads it. A player gets the template without its GM blocks.

**Auth:** `require_campaign_member`.

**Response `200`:** one item per page kind.
```json
[{ "entry_type": "string", "text": "string", "is_default": true }]
```

`is_default` is `true` when the campaign hasn't changed Wayside Table's own template.

---

### `PUT /api/campaigns/{campaign_id}/wiki/templates/{entry_type}`

Changes what a new page of one kind starts with. The text is checked like any page's.

**Auth:** `require_gm`.

**Request body:**
```json
{ "text": "string" }
```

`text` is at most 20000 characters.

**Response `200`:**
```json
{ "entry_type": "string", "text": "string", "is_default": false }
```

**Errors:**
- `404`: `"That isn't a kind of page Wayside Table has."`
- an error from the page text check, with its own status and detail.

---

### `DELETE /api/campaigns/{campaign_id}/wiki/templates/{entry_type}`

Sets a page kind's template back to Wayside Table's own.

**Auth:** `require_gm`.

**Response `200`:**
```json
{ "entry_type": "string", "text": "string", "is_default": true }
```

**Errors:**
- `404`: `"That isn't a kind of page Wayside Table has."`

---


---

## Recording

Recording controls for the voice recording pipeline. All endpoints require GM role.

### `GET /api/sessions/{session_id}/record/live`

Proxies the bot's live recording state for this session's guild. Returns `{"active": false}` if the bot is unreachable, the campaign has no guild, or no recording is in progress.

**Response `200`:**
```json
{
  "active": false
}
```
or, when a recording is running:
```json
{
  "active": true,
  "session_id": "uuid-string",
  "session_title": "string",
  "elapsed_seconds": 142,
  "speakers": [
    { "user_id": "discord-id", "display_name": "Alice", "seconds_captured": 98, "track_seconds": 140, "in_channel": true }
  ],
  "uncaptured_members": [ { "user_id": "discord-id", "display_name": "Bryn" } ],
  "here": { "players_present": 4, "players_total": 5 },
  "other": { "number": 7, "title": "string | null", "campaign_name": "string | null", "owner_name": "string | null" }
}
```
The bot's payload is passed through, with two keys the backend adds (#731):

- `here` (D120): while *this* session is being recorded: how many of the
  campaign's players are in the voice channel, out of how many players it has.
  Discord ids are matched to players through verified Discord links; the GMs
  aren't counted. Absent (never "0 of N" for want of data) when no player has
  a linked account. A speaker the bot marks `"in_channel": false` has left and
  isn't counted; a speaker without the key (an older bot) is.
- `other` (SE-033): while the bot is recording a *different* session in the
  same Discord server: that session's number, title, campaign name and the
  campaign owner's name (only the bot's `session_title` when the session isn't
  found). No `here` then.

`GET /api/sessions/{session_id}/record/stream` (SSE, event `recording`) sends
the same shape.

---

### `POST /api/sessions/{session_id}/record/start`

Tells the bot to start recording for this session. The bot joins the most-populated non-AFK voice channel in the guild. The session ID is passed to the bot automatically; no manual entry needed.

At least one person must be in a voice channel when this is called.

Only a **confirmed** or **in-progress** session can be recorded (D10), and a
confirmed one only from the campaign's `recording_start_window_minutes`
(default 30) before its confirmed time (D123): from exactly that minute on, it
may. An in-progress session can always record. A successful start makes a
confirmed session **in progress**, stamped `started_at` now (D116); an
in-progress session keeps its start. A start the bot refuses changes nothing.

**Request body:** _(empty)_

**Response `200`:**
```json
{
  "started": true,
  "voice_channel": "General",
  "session": { "status": "in_progress", "started_at": "datetime" }
}
```

**The refusal (`409`, checked first; the bot isn't asked):**
```json
{
  "detail": "Session 14 starts at 7:00 PM CDT. Recording opens at 6:30 PM CDT.",
  "starts_at": "2026-10-02T00:00:00+00:00",
  "opens_at": "2026-10-01T23:30:00+00:00"
}
```
`detail` says the times in the campaign's timezone (UTC when it has none), with
the zone's abbreviation, and the day as well when it isn't today there ("7:00
PM CDT on Thu 1 Oct"). `starts_at` and `opens_at` are the same moments in ISO,
for a page that wants to count down or say them in the reader's own zone; both
are `null` for the other refusals:
- not confirmed or in progress: `"Recording is only for a session that is confirmed or being played."`
- confirmed with no time: `"Session 14 has no start time yet, so recording has not opened. Set its time first."`

**Error responses:**
- `409`: Refused as above
- `400`: Campaign has no Discord guild configured
- `409`: A recording is already in progress, or no one is in a voice channel
- `503`: Bot URL not configured or bot unreachable

---

### `POST /api/sessions/{session_id}/record/stop`

Tells the bot to stop the active recording and begin processing (transcription + summarization).

**Request body:** _(empty)_

**Response `200`:**
```json
{ "stopped": true }
```

**Error responses:**
- `400`: Campaign has no Discord guild configured
- `409`: No recording is active
- `503`: Bot URL not configured or bot unreachable

---

### `POST /api/sessions/{session_id}/audio/approve`

Approves a processed transcript, moving the audio file to trash (recoverable for the configured retention period). Requires `audio_processing_status` to be `ready`.

**Response `200`:** Updated `SessionResponse`.

---

### `POST /api/sessions/{session_id}/transcript/restore`

Takes the session's transcript back out of the trash (#680). **GMs of the
campaign**: not an administrator, as restoring trashed audio is: the window
that trashed it is the campaign's own setting. The transcript comes back as it
was (text, structured lines, search, citations); nothing is rebuilt. Audited
as `session.transcript_restored`.

A restore doesn't change the window. `returns_to_bin` is `true` when the
campaign still keeps transcripts for less time than this one is old, in which
case the next nightly sweep moves it to the trash again with a fresh grace; lengthening the
window is what keeps it (and lets every trashed transcript the new window no
longer reaches back out by itself, on the next sweep).

**Response `200`:**
```json
{ "detail": "The transcript was restored.", "returns_to_bin": false }
```

**Error responses:** `403`: not a GM of the campaign · `409`: the
transcript isn't in the trash

---

### `POST /api/sessions/{session_id}/audio/retry`

Re-queues a failed audio processing job, for a GM. Requires `audio_processing_status` to be `failed`.

**Response `202`:** `{"detail": "Audio processing re-queued."}`

- `409`: the audio didn't fail or isn't kept, the session is approved, or its transcript is in the trash

---

### Test the bot (D124)

A full-pipeline check attached to no session: the bot records 30 seconds (D150) in the
campaign's voice channel, then the backend transcribes and summarizes it. GMs of the
campaign only (never Admin, D146). A test isn't a session: no number, no analytics, not in
exports, and it notifies nobody. **Its audio is deleted as soon as it is transcribed**; `keep`
is about the results (transcript, summary, who was heard).

`RecordingTest`:

```json
{
  "id": "uuid",
  "campaign_id": "uuid",
  "started_by_name": "Dana Whitlock",
  "keep": false,
  "seconds": 30,
  "status": "recording | handing_over | transcribing | summarising | done | failed | stopped",
  "failed_stage": "recording | handing_over | transcribing | summarising | null",
  "error": "A plain sentence naming who can fix it, or null",
  "stages": {"recording": {"started_at": "…", "finished_at": "…", "announced_in": "channel"}},
  "heard": {"speakers": [{"name": "Priya", "seconds": 11.5}], "silent": ["Marcus"], "unlinked": 1},
  "voice_channel": "The Accord",
  "announced_in": "channel | voice_chat | null",
  "transcript": "…",
  "summary": "…",
  "audio_deleted": true,
  "created_at": "…",
  "finished_at": "…",
  "live": {"elapsed_seconds": 18, "heard": {"speakers": [], "silent": [], "unlinked": 0}}
}
```

`announced_in: null` means the bot recorded but couldn't post the announcement anywhere
(D171). `stopped` is a test stopped early before anyone spoke: nothing went wrong.

#### `POST /api/campaigns/{campaign_id}/recording-tests`

Body `{"keep": false}`. **`202`** with the `RecordingTest`. Refusals, each with a `detail`
sentence: `400` no Discord server; `503` the bot isn't set up (naming the server's
administrator) or unreachable; `409` already recording in that server (a session or a test,
and whose), nobody in a voice channel, or a bot too old to run tests.

#### `GET /api/campaigns/{campaign_id}/recording-tests`

The kept runs and any still running, newest first.

#### `GET /api/campaigns/{campaign_id}/recording-tests/{test_id}`

One run. Poll every two seconds while it runs: `live` carries what the bot hears now, and a
run the bot has stopped reporting reads `handing_over` until its audio arrives.

#### `POST /api/campaigns/{campaign_id}/recording-tests/{test_id}/stop`

Stop early; what was captured is still transcribed.

#### `DELETE /api/campaigns/{campaign_id}/recording-tests/{test_id}`

**`204`.** Closes the results of an unkept run, or deletes a kept one, with any audio.
Irreversible.

---

## Room recording

Records a table that plays in one room, from a device microphone or from an audio file (#1541, v5.4.0). The design is `docs/design/room-recording.md`. Every route here needs `require_gm` on the session (`get_session_for_gm`). Errors are `{"detail": "..."}`.

The browser sends the audio in pieces, so a closed page costs minutes, not the session. A recording is a list of numbered parts. One part can be open at a time. Each piece is at most `chunk_bytes` (8 MB), and the whole recording is at most `max_bytes` (2 GB). A file part accepts `.mp3`, `.m4a`, `.wav`, `.opus`, `.ogg`, `.flac`, `.webm`, `.mp4` and `.aac`.

### `GET /api/sessions/{session_id}/room-recording`

Lists the parts recorded so far. Requires GM role.

**Response `200`:**
```json
{
  "parts": [
    {
      "seq": 1,
      "kind": "mic | file",
      "filename": "string | null",
      "content_type": "string",
      "bytes_received": 0,
      "seconds_received": "number | null",
      "created_at": "datetime",
      "closed_at": "datetime | null"
    }
  ],
  "open_seq": "integer | null",
  "live": false,
  "total_bytes": 0,
  "total_seconds": 0.0,
  "max_bytes": 2147483648,
  "chunk_bytes": 8388608
}
```

`live` is true while a microphone is feeding the open part: its audio is within 2 minutes of the clock.

---

### `POST /api/sessions/{session_id}/room-recording/parts`

Starts a new part. Requires GM role.

**Request body:**
```json
{
  "kind": "mic | file",
  "content_type": "string",
  "filename": "string | null",
  "size": "integer | null"
}
```

`content_type` is 1 to 200 characters. `size` is the file's size in bytes, when known.

**Response `201`:** the part, in the shape of `parts[]` above.

- `409`: the session already has a transcript, a recording or a Discord recording, a part is still open, or the session's status doesn't allow it. A `mic` part needs a confirmed or in-progress session. A `file` part also takes a played one.
- `413`: the recording is too large.
- `415`: the file or the browser's format isn't one Wayside Table can use.

---

### `PUT /api/sessions/{session_id}/room-recording/parts/{seq}`

Adds one piece to an open part. Requires GM role.

**Query parameters:**

| Parameter | Type | Required | Notes |
|-----------|------|----------|-------|
| `offset` | integer | Yes | How many bytes of this part Wayside Table already has. Must be 0 or more. |
| `seconds` | number | No | The part's length so far, from 0 to 604,800. |

**Request body:** the raw audio bytes, at most 8 MB.

**Response `200`:** the part.

- `409`: the part is closed, the recording was already sent, or `offset` doesn't match. For a mismatch, the body also carries the part, so the client can resend from `bytes_received`. For a closed part it carries the part with its `closed_at`: another device stopped the recording.
```json
{
  "detail": "Wayside Table has 1048576 bytes of this part. Send from 1048576.",
  "part": { "seq": 1, "bytes_received": 1048576 }
}
```
- `413`: the piece or the recording is too large.
- `415`: the first piece isn't audio. Wayside Table deletes the part.

---

### `POST /api/sessions/{session_id}/room-recording/parts/{seq}/close`

Closes a part. Closing a closed part returns it unchanged. Requires GM role.

**Response `200`:** the part. **`404`** if the part doesn't exist.

---

### `POST /api/sessions/{session_id}/room-recording/finish`

Sends the recording for transcription. Wayside Table closes any open part, then queues the `process_room_audio` task. Requires GM role.

**Request body:**
```json
{ "end_session": false }
```

`end_session: true` also marks a confirmed or in-progress session as played.

**Response `202`:**
```json
{ "status": "processing" }
```

Asking again for a recording that was already sent gives the same answer and queues nothing.

- `409`: nothing is recorded yet, or the session already has a transcript or a Discord recording.

---

### `DELETE /api/sessions/{session_id}/room-recording`

Discards the recording and its parts before it is sent, or after it failed. Requires GM role.

**Response `204`.** **`409`** if the recording was already sent, the session has a transcript, or the recording came from Discord.

---

### `GET /api/sessions/{session_id}/voices`

Lists the voices the transcription server told apart in a room recording. Requires GM role.

**Response `200`:**
```json
{
  "voices": [
    {
      "number": 1,
      "seconds": 0.0,
      "turns": 0,
      "may_be_several": false,
      "clips": [ { "start": 0.0, "end": 0.0, "text": "string" } ],
      "assignment": "member | guest | several | noise | null",
      "user_id": "uuid | null"
    }
  ],
  "named_at": "datetime | null",
  "can_write": false
}
```

`may_be_several` marks a voice that may be 2 people. `can_write` is true when the GM can name the voices and write the summary. `409` while the transcript is in the trash.

---

### `PUT /api/sessions/{session_id}/voices`

Saves who each voice is, without writing the summary. Requires GM role.

**Request body:**
```json
{
  "voices": [
    { "number": 1, "assignment": "member | guest | several | noise | null", "user_id": "uuid | null" }
  ]
}
```

`user_id` names a member of the campaign, for `assignment: "member"`. At most 100 voices.

**Response `200`:** the same body as `GET …/voices`. `409` when the session has no voices to name, is approved, or is still processing.

---

### `POST /api/sessions/{session_id}/voices/write-summary`

Saves the names, applies them to the transcript and queues the `summarise_session` task. Requires GM role.

**Request body:** the same as `PUT …/voices`.

**Response `202`:**
```json
{ "status": "summarising" }
```

`409` in the same cases as `PUT …/voices`.

---

### `GET /api/sessions/{session_id}/voices/{number}/clips/{index}`

Returns one short clip of a voice, to help the GM name it. Requires GM role.

**Response `200`:** `audio/mpeg`, with `Cache-Control: private, max-age=600`. **`404`** if the voice or clip doesn't exist, or if the audio is gone (approved, trashed or deleted).

---

### `GET /api/sessions/{session_id}/transcript-segments?voice={number}`

Lists the lines of one voice, in order, with who each line is named as. The transcript's per-line picker uses it for a voice marked "More than one person". Requires GM role. `voice` is required.

**Response `200`:**
```json
{
  "segments": [
    {
      "seq": 1,
      "start": 0.0,
      "text": "string",
      "assignment": "member | guest | null",
      "user_id": "uuid | null"
    }
  ]
}
```

`409` when the session isn't a room recording or its transcript is in the trash.

---

### `PATCH /api/sessions/{session_id}/transcript-segments/{seq}`

Names one line of a voice marked "More than one person". Requires GM role.

**Request body:**
```json
{ "assignment": "member | guest | noise | null", "user_id": "uuid | null" }
```

`null` puts the line back to its voice ("Voice N"). `member` needs `user_id`. `noise` removes the line from the transcript.

**Response `200`:**
```json
{
  "seq": 1,
  "start": 0.0,
  "end": 0.0,
  "text": "string",
  "speaker": "string | null",
  "voice_number": 1,
  "removed": false
}
```

- `404`: no line with that `seq`.
- `409`: the session isn't a room recording, is approved, is processing, or the voice isn't marked "More than one person". Also when the member was erased from this session.
- `422`: `member` without a member of this campaign.

---

## Shared screens

A TV or tablet that the table reads, paired to a session by a code (#1552, v5.4.0). The design is `docs/design/shared-screen.md`. The screen has no user. It sends the `X-Screen-Token` header the server gave it. The GM's routes use `get_session_for_gm`. Wayside Table never logs a token or a code.

### `POST /api/screens`

Creates a screen and its first pairing code. **Public**, no sign-in. Limited to 10 a minute and 30 an hour for each address.

**Response `201`:**
```json
{
  "screen_id": "uuid",
  "token": "string",
  "code": "string",
  "code_expires_at": "datetime"
}
```

`token` is shown once. The screen keeps it and sends it as `X-Screen-Token`. A code has 6 characters and lasts 10 minutes. `429` when too many screens are waiting to be paired.

---

### `GET /api/screens/me`

What this screen shows now. Requires the `X-Screen-Token` header. It also marks the screen as seen. The body holds nothing for GMs only, and no member names. `401` with `"This screen is not paired any more."` when the token is unknown or the screen was unpaired.

**Response `200`, before pairing:**
```json
{ "paired": false, "code": "string", "code_expires_at": "datetime" }
```

**Response `200`, once paired:**
```json
{
  "paired": true,
  "campaign_name": "string",
  "session_title": "string | null",
  "showing": {
    "id": "uuid",
    "kind": "handout | stat_block",
    "title": "string",
    "player_text": "string",
    "revealed_at": "datetime"
  },
  "turns": { "round": 1, "current": "string | null", "next": ["string"] },
  "lines": { "lines": ["string"], "veils": ["string"] },
  "paused": false
}
```

`showing` is the newest thing shown to the screen, or `null`. `turns` is `null` when no fight is running. It holds names only, and leaves out hidden creatures. `next` has at most 5 names. `lines` is `null` until the GM puts lines and veils up. `paused` is `true` while the table is on a break and the GM has shown nothing since it began.

---

### `POST /api/sessions/{session_id}/screens`

Pairs a screen to the session with the code it shows. Requires GM role. Limited to 10 a minute for each user.

**Request body:**
```json
{ "code": "string" }
```

`code` is 1 to 32 characters.

**Response `201`:**
```json
{ "id": "uuid", "number": 1, "paired_at": "datetime", "last_seen_at": "datetime | null" }
```

`number` is the lowest number no paired screen of the session holds.

- `404`: `"Wayside Table can't find a screen showing that code. Check the code on the screen."`
- `409`: `"A screen can be paired once the session is confirmed."`

---

### `GET /api/sessions/{session_id}/screens`

Lists the session's paired screens. Requires GM role.

**Response `200`:**
```json
{
  "screens": [
    { "id": "uuid", "number": 1, "paired_at": "datetime", "last_seen_at": "datetime | null" }
  ],
  "lines_shown": false
}
```

---

### `DELETE /api/sessions/{session_id}/screens/{screen_id}`

Unpairs a screen. Requires GM role. When the last screen goes, the lines and veils come down. A screen is also unpaired 12 hours after its session is played or canceled.

**Response `204`.** **`404`** with `"Wayside Table can't find that screen."` if the screen isn't paired to this session.

---

### `POST /api/sessions/{session_id}/screens/lines`

Puts the campaign's lines and veils on the paired screens. Requires GM role. Only what a player already reads on Table rules & safety is shown.

**Response `200`:**
```json
{ "lines_shown": true }
```

`409` with `"No screen is paired with this session."` when no screen is paired.

---

### `DELETE /api/sessions/{session_id}/screens/lines`

Takes the lines and veils down. Requires GM role.

**Response `204`.**

---

### `POST /api/sessions/{session_id}/break`

Starts a break: the paired screens say the table is paused. Requires GM role. Starting the recording ends the break.

**Response `200`:**
```json
{ "break_started_at": "datetime" }
```

`409` with `"You can only pause a session that is confirmed or being played."` for any other session.

---

### `DELETE /api/sessions/{session_id}/break`

Ends the break. Requires GM role.

**Response `204`**, also when there is no break.

---

## Turns

The fight a session is running (#1553, v5.4.0). The design is `docs/design/turns-and-lines.md`. Any member of the campaign can read it, and a player's view leaves out hidden entries. Only a GM changes it, and not while Foundry runs the fight.

A fight has a `source`: `quest_board` for a fight a GM starts here, or `foundry`. While the connected Foundry world runs a combat, Wayside Table keeps the fight with `source: "foundry"` and refuses changes with `409`. See [The socket](#the-socket-apifoundryws) for the `combat` event.

### `GET /api/sessions/{session_id}/turns`

Returns the fight. Requires campaign membership (`get_session_for_member`).

**Response `200`, no fight:**
```json
{ "active": false }
```

**Response `200`, a fight:**
```json
{
  "active": true,
  "source": "quest_board | foundry",
  "round": 1,
  "current": "string | null",
  "entries": [
    {
      "id": "string",
      "name": "string",
      "initiative": "number | null",
      "hidden": false,
      "kind": "character | creature | name",
      "character_id": "uuid"
    }
  ],
  "updated_at": "ISO 8601"
}
```

For a player, `updated_at` is left out, `entries` leaves out hidden entries and `character_id`, and `current` is `null` when it points at a hidden entry.

---

### `POST /api/sessions/{session_id}/turns`

Starts a fight with the party's active characters, with no initiative. Requires GM role.

**Response `201`:** the fight, as above.

- `409`: `"A fight is already running."`, `"A fight can be run once the session is confirmed."` (the session must be confirmed or in progress), or `"Foundry is running this fight. Change it in Foundry."`

---

### `PUT /api/sessions/{session_id}/turns`

Replaces the whole fight. Requires GM role.

**Request body:**
```json
{
  "entries": [
    {
      "id": "string | null",
      "name": "string",
      "initiative": "number | null",
      "hidden": false,
      "kind": "character | creature | name",
      "character_id": "uuid | null"
    }
  ],
  "round": 1,
  "current": "string | null",
  "expected_updated_at": "ISO 8601 | null"
}
```

Send the fight's `updated_at` as `expected_updated_at`. When someone else has changed the fight since, the answer is `409` and nothing is saved. Without it, the write replaces whatever is there.

Entries stay in the order sent, and "Next turn" follows that order. At most 100 entries. `name` is at most 100 characters. `round` is from 1 to 100,000. `current` must be the `id` of an entry. An `id` that isn't a UUID, or that repeats, gets a new one. `initiative` is a number from -1,000,000 to 1,000,000, or `null`; any other value becomes `null`. `character_id` is kept only for `kind: "character"`.

**Response `200`:** the fight.

- `404`: `"There is no fight running."`
- `409`: `"Someone else changed the turns just now. Try again."`, or as for `POST`.
- `422`: `"Every entry needs a name."` or `"The current turn must be one of the entries."`

---

### `POST /api/sessions/{session_id}/turns/next`

Moves to the next entry in the list. Requires GM role. After the last entry, it goes back to the first and the round goes up by 1. With no current entry, it goes to the first.

**Response `200`:** the fight.

- `404`: `"There is no fight running."`
- `409`: `"Add someone to the fight first."`, or as for `POST`.

---

### `DELETE /api/sessions/{session_id}/turns`

Ends the fight, whatever the session's status. Requires GM role. A session that completes or is cancelled ends its fight by itself.

**Response `204`.** `409`: `"Foundry is running this fight. Change it in Foundry."`, while a Foundry world is connected.

---

## Handout printing

### `GET /api/sessions/{session_id}/handouts/print`

Returns what the players were shown, for paper (#1554, v5.4.0). Only each handout's title and player text come back, so nothing for GMs only can reach a printed page. Requires GM role. The design is `docs/design/printing-handouts.md`.

**Query parameters:**

| Parameter | Type | Required | Notes |
|-----------|------|----------|-------|
| `reveal` | uuid, repeatable | No | Print only these shown items. With none, every item shown in the session that wasn't taken back prints, oldest first. |
| `card` | uuid | No | Print one shelf card's player text, before it is shown. Overrides `reveal`. |

**Response `200`:**
```json
{
  "campaign_name": "string",
  "session_number": "integer | null",
  "session_title": "string | null",
  "handouts": [
    { "id": "uuid", "kind": "handout | stat_block", "title": "string", "player_text": "string" }
  ]
}
```

- `404`: `"Wayside Table can't find that card on this session's shelf."` or `"Wayside Table can't find anything shown in this session to print."`
- `409`: `"There's nothing for the players to see on this card yet."`

---

## The in-world calendar

A campaign's calendar for dating its story (#126; design `docs/design/in-world-calendar.md`). Not the iCal feed below: that is real-world time. One calendar per campaign at most; **every member reads it, only a GM writes it**. The definition format (months, festival and leap days, week, moons, era, how a date reads) is validated by `app/schemas/world_calendar.py`.

A **date** is `{"y", "m", "d", "precision": "day" | "month" | "year", "about": bool}`: `m` is an index into the definition's `months` list (festival and leap days have an index of their own), year 1 follows year -1 (there is no year 0). On a wiki timeline event it also carries `"sort"`, the number of days since day zero, which the server works out and sends back.

| Method | Path | Who | What |
|---|---|---|---|
| `GET` | `/api/calendar-presets` | signed in | `[{key, name, description, definition}]`: four generic presets, no setting's names |
| `GET` | `/api/campaigns/{id}/calendar` | member | the calendar `{id, campaign_id, name, definition, revision, source, updated_at, today}`, or `null` for none. `today` is `{label, date, moons, session_number}` or `null` |
| `PUT` | `/api/campaigns/{id}/calendar` | GM | `{definition, source?: preset key \| "custom", expected_revision?}`: create or replace |
| `POST` | `/api/campaigns/{id}/calendar/check` | GM | `{definition}` → `{can_save, invalid: [{kind, label, date, reason, session_id, entry_id}], moved, in_use}`: what saving would refuse, and how many stored dates would move in the sort order. Writes nothing |
| `DELETE` | `/api/campaigns/{id}/calendar` | GM | `204`; `409` while any session or wiki event is dated |
| `POST` | `/api/campaigns/{id}/calendar/copy-from/{other_id}` | GM of both | copies the other campaign's calendar (`source: "copied"`); `404` for a campaign the caller doesn't GM, or one with no calendar |
| `GET` | `/api/campaigns/{id}/calendar/file` | member | the calendar as a JSON download `{format: "questboard-calendar", version: 1, definition}` |
| `PUT` | `/api/campaigns/{id}/calendar/file` | GM | the same document back (`source: "file"`), under the same checks as `PUT .../calendar` |

**A change is checked against every stored date (C6).** Renaming, retiming a moon, changing the era or adding entries is always allowed: stored dates follow their entry (matched by the entry's `id`, not its position), their sort numbers are recomputed in the same save, and a session's `updated_at` is left alone. Removing a month, festival day or leap day a date falls on, or shortening a month below a day in use, is refused with `409` and `{"detail": "...", "blocked_by": [{kind: "session" | "timeline", label, date, reason, session_id, entry_id}]}`. A stale `expected_revision` is a `409` with a `detail` only.

### Sessions' dates

`PATCH /api/sessions/{id}` (GM only) takes `world_start` (a day-precision date, or `null` to clear every date of the session), `world_span_amount` (1 or more), `world_span_unit` (`"hours"` | `"days"`) and `world_past_midnight`. A start with no span means one day. **Days count the start day** (2 days from the 3rd ends on the 4th). **Under 24 hours stays on the start day**; `world_past_midnight` moves the end to the next day, and each full 24 hours adds a day. A canceled session can't carry dates (and canceling one clears them); a campaign with no calendar, or a date the calendar doesn't have, is a `400`.

The session response (`GET`/`PATCH /api/sessions/{id}`) gains `world_start`, `world_span_amount`, `world_span_unit`, `world_past_midnight`, `world_end` (a day date), `world_range` (`"3–5 Mirtul, 1492 DR"`), `world_moons` (`[{name, phase, fraction}]` on the start day), `world_calendar` (whether the campaign has one) and, for a GM on an undated session, `world_default_start` (the day the previous dated session ended, by session number, or `null`). Every other response that carries a session has the four stored fields only. `GET /api/campaigns/{id}/sessions` items gain `world_range`. `GET /api/campaigns/{id}` gains `world_today` (as `today` above): the end of the latest dated played session.

### Wiki timeline events

An event in a wiki page's `timeline_events` (`PATCH .../lore/{entry_id}`) may carry **one of**: `world_date` (a date as above, at any precision; `422` if the campaign has no calendar or the calendar doesn't have the date), or `named_age` `{label, sort}`: a label of at most 60 characters of plain text (control characters are removed, whitespace collapses) placed by hand at `sort` on the same number line. `GET /api/campaigns/{id}/timeline` lines gain `world_label`, `world_sort`, `world_end_sort` (sessions: the last day), and `world_age` (true for a named age). All are `null`/`false` for an undated line. Sessions and events on the same day share a `world_sort`.

### Discord

The `session_summary_approved` bot event's `extra` gains `world_range` (the formatted range) when the session has dates; the bot posts it as "In the story". Additive: no `BOT_CONTRACT_VERSION` change.

### Export

`schema_version` is `"21"`. The file carries `world_calendar` (`{name, source, definition}` or `null`), a session's `world_start`, `world_span_amount`, `world_span_unit` and `world_past_midnight`, and a timeline event's `world_date` (without `sort`) and `named_age`. No sort number travels: an import works them out from the calendar it carries. A file from schema 20 or older imports with no calendar and no dates. A calendar that isn't valid, or a date the file's own calendar doesn't have, refuses the import with a `422`.

---

## Calendar

Per-user iCalendar subscription feed (#107) and optional emailed invites
(#189). Distinct from the per-session download at
`GET /api/sessions/{session_id}/calendar.ics` (see [Sessions](#sessions)),
which is a single-event, cookie-authenticated file for one session.

### `GET /api/me/calendar-feed`

Returns the caller's current calendar feed token/URL, if one has been generated.

**Response `200`:**
```json
{ "token": "string | null", "feed_url": "string | null" }
```

Both fields are `null` if the caller has never generated a feed.

---

### `POST /api/me/calendar-feed`

Generates (or rotates) the caller's calendar feed token. Rotating invalidates
the previous `feed_url`: any calendar app still using the old URL stops
receiving updates.

**Response `200`:** `CalendarFeedResponse` (same shape as GET), token/URL populated.

---

### `DELETE /api/me/calendar-feed`

Revokes the caller's calendar feed. The previously subscribed URL immediately stops working.

**Response `204 No Content`**

---

### `GET /calendar/feed/{token}.ics`

**Unauthenticated**: no session cookie is sent or required, so calendar
clients can subscribe directly (`webcal://` / "Add by URL"). The token itself
is the credential; treat a `feed_url` as a secret. Mounted at the application
root (no `/api` prefix), so the subscription URL is a clean
`{APP_URL}/calendar/feed/{token}.ics`.

**Rate limit:** 30 requests/minute per IP.

**Response `200`:** `text/calendar`: a multi-event feed of the user's
sessions (confirmed, in progress, played or canceled) across every
campaign they're a member of, whose `confirmed_time` falls within the last 90
days. Older sessions age out of the feed naturally as clients re-poll; there
is no explicit tombstone event.

**Error responses:**
- `404`: Unknown or revoked token (returned instead of `403`, so as not to leak which tokens exist)

---

## Party ledger

### `GET /api/campaigns/{campaign_id}/gold`

Lists the gold entries. An amount above 0 is a credit and below 0 is a debit.

**Auth:** `require_campaign_member`.

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "campaign_id": "uuid",
    "session_id": "uuid | null",
    "amount": "decimal",
    "currency": "string | null",
    "description": "string | null",
    "member_user_id": "uuid | null",
    "created_by_id": "uuid | null",
    "created_at": "datetime",
    "character_id": "uuid | null",
    "character_name": "string | null",
    "party_id": "uuid | null",
    "deleted_at": "datetime | null"
  }
]
```

---

### `POST /api/campaigns/{campaign_id}/gold`

Adds a gold entry. With no character or member, it belongs to the party fund.

**Auth:** `require_campaign_member`. A GM can always add. A player can add only when the campaign's `players_can_add_loot` setting is on.

**Request body:**
```json
{
  "amount": "decimal",
  "currency": "string | null",
  "description": "string | null",
  "character_id": "uuid | null",
  "member_user_id": "uuid | null",
  "party_id": "uuid | null",
  "session_id": "uuid | null"
}
```

`amount` is signed. `currency` is at most 30 characters and `description` at most 1000.

**Response `201`:** the entry, in the shape above.

**Errors:**
- `403`: `"In this campaign, only GMs add ledger entries."`
- `400`: `"That session isn't in this campaign."`
- `422`: `"That character isn't in this campaign."`, `"That party isn't in this campaign."`

---

### `DELETE /api/campaigns/{campaign_id}/gold/{gold_id}`

Removes a gold entry. It can be undone with `POST .../gold/{gold_id}/restore`.

**Auth:** `require_campaign_member`. A GM can remove any entry. A player can remove only an entry they added.

**Response `204`:** no body.

**Errors:**
- `404`: `"Wayside Table can't find that gold entry. Check the link and try again."`
- `403`: `"You can change only the ledger entries you added."`

---

### `GET /api/campaigns/{campaign_id}/loot`

Lists the party's loot lines, as the caller reads them. A holder that is a page the caller can't see has no name.

**Auth:** `require_campaign_member`.

**Response `200`:** a list of loot lines.
```json
[
  {
    "id": "uuid",
    "campaign_id": "uuid",
    "session_id": "uuid | null",
    "name": "string",
    "qty": 1,
    "est_value": "string | null",
    "currency": "string | null",
    "holder_user_id": "uuid | null",
    "notes": "string | null",
    "created_by_id": "uuid | null",
    "created_at": "datetime",
    "updated_at": "datetime",
    "holder": { "kind": "pool | character | npc | place", "character_id": "uuid | null", "entry_id": "uuid | null", "name": "string | null" },
    "party_id": "uuid | null",
    "page": { "id": "uuid", "title": "string" },
    "deleted_at": "datetime | null"
  }
]
```

`holder_user_id` is the older way to name a holder. `page` is the item's wiki page, or `null`.

---

### `POST /api/campaigns/{campaign_id}/loot`

Adds a loot line.

**Auth:** `require_campaign_member`. A GM can always add. A player can add only when the campaign's `players_can_add_loot` setting is on.

**Request body:**
```json
{
  "name": "string",
  "qty": 1,
  "est_value": "string | null",
  "currency": "string | null",
  "holder": { "kind": "pool | character | npc | place", "character_id": "uuid | null", "entry_id": "uuid | null" },
  "holder_user_id": "uuid | null",
  "party_id": "uuid | null",
  "lore_entry_id": "uuid | null",
  "notes": "string | null",
  "session_id": "uuid | null"
}
```

`name` is 1 to 300 characters, `qty` at least 1, `est_value` at most 100, `currency` at most 30, `notes` at most 5000. A `character` holder needs `character_id` only. An `npc` or `place` holder needs `entry_id` only. The `pool` holder names nobody. `holder` wins over the older `holder_user_id`. With neither, the party pool holds it.

**Response `201`:** the loot line, in the shape above.

**Errors:**
- `403`: `"In this campaign, only GMs add ledger entries."`
- `400`: `"That session isn't in this campaign."`
- `422`: `"That character isn't in this campaign."`
- `422`: `"Choose a page of this campaign's wiki."`
- `422`: `"That party isn't in this campaign."`
- `422`: `"A character holds it: name the character."`, `"An NPC or a place holds it: name its page."` or `"The pool names nobody."`

---

### `PATCH /api/campaigns/{campaign_id}/loot/{loot_id}`

Changes a loot line.

**Auth:** `require_campaign_member`. A GM can change any line. A player can change only a line they added.

**Request body:** any subset of the fields below.
```json
{
  "name": "string",
  "qty": 1,
  "est_value": "string | null",
  "currency": "string | null",
  "notes": "string | null",
  "session_id": "uuid | null",
  "party_id": "uuid | null",
  "lore_entry_id": "uuid | null"
}
```

The limits are the same as for `POST`. A `null` for `lore_entry_id` unlinks the item's page.

**Response `200`:** the loot line.

**Errors:**
- `404`: `"Wayside Table can't find that loot entry. Check the link and try again."`
- `403`: `"You can change only the ledger entries you added."`
- `400`: `"That session isn't in this campaign."`
- `422`: the same page and party messages as `POST`.

---

### `DELETE /api/campaigns/{campaign_id}/loot/{loot_id}`

Removes a loot line. It can be undone with `POST .../loot/{loot_id}/restore`.

**Auth:** `require_campaign_member`. A GM can remove any line. A player can remove only a line they added.

**Response `204`:** no body.

**Errors:**
- `404`: `"Wayside Table can't find that loot entry. Check the link and try again."`
- `403`: `"You can change only the ledger entries you added."`

---

### `GET /api/campaigns/{campaign_id}/loot/{loot_id}/custody`

Lists who has had a loot line, oldest first.

**Auth:** `require_campaign_member`.

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "loot_entry_id": "uuid | null",
    "lore_entry_id": "uuid | null",
    "event": "string",
    "from_holder": { "kind": "string", "character_id": "uuid | null", "entry_id": "uuid | null", "name": "string | null" },
    "to_holder": { "kind": "string", "character_id": "uuid | null", "entry_id": "uuid | null", "name": "string | null" },
    "session_id": "uuid | null",
    "note": "string | null",
    "created_at": "datetime"
  }
]
```

`from_holder` and `to_holder` can be `null`.

**Errors:**
- `404`: `"Wayside Table can't find that loot entry. Check the link and try again."`

---

### `POST /api/campaigns/{campaign_id}/loot/{loot_id}/custody`

Records something that happened to an item: found, given, taken, sold or lost.

**Auth:** `require_gm`.

**Request body:**
```json
{
  "event": "found | given | taken | sold | lost",
  "to": { "kind": "pool | character | npc | place", "character_id": "uuid | null", "entry_id": "uuid | null" },
  "session_id": "uuid | null",
  "note": "string | null"
}
```

`note` is at most 1000 characters.

**Response `201`:** the record, in the shape of one item of the custody list above.

**Errors:**
- `404`: `"Wayside Table can't find that loot entry. Check the link and try again."`
- `400`: `"That session isn't in this campaign."`
- `422`: the same holder messages as `POST /loot`.

---

### `POST /api/campaigns/{campaign_id}/loot/{loot_id}/transfer`

Gives a loot line to someone else. The move is recorded in the line's custody history.

**Auth:** `require_campaign_member`. A GM can transfer any line. A player can transfer only a line they added.

**Request body:**
```json
{
  "holder": { "kind": "pool | character | npc | place", "character_id": "uuid | null", "entry_id": "uuid | null" },
  "holder_user_id": "uuid | null",
  "session_id": "uuid | null",
  "note": "string | null"
}
```

`note` is at most 1000 characters. `holder` wins over `holder_user_id`. With neither, the line goes to the party pool.

**Response `200`:** the loot line.

**Errors:**
- `404`: `"Wayside Table can't find that loot entry. Check the link and try again."`
- `403`: `"You can change only the ledger entries you added."`
- `400`: `"That session isn't in this campaign."`
- `422`: the same holder messages as `POST`.

---

### `GET /api/campaigns/{campaign_id}/xp`

Lists the XP awards.

**Auth:** `require_campaign_member`.

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "campaign_id": "uuid",
    "session_id": "uuid | null",
    "amount": 0,
    "scope": "party | member",
    "member_user_id": "uuid | null",
    "note": "string | null",
    "created_by_id": "uuid | null",
    "created_at": "datetime",
    "character_id": "uuid | null",
    "character_name": "string | null",
    "party_id": "uuid | null",
    "deleted_at": "datetime | null"
  }
]
```

---

### `POST /api/campaigns/{campaign_id}/xp`

Awards XP. Only a GM can, whatever `players_can_add_loot` says.

**Auth:** `require_gm`.

**Request body:**
```json
{
  "amount": 0,
  "scope": "party | member",
  "character_id": "uuid | null",
  "member_user_id": "uuid | null",
  "party_id": "uuid | null",
  "note": "string | null",
  "session_id": "uuid | null"
}
```

`note` is at most 1000 characters. With `scope: "member"`, `character_id` or the older `member_user_id` is required. With `scope: "party"`, both must be `null`.

**Response `201`:** the award, in the shape above.

**Errors:**
- `400`: `"That session isn't in this campaign."`
- `422`: `"That character isn't in this campaign."`, `"That party isn't in this campaign."`
- `422`: a validation error when `scope` doesn't match the recipient fields.

---

### `DELETE /api/campaigns/{campaign_id}/xp/{xp_id}`

Removes an XP award. It can be undone with `POST .../xp/{xp_id}/restore`.

**Auth:** `require_gm`.

**Response `204`:** no body.

**Errors:**
- `404`: `"Wayside Table can't find that XP award. Check the link and try again."`

---

---

## Parties

A campaign has 1 main party and can have more. Every route is under `/api/campaigns/{campaign_id}`. Any member reads. A GM writes parties, membership and reputation. A player logs downtime for their own character, and it waits for a GM to approve it.

Party errors share one shape. The status is `404`, `409` or `422`, and the body is `{"detail": "..."}`.

### `GET /api/campaigns/{campaign_id}/parties`

Lists every party, with who is in it now and who has been. A page or character the reader can't see is left out. Requires campaign membership.

**Response `200`:** an array.

```json
[
  {
    "id": "uuid",
    "name": "string",
    "is_main": true,
    "page": "page | null",
    "home": "page | null",
    "yours": true,
    "members": [
      {
        "id": "uuid",
        "kind": "character | page",
        "character": "object (kind is character)",
        "page": "object (kind is page)",
        "role": "member | companion | hireling | mount | vehicle",
        "of_character": "object | null",
        "current": true,
        "joined": { "session_id": "uuid | null", "session_number": "integer | null", "at": "ISO 8601", "reason": "joined | swapped" },
        "left": { "session_id": "uuid | null", "session_number": "integer | null", "at": "ISO 8601", "reason": "left | retired | died | captured | swapped" },
        "place": "page | null",
        "note": "string | null"
      }
    ]
  }
]
```

`left` is `null` while the member is current. `yours` is `true` when the reader is in the party.

---

### `POST /api/campaigns/{campaign_id}/parties`

Creates a party. Requires GM role.

**Request body:**
```json
{ "name": "string (up to 200)", "lore_entry_id": "uuid | null", "home_entry_id": "uuid | null" }
```

`lore_entry_id` is the party's page and `home_entry_id` is its home.

**Response `201`:** the party, as in the list.

- `409`: `"There is already a party called {name}."`
- `422`: `"A party needs a name."` or `"Choose a page of this campaign's wiki."`

---

### `PATCH /api/campaigns/{campaign_id}/parties/{party_id}`

Renames a party, or changes its page or home. A rename also updates the `:::party` blocks that named the party. Requires GM role.

**Request body:** any subset of `name`, `lore_entry_id` and `home_entry_id`, as for creating. `null` clears a page or home.

**Response `200`:** the party, as in the list.

- `404`: `"That party isn't in this campaign."`
- `409` and `422`: as for creating.

---

### `DELETE /api/campaigns/{campaign_id}/parties/{party_id}`

Deletes a party that nobody has been in and nothing is shown to. Requires GM role.

**Response `204`:** no body.

- `404`: `"That party isn't in this campaign."`
- `409`: `"The campaign's first party can't be deleted."`, `"Someone has been in this party, so its record stays. Move them out instead."`, `"Something is shown to this party, so it can't be deleted."`, or `"This party has a ledger or a standing, so it can't be deleted."`

---

### `POST /api/campaigns/{campaign_id}/parties/{party_id}/members/{member_id}/leave`

Records that someone left a party, at a session and with a reason. Requires GM role.

**Request body:**
```json
{
  "session_id": "uuid | null",
  "reason": "left | retired | died | captured | swapped",
  "note": "string | null (up to 2000)"
}
```

`reason` defaults to `left`.

**Response `200`:** the party, as in the list.

- `404`: `"That party isn't in this campaign."` or `"They aren't in that party's record."`
- `409`: `"They've already left."`
- `422`: `"That session isn't in this campaign."`, `"Choose why they left."`, or `"A note can be up to 2000 characters."`

---

---

## Reputation and downtime

Reputation is where a party stands with each organization. Downtime is the days a character spends between sessions. Both are under `/api/campaigns/{campaign_id}`, and errors have the same shape as for parties.

### `GET /api/campaigns/{campaign_id}/downtime`

Lists every character's downtime, the days each spent between sessions, and the activities to pick from. Requires campaign membership.

**Query:** `session_id` (uuid, optional). Limits the entries to that session.

**Response `200`:**
```json
{
  "activities": ["string"],
  "entries": [
    {
      "id": "uuid",
      "character": "object | null",
      "session_id": "uuid | null",
      "session_number": "integer | null",
      "activity": "string",
      "days": 0,
      "note": "string | null",
      "status": "pending | approved",
      "approved_by": "uuid | null",
      "approved_at": "ISO 8601 | null",
      "created_by": "uuid | null",
      "created_at": "ISO 8601"
    }
  ],
  "totals": [
    { "session_id": "uuid | null", "session_number": "integer | null", "character_id": "uuid", "days": 0, "pending_days": 0 }
  ]
}
```

`days` in `totals` counts approved days. `pending_days` counts days still waiting for a GM.

---

### `POST /api/campaigns/{campaign_id}/downtime`

Logs downtime for a character. A GM can log it for any character, and it's approved at once. A player can log it for their own character, and it's `pending`. Requires campaign membership.

**Request body:**
```json
{
  "character_id": "uuid",
  "activity": "string (up to 200, 80 after trimming)",
  "days": "integer (0 to 365)",
  "session_id": "uuid | null",
  "note": "string | null (up to 2000)"
}
```

**Response `201`:** the entry, as in the list.

- `403`: `"You log downtime for your own character."`
- `422`: `"That character isn't in this campaign."`, `"Say what they did."`, `"Days are a whole number."`, `"Days are between 0 and 365."`, `"That session isn't in this campaign."`, `"An activity can be up to 80 characters."`, or `"A note can be up to 2000 characters."`

---

### `PATCH /api/campaigns/{campaign_id}/downtime/{entry_id}`

Changes an entry. A GM can change any entry. A player can change only their own character's entry, and only while it's `pending`. Requires campaign membership.

**Request body:** any subset of `activity`, `days`, `session_id` and `note`, as for logging.

**Response `200`:** the entry, as in the list.

- `403`: `"You change only your own character's downtime."`
- `404`: `"That downtime isn't in this campaign."`
- `409`: `"A GM has approved this, so only a GM can change it."`
- `422`: as for logging.

---

### `DELETE /api/campaigns/{campaign_id}/downtime/{entry_id}`

Removes an entry. It can be put back with `POST .../downtime/{entry_id}/restore`. The same people can remove an entry as can change it. Requires campaign membership.

**Response `204`:** no body.

- `403`, `404` and `409`: as for changing an entry.

---

### `GET /api/campaigns/{campaign_id}/reputation`

Lists where each party stands with each organization, as the reader may see it. The current level is the latest change the reader can see. Requires campaign membership.

**Query:** `party_id` (uuid, optional). Limits the result to that party.

**Response `200`:**
```json
{
  "levels": ["string"],
  "tracks": [
    {
      "party_id": "uuid",
      "org": "page",
      "level_position": 1,
      "level": "string",
      "history": [
        {
          "id": "uuid",
          "level_position": 1,
          "level": "string",
          "session_id": "uuid | null",
          "session_number": "integer | null",
          "note": "string | null",
          "audience": { "kind": "table | party | gm", "party_id": "uuid | null" },
          "created_at": "ISO 8601"
        }
      ]
    }
  ]
}
```

`audience` in `history` is `null` for a player. `levels` is the campaign's scale in order, and `level_position` counts from 1.

---

### `POST /api/campaigns/{campaign_id}/reputation`

Records a change in a party's standing with an organization. Requires GM role.

**Request body:**
```json
{
  "org_entry_id": "uuid",
  "level_position": "integer (1 or more)",
  "party_id": "uuid | null",
  "session_id": "uuid | null",
  "note": "string | null (up to 2000)",
  "audience": { "kind": "table | party | gm", "party_id": "uuid | null" }
}
```

`party_id` defaults to the main party. `audience` defaults to `table`.

**Response `201`:** `{ "id": "uuid" }`

- `404`: `"That party isn't in this campaign."`
- `422`: `"Choose one of the campaign's levels."`, `"Choose a page of this campaign's wiki."`, `"That session isn't in this campaign."`, `"A change is shown to everyone, a party, or the GMs only."`, or `"A note can be up to 2000 characters."`

---

### `PATCH /api/campaigns/{campaign_id}/reputation/{change_id}`

Changes a recorded change. Requires GM role.

**Request body:** any subset of `level_position`, `session_id`, `note` and `audience`, as for recording.

**Response `200`:** `{ "id": "uuid" }`

- `404`: `"That change isn't in this campaign."` (also for a change that was removed)
- `422`: as for recording.

---

### `DELETE /api/campaigns/{campaign_id}/reputation/{change_id}`

Removes a recorded change. It can be put back with `POST .../reputation/{change_id}/restore`. Requires GM role.

**Response `204`:** no body.

- `404`: `"That change isn't in this campaign."`

---

---

## Maps and atlases

Atlases hold maps, maps hold markers, and markers can be linked to each other as travel links. Each party also has a trail of stops. Every route is under `/api/campaigns/{campaign_id}`. A reader sees only what the audience of an atlas, a map or a marker allows. Anything outside that audience is a `404`, never a `403`, so a reader can't learn that it exists.

An `audience` in a request body has this shape (the same one pages use):

```json
{ "kind": "table | party | mine | chosen | gm", "people": [], "by": "players | characters", "party_id": "uuid | null" }
```

When an `audience` is left out of a create request, it is `table`. A rejected audience is a `422` or `403` whose `detail` says why.

Unless a route says otherwise, a map, atlas, marker, link or stop that isn't in the campaign (or that the reader can't see) is `404`: `"Wayside Table can't find that. Check the link and try again."`

### `DELETE /api/campaigns/{campaign_id}/atlases/{atlas_id}`

Moves an atlas, and every map in it, to the trash. The GM can restore it from the trash until it's purged. Requires GM role.

**Response `204`:** no body.

---

### `GET /api/campaigns/{campaign_id}/atlases`

Lists the atlases the reader may see. Requires campaign membership (`require_campaign_member`).

**Response `200`:** an array.

```json
[
  {
    "id": "uuid",
    "campaign_id": "uuid",
    "name": "string",
    "root_map_id": "uuid | null",
    "audience": { }
  }
]
```

`root_map_id` is `null` when there's none, or when the reader can't open that map.

---

### `PATCH /api/campaigns/{campaign_id}/atlases/{atlas_id}`

Renames an atlas, changes who sees it, or chooses its first map. Fields that aren't sent are left alone. Requires GM role.

**Request body:** any subset of `name` (string, up to 200 characters), `audience` and `root_map_id` (uuid).

**Response `200`:** the atlas, as in the list.

- `404`: the atlas isn't in the campaign.
- `422`: `"An atlas needs a name."` (`name` sent as `null`), or `"The first map has to be a map in this atlas."`

---

### `POST /api/campaigns/{campaign_id}/atlases`

Creates an atlas. Requires GM role.

**Request body:**
```json
{ "name": "string (up to 200)", "audience": "audience | null" }
```

**Response `201`:** the atlas, as in the list.

---

### `GET /api/campaigns/{campaign_id}/maps-bin`

Lists the maps and atlases in the trash, newest first. A map inside a trashed atlas isn't listed, because it comes back with its atlas. Requires GM role.

**Response `200`:** an array.

```json
[
  {
    "kind": "atlas | map",
    "id": "uuid",
    "name": "string",
    "atlas_id": "uuid | null",
    "atlas_name": "string | null",
    "deleted_at": "ISO 8601 | null",
    "deleted_by": { "user_id": "uuid", "name": "string" },
    "purge_at": "ISO 8601 | null"
  }
]
```

`atlas_id` and `atlas_name` are `null` for an atlas. `deleted_by` is `null` when the person isn't known, and its `name` is `"Deleted user"` when the account is gone.

---

### `GET /api/campaigns/{campaign_id}/lore/{entry_id}/markers`

Lists where a page is on the map: the markers that open it or mark a holding of it, each with its `map_name`. Markers the reader can't see, or that are on a map the reader can't see, are left out. Requires campaign membership. A page the reader may see through a handout counts as visible.

**Response `200`:** an array of markers (see `GET /api/campaigns/{campaign_id}/maps/{map_id}/markers`), each with an added `map_name` string.

- `404`: `"Wayside Table can't find that. Check the link and try again."` when the page isn't in the campaign, is in the trash, or the reader can't see it.

---

### `GET /api/campaigns/{campaign_id}/maps/{map_id}/links`

Lists the travel links with an end on this map. A link is listed only when the reader can see both of its markers, and a GM-only link is left out for players. Requires campaign membership.

**Response `200`:** an array.

```json
[
  {
    "id": "uuid",
    "note": "string | null",
    "audience": "table | gm",
    "ends": [
      { "marker_id": "uuid", "label": "string", "map_id": "uuid", "map_name": "string" }
    ]
  }
]
```

`ends` has 2 items, one for each marker.

---

### `POST /api/campaigns/{campaign_id}/maps/{map_id}/links`

Creates a travel link between 2 markers. At least 1 of them must be on this map. Requires GM role.

**Request body:**
```json
{
  "from_marker_id": "uuid",
  "to_marker_id": "uuid",
  "note": "string | null (up to 500)",
  "audience": { "kind": "table | gm" }
}
```

`audience` is optional and defaults to `table`.

**Response `201`:**
```json
{ "id": "uuid", "from_marker_id": "uuid", "to_marker_id": "uuid", "note": "string | null", "audience": "table | gm" }
```

- `404`: the map or either marker isn't in the campaign.
- `422`: `"A link needs at least 1 marker on this map."`, `"A portal can't link to itself."`, or `"A link is for the table or for GMs only."`

---

### `DELETE /api/campaigns/{campaign_id}/links/{link_id}`

Deletes a travel link. Requires GM role.

**Response `204`:** no body.

---

### `GET /api/campaigns/{campaign_id}/maps/{map_id}/markers`

Lists the markers on a map that the reader may see. Requires campaign membership.

**Response `200`:** an array.

```json
[
  {
    "id": "uuid",
    "map_id": "uuid",
    "x": 0.0,
    "y": 0.0,
    "kind": "place | quest | note | holding | portal | danger",
    "label": "string",
    "line": "string | null",
    "lore_entry_id": "uuid | null",
    "child_map_id": "uuid | null",
    "org_entry_id": "uuid | null",
    "revealed_at": "ISO 8601 | null",
    "created_by": "uuid | null",
    "audience": { }
  }
]
```

`lore_entry_id`, `child_map_id` and `org_entry_id` are each `null` for a reader who can't open what they point at. A GM always gets them.

---

### `POST /api/campaigns/{campaign_id}/maps/{map_id}/markers`

Adds a marker to a map the caller can see. A GM can add any kind for any audience. A player can add a `note`, a `place` or a `danger` for 1 of 3 audiences (`mine`, `party` or `table`), with no links. Requires campaign membership.

**Request body:**
```json
{
  "x": 0.0,
  "y": 0.0,
  "kind": "place | quest | note | holding | portal | danger",
  "label": "string (up to 200)",
  "line": "string | null (up to 2000)",
  "lore_entry_id": "uuid | null",
  "child_map_id": "uuid | null",
  "org_entry_id": "uuid | null",
  "audience": "audience | null"
}
```

**Response `201`:** the marker, as in the list.

- `404`: the map isn't in the campaign or the reader can't see it, or `child_map_id` isn't a map in the campaign.
- `422` (a player): `"Choose who sees it: just you, the party, or everyone at the table."`, `"A player's marker is a note, a place or a danger."`, or `"Only a GM links a marker to a page or a map."`
- `422` (anyone): `"That page isn't in this campaign."` or `"That page is in the trash. Restore it first."`

---

### `PATCH /api/campaigns/{campaign_id}/markers/{marker_id}`

Edits a marker. A GM can edit any marker. A player can edit only their own, under the same limits as adding one. An explicit `null` clears `line` and each of the 3 links. Changing the audience clears `revealed_at`. Requires campaign membership.

**Request body:** any subset of the fields of the add request (`x`, `y`, `kind`, `label`, `line`, `lore_entry_id`, `child_map_id`, `org_entry_id`, `audience`). `x`, `y`, `kind` and `label` can't be `null`.

**Response `200`:** the marker, as in the list.

- `403`: `"Only the GMs and whoever added it can change a marker."`
- `404`: the marker, or its map, isn't in the campaign or the reader can't see it.
- `422`: `"A marker needs a label."`, `"A marker needs a kind."`, `"A marker needs a position."`, `"Remove its links to other maps first."` (changing the kind of a portal that has links), or the player and page errors listed for adding a marker.

---

### `DELETE /api/campaigns/{campaign_id}/markers/{marker_id}`

Deletes a marker. A GM can delete any marker. A player can delete only their own. Trail stops at the marker keep its place. Requires campaign membership.

**Response `204`:** no body.

- `403`: `"Only the GMs and whoever added it can remove a marker."`
- `404`: the marker isn't in the campaign or the reader can't see it.

---

### `POST /api/campaigns/{campaign_id}/markers/{marker_id}/reveal/undo`

Narrows a revealed marker back to GM only. Requires GM role.

**Response `200`:** the marker, as in the list.

- `404`: the marker isn't in the campaign.
- `422`: `"Players can't see this marker yet."`

---

### `GET /api/campaigns/{campaign_id}/maps/{map_id}/thumb`

Returns a map's thumbnail, a JPEG of at most 1024 px. Requires campaign membership, and the reader must be inside the audience of the map and its atlas.

**Response `200`:** an empty body with an `X-Accel-Redirect` header. nginx then serves the file. `Cache-Control` is `private, no-store` when the audience of the map or of its atlas is narrower than the table, and `private, max-age=3600` otherwise. Add `?v=<image_version>` to the address (here, on `/image` and on the tiles), so that a map whose picture was replaced isn't shown from the browser's cache.

- `404`: the map isn't visible to the reader, or its tiles aren't `ready`, or the worker hasn't written the thumbnail yet.

---

### `GET /api/campaigns/{campaign_id}/maps/{map_id}/tiles/{z}/{x}/{y}`

Returns 1 tile of a map's image pyramid. `z` is an integer from -16 to 0, and `x` and `y` are integers from 0 up. Requires campaign membership, and the same audience check as the thumbnail.

**Response `200`:** an empty body with an `X-Accel-Redirect` header and the same `Cache-Control` rules as the thumbnail.

- `404`: the map isn't visible to the reader, its `tiles_status` isn't `ready`, or `z`, `x` or `y` is out of range.

---

### `GET /api/campaigns/{campaign_id}/parties/{party_id}/trail`

Lists a party's trail, oldest stop first. Every stop shows its session and days on the road. The place (`marker_id`, `map_id`, `x`, `y`, `place`) is filled in only when the reader can see that map and marker, and is `null` otherwise. Requires campaign membership.

**Response `200`:** an array.

```json
[
  {
    "id": "uuid",
    "party_id": "uuid",
    "session_id": "uuid | null",
    "days_on_road": "integer | null",
    "jumped": false,
    "after_session_number": "integer | null",
    "marker_id": "uuid | null",
    "map_id": "uuid | null",
    "x": "number | null",
    "y": "number | null",
    "place": "string | null"
  }
]
```

- `404`: the party isn't in the campaign.

---

### `POST /api/campaigns/{campaign_id}/parties/{party_id}/trail`

Adds a stop to a party's trail, at a marker or at a point on a map. Requires GM role.

**Request body:**
```json
{
  "session_id": "uuid | null",
  "marker_id": "uuid | null",
  "map_id": "uuid | null",
  "x": "number | null",
  "y": "number | null",
  "days_on_road": "integer | null (0 or more)",
  "jumped": false
}
```

Send `marker_id`, or send `map_id` with `x` and `y`. A marker's map and position replace `map_id`, `x` and `y`.

**Response `201`:**
```json
{ "id": "uuid", "party_id": "uuid", "session_id": "uuid | null", "marker_id": "uuid | null", "map_id": "uuid | null", "x": "number | null", "y": "number | null", "days_on_road": "integer | null", "jumped": false }
```

- `404`: the party, marker or map isn't in the campaign.
- `422`: `"That session isn't in this campaign."`, `"A trail stop needs a marker, or a map and a position."`, or `"That marker isn't there."`

---

### `POST /api/campaigns/{campaign_id}/parties/{party_id}/trail/{stop_id}/move`

Moves a stop 1 place earlier or later among its session's stops. Requires GM role.

**Request body:**
```json
{ "direction": "earlier | later" }
```

**Response `200`:** an array of the ids of that session's stops, in their new order.

- `404`: the party isn't in the campaign, or the stop isn't on that party's trail.
- `422`: `"It's already the first stop of its session."` or `"It's already the last stop of its session."`

---

### `DELETE /api/campaigns/{campaign_id}/parties/{party_id}/trail/{stop_id}`

Removes a stop from a party's trail. Requires GM role.

**Response `204`:** no body.

- `404`: the party isn't in the campaign, or the stop isn't on that party's trail.

---

---

## Character sheets

Character sheets and stat blocks (#737). The design is `docs/design/lane11-build-contract.md` §3.8. Sheet routes are under `/api/campaigns/{campaign_id}`. Two definition routes sit under `/api`.

Every sheet route requires campaign membership (`require_campaign_member`). The sheet's own access rules then decide the rest:

- A GM can use everything. The player of a character can use that character's sheet. A creature's sheet is the GMs' alone.
- A sheet on a page the reader can't see, or a character still being started that isn't theirs, is a `404`: `"Wayside Table can't find that sheet."`
- A reader who may see a sheet but not change it gets `403`: `"You can't edit this sheet."`

An error is `{"detail": "..."}`. A `422` about values adds `"errors": [{"path": "string", "message": "string"}]`. A save made on an old version is a `409` with `{"detail": "...", "current": <sheet>}`. `<sheet>` is the sheet as the reader may read it.

### `GET /api/admin/sheet-definitions`

Lists every sheet definition on the instance (built in, from a pack, or generated), with its status, the pack it came from, how many sheets use it, and its fixtures' result. Newest version first within a system and kind. Requires admin role.

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "system_key": "string",
    "entity_kind": "character | creature",
    "version": 1,
    "status": "string",
    "source": "string",
    "name": "string",
    "pack": { "id": "uuid", "name": "string" },
    "sheets_count": 0,
    "fixtures": { "passed": 0, "failed": 0, "failures": [] }
  }
]
```

`pack` is `null` for a built-in definition.

---

### `GET /api/campaigns/{campaign_id}/sheet-definitions`

Returns which definitions the campaign's sheets are made with: its game system's, or the generic ones. Requires campaign membership.

**Response `200`:**
```json
{
  "character": "definition summary",
  "creature": "definition summary",
  "generic": false
}
```

A definition summary is `{ "id", "version", "status", "latest_version", "name", "licence", "digest", "system": { "id", "key", "short_name" } }`. `generic` is `true` when the campaign has no system of its own.

---

### `GET /api/campaigns/{campaign_id}/sheets/creations`

Lists the characters still being started that the reader may carry on: their own, or every one for a GM. A character left for 30 days isn't listed, and a daily task deletes it. Requires campaign membership.

**Response `200`:**
```json
[
  {
    "sheet_id": "uuid",
    "name": "string | null",
    "for_user_id": "uuid | null",
    "for_name": "string | null",
    "character_id": "uuid | null",
    "lore_entry_id": "uuid | null",
    "updated_at": "ISO 8601",
    "clears_at": "ISO 8601"
  }
]
```

Newest change first.

---

### `POST /api/campaigns/{campaign_id}/sheets/creations`

Starts a character. Its page is made when the character is finished. Requires campaign membership. A GM can start a character for someone else with `for_user_id`.

**Request body (all fields optional):**
```json
{
  "character_id": "uuid | null",
  "for_user_id": "uuid | null",
  "name": "string | null (up to 200)",
  "lore_entry_id": "uuid | null",
  "request_id": "uuid | null"
}
```

`character_id` starts the sheet for a character already in the campaign. `lore_entry_id` starts it on a character's page that has an empty sheet. `request_id` is the client's own id for this request: sent again after a lost answer, it carries on the character the first request started.

**Response `201`:** `{ "sheet": <sheet>, "steps": [{ "id", "label", "fields", "choose", "done", "blocking" }] }`. The status is `200` with the same body when the page already had a character being started, or the `request_id` had already started one, and the request carries that on.

- `403`: `"You aren't a member of this campaign."`, `"Only a GM can start a character for someone else."`, `"That character isn't theirs."`, or `"Only a GM or the character's player can start this character."`
- `404`: `"Character not found."` or `"Wayside Table can't find that page."`
- `409`: `"This page already has a sheet."`
- `422`: `"They aren't at this table."` or `"A character is started on a character's page."`

---

### `GET /api/campaigns/{campaign_id}/sheets/editable`

Lists the finished sheets the reader may edit that have a list taking a record of a given kind. It feeds the "Add to a sheet" menu on a rules result. Characters come first, then blocks, each by page title. A member with nothing to edit gets `[]`. Requires campaign membership.

**Query:** `kind` (string, up to 40 characters, optional).

**Response `200`:**
```json
[
  {
    "sheet_id": "uuid",
    "lore_entry_id": "uuid",
    "title": "string",
    "entity_kind": "character | creature",
    "mine": true,
    "fields": [{ "path": "string", "label": "string" }]
  }
]
```

---

### `GET /api/campaigns/{campaign_id}/sheets/{sheet_id}/creation`

Returns a character being started, in the shape `POST .../sheets/creations` answers with, so its page can reload. Requires campaign membership.

**Response `200`:** `{ "sheet": <sheet>, "steps": [...] }`

- `404`: `"Wayside Table can't find that sheet."`
- `409`: `"This character is already finished."`

---

### `PATCH /api/campaigns/{campaign_id}/sheets/{sheet_id}`

Autosave. Requires campaign membership, and the reader must be able to edit the sheet. It saves a new version of the sheet.

**Request body:** `expected_version` (required), and any of `resources_rev`, `data`, `entries` (`{add, update, remove}`), `overrides`, `visibility`, `locks`, `summary_hint` and `creation`. A `null` value clears. `resources_rev` is the one the lists were read with: without the current one, a list's table state (a use's `spent`) keeps the sheet's own.

**Response `200`:** the sheet. `409` with `current` when `expected_version` is stale; `422` with `errors`.

A sheet's answer has `level_held`: the path of the level when this reader may edit the sheet but not type its level, else `null`. A player types their own level only on a sheet filled in by hand; on one that was imported, converted or made step by step, a changed level in `data` or `overrides` is `403`: `"Only a GM can type a new level on this sheet. When a level is waiting, use Level up."` The same level sent again is fine. A GM is never held.

---

### `POST /api/campaigns/{campaign_id}/sheets/{sheet_id}/entries`

Adds 1 row from the game's content to a sheet. It takes no version, because an append can't overwrite anyone's edit, and it saves a new version of the sheet. Requires campaign membership, and the reader must be able to edit the sheet.

**Request body:**
```json
{
  "field": "string | null (up to 200)",
  "ref": { "entry_id": "uuid" },
  "name": "string | null (up to 200)",
  "fields": "object | null"
}
```

Without `field`, Wayside Table picks the sheet's list that takes this kind of content.

**Response `201`:** the sheet.

- `403`: `"You can't edit this sheet."`, or a lock message such as `"Level & XP are locked by the GM."`
- `404`: `"Wayside Table can't find that sheet."`
- `422`: `"That isn't in this campaign's rules."` or `"This sheet has nowhere to put that."`

---

### `GET /api/campaigns/{campaign_id}/sheets/{sheet_id}/options`

Lists the feats a level's step may take, each `eligible` or with the reason `why` it isn't (its level, its prerequisites, or already taken). Requires campaign membership, and the reader must be able to edit the sheet.

**Query (all optional):**

| Name | Meaning |
|---|---|
| `kind` | Only `feat` is supported. Up to 40 characters. |
| `category` | A feat category. Up to 60 characters. |
| `level` | The level to choose for, 1 to 30. |
| `step` | A step id from the level-up preview. Up to 60 characters. |
| `q` | A search term. Up to 200 characters. |
| `per_page` | 1 to 100, default 20. |
| `page` | 1 or more, default 1. |
| `sort` | A sort key. Up to 40 characters. |
| `all` | With `all=1` or any `f_*` filter, lists a page of every feat instead of the step's own list. |

**Response `200`:**
```json
{
  "results": [
    { "entry_id": "uuid", "name": "string", "kind": "string", "level": 1, "summary": "string", "fields": {}, "eligible": true, "why": "string" }
  ],
  "fits": "...",
  "fits_label": "string | null",
  "filters": [],
  "sorts": [],
  "total": 0,
  "page": 1,
  "per_page": 20
}
```

`fits`, `fits_label`, `filters`, `sorts`, `total`, `page` and `per_page` come with the widened list. `why` is present only when `eligible` is `false`.

- `403`: `"You can't edit this sheet."`
- `404`: `"Wayside Table can't find that sheet."`
- `422`: `"Only feats are chosen from the loaded content here."`

---

### `GET /api/campaigns/{campaign_id}/sheets/{sheet_id}/picker`

Lists the game content that fits one of the sheet's lists, for the picker. Without any `f_*` filter or `all`, it lists what belongs to this character. Requires campaign membership, and the reader must be able to edit the sheet.

**Query (all optional):** `q`, `kind` (up to 40), `field` (up to 200), `level_max` (number), `category` (up to 40), `ancestry_id` (uuid), `class_id` (uuid), `limit` (1 to 100, default 20), `per_page` (1 to 100, overrides `limit`), `page` (1 or more, default 1), `sort` (up to 40), `all` (boolean), and any `f_*` filter.

**Response `200`:**
```json
{
  "accepts": ["string"],
  "results": [
    {
      "entry_id": "uuid",
      "pack_id": "uuid",
      "name": "string",
      "kind": "string",
      "level": 1,
      "traits": [],
      "summary": "string",
      "fields": {},
      "source": { "pack_name": "string", "licence": {} }
    }
  ],
  "fits": "...",
  "fits_label": "string | null",
  "filters": [],
  "sorts": [],
  "total": 0,
  "page": 1,
  "per_page": 20
}
```

- `400`: the detail names a filter Wayside Table can't read.
- `403`: `"You can't edit this sheet."`
- `404`: `"Wayside Table can't find that sheet."`
- `422`: `"This sheet has no such list."` or `"This sheet doesn't take that."`

---

### `POST /api/campaigns/{campaign_id}/sheets/{sheet_id}/finish`

Finishes a character being started. It makes the character's page when there isn't one, links or creates the character, and makes the sheet active. Requires campaign membership, and the reader must be able to edit the sheet.

**Request body:**
```json
{ "expected_version": 1 }
```

**Response `200`:** the sheet, with `lore_entry_id` and `character_id` added.

- `403`: `"You can't edit this sheet."`
- `404`: `"Wayside Table can't find that sheet."`
- `409`: `"This character is already finished."`, `"That character has gone."`, or the stale-save answer: `"This sheet changed somewhere else since you opened it. Wayside Table didn't save over it."` with `current`.
- `422`: `"Some steps aren't finished yet: {names}."` with `errors` naming each step.

---

### `POST /api/campaigns/{campaign_id}/sheets/{sheet_id}/level-up/preview`

Shows the level's steps, what's chosen, and what changes. It changes nothing. Requires campaign membership. A GM can always level a character up. The character's player can once a level is waiting and nothing locks the level.

**Request body:**
```json
{
  "to_level": "integer | null (2 to 30)",
  "choices": { "<step id>": "value" },
  "hp": { "method": "string | null", "roll_id": "string | null" }
}
```

`to_level` defaults to the next level. `choices` holds up to 40 steps, keyed by step id. A value is a feat `{ "entry_id" }` or `{ "name" }`, a skill key, boost keys, or `{ "mode": "asi", "plus": { "<key>": 1 } }` or `{ "mode": "feat", ... }`.

**Response `200`:**
```json
{
  "from_level": 1,
  "to_level": 2,
  "steps": [{ "id": "string", "kind": "string", "label": "string", "options": [], "chosen": null, "done": false }],
  "changes": [{ "path": "string", "label": "string", "before": "string", "after": "string", "why": "string" }],
  "valid": false,
  "missing": ["step id"]
}
```

- `403`: `"You can't edit this sheet."`, `"Only a GM says when a character can level up."`, `"This character isn't ready to level up yet."`, or `"In this campaign the GM says when a character reaches a level."`
- `404`: `"Wayside Table can't find that sheet."`
- `409`: `"A character goes up one level at a time."`, `"Only a character levels up."`, `"This sheet has no levels."`, `"This character is at the last level there is."`, `"In this campaign a level is waiting when the XP reaches it."`, or `"Nobody plays this character yet."`

---

### `POST /api/campaigns/{campaign_id}/sheets/{sheet_id}/level-up/apply`

Takes the next level. Who may is as for the preview.

**Request body:** the preview's, plus `expected_version` (required).

**Response `200`:** the sheet, plus `milestone`: `{ "id", "title", "session_id", "session_title" }`, the campaign history entry for the level.

- `403`: as the preview, or a lock message.
- `409`: as the preview, or a stale `expected_version` (`{detail, current}`).
- `422`: `"Some steps aren't finished yet: {labels}."` or `"Some of that doesn't fit the sheet."`, with `errors`.

---

### `POST /api/campaigns/{campaign_id}/sheets/{sheet_id}/versions/{version_id}/restore`

Puts back an earlier version, as a new version. Requires the reader to be able to edit the sheet.

**Request body:** `{ "expected_version": 1 }`

What happened at the table since stays: damage, uses and spells cast. Who sees what goes back with the version, except that no field becomes less private than it is now. A player's restore keeps what the GM locked as it is.

**Response `200`:** the sheet.

- `403`: `"You can't edit this sheet."`, or the version is from a different version of the rules and the reader isn't a GM.
- `404`: `"That version isn't this sheet's."`
- `409`: a stale `expected_version` (`{detail, current}`), or the version is from before the sheet was converted to another game.

---

### `POST /api/campaigns/{campaign_id}/sheets/{sheet_id}/project`

Makes a new NPC page, for the GMs only, with a stat block copied from this character's sheet as it is now. Requires GM role.

**Request body:**
```json
{ "title": "string | null (up to 200)" }
```

The title defaults to the character's page title.

**Response `201`:**
```json
{ "lore_entry_id": "uuid", "sheet_id": "uuid", "skipped": ["path"] }
```

`skipped` lists block fields the character had a value for that didn't fit.

- `403`: `"Only a GM can make a block from a sheet."`
- `404`: `"Wayside Table can't find that sheet."`
- `422`: `"A block is made from a character's sheet."`

---

### `GET /api/campaigns/{campaign_id}/sheets/{sheet_id}/resources`

Returns a sheet's hot half (hit points, conditions, slots and tracks). The table polls it. Requires campaign membership.

**Query:** `since_rev` (integer, optional).

**Response `200`:**
```json
{
  "resources": {},
  "resources_rev": 0,
  "values": {},
  "derivations": {},
  "absent": [],
  "rows": {}
}
```

Hidden fields are left out for the reader. **Response `304`:** no body, when `since_rev` equals the sheet's current `resources_rev`.

- `404`: `"Wayside Table can't find that sheet."`

---

### `POST /api/campaigns/{campaign_id}/sheets/{sheet_id}/resources`

Changes hit points, conditions, slots and tracks at the table. It takes no version, and it raises `resources_rev`. Requires campaign membership. A GM and the character's player can use it.

**Request body:**
```json
{
  "ops": [
    {
      "path": "string (up to 200)",
      "op": "set | add | reset",
      "value": "any",
      "part": "current | temp | null",
      "row": "string | integer | null",
      "column": "string | null (up to 100)"
    }
  ]
}
```

`ops` holds 1 to 50 changes. `row` and `column` change 1 hot column of 1 row of a list, such as a spell's `expended`.

**Response `200`:** as for `GET .../resources`.

- `403`: `"You can't edit this sheet."`
- `404`: `"Wayside Table can't find that sheet."`
- `422`: `"Some of that doesn't fit the sheet."` with `errors`.

---

### `GET /api/campaigns/{campaign_id}/sheets/{sheet_id}/rests`

Lists the rests a sheet has, for the Rest dialog. Each says whether the sheet can take it now, why not, and what it would give back. The session start's rest isn't listed. Requires campaign membership. A GM and the character's player can use it.

**Response `200`:**
```json
[
  {
    "rest": "string",
    "label": "string",
    "hint": "string",
    "available": true,
    "why": "string | null",
    "changes": [{ "path": "string", "label": "string", "before": "any", "after": "any" }],
    "spend": { "path": "string", "label": "string", "left": 0, "die": 0, "each": 0, "into": "string" }
  }
]
```

`spend` is `null` unless the rest spends dice to heal. `changes` rows can also carry `max`, `note`, `none`, `unchanged` and `gone`.

- `403`: `"You can't edit this sheet."`
- `404`: `"Wayside Table can't find that sheet."`

---

### `POST /api/campaigns/{campaign_id}/sheets/{sheet_id}/roll`

Rolls a character generator's method on the server and keeps every die in the sheet's roll log. Rolling is for a character being started, or for the next level of an active character. Requires campaign membership, and the reader must be able to edit the sheet.

**Request body:**
```json
{
  "generator": "string",
  "method": "string | null (up to 60)",
  "step": "string | null (up to 60)",
  "level": "integer | null (1 to 30)"
}
```

**Response `200`:**
```json
{
  "roll": {
    "id": "string",
    "generator": "string",
    "method": "string",
    "kind": "string",
    "expr": "string",
    "resolved": "string",
    "results": [{ "dice": [{ "sides": 6, "value": 1, "dropped": false }], "total": 0 }],
    "at": "ISO 8601",
    "by": { "id": "uuid", "name": "string" }
  },
  "reroll_allowed": true
}
```

`step` and `level` are included in `roll` when sent.

- `403`: `"You can't edit this sheet."`
- `404`: `"Wayside Table can't find that sheet."`
- `409`: `"Dice are rolled when a character is started or levels up."`, `"This method allows one roll."`, `"This method allows one re-roll."`, `"This sheet has kept as many rolls as it can."`, or `"A character goes up one level at a time."`
- `422`: `"This sheet rolls nothing for that."`, `"That isn't one of its methods."`, `"{label} isn't rolled."`, `"That value can't be worked out yet."`, `"Those dice can't be rolled: {message}."`, or `"Nothing is rolled for that at this level."`

---

### `POST /api/campaigns/{campaign_id}/sheets/{sheet_id}/reveal/take-back`

Takes parts of a stat block back to the GMs, and takes down every live showing of the block. Requires GM role.

**Request body:**
```json
{ "groups": ["group id"] }
```

`groups` is optional. Without it, every shown group is taken back.

**Response `200`:**
```json
{ "shown_groups": ["group id"], "revoked": ["reveal id"] }
```

`shown_groups` lists the groups still shown, and `revoked` the live showings taken down.

- `403`: `"Only a GM can show the table."`
- `404`: `"Wayside Table can't find that sheet."`
- `422`: `"Some of that can't be shown."` with `errors`.

---

### `GET /api/sheet-definitions/{definition_id}`

Returns a definition document, for the browser's evaluator. Requires sign-in (`get_current_user`).

**Query:** `v` (the definition's `digest`, optional). The server ignores it. Send the digest from `definition.digest` so a built-in definition that was fixed in place has its own cache key.

**Response `200`:**
```json
{
  "id": "uuid",
  "system_key": "string",
  "entity_kind": "character | creature",
  "version": 1,
  "status": "string",
  "source": "string",
  "name": "string",
  "licence": {},
  "digest": "string",
  "definition": {}
}
```

The response carries `Cache-Control: private, max-age=31536000, immutable` and an `ETag` of the id and digest. **Response `304`:** when `If-None-Match` equals the `ETag`.

- `404`: `"Wayside Table can't find that sheet definition."`

---

---

## Stored files

The Files pages: Campaign → Settings → Files for a GM, and Admin → Files for an admin (#1181). A file is a page picture, a handout attachment, a map image, or a file on disk with no record (`source` is `page_picture`, `attachment`, `map` or `disk`).

A GM sees every file in their own campaign. An admin sees a list across campaigns with sizes and owners only. Opening or previewing another campaign's file is a separate, audited step (`POST /api/admin/files/{campaign_id}/{file_id}/open`). Nothing here is shown to players.

A file's `id` is a string such as `attachment:<uuid>`. File content leaves through `X-Accel-Redirect` with `Cache-Control: private, no-store`, and nothing has a public address.

### `GET /api/campaigns/{campaign_id}/stored-files`

Lists the files stored for a campaign. Requires GM role.

**Query (all optional):**

| Name | Values | Meaning |
|---|---|---|
| `source` | `page_picture`, `attachment`, `map`, `disk` | Only files from that source. |
| `content` | `image`, `pdf`, `text` | Only that kind of content. |
| `added_by` | uuid | Only files that person added. |
| `page` | uuid | Only files on that page. |
| `origin` | `downloaded`, `uploaded` | Whether the file was fetched from an address. |
| `unused` | boolean, default `false` | Only files nothing uses. |
| `handout` | boolean, default `false` | Only handout files. |
| `sort` | `size`, `date` (default `date`) | What to sort by. |
| `order` | `asc`, `desc` (default `desc`) | Sort direction. |

**Response `200`:**
```json
{
  "items": ["file"],
  "orphans": ["file"],
  "total_bytes": 0,
  "orphan_bytes": 0,
  "file_count": 0,
  "limit_bytes": null,
  "who_can_add": "editors | gm_only"
}
```

`items` are files in use, and `orphans` are files nothing uses. Both follow the filters. The totals cover everything the campaign has stored, whatever the filters. `limit_bytes` is `null` when the server has no limit; only a server add-on sets one.

A `file`:
```json
{
  "id": "string",
  "source": "page_picture | attachment | map | disk",
  "content": "image | pdf | text | ...",
  "bytes": 0,
  "added_by": { "id": "uuid", "name": "string" },
  "added_at": "ISO 8601 | null",
  "source_url": "string | null",
  "fetched_at": "ISO 8601 | null",
  "downloaded": false,
  "in_use": true,
  "reason": "string | null",
  "pages": "integer | null",
  "page": { "id": "uuid", "title": "string", "deleted": false },
  "is_handout": false,
  "map": { "id": "uuid", "name": "string" },
  "used_on": [{ "id": "uuid", "title": "string" }],
  "preview": { "kind": "image | text | pdf | icon" },
  "view_url": "/api/campaigns/{campaign_id}/stored-files/{id}/content"
}
```

`added_by`, `page` and `map` are `null` when there's none. `used_on` lists the pages and discussions that show or point at the file. `reason` is `not_in_text`, `page_deleted`, `map_deleted` (the map or its atlas is in the trash) or `no_record` for a file that isn't in use, and `null` otherwise. A file on a deleted page is still in use while another page or a discussion points at it. `preview` carries `thumbnail_url` for `image`, `text_url` for `text`, and `pages` for `pdf`.

---

### `GET /api/campaigns/{campaign_id}/stored-files/{file_id}`

Returns 1 file, with the lines of text in pages and discussions that point at it, so a GM can see what removing it would break. Requires GM role.

**Response `200`:** the file, as above, plus
```json
{ "excerpts": [{ "id": "uuid", "title": "string", "lines": ["string"] }] }
```
`id` and `title` are a page's or a discussion's. `lines` holds up to 3 lines of its text (300 characters each) that contain the file's address. It's empty for a file that isn't an attachment.

- `404`: `"Wayside Table can't find that. Check the link and try again."`

---

### `DELETE /api/campaigns/{campaign_id}/stored-files/{file_id}`

Removes a file. A file that something still uses isn't removed until `confirm=true`. The removal is written to the audit log. Requires GM role.

**Query:** `confirm` (boolean, default `false`).

**Response `204`:** no body.

- `404`: `"Wayside Table can't find that. Check the link and try again."`
- `409`: `{"detail": "Something still uses this file. Remove it anyway?", "excerpts": [...]}`. `excerpts` is as for the single file, and lists the pages and discussions that point at it.

---

### `GET /api/campaigns/{campaign_id}/stored-files/{file_id}/text-preview`

Returns the first lines of a plain-text file. Requires GM role.

**Response `200`:** `{ "lines": ["string"] }`, at most 8 lines and 800 characters in all.

- `404`: `"Not found"` (the file doesn't exist, isn't text, or can't be read).

---

### `GET /api/campaigns/{campaign_id}/stored-files/{file_id}/thumbnail`

Returns the thumbnail of a picture or map. The thumbnail is made on the first request and kept. Requires GM role.

**Response `200`:** an empty body with an `X-Accel-Redirect` header, and nginx serves the image.

- `404`: `"Not found"` (the file doesn't exist), or `"Wayside Table can't find that. Check the link and try again."` (the file has no thumbnail).

---

### `GET /api/admin/files`

Lists stored files across campaigns, by size. The list has no page title, preview or address to open a file at. Requires admin role.

**Query (all optional):** `campaign_id` (uuid), `unused` (boolean, default `false`), `downloaded` (boolean), `sort` (`size` or `date`, default `size`), `order` (`asc` or `desc`, default `desc`), `limit` (1 to 500, default 100), `offset` (0 or more, default 0).

**Response `200`:**
```json
{
  "items": [{ "id": "string", "campaign": { "id": "uuid", "name": "string" } }],
  "total": 0,
  "total_bytes": 0,
  "notice": "Opening or previewing another campaign's file is recorded in the audit log."
}
```

Each item has the basic fields of a file (`id`, `source`, `content`, `bytes`, `added_by`, `added_at`, `source_url`, `fetched_at`, `downloaded`, `in_use`, `reason`, `pages`) and `campaign`. `total` is the number of files after the filters. `total_bytes` covers the files of every campaign in scope, before `unused` and `downloaded` apply.

---

### `POST /api/admin/files/{campaign_id}/{file_id}/open`

Opens or previews another campaign's file. It writes the audit log, then returns short-lived addresses that only this admin can use. Requires admin role.

**Request body:**
```json
{ "mode": "preview | open" }
```

`mode` defaults to `preview`. `preview` gives the thumbnail and a text file's first lines. `open` also gives the full file.

**Response `200`:**
```json
{
  "audited": true,
  "notice": "string",
  "expires_in": 120,
  "mode": "preview | open",
  "content": "image | pdf | text | ...",
  "thumbnail_url": "string | null",
  "text_url": "string | null",
  "content_url": "string | null"
}
```

The addresses are under `/api/admin/files/opened/{token}`, and work for 120 seconds. `content_url` is set only for `open`.

- `404`: `"Not found"` (the file doesn't exist in that campaign).
- `503`: `"Wayside Table can't open the file right now. Try again in a few minutes."` (nothing is audited in that case).

---

### `GET /api/admin/files/opened/{token}`

Returns the full file an admin opened. Requires admin role, and the token must be the caller's and made with `mode` `open`.

**Response `200`:** an empty body with an `X-Accel-Redirect` header (or the file itself for a picture stored before #894).

- `404`: `"Wayside Table can't find that. Check the link and try again."` (the token is unknown, expired, another admin's, or was made with `preview`), or `"Not found"` (the file has gone).
- `503`: `"Wayside Table can't open the file right now. Try again in a few minutes."`

---

### `GET /api/admin/files/opened/{token}/text-preview`

Returns the first lines of the text file an admin opened. Requires admin role, and the token must be the caller's (either mode).

**Response `200`:** `{ "lines": ["string"] }`

- `404` and `503`: as for the full file, and `"Not found"` when the file isn't text.

---

### `GET /api/admin/files/opened/{token}/thumbnail`

Returns the thumbnail of the file an admin opened. Requires admin role, and the token must be the caller's (either mode).

**Response `200`:** an empty body with an `X-Accel-Redirect` header.

- `404` and `503`: as for the full file, and `"Wayside Table can't find that. Check the link and try again."` when the file has no thumbnail.

---

---

## Setup

First-run setup tracks the setup wizard's own progress. It writes no application setting: each step's own admin endpoint does that. An unfinished setup reminds an administrator and never blocks.

### `POST /api/setup/finish`

Marks setup finished. A skipped step doesn't stop it. Finishing again would move the date, so it's refused. The change is audited as `admin.setup.finished`.

**Auth:** `require_admin`.

**Response `200`:** `SetupState`.

**Errors:**
- `409`: `"This server is already set up. Finish anything you skipped in Admin."`

---

### `GET /api/setup/state`

Returns which setup steps are done, which were skipped, and whether setup is finished.

**Auth:** `require_admin`.

**Response `200`:** `SetupState`:
```json
{
  "done": ["you"],
  "skipped": ["ai"],
  "completed_at": "string | null",
  "steps": ["you", "backups", "key", "retention", "ai", "discord"]
}
```

`completed_at` is `null` until setup is finished, and the page offers the wizard only then. `skipped` draws the administrator's list of what's waiting. `steps` lists every step id.

---

### `POST /api/setup/steps/{step}`

Records one step's outcome. Recording a step again replaces its earlier outcome, so a skipped step leaves `skipped` when it's done later. The change is audited as `admin.setup.step_recorded`.

**Auth:** `require_admin`.

**Path:** `step` is one of `you`, `backups`, `key`, `retention`, `ai`, `discord`.

**Request body:**
```json
{ "outcome": "done | skipped" }
```

**Response `200`:** `SetupState`.

**Errors:**
- `400`: `"Unknown setup step: '<step>'"` or `"outcome must be 'done' or 'skipped', got '<outcome>'"`
- `409`: `"This server is already set up. Finish anything you skipped in Admin."` (once setup is finished, Admin records it instead)

---

---

## Admin

All admin endpoints require the `is_admin` flag to be set on the requesting user's account.

### `GET /api/admin/users`

Returns all registered users, the oldest account first.

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `admins_only` | boolean | No | Default `false`. When `true`, only the administrators |
| `limit` | integer | No | Only the first this many. Without it, all of them |

**Response `200`:** Array of `UserResponse` objects (includes `last_login_at`, `is_admin`).

---

### `PUT /api/admin/users/{user_id}/sign-in-address`

Gives someone who has lost their email a new sign-in address (#1148). Admin only, and needs a [recent code](#a-recent-code). It signs the person out everywhere, ends the restore links they were sent, emails the old address, and is written to the audit log.

**Request body:** `{"email": "..."}`. **Response `200`:** `UserResponse`, with `sign_in_email`.

**Errors:** `400` the address isn't complete, or it is your own account; `403` they own the server, or you don't and they are an administrator or can still use the identity provider; `404` unknown, or this server doesn't email codes; `409` another account signs in with the address.

---

### `PATCH /api/admin/users/{user_id}/admin`

Grants or revokes admin status for a user.

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `is_admin` | boolean | Yes | `true` to grant, `false` to revoke |

**Response `200`:** Updated `UserResponse`.

**Error responses:**
- `409`: Revoking would leave zero administrators (#835), or the target is
  the server's owner (D68): the owner can't stop being an administrator
  without first handing the server on, whether or not another administrator
  exists

---

### `GET /api/admin/users/{user_id}/details`

Returns a user's profile, campaign memberships, and attendance stats.

**Response `200`:**
```json
{
  "user": { "...UserResponse fields..." },
  "campaigns": [
    {
      "campaign_id": "uuid",
      "campaign_name": "string",
      "role": "gm | player",
      "joined_at": "datetime",
      "session_count": 10,
      "attended_count": 8
    }
  ]
}
```

---

### `GET /api/admin/recordings`

Every session with audio on disk (processing, ready, failed or in the trash),
admin only. Besides the status and trash fields, each row says when the nightly
retention sweep will trash the audio (#872):

| Field | Meaning |
|---|---|
| `audio_expires_at` | The instant the sweep's window catches this audio, from `retention.audio_expires_at` (the function `audio_window_catches` itself uses). `null` when the mode keeps audio for good, when it moves to the trash on approval, the session isn't approved and the instance sets no limit in days (D414), when it is already in the trash, in flight, has no audio, or its campaign is in the trash |
| `audio_retention_mode` | The campaign's effective mode (after the instance cap): `trash_after_approval`, `retain_days` or `retain_indefinitely` |
| `audio_retention_days` | The effective number of days (meaningful for `retain_days`) |
| `audio_retention_source` | Whose setting that is: `campaign` (its own), `instance` (it uses the instance's) or `cap` (its own was longer than the instance cap and was narrowed) |
| `content_approved` | Whether a GM has approved the session's summary |
| `session_number` | The session's number, or `null`. Admin names a session by it, never by its title |
| `can_process_again`, `can_write_summary` | Whether the two actions below would be accepted, from the row alone (#1396) |
| `audio_processing_error` | Why it failed, without anything people wrote and without names, as in `GET /api/admin/problems` |

---

### `GET /api/admin/campaigns`

Every campaign on the instance, regardless of the caller's membership. Campaign
visibility is scoped to membership everywhere else, so before this there was no
way for an operator to answer "what campaigns exist here and who runs them",
and a restored database that left the operator's own login with no memberships
made the instance look empty.

**Metadata only, deliberately:** the response says that a campaign exists and
who runs it, and carries no campaign content; no notes, summaries, wiki
entries, transcripts or descriptions. Admins don't open a campaign from here;
drill-through would be a separate decision, with an audit entry.

Whole unless `limit` is given, like `GET /api/admin/users`. Sorted by name, case-insensitively.
Archived campaigns are always included (archiving is a lifecycle state, not a
deletion); soft-deleted ones are excluded unless `include_deleted` is set.

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `include_deleted` | boolean | No | Default `false`. When `true`, soft-deleted campaigns are included, with `deleted_at` populated |
| `limit` | integer | No | Only the first this many. Without it, all of them |

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "name": "string",
    "game_system": "string | null",
    "owner": { "id": "uuid", "display_name": "string" },
    "gms": [{ "id": "uuid", "display_name": "string" }],
    "gm_count": 1,
    "member_count": 5,
    "session_count": 12,
    "has_guild": true,
    "has_notification_channel": true,
    "discord_delivery_failing": false,
    "delivery_failing_since": "datetime | null",
    "owner_last_seen_at": "datetime | null",
    "uses_own_ai": false,
    "retention_overrides": { "audio_retention_mode": "retain_days", "audio_retention_days": 90 },
    "is_archived": false,
    "created_at": "datetime",
    "deleted_at": null,
    "purge_at": null
  }
]
```

| Field | Notes |
|-------|-------|
| `owner` | The campaign's owner (#644): the account accountable for it, who may be a player rather than a GM |
| `gms` | Members holding the `gm` role, in join order. `gm_count > 1` is the co-GM shape worth spotting; `0` is allowed since #644 |
| `session_count` | Every session in the campaign, canceled ones included |
| `has_guild` / `has_notification_channel` | Booleans, not IDs: this answers "is it wired up", not "to what" |
| `discord_delivery_failing` | `true` only when the bot's last delivery report was `state: "failing"`. A campaign nothing has been tried against yet reads `false`; untested isn't the same as failing |
| `delivery_failing_since` | The failing status blob's own timestamp; `null` unless `discord_delivery_failing` is `true` |
| `owner_last_seen_at` | The owner's `users.last_login_at`; `null` if they have never signed in |
| `uses_own_ai` | `true` when a `campaign_ai_settings` row gives this campaign its own LLM or ASR endpoint, independent of whether `allow_campaign_ai_overrides` makes that endpoint effective |
| `retention_overrides` | Only the per-campaign retention fields that are actually set (`audio_retention_mode`, `audio_retention_days`, `transcript_retention_mode`, `transcript_retention_months`). `{}` means the campaign inherits the instance defaults |
| `deleted_at` | Always present; `null` unless `include_deleted` surfaced a trashed campaign |
| `purge_at` | Always present; when a campaign in the trash goes for good (`deleted_at` plus the trash's days, from `retention.trash_purge_at`, the purge's own arithmetic); `null` unless the campaign is in the trash (#872) |

**Error responses:**
- `403`: Caller isn't an admin

---

### `GET /api/admin/campaigns/{campaign_id}/members`

A campaign's members, metadata only, for the "hand it on" picker (IS-397). Not
the campaign's own member list: no content, no private notes, only who
belongs to it.

**Response `200`:**
```json
[
  { "user_id": "uuid", "display_name": "string", "role": "gm | player", "joined_at": "datetime" }
]
```

**Error responses:**
- `403`: Caller isn't an admin
- `404`: No such campaign

---

### `PUT /api/admin/campaigns/{campaign_id}/owner`

Recovery for a campaign whose owner has disappeared (#644): hands ownership to
another member without an offer. The target must already be a member, so this
never gives a campaign to someone outside its group. Any open ownership offer is
canceled, both the previous and new owner are notified (`campaign_handed_on`),
and the change is written to the audit log (`campaign.owner.reassigned`).
Reaches trashed campaigns too.

**Request body:** `{ "user_id": "uuid" }`

**Response `200`:**
```json
{ "campaign_id": "uuid", "owner_id": "uuid", "previous_owner_id": "uuid" }
```

**Error responses:**
- `400`: The target isn't a member of the campaign
- `403`: Caller isn't an admin
- `404`: No such campaign

API only; there is no admin UI control for it yet.

---

### The server's own owner (D68, IS-397)

Exactly one account (or none) may be the server's owner; narrower than being
an administrator: an owner can't be demoted, deleted, or delete their own
account without first handing the server on. See `docs/OPERATIONS.md`'s admin
section for what a self-hoster does when the owner has vanished.

#### `GET /api/admin/server-owner`

**Response `200`:**
```json
{
  "owner_id": "uuid | null",
  "owner_name": "string | null",
  "open_offer": {
    "id": "uuid",
    "from_user_id": "uuid",
    "to_user_id": "uuid",
    "created_at": "datetime",
    "expires_at": "datetime"
  }
}
```
`open_offer` is `null` when there is none, or once a stale one is resolved as
expired by this read.

#### `POST /api/admin/server-owner/offers`

Offer the server to another administrator. Owner only.

**Request body:** `{ "to_user_id": "uuid" }`

**Response `201`:** the offer, in the same shape as `open_offer` above.

**Error responses:**
- `400`: The target isn't an administrator, or is the caller
- `403`: Caller isn't the server's owner
- `409`: An offer is already pending

#### `DELETE /api/admin/server-owner/offers/{offer_id}`

The owner withdraws the pending offer.

**Response `204`.**

**Error responses:**
- `403`: Caller isn't the server's owner
- `404`: No pending offer with that id

#### `POST /api/admin/server-owner/offers/{offer_id}/accept`

The recipient accepts. `is_server_owner` moves in the same transaction.

**Response `200`:** the accepting `UserResponse`.

**Error responses:**
- `404`: No pending offer for the caller with that id
- `409`: The offer expired, the caller is no longer an administrator, or the
  offer was made by someone who no longer owns the server

#### `POST /api/admin/server-owner/offers/{offer_id}/decline`

The recipient declines. The owner is unchanged.

**Response `204`.**

---

### `GET|PUT /api/admin/settings/about`

About this server (ADMIN-15, IS-389): the front door's identity and the
administrator's own words above the standard privacy text.

**`PUT` request body:**
```json
{
  "server_name": "string",
  "operator_name": "string",
  "contact": "an email address, or a link",
  "blurb": "string",
  "privacy_words": "string",
  "terms_url": "string",
  "privacy_url": "string",
  "show_numbers": true
}
```
`terms_url` and `privacy_url` are complete `http://` or `https://` addresses, or
empty. Anything else answers `400`. `contact` is filed into `contact_email` unless it contains `://`, in which case
it goes into `contact_url` instead; the drawing has one field; storage keeps
the two apart. An empty string clears both.

**Response `200`** (both verbs):
```json
{
  "server_name": "string",
  "operator_name": "string",
  "contact_email": "string",
  "contact_url": "string",
  "blurb": "string",
  "privacy_words": "string",
  "terms_url": "string",
  "privacy_url": "string",
  "show_numbers": true
}
```
Every field defaults to empty (or `true` for `show_numbers`) on a fresh server.
Saving resets the public front door's cached numbers, so a changed
`show_numbers` takes effect immediately rather than after the cache's minute-
long TTL. Audited as `admin.about.updated`.

---

### `GET /api/admin/settings/import-limit`

The largest export file `POST /api/campaigns/import` takes (#991 part 2, D273, IS-486), and the range it may be set within. Administrators only.

**Response `200`:** `{ "mb": 1024, "min_mb": 100, "max_mb": 4096, "default_mb": 1024 }`

`mb` is megabytes. It is 1024 (1 GB) until it is set.

---

### `PUT /api/admin/settings/import-limit`

**Request body:** `{ "mb": 2048 }` (a whole number)

**Response `200`:** the same shape as the `GET`, with the number that was stored. One outside 100 to 4096 is stored as the nearer end, not refused, so read `mb` back.

**Error responses:**
- `403`: not an administrator
- `422`: `mb` is missing or not a whole number

The backend is the only place the limit is enforced; the frontend image's nginx sets no body limit on the import route. A reverse proxy in front of the stack has a limit of its own to raise: see `docs/OPERATIONS.md`.

Audited as `admin.settings.import_limit.updated`, with the stored `mb`.

---

### `GET /api/admin/settings/member-search-scope`

Who a GM's member search can find (D56, IS-382); the radio cards' current
setting. The getter has existed since #855; this is its first admin-facing
read (lane 9 page 4a).

**Response `200`:** `{ "scope": "anyone" | "played_with" }`

---

### `PUT /api/admin/settings/member-search-scope`

Who a GM's member search can find (D56, IS-382).

**Request body:** `{ "scope": "anyone" | "played_with" }`

**Response `200`:** `{ "scope": "anyone" | "played_with" }`

**Error responses:**
- `400`: Unknown scope value

Audited as `admin.member_search_scope.updated`.

---

### `GET /api/admin/overview`

Everything Admin's index shows a status line for, in one request (§2.1 of the
lane 9 design); cheap reads only, plus the bot's own status, which is cached
for 60 seconds behind a 2-second timeout so the index never waits on a dead
bot.

**Response `200`:**
```json
{
  "user_count": 12,
  "admin_count": 2,
  "owner_name": "string | null",
  "campaign_count": 5,
  "campaign_failing_count": 1,
  "recordings_on_disk": 3,
  "recordings_failed": 1,
  "problem_count": 1,
  "last_backup_status": "success | failed | pending | null",
  "last_backup_at": "datetime | null",
  "pack_count": 4,
  "pack_failed_count": 0,
  "pack_importing_count": 0,
  "open_notices": 2,
  "asr_configured": true,
  "llm_configured": true,
  "ai_gap_counts": { "moderate": 1 },
  "usage_runs_this_month": 40,
  "email_configured": true,
  "email_from_address": "string | null",
  "any_secret_unreadable": false,
  "ai_queue_backed_up": false,
  "audit_total": 812,
  "skipped_setup_steps": [ { "step": "backups", "section": "backup" } ],
  "bot_reachable": true,
  "bot_key_ok": true,
  "sign_ups_paused": false
}
```
`bot_reachable`/`bot_key_ok` are `null` when no bot URL is configured at all;
distinct from `false`, which means one is set and didn't answer (or answered
with the wrong key) within the timeout.

---

### `GET /api/admin/audit-log`

Newest first, paginated. The total matching count (ignoring `limit`/`offset`)
comes back in the `X-Total-Count` response header.

**Query parameters:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `event` | string | Prefix-match on the event name, e.g. `admin.role` |
| `actor_id` | uuid | Exact match on who performed the action |
| `campaign_id` | uuid | Exact match on the scoped campaign |
| `actor` | string | Case-insensitive contains-match on the actor's current name (AD-134) |
| `campaign` | string | Case-insensitive contains-match on the campaign's current name |
| `category` | string | One of `accounts`, `ai`, `content`, `retention_and_backup`, `settings`; omit for "Anything" |
| `since` / `until` | datetime | Inclusive bounds on `created_at` |
| `limit` | integer | Default 200, max 1000. Under 1 is a `422` |
| `offset` | integer | Rows to skip. Under 0 is a `422` |

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "created_at": "datetime",
    "actor_id": "uuid | null",
    "actor_name": "string",
    "event": "string",
    "description": "string",
    "context": {},
    "campaign_id": "uuid | null",
    "campaign_name": "string | null",
    "target_type": "string | null",
    "target_id": "string | null",
    "target_label": "string | null"
  }
]
```
`actor_name` is `"The system"` when `actor_id` is null, `"Deleted user"` when
it is set but no longer resolves (`actor_id` isn't a foreign key, on purpose;
a hard-deleted account must not break the log), and otherwise the actor's
current display name. `target_label` resolves the same way when `target_type`
is `"user"` or `"campaign"`; `null` for any other target type or an
unresolvable id. Both are resolved per page: two queries regardless of how
many rows are on it, not stored.

**Error responses:**
- `403`: Caller isn't an admin

---

### `GET /api/admin/settings/notifications`

Returns current notification settings. The SMTP password is never returned.

**Response `200`:**
```json
{
  "smtp": {
    "host": "string",
    "port": 587,
    "username": "string",
    "from_address": "string",
    "use_tls": true,
    "configured": false,
    "password_set": false
  },
  "sign_in_codes_an_hour": 200,
  "can_change_smtp": true
}
```

`sign_in_codes_an_hour` is `null` on a server that doesn't sign people in with emailed codes. On one that does, `can_change_smtp` is `false` for everyone but the server's owner, because codes go through the mail server.

---

### `PUT /api/admin/settings/notifications`

Updates notification settings. A blank SMTP password keeps the stored one while `host` is unchanged, and removes it when `host` is a different server.

**Request body:**
```json
{
  "smtp": {
    "host": "string",
    "port": 587,
    "username": "string",
    "password": "string",
    "from_address": "string",
    "use_tls": true
  },
  "sign_in_codes_an_hour": 200
}
```

`sign_in_codes_an_hour` is optional, from 10 to 10,000. Left out, it doesn't change.

**Response `200`:** Updated `NotificationSettingsResponse`.

**Errors:** `403` with `can_change_smtp` false, when `smtp` differs from what is saved. The owner needs a [recent code](#a-recent-code) for that.

---

### `POST /api/admin/settings/notifications/test-email`

Sends a test email to the current admin's email address, inline (A10, D147). An
absent body tests the stored config. A body tests exactly what is typed in the
form, saved or not:

```json
{
  "host": "string",
  "port": 587,
  "username": "string",
  "password": "string",
  "from_address": "string",
  "use_tls": true
}
```

The stored password is only reused when `host` is unchanged from what is
stored; with a different host, a blank `password` sends **no password at
all** rather than falling back to the stored one; the send is still
attempted, keyless, the way a self-hosted relay with no auth in front of it
actually is. The response then carries an extra
`"detail": "No key was sent — type it to test this address."`, whether the
send succeeds or fails.

**Response `200`:** `{ "sent": true, "error": null }`, or
`{ "sent": false, "error": "<reason, including the SMTP server's own reply>" }`:
either with `"detail"` added when a stored password was withheld.

**Error responses:**
- `400`: Admin has no email address, or (with no body) SMTP isn't configured

---

### `GET /api/admin/settings/bot`

Returns the bot and AI settings. Secrets are never returned, only presence flags.

**Response `200`:**
```json
{
  "bot_url": "string",
  "whisper_endpoint_url": "string",
  "whisper_api_key_set": false,
  "whisper_configured": false,
  "llm_endpoint_url": "string",
  "llm_api_key_set": false,
  "llm_model": "string",
  "llm_context_tokens": 32768,
  "llm_configured": false,
  "llm_provider": "",
  "llm_provider_resolved": "string",
  "llm_provider_choices": ["string"],
  "asr_provider": "",
  "asr_provider_resolved": "string",
  "asr_provider_choices": ["string"],
  "asr_model": "string",
  "api_key_configured": false,
  "vad_trim_enabled": true,
  "vad_min_silence_ms": 2000,
  "vad_noise_floor_db": -45,
  "allow_campaign_ai_overrides": false,
  "ask_daily_limit": 20,
  "summarisation_mode": "beats | prose",
  "lore_pipeline_mode": "multi_pass | single_pass"
}
```

`llm_context_tokens` is the size in effect, which may have been worked out from
the model's name. Send it back only when someone changed it: sending it stores
it, and a later change of model no longer works it out again.

---

### `PUT /api/admin/settings/bot`

Updates the bot and AI settings. Every field is optional, and one that is not
sent is kept. Everything is checked before anything is stored, so a refusal
changes nothing.

**Request body:**
```json
{
  "bot_url": "string",
  "whisper_endpoint_url": "string",
  "whisper_api_key": "string",
  "clear_whisper_key": false,
  "llm_endpoint_url": "string",
  "llm_api_key": "string",
  "clear_llm_key": false,
  "llm_model": "string",
  "llm_context_tokens": 0,
  "llm_provider": "string",
  "asr_provider": "string",
  "asr_model": "string",
  "vad_trim_enabled": true,
  "vad_min_silence_ms": 2000,
  "vad_noise_floor_db": -45,
  "allow_campaign_ai_overrides": false,
  "ask_daily_limit": 20,
  "summarisation_mode": "beats | prose",
  "lore_pipeline_mode": "multi_pass | single_pass"
}
```

What a blank means depends on the field:

- An endpoint address or a model sent blank is cleared.
- A blank `bot_url` keeps the stored one.
- A blank provider keeps the stored one, and `"auto"` goes back to detecting it from the address.
- A blank key keeps the stored one while its address is still the same service (scheme, host and port). With an address for another service, the stored key is removed. `clear_whisper_key` and `clear_llm_key` remove a key without changing the address.
- `llm_context_tokens` of `0` means "work it out from the model".

`vad_min_silence_ms` is 100 to 60000, and `vad_noise_floor_db` is -60 to -10.
`ask_daily_limit` is 0 (no limit) to 1000: how many `/ask` questions each person may ask in a day.

There is no `bot_token` field (D139): the bot signs in with its own
environment, never with anything Admin stores. `GET
/api/admin/settings/bot/identity` is how Admin proves the bot is actually
signed in; see below.

**Response `200`:** Updated `BotSettingsResponse`.

**Errors:**
- `400`: an address the URL policy refuses, a provider or mode that doesn't exist, or a number outside its range. The message says which.

---

### `POST /api/admin/settings/bot/regenerate-key`

Generates a new bot API key. The key is returned once in this response only; subsequent `GET /api/admin/settings/bot` calls only confirm whether a key is configured.

**Response `200`:** `{ "api_key": "hex-string" }`

---

### `GET /api/admin/settings/bot/identity`

Whether the bot is actually signed in to Discord (IS-394), not only answering
HTTP. `GET /api/admin/settings/bot/ping` only proves the bot's unauthenticated
`/health` responds: it says nothing about whether *this server's* key still
works or whether the bot ever logged in to Discord. This calls through to the
bot's own authenticated internal `/identity` route (`X-Bot-Key`, 5 s timeout);
`/api/bot/*` and `BOT_CONTRACT_VERSION` are untouched.

**Response `200`:**
```json
{
  "reachable": true,
  "key_ok": true,
  "discord": "ready | disabled | starting",
  "user": "string | null",
  "guild_count": "integer | null",
  "detail": "string | null"
}
```

- Unreachable or timed out: `{"reachable": false, "key_ok": null, "detail": "The bot didn't answer."}`
- The bot answered `401` (it doesn't hold this server's key): `{"reachable": true, "key_ok": false, "detail": "The bot answered but does not have this server's key."}`
- The bot answered `404` (an older bot with no `/identity` route): `{"reachable": true, "key_ok": null, "detail": "This bot is older than the server."}`

A successful check (`key_ok: true, discord: "ready"`) settles first-run setup's
"Discord" step (D139/A2); there is no token any more, so this is what settling
reads instead.

---

### `POST /api/admin/settings/llm/test`

Probes an LLM and reports what it can and can't do (#358, #484). An absent
body probes the stored config, as before. A body probes exactly what is typed
in the form, saved or not (A10, D147):

```json
{
  "endpoint_url": "string",
  "provider": "string",
  "model": "string",
  "api_key": "string"
}
```

The URL policy applies to `endpoint_url` the same way it does on
`PUT /api/admin/settings/bot`: to the address as it is written. Where its host
name leads isn't checked, since an administrator's address is often a name for
a machine on the local network. The stored key is only reused when
`endpoint_url` is unchanged from what is stored; with a different address, a
blank `api_key` sends **no key at all** rather than falling back to the stored
one; the probe still runs, keyless, since that is what a self-hosted Ollama
or llama.cpp server usually is. The response then carries an extra
`"detail": "No key was sent — type it to test this address."`, on success and
on failure alike, so a GM testing a fresh address is told why rather than
being refused the test outright.

**Response `200`:** `{ "ok": true, "response": "string", "elapsed_ms": integer, "provider": "string", "provider_pinned": boolean, "gaps": [...], "detail": "string" }` (the last field only present when a stored key was withheld), or the same shape with `"error"` in place of `"response"`/`"elapsed_ms"` on failure.

---

### `POST /api/admin/settings/whisper/test`

Sends a 1-second silent clip through an ASR adapter (#128, #488). Same shape
and rules as `POST /api/admin/settings/llm/test` above: an absent body probes
the stored config, a body probes what is typed, and a different typed address
withholds the stored key the same way (probed keyless, with the same `detail`
note).

**Response `200`:** the probe's own shape (`ok`, and either a transcript or an
`error`) plus `provider`, `gaps`, and `detail` when a stored key was withheld.

---

### `GET /api/admin/ai/queue`

What is running against each configured AI endpoint right now, and what is
waiting behind it (#356). Reads Redis only: it never contacts a provider, so it
still answers when a provider is what has gone wrong.

**Response `200`:**
```json
[
  {
    "kind": "asr | llm",
    "provider": "string",
    "host": "string",
    "limit": 1,
    "in_use": 1,
    "waiting": 3,
    "estimated_wait_seconds": 1800,
    "last_finished_at": "2026-09-26T10:00:00Z",
    "verdict": "free | busy | stuck"
  }
]
```

`limit` is null for a provider that declares no cap of its own (Anthropic,
OpenAI), where rate limiting is the provider's own and a 429 is backed off
rather than pre-empted. An empty list means nothing has run against any provider
recently, not that the queue is empty. `last_finished_at` is null until a lease
against that endpoint has been released at least once. `verdict` is computed
server-side (ADMIN-14, §3.2): `free` when nothing is in use or waiting,
`stuck` when something is in use or waiting *and* something has finished
before, more than 40 minutes ago, and `busy` otherwise, including a provider
that has never yet finished anything, so a first-ever request in flight is
never reported stuck for lack of history. See docs/OPERATIONS.md → "AI
Concurrency Caps".

**Error responses:**
- `503`: Redis is unreachable, so the queue can't be described

---

### `GET /api/admin/backup/config`

Returns the current database backup configuration.

**Response `200`:**
```json
{
  "enabled": true,
  "destination_path": "string",
  "retention_count": 5,
  "backup_root": "/app/backups",
  "remote": "string",
  "credentials_set": false,
  "include_audio": false,
  "include_media": true,
  "rclone_available": true
}
```

`include_media` (#795, IS-396, A6) defaults to `true`, unlike `include_audio`;
see `settings_service.get_backup_config` for why the two defaults differ.

**`remote` is write-only for its credentials (#795), the same pattern as the
per-campaign AI keys.** If the configured remote carries an inline connection
string (`:s3,access_key_id=…,secret_access_key=…:bucket`, or a named remote
with a parameter block), only the parameter block comes back redacted; see
`redact_remote`. `credentials_set` is `true` only when the remote actually had
a parameter block to redact; a named remote with no inline parameters (its
credentials live in rclone's own config) reports `false` even though a remote
*is* configured.

---

### `PUT /api/admin/backup/config`

Updates the database backup configuration. `remote`, `include_audio` and
`include_media` are **additive and optional** (#414, #795): an older client
that omits them leaves whatever is stored unchanged rather than clearing it.

**`remote` write-only round-trip (#795):**
- Omitted (`null`): keep the stored value.
- Sent back exactly as `GET` returned it (the redacted form); keep the stored
  value, credentials included. This is what a normal form save does when the
  admin never touched the field.
- The redacted form with only the folder after `<redacted>:` changed; keep the
  stored credentials and use the new folder (#1604). The redacted form with
  anything else changed is a `400`.
- `""`: clear it.
- Anything else: validated (`validate_remote`'s shape rules) and stored as
  typed.

**Request body:**
```json
{
  "enabled": true,
  "destination_path": "string",
  "retention_count": 5,
  "remote": "string | null",
  "include_audio": true,
  "include_media": true
}
```

**Response `200`:** Same shape as the `GET`, including the redacted `remote`
and `credentials_set`.

The audit log entry for this endpoint (`admin.settings.backup.updated`) never
carries the remote's value, redacted or not, only whether it changed or was
cleared (`remote_changed`, `remote_cleared`).

**Error responses:**
- `400`: Invalid `destination_path` or `remote`

---

### `GET /api/admin/backup/logs`

The 20 most recent backup log entries, newest first.

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "started_at": "datetime",
    "completed_at": "datetime | null",
    "status": "pending | success | failed",
    "size_bytes": 123456,
    "destination": "string | null",
    "remote_destination": "string | null",
    "audio_archive_path": "string | null",
    "media_archive_path": "string | null",
    "error_message": "string | null"
  }
]
```

| Field | Notes |
|-------|-------|
| `destination` | The dump's local path on this server, or `null` for a failed run, or a shipped backup recorded before #753 |
| `remote_destination` | Where it was shipped, already redacted. Not a path |
| `audio_archive_path` | Where the audio snapshot landed, if this run made one (#795, IS-396). `null` when `include_audio` was off, or for a row from before this column existed |
| `media_archive_path` | Where the uploaded-media snapshot landed, if this run made one (#795, IS-396, A6). `null` when `include_media` was off, or for a row from before this column existed |

---

### `POST /api/admin/backup/run`

Immediately queues a backup run, bypassing the schedule check.

**Response `202`:** `{ "detail": "Backup queued." }`

---

### `POST /api/admin/backup/verify`

Reads back the newest successful backup (or one by id) with `pg_restore`, and
the audio archive beside it if there is one. The dump is listed, then unpacked
to nowhere from start to end, so one that was cut short is found; that can take
up to four minutes on a large database. Read-only: this doesn't restore.

**Request body (optional):** `{ "log_id": "uuid | null" }`: `null`/omitted
means the newest successful backup.

**Response `200`:**
```json
{
  "verified": true,
  "path": "string | null",
  "size_bytes": 123456,
  "entries": 42,
  "taken_at": "datetime | null",
  "detail": "string | null",
  "audio_archive_path": "string | null",
  "audio_archive_size_bytes": 654321,
  "audio_archive_files": 12,
  "audio_archive_detail": "string | null",
  "media_archive_path": "string | null",
  "media_archive_size_bytes": 654321,
  "media_archive_files": 12,
  "media_archive_detail": "string | null"
}
```

`path` is only populated when `verified: true`. `detail` is always a single
sentence explaining a `false`, never `pg_restore`'s raw stderr or the
archive's real filesystem path.

**The audio and media archive fields are each independent of the dump's own,
and of each other (#795, IS-396, A6):** a row can have a fine dump and a
missing archive, or vice versa, for either side. All four fields on a side are
`null` when there is nothing to find for it; the common case for audio, since
`include_audio` is off by default, which isn't itself an error.
`audio_archive_path` is read from the row's own column when present; a row
from before that column existed has it derived from the dump's own name
instead (`questboard_audio_<timestamp>.tar.gz`), and a dump not named on that
scheme (a manual backup) resolves to nothing rather than guessing.
`media_archive_path` is read from its own column the same way, but is never
derived; a media snapshot didn't exist before that column did, so there is
no older naming scheme to reverse-engineer.

Every admin route requires `require_admin`: the signed-in user must be an admin. Without one, the answer is `401` (`"Sign in to Wayside Table to continue."`), or `403` `{"detail": "Only an admin can do this."}` for a user who isn't an admin. These two errors aren't repeated below.

### `GET /api/admin/ai/capabilities`

Describes the configured speech-to-text (ASR) and language model (LLM) providers and the gaps they leave.

**Auth:** `require_admin`.

**Response `200`:**
```json
{
  "asr": { "configured": true, "provider": "string | null", "gaps": [] },
  "llm": { "configured": true, "provider": "string | null", "model": "string | null", "gaps": [] },
  "gaps": []
}
```

`asr` and `llm` carry more provider detail than shown. The top-level `gaps` merges both sides' gaps, worst severity first. An unconfigured side comes back with `configured: false` and a reason, never an error.

---

### `GET /api/admin/ai/preflight`

Returns the result of the last preflight.

**Auth:** `require_admin`.

**Response `200`:** the result as `POST /api/admin/ai/preflight` returns it, or `{"ran_at": null}` when no preflight has run.

---

### `POST /api/admin/ai/preflight`

Measures the configured providers, classifies the deployment, stores the result and returns it.

**Auth:** `require_admin`. No request body.

The request makes outbound calls and runs until the measurement finishes, bounded by the AI timeouts.

**Response `200`:**
```json
{
  "ran_at": "datetime",
  "profile": "string",
  "profile_label": "string",
  "timeout_profile": "string",
  "tokens_per_second": "number | null",
  "asr": { "configured": true, "provider": "string | null", "capabilities": {}, "health": null },
  "llm": { "configured": true, "provider": "string | null", "model": "string | null", "context_tokens": "number | null", "summarisation_chunks": "number | null", "probe": null },
  "expected_session": { "hours": 0, "speakers": 0, "asr_seconds": "number | null", "llm_seconds": "number | null", "total_seconds": "number | null", "complete": true, "llm_basis": "string", "asr_basis": "string" },
  "gaps": [],
  "timeouts": {
    "configured_profile": "string",
    "effective_profile": "string",
    "llm_seconds": 0,
    "prose_seconds": 0,
    "asr_seconds": 0,
    "task_soft_time_limit_seconds": 0
  },
  "bands": { "cpu_max_tokens_per_second": 0, "modest_max_tokens_per_second": 0 }
}
```

`asr.health` and `llm.probe` hold the measurements and `expected_session` carries a few more keys than shown. A provider that is unconfigured or doesn't answer is recorded in the result, not returned as an error.

---

### `GET /api/admin/ai/usage`

Returns what the AI pipeline used, per session, per campaign and per month.

**Auth:** `require_admin`.

**Query:** `days` (integer, 1 to 730, default 30).

**Response `200`:** `{sessions, campaigns, months, pricing_as_of, days}`. Dollar figures are list-rate estimates, dated by `pricing_as_of`. A self-hosted provider has no cost: its `est_cost_usd` is `null` and `compute_seconds` carries the figure. An instance with nothing processed gets empty lists.

- `422`: `days` is outside 1 to 730 (FastAPI's validation body).

---

### `GET /api/admin/ai/usage/campaigns/{campaign_id}`

Returns one campaign's AI runs and totals, in the shape of the instance-wide report.

**Auth:** `require_admin`.

**Path:** `campaign_id` (UUID).

**Query:** `days` (integer, 1 to 730, default 30).

**Response `200`:** `{campaign_id, name, days, sessions, campaigns, months, pricing_as_of}`. A campaign with no usage gets empty lists.

- `404`: `"Wayside Table can't find that campaign. Check the link and try again."`
- `422`: `days` is outside 1 to 730.

---

### `GET /api/admin/foundry-worlds`

Lists every paired Foundry world, with whether an admin trusts it for fetches from a private address. Worlds of campaigns in the trash are left out.

**Auth:** `require_admin`.

**Response `200`:**
```json
{
  "worlds": [
    {
      "id": "uuid",
      "world_title": "string",
      "campaign_name": "string",
      "origin": "string",
      "host": "string | null",
      "trusted": false
    }
  ]
}
```

Ordered by campaign name, then world title. `host` is the host the world was paired from. `trusted` is true only while the world still has the origin the admin approved.

---

### `PUT /api/admin/foundry-worlds/{world_id}/local-trust`

Trusts a paired world, or stops trusting it, so that Wayside Table fetches its portraits from a private address.

**Auth:** `require_admin`.

**Path:** `world_id` (UUID).

**Request body:**
```json
{ "trusted": true, "origin": "string | null" }
```

To trust a world, send `trusted: true` and the `origin` the admin was shown. Trust applies only if the world still has exactly that origin. `trusted: false` withdraws trust and ignores `origin`. Either change is written to the audit log.

**Response `200`:** the world, as in `GET /api/admin/foundry-worlds`.

- `404`: `"Wayside Table can't find that world. Reload the list."`
- `409`: `"That world was paired again, so its address has changed. Look at the list again before trusting it."`
- `422`: `"Say which https address you're trusting."` (`origin` is missing or isn't a valid https origin)

---

### `POST /api/admin/sessions/{session_id}/audio/reprocess`

Queues a session's recording to be processed again, for a campaign the admin needn't be a GM of. It takes a session that worked, one that failed (which goes on from its transcript if it got that far), and one that is stuck: nothing has moved for 2 hours. The campaign's GMs are told, and it is in the audit log.

**Auth:** `require_admin`. No request body.

**Path:** `session_id` (UUID).

The rules are the GM route's (`reprocess_service`). The transcript and summary it produces are saved as new versions, and the retention clock doesn't restart.

**Response `202`:** `{"detail": "Audio processing re-queued."}`

- `404`: `"Wayside Table can't find that session. Check the link and try again."`
- `409`: the reason the session can't be processed again, one of:
  - `"There is no recording to transcribe again."`
  - `"The recording has been deleted, so it can't be transcribed again."`
  - `"The recording is in the trash. Restore it from the trash to transcribe it again."`
  - `"This recording is already being processed."`
  - `"This session is approved. Withdraw the approval first."`
  - `"A recording from one microphone can't be transcribed again. Name its voices again to write a new summary."`
  - `"The transcript is in the trash. Restore it from the trash first."`
  - `"The recording's files can't be found, so it can't be transcribed again."`

---

### `POST /api/admin/sessions/{session_id}/audio/stop`

Stops processing a recording that is stuck. The recording is kept, the session becomes `failed`, and it can be processed again. If a worker had it after all, it saves nothing more. The campaign's GMs are told.

**Auth:** `require_admin`. No request body.

**Response `200`:** `{"detail": "Processing stopped."}`

- `404`: as above
- `409`: `"This recording isn't stuck, so there is nothing to stop."`

---

### `POST /api/admin/sessions/{session_id}/summary/rewrite`

Writes a session's summary again from its transcript. The current one is kept as a version a GM can restore. The campaign's GMs are told.

**Auth:** `require_admin`. No request body.

**Response `202`:** `{"detail": "New summary queued."}`

- `404`: as above
- `409`: why it can't: it is being processed, it is approved, its transcript is in the trash, it has no transcript or no summary, or its recording is gone

---

### `POST /api/admin/sessions/{session_id}/wiki-suggestions`

Suggests wiki updates from a session again, by the rules of `POST /api/sessions/{session_id}/lore-proposals/generate`. The campaign's GMs are told.

**Auth:** `require_admin`. No request body.

**Response `202`:** `{"detail": "Wiki suggestions queued."}`

---

### `GET /api/admin/problems`

What failed in the last 30 days, or is stuck, in every campaign that isn't in the trash, newest first (#1396). One is left out once the job has worked. It carries no titles and nothing people wrote.

**Auth:** `require_admin`.

| Field | Meaning |
|---|---|
| `kind` | `recording`, `summary`, `wiki_suggestions`, `wiki_draft`, `prep`, `map`, `story`, `titles` or `recap_email` |
| `stuck` | Nothing has moved for 2 hours. Otherwise it failed |
| `campaign_id`, `campaign_name`, `owner_name` | Whose it is |
| `session_id`, `session_number` | The session it is about, or `null` |
| `reason` | A sentence, or `null` when nothing more is known. An error that isn't a sentence reads "The server's log says why." |
| `since` | When it failed, or last moved |
| `actions` | What an administrator can do: `stop`, `process`, `summary`, `wiki_suggestions` |
| `summary_only`, `replaces` | For `process`: only the summary is left to write; there is an older one that is kept as a version |
| `for_gm` | What only a GM can do: `upload` the picture again, or `retry` |

---

### `POST /api/admin/sessions/{session_id}/audio/restore`

Takes a session's audio out of the trash and puts it back in the state it was in: `ready` if it was transcribed, `failed` if it wasn't, and no status at all for an in-person recording nobody finished.

**Auth:** `require_admin`. No request body.

**Path:** `session_id` (UUID).

It clears the trashed time, who trashed it and the deletion warning. It doesn't change the campaign's window: `returns_to_bin` is `true` when the next nightly sweep will put the audio back in the trash, and `detail` then says so.

**Response `200`:** `{"detail": "The audio is out of the trash.", "returns_to_bin": false}`

- `404`: `"Wayside Table can't find that session. Check the link and try again."`
- `409`: `"Wayside Table restores only audio that's in the trash. This session's audio is {status}."`
- `409`: `"This recording's files are gone from the server, or were partly deleted, so there is nothing whole to restore."`

---

### `GET /api/admin/settings/audio-retention`

Returns how many days trashed audio stays in the trash before it is deleted for good.

**Auth:** `require_admin`.

**Response `200`:** `{"days": 7}`

---

### `PUT /api/admin/settings/audio-retention`

Sets how many days trashed audio stays in the trash.

**Auth:** `require_admin`.

**Request body:** `{"days": 7}` (integer, at most 36500). A value under 7 is saved as 7, the shortest the nightly clean-up waits.

**Response `200`:** `{"days": 7}`, the value saved. The change is written to the audit log.

---

### `GET /api/admin/settings/lore-pipeline`

Returns the pipeline mode that makes wiki suggestions.

**Auth:** `require_admin`.

**Response `200`:** `{"mode": "multi_pass | single_pass"}`

---

### `PUT /api/admin/settings/lore-pipeline`

Sets the pipeline mode that makes wiki suggestions.

**Auth:** `require_admin`.

**Request body:** `{"mode": "multi_pass | single_pass"}`

**Response `200`:** `{"mode": "multi_pass | single_pass"}`. The change is written to the audit log.

- `400`: `"The mode must be “multi_pass” or “single_pass”."`

---

### `GET /api/admin/settings/retention`

Returns the instance's default retention policy for audio and transcripts, and the cap above it.

**Auth:** `require_admin`.

**Response `200`:**
```json
{
  "audio_mode": "trash_after_approval | retain_days | retain_indefinitely",
  "audio_days": 30,
  "transcript_mode": "retain_indefinitely | retain_months",
  "transcript_months": 12,
  "max_audio_mode": "string | null",
  "max_audio_days": "integer | null",
  "max_transcript_mode": "string | null",
  "max_transcript_months": "integer | null"
}
```

The `max_` fields are the cap. They are `null` until an admin sets one.

---

### `PUT /api/admin/settings/retention`

Sets the instance's default retention policy and, optionally, the cap above it.

**Auth:** `require_admin`.

**Request body:**
```json
{
  "audio_mode": "trash_after_approval | retain_days | retain_indefinitely",
  "audio_days": 30,
  "transcript_mode": "retain_indefinitely | retain_months",
  "transcript_months": 12,
  "max_audio_mode": "string | null",
  "max_audio_days": "integer | null",
  "max_transcript_mode": "string | null",
  "max_transcript_months": "integer | null"
}
```

The first four fields are required. The four `max_` fields are optional: leaving them out keeps the cap as it is. A cap is a mode plus its number, so `max_audio_days` needs `max_audio_mode` and `max_transcript_months` needs `max_transcript_mode`. A day or month count under 1 is saved as 1. Days are at most 36500 and months at most 1200; more is refused. Wayside Table checks both halves before it saves either. The change is written to the audit log and marks the "what is kept" setup step done.

**Response `200`:** the saved policy, as in `GET /api/admin/settings/retention`.

- `422`: the reason it was refused, as `{"detail": "..."}`:
  - `"Invalid audio_retention_mode: '{mode}'"`, `"Invalid max audio retention mode: '{mode}'"`, `"Invalid transcript_retention_mode: '{mode}'"` or `"Invalid max transcript retention mode: '{mode}'"`
  - `"A cap is a mode and a number: send the capping mode alongside the number of days."` (or `"...months."`)
  - `"A cap of retain_days needs a day count of at least 1."` (or `"A cap of retain_months needs a month count of at least 1."`)
  - `"A default that keeps recordings {policy} is longer than this instance's cap, which keeps them {cap}. Lower the default, or raise the cap."` (or `"...keeps transcripts..."`)

---

### `GET /api/admin/settings/retention/preview`

Lists the campaigns a proposed default or cap would newly affect, before it is saved.

**Auth:** `require_admin`.

**Query (all optional):** `audio_mode` (string), `audio_days` (integer, 1 to 36500), `transcript_mode` (string), `transcript_months` (integer, 1 to 1200), `max_audio_mode` (string), `max_audio_days` (integer, 1 to 36500), `max_transcript_mode` (string), `max_transcript_months` (integer, 1 to 1200). A field left out keeps what is stored for that field.

Wayside Table works out each campaign's setting under the stored defaults and cap and under the proposed ones, runs the retention sweep's selection on both, and lists a campaign only when the proposed ones catch a session the stored ones don't. Campaigns in the trash are skipped.

**Response `200`:**
```json
[
  {
    "campaign_id": "uuid",
    "name": "string",
    "owner_name": "string | null",
    "owner_last_seen_at": "datetime | null",
    "audio_sessions": 0,
    "transcript_sessions": 0
  }
]
```

Sorted by `name`. `audio_sessions` and `transcript_sessions` count the sessions newly caught.

- `422`: a count is under 1 (FastAPI's validation body), a mode doesn't exist, or a mode that counts days or months has no number.

---

### `GET /api/admin/settings/sign-ups`

Whether new accounts are paused (#1152).

**Auth:** `require_admin`. **Response `200`:** `{ "paused": false }`

---

### `PUT /api/admin/settings/sign-ups`

Pauses new accounts, or takes them again. While they are paused, only a campaign's invite link, or the server's own `INVITE_CODE`, lets someone make one. Existing accounts are never affected.

**Auth:** `require_admin`. **Request and response `200`:** `{ "paused": true }`. Audited as `admin.sign_ups.updated`.

---

### `GET /api/admin/server-load`

How full the server is now (#1152). A part that can't be measured is left out, and so is `games` when `MAX_RECORDINGS_AT_ONCE` is 0.

**Auth:** `require_admin`.

**Response `200`:**
```json
{
  "alert_at_percent": 70,
  "rows": [
    { "resource": "disk", "percent": 72, "used": 193273528320, "total": 268435456000 }
  ]
}
```

| `resource` | `used` of `total` |
|---|---|
| `disk` | bytes, on the fullest of the disks that hold the media, the recordings and the backups |
| `memory` | bytes, of the whole machine |
| `processor` | cores, averaged over the last 15 minutes |
| `connections` | connections to the database |
| `games` | games the bot is recording, of `MAX_RECORDINGS_AT_ONCE` |
| `waiting` | minutes the oldest recording has waited to be transcribed, of 60 |

`alert_at_percent` is `ALERT_AT_PERCENT`; `0` means nobody is told.

---

### `GET /api/admin/workers`

Whether the server's two workers are running (#1877). It takes up to 8 seconds when one isn't. Both are `null` when the workers couldn't be asked.

**Auth:** `require_admin`.

**Response `200`:**

```json
{"everyday": true, "recordings": true}
```

---

### `GET /api/admin/settings/secrets-health`

Reports which encrypted settings Wayside Table can read.

**Auth:** `require_admin`.

It never re-encrypts or changes data. It tells "never configured" apart from "configured but can't be decrypted", for example after a restore onto a host with a different `SECRET_KEY`.

**Response `200`:**
```json
{
  "encrypted": 0,
  "plaintext": 0,
  "undecryptable": 0,
  "needs_attention": false,
  "campaign_keys_total": 0,
  "campaign_keys_undecryptable": 0
}
```

The `encrypted`, `plaintext` and `undecryptable` fields come from the audit of the stored encrypted settings. `campaign_keys_*` count the campaigns' own provider keys.

---

### `GET /api/admin/settings/summarisation`

Returns the summarisation mode and what each mode does.

**Auth:** `require_admin`.

**Response `200`:** `{"mode": "beats | prose", "description": "string"}`. In `beats` mode Wayside Table extracts structured events, checks each against the transcript and writes the summary only from those that pass. In `prose` mode the transcript goes straight to prose and nothing is checked.

---

### `PUT /api/admin/settings/summarisation`

Sets the summarisation mode.

**Auth:** `require_admin`.

**Request body:** `{"mode": "beats | prose"}`

Choosing `prose` is logged as a warning, because summaries stop being checked against the transcript.

**Response `200`:** `{"mode": "beats | prose"}`. The change is written to the audit log.

- `400`: `"The mode must be “beats” or “prose”."`

---


---

## Content packs

Imported rules and bestiary reference material. Wayside Table ships no game
content of its own; see **docs/CONTENT-PACKS.md** for the file formats, the
affirmation, and what export withholds.

Three audiences: any authenticated user may search and read; administrators own
instance-scope packs and may disable, enable or remove **any** pack including a
campaign's; GMs own their own campaign's packs. Campaign-scoped routes answer
`404` for a pack that isn't in that campaign (including an instance pack)
because the pack genuinely isn't there.

### `GET /api/content-packs/affirmation`

The affirmation an importer must agree to, and the hash the server records.
Served from one place so what the client shows is provably what the server
stores the hash of.

**Response `200`:**
```json
{
  "version": "2026-12",
  "text": "I confirm that I am allowed to load this content into Wayside Table, …",
  "text_sha256": "…"
}
```

---

### `GET /api/content-packs/formats`

The formats this instance can read, in detection order.

**Response `200`:**
```json
[
  { "id": "questboard", "name": "Wayside Table pack", "extensions": [".qbpack", ".json", ".csv"] },
  { "id": "foundry", "name": "Foundry VTT", "extensions": [".json", ".zip"] },
  { "id": "fivetools", "name": "5etools homebrew (JSON)", "extensions": [".json"] },
  { "id": "orcbrew", "name": "Dungeon Master's Vault homebrew (.orcbrew)", "extensions": [".orcbrew"] }
]
```

The list grows as adapter lanes land; read it rather than hard-coding it.

---

### `GET /api/content-packs`

List packs. Read-only: importing and removing live on the scoped routes below.

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `scope` | `instance` \| `campaign` | No | Default `instance` |
| `campaign_id` | uuid | No | Required with `scope=campaign` unless the caller is an admin; membership is checked |

**Response `200`:** Array of `ContentPack` objects:
```json
[
  {
    "id": "uuid",
    "scope": "instance | campaign",
    "campaign_id": "uuid | null",
    "system_id": "uuid",
    "system_key": "dnd5e",
    "key": "emberhollow-bestiary",
    "name": "Emberhollow Bestiary",
    "version": "1.0",
    "publisher": "string | null",
    "description": "string | null",
    "language": "en",
    "format": "questboard",
    "source": { "filename": "emberhollow.qbpack", "sha256": "…", "bytes": 20481 },
    "licence": { "id": "cc-by-4.0", "name": "…", "url": "…", "notice": "…", "redistributable": true },
    "record_licences": [ { "id": "ogl-1.0a", "name": "…", "notice": "…" } ],
    "counts": { "records": 142, "by_kind": { "creature": 120, "spell": 22 }, "warnings": 3 },
    "status": "importing | active | failed | disabled",
    "status_detail": "string | null",
    "pending_update": { "state": "reading | failed", "version": "1.1", "at": "datetime", "detail": "string | null" },
    "default_visibility": "members | gm",
    "affirmation": { "version": "2026-12", "accepted_at": "datetime", "user_id": "uuid", "text_sha256": "…" },
    "imported_by": "uuid | null",
    "imported_at": "datetime",
    "created_at": "datetime",
    "updated_at": "datetime",
    "disabled_at": "datetime | null",
    "disabled_by": "uuid | null"
  }
]
```

`record_licences` holds the licenses that records carry themselves, each once,
where they differ from the pack's own. `pending_update` is `null` unless a newer
file for a pack already in use is being read or failed to load; the pack itself
is unchanged by either.

Only an admin, or a GM of the pack's campaign, gets `status_detail`,
`pending_update.detail`, `imported_by`, `disabled_by`, `affirmation` and the
address in `source.url`. For everyone else they are empty.

**Error responses:**
- `400`: `scope=campaign` with no `campaign_id`, from a non-admin
- `403`: Caller isn't a member of `campaign_id`

---

### `GET /api/game-systems/{system_key}/reference`

Search the reference content visible to the caller for one game system.

Considers active instance packs for that system, plus the campaign's own active
packs when `campaign_id` is given and the caller is a member. Records with
`visibility: "gm"` are returned only to that campaign's GM. Ordered by the
[search order](#search-order) on the record's name (the record called exactly
that, then a name that starts with the query, then a name with a word that
starts with it) then full-text rank, then name; where a campaign pack and an
instance pack define the same kind and slug, both are returned adjacently with
the campaign's first, at the better of their two tiers. A record is matched by
the start of its name, the start of a word in its name, or full-text search of
the rest. The order is applied before `limit`.

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `q` | string | No | Free text, ≤ 200 chars. Omitted returns entries in name order |
| `kind` | string | No | One of the record kinds |
| `level_min` / `level_max` | number | No | Inclusive. Entries with no level are excluded when either is set |
| `campaign_id` | uuid | No | Adds that campaign's packs. Membership is checked |
| `limit` | integer | No | Default 20, max 100 |

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "kind": "creature",
    "slug": "gloomfen-warden",
    "name": "Gloomfen Warden",
    "level": 4.0,
    "traits": ["aberration", "bog"],
    "summary": "A patient fen-dweller that drowns what it catches.",
    "visibility": "members",
    "has_stats": true,
    "source": {
      "pack_id": "uuid",
      "pack_name": "Emberhollow Bestiary",
      "publisher": "string | null",
      "licence": { "…": "…" },
      "scope": "instance | campaign"
    }
  }
]
```

An unknown `system_key` returns `[]`, not a 404: the answer to "what PF2e
content is there for a system this instance doesn't have" is "none".

**Error responses:**
- `403`: Caller isn't a member of `campaign_id`

---

### `GET /api/game-systems/{system_key}/reference/kinds`

The kinds of record the caller can browse for one game system, with counts
(#1240). Same visibility as the search above: active instance packs, plus the
campaign's own active packs when `campaign_id` is given and the caller is a
member; `visibility: "gm"` records are counted only for that campaign's GM.
One grouped query.

**Query parameters:** `campaign_id` (uuid, optional; membership is checked) and
`pack_id` (uuid, optional; restricts the counts to that pack, while `packs`
below still lists every visible pack).

**Response `200`:** kinds with a count of 0 are omitted, and kinds come in the
system's order: spells, creatures, feats, equipment, actions, conditions,
ancestries, heritages, backgrounds, classes, hazards, rules, other. `label` is
the plural name to show (`dnd5e` calls `ancestry` "Species"). `gm_only` and
`gm_only_total` count the GM-only records within the counts, and are always `0`
for a caller who isn't that campaign's GM. `packs` are the visible active packs
with at least one visible record for the system, by name.
```json
{
  "kinds": [
    { "kind": "spell", "label": "Spells", "count": 1486, "gm_only": 0 }
  ],
  "packs": [
    { "id": "uuid", "name": "Emberhollow Bestiary", "scope": "instance | campaign" }
  ],
  "gm_only_total": 0
}
```

An unknown `system_key` returns empty lists. **Error responses:** `403` when the
caller isn't a member of `campaign_id`.

---

### `GET /api/game-systems/{system_key}/reference/page`

One numbered page of the reference content (#1240), for browsing a kind.

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `kind` | string | No | One of the record kinds |
| `q` | string | No | Free text, ≤ 200 chars |
| `level_min` / `level_max` | number | No | Inclusive |
| `campaign_id` | uuid | No | Adds that campaign's packs. Membership is checked |
| `pack_id` | uuid | No | Only records of that pack |
| `page` | integer | No | From 1 (default 1) |
| `per_page` | integer | No | 1 to 100 (default 50) |

Without `q` the list is A–Z and every page is reachable, however long the kind
is; `total` is the full count and `capped` is `false`. With `q` it is the ranked
search, of which only the best 500 matches are reachable: `total` is
`min(matches, 500)` and `capped` is `true` when there were more. A page past the
end returns `items: []` and the true `total`. `level_range` is the lowest and
highest `level` among the visible records of `kind` (and `pack_id`), ignoring
`q` and the level filter; both are `null` when no `kind` is given or the kind has
no levels.

**Response `200`:** `items` have the shape of the search route's results.
```json
{
  "total": 1486,
  "page": 1,
  "per_page": 50,
  "capped": false,
  "level_range": { "min": 0, "max": 9 },
  "items": [ { "id": "uuid", "kind": "spell", "…": "…" } ]
}
```

**Error responses:** `403` when the caller isn't a member of `campaign_id`;
`422` for `page` < 1 or `per_page` outside 1 to 100.

---

### `GET /api/reference/{entry_id}`

One full record: `body_md`, `stats`, the per-record `licence` (falling back to
the pack's) and its `source`. `extra`, what the source file said that Wayside Table
does not show, is empty for anyone who may not read the pack's GM-only records,
and they get no `path` in `source_ref`.

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `campaign_id` | uuid | No | Supplies GM context for a `gm`-visibility record in an instance pack |

**Response `200`:**
```json
{
  "id": "uuid", "kind": "creature", "slug": "gloomfen-warden", "name": "Gloomfen Warden",
  "level": 4.0, "traits": ["aberration", "bog"],
  "summary": "A patient fen-dweller that drowns what it catches.",
  "body_md": "The warden waits under the reeds…",
  "stats": { "system": "dnd5e", "schema_version": 1, "values": { "armor_class": 15 } },
  "extra": {}, "visibility": "members",
  "source_ref": { "format": "questboard", "id": "gloomfen-warden", "path": "records.jsonl" },
  "licence": { "…": "…" },
  "source": { "pack_id": "uuid", "pack_name": "…", "publisher": null, "licence": {}, "scope": "instance" }
}
```

**Error responses:**
- `404`: No such entry, its pack isn't active, or the caller may not see it.
  Deliberately not `403`: a GM-only record must not be discoverable by the
  difference between two status codes

---

### `POST /api/admin/content-packs`

Import an instance-scope pack. **Admin only.**

Accepts either a **multipart** upload or a **JSON** body carrying a URL.

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `file` | file | one of | The pack. ≤ 50 MiB |
| `url` | string | one of | Fetched server-side: `http`/`https`, ≤ 3 redirects each re-checked, 30 s, ≤ 50 MiB, content type JSON/zip/octet-stream, private and loopback addresses refused |
| `affirmed` | boolean | Yes | Must be `true` |
| `affirmation_version` | string | Yes | Must equal the current version |
| `system_key` | string | No | Overrides the pack's own `system_key`. Required when the pack doesn't declare one |
| `format` | string | No | Overrides format detection |
| `default_visibility` | `members` \| `gm` | No | Default `members` for instance scope |

**Response `201`:**
```json
{
  "pack": { "…ContentPack fields…" },
  "warnings": ["Hollow King: 'Armor Class' must be at most 40; its numbers were kept as data only"],
  "mode": "sync | queued"
}
```

`mode: "queued"` means the pack exceeded 2 MiB and went to a worker: the pack
row exists with `status: "importing"` and its real `key`, and no records are
written yet. Poll `GET /api/admin/content-packs/{id}`. When the file replaces a
pack already in use, the pack keeps its `status`, records and details until the
new file has been read, and `pending_update` says how that is going.

A record with the same `kind` and `slug` as before keeps its id. A disabled pack
stays disabled.

**Error responses:**
- `400`: Neither a file nor a URL; unreadable file; unknown format or system key; the URL was refused
- `403`: Caller isn't an admin
- `413`: The upload is larger than 50 MiB
- `422`: Missing or stale affirmation. `detail` is the message, as everywhere
  else; the wording to agree to is beside it under `affirmation`:
  ```json
  {
    "detail": "The affirmation has changed since this page was loaded. Read it again and confirm.",
    "affirmation": { "version": "2026-12", "text": "I confirm that I am allowed to load…" }
  }
  ```

---

### `GET /api/admin/content-packs/{pack_id}`

One pack of any scope, including `status` and `status_detail` while it imports.
**Admin only.**

**Response `200`:** A `ContentPack` object.

---

### `DELETE /api/admin/content-packs/{pack_id}`

Remove a pack of **any** scope, and every record in it. **Admin only.**

**Response `204`:** No content.

---

### `POST /api/admin/content-packs/{pack_id}/disable`

Take a pack of **any** scope out of every search result and record fetch,
without deleting it. **Admin only.**

**Request body:**
```json
{ "reason": "Notice received from the rightsholder." }
```

**Response `200`:** The `ContentPack`, with `status: "disabled"`, the reason in
`status_detail`, and `disabled_at` / `disabled_by` set. The pack's sheet
definitions are no longer offered for new characters.

---

### `POST /api/admin/content-packs/{pack_id}/enable`

Put a disabled pack back into search results. **Admin only.**

**Response `200`:** The `ContentPack`, with `status: "active"`. Its sheet
definitions are offered again.

**Error responses:**
- `409`: The pack isn't disabled: it's already on, still importing, or never loaded

---

### `GET /api/admin/content-packs/{pack_id}/export`

Export a pack of any scope as a native `.qbpack`. **Admin only.**

Records are included only when their own license, or the manifest license of a
`questboard`-format pack, says `redistributable: true`; everything else is
listed in the archive's `manifest.json` under `withheld` with a reason.

**Response `200`:** `application/zip` with
`Content-Disposition: attachment; filename="<key>.qbpack"` and an
`X-Content-Pack-Withheld` header giving the withheld count.

---

### `GET /api/admin/content-packs/starters`

Starter packs an administrator may fetch: packs built by a repo script from a
source whose license permits redistribution and published as release assets.
Nothing is bundled in the image. **Admin only.**

**Response `200`:** Array of `{key, name, system_key, licence, url, description}`.
Empty until a release publishes them.

---

### `POST /api/admin/content-packs/starters/{starter_key}`

Fetch and import a starter pack. The affirmation is still required: the
administrator affirms the starter's license terms. **Admin only.**

**Response `201`:** As `POST /api/admin/content-packs`.

**Error responses:**
- `404`: No starter pack with that key

---

### `POST /api/campaigns/{campaign_id}/content-packs`

Import a pack visible only in this campaign. **GM only.**

Same fields as `POST /api/admin/content-packs`, except `default_visibility`
defaults to `gm`, and a bundled `system.json` is ignored with a warning
(adding a game system is an administrator's action).

**Response `201`:** As `POST /api/admin/content-packs`.

**Error responses:** as `POST /api/admin/content-packs`, and:
- `400`: An administrator disabled the pack with this key, so it can't be replaced

---

### `GET /api/campaigns/{campaign_id}/content-packs/{pack_id}`

One of this campaign's packs, including `status` while it imports. **GM only.**

**Response `200`:** A `ContentPack` object.

**Error responses:**
- `404`: The pack isn't a campaign pack of this campaign

---

### `DELETE /api/campaigns/{campaign_id}/content-packs/{pack_id}`

Remove one of this campaign's packs, and every record in it. **GM only.**

**Response `204`:** No content.

**Error responses:**
- `409`: An administrator disabled the pack

---

### `GET /api/campaigns/{campaign_id}/content-packs/{pack_id}/export`

Export one of this campaign's packs as a native `.qbpack`. **GM only.**
Withholding works exactly as for the admin export.

**Response `200`:** `application/zip`.

**Error responses:**
- `409`: An administrator disabled the pack

### `GET /api/admin/content-packs/{pack_id}/browse/filters`

Returns the filters and sorts of 1 kind in 1 pack, with counts, as `GET /api/game-systems/{system_key}/reference/filters` does, but for any pack whatever its status. Requires admin role.

**Query:** `kind` (string, required, up to 40 characters), `q` (up to 200 characters), `level_min` and `level_max` (numbers), and any `f_<key>` filter the kind declares.

**Response `200`:**
```json
{
  "filters": [
    {
      "key": "string",
      "label": "string",
      "type": "range | choice | multi | flag",
      "unit": "string | null",
      "replaces": "string | null",
      "choices": [{ "value": "string", "label": "string", "count": 0 }],
      "range": { "min": 0.0, "max": 0.0 },
      "count": 0
    }
  ],
  "sorts": [{ "key": "string", "label": "string" }]
}
```

`choices` is set for `choice` and `multi` filters, `range` for `range` filters, and `count` for `flag` filters. The others are `null`. A choice's count leaves out its own filter.

- `400`: a filter or sort Wayside Table can't apply, such as `"No such filter: {key}"`, `"No such sort: {key}"`, `"The {key} filter needs a range like 1..5, 3.. or ..5."`, `"The {key} filter needs numbers, like 1..5, 3.. or ..5."`, or `"The {key} filter takes 1, to show only those."`
- `404`: `"Wayside Table can't find that content pack. Check the link and try again."`

---

### `GET /api/admin/content-packs/{pack_id}/browse/kinds`

Returns the kinds of record in 1 pack, with counts. It includes GM-only records and works for a pack of any status. Requires admin role.

**Response `200`:**
```json
{
  "kinds": [{ "kind": "spell", "label": "Spells", "count": 1486, "gm_only": 0 }],
  "packs": [{ "id": "uuid", "name": "string", "scope": "instance | campaign" }],
  "gm_only_total": 0
}
```

`packs` has only this pack. Kinds with no records are left out.

- `404`: `"Wayside Table can't find that content pack. Check the link and try again."`

---

### `GET /api/admin/content-packs/{pack_id}/browse/page`

Returns 1 numbered page of 1 pack, as `GET /api/game-systems/{system_key}/reference/page` does, for a pack of any status. Requires admin role.

**Query (all optional):** `q` (up to 200 characters), `kind` (up to 40), `level_min` and `level_max` (numbers), `sort` (up to 40), `page` (1 or more, default 1), `per_page` (1 to 100, default 50), and any `f_<key>` filter.

**Response `200`:** as for `GET /api/game-systems/{system_key}/reference/page`.

- `400`: as for the filters route.
- `404`: `"Wayside Table can't find that content pack. Check the link and try again."`
- `422`: `page` or `per_page` out of range.

---

### `GET /api/admin/content-packs/{pack_id}/browse/{entry_id}`

Returns 1 full record of 1 pack, whatever the pack's status. Requires admin role.

**Response `200`:** the record, as for `GET /api/reference/{entry_id}`.

- `404`: `"Wayside Table can't find that content pack. Check the link and try again."` or `"Wayside Table can't find that reference entry. Check the link and try again."`

---

### `GET /api/game-systems/{system_key}/reference/filters`

Returns the game system's own filters and sorts for 1 kind, with counts. It takes the same query and `f_<key>` filters as `.../reference/page`. A choice's count leaves out its own filter. A filter that no visible record can fill is left out. Requires sign-in (`get_current_user`).

**Query:** `kind` (string, required, up to 40 characters), `q` (up to 200 characters), `level_min` and `level_max` (numbers), `campaign_id` (uuid, adds that campaign's packs), `pack_id` (uuid, only records of that pack), and any `f_<key>` filter the kind declares. A flag filter takes `1`, a range filter takes `1..5`, `3..` or `..5`.

**Response `200`:** as for `GET /api/admin/content-packs/{pack_id}/browse/filters`.

- `400`: as for the admin filters route.
- `403`: `"You aren't a member of this campaign. Ask its GM for an invite link."` (the caller isn't a member of `campaign_id`)
- `404`: `"Wayside Table can't find that campaign. Check the link and try again."` (the campaign is in the trash)

---

### `GET /api/reference/library`

Lists the server's rules library: each game system that has an active instance pack holding a record, and those packs. A campaign's own pack never appears here. Requires sign-in.

**Response `200`:**
```json
{
  "systems": [
    {
      "id": "uuid",
      "key": "string",
      "name": "string",
      "packs": [{ "id": "uuid", "name": "string" }],
      "gm_visible": false
    }
  ]
}
```

`gm_visible` says whether the caller sees that system's GM-only records.

---

### `POST /api/reference/{entry_id}/make-ours`

Makes a new campaign page from a rules record. The page keeps a link back to the record (`source_reference_entry_id`), so it can say "Based on" the record. The page is a creature when the record is a creature, and an artifact otherwise. It starts visible to the GMs only, with an empty body. Requires sign-in, and the caller must be a GM of the campaign.

**Request body:**
```json
{ "campaign_id": "uuid", "title": "string (1 to 300 characters)" }
```

**Response `201`:**
```json
{ "lore_entry_id": "uuid" }
```

- `403`: `"Only a GM can do this."`
- `404`: `"Wayside Table can't find that campaign. Check the link and try again."` (the campaign is in the trash), or `"Wayside Table can't find that reference entry. Check the link and try again."` (the record doesn't exist or the caller can't see it)
- `422`: `title` is empty or longer than 300 characters.

---


### `GET /api/game-systems/{system_id}/schema`

Returns the active stat schema for a game system. The stat block editor uses it. The built-in schemas are created on first read.

**Auth:** `get_current_user`.

**Path:** `system_id` is the game system's UUID, not its key.

**Response `200`:**
```json
{
  "system_id": "uuid",
  "system_key": "dnd5e",
  "version": 1,
  "status": "active",
  "definition": {}
}
```

`version` is the highest active version. `definition` is the schema itself.

**Errors:**
- `404`: `"This game system has no stat schema."`

---


---

## Rightsholder notices

The operator's file of claims made about imported content, and the actions
taken on them (#555). Wayside Table records and applies; it decides nothing. No
endpoint here disables anything by itself, none judges a claim or a
counter-notice, and applying an action doesn't close a notice. See
**docs/OPERATIONS.md → Handling a rightsholder notice** for what an operator
does with these.

Everything under `/api/admin/content-notices` is **admin only**: a notice
carries the reporter's name and contact details. The one open route is
`GET /api/content-packs/notice-contact`.

A `Notice` object:

```json
{
  "id": "uuid",
  "reporter_name": "string",
  "reporter_organisation": "string | null",
  "reporter_contact": "string",
  "claim": "string",
  "targets": { "pack_ids": ["uuid"], "record_ids": ["uuid"], "text": "string" },
  "received_at": "datetime",
  "status": "received | reviewing | actioned | rejected | counter-noticed",
  "reviewer_id": "uuid | null",
  "actioned_at": "datetime | null",
  "actions_taken": [ { "op": "disable", "pack_id": "uuid", "pack_name": "string", "scope": "instance", "campaign_id": null, "imported_by": "uuid | null", "records_removed": 0, "status_detail": "string | null", "at": "datetime", "actor_id": "uuid | null", "notice_id": "uuid" } ],
  "notes": "string | null",
  "counter_notice": { "received_at": "datetime | null", "from": "string", "body": "string" },
  "created_at": "datetime",
  "updated_at": "datetime"
}
```

`targets` is free-form on purpose: the ids in it are **not** checked against the
tables, because a notice may name content that has already gone and refusing to
file it would be the wrong answer to a letter that has already arrived.

---

### `GET /api/content-packs/notice-contact`

Where a rightsholder should write about content on this instance. Readable by
**any authenticated user**, so a licenses page can print it.

**Response `200`:**
```json
{
  "name": "The operator of this Wayside Table",
  "email": "notices@example.org",
  "url": "https://example.org/licences",
  "postal_address": "",
  "instructions": "Say which pack, and how to check.",
  "is_set": true,
  "published": true
}
```

Every field is `""`, `is_set` is `false` and `published` is `true` until an
administrator publishes one. Wayside Table never sends mail here and never
validates it; it is a string the operator chose to publish.

**`published: false` (§3.2) answers this route as fully withdrawn** (every
field blank, `is_set: false`) while keeping the address in storage. The two
admin routes below always see the real values; this is the only route that
masks them.

---

### `GET /api/admin/content-notices/contact`

The rightsholder-notice contact as stored, published or not. **Admin only.**
Same response shape as the public `GET` above, but never masked by
`published`; this is where an admin form reads the address back even while
it is hidden from `GET /api/content-packs/notice-contact`.

---

### `PUT /api/admin/content-notices/contact`

Publish the notice contact. **Admin only.** Sending `{}` withdraws it (every
field defaults empty).

**Request body:** any of `name`, `email`, `url`, `postal_address`,
`instructions`, `published`. Missing fields are stored empty (or, for
`published`, `true`); this is a replace, not a merge. `published: false`
keeps the address stored but hides it from the public `GET` above, for an
operator who wants to stop showing it without retyping it later.

**Response `200`:** As `GET /api/content-packs/notice-contact`.

---

### `POST /api/admin/content-notices`

File a notice. **Admin only.** Recording it commits the operator to nothing;
no content changes and no status moves.

**Request body:**
```json
{
  "reporter_name": "string",
  "reporter_organisation": "string | null",
  "reporter_contact": "string",
  "claim": "string",
  "targets": { "pack_ids": [], "record_ids": [], "text": "string" },
  "received_at": "datetime | null",
  "notes": "string | null"
}
```

`received_at` defaults to now; a value without a UTC offset is read as UTC.

**Response `201`:** A `Notice` with `status: "received"` and `actions_taken: []`.

---

### `GET /api/admin/content-notices`

Notices, most recently received first. **Admin only.**

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `status` | string | No | One of the five statuses |
| `limit` | integer | No | 1–500, default 200 |

**Response `200`:** Array of `Notice`.

**Error responses:**
- `400`: `status` isn't one of the five

---

### `GET /api/admin/content-notices/{notice_id}`

One notice, with everything done about it so far. **Admin only.**

**Response `200`:** A `Notice`.

---

### `PATCH /api/admin/content-notices/{notice_id}`

Move a notice along. **Admin only.** Only the fields actually sent are applied:
`null` clears a field, an absent key leaves it alone.

**Request body:** any of `status`, `notes`, `counter_notice`, `reviewer_id`.

No transition is validated. There is no order for `reviewing`, `rejected` and
`counter-noticed` that would hold in every jurisdiction, so the software does
not impose one.

**Response `200`:** The updated `Notice`.

**Error responses:**
- `400`: `status` isn't one of the five, or `reviewer_id` names no user

---

### `POST /api/admin/content-notices/{notice_id}/actions`

Act on a notice, across **every scope on the instance**; an instance pack, a
campaign's pack in any campaign, or individual records in either. **Admin
only.**

**Request body:**
```json
{
  "actions": [
    { "op": "disable", "pack_id": "uuid" },
    { "op": "remove_records", "pack_id": "uuid", "record_ids": ["uuid"] }
  ]
}
```

| `op` | Effect |
|---|---|
| `disable` | Takes the pack out of every search result and record fetch immediately. Reversible. |
| `enable` | Puts a disabled pack back. |
| `remove_pack` | Deletes the pack and every record in it. **Final.** |
| `remove_records` | Deletes the named records and recounts the pack. **Final.** |

`remove_records` takes at most 1000 ids in one action, and they must all belong
to one pack; a `pack_id` alongside them is checked as a guard, not applied as a
filter.

Three things happen for every action:

- an **audit row** is written carrying `notice_id`, the pack's scope, key,
  `imported_by` and the affirmation version, so the log answers "why did this
  go?" after the pack itself no longer exists;
- the pack's **`status_detail`** is set to a message naming the notice and the
  affirmation that importer made, e.g. *"Disabled on 2026-09-08 following
  rightsholder notice 0f3b…. The affirmation you made at import (version
  2026-09) noted that the operator may remove content on such a request."*
  `remove_pack` is the exception: there is no row left to carry a message.
  Removing records from a pack that is already disabled keeps the reason it was
  disabled, with the new message after it;
- the notice's `actions_taken` grows and `actioned_at` is set.

The notice's **`status` isn't changed.** Whether having acted answers the
claim is the operator's judgment, made with a `PATCH`.

The batch is **all-or-nothing**: if any action fails, none of them is applied.

**Response `200`:**
```json
{ "notice": { "…": "the updated Notice" }, "results": [ { "…": "one entry per applied action" } ] }
```

**Error responses:**
- `400`: unknown `op`, a missing `pack_id`, no record ids, more than 1000 of
  them, or records spanning more than one pack
- `404`: the notice, a named pack, or every named record doesn't exist
- `422`: `actions` is empty

---

## Foundry

Connects a campaign to a Foundry VTT world (#5, #6) and sends it things (#9).
The build contracts, with every message shape and timing, are
`docs/design/foundry-connection.md` and `docs/design/foundry-push.md`. Errors
are `{"detail": "..."}`.

### Campaign routes (signed in)

| Method and path | Who | Result |
|---|---|---|
| `GET /api/campaigns/{id}/foundry` | GM | `200` `{world, link, gms, module, can_unpair, waiting, world_system_mismatch, can_send}`. `can_send` is true when a world is paired, the campaign's game system has a Foundry adapter, and the two systems match: the Send to Foundry buttons show only then. `world` is `null` until paired. `waiting` counts commands queued or sent; `world_system_mismatch` is `null` or `{campaign, world}` system keys. `link.state` is `connected` or `not_connected`, `link.holder` names the Foundry GM whose browser holds the link, `link.standby` counts the others waiting. `can_unpair` is true for the campaign's owner. No token is ever in this body. |
| `POST /api/campaigns/{id}/foundry/pairing-code` | GM | `201` `{code: "ABCD-EFGH", expires_at}`. Valid 10 minutes, used once. Several may be live. Limited to 10 a minute. |
| `DELETE /api/campaigns/{id}/foundry/gms/{token_id}` | The owner, or the person whose code paired that GM | `204`. Revokes that GM's token; their open socket closes with 4401 within a heartbeat. `404` if it isn't paired, `403` otherwise. |
| `DELETE /api/campaigns/{id}/foundry` | Owner | `204`. Unpairs the world: every token goes, its links go, and what was waiting for it is canceled. |
| `POST /api/campaigns/{id}/foundry/push` | GM | Send one thing as an actor (#9). Body `{source_type: "generation_result" \| "lore_entry" \| "reference_entry", source_id, source_index?: 0, force?: false}`. `202` `{command: {id, kind, label, status, created_at}, delivery: "now" \| "waiting", warning?}`; `kind` is `create_actor`, or `update_actor` when the source was sent before. `200` with the command already queued or sent for that source (a double click), or `200` `{command: null, delivery: "unchanged"}` when nothing changed since the last send (`force: true` sends anyway). `404` if the source isn't this campaign's (or not visible to it); `409` with no paired world, or when the world's game system isn't the campaign's; `422` when there is no adapter for the campaign's system or the source can't be an actor, or the actor is over 256 KiB. `warning` is set for a rules-library creature sent without its attacks. Limited to 30 a minute. |
| `GET /api/campaigns/{id}/foundry/commands?status=waiting\|recent` | GM | `200` `{commands: [{id, kind, label, status, attempts, error_code, error, created_at, done_at}]}`. `waiting` is queued or sent, oldest first; `recent` is the last 20 of any status. |
| `DELETE /api/campaigns/{id}/foundry/commands/{command_id}` | GM | `204`. Cancels a command still `queued`. `404` if it isn't this campaign's, `409` once it has been sent. |
| `GET /api/campaigns/{id}/foundry/push-status?source_type=&source_id=&source_index=0` | GM | `200` `{linked, last_pushed_at, command}` where `command` is the source's latest command or `null`; for the button's state after a reload. |

### The module (public)

| Path | Result |
|---|---|
| `GET /api/foundry/module.json` | The Foundry manifest for this server, built from `APP_URL`. |
| `GET /api/foundry/quest-board.zip` | The module, with a generated `scripts/config.js` pointing at this server's socket. |

### The socket: `/api/foundry/ws`

WebSocket, JSON text frames up to 64 KiB (larger closes 1009). The first frame
must be `pair` (a code and the world and user) or `hello` (the GM's token) and
arrive within 10 seconds. The server answers `paired` (the only place a token is
ever sent), `holder` or `standby`, and pings every 30 seconds. Close codes: 4400
protocol, 4401 unpaired or bad code, 4403 not a Gamemaster, 4409 another world
is paired, 1009 too big. Behind a proxy the path needs the WebSocket upgrade
headers (the bundled `nginx.conf` has them).

Slice 2 fills the reserved frames. Server to module: `command` `{id, kind, payload, label, created_at}` (to the holder only; `kind` is `create_actor`, `update_actor`, `create_journal`, `update_journal`, `create_character`, `update_character`, `set_play`, `view_scene` or `show_journal`), and `notice` `{kind: "paired" \| "unpaired", data}`. Module to server: `result` `{id, ok, result?: {document_id, duplicate, created, from_compendium}, error_code?, error?}` (trusted only from the holder, for a command it was sent) and `event` `{name, data}`. Wayside Table reads these event names: `actors`, `play`, `combat`, `scenes`, `scene_activated`, `clock`, `handout_shown`, `portrait`, `portrait_unavailable`, `character_build`, `character_play` and `character_gone`. It logs the name of any other event and stores nothing. The `combat` event (#1553, v5.4.0, D398) is trusted only from the holder. It reports the world's combat as `{combat_id, round, turn, combatants: [{id, name, initiative, hidden, defeated}]}`, or an empty combat when it ends. While a session is being played, Wayside Table keeps it as that session's fight with `source: "foundry"`, without defeated combatants, and `turn` moves to the next combatant still standing. See [Turns](#turns). A report with no combat ends a Foundry fight. A frame in any other shape is refused. A command not answered in 60 seconds goes back to the queue, as does every command a closing holder had sent; after 5 attempts it fails with `no_answer`, and after 14 days waiting it fails with `expired`.

The routes below need a signed-in user: GM routes use `require_gm`, the rest `require_campaign_member` or a session dependency. Their shared errors aren't repeated: `401` when not signed in, `403` `"Only a GM of this campaign can do this."` or `"You aren't a member of this campaign. Ask its GM for an invite link."`, and `404` `"Wayside Table can't find that campaign. Check the link and try again."` for a campaign in the trash. Session routes answer `404` `"Wayside Table can't find that session. Check the link and try again."` for an unknown session.

### `POST /api/campaigns/{campaign_id}/characters/{character_id}/foundry/choose`

Makes the one-time choice between Wayside Table's sheet and Foundry's for a linked character, as a preview first and then for real.

**Auth:** `require_campaign_member`, then the character's player or a GM of the campaign. Limited to 30 a minute.

**Path:** `campaign_id`, `character_id` (UUIDs).

**Request body:**
```json
{ "choice": "quest_board | foundry", "confirm": false, "expected_version": "integer | null" }
```

With `confirm: false` the response is a preview and nothing changes. With `confirm: true`, `choice: "quest_board"` queues an update that overwrites the actor's build with Wayside Table's sheet, and `choice: "foundry"` reads Foundry's build into the sheet as a new version. `expected_version` (at least 1) is the sheet version the person was looking at, and is needed to commit `foundry`.

**Response `200`:**
```json
{
  "choice": "quest_board",
  "committed": false,
  "lines": [],
  "summary": ["string"],
  "notes": ["string"]
}
```

for `quest_board` (`lines` holds at most 200 differences). For `foundry` the response is the sheet import preview or result. Both are a preview when `committed` is `false`.

- `403`: `"Only a GM or the character's player can do that."`
- `404`: `"Character not found"`
- `409`: `"Pair a Foundry world in Settings first."`, `"Foundry sheets work only for Pathfinder 2e, D&D 5e and Honey Heist."`, `"This campaign plays {system}, but its Foundry world runs {world system}."`, `"This character isn't linked to a Foundry actor."`, `"Foundry hasn't reported this character yet. Open the world and try again."`, `"Someone has already made that choice."`, `"This character has no sheet to send yet."`, `"Update the Wayside Table module in Foundry to send characters."`, or `"This sheet changed somewhere else since you opened it. Wayside Table didn't save over it."`
- `422`: the sheet import's own refusal, as `{"detail": "..."}`.

---

### `GET /api/campaigns/{campaign_id}/characters/{character_id}/foundry/diff`

Returns what differs between the last build both sides agreed on and Foundry's current build.

**Auth:** `require_campaign_member`, then the character's player or a GM of the campaign.

**Path:** `campaign_id`, `character_id` (UUIDs).

**Response `200`:**
```json
{
  "hash": "string | null",
  "observed_at": "datetime | null",
  "lines": [],
  "summary": ["string"]
}
```

`lines` holds at most 200 differences, whose shape depends on the game system. Pass `hash` as `expected_hash` to `POST .../foundry/update`.

- `403`: `"Only a GM or the character's player can do that."`
- `404`: `"Character not found"`
- `409`: the errors listed for `choose` that concern the world, the system and the link (`"Pair a Foundry world in Settings first."`, `"This character isn't linked to a Foundry actor."`, `"Foundry hasn't reported this character yet. Open the world and try again."`).

---

### `POST /api/campaigns/{campaign_id}/characters/{character_id}/foundry/send`

Queues a character's sheet to go to Foundry: a new character if it has no actor yet, an update if it does.

**Auth:** `require_campaign_member`, then the character's player or a GM of the campaign. Limited to 30 a minute.

**Path:** `campaign_id`, `character_id` (UUIDs).

**Request body:** `{"force": false}`. `force: true` sends even when nothing changed since the last send.

**Response `202`:**
```json
{
  "command": { "id": "uuid", "kind": "create_character | update_character", "label": "string", "status": "string", "created_at": "datetime" },
  "delivery": "now | waiting"
}
```

The response is `200` instead when a command for this character is already queued or sent (`delivery` is `now` or `waiting`), or when the send was folded into one still waiting for the world (`delivery: "coalesced"`). It is `200` with `{"command": null, "delivery": "unchanged"}` when nothing changed since the last send. `delivery` is `now` while a Foundry GM's browser holds the link and `waiting` otherwise.

- `403`: `"Only a GM or the character's player can do that."`
- `404`: `"Character not found"`
- `409`: `"Pair a Foundry world in Settings first."`, `"Foundry sheets work only for Pathfinder 2e, D&D 5e and Honey Heist."`, `"This campaign plays {system}, but its Foundry world runs {world system}."`, `"Update the Wayside Table module in Foundry to send characters."`, `"This character has no sheet to send yet."`, or `"Choose first: which one is right, Wayside Table's sheet or Foundry's?"` (the character is linked but nobody has chosen yet)
- `422`: `"That character is too large to send."` (over 256 KiB)

---

### `GET /api/campaigns/{campaign_id}/characters/{character_id}/foundry/sheet`

Returns the state of a character's link to Foundry, for the sheet page.

**Auth:** `require_campaign_member`, then the character's player or a GM of the campaign.

**Path:** `campaign_id`, `character_id` (UUIDs).

**Response `200`:** `{"available": false}` when there is no usable world, or the state:
```json
{
  "available": true,
  "character_id": "uuid",
  "state": "none | pending | linked | differs",
  "old_module": false,
  "connected": false,
  "waiting": false,
  "has_sheet": false,
  "linked_actor": false,
  "can_send": false,
  "observed_at": "datetime | null",
  "play_at": "datetime | null",
  "last_pushed_at": "datetime | null",
  "report": [],
  "held": false,
  "watched": true,
  "in_world": true,
  "controls_locked": false,
  "differs": { "count": 0, "summary": ["string"] }
}
```

`state` is `none` (no linked actor), `pending` (linked, no choice made yet), `linked` or `differs`. `observed_at` is in `pending`, `linked` and `differs`. `play_at`, `last_pushed_at`, `report` (at most 40 entries), `held` and `controls_locked` are in `linked` and `differs`. `differs` is in `differs` only. `old_module` is true when the module in Foundry is too old for this game system. `watched` is false for a character past the 20 Foundry reports on at a time, and `in_world` is false when the world's last list of actors, made after the last send, doesn't have it. Both are in `linked` and `differs`. `controls_locked` is true while a Foundry GM's browser holds the link to a linked, chosen character that is watched and in the world.

- `403`: `"Only a GM or the character's player can do that."`
- `404`: `"Character not found"`

---

### `POST /api/campaigns/{campaign_id}/characters/{character_id}/foundry/update`

Reads Foundry's current build into the sheet as a new version, as a preview first and then for real.

**Auth:** `require_campaign_member`, then the character's player or a GM of the campaign. Limited to 30 a minute.

**Path:** `campaign_id`, `character_id` (UUIDs).

**Request body:**
```json
{ "confirm": false, "expected_version": "integer | null", "expected_hash": "string | null" }
```

`confirm: false` returns a preview and changes nothing. `expected_version` (at least 1) is the sheet version the person was looking at. `expected_hash` (1 to 100 characters) is the `hash` from `GET .../foundry/diff`, so that Foundry's build can't change between looking and updating.

**Response `200`:** the sheet import preview, or its result once `confirm` is true.

- `403`: `"Only a GM or the character's player can do that."`
- `404`: `"Character not found"`
- `409`: `"This character isn't linked to a Foundry actor."`, `"Foundry hasn't reported this character yet. Open the world and try again."`, `"Choose first: which one is right, Wayside Table's sheet or Foundry's?"`, `"Foundry's build changed. Look at what's different again."`, `"This sheet changed somewhere else since you opened it. Wayside Table didn't save over it."`, plus the world and system errors listed for `choose`
- `422`: the sheet import's own refusal, as `{"detail": "..."}`.

---

### `GET /api/campaigns/{campaign_id}/foundry/actors`

Lists the actors Foundry last reported for the campaign's world, and the world's users.

**Auth:** `require_gm`.

**Path:** `campaign_id` (UUID).

**Response `200`:**
```json
{
  "synced_at": "datetime | null",
  "connected": false,
  "supported": false,
  "users": [
    { "user_id": "string", "name": "string", "is_gm": false, "member_id": "uuid | null", "link_source": "string | null" }
  ],
  "actors": [
    { "document_id": "string", "name": "string", "owners": ["string"], "summary": {}, "character_id": "uuid | null" }
  ]
}
```

`connected` is true while a Foundry GM's browser holds the link. `supported` is true when a world is paired, the game system has an adapter for listing characters, and the two systems match. `users` is empty when no world is paired. `character_id` is the Wayside Table character linked to the actor. `summary` depends on the game system. `owners` holds the Foundry user ids with ownership.

---

### `POST /api/campaigns/{campaign_id}/foundry/actors/refresh`

Asks the connected Foundry world to report its characters again.

**Auth:** `require_gm`. No request body. Limited to 20 a minute.

**Path:** `campaign_id` (UUID).

**Response `202`:** `{"detail": "Wayside Table asked the Foundry world for its characters."}`

- `409`: `"This campaign's game system can't list its Foundry characters yet."` (no world is paired, the systems don't match, or the system has no adapter), or `"The Foundry world isn't open. Open it, and the characters refresh by themselves."`
- `503`: `"Wayside Table couldn't reach the Foundry world. Try again in a minute."`

---

### `GET /api/campaigns/{campaign_id}/foundry/maps`

Lists the maps (Foundry scenes) of the connected world, for the map chooser.

**Auth:** `require_gm`.

**Path:** `campaign_id` (UUID).

**Response `200`:**
```json
{
  "connected": true,
  "world": "string | null",
  "maps": [
    { "id": "string", "name": "string", "scene_id": "uuid | null", "scene_name": "string | null" }
  ]
}
```

`scene_id` and `scene_name` name the Wayside Table scene a map is paired with. With no world open, the answer is `{"connected": false, "world": null, "maps": []}`.

---

### `GET /api/campaigns/{campaign_id}/foundry/suggestions`

Lists the changes Foundry shows that the party ledger doesn't, for the GM to decide on.

**Auth:** `require_gm`.

**Path:** `campaign_id` (UUID).

**Response `200`:**
```json
[
  {
    "id": "uuid",
    "kind": "gained | removed | moved",
    "character_id": "uuid",
    "character_name": "string | null",
    "from_character_id": "uuid | null",
    "from_character_name": "string | null",
    "loot_entry_id": "uuid | null",
    "name": "string",
    "qty": 1,
    "created_at": "datetime"
  }
]
```

Only pending suggestions, oldest first.

---

### `POST /api/campaigns/{campaign_id}/foundry/suggestions/{suggestion_id}/dismiss`

Dismisses a suggestion, so Wayside Table doesn't offer the same item again.

**Auth:** `require_gm`. No request body. Limited to 60 a minute.

**Path:** `campaign_id`, `suggestion_id` (UUIDs).

**Response `200`:** `{"status": "dismissed"}`

- `404`: `"That suggestion isn't there anymore."`
- `409`: `"Someone has already decided that suggestion."`

---

### `PUT /api/campaigns/{campaign_id}/foundry/users/{foundry_user_id}`

Says which campaign member a Foundry user is, or that no one is. A GM's choice wins over the automatic link and survives a refresh.

**Auth:** `require_gm`.

**Path:** `campaign_id` (UUID), `foundry_user_id` (1 to 64 letters and digits).

**Request body:** `{"member_id": "uuid | null"}`. `null` removes the link.

**Response `200`:** `{"user": {"user_id": "string", "name": "string", "is_gm": false, "member_id": "uuid | null", "link_source": "string | null"} | null}`

- `404`: `"That person isn't a member of this campaign."`
- `422`: `"That isn't a Foundry user ID."` or `"That user isn't in the Foundry world now."`

---

### `GET /api/campaigns/{campaign_id}/lore/{entry_id}/foundry-sheet`

Returns the same Foundry state as `GET .../characters/{character_id}/foundry/sheet`, found from the character's page.

**Auth:** `require_campaign_member`.

**Path:** `campaign_id` (UUID), `entry_id` (the page's UUID).

**Response `200`:** the body of `GET .../foundry/sheet`. It is `{"available": false}` when the page isn't a character's, or the person is neither a GM nor that character's player.

---

### `GET /api/campaigns/{campaign_id}/lore/{entry_id}/foundry-suggestions`

Returns one character's pending suggestions, and why the last change to their Foundry coins or items didn't go through, if it didn't.

**Auth:** `require_gm`.

**Path:** `campaign_id` (UUID), `entry_id` (the character page's UUID).

**Response `200`:**
```json
{ "suggestions": [], "problem": "string | null" }
```

`suggestions` has the shape of `GET /api/campaigns/{campaign_id}/foundry/suggestions`. A page with no character gets `{"suggestions": [], "problem": null}`.

---

### `GET /api/campaigns/{campaign_id}/lore/{entry_id}/ledger-items`

Lists the party ledger lines a character holds, for their sheet.

**Auth:** `require_campaign_member`.

**Path:** `campaign_id` (UUID), `entry_id` (the character page's UUID).

**Response `200`:**
```json
[ { "id": "uuid", "name": "string", "qty": 1, "page": "object | null" } ]
```

Lines are read from the ledger each time and edited only there. A page with no character gets `[]`.

---

### `GET /api/foundry/img/{name}`

Serves one wiki page's stored picture to a Foundry world that was sent its link.

**Auth:** public. The token in the link is the credential, and it serves that one page's picture only. Limited to 120 a minute.

**Path:** `name` is `{token}.{ext}`. The extension must match the file's real image type.

**Response `200`:** the image, with `X-Content-Type-Options: nosniff`, `Cache-Control: private, max-age=300`, `Access-Control-Allow-Origin: *` and `Content-Disposition: inline`.

A campaign with no paired world serves nothing, so unpairing revokes every link, and pairing again makes new ones. An outside address typed by a GM is never served, and an old version's link stops working once the picture changes.

- `404`: `"Wayside Table can't find that picture."` for every reason: a bad or wrong token, a page in the trash, an unpaired campaign, no stored picture, an old version, or a mismatched extension.

---

### `GET /api/sessions/{session_id}/foundry/scene-offer`

Returns the scene Foundry just showed the players, when it is paired with one of the campaign's scenes. The GM's table offers it, and nothing switches by itself.

**Auth:** `get_session_for_gm`.

**Path:** `session_id` (UUID).

**Response `200`:**
```json
{
  "offer": {
    "map_id": "string",
    "map_name": "string",
    "scene_id": "uuid",
    "scene_name": "string",
    "at": "datetime"
  }
}
```

`offer` is `null` when no world is open, no scene is active, the activation is too old, or no scene is paired with that map. `at` identifies the activation, so the page can remember a "Not now" for it.

- `403`: `"Only a GM of this campaign can do this."`

---

### `POST /api/sessions/{session_id}/foundry/span/dismiss`

Keeps the session's own dates, so Wayside Table doesn't offer Foundry's suggested span for this session again.

**Auth:** `get_session_for_gm`. No request body.

**Path:** `session_id` (UUID).

**Response `204`.** Nothing changes on a second call.

- `403`: `"Only a GM of this campaign can do this."`

---

### `POST /api/sessions/{session_id}/foundry/view-scene`

Shows a scene's paired map to the GM in Foundry, and to nobody else.

**Auth:** `get_session_for_gm`. Limited to 120 a minute.

**Path:** `session_id` (UUID).

**Request body:** `{"scene_id": "uuid"}`

**Response `200`:** `{"queued": true}`. `queued` is `false`, with no error, when the scene isn't paired with a map, no world is open or Redis can't be reached. A newer request replaces one still waiting.

- `403`: `"Only a GM of this campaign can do this."`
- `404`: `"Wayside Table can't find that scene. Check the link and try again."` (the scene doesn't exist, belongs to another campaign or is in the trash)

---


---

## Bot API

All bot endpoints require an `X-Bot-Key` header containing the shared secret configured in Admin → Discord. These endpoints are intended for use by the Discord bot service, not by the browser client.

### `GET /api/bot/sessions/upcoming`

Returns confirmed sessions in the next 7 days across all campaigns.

**Response `200`:**
```json
[
  {
    "session_id": "uuid",
    "campaign_id": "uuid",
    "campaign_name": "string",
    "title": "string | null",
    "confirmed_time": "datetime",
    "webhook_url": "string | null"
  }
]
```

---

### `GET /api/bot/sessions/{session_id}/timeslots`

Returns time slots for a vote-mode session with per-slot vote tallies and campaign metadata.

**Response `200`:**
```json
{
  "session_id": "uuid",
  "campaign_name": "string",
  "guild_id": "string | null",
  "notification_channel_id": "string | null",
  "slots": [
    {
      "slot_id": "uuid",
      "proposed_time": "datetime",
      "votes": { "yes": 2, "maybe": 1, "no": 0 }
    }
  ]
}
```

---

### `PUT /api/bot/sessions/{session_id}/timeslots/{slot_id}/vote`

Casts or updates a vote on behalf of a Discord user. The Discord user is resolved to a Wayside Table user via their linked platform account.

**Request body:**
```json
{
  "discord_user_id": "string",
  "availability": "yes | maybe | no"
}
```

**Response `200`:** `VoteResponse`.

**Error responses:**
- `403`: they aren't a member of the session's campaign
- `404`: Discord user has no linked Wayside Table account, or session or slot not found
- `409`: voting on the session is closed

---

### `PUT /api/bot/sessions/{session_id}/attendance/{discord_user_id}`

Records a ✅ / ❌ / ❔ reaction on a `session_confirmed` embed. The Discord user is resolved via their linked platform account.

Despite the endpoint's name this is the Discord **RSVP** path: it writes the same RSVP the web control does, and never whether the player turned up. `attended` is `true` → `yes` and `false` → `no`; `rsvp` is `yes`, `maybe` or `no`. Send one of them.

**Request body:**
```json
{ "attended": true }
```

**Response `200`:** `{"detail": "Attendance recorded"}`

**Error responses:**
- `400`: neither `attended` nor `rsvp` was sent
- `403`: they aren't a member of the session's campaign
- `404`: Discord user has no linked account, or session not found
- `409`: RSVPs on the session aren't open (it is canceled, over, or still has no confirmed time)

---

### `DELETE /api/bot/sessions/{session_id}/attendance/{discord_user_id}`

Takes back an RSVP when its reaction is removed. Additive, so the contract version is unchanged.

**Query parameters:**
- `answer` (required): `yes`, `maybe` or `no`, the reaction that was removed. The RSVP is cleared only if it's still that answer: when a player changes their answer the bot removes their old reaction, and Discord reports that like any other removal.

**Response `200`:** `{"withdrawn": true}`, or `{"withdrawn": false}` when another answer stands, there was none, RSVPs aren't open, or they aren't in the campaign.

**Error responses:**
- `404`: Discord user has no linked account

---

### `POST /api/bot/users/discord/{discord_user_id}/dm-status`

What Discord did with the last notification DM the bot tried to send this person
(#736). Additive: a new route, so the contract version is unchanged; an older
backend answers `404` and the bot logs it.

**Request body:** `{ "status": "ok" | "closed" | "no_shared_server" }`

- `closed`: they share a server with the bot but take no DMs from its members
- `no_shared_server`: they share none (or Discord doesn't know the account)
- `ok`: a DM landed, which clears either

A failure sets `platform_links.dm_failed_at` and `dm_failed_reason`; the
notification settings then carry
`"warning": "Discord couldn't deliver your last message: …"` on the `discord_dm`
channel, and a GM with a recorded failure no longer counts as reachable by DM, so
the GM's warnings go to the campaign's channel instead (D151).

**Response `200`:** `{"detail": "DM status recorded", "recorded": true}`, or
`{"detail": "No linked account", "recorded": false}` for a Discord id no account
is linked to (reported back rather than raised: the bot can't act on a 404).

**Error responses:** `422` for any other `status`.

---

### `POST /api/bot/sessions/{session_id}/recording-started`

Discord's `/record start` is about to capture this session (#731). Called
before the bot joins the voice channel. The same rules as the web page's
`POST /api/sessions/{session_id}/record/start`: only a confirmed or in-progress
session can be recorded (D10), a confirmed one only from the campaign's
recording window before its start (D123), and a confirmed one becomes
`in_progress`, stamped `started_at` (D116); an in-progress one keeps its start.
Additive: an
older backend answers FastAPI's bare `404 {"detail": "Not Found"}`, which the
bot reads as "record as before".

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `dry_run` | boolean | No | `true` runs the same D10/D123 checks and 409 without flipping the session (#843). The bot calls this before joining voice, then calls again without `dry_run` once it has actually joined and started capture, so a voice join that then fails never leaves a session `in_progress` with nothing being recorded. A dry run's `200` reports the session's current, unchanged `status` and `started_at`. Defaults to `false` (today's check-then-flip behavior); additive, no contract bump. |

**Request body:** `{ "guild_id": "string" }`

**Response `200`:**
```json
{ "session_id": "uuid", "status": "in_progress", "started_at": "datetime | null" }
```

**Error responses:**
- `404`: `"Session not found"`: no such session, or its campaign isn't bound to `guild_id`
- `409`: the same body as the web path's refusal (`detail`, `starts_at`, `opens_at`), for example `"Session 14 starts at 7:00 PM CDT. Recording opens at 6:30 PM CDT."`; the bot shows `detail` to the GM as it is. With `dry_run`, also a read-only campaign, with only `detail`

---

### `POST /api/bot/sessions/{session_id}/audio`

Notifies the backend that audio files for this session are ready on the shared `audio_temp` volume. Queues a Celery task that transcribes each speaker's WAV with Whisper, merges an attributed transcript, summarizes with the configured LLM, and saves the result to the session.

The session's campaign must belong to `guild_id`; a mismatch returns `404` (indistinguishable from a non-existent session, so foreign session IDs can't be probed) and queues no task.

**Request body:**
```json
{
  "session_dir": "/audio_temp/<session_id>",
  "guild_id": "string",
  "channel_id": "string",
  "duration_seconds": 3600,
  "force": false
}
```

`force` replaces a transcript the session already has.

**Response `202`:** `{ "detail": "processing queued" }`. Sending the same `session_dir` again while it is being processed gets the same answer and starts nothing.

**Error responses:**
- `400`: `session_dir` isn't a valid path inside the shared audio volume
- `404`: Session not found, or its campaign doesn't belong to `guild_id`
- `409`: The session already has a transcript and `force` wasn't set. The bot stops offering this recording
- `423`: Another recording of this session is being processed, or it's being recorded in the room. Applies with `force` too. The bot keeps the recording and offers it again when it next starts

---

### `POST /api/bot/recording-tests/{test_id}/audio`

Test the bot's handoff (D124). Additive; no contract bump. The bot has written one 16 kHz
mono WAV per speaker and a `speakers.json` to `{audio_temp}/tests/{test_id}` (that folder and
no other) and the backend queues `process_recording_test`, which notifies nobody.

**Request body:**
```json
{
  "path": "/audio_temp/tests/<test_id>",
  "guild_id": "string",
  "duration_seconds": 30,
  "stopped_early": false,
  "heard": {
    "speakers": [{"discord_user_id": "string", "name": "string", "seconds": 11.5}],
    "silent": [{"discord_user_id": "string", "name": "string"}]
  }
}
```

**Response `202`:** `{"detail": "processing queued"}`, or `{"detail": "nothing to transcribe"}`
when nobody was heard (the test then ends `failed` at recording, or `stopped` if it was
stopped early).

**Error responses:** `400` a path other than this test's folder; `404` no such test (the GM
closed it), or not this guild's; the bot then deletes what it captured; `409` already handed
over.

---

### `GET /api/bot/guilds/{guild_id}/sessions/recordable`

Returns the sessions in a guild that `/record start` can attach a recording to: confirmed sessions from the last 12 hours onwards, plus anything already `in_progress`. The backward window exists because a GM reaches for `/record start` *after* the session's start time, not before it.

Read by the slash command's session autocomplete (#393), so the command no longer needs a UUID that no other bot command could supply. `limit` is capped at 25, Discord's autocomplete maximum.

**Query parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `limit` | integer | No | Maximum sessions to return (default 25, capped at 25) |

**Response `200`:**
```json
[
  {
    "session_id": "uuid",
    "title": "string",
    "confirmed_time": "2026-03-12T19:00:00Z",
    "status": "confirmed"
  }
]
```

---

### `GET /api/bot/guilds/{guild_id}/campaigns`

Returns the campaigns bound to a Discord guild. Unlike `/gms`, an unlinked guild is an **empty list, not a 404**; "no campaign is linked here" is an ordinary state of a server the bot was invited to, and the bot turns it into setup instructions rather than an error. Soft-deleted campaigns are excluded, matching `/gms`.

Used by `/next`, `/quests` and `/history` on their empty path, so they can tell "nothing is scheduled" apart from "nobody has linked a campaign to this server yet" (#373).

**Response `200`:**
```json
[
  { "campaign_id": "uuid", "name": "string", "game_system": "D&D 5e" }
]
```

---

### `GET /api/bot/guilds/{guild_id}/gms`

Returns the GMs of the guild's campaign(s) who have a verified Discord link. The bot uses this to authorize `/record start|stop`. A guild with no linked campaign returns `404` (not an empty list), so the bot can distinguish "cannot establish who the GM is" from "you are not the GM".

**Response `200`:**
```json
[
  { "user_id": "uuid", "display_name": "string", "discord_user_id": "string" }
]
```

**Error responses:**
- `404`: No campaign is linked to this guild

---

### `POST /api/bot/guilds/{guild_id}/sessions/ask`

Answers a natural-language question about a campaign's history using session summaries and approved pages as LLM context.

**Request body:**
```json
{ "question": "string", "channel_id": "string", "campaign_id": "uuid", "discord_user_id": "string" }
```

**Response `200`:**
```json
{
  "answer": "string",
  "sessions_searched": 12,
  "lore_entries_searched": 7,
  "truncated": false,
  "reason": null
}
```

`truncated` is `true` when the model ran out of output budget mid-answer. `reason` is `"no_transcripts"` when the campaign has no summarized sessions to search; `answer` still carries prose in that case, so an older bot shows something, but a current bot uses the field to give the "record a session first" instruction instead. Both fields are additive and default, so neither needs a contract bump.

`discord_user_id` is who asked. Each person may ask `ask_daily_limit` questions (Admin → AI models, 20 unless changed) in the 24 hours from their first. A question that gets no answer isn't counted, and neither is one from an older bot that doesn't send the field.

**Error responses:**
- `429`: over the limit. `detail` says when to ask again, and the bot shows it.
- `503`: no model is set, the model failed, or the count can't be read.

---

### `GET /api/bot/campaigns/{campaign_id}/linked-users`

Returns all campaign members who have a Discord account linked.

**Response `200`:**
```json
[
  {
    "user_id": "uuid",
    "display_name": "string",
    "discord_user_id": "string"
  }
]
```

---

### `GET /api/bot/platform-links/{platform}/{platform_user_id}`

Looks up a Wayside Table user by their platform ID.

**Path parameters:** `platform`: `discord` or `matrix`

**Response `200`:**
```json
{
  "user_id": "uuid",
  "display_name": "string"
}
```

**Error responses:**
- `404`: No Wayside Table user linked to this platform ID

---

### `GET /api/bot/link-status/{token}`

Polls whether a Discord account linking flow has completed. The token is consumed on the first `true` response.

**Response `200`:**
```json
{ "linked": false, "state": "pending" }
```

or, when complete:

```json
{ "linked": true, "user_id": "uuid", "state": "linked" }
```

`state` is one of `pending`, `linked`, `expired` or `conflict` (#392). It exists because `linked` has two values and the flow has four outcomes: a **conflict** (the Discord account is already on another Wayside Table account) was indistinguishable from "hasn't clicked yet", so the bot waited the full ten minutes and then DMed the player that their link had expired, which was false and sent them round a loop `/link` could never resolve. The field is additive with a default, so an older bot ignores it: no contract bump.
---

### `GET /api/bot/settings`

Returns the Whisper transcription and LLM summarization configuration for the bot.

**Response `200`:**
```json
{
  "whisper_endpoint_url": "string",
  "whisper_api_key": "string",
  "llm_endpoint_url": "string",
  "llm_api_key": "string",
  "llm_model": "string"
}
```

---

### `POST /api/bot/linking-tokens`

Stores a one-time Discord account linking token generated by the bot. The user then visits `GET /auth/link?token=<token>` to confirm the link.

**Request body:**
```json
{
  "token": "string",
  "discord_user_id": "string",
  "discord_name": "string"
}
```

`discord_name` is the Discord username the confirmation page shows. It's optional, up to 100 characters; without it the page says "the Discord account that ran `/link`".

**Response `201`:** `{ "detail": "ok" }`

Each route below is called by the bot's `QuestBoardClient` (`bot/questboard_bot/api_client.py`) through the method named under it. A missing or wrong `X-Bot-Key` gets `401` `{"detail": "The bot's API key doesn't match. Set the same BOT_API_KEY for the bot and the backend."}`, which isn't repeated below.

### `DELETE /api/bot/platform-links/discord/{discord_user_id}`

Removes a person's verified Discord link, for the `/unlink` command.

**Auth:** `require_bot_auth`. Limited to 60 a minute.

**Bot client:** `delete_platform_link`, which returns `False` on `404`.

**Path:** `discord_user_id` (string).

**Response `200`:** `{"detail": "unlinked"}`

- `404`: `"Your Discord account isn't linked to Wayside Table yet. Run /link first."`

---

### `DELETE /api/bot/sessions/{session_id}/transcript-feedback/{discord_user_id}`

Removes a person's accuracy rating of a session's summary, when they remove their reaction.

**Auth:** `require_bot_auth`. Limited to 60 a minute.

**Bot client:** `delete_transcript_feedback`.

**Path:** `session_id` (UUID), `discord_user_id` (string).

**Response `200`:** `{"detail": "feedback removed"}`, or `{"detail": "not linked - nothing to delete"}` when the Discord account has no verified link. Deleting a rating that doesn't exist also returns `"feedback removed"`.

---

### `GET /api/bot/files/{file_id}`

Returns the bytes of a handout's attachment, for the bot to post to Discord or send in a DM.

**Auth:** `require_bot_auth`.

**Bot client:** `get_file`, which returns `None` on `404`.

**Path:** `file_id` (UUID of the attachment).

Wayside Table checks no per-reader audience here. The reveal that made the bot ask for the file was decided when the reveal was made, and taking a reveal back stops Wayside Table from asking the bot to post it.

**Response `200`:** the file, with its filename in `Content-Disposition`.

- `404`: `"Wayside Table can't find that. Check the link and try again."` (no such attachment, no page for it, or the file is missing from the shared volume)

---

### `GET /api/bot/guilds/{guild_id}/quests`

Lists the active quests of the guild's campaign that the whole table may read, for `/quests`.

**Auth:** `require_bot_auth`.

**Bot client:** `get_guild_quests`.

**Path:** `guild_id` (Discord server id).

**Query (both optional):** `channel_id` (string), the channel the command was typed in; `campaign_id` (UUID). They choose the campaign when the server holds more than one: an explicit `campaign_id` that names one of the server's campaigns wins, a server with one campaign means it, and `channel_id` picks the campaign whose notification channel it is.

**Response `200`:**
```json
[ { "title": "string", "status": "string", "player_summary": "string | null" } ]
```

Only quests with `active` status. A page's body and GM-only blocks are never included. A server with no campaign gets `[]`.

- `409`: `"This server holds more than one campaign: {names}. Say which one."`

---

### `GET /api/bot/guilds/{guild_id}/sessions/by-number/{number}`

Returns a played session's summary by its number, for `/recap 13`.

**Auth:** `require_bot_auth`.

**Bot client:** `get_session_by_number`, which raises `AmbiguousCampaignError` on `409`.

**Path:** `guild_id` (Discord server id), `number` (integer).

**Query (both optional):** `channel_id`, `campaign_id`, as for `GET /api/bot/guilds/{guild_id}/quests`.

**Response `200`:**
```json
{
  "session_id": "uuid",
  "campaign_name": "string",
  "number": "integer | null",
  "title": "string | null",
  "confirmed_time": "datetime | null",
  "summary": "string | null",
  "session_notes": "string | null",
  "feedback_counts": null,
  "summary_status": "approved | awaiting_approval | null",
  "guild_id": "string | null",
  "notification_channel_id": "string | null"
}
```

The same shape as `GET /api/bot/sessions/{session_id}/summary`. `summary` is `null` until a GM clears it for Discord, and `summary_status` says why: `awaiting_approval` for a summary not yet cleared, `null` when there is none. `feedback_counts` is always `null`. Wiki markup is stripped to plain text.

- `404`: ```"There's no Session {number} here. `/history` lists the numbers."`` (no campaign names the server), or ``"There's no Session {number} in {campaign name}. `/history` lists the numbers."``
- `409`: `"This server holds more than one campaign: {names}. Say which one."`

---

### `GET /api/bot/guilds/{guild_id}/sessions/history`

Lists the guild's most recent played sessions that have a summary cleared for Discord.

**Auth:** `require_bot_auth`.

**Bot client:** none; the bot doesn't call this.

**Path:** `guild_id` (Discord server id).

**Query:** `limit` (integer, default 10, at most 20; a larger value is capped), `channel_id` and `campaign_id` (which campaign, in a server with more than one).

**Response `200`:**
```json
[
  {
    "session_id": "uuid",
    "number": "integer | null",
    "title": "string | null",
    "confirmed_time": "datetime | null",
    "summary": "string"
  }
]
```

Newest first by `confirmed_time`. A summary no GM has approved, and wasn't posted before D96, leaves its session out. Wiki markup is stripped to plain text. The sessions are one campaign's, chosen as `sessions/list` chooses it, and a server with two campaigns gets the same `409` when the request doesn't say which.

---

### `GET /api/bot/guilds/{guild_id}/sessions/list`

Lists the guild's most recent played sessions, with or without a summary, for `/history`.

**Auth:** `require_bot_auth`.

**Bot client:** `get_session_list`, which reads `X-Total-Count`, and raises `AmbiguousCampaignError` on `409`.

**Path:** `guild_id` (Discord server id).

**Query:** `limit` (integer, default 10, at most 20), `channel_id` and `campaign_id` (both optional), as for `GET /api/bot/guilds/{guild_id}/quests`.

**Response `200`:**
```json
[
  {
    "session_id": "uuid",
    "number": "integer | null",
    "title": "string | null",
    "confirmed_time": "datetime | null",
    "has_summary": false
  }
]
```

Newest first. `has_summary` is true only for a summary cleared for Discord. The `X-Total-Count` header holds how many played sessions the campaign has in all. A server with no campaign gets `[]` and `X-Total-Count: 0`.

- `409`: `"This server holds more than one campaign: {names}. Say which one."`

---

### `GET /api/bot/meta`

Returns the backend's version and bot contract version, for the bot's check at startup.

**Auth:** `require_bot_auth`.

**Bot client:** `get_meta`.

**Response `200`:**
```json
{ "app_version": "string", "bot_contract_version": 2 }
```

The bot refuses to start when its own `BOT_CONTRACT_VERSION` differs from `bot_contract_version`. A mismatch of `app_version` with the bot's `BOT_EXPECTED_APP_VERSION` only logs a warning.

---

### `POST /api/bot/campaigns/{campaign_id}/delivery-status`

Records whether the bot could deliver to the campaign's channel, so the campaign page can show a channel that fails.

**Auth:** `require_bot_auth`. Limited to 120 a minute.

**Bot client:** `post_delivery_status`. The bot posts when the outcome differs from what it last reported.

**Path:** `campaign_id` (UUID).

**Request body:**
```json
{
  "state": "ok | failing",
  "reason": "string | null",
  "channel_id": "string | null",
  "event_type": "string | null",
  "message": "string | null"
}
```

**Response `200`:** `{"detail": "Delivery status recorded", "recorded": true}`. For an unknown campaign the answer is still `200`: `{"detail": "Campaign not found", "recorded": false}`, because the bot can't act on a `404`.

---

### `POST /api/bot/reveals/{reveal_id}/dm-message`

Records one direct message a handout reveal was sent as. The bot calls it once per DM, so that taking the reveal back deletes every one.

**Auth:** `require_bot_auth`. Limited to 120 a minute.

**Bot client:** `post_reveal_dm_message`.

**Path:** `reveal_id` (UUID).

**Request body:** `{"channel_id": "string", "message_id": "string"}`

**Response `200`:** `{"detail": "ok"}`. Sending the same `channel_id` and `message_id` again adds nothing.

- `404`: `"Wayside Table can't find that reveal. Check the link and try again."`

---

### `POST /api/bot/reveals/{reveal_id}/message`

Records the Discord message a handout reveal was posted as, so taking the reveal back can delete it.

**Auth:** `require_bot_auth`. Limited to 60 a minute.

**Bot client:** `post_reveal_message`.

**Path:** `reveal_id` (UUID).

**Request body:** `{"channel_id": "string", "message_id": "string"}`

**Response `200`:** `{"detail": "ok"}`. It replaces any earlier channel and message stored for the reveal.

- `404`: `"Wayside Table can't find that reveal. Check the link and try again."`

---

### `POST /api/bot/sessions/{session_id}/summary-message-id`

Stores the Discord message id of a summary embed the bot posted, so approving the session can delete that draft.

**Auth:** `require_bot_auth`. Limited to 30 a minute.

**Bot client:** none; the bot doesn't call this.

**Path:** `session_id` (UUID).

**Request body:** `{"message_id": "string"}`

Since D96 the backend no longer asks for that embed, so nothing new arrives here. The route stays for events queued before the upgrade.

**Response `200`:** `{"detail": "ok"}`

- `404`: `"Wayside Table can't find that session. Check the link and try again."`

---


---

## Public site

Routes under `/public` need no sign-in. Each is limited to 30 requests a minute per client (`429`).

### `GET /public/analytics/{share_token}`

Returns a campaign's analytics through its public share link.

**Auth:** public.

**Response `200`:**
```json
{
  "campaign_name": "string",
  "total_sessions": 20,
  "proposed_sessions": 1,
  "confirmed_sessions": 2,
  "completed_sessions": 15,
  "cancelled_sessions": 2,
  "average_gap_days": 14.5,
  "sessions_last_30_days": 2,
  "sessions_last_12_months": 15,
  "members": [
    {
      "user_id": "string",
      "display_name": "string",
      "role": "string",
      "sessions_eligible": 15,
      "sessions_attended": 12,
      "attendance_rate": 0.8,
      "vote_sessions_eligible": 10,
      "vote_sessions_participated": 9,
      "vote_participation_rate": 0.9
    }
  ]
}
```

`completed_sessions` counts played sessions. `average_gap_days` and the rates are `null` when there's nothing to average.

**Errors:**
- `404`: `"Wayside Table can't find that analytics link. Ask the GM for a new one."` (the token is wrong or revoked, or the campaign is in the trash; Wayside Table doesn't say which)

---

### `GET /public/policies`

Returns the administrator's privacy words and contact, and what this server does with recordings and transcripts. The values are read live.

**Auth:** public.

**Response `200`:**
```json
{
  "operator_name": "string | null",
  "contact_email": "string | null",
  "contact_url": "string | null",
  "privacy_words": "string | null",
  "privacy_url": "string | null",
  "retention": {
    "audio_mode": "trash_after_approval | retain_days | retain_indefinitely",
    "audio_days": 30,
    "transcript_mode": "retain_indefinitely | retain_months",
    "transcript_months": 12,
    "max_audio_mode": "trash_after_approval | retain_days | retain_indefinitely",
    "max_audio_days": "integer | null",
    "max_transcript_mode": "retain_indefinitely | retain_months",
    "max_transcript_months": "integer | null"
  },
  "notice_contact": {
    "name": "string",
    "email": "string",
    "url": "string",
    "postal_address": "string",
    "instructions": "string"
  }
}
```

`retention` holds the instance defaults and the cap above them (a campaign's GM can keep less than the default, and nobody can keep more than the cap). `notice_contact` is `null` until an administrator publishes one. Unset text fields are `null`, never an empty string.

---

### `GET /public/site`

Returns who runs this server and a few of its numbers, for the page a visitor meets before signing in.

**Auth:** public.

**Response `200`:**
```json
{
  "server_name": "string | null",
  "operator_name": "string | null",
  "contact_email": "string | null",
  "contact_url": "string | null",
  "blurb": "string | null",
  "numbers": {
    "campaigns_running": 12,
    "sessions_played": 140,
    "running_since": "date | null"
  }
}
```

Unset text fields are `null`, never an empty string. `numbers` is `null` when the administrator turned the numbers off. `campaigns_running` counts campaigns that aren't archived or in the trash. `sessions_played` counts played sessions. `running_since` is the date of the first account. The numbers are counted at most once a minute.

---

---

## Email links

Routes for the links in Wayside Table's emails. They need no sign-in, because the person who clicks isn't signed in where the link opens. Each link carries a signed token (`t`). A `GET` only describes what the link would do, and a `POST` acts. The answer links (`/api/email/answer`) are in [Notifications](#notifications).

Every error on the stop routes is `404` with `"This link has expired. Change what you get in Settings → Notifications."`, for a bad or old token or a missing user. `what` in the responses is one of: "session times, votes, reminders and changes", "the one star, one wish ask after a session", "session recap emails", "discussion emails", "wiki suggestion emails", "GM task emails", "calendar invites" or "the weekly digest". A category Wayside Table has no label for is returned as its own key.

### `GET /api/dev/email-preview/{kind}`

Renders a sample email as HTML. It exists only on a development server.

**Auth:** public.

**Path:** `kind` is one of `invite_cancel`, `invite_request`, `notification`, `recap`, `reminder`.

**Response `200`:** the email's HTML.

**Errors:**
- `404`: `"Not Found"` outside development, or `"No such preview: '<kind>'. Known: invite_cancel, invite_request, notification, recap, reminder"` for another `kind`.

---

### `GET /api/email/stop`

Says what stopping through this link would stop. It changes nothing.

**Auth:** public. Limited to 30 requests a minute.

**Query:** `t` (required): the token.

**Response `200`:**
```json
{ "what": "discussion emails" }
```

---

### `POST /api/email/stop`

Stops the emails the token names for the person it names.

**Auth:** public. Limited to 10 requests a minute.

**Request body:**
```json
{ "t": "string" }
```

**Response `200`:** `{ "what": "..." }`, as for `GET`. The calendar invites and weekly digest switches are turned off, and any other category's email channel is turned off.

---

### `GET /api/email/stop/one-click`

Redirects a mail client that opens the header's address, instead of posting to it, to the page that asks before it stops anything. It stops nothing and isn't in the OpenAPI schema.

**Auth:** public.

**Query:** `t` (required): the token.

**Response `303`:** to `<app URL>/email/stop?t=<token>`.

---

### `POST /api/email/stop/one-click`

Is a mail app's own Unsubscribe button (RFC 8058). The `List-Unsubscribe` header names this address with the token, and the app posts `List-Unsubscribe=One-Click` as a form. The body isn't read. It makes the same stop as `POST /api/email/stop`.

**Auth:** public. Limited to 10 requests a minute.

**Query:** `t` (required): the token.

**Response `200`:** `{ "what": "..." }`.

---

### `POST /api/email/stop/undo`

Turns the emails the token names back on, to undo a stop.

**Auth:** public. Limited to 10 requests a minute.

**Request body:**
```json
{ "t": "string" }
```

**Response `200`:** `{ "what": "..." }`.

---

---

## Health

### `GET /api/meta`

What the footer needs, and nothing else. **No authentication required**: the
footer renders on the login page too.

**Response `200`:**
```json
{ "version": "4.4.1", "terms_url": "string | null" }
```

`terms_url` is this server's own terms, or `null` when it has none or the
database can't be reached. Deliberately nothing else: this isn't a place to grow an "instance info"
endpoint that tells anybody who asks how the instance is configured.

---

### `GET /health`

Liveness probe. No authentication required.

**Response `200`:**
```json
{ "status": "ok" }
```

---

### `GET /ready`

Readiness probe. No authentication required. Checks that the database and Redis answer within 3 seconds each. Load balancers and Docker health checks use it instead of `/health`.

**Response `200`:**
```json
{ "status": "ok" }
```

**Response `503`** when either can't be reached:
```json
{ "status": "unavailable", "errors": { "db": "string", "redis": "string" } }
```

`errors` holds only the checks that failed.

---

### `GET /metrics`

Prometheus metrics in the text exposition format. Not in the OpenAPI schema. A request from a private or loopback address needs no credential. Any other address must send `Authorization: Bearer <METRICS_TOKEN>`, or the route answers `403` with `"You don't have access to this."`.

---

## Error responses

All error responses follow the FastAPI default format:

```json
{ "detail": "Human-readable error message" }
```

Validation errors (422) include a `detail` array:

```json
{
  "detail": [
    {
      "type": "value_error",
      "loc": ["body", "field_name"],
      "msg": "Error message",
      "input": "submitted_value"
    }
  ]
}
```

| HTTP Status | Meaning |
|-------------|---------|
| `400` | Bad request: a rule was broken, on older routes only (see below) |
| `401` | Not authenticated: missing or expired session cookie |
| `403` | Forbidden: insufficient role (not a member / not GM / not admin) |
| `404` | Resource not found |
| `409` | Conflict: e.g. Discord ID already linked to another account |
| `422` | The request can't be accepted as it is: it fails validation, or it breaks a rule |
| `429` | Too many requests: `detail` says when to try again, and `Retry-After` gives it in seconds |
| `500` | Internal server error (details not exposed) |
| `502` | Bad gateway: upstream OIDC provider error |

**Choosing a code for a new refusal (#1670).** A request that would be refused
however often it was sent, because of what it asks for, is a `422`, whether the
schema or a rule in the code refuses it. One that is refused because of how
things stand now (someone else changed it, it's already done, it's in the
trash) is a `409`. New code doesn't answer `400`. About half the older routes
do, for the same thing a `422` means here. Clients show `detail` either way, so
those change only when the code around them does.

---

## Routes without a section of their own

Each of these is described with its feature above, or does only what its line says. A test (`tests/test_api_doc_routes.py`) keeps this document complete: a new route needs a section or a row here.

| Method and path | Who | What it does |
|---|---|---|
| `POST /api/admin/sessions/{session_id}/audio/retry` | Admin | `202`. Queues a failed recording for processing again. |
| `GET /api/admin/settings/bot/ping` | Admin | Whether the bot answers at its configured address. |
| `GET /api/bot/guilds/{guild_id}/next-session` | Bot | The server's next confirmed session, or `404`. |
| `GET /api/bot/sessions/{session_id}/summary` | Bot | The summary, once a GM has approved it for Discord, and the table note. |
| `POST /api/bot/sessions/{session_id}/notes` | Bot | `201`. Adds a line to a Discord user's own note (`/note`). |
| `PUT /api/bot/sessions/{session_id}/transcript-feedback` | Bot | Saves a member's rating of a summary's accuracy. |
| `POST /api/bot/sessions/{session_id}/lore-proposals` | Bot | `201`. Saves wiki suggestions read from a transcript. |
| `POST /api/bot/safety/submissions` | Bot | `201`. Sends a private concern to the campaign's GMs (`/concern`). |
| `GET /api/game-systems` | Signed in | The game systems, each with the optional rules of its character sheet. |
| `POST /api/campaigns/{campaign_id}/archive-suggestion/dismiss` | GM | `204`. Answers a one-shot's "archive it?" suggestion, which doesn't come back. |
| `POST /api/campaigns/{campaign_id}/clone` | GM | `202`. Starts a new campaign from this one. |
| `GET /api/campaigns/{campaign_id}/search` | Member | Searches session summaries, and transcripts for a GM. |
| `GET /api/campaigns/{campaign_id}/stored-files/{file_id}/content` | GM | A stored file at full size. |
| `POST /api/campaigns/{campaign_id}/members` | GM or owner | `201`. Adds a user as a player. |
| `GET /api/campaigns/{campaign_id}/members/{user_id}/characters` | Member | The characters a member plays. |
| `POST /api/campaigns/{campaign_id}/members/{user_id}/characters` | GM or that member | `201`. Adds a character. |
| `PATCH /api/campaigns/{campaign_id}/members/{user_id}/characters/{character_id}` | GM or that member | Changes a character. |
| `DELETE /api/campaigns/{campaign_id}/members/{user_id}/characters/{character_id}` | GM or that member | `204`. Deletes a character. If it was the active one, another takes its place. |
| `POST /api/campaigns/{campaign_id}/members/{user_id}/characters/{character_id}/activate` | GM or that member | Makes a character the active one. |
| `PUT /api/campaigns/{campaign_id}/characters/{character_id}/foundry` | GM | Links a character to a Foundry actor, or unlinks it. |
| `POST /api/campaigns/{campaign_id}/foundry/suggestions/{suggestion_id}/accept` | GM | Adds what Foundry shows to the party ledger. |
| `GET /api/campaigns/{campaign_id}/lore/{entry_id}` | Who may read the page | One wiki page, with its relationships and sessions. |
| `POST /api/campaigns/{campaign_id}/lore/{entry_id}/restore` | GM | Takes a page out of the trash. |
| `POST /api/campaigns/{campaign_id}/lore/{entry_id}/versions/{version_id}/restore` | Who may edit the page | Restores an earlier version of a page. Answers the page, with `version_id` and `undo_version_id`: restoring that one with `if_version_id={version_id}` undoes it. |
| `GET /api/campaigns/{campaign_id}/lore/{entry_id}/owners` | GM | The players who own a character's page. |
| `PUT /api/campaigns/{campaign_id}/lore/{entry_id}/owners` | GM | Replaces the players who own a character's page. |
| `GET /api/campaigns/{campaign_id}/lore/{entry_id}/notes` | Who may read the page | Your own private note on a page. |
| `PUT /api/campaigns/{campaign_id}/lore/{entry_id}/notes` | Who may read the page | Saves your own private note on a page. |
| `GET /api/campaigns/{campaign_id}/lore/{entry_id}/notes/{user_id}` | GM | A member's private note on a page. |
| `GET /api/campaigns/{campaign_id}/lore/{entry_id}/image` | Who may read the page | The page's picture. `404` when there is none, or the page isn't yours to read. |
| `DELETE /api/campaigns/{campaign_id}/lore/{entry_id}/image` | Who may edit the page | `204`. Removes the page's picture. |
| `POST /api/campaigns/{campaign_id}/lore/{entry_id}/image/from-url` | GM | Fetches a picture from a web address for the page. |
| `GET /api/campaigns/{campaign_id}/lore/{entry_id}/attachments` | Who may read the page | The page's attachments, without their contents. |
| `GET /api/campaigns/{campaign_id}/lore/{entry_id}/draft` | GM | The page's current draft, or `404`. |
| `POST /api/campaigns/{campaign_id}/lore/relationships/{relationship_id}/approve` | GM | Approves a suggested relationship. |
| `POST /api/campaigns/{campaign_id}/wiki/fill/roll` | Member | Rolls one suggested fact, or the rest of the page. Saves nothing. |
| `POST /api/campaigns/{campaign_id}/wiki/fill/company` | Member | Drafts a business and its people. Saves nothing. |
| `POST /api/campaigns/{campaign_id}/wiki/fill/save` | Member | `201`. Saves a drafted page and the pages it points at. `409` when a name is taken. |
| `GET /api/campaigns/{campaign_id}/handouts` | Member | The handouts you have been shown, grouped by session. |
| `POST /api/campaigns/{campaign_id}/reveals/{reveal_id}/revoke` | GM | Takes a shown handout back. |
| `GET /api/campaigns/{campaign_id}/names/styles` | GM | The name styles for a kind of page. |
| `POST /api/campaigns/{campaign_id}/names/describe` | GM | One line about a name, written by the campaign's AI. |
| `POST /api/sessions/{session_id}/name-options/generate` | GM | A set of names for a prep sheet. |
| `GET /api/campaigns/{campaign_id}/planning/arcs` | GM | The arcs, in order. |
| `POST /api/campaigns/{campaign_id}/planning/arcs` | GM | `201`. Adds an arc. |
| `PATCH /api/campaigns/{campaign_id}/planning/arcs/{arc_id}` | GM | Changes an arc. |
| `DELETE /api/campaigns/{campaign_id}/planning/arcs/{arc_id}` | GM | `204`. Deletes an arc. It can be restored. |
| `GET /api/campaigns/{campaign_id}/planning/sessions/{session_id}/beat-notes` | GM | A session's beat notes, and the token that shows they changed. |
| `PATCH /api/campaigns/{campaign_id}/planning/sessions/{session_id}/beat-notes` | GM | Saves a session's beat notes. |
| `POST /api/campaigns/{campaign_id}/workbench/{tool_id}/generate` | GM | Runs a GM tool. |
| `POST /api/campaigns/{campaign_id}/workbench/history/{result_id}/restore` | GM | Restores a deleted result, within a day. |
| `POST /api/prep-items/{item_id}/unpin` | GM | Unpins a prep item. |
| `POST /api/sessions/{session_id}/prep/pins/{pin_id}/pin-again` | GM | Pins it again. |
| `POST /api/sessions/{session_id}/prep/pins/{pin_id}/shelf` | GM | Puts a carried pin on the shelf. |
| `POST /api/campaigns/{campaign_id}/loot/{loot_id}/restore` | Who may remove it | Restores a removed loot line. |
| `POST /api/campaigns/{campaign_id}/xp/{xp_id}/restore` | GM | Restores a removed XP award. |
| `POST /api/campaigns/{campaign_id}/gold/{gold_id}/restore` | Who may remove it | Restores a removed gold movement. |
| `POST /api/campaigns/{campaign_id}/parties/{party_id}/members` | GM | `201`. Puts someone in a party, or moves them from another. |
| `PATCH /api/campaigns/{campaign_id}/parties/{party_id}/members/{member_id}` | GM | Corrects a member's role, joined session or note. |
| `POST /api/campaigns/{campaign_id}/reputation/{change_id}/restore` | GM | Restores a removed change of standing. |
| `POST /api/campaigns/{campaign_id}/downtime/{entry_id}/approve` | GM | Approves a downtime entry. |
| `POST /api/campaigns/{campaign_id}/downtime/{entry_id}/restore` | Who may change it | Restores a removed downtime entry. |
| `GET /api/campaigns/{campaign_id}/atlases/{atlas_id}/maps` | Member | An atlas's maps that you may see. |
| `POST /api/campaigns/{campaign_id}/atlases/{atlas_id}/maps` | GM | `201`. Adds a map to an atlas. |
| `POST /api/campaigns/{campaign_id}/atlases/{atlas_id}/restore` | GM | Takes an atlas and its maps out of the trash. |
| `GET /api/campaigns/{campaign_id}/maps/{map_id}` | Who may see the map | One map. |
| `PATCH /api/campaigns/{campaign_id}/maps/{map_id}` | GM | Changes a map's name, scale label, audience or the marker it opens from. |
| `DELETE /api/campaigns/{campaign_id}/maps/{map_id}` | GM | `204`. Moves a map to the trash. |
| `POST /api/campaigns/{campaign_id}/maps/{map_id}/restore` | GM | Takes a map out of the trash. A map whose atlas is in the trash comes back with the atlas. |
| `GET /api/campaigns/{campaign_id}/maps/{map_id}/image` | Who may see the map | The map's original picture. |
| `POST /api/campaigns/{campaign_id}/markers/{marker_id}/reveal` | GM | Shows a hidden marker to an audience. |
| `POST /api/campaigns/{campaign_id}/characters/import/pathbuilder/pdf` | Member | A new character from Pathbuilder's sheet PDF. |
| `GET /api/campaigns/{campaign_id}/lore/{entry_id}/sheet` | Who may read the page | The page's character sheet. |
| `POST /api/campaigns/{campaign_id}/lore/{entry_id}/sheet` | GM or the character's player | Makes the page's sheet. |
| `GET /api/campaigns/{campaign_id}/lore/{entry_id}/sheet/convert` | GM or the character's player | Whether the sheet can be converted to the campaign's system. |
| `POST /api/campaigns/{campaign_id}/lore/{entry_id}/sheet/convert/draft` | GM or the character's player | Asks the campaign's AI to draft the conversion. Saves nothing. |
| `POST /api/campaigns/{campaign_id}/lore/{entry_id}/sheet/convert/apply` | GM or the character's player | Converts the sheet to the accepted draft. |
| `DELETE /api/campaigns/{campaign_id}/sheets/{sheet_id}` | GM or the character's player | Discards a character that is still being started. `409` for any other. |
| `POST /api/campaigns/{campaign_id}/sheets/{sheet_id}/level-up/apply` | GM or the character's player | Takes the next level. |
| `POST /api/campaigns/{campaign_id}/sheets/{sheet_id}/rest` | GM or the character's player | Takes a rest, or previews one. |
| `GET /api/campaigns/{campaign_id}/sheets/{sheet_id}/versions` | GM or the character's player | The sheet's earlier versions. |
| `POST /api/campaigns/{campaign_id}/sheets/{sheet_id}/versions/{version_id}/restore` | GM or the character's player | Puts back an earlier version. |
| `GET /api/campaigns/{campaign_id}/sheets/{sheet_id}/export` | Who may read the sheet | The sheet as Wayside Table JSON, with only what you may read. |
| `GET /api/campaigns/{campaign_id}/sheets/{sheet_id}/reveal` | GM | What the party can read of a creature's sheet. |
| `POST /api/campaigns/{campaign_id}/sheets/{sheet_id}/reveal` | GM | Shows parts of a creature's sheet to the party. |
| `POST /api/sessions/{session_id}/approve` | GM | Approves the session's transcript and summary. |
| `POST /api/sessions/{session_id}/transcript-versions/{version_id}/put-back` | GM | Puts back an earlier version of the transcript. |
| `GET /api/sessions/{session_id}/record/stream` | GM | Live recording updates, as server-sent events. |
| `DELETE /api/sessions/{session_id}/room-recording/parts/{seq}` | GM | `204`. Deletes one part of a room recording. |
