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

**Priority:** `P2` - After lore pipeline work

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

**Priority:** `P2` - After lore pipeline work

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

### Lore Pipeline Step 4b: Entry Relationships

**Priority:** `P2`

**Depends on:** ~~Step 4 (Wiki Redesign)~~ — shipped.

**Why it matters:**
The wiki becomes dramatically more useful when entries reference each other: an NPC
belongs to a guild, a settlement sits in a region, an artifact was found in an event.
This is the cross-reference layer that makes it feel like Wikipedia rather than a list.

**Data model:**
- New `LoreRelationship` table: `id`, `campaign_id`, `from_entry_id` (FK → lore_entries),
  `to_entry_id` (FK → lore_entries), `relation_label` (text — e.g. "member of",
  "located in", "wielded by", "participated in"), `created_by_bot` (bool),
  `created_at`.
- No enforced taxonomy on `relation_label` — free text kept short, normalized by
  convention. Avoids a rigid ontology that won't fit every campaign.

**Backend:**
- CRUD endpoints for `LoreRelationship` scoped to a campaign.
- GM can add, edit, and delete relationships manually.

**Step 3 Connect phase (4b-auto):**
- After the lore pipeline extracts and matches entries, a final LLM pass proposes
  relationships between newly created/updated entries and existing lore.
- Proposed relationships enter a GM review queue (same pattern as bot lore proposals).
- Relationships are stored as metadata, not embedded in body text.

**Frontend:**
- Entry detail page shows outgoing and incoming relationships as linked tags or a
  small graph-adjacent list ("Member of: Merchant's Guild", "Located in: Thornwick").
- GM sees an "Add relationship" control on each entry.

---

### Lore Pipeline Step 4c: Player-Editable Entries

**Priority:** `P3`

**Depends on:** ~~Step 4 (Wiki Redesign)~~ — shipped.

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

### Full Campaign Summary/Storyline

**Priority:** `P1` (blocker shipped — wiki redesign is done)

**Depends on:** ~~Lore Pipeline Step 4: Campaign Wiki Redesign~~ — shipped.

**Why it matters:**
After every session the campaign builds a living "epic tale" — a prose narrative that tells the story the party is writing. It draws from session summaries, PC names, and lore entries linked to those sessions, and grows one chapter at a time as the campaign progresses.

**Scope:**

1. **New model: `CampaignStoryline`** — one row per campaign. Fields: `body` (full narrative text), `narrative_style` (GM-chosen enum or free text), `last_updated_session_id` (FK), `generated_at`.

2. **Celery task: `update_campaign_storyline`** — triggered after a session summary is approved (same hook as the lore pipeline). Sends the LLM the existing storyline, all completed session summaries in order, PC names from `CampaignMember`, and lore entries linked to those sessions, then appends a new chapter. Does not regenerate the full text unless explicitly requested.

3. **Backend endpoints:**
   - `GET /campaigns/{id}/storyline` — returns body, style, and metadata.
   - `POST /campaigns/{id}/storyline/regenerate` — GM-only; triggers a full regeneration from scratch.
   - `PATCH /campaigns/{id}/storyline` — GM edit of body and/or narrative style.

4. **Narrative style:** GM can choose and change a style (e.g. epic fantasy, neutral chronicle, in-world historian). Stored on the `CampaignStoryline` record. Changing style triggers a full regeneration prompt.

5. **Frontend (wiki tab):** A dedicated section in the wiki redesign. Clean readable prose layout. All campaign members can read. GM sees "Edit", "Regenerate chapter" (append next session), and "Full regenerate" (rebuild from scratch) controls.

**Notes:**
- Append-only is the default to keep LLM costs low on long campaigns; full regenerate is available for when the GM wants a fresh pass or changes the narrative style.
- GM edits are freeform — the next append will incorporate the edited text as-is as the "prior story so far."
- Implementation blocked on the wiki redesign (Step 4) since this lives inside the wiki.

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
- lore pipeline step 4 (wiki redesign): dedicated /wiki route with sidebar type nav, gm_notes fully invisible to players, per-entry LLM summary, LoreSessionAppearance join table, NPC tracker merged into lore entries as entry_type=npc card grid

See `docs/ROADMAP-COMPLETED.md` for the condensed completed roadmap archive and
`CHANGELOG.md` for release detail.
