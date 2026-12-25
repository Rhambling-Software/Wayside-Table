# The shared screen: a TV or tablet the whole table reads (#1552)

v5.4.0 "In-Person Tables" (D396). Drawn as TABLE-3 in lane 4 (`?only=t3`):
waiting to be paired, paired and showing a handout, lost contact. Later faces
(turns #1553, lines and veils #1555) build on this one. This file is the
contract between the backend and the frontend. Wording follows
`docs/design/wording/FRAMEWORK.md` (D391).

## What happens

1. On the TV or tablet, someone opens **`/screen`**. It works without signing
   in. Wayside Table makes a screen and shows its **pairing code** (6 characters,
   shown as `K7Q-4MX`), large enough to read across a room, with "Type this on
   your device to show things here" and "Table mode → Show on a screen".
2. The GM, in Table mode, chooses **Show on a screen** and types the code. The
   screen is now paired to that session and shows "Nothing shown yet." until
   the GM shows something. The screen has **no controls of its own**.
3. Revealing a card offers **The shared screen** as a target, beside Players'
   screens and Discord, while a screen is paired (D36: no option for nothing).
   The screen shows the newest reveal to it. Taking that back clears the
   screen: the one before it doesn't come up again (D410).
4. A screen that can't reach Wayside Table keeps the last thing up and, after
   30 s, adds "Lost contact with Wayside Table. Still showing the last thing."
5. The GM sees each paired screen in the Show on a screen dialog ("Screen 1,
   paired at 9:02 PM CST") with **Unpair**. A screen is unpaired automatically
   12 hours after its session is marked played or canceled.

## Data (one migration, revising `e1541a1b2c3d`)

`table_screens`: `id` UUID PK; `token_hash` TEXT NOT NULL UNIQUE (sha256 of
the screen's secret, never the secret); `code` TEXT NULL (unique while not
null; cleared when paired or expired); `code_expires_at` TIMESTAMPTZ NULL
(10 minutes after creation); `session_id` FK sessions ON DELETE CASCADE NULL
(set when paired); `paired_at`, `paired_by_id` (FK users ON DELETE SET NULL);
`number` INT NULL (Screen 1, 2… within the session); `last_seen_at`;
`created_at`; `revoked_at` NULL. `shelf_reveals.targets` gains the value
`screen` (`REVEAL_TARGETS`).

A sweep (Celery Beat, hourly) deletes screens never paired whose code expired
more than a day ago, and revokes screens 12 h after their session ended.

## API

### The screen (no user; `X-Screen-Token: <secret>`)

| Method and path | Answer |
|---|---|
| `POST /api/screens` | 201 `{screen_id, token, code, code_expires_at}`. Rate-limited per client IP (10 a minute, 30 an hour). |
| `GET /api/screens/me` | `{paired: false, code, code_expires_at}` before pairing (a fresh code once the old one expires); after: `{paired: true, campaign_name, session_title, showing: {id, kind, title, player_text, revealed_at} \| null, turns, lines: {lines, veils} \| null, paused}`. 401 when the token is unknown or revoked; the page then starts again with a new screen. |

- The token is 32 random bytes, URL-safe; the page keeps it in `localStorage`
  so a reload stays paired. Only its sha256 is stored.
- `showing` is the newest reveal of the paired session whose targets include
  `screen`, or null once that one is revoked (D410): frozen title and player text only, never
  GM-only fields, member names or anything else of the campaign.
- `last_seen_at` is touched at most once a minute.
- Errors are `{"detail": ...}`.

### The GM (`get_session_for_gm`)

| Method and path | Body | Answer |
|---|---|---|
| `POST /api/sessions/{id}/screens` | `{code}` | 201 `Screen` |
| `GET /api/sessions/{id}/screens` | | `{screens: [Screen], lines_shown}` (not revoked) |
| `POST /api/sessions/{id}/screens/lines` | | `{lines_shown: true}`; 409 with no paired screen |
| `DELETE /api/sessions/{id}/screens/lines` | | 204 |
| `POST /api/sessions/{id}/break` | | `{break_started_at}` |
| `DELETE /api/sessions/{id}/break` | | 204 |
| `DELETE /api/sessions/{id}/screens/{screen_id}` | | 204 |

`Screen` = `{id, number, paired_at, last_seen_at}`.

- Pairing: the code is matched case-insensitively, without its dash, against
  unexpired, unpaired screens; it is single use. A wrong or expired code is
  404 "Wayside Table can't find a screen showing that code. Check the code on the
  screen." Pairing attempts are rate-limited per GM (10 a minute).
- Pairing needs a confirmed or in-progress session (D10), like recording.
- `POST /api/sessions/{id}/shelf/.../reveal` (the existing reveal route)
  accepts `screen` in `targets` only while the session has a paired screen;
  otherwise 409 "No screen is paired with this session."

## Frontend

- `/screen` (`pages/screen/SharedScreen.jsx`): public route, outside the app
  shell, dark always, 16:9-friendly, the `.ss` look from the drawing. Polls
  `GET /api/screens/me` every 3 s while paired (every 5 s before), and on focus
  and visibility. Pairing code, then the shown handout (kind, title, text), the
  lost-contact bar after 30 s of failures. Screen Wake Lock where supported.
- Table mode: **Show on a screen** in the GM's table bar opens a dialog: a code
  field (6 characters, the dash optional), **Pair**, and the list of paired
  screens with **Unpair**. The reveal dialog offers **The shared screen** while
  one is paired. The Shown strip names it "The shared screen" (already in
  `ShownStrip.jsx` TARGET_WORDS).
- CATALOGUE row; the drawing is TABLE-3.

## Frontend additions (as built)

- `showing.kind` is the reveal's stored kind (`handout`, `stat_block`), shown
  through a word map ("Handout", "Stat block"); the page prints it uppercase
  as the drawing does.
- The stat-block reveal (`RevealByField`) offers "The shared screen" when the
  sheet route's `targets` lists `screen` (only while a screen is paired).
- `/screen` is a sibling of the app's root route in `App.jsx`, so it has no
  `AuthProvider` (no `/api/me` probe) and no 401 can redirect it to sign-in.
  Its calls send no cookie and set `handleUnauthorized: false`.
- The page keeps its token in `localStorage` under `qb.screen.token`.
- The frontend sends the pairing code upper case with no dash (`K7Q4MX`);
  the backend still accepts any case and a dash.
- `GET /api/sessions/{id}/screens` is read when Table mode opens and after
  every pair or unpair; the reveal dialog starts with `screen` ticked while
  one is paired.
- The "paired at" time is the campaign's zone (`session.campaign_timezone`)
  with its zone label.
