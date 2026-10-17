# Ledger API: backend capabilities with no screen

Scope read:
- `webapp/backend/app/routers/campaigns.py` (7191 lines, full)
- `webapp/backend/app/routers/sessions.py` (1979 lines, full)
- `webapp/backend/app/routers/users.py` (1302 lines, full)
- `webapp/backend/app/routers/admin.py` (1043 lines, full)
- `webapp/backend/app/routers/content_packs.py` (838 lines, full)
- `webapp/backend/app/routers/content_notices.py` (397 lines, full)
- `webapp/backend/app/routers/shelf.py` (257 lines, full)
- `webapp/backend/app/routers/series.py` (111 lines, full)
- `webapp/backend/app/routers/timeslots.py` (115 lines, full)
- `webapp/backend/app/routers/votes.py` (115 lines, full)
- `webapp/backend/app/routers/invites.py` (95 lines, full)
- `webapp/backend/app/routers/public.py` (99 lines, full)
- `webapp/backend/app/routers/calendar.py` (45 lines, full)
- `webapp/backend/app/routers/game_systems.py` (76 lines, full)
- `webapp/backend/app/main.py` (249 lines, full)
- `webapp/backend/app/routers/auth.py` (skimmed for the excluded section only — login/callback/logout/link)
- `webapp/backend/app/routers/bot.py` (skimmed for the excluded section only — bot-to-backend, out of scope)
- Schemas skimmed for settable fields: `schemas/campaign.py` (CampaignCreate/Update, MemberUpdate, CharacterCreate/Update), `schemas/session.py` (SessionCreate/Update), `schemas/user.py` (UserUpdate)
- All of `webapp/frontend/src/api/*.js` (16 files, full): campaigns, sessions, users, auth, availability, calendar, client, contentPacks, gameSystems, highlights, invites, loot, planning, series, shelf, workbench
- Frontend cross-reference reads: `pages/CampaignDetail.jsx`, `pages/WikiArticle.jsx`, `pages/Admin.jsx`, `pages/Profile.jsx`, `components/ContentPacks.jsx`, `components/CampaignAiSettings.jsx` (targeted greps + excerpts, not full read — used to confirm which schema fields have a form control)
- Grepped all of `webapp/frontend/src` for `fetch(`, `/api/`, and specific field/route names to catch calls outside `src/api/`

## Excluded (per instructions)

- **`/api/bot/*`** (`routers/bot.py`, 1579 lines) — bot-to-backend, not user-facing browser traffic.
- **Health/readiness** — `GET /health`, `GET /ready` (`main.py`).
- **Auth plumbing** — `GET /auth/login`, `GET /auth/callback`, `GET /auth/logout`, `GET /auth/link` (`routers/auth.py`) — OIDC flow, not a JSON API a screen calls.

## Main table — endpoints with no frontend caller, or only a stand-in

| Ref | Endpoint | Capability | Who | Surface | Today |
|---|---|---|---|---|---|
| API-001 | `GET /api/campaigns/{id}/npcs` | List the campaign's tracked NPCs (name, pronouns, description, tags, appearance count/sessions) | member | NO FIT → **WIKI: NPC tracker** (secondary CAMP-6, since NPC appearances feed the auto-generated "X reappeared" milestones) | `campaigns.py:2800`; no frontend export anywhere calls it |
| API-002 | `POST /api/campaigns/{id}/npcs` | Create an NPC in the tracker | GM | NO FIT → **WIKI: NPC tracker** | `campaigns.py:2817` |
| API-003 | `PATCH /api/campaigns/{id}/npcs/{npc_id}` | Edit an NPC's name/pronouns/description/tags/session appearances | GM | NO FIT → **WIKI: NPC tracker** | `campaigns.py:2847` |
| API-004 | `DELETE /api/campaigns/{id}/npcs/{npc_id}` | Delete an NPC from the tracker | GM | NO FIT → **WIKI: NPC tracker** | `campaigns.py:2871` |
| API-005 | `GET /api/campaigns/{id}/lore-trash` | List trashed wiki entries and when each is permanently purged | GM | NO FIT → **WIKI: wiki trash** (parallel to HOME-4's campaign trash; secondary WIKI-5) | `campaigns.py:3721` |
| API-006 | `POST /api/campaigns/{id}/lore/{entry_id}/restore` | Recover a trashed wiki entry before it purges | GM | NO FIT → **WIKI: wiki trash** (secondary WIKI-5) | `campaigns.py:3756` |
| API-007 | `POST /api/campaigns/{id}/lore/{entry_id}/versions/{version_id}/restore` | One-click revert a wiki entry to an earlier version (server snapshots the current state first, so the revert is itself undoable, and restores the sidebar/timeline JSON structurally) | GM | WIKI-5 (History tab) | `campaigns.py:3621`. **Not dead code, but not called either**: `WikiArticle.jsx`'s "Restore to version" button (`handleRestoreVersion`, `pages/WikiArticle.jsx:1542`) reimplements this client-side as a plain `PATCH .../lore/{entry_id}` built from the old version's fields, so the dedicated restore endpoint — with its "restoring is itself a version" guarantee — is never actually reached |
| API-008 | `GET /api/game-systems/{system_key}/reference` | Search a game system's imported reference content (feats/spells/monsters/etc. from content packs) by text, kind, level range | user (member if `campaign_id` given, for visibility) | WIKI-15 (Rules) + PREP-2 (rules & bestiary tool) | `content_packs.py:553`; content packs can be imported and managed (matched, see appendix) but nothing ever searches or browses what's inside one |
| API-009 | `GET /api/reference/{entry_id}` | Read one reference entry in full (stats, body, licence) | user | WIKI-15 + PREP-2 | `content_packs.py:586`; same gap as API-008 — imported content is write-only from the UI's perspective |
| API-010 | `GET /api/admin/ai/queue` | Live per-provider concurrency snapshot: in-use/waiting slots and estimated wait, to tell "stuck" from "just busy" during a burst | admin | ADMIN-4 (Bot, AI & hardware) | `admin.py:256` |
| API-011 | `GET /api/admin/settings/secrets-health` | Which encrypted settings (bot token, Whisper/LLM keys, SMTP password, etc.) are readable at rest vs. undecryptable — catches a restore onto a host with a different `SECRET_KEY` | admin | ADMIN-4 | `admin.py:294` |
| API-012 | `GET /api/admin/settings/summarisation` | Read the summarisation pipeline mode (`beats` verified-events vs. legacy `prose`) and what each costs | admin | ADMIN-4 | `admin.py:620` |
| API-013 | `PUT /api/admin/settings/summarisation` | Set the summarisation mode — the one-release rollback lever for the verified-beats pipeline | admin | ADMIN-4 | `admin.py:642` |
| API-014 | `GET /api/admin/campaigns` | Every campaign on the instance regardless of the admin's own membership: owner, GMs, member/session counts, Discord wiring, retention overrides, archived/deleted state | admin | ADMIN-2 | `admin.py:890`. This is the example named in the sweep brief — confirmed still true; `ADMIN-2` in `SKELETON.md` already notes "backend shipped" |
| API-015 | `PUT /api/admin/campaigns/{id}/owner` | Reassign a campaign's owner without an offer — the only recovery when an owner has disappeared | admin | ADMIN-2 (secondary CAMP-11) | `admin.py:1009`. The *only* place this is surfaced today is a sentence of plain text in the admin user-delete confirmation dialog telling the operator to call it by hand: `pages/Admin.jsx:2486` — "…an admin can reassign it with PUT /api/admin/campaigns/{id}/owner" |
| API-016 | `GET /api/content-packs/notice-contact` | Read the published rightsholder-notice contact address (for a licences page) | user | PUB-6 (secondary ADMIN-11) | `content_notices.py:197` |
| API-017 | `PUT /api/admin/content-notices/contact` | Publish/withdraw the rightsholder-notice contact address | admin | ADMIN-11 | `content_notices.py:214` |
| API-018 | `POST /api/admin/content-notices` | File a new rightsholder takedown notice (reporter, claim, targeted packs/records) | admin | ADMIN-11 | `content_notices.py:239` |
| API-019 | `GET /api/admin/content-notices` | List filed notices, newest first, filterable by status | admin | ADMIN-11 | `content_notices.py:266` |
| API-020 | `GET /api/admin/content-notices/{id}` | Read one notice's full detail and history | admin | ADMIN-11 | `content_notices.py:287` |
| API-021 | `PATCH /api/admin/content-notices/{id}` | Update a notice's status/notes/reviewer/counter-notice | admin | ADMIN-11 | `content_notices.py:301` |
| API-022 | `POST /api/admin/content-notices/{id}/actions` | Act on a notice across the instance — disable a pack, remove a pack, or remove specific records, all-or-nothing and audited | admin | ADMIN-11 | `content_notices.py:356`. **The entire rightsholder-notice workflow (API-016 through API-022) has zero UI.** The one *content* action it enables — disabling a pack with a reason — already exists as its own control in `ContentPacks.jsx` (`disablePack`, matched); the notice file itself (who complained, what they claimed, counter-notices, the audit trail of what was done about it) is backend-only |
| API-023 | `PUT /api/sessions/{id}/character-overrides/{user_id}` | Pin (or clear) which character a member was running for *this specific* session, so a later cast/character swap doesn't retroactively relabel an old recording | GM | SESS-4 | `sessions.py:1626`. `SKELETON.md`'s SESS-4 row already lists "character pin (#422)" as if it exists today — it does not; there is no caller anywhere in the frontend |
| API-024 | `GET /api/sessions/{id}/summarisation-runs` | Every summarisation run for a session, newest first (only the *latest* run is fetched today via a separate endpoint) | GM | SESS-4 | `sessions.py:1664`; `fetchLatestSummarisationRun` (matched) covers `.../latest` only |
| API-025 | `GET /api/sessions/{id}/transcript-qa/speakers` | Per-speaker transcript stats (segment counts vs. spoken duration) for spotting a speaker whose track under-transcribed | GM | SESS-4 | `sessions.py:1955` |
| API-026 | `GET /api/sessions/{id}/timeslots` | List a session's time slots as a standalone read | member | SESS-1 | `timeslots.py:66`. Lower-severity: `SessionResponse` already embeds `time_slots` on the session-detail fetch, so nothing is missing from the UI — this dedicated endpoint is simply never reached |
| API-027 | `POST /api/sessions/{id}/audio/approve` | Deprecated shim for `POST /api/sessions/{id}/approve` (content approval), kept only so old bookmarks/clients don't 404 | GM | SESS-4 | `sessions.py:1108`; the code comment in `api/sessions.js:166-171` explains there is deliberately no wrapper for it. Not a design gap — `approveSessionContent` (matched) is the real, current path |

## Matched endpoints

Compact list, `METHOD path → file`. Grouped by backend router; frontend wiring confirmed via `webapp/frontend/src/api/*.js` and targeted greps (noted inline where the call is a direct `fetch`/href/`EventSource` rather than an `api/*.js` wrapper).

### `routers/campaigns.py` → `api/campaigns.js` (unless noted)
```
GET    /api/campaigns/transcription-languages
GET    /api/campaigns
POST   /api/campaigns
POST   /api/campaigns/import
POST   /api/campaigns/join
GET    /api/campaigns/{id}
PATCH  /api/campaigns/{id}
POST   /api/campaigns/{id}/discord-test
DELETE /api/campaigns/{id}
GET    /api/campaigns/trash/mine
POST   /api/campaigns/{id}/undelete
POST   /api/campaigns/{id}/archive
POST   /api/campaigns/{id}/restore
GET    /api/campaigns/{id}/invites            → api/invites.js
POST   /api/campaigns/{id}/invites            → api/invites.js
DELETE /api/campaigns/{id}/invites/{invite_id} → api/invites.js
PUT    /api/campaigns/{id}/join-approval      → api/invites.js
GET    /api/campaigns/{id}/join-requests      → api/invites.js
POST   /api/campaigns/{id}/join-requests/{id}/approve → api/invites.js
POST   /api/campaigns/{id}/join-requests/{id}/decline → api/invites.js
GET    /api/campaigns/{id}/ownership/offer
POST   /api/campaigns/{id}/ownership/offer
DELETE /api/campaigns/{id}/ownership/offer
POST   /api/campaigns/{id}/ownership/accept
POST   /api/campaigns/{id}/ownership/decline
DELETE /api/campaigns/{id}/members/me
PUT    /api/campaigns/{id}/members/{user_id}/role
GET    /api/campaigns/{id}/members/search
GET    /api/campaigns/{id}/search
POST   /api/campaigns/{id}/members
GET    /api/campaigns/{id}/members
GET    /api/campaigns/{id}/unlinked-members
POST   /api/campaigns/{id}/unlinked-members/{id}/assign
PATCH  /api/campaigns/{id}/members/{user_id}
DELETE /api/campaigns/{id}/members/{user_id}
GET    /api/campaigns/{id}/members/{user_id}/characters   (embedded in fetchMembers; no standalone caller needed)
POST   /api/campaigns/{id}/members/{user_id}/characters
PATCH  /api/campaigns/{id}/members/{user_id}/characters/{cid}
DELETE /api/campaigns/{id}/members/{user_id}/characters/{cid}
POST   /api/campaigns/{id}/members/{user_id}/characters/{cid}/activate
POST   /api/campaigns/{id}/members/{member_id}/erase-recordings
GET    /api/campaigns/{id}/next-session
GET    /api/campaigns/{id}/availability        → api/availability.js
GET    /api/campaigns/{id}/my-notes
GET    /api/campaigns/{id}/analytics
POST   /api/campaigns/{id}/analytics/share-token
DELETE /api/campaigns/{id}/analytics/share-token
GET    /public/analytics/{share_token}         → api/campaigns.js (fetchPublicAnalytics)
GET    /api/campaigns/{id}/milestones
POST   /api/campaigns/{id}/milestones
PATCH  /api/campaigns/{id}/milestones/{id}
DELETE /api/campaigns/{id}/milestones/{id}
GET    /api/campaigns/{id}/lore
POST   /api/campaigns/{id}/lore
GET    /api/campaigns/{id}/lore/relationships
GET    /api/campaigns/{id}/lore/relationships/proposals
POST   /api/campaigns/{id}/lore/relationships
PATCH  /api/campaigns/{id}/lore/relationships/{id}
DELETE /api/campaigns/{id}/lore/relationships/{id}
POST   /api/campaigns/{id}/lore/relationships/{id}/approve
GET    /api/campaigns/{id}/lore/proposals
GET    /api/campaigns/{id}/lore/{entry_id}
GET    /api/campaigns/{id}/lore/{entry_id}/versions
GET    /api/campaigns/{id}/lore/{entry_id}/owners
PUT    /api/campaigns/{id}/lore/{entry_id}/owners
PATCH  /api/campaigns/{id}/lore/{entry_id}
DELETE /api/campaigns/{id}/lore/{entry_id}
POST   /api/campaigns/{id}/lore/{entry_id}/image
POST   /api/campaigns/{id}/lore/{entry_id}/image/from-url
DELETE /api/campaigns/{id}/lore/{entry_id}/image
POST   /api/campaigns/{id}/lore/{entry_id}/approve
GET    /api/campaigns/{id}/wiki/convert-stats/queue
POST   /api/campaigns/{id}/lore/{entry_id}/drafts
GET    /api/campaigns/{id}/lore/{entry_id}/draft
PATCH  /api/campaigns/{id}/lore/{entry_id}/drafts/{id}
POST   /api/campaigns/{id}/lore/{entry_id}/drafts/{id}/iterate
POST   /api/campaigns/{id}/lore/{entry_id}/drafts/{id}/approve
POST   /api/campaigns/{id}/lore/{entry_id}/drafts/{id}/reset
DELETE /api/campaigns/{id}/lore/{entry_id}/drafts/{id}
POST   /api/campaigns/{id}/lore/{entry_id}/append-draft
POST   /api/campaigns/{id}/lore/{entry_id}/regenerate-summary
GET    /api/campaigns/{id}/storyline
PATCH  /api/campaigns/{id}/storyline
POST   /api/campaigns/{id}/storyline/regenerate
POST   /api/campaigns/{id}/storyline/append
GET    /api/campaigns/{id}/session-title-suggestions
POST   /api/campaigns/{id}/session-title-suggestions/generate
GET    /api/campaigns/{id}/export
POST   /api/campaigns/{id}/planning/prefetch-names   → api/planning.js
POST   /api/campaigns/{id}/planning/names/{category} → api/planning.js
GET    /api/campaigns/{id}/planning/arcs             → api/planning.js
POST   /api/campaigns/{id}/planning/arcs             → api/planning.js
PATCH  /api/campaigns/{id}/planning/arcs/{id}        → api/planning.js
DELETE /api/campaigns/{id}/planning/arcs/{id}        → api/planning.js
GET    /api/campaigns/{id}/planning/sessions/{sid}/beat-notes  → api/planning.js
PATCH  /api/campaigns/{id}/planning/sessions/{sid}/beat-notes  → api/planning.js
GET    /api/campaigns/{id}/planning/threads          → api/planning.js
POST   /api/campaigns/{id}/planning/threads          → api/planning.js
PATCH  /api/campaigns/{id}/planning/threads/{id}     → api/planning.js
DELETE /api/campaigns/{id}/planning/threads/{id}     → api/planning.js
GET    /api/campaigns/{id}/quests                    → api/planning.js
GET    /api/campaigns/{id}/highlights                → api/highlights.js
GET    /api/campaigns/{id}/loot            → api/loot.js
POST   /api/campaigns/{id}/loot            → api/loot.js
PATCH  /api/campaigns/{id}/loot/{id}       → api/loot.js
POST   /api/campaigns/{id}/loot/{id}/transfer → api/loot.js
DELETE /api/campaigns/{id}/loot/{id}       → api/loot.js
GET    /api/campaigns/{id}/xp              → api/loot.js
POST   /api/campaigns/{id}/xp              → api/loot.js
DELETE /api/campaigns/{id}/xp/{id}         → api/loot.js
GET    /api/campaigns/{id}/gold            → api/loot.js
POST   /api/campaigns/{id}/gold            → api/loot.js
DELETE /api/campaigns/{id}/gold/{id}       → api/loot.js
GET    /api/campaigns/{id}/loot-totals     → api/loot.js
GET    /api/campaigns/{id}/workbench/history                  → api/workbench.js
GET    /api/campaigns/{id}/workbench/history/{id}             → api/workbench.js
POST   /api/campaigns/{id}/workbench/history/{id}/pin         → api/workbench.js
POST   /api/campaigns/{id}/workbench/history/{id}/unpin       → api/workbench.js
DELETE /api/campaigns/{id}/workbench/history/{id}              → api/workbench.js
POST   /api/campaigns/{id}/workbench/{tool_id}/generate        → api/workbench.js
POST   /api/campaigns/{id}/workbench/{tool_id}/prefetch        → api/workbench.js
POST   /api/campaigns/{id}/workbench/{tool_id}/draw            → api/workbench.js
GET    /api/campaigns/{id}/ai-settings
PUT    /api/campaigns/{id}/ai-settings
DELETE /api/campaigns/{id}/ai-settings
POST   /api/campaigns/{id}/ai-settings/test-llm
POST   /api/campaigns/{id}/ai-settings/test-asr
```

### `routers/sessions.py` → `api/sessions.js` (unless noted)
```
GET    /api/campaigns/{id}/sessions
POST   /api/campaigns/{id}/sessions
GET    /api/sessions/{id}
PATCH  /api/sessions/{id}
DELETE /api/sessions/{id}
POST   /api/sessions/{id}/confirm
POST   /api/sessions/{id}/reopen-for-voting
POST   /api/sessions/{id}/complete
POST   /api/sessions/{id}/uncomplete
POST   /api/sessions/{id}/uncancel
POST   /api/sessions/{id}/lore-proposals/generate
POST   /api/sessions/{id}/name-options/generate
POST   /api/sessions/{id}/canonical-names        → api/sessions.js and api/planning.js (both export it)
GET    /api/sessions/{id}/my-notes
PUT    /api/sessions/{id}/my-note
GET    /api/sessions/{id}/attendance
PUT    /api/sessions/{id}/attendance/{user_id}
GET    /api/sessions/{id}/rsvps
PUT    /api/sessions/{id}/rsvp
GET    /api/sessions/{id}/attendance-proposals
POST   /api/sessions/{id}/attendance-proposals/apply
DELETE /api/sessions/{id}/attendance-proposals
POST   /api/sessions/{id}/approve
POST   /api/sessions/{id}/unapprove
GET    /api/sessions/{id}/highlights       → api/highlights.js
POST   /api/sessions/{id}/highlights       → api/highlights.js
PATCH  /api/sessions/{id}/highlights/{id}  → api/highlights.js
DELETE /api/sessions/{id}/highlights/{id}  → api/highlights.js
POST   /api/sessions/{id}/audio/retry
GET    /api/sessions/{id}/calendar.ics     → direct <a href>, pages/SessionDetail.jsx:2533
GET    /api/sessions/{id}/record/live
GET    /api/sessions/{id}/record/stream    → direct EventSource, components/RecordingPanel.jsx:163
POST   /api/sessions/{id}/record/start
POST   /api/sessions/{id}/record/stop
GET    /api/sessions/{id}/loot             → api/loot.js
GET    /api/sessions/{id}/xp               → api/loot.js
GET    /api/sessions/{id}/gold             → api/loot.js
GET    /api/sessions/{id}/summarisation-runs/latest
GET    /api/sessions/{id}/event-log
POST   /api/sessions/{id}/summarisation-runs/{run_id}/recompose
GET    /api/sessions/{id}/summary-recompose
POST   /api/sessions/{id}/summarisation-runs/{run_id}/restore-previous-summary
```

### `routers/users.py`
```
GET    /api/me                          → api/auth.js
GET    /api/me/attention                → api/users.js
DELETE /api/me                          → api/auth.js
GET    /api/me/platform-links           → api/users.js
POST   /api/me/platform-links           → api/users.js
DELETE /api/me/platform-links/{platform} → api/users.js
PATCH  /api/me                          → api/auth.js
GET    /api/me/calendar-feed            → api/calendar.js
POST   /api/me/calendar-feed            → api/calendar.js
DELETE /api/me/calendar-feed            → api/calendar.js
GET    /api/me/availability             → api/availability.js
PUT    /api/me/availability             → api/availability.js
GET    /api/me/absences                 → api/availability.js
POST   /api/me/absences                 → api/availability.js
DELETE /api/me/absences/{id}            → api/availability.js
GET    /api/admin/users                 → api/auth.js
PATCH  /api/admin/users/{id}/admin      → api/auth.js
DELETE /api/admin/users/{id}            → api/auth.js
GET    /api/admin/users/{id}/details    → api/sessions.js
GET    /api/admin/audit-log             → api/sessions.js
GET    /api/admin/settings/notifications → api/sessions.js
POST   /api/admin/settings/notifications/test-email → api/sessions.js
PUT    /api/admin/settings/notifications → api/sessions.js
GET    /api/settings/instance           → api/users.js
GET    /api/admin/settings/bot          → api/users.js
PUT    /api/admin/settings/bot          → api/users.js
POST   /api/admin/settings/bot/regenerate-key → api/users.js
GET    /api/admin/settings/bot/ping     → api/users.js
POST   /api/admin/settings/bot/test-notify → api/users.js
POST   /api/admin/settings/llm/test     → api/users.js
POST   /api/admin/settings/whisper/test → api/users.js
```

### `routers/admin.py` → `api/sessions.js` (unless noted)
```
GET    /api/admin/recordings
POST   /api/admin/sessions/{id}/audio/restore
POST   /api/admin/sessions/{id}/audio/retry
GET    /api/admin/settings/audio-retention
PUT    /api/admin/settings/audio-retention
GET    /api/admin/settings/retention
PUT    /api/admin/settings/retention
GET    /api/admin/backup/config
PUT    /api/admin/backup/config
GET    /api/admin/backup/logs
POST   /api/admin/backup/run
GET    /api/admin/settings/lore-pipeline
PUT    /api/admin/settings/lore-pipeline
GET    /api/admin/ai/capabilities       → api/users.js
POST   /api/admin/ai/preflight          → api/users.js
GET    /api/admin/ai/preflight          → api/users.js
GET    /api/admin/ai/usage              → api/users.js
GET    /api/admin/ai/usage/campaigns/{id} → api/users.js
```

### `routers/content_packs.py` → `api/contentPacks.js`
```
GET    /api/content-packs/affirmation
GET    /api/content-packs/formats
GET    /api/content-packs
GET    /api/admin/content-packs/starters
POST   /api/admin/content-packs/starters/{key}
POST   /api/admin/content-packs
GET    /api/admin/content-packs/{id}
DELETE /api/admin/content-packs/{id}
POST   /api/admin/content-packs/{id}/disable
POST   /api/admin/content-packs/{id}/enable
GET    /api/admin/content-packs/{id}/export       → direct <a href>, components/ContentPacks.jsx:572
POST   /api/campaigns/{id}/content-packs
GET    /api/campaigns/{id}/content-packs/{id}
DELETE /api/campaigns/{id}/content-packs/{id}
GET    /api/campaigns/{id}/content-packs/{id}/export → direct <a href>
```

### `routers/votes.py`, `routers/timeslots.py`, `routers/series.py`, `routers/shelf.py`, `routers/invites.py`, `routers/public.py`, `routers/game_systems.py`, `routers/calendar.py`
```
GET    /api/sessions/{id}/votes                     → api/sessions.js
PUT    /api/sessions/{id}/timeslots/{sid}/vote       → api/sessions.js
DELETE /api/sessions/{id}/timeslots/{sid}/vote       → api/sessions.js
POST   /api/sessions/{id}/timeslots                  → api/sessions.js
DELETE /api/sessions/{id}/timeslots/{sid}            → api/sessions.js
POST   /api/campaigns/{id}/series                    → api/series.js
GET    /api/campaigns/{id}/series                    → api/series.js
PATCH  /api/series/{id}                              → api/series.js
DELETE /api/series/{id}                              → api/series.js
POST   /api/sessions/{id}/detach-series              → api/series.js
GET    /api/sessions/{id}/shelf                      → api/shelf.js
POST   /api/sessions/{id}/shelf                      → api/shelf.js
PATCH  /api/sessions/{id}/shelf/{cid}                → api/shelf.js
POST   /api/sessions/{id}/shelf/{cid}/pin            → api/shelf.js
POST   /api/sessions/{id}/shelf/{cid}/unpin          → api/shelf.js
POST   /api/sessions/{id}/shelf/copy-from/{sid}      → api/shelf.js
POST   /api/sessions/{id}/shelf/{cid}/promote        → api/shelf.js
GET    /api/sessions/{id}/shelf/cold-open            → api/shelf.js
POST   /api/sessions/{id}/shelf/{cid}/reveal         → api/shelf.js
GET    /api/sessions/{id}/revealed                   → api/shelf.js
POST   /api/sessions/{id}/revealed/{rid}/revoke      → api/shelf.js
DELETE /api/sessions/{id}/shelf/{cid}                → api/shelf.js
GET    /api/invites/{code}                           → api/invites.js
GET    /public/analytics/{token}                     → api/campaigns.js
GET    /api/game-systems                             → api/gameSystems.js
GET    /api/game-systems/{id}/schema                 → api/gameSystems.js
GET    /calendar/feed/{token}.ics                    → surfaced as a copyable webcal URL, pages/Profile.jsx (not fetched by frontend JS — the point of the endpoint is external calendar-client subscription)
```

## Surfaces found

Frontend files opened to confirm wiring (this is an API sweep, not a UI sweep — these are the pages/components consulted, not an exhaustive UI inventory):

- `pages/CampaignDetail.jsx` — campaign settings form (confirmed every `CampaignUpdate` field has a control), NPC/lore-trash grep (confirmed absent)
- `pages/WikiArticle.jsx` — Read/History tabs, the version-restore button that bypasses API-007
- `pages/Admin.jsx` — the admin console: users, bot/AI settings, backup, retention, lore pipeline; the one-line text mention of API-015
- `pages/Profile.jsx` — the calendar-feed URL display, `UserUpdate` fields
- `components/ContentPacks.jsx` — pack import/disable/enable/export/remove (member, admin and GM variants)
- `components/CampaignAiSettings.jsx` — per-campaign AI override form
- `components/RecordingPanel.jsx` — the direct `EventSource` to `/record/stream`
- `pages/SessionDetail.jsx` — the direct `<a href>` to `/calendar.ics`

## NO FIT

- **API-001 to API-004** (`GET/POST/PATCH/DELETE /api/campaigns/{id}/npcs...`) — the NPC tracker (a structured roster with name/pronouns/tags/session appearances, separate from wiki NPC-type lore entries) has no obvious home in `SKELETON.md`. It is closest to `WIKI-2` (Browse a group → People) since an NPC row is conceptually a person, but the tracker's actual output today is only ever *read indirectly* — through the auto-generated "X reappeared" milestone entries on `CAMP-6`. A redesign should decide whether this becomes its own People-list view or is folded into wiki People entries outright (in which case the standalone `NPC` model and these four routes may be worth retiring rather than building a screen for).
- **API-005, API-006** (`GET /api/campaigns/{id}/lore-trash`, `POST .../lore/{entry_id}/restore`) — wiki entries can be soft-deleted (`DELETE /lore/{entry_id}`, matched — the Delete button on an article) but nothing in the skeleton names a place to see or recover what's in that trash. `HOME-4` is the closest analogue (campaign-level trash/restore) but is scoped to whole campaigns, not wiki entries within one.

## Notes for the designer

- `GET /api/admin/campaigns` (API-014) is the sweep brief's own worked example — confirmed still true: full metadata (owner, GMs, session/member counts, Discord health, retention overrides) with zero UI. `ADMIN-2` already anticipates this ("backend shipped").
- The rightsholder-notice workflow (API-016–API-022, all of `routers/content_notices.py`) is a complete admin feature — file a notice, track its status and counter-notice, act on it (disable/remove pack or records), all audited — with **no UI at all**, not even a stub. Don't let `ContentPacks.jsx`'s "Disable pack" reason field (which is real and wired) be mistaken for this; it's a different, smaller action that happens to overlap in purpose.
- `SKELETON.md`'s `SESS-4` row lists "character pin (#422)" as something that exists on the session GM-review page today. It does not — `PUT /sessions/{id}/character-overrides/{user_id}` (API-023) has no caller anywhere. Whoever mocks `SESS-4` should not assume this control already exists to copy from.
- Two content-pack read endpoints (`GET /game-systems/{key}/reference`, `GET /reference/{id}` — API-008, API-009) mean a GM can import a whole rulebook pack and manage its lifecycle (enable/disable/export) but can never search or open anything inside it from the app. This is the single largest "built the pipe, not the tap" gap found.
- The wiki's "Restore to version" button (API-007) doesn't call the backend's dedicated restore endpoint — it manually rebuilds the old fields and does a normal save instead. Functionally similar today, but it means a future backend change to what "restoring a version" does (the docstring specifically calls out that a restore snapshots current state as its own undoable version) won't be reflected in what the button actually does unless someone notices this and rewires it.
- Only the *latest* summarisation run is ever shown to a GM (`fetchLatestSummarisationRun`); the full run history (API-024) and per-speaker transcript QA stats (API-025) are GM-only diagnostic surfaces that exist purely in the API today.
- `POST /sessions/{id}/audio/approve` (API-027) is a deliberate, documented deprecated shim — not a gap. Don't design a control for it; `approve`/`unapprove` (both matched) are the real, current actions.
- `GET /sessions/{id}/timeslots` (API-026) is functionally redundant, not missing — `SessionResponse.time_slots` already carries this on every session-detail load. Low priority.
- No genuine "settable field with no control" gaps turned up in the schemas checked (`CampaignCreate`/`Update`, `MemberUpdate`, `CharacterCreate`/`Update`, `UserUpdate`, `BotSettingsRequest`, `CampaignAiSettingsRequest`, `RetentionPolicyRequest`, `BackupConfigRequest`) — every field on each has a matching form control. The gaps in this sweep are entirely at the endpoint level, not the field level.
- `GET /admin/ai/queue`, `GET /admin/settings/secrets-health`, and `GET/PUT /admin/settings/summarisation` (API-010 to API-013) are three independent admin diagnostic/config surfaces bundled into `ADMIN-4` by this sweep for lack of a better fit — a mockup may want to split "AI queue health", "secrets health", and "summarisation mode" into distinct panels rather than one crowded screen.

