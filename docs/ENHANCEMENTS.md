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

### Frontend Test Coverage

**Priority:** `P1`

**Why it matters:**
The backend and bot both have meaningful automated test coverage, but the
frontend still relies mostly on manual verification. That makes UI refactors,
state-heavy pages, and auth-sensitive flows riskier than they need to be.

**Scope:**
- Expand the frontend test stack that now uses Vitest and React Testing Library.
- Extend coverage beyond the first shipped page tests for dashboard, campaign
  detail, and session detail into login/auth guard behavior, profile, and admin.
- Add focused tests around API error states, loading states, and permission-based UI.
- Wire the frontend tests into the normal local and CI workflows.

**Notes:**
- This should stay pragmatic: prioritize confidence around core journeys rather
  than chasing exhaustive component-level coverage.

---

### Name Generator Follow-Up

**Priority:** `P2`

**Why it matters:**
Running a session often means inventing names for NPCs, places, taverns,
factions, shops, items, or one-off background details with almost no warning.
That kind of improvisation is exactly where many GMs lose momentum. A fast
name generator would make Quest Board more useful during actual play, not just
between sessions.

**Scope:**
- Extend the shipped v1 generator beyond the current session detail panel and
  canonical-summary loop.
- Add richer presets and prompts for settlements, taverns, shops, and similar
  subtypes instead of only broad categories.
- Reuse selected names directly in lore entry creation, NPC creation, and
  other campaign data entry flows.
- Use campaign/lore context to avoid collisions with existing names where practical.
- Consider whether summary refresh should surface explicit success/warning state
  when the canonical name is saved but the recap could not be regenerated.

**Notes:**
- v1 is now in place: the GM can generate multiple options in a session,
  choose a canonical name, and feed that choice back into recap generation for
  already-recorded sessions as well as future transcript summaries.

---

### FoundryVTT Character Sheet Integration

**Priority:** `P2`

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

**Priority:** `P3`

**Why it matters:**
The recording dashboard exists and is useful today, but two parts of the
original design were intentionally deferred. Finishing them would improve live
recording visibility and reduce unnecessary polling traffic.

**Remaining work:**
- Show `uncaptured_members`: voice-channel members who are present but have not
  produced audio yet.
- Replace or augment polling with SSE for live dashboard updates.

---

## Bug Fixes

---

### Name Generator Returns 500

**Priority:** `P1`

**Why it matters:**
The name generator returns an internal server error when used. It is currently broken for all users.

**Scope:**
- Investigate the name generation endpoint and its LLM call.
- Fix the root cause (likely a prompt, response parsing, or config issue).
- Add a clear error message to the frontend if the LLM is unavailable or misconfigured.

---

## Session Summary and Discord

### Re-Post Approved Summary to Discord

**Priority:** `P2`

**Why it matters:**
The GM may edit the auto-generated summary before approving it. The Discord post made at
transcription time reflects the raw output, not the final approved version. After approval the
Discord channel should show the edited summary, not the original.

**Scope:**
- Store the Discord message ID of the auto-posted summary on the session record.
- When the GM approves the summary, call the bot to delete the old message and re-post the
  approved version.
- Handle the case where the original message was deleted or the bot lost access gracefully.

---

### Campaign Journal Auto-Update After Session

**Priority:** `P2`

**Why it matters:**
After a session is summarized, the campaign journal should automatically gain a short entry
(a condensed version of the session summary) so players can see recent events at a glance without
their own notes being pushed down.

**Scope:**
- After a summary is approved, produce a short condensed version via LLM.
- Append it to the campaign journal as a new entry attributed to the session.
- Keep the condensed entry short enough that it does not dominate player-written journal entries.
- Make the auto-entry editable by the GM like any other journal entry.

---

## Wiki and Lore

### Lore Pipeline Step 1: Async Generation Triggered by Summarisation

**Priority:** `P1`

**Why it matters:**
Lore generation currently runs synchronously in the HTTP request, causing 504
gateway timeouts on large sessions. The GM also has to manually trigger it after
approving a summary. The target flow is:

> recording → transcription → LLM summarisation → summary available for GM
> review → lore pipeline starts automatically → lore proposals available for
> GM review

The GM can approve the summary while lore generation is in progress, or wait
and review both at once.

**Scope:**
- Move lore generation into a Celery task, fired automatically when the backend
  completes summarisation (the same point the recap email is sent).
- `POST .../lore-proposals/generate` returns `202 Accepted` immediately.
- Frontend polls `GET .../lore/proposals` and surfaces a "generating…" state
  until proposals appear (or an error is stored on the task).
- Remove the manual "Propose Lore Updates" button — or demote it to a
  "Re-run" option once proposals already exist.
- Store task errors on the session record so the GM sees a clear failure message
  rather than a silent missing proposals list.

---

### Lore Pipeline Step 2: Inline Editing of Proposals Before Approval

**Priority:** `P1`

**Why it matters:**
Currently a GM can only approve or discard a bot proposal. If the LLM got
something mostly right but slightly wrong, the only option is to approve and
then immediately edit — two steps with no way to preview the result. Inline
editing before approval makes the review flow much more usable.

**Scope:**
- Add an "Edit" mode to each proposal card in the wiki proposals queue.
- Allow editing title, type, pronouns, and body in-place before approving.
- Saving the edit should update the proposal record (not approve it), so the GM
  can still discard after editing.
- This applies to both new-entry and update proposals.

---

### Lore Pipeline Step 3: Multi-Pass LLM Extraction

**Priority:** `P2`

**Why it matters:**
Passing the full session context plus all existing lore in one prompt is
expensive, prone to hallucination, and hits token limits on local models.
A multi-pass pipeline uses smaller, focused prompts and is more reliable.

**Scope:**
- **Pass 1 — Extract:** Given only the session summary/transcript, identify
  candidate lore-worthy facts (names, places, events, items, relationships)
  as raw extracts. No existing wiki context in this prompt.
- **Pass 2 — Match:** For each extract, compare against existing lore entries
  one category at a time to decide: new entry, update to existing, or already
  covered. Sets `proposed_for_entry_id` where applicable.
- **Pass 3 — Connect:** For new entries, look for relationships to existing
  lore (e.g. NPC belongs to a known faction, location is in a known region).
  Populates relationship metadata rather than body text.
- Each pass is a separate Celery task chained together. Intermediate results
  are stored so a failure in pass 2 or 3 does not lose pass 1 output.
- The existing single-pass path can remain as a fallback for simple sessions.

---

### Lore Pipeline Step 4: Campaign Wiki Redesign

**Priority:** `P3`

**Why it matters:**
The lore pipeline is only as useful as the wiki it feeds into. The current flat
list does not scale and cannot represent the "campaign Wikipedia" vision: a
living, cross-referenced knowledge base that is instantly useful during live
play, directly editable by the GM and players, and continuously enriched by the
LLM pipeline.

**Scope:**
- Move the wiki to a dedicated route (`/campaigns/:id/wiki`) with its own page.
- Add sidebar or index navigation by entry type and tag.
- Improve search: search-first layout with live filtering.
- Add ability to change the entry type of an existing lore entry (needed now
  that we have 13 categories and some existing entries were auto-mapped).
- Add relationship links between entries (NPC belongs to organization or business, location in
  region, event involves characters). This is the data model the multi-pass
  pipeline populates.
- Player-editable entries with a GM approval queue — same proposal mechanism
  already used for bot proposals, different source.
- Consider merging the NPC tracker into the wiki (see NPC Tracker ↔ Wiki Sync
  below) as part of this redesign.
- Design conversation needed before implementation. The goal is to make
  campaign knowledge instantly accessible during live play.

---

### NPC Tracker ↔ Wiki Sync

**Priority:** `P2`

**Why it matters:**
NPCs exist in two separate places: the NPC tracker (with appearance tracking) and lore entries of
type "npc" in the wiki. GMs have to maintain both manually, which leads to duplication and drift.

**Scope:**
- Decide on a single source of truth (likely merge NPC tracker into lore entries, or auto-link them).
- Option A: Make NPC tracker entries automatically create or link to an "npc" lore entry.
- Option B: Extend lore entries to carry appearance/session tracking so the tracker becomes redundant.
- Whichever approach: the UI should feel like one thing, not two.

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

**Priority:** `P2`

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

**Priority:** `P3`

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

**Priority:** `P3`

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

### Redis Pub/Sub for Quest Board to Bot Notifications

**Priority:** `P3`

**Why it matters:**
The current HTTP callback model works well, but a shared-Redis deployment could
remove the need for the bot to expose an HTTP listener for notifications.

**When to do it:**
Only if the bot and webapp are deployed together against the same Redis
instance. If they remain on separate hosts, the current HTTP approach is still
the right default.

**Scope:**
- Publish notification events to Redis instead of POSTing to `/notify`.
- Add a bot-side subscriber coroutine.
- Keep HTTP for other bot API calls unless those are redesigned separately.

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

## Roadmap Hygiene

The following are no longer tracked here because they are complete:

- lore full-text search
- campaign export
- campaign archive mode and archive / restore UX
- session completion flow reliability
- initial frontend page test coverage via Vitest and React Testing Library
- bot-proposed lore updates from session summaries and transcripts
- recording dashboard base implementation
- `/ask` campaign lore context
- lore entry version history
- attendance summary in session-completed notifications
- prior Discord bot backlog items

See `docs/ROADMAP-COMPLETED.md` for the condensed completed roadmap archive and
`CHANGELOG.md` for release detail.
