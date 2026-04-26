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

**Superseded by:** FoundryVTT Bidirectional Integration (see Long-Term section).
This item is retained as the minimum viable slice of the larger project.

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

### FoundryVTT Bidirectional Integration

**Priority:** `P3`

**Why it matters:**
Quest Board already stores character sheet URLs and notes, but groups using
Foundry still manage those links manually and have no way to push content the
other direction. A proper bidirectional integration would let Quest Board pull
live character data into the campaign member list, push AI-generated NPCs
directly into Foundry, sync lore entries to Foundry journals, and eventually
trigger scene or playlist changes from session events — all without leaving
Quest Board. Because tabletop systems vary enormously in their data models,
the integration is built around a per-campaign system adapter so that PF2e,
Honey Heist, Ryuutama, and the Discworld RPG can each be wired in on their
own terms without touching shared code.

**Architecture:**

```
Quest Board data model
        ↕  (adapter interface)
System adapter (pf2e / generic / …)
        ↕  (HTTP + API key)
foundryvtt-rest-api module on the Foundry instance
```

Each campaign stores a Foundry server URL, an API key, and a system identifier.
The system identifier selects an adapter that translates between Quest Board's
internal representation and the target system's Foundry actor/journal schema.
Unimplemented adapter operations return `None`; the UI hides the corresponding
buttons rather than showing disabled controls.

New backend package `webapp/backend/app/foundry/`:
- `client.py` — authenticated HTTP calls to the Foundry REST API
- `adapters/base.py` — abstract base class / protocol defining the interface
- `adapters/pf2e.py` — first concrete adapter
- `adapters/generic.py` — raw JSON passthrough for unknown systems
- `registry.py` — maps system identifier strings to adapter classes

**Adapter interface** (each method is optional; return `None` to declare unsupported):
- `actor_to_member(foundry_actor)` — pull actor data onto a CampaignMember
- `member_to_actor(campaign_member)` — push a member's sheet back to Foundry
- `npc_to_actor(generated_npc)` — push a Quest Board-generated NPC to Foundry
- `journal_to_entry(lore_entry)` — push a lore entry to a Foundry journal page
- `item_to_item(item)` — push a generated item (treasure, custom gear, spells)
  to Foundry's Items directory; needed when the item doesn't already exist in a
  compendium and can't be resolved by name during an NPC or loot push

**Scope:**

*Phase 1 — Foundation (minimum viable slice of the old character sheet item):*
1. Install and configure the **ThreeHats/foundryvtt-rest-api** module on the
   Foundry instance. Document the required module version, API key setup, and
   the Foundry core version the integration is tested against.
2. Add per-campaign settings: Foundry server URL, API key, system selector.
3. Add a connection health check in campaign settings: a lightweight API call
   that verifies the URL and API key are valid and surfaces a clear error before
   any real operation is attempted.
4. Implement `pf2e` adapter: `actor_to_member` only.
5. Fetch actor data by character name and store the payload on CampaignMember,
   recording a `foundry_synced_at` timestamp alongside it.
6. Show "last synced" timestamp and a manual refresh action in the member list
   so stale data is visible and recoverable.
7. Render key stats and a deep link from the stored payload in the member list.
8. Keep the existing manual `character_sheet_url` / `character_sheet_notes`
   fallback for non-Foundry campaigns.

*Phase 2 — NPC push:*
7. Extend the `pf2e` adapter with `npc_to_actor`.
8. Add a "Send to Foundry" button on the NPC generation UI.
9. POST the generated stat block to Foundry's actor directory via the REST API.
10. Add `generic` passthrough adapter so other system users can still attempt
    a push with raw JSON.

*Phase 3 — Lore sync and deeper pulls:*
11. Extend `pf2e` adapter with `journal_to_entry`; add a "Push to Foundry"
    action on lore entries.
12. Add `member_to_actor` push (e.g. write XP or milestone level-ups back
    after a session is marked complete).
13. Add adapters for additional systems as campaigns using them are active and
    can be tested against a real Foundry instance (Ryuutama, Honey Heist,
    Discworld RPG likely differ significantly — implement only after playing).

*Phase 4 — Operational hooks (speculative):*
14. Trigger a Foundry macro when a Quest Board session is marked "started"
    (auto-load scene, activate playlist, etc.).
15. Pull active scene or combat state into the session dashboard.

**Implementation notes:**
- All system-specific logic must stay behind the adapter boundary. No
  system-specific branches in API routes or the campaign model.
- The `generic` adapter enables passthrough for systems without a named
  adapter; it is not a substitute for a real adapter.
- Foundry is often hosted locally or behind a VPN. The per-campaign URL
  field is intentional — every group's network setup will differ.
- The Foundry API key is a credential. Store it encrypted at rest, never log
  it, and never include it in API responses — treat it the same as `BOT_API_KEY`.
- The foundryvtt-rest-api module has historically been sensitive to Foundry
  core version upgrades. Document the tested module + core version pair and
  flag compatibility as a maintenance concern when either is updated.
- Phase 3 and 4 items depend on operating experience with the Phase 1/2
  surface. Do not commit to their scope until Phase 2 is stable.

**Dependencies:**
- Existing `character_sheet_url` / `character_sheet_notes` fields on CampaignMember
- ThreeHats/foundryvtt-rest-api module installed and reachable from the backend
- NPC generation feature (for Phase 2)
- Lore entry storage (for Phase 3)

---

See `docs/ROADMAP-COMPLETED.md` for the completed roadmap archive and
`CHANGELOG.md` for release detail.
