# Quest Board — Enhancement Backlog

Tracked future improvements that are out of scope for current releases.
Each entry includes a description, implementation notes, and a priority score
(1 = highest, 5 = lowest).

---

## Integrations

### FoundryVTT Character Sheet Integration

**Priority: 3**

**Description:**
Pull character sheet data directly from an active FoundryVTT world so players
don't have to manually paste a URL. Each campaign member's sheet would be
fetched via the FoundryVTT API and displayed (or deep-linked) on the campaign
member list.

**How to implement:**
1. Expose a FoundryVTT REST API endpoint — either via the
   [foundry-rest-api](https://github.com/foundryvtt/foundryvtt-rest) module or
   a custom lightweight module that wraps `game.actors` with HTTP authentication.
2. Add a per-campaign "FoundryVTT server URL" and "API key" setting (stored in
   `app_settings`, similar to the existing Whisper/LLM config).
3. Add a background Celery task (or on-demand fetch) that queries
   `GET <foundry_url>/api/actors?name=<character_name>` and stores the response
   JSON in a new `character_sheet_data` JSONB column on `campaign_members`.
4. In the frontend, render the key fields from the JSONB blob (class, level, HP,
   etc.) in a tooltip or expandable panel on the member row.
5. A manual URL fallback (already implemented in v0.3.1) should remain for
   players not using FoundryVTT.

**Dependencies:** `character_sheet_url` column from v0.3.1; FoundryVTT instance
must be network-accessible from the Quest Board server.

---

## Bot Features

### Attendance Summary in Session-Completed Notifications

**Priority: 2**

**Description:**
When a session completes, the bot posts a grey "Session Complete" embed, but it
contains no information beyond the session title and a prompt to run `/record`.
The attendance data is already stored in `session_attendance` at this point
(populated from vote reactions during the session). Including a brief "who was
there" summary in the embed makes it immediately useful as a session record and
prompts absentees to update their attendance if it was recorded incorrectly.

**How to implement:**

1. **Backend** (`tasks/reminder_tasks.py` — `send_session_completed` task):
   Query `session_attendance` for the session before building the notify payload.
   For each record, resolve the member's Discord `user_id` via `platform_links`
   (platform = "discord"). Add two lists to `extra`:
   ```python
   extra={
       "title": ...,
       "campaign_name": ...,
       "attended": [{"display_name": "Alice"}, ...],
       "absent":   [{"display_name": "Bob"}, ...],
   }
   ```
   Members with no `platform_link` entry appear by display name only (no
   Discord mention possible). Members with no attendance record at all are
   omitted rather than guessed.

2. **Bot** (`cogs/notifications.py` — `_handle_session_completed`):
   Read `attended` and `absent` from `extra`. If both lists are non-empty,
   add two inline embed fields: "Present" (green-ish checkmark list) and
   "Absent" (grey list). If the lists are empty or missing (e.g. no
   votes were cast), omit the fields gracefully — the embed degrades to its
   current form.

**No migration required.** `session_attendance` is already populated.

**Dependencies:** Sessions cog must be stable in production.

---

### Redis Pub/Sub for Questboard → Bot Notifications

**Priority: 3**

**Description:**
Currently Questboard notifies the bot via HTTP POST to the bot's `/notify` endpoint. Switching to
Redis pub/sub would remove the need for the bot to expose an HTTP port and decouple the two
services — Questboard publishes an event to a `questboard:events` channel, and the bot maintains a
subscriber coroutine. This only makes sense if both services share the same Redis instance.

**Why deferred:** The bot is currently deployed on a separate host from Questboard. If the two
services are ever co-located in a single Docker Compose deployment sharing a Redis instance, this
becomes a low-complexity improvement.

**Implementation notes:**
- Replace `httpx.post(bot_url/notify, ...)` in Celery tasks with `redis.publish("questboard:events", json)`
- Bot adds a background `pubsub.subscribe("questboard:events")` listener at startup
- `bot_url` and `BOT_API_KEY` config becomes unnecessary for the notification path (bot → Questboard
  API calls for link lookup / link status remain HTTP)
- Consider Redis Streams instead of pub/sub if delivery-on-reconnect is needed

---


### Matrix/Element Bot Parity

**Priority: 4**

**Description:**
Replicate all Discord bot features (reaction-based voting, session recording,
attendance detection, account linking) via the Matrix protocol so groups that
use Element/Matrix instead of Discord get the same experience.

**How to implement:**
1. Build a separate `questboard-matrix-bot` service (Python with
   [matrix-nio](https://github.com/poljar/matrix-nio) or
   [mautrix-python](https://github.com/mautrix/python)).
2. The existing `/api/bot/` endpoints in Quest Board already support any
   platform — no backend changes needed beyond ensuring `platform_links`
   entries with `platform="matrix"` are handled throughout.
3. Implement the same event loop as the Discord bot: listen for reactions on
   vote messages → call `PUT /api/bot/sessions/{id}/timeslots/{slot}/vote`.
4. Session recording requires a Matrix voice bridge (e.g. Element Call) with
   an audio stream accessible to the bot — significantly harder than Discord's
   `VoiceClient`.
5. Add a "Matrix Server URL" and "Bot Token" to Admin → Bot Settings
   (new `app_settings` keys).

**Dependencies:** Discord bot (v0.2.x) should be stable before investing in
Matrix parity. Matrix voice recording is a long-term research item.

---

## UX / Frontend

### Lore Entry Full-Text Search

**Priority: 2**

**Description:**
The campaign wiki supports filtering by entry type (location, faction, NPC,
etc.) but has no text search. As a wiki grows to dozens of entries, finding a
specific NPC or location by scrolling becomes impractical. A search box that
filters by title and body content would make the wiki genuinely useful as a
reference during play.

**How to implement:**

1. **Backend** (`routers/campaigns.py` — `GET /{campaign_id}/lore`):
   Add an optional `?search=<term>` query parameter. When present, add a
   `WHERE (title ILIKE :q OR body ILIKE :q)` clause to the existing query
   (where `:q` is `f"%{term}%"`). The type filter and search compose with
   `AND`. No migration needed — `ILIKE` on existing `Text` columns.

2. **Frontend** (`pages/CampaignLore.jsx`):
   Add a search input above the type-filter chips. Debounce input by ~300 ms
   before re-fetching. Clear the search when a type filter is applied (or
   combine them — both can be active simultaneously). Show a "No results for
   '…'" empty state when the list is empty with an active search term.

**No migration required.** Pure query-layer change.

---

### Campaign Data Export

**Priority: 3**

**Description:**
There is no way to get campaign data out of Quest Board in a portable format.
GMs running a long campaign accumulate session summaries, transcripts, GM
notes, wiki entries, and milestones that are valuable beyond the app — for
archiving a completed campaign, sharing a writeup, or migrating away. A
single-click zip export gives GMs ownership of their content.

**How to implement:**

1. **Backend** — new endpoint `GET /api/campaigns/{id}/export`
   (requires GM role; uses `require_gm` dependency):
   - Builds a zip archive in memory using Python's `zipfile` module (no temp
     files on disk).
   - Streams the zip as a `StreamingResponse` with
     `Content-Disposition: attachment; filename="<campaign-name>-export.zip"`.
   - Archive layout:
     ```
     sessions/
       YYYY-MM-DD_<title>.md   # one file per non-cancelled session
     wiki/
       <type>_<title>.md       # one file per lore entry (current version only)
     milestones.md             # chronological list with dates and descriptions
     members.md                # member roster with roles and character names
     README.md                 # campaign name, game system, export date
     ```
   - Each session markdown file includes: confirmed date, title, summary,
     full transcript (if present), and public GM note. Private notes are
     excluded (they belong to individual users, not the campaign export).
   - Lore entry files include: type, title, body, and last-edited timestamp.
     Version history is excluded from the export (current state only).
   - No new Celery task needed — the export is synchronous and bounded by
     the number of sessions/entries (not expected to be large enough to
     warrant async processing).

2. **Frontend** (`pages/CampaignDetail.jsx`):
   Add an "Export campaign" button in the campaign settings section or the
   campaign header (GM only). On click, trigger the download via
   `window.location.href` or a hidden `<a>` element pointing to the export
   endpoint. No new page or modal needed.

**No migration required.** Pure read path — all data is already in the DB.

**Dependencies:** None. Can be built independently.

---

### Real-Time Recording Dashboard

**Priority: 2**

**Description:**
GMs have no visibility into the recording pipeline from the web UI. There is
no way to see which speakers are being captured during an active recording, or
to monitor processing progress without refreshing the session page and reading
a status badge. A dedicated recording page would surface live capture status
during recording and give the GM a single place to act on transcripts (approve,
retry, view party feedback) once processing completes.

**How to implement:**

The feature has two distinct phases with different data sources:

**Phase 1 — Active recording (bot owns this state)**

1. Add `GET /record/status` to the bot's aiohttp HTTP server (`main.py`).
   - Accepts `?guild_id=<id>` query parameter.
   - Returns JSON from `RecordingCog._active[guild_id]`:
     ```json
     {
       "active": true,
       "session_id": "...",
       "elapsed_seconds": 123,
       "speakers": [
         {"user_id": "123", "display_name": "Alice", "seconds_captured": 118}
       ],
       "uncaptured_members": ["Bob"]
     }
     ```
   - `seconds_captured` is derived from `buf.tell() / (SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH)`.
   - `uncaptured_members` = voice channel members whose `user_id` is not yet in `sink.audio_data`.
   - Returns `{"active": false}` when no recording is in progress for that guild.
   - Requires `X-Bot-Key` header (same auth as `/notify`).

2. Add backend proxy endpoint `GET /api/bot/guilds/{guild_id}/record/live`
   (`webapp/backend/app/routers/bot.py`, requires `get_current_user` + GM check).
   - Forwards to `{bot_url}/record/status?guild_id={guild_id}` with `X-Bot-Key`.
   - Returns the bot's JSON unchanged, or `{"active": false}` if the bot is unreachable.

**Phase 2 — Processing status (backend owns this)**

No new backend work needed — `audio_processing_status`, `audio_processing_error`,
`audio_trashed_at`, and `transcript_feedback_counts` are already on `SessionResponse`.

**Frontend — `/campaigns/:id/sessions/:id/recording` page**

- Linked from the SessionDetail page when `audio_processing_status` is set or a
  recording is active for the campaign's guild.
- Polls `GET /api/bot/guilds/{guild_id}/record/live` every 2 seconds while
  `active: true`; stops polling once the recording stops.
- Active recording panel: session title, live elapsed timer, per-speaker tiles
  (name + seconds captured), ⚠️ callout listing uncaptured channel members,
  Stop Recording button (calls `/record stop` slash command — or a new
  `POST /api/bot/guilds/{guild_id}/record/stop` proxy if a button is preferred
  over a slash command).
- Processing status panel: status badge with contextual content per state:
  - `processing` — spinner + "Transcribing…" + elapsed time since upload
  - `ready` — party feedback tally (👍/⚠️/❌), transcript preview (GM only),
    **Approve** and **Retry** buttons
  - `failed` — verbatim error message + **Retry** button
  - `trashed` — "Audio deletes in X days" countdown
  - `approved` — "Transcript archived"
- Transitions automatically from Phase 1 to Phase 2 when polling returns
  `active: false` and the session has an `audio_processing_status`.

**Optional deferred improvements**
- SSE instead of polling for processing status — backend emits an event when
  the Celery task completes.
- Word count estimate shown before approval so the GM can gauge transcript quality.

**Dependencies:** Recording pipeline (`discord-ext-voice-recv`) must be working
in production before this is worth building.

---

## Admin / Operations


### Email Digest / Weekly Summary

**Priority: 4**

**Description:**
A weekly opt-in digest email listing upcoming sessions, recent completions,
and any unresolved vote-mode sessions across all campaigns the user belongs to.

**How to implement:**
1. Add `digest_email_opt_in` boolean to `User` (alongside the existing
   `recap_email_opt_in`).
2. Add a weekly Celery Beat task (Monday 08:00 UTC) that builds per-user
   digests from campaign + session data and sends via the existing SMTP backend.
3. Add the opt-in toggle to the Profile page.
