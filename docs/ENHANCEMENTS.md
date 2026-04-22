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

### Lore Pipeline Step 3: Multi-Pass LLM Extraction

**Priority:** `P2`

**Why it matters:**
The current single-pass design asks the LLM to extract, deduplicate, and format
proposals all at once against a potentially large context. This hits token limits
on local models, produces lower-quality results, and loses all work if the
request fails. A chunked multi-pass pipeline uses small focused prompts, scales
to sessions of any length, and checkpoints intermediate results so a failure at
any stage does not lose prior work.

**Design (Option D — chunked extract + per-category match):**

- **Phase 1 — Chunk:** Split the transcript (and/or summary) into overlapping
  ~4000-token segments at natural sentence/paragraph boundaries. For short
  sessions this produces 1–2 chunks; for long sessions it scales gracefully.
  Chunking is a pure utility function, easy to test in isolation.

- **Phase 2 — ChunkExtract (one Celery task per chunk, run in parallel):**
  Each chunk is passed to the LLM with a lightweight extraction prompt. No
  existing lore context — just "what lore-worthy facts are in this text?"
  Returns raw candidate extracts (name, type, brief description) as JSON.
  Results are stored to the DB before the next phase fires.

- **Phase 3 — DeduplicateExtracts (one task):**
  Merges all per-chunk extracts, collapses duplicates (same entity mentioned
  in multiple chunks), and produces a clean candidate list. This pass also
  catches the common case of an NPC mentioned in both the first and last hour
  being extracted twice.

- **Phase 4 — MatchByCategory (one task per lore type present in extracts):**
  Each task receives only the candidates for one category and only the existing
  lore entries of that type. Decides: new entry, update to existing (sets
  `proposed_for_entry_id`), or already fully covered (skip). Keeps prompts
  small regardless of total lore library size. Tasks run in parallel.

- **Phase 5 — Consolidate (one task):**
  Collects all match results, applies a final deduplication pass, writes
  `LoreEntry` proposals to the database, and updates `lore_generation_status`
  to `ready` (or `failed` with a stored error).

**Celery structure:**
```
chunk_extract × N  ──┐
chunk_extract × N  ──┤
                     ▼
              deduplicate_extracts
                     │
     ┌───────────────┼───────────────┐
     ▼               ▼               ▼
match_npc      match_settlement  match_artifact  …
     └───────────────┼───────────────┘
                     ▼
              consolidate_proposals
```
Each task stores its output to the DB before the next fires. A power failure
or crash at any stage only loses the current task; all prior work is preserved.

**Fallback:**
An admin toggle in Application Settings selects single-pass (current behaviour)
or multi-pass (default). Single-pass remains available for lightweight use cases
or debugging.

**Intermediate status:**
`lore_generation_status` on the session gains sub-states so the GM can see
progress: `extracting` → `matching` → `ready` / `failed`.

**Future expansion:**
- Increase chunk size or parallelism independently without changing the pipeline shape.
- Add a Connect phase (Phase 4b) for relationship metadata as part of the wiki redesign (Step 4).
- Swap individual task prompts for fine-tuned models without touching the pipeline.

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
- Add relationship links between entries (NPC belongs to organization or business,
  location in region, event involves characters). This is the data model that
  the Step 3 Connect phase (Phase 4b) will populate — design the schema here
  before implementing that phase.
- Add the Step 3 Connect phase (Phase 4b) once the relationship schema exists:
  for newly proposed entries, look for relationships to existing lore and store
  them as relationship metadata rather than embedding them in body text.
- Player-editable entries with a GM approval queue — same proposal mechanism
  already used for bot proposals, different source.
- Consider merging the NPC tracker into the wiki (see NPC Tracker ↔ Wiki Sync
  below) as part of this redesign - NPC tracker should still exist as a standalone item, but the NPCs in it should also exist in the wiki and be tracked there.
- Consider tracking which sessions certain pieces of lore featured in.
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
- lore pipeline step 1: async celery task, auto-triggered after summarisation, 202 endpoint, frontend status polling
- lore pipeline step 2: inline proposal editing before approval
- name generator v2: optional prompt, per-category descriptions with pronouns/layout/flavor, re-roll description, auto-create lore entry on selection
- name generator bug fix: 500 error on generation resolved
- expand lore categories from 6 to 13 (player_character, npc, settlement, country, geography, organization, deity, business, historical_event, artifact, creature, concept, document)

See `docs/ROADMAP-COMPLETED.md` for the condensed completed roadmap archive and
`CHANGELOG.md` for release detail.
