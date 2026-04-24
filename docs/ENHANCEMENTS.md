# Quest Board Roadmap

This is the canonical roadmap for Quest Board.

Use this file for open work only.

- Add new roadmap items here.
- Remove items from here when they ship.
- Move notable completed items to `docs/ROADMAP-COMPLETED.md`.
- Use `CHANGELOG.md` for release-by-release detail.

Priority scale:

- `P1` = next up / high value
- `P2` = important, but not urgent
- `P3` = worthwhile backlog
- `P4` = long-term / speculative

---

## Near-Term

### FoundryVTT Character Sheet Integration

**Priority:** `P3`

**Why it matters:**
Character sheet URLs and notes already exist, but groups using Foundry still
have to manage those links manually. Direct Foundry integration would make the
campaign member list much richer and reduce duplication.

**Scope:**
1. Add per-campaign Foundry server URL and API key settings.
2. Fetch actor data by character name from a Foundry API endpoint.
3. Store retrieved sheet payloads on campaign members.
4. Render key stats or deep links from the stored sheet data.
5. Keep the existing manual URL + notes fallback for non-Foundry groups.

**Dependencies:**
- Existing `character_sheet_url` / `character_sheet_notes` fields
- A network-accessible Foundry instance with an API module or equivalent endpoint

---

### Recording Dashboard Refinements

**Priority:** `P2`

**Why it matters:**
The recording dashboard exists and is useful today, but does not show
voice-channel members who haven't spoken yet — GMs can't tell if someone
is silently present or simply missing.

**Scope:**
- Add `uncaptured_members` to the bot's `/record/status` response: voice-channel
  members present but not yet producing audio (cross-reference
  `voice_client.channel.members` against `sink.audio`).
- Pass the field through the backend proxy and display it on the dashboard.

**Note:** Live dashboard SSE is tracked separately below as a follow-on to the
Redis pub/sub item.

---

## Wiki and Lore

### Lore Pipeline Step 4c: Player-Editable Entries

**Priority:** `P2`

**Depends on:** Step 4 (Wiki Redesign) — shipped.

**Why it matters:**
Players often know things about their own characters and shared world-building that the
GM hasn't written up yet. Letting players propose wiki edits — with GM approval — keeps
the wiki collaborative without giving players unilateral write access to campaign canon.

**Scope:**
- Any campaign member can propose an edit to the `body` (public) section of any entry,
  or propose a new entry entirely.
- Proposals enter the existing GM review queue (same mechanism as bot proposals —
  `proposed_by_bot = false`, new `proposed_by_user_id` FK).
- GM approves or discards from the same proposals UI used for bot proposals.
- Players cannot propose edits to `gm_notes` — that field is invisible to them.
- Players cannot approve their own proposals.

---


## Frontend

### Session Dashboard Responsive Layout

**Priority:** `P2`

**Why it matters:**
The session dashboard is a single column regardless of screen width. On wide displays a lot of
space is wasted and the information density is unnecessarily low.

**Scope:**
- Reflow the session dashboard to a multi-column layout on medium and large screens.
- Likely: sidebar with campaign/session info on the left, main content area on the right.
- Ensure the layout degrades cleanly to single-column on mobile.

---

## Platform and Delivery

### Campaign Import and Restore Tooling

**Priority:** `P1`

**Why it matters:**
Campaign export now exists, but portability is still one-way. Import and
restore tooling would make exports actually useful for migrations, backups, and
disaster recovery rather than just archival.

**Scope:**
1. Define a stable import format that matches the existing export structure as
   closely as practical.
2. Add an admin- or GM-scoped import flow for restoring campaigns from an
   exported bundle.
3. Validate imports carefully and surface partial-failure errors clearly.
4. Decide whether imports always create a new campaign or can restore over an
   existing archived campaign.

**Notes:**
- Start with restore-to-new-campaign if overwrite semantics would be too risky.
- This should be treated as a data-integrity feature, not just a convenience feature.

---

### Weekly Email Digest

**Priority:** `P4`

**Why it matters:**
Recap emails already exist for recorded sessions, but there is still no
cross-campaign weekly summary for users who want a lightweight overview of
their upcoming and recently completed sessions.

**Scope:**
1. Add `digest_email_opt_in` to `User`.
2. Add a weekly Celery Beat task to build one digest per opted-in user.
3. Include upcoming sessions, recent completions, and unresolved vote-mode sessions.
4. Add the opt-in control to the Profile page.

---

### Notification Preference Granularity

**Priority:** `P2`

**Why it matters:**
Notification behavior is growing across reminders, recap emails, weekly digests,
Discord bot events, and campaign-level controls. Users need a clearer way to
decide what they receive without relying only on scattered settings.

**Scope:**
- Add a more explicit per-user notification preferences model.
- Let users control categories such as reminder emails, recap emails, weekly
  digests, and optional bot-driven nudges where applicable.
- Make campaign-level settings and user-level settings compose in a predictable way.
- Surface the effective notification behavior clearly in the Profile page.

**Notes:**
- Keep the UX simple; avoid creating a matrix of confusing toggles.
- A good rule is campaign settings enable a capability, while user settings opt
  that user in or out of receiving it.

---

### Recording and Transcript Search

**Priority:** `P3`

**Why it matters:**
Quest Board now stores summaries, transcripts, lore, notes, and milestones, but
recorded-session knowledge is still harder to retrieve than it should be.
Search across transcripts and summaries would make the campaign memory features
much more valuable during play and prep.

**Scope:**
- Add search across stored summaries and transcripts, scoped to a campaign.
- Show matching sessions with useful snippets and timestamps when available.
- Decide whether transcript search remains GM-only while summary search stays
  available to all campaign members.
- Consider whether search should eventually compose with lore and journal content.

**Dependencies:**
- Existing transcript visibility rules
- Session summary and transcript storage

---

### Redis Pub/Sub: Unified Bot ↔ Backend Messaging

**Priority:** `P2`

**Why it matters:**
Both notification directions (backend→bot and bot→backend) currently use
HTTP callbacks. Moving to Redis pub/sub removes the need for the bot to expose
an HTTP listener for notifications, and establishes the shared channel
infrastructure that the recording dashboard SSE feature depends on.

**Scope:**
- **Backend → bot:** publish notification events (session confirmed, reminder,
  etc.) to a Redis channel instead of POSTing to `/notify`; add a bot-side
  subscriber coroutine; keep HTTP for direct API calls (start/stop recording,
  attendance, etc.).
- **Bot → backend:** publish live recording state updates (new speaker,
  elapsed time) to a `recording:{guild_id}` Redis channel while a session is
  active; backend subscribes and caches latest state for the status proxy.

**When to do it:**
Bot and webapp are already co-deployed against the same Redis instance, so
there is no deployment blocker. This is the prerequisite for the recording
dashboard SSE item below.

**Dependencies:** None — bot and backend already share Redis DB 0.

---

### Recording Dashboard SSE

**Priority:** `P2`

**Depends on:** Redis Pub/Sub (above) — bot must be publishing recording state
to Redis before the backend can stream it to the browser.

**Why it matters:**
Replacing the 2-second poll with SSE means the dashboard updates the instant
something changes (new speaker, recording stopped) rather than on a fixed
interval, and eliminates constant background traffic while nothing is happening.

**Scope:**
- Add `GET /api/sessions/{id}/record/stream` SSE endpoint; subscribes to the
  `recording:{guild_id}` Redis channel and streams events to the browser.
- Replace the `setInterval` poll in `RecordingDashboard.jsx` with an
  `EventSource`; keep the pull-based status fetch as a fallback for initial
  page load and reconnects.

---

## Long-Term

### Matrix / Element Bot Parity

**Priority:** `P4`

**Why it matters:**
Quest Board already models connected accounts for more than one platform, but
the feature set is still Discord-first. Matrix parity would make the project
more portable for groups that do not use Discord.

**Scope:**
- Build a separate Matrix bot/service.
- Support linking, notifications, reaction-style voting, and attendance flows.
- Investigate whether recording support is feasible through Element Call or a
  compatible bridge before committing to full parity.

**Notes:**
- This remains a long-term research item, especially for voice recording.

---

See `docs/ROADMAP-COMPLETED.md` for the completed roadmap archive and
`CHANGELOG.md` for release detail.
