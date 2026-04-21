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
- Add a frontend test stack using Vitest and React Testing Library.
- Cover the highest-value pages first: login/auth guard behavior, dashboard,
  campaign detail, session detail, profile, and admin.
- Add focused tests around API error states, loading states, and permission-based UI.
- Wire the frontend tests into the normal local and CI workflows.

**Notes:**
- This should stay pragmatic: prioritize confidence around core journeys rather
  than chasing exhaustive component-level coverage.

---

### Session Completion Flow Reliability

**Priority:** `P1`

**Why it matters:**
Completing a session is one of the most important GM actions in the whole app.
If that flow breaks, it blocks milestone generation, attendance follow-up,
campaign history accuracy, and any end-of-session workflows that depend on a
session reaching the completed state.

**Scope:**
- Verify the frontend still exposes a clear, working control to mark eligible
  sessions as completed.
- Confirm the backend completion endpoint and any required preconditions still
  line up with the UI state.
- Make failure states visible to the GM instead of silently failing or hiding
  the action.
- Add targeted regression coverage around the session completion flow.

**Notes:**
- This was reported during the latest dev-server frontend walkthrough.

---

### Campaign Archive and Restore UX

**Priority:** `P1`

**Why it matters:**
Campaign archive mode exists in the roadmap, but the current frontend did not
make the archive action obvious during testing. If GMs cannot find or use the
archive flow confidently, the feature is effectively missing even if parts of
the backend support already exist.

**Scope:**
- Add a clear archive entry point in the campaign UI for authorized users.
- Add an obvious restore path for admins so accidental archive actions are easy
  to undo.
- Label archived campaigns clearly and make their lifecycle understandable from
  the UI alone.
- Add frontend coverage or at least manual verification notes for archive and
  restore flows.

**Notes:**
- This item captures the gap found during the latest dev-server walkthrough.
- If archive mode is only partially implemented today, finish the missing UI
  rather than treating it as a hidden admin-only capability.

---

### Bot-Proposed Lore Updates

**Priority:** `P2`

**Why it matters:**
The wiki, transcripts, summaries, and lore history are now in place. The next
logical step is allowing the bot or backend to propose new lore entries or
expansions after a recorded session, with the GM reviewing those suggestions
before they become canonical.

**Scope:**
- Generate proposed lore additions or edits from session transcript/summary data.
- Present those suggestions in a GM review flow rather than auto-publishing.
- Reuse the existing lore version history for safe approval, comparison, and rollback.

**Dependencies:**
- Transcript and summary pipeline
- Campaign wiki
- Lore entry version history

---

### Campaign Archive Mode

**Priority:** `P2`

**Why it matters:**
Completed campaigns should be easy to get out of the day-to-day dashboard
without losing their history. At the same time, accidental archiving should be
recoverable so a GM does not effectively hide a live campaign by mistake.

**Scope:**
- Add an archived state for campaigns that removes them from the default active
  views without deleting any underlying data.
- Preserve access to notes, lore, exports, analytics, transcripts, and member history.
- Let GMs archive their own campaigns.
- Let admins restore archived campaigns in case of mistakes or disputes.
- Provide clear UI labeling so archived campaigns are distinguishable from active ones.

**Notes:**
- Prefer a soft-state flag over any destructive archive workflow.
- Decide explicitly whether archived campaigns remain read-only for normal
  members or still allow limited viewing and export actions.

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
- recording dashboard base implementation
- `/ask` campaign lore context
- lore entry version history
- attendance summary in session-completed notifications
- prior Discord bot backlog items

See `docs/ROADMAP-COMPLETED.md` for the condensed completed roadmap archive and
`CHANGELOG.md` for release detail.
