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

## Wiki and Lore

### Wiki Enhancement: Auto-suggest linking to other pages

**Priority:** `P2`

**Why it matters:**
The wiki is much more useful when entries are easy to navigate as a connected graph
instead of isolated pages. When a writer mentions another character, settlement,
organization, item, or event in an article, Quest Board should help turn that mention
into an internal wiki link rather than relying on manual copy/paste and memory.

**Current implementation context:**
- Wiki editing currently happens in `webapp/frontend/src/pages/CampaignLore.jsx`.
- Lore entries already expose `title`, `body`, `aliases`, `sidebar_fields`, and
  `timeline_events` through the campaign lore API.
- Approved wiki entries and aliases already exist in the data model, so the first slice
  should reuse existing `LoreEntry` and `LoreEntryAlias` data rather than adding new
  persistence tables.
- Entry article pages already support internal wiki navigation through the existing wiki
  routes such as `/campaigns/:id/wiki/:entryId`.

**Goal for this slice:**
- Add editor-time link suggestions for lore entry body text only.
- Suggest links to other approved entries in the same campaign when the current article
  mentions an entry title or a low-ambiguity alias.
- Let the user review and accept suggestions explicitly before the article body is changed.
- Store accepted links directly in the body using the existing wiki inline-link syntax
  such as `[[Entry Title]]`.

**Explicit scope for the first slice:**
1. Add suggestion generation for the lore entry `body` field during create/edit flows in
   `CampaignLore.jsx`.
2. Detect candidate matches against approved entries in the same campaign only.
3. Match on:
   - Exact title matches.
   - Exact alias matches from `LoreEntryAlias`.
   - Case-insensitive comparison.
   - Word-boundary matches only, so partial substrings inside larger words do not count.
4. Exclude:
   - The entry currently being edited.
   - Bot-proposed entries that are not yet approved.
   - Ambiguous aliases that match more than one approved entry in the same campaign.
   - Text already wrapped in `[[...]]`.
5. Present suggestions in a lightweight review UI near the body editor.
6. Let the user accept suggestions one by one, or accept all safe suggestions at once.
7. Rewrite accepted text spans in the editor body immediately so the user can still review
   and edit the final article text before saving.
8. Keep the save API unchanged if possible: accepted suggestions should simply produce
   updated `body` text and then flow through the existing `createLoreEntry` /
   `updateLoreEntry` calls.

**Editor UX requirements:**
- Add a `Link suggestions` panel in the lore create/edit form.
- Suggestions should appear only when there is body text and at least one candidate match.
- Each suggestion row should show:
  - The matched text as it appears in the body.
  - The destination entry title.
  - The destination entry type.
  - Whether the match came from `title` or `alias`.
  - A short text snippet around the matched occurrence for disambiguation.
- Each suggestion row should have:
  - `Apply` action for that occurrence.
  - `Dismiss` action for that occurrence for the current editing session.
- Add `Apply all` only for non-ambiguous suggestions currently visible in the panel.
- After applying a suggestion, remove it from the panel and update the body textarea value.
- If the user edits the body again after suggestions are generated, the suggestion list may
  either refresh live or require a manual `Refresh suggestions` action; for the first slice,
  manual refresh is acceptable if it keeps implementation simple and predictable.

**Matching and ranking rules:**
- Prefer precision over recall.
- Only inspect plain body text; do not inspect sidebar fields, timeline events, title, or
  private notes in this slice.
- Normalize comparisons by trimming whitespace and comparing case-insensitively.
- Prefer the longest matching candidate when overlapping matches exist.
  Example: if both `Silver Court` and `Court` are valid entries, suggest `Silver Court`
  for that span and suppress the shorter overlap.
- When the same destination entry appears multiple times in the body, suggestions may be
  shown per occurrence rather than collapsed by destination.
- Do not suggest replacing text that is already part of:
  - Existing `[[...]]` wiki links.
  - Markdown link syntax if any is already present.
- If an alias exactly equals another approved entry title for a different entry, treat that
  alias as ambiguous and do not auto-suggest it in the first slice.

**Body rewrite rules:**
- Accepted suggestions should rewrite the matched text to `[[Destination Title]]`.
- For alias matches, prefer writing the canonical destination title rather than preserving
  the alias text in link syntax for the first slice.
  Example: `Captain Zara` mentioned as `Zara Vale` becomes `[[Captain Zara]]`.
- Replace only the specific accepted occurrence, not every global occurrence, unless the
  user chooses `Apply all`.
- Preserve surrounding punctuation and whitespace exactly.
- Do not nest or duplicate links.

**Recommended implementation shape:**
- Keep the first slice frontend-heavy and avoid schema changes.
- Add a new frontend helper that:
  - Accepts current body text plus the campaign's approved lore entries.
  - Builds a normalized match index from entry titles and aliases.
  - Returns suggestion objects with `matched_text`, `entry_id`, `entry_title`,
    `entry_type`, `source`, `start`, `end`, and `context_snippet`.
- Reuse already-fetched lore entry data where practical.
- If the full approved-entry list is not already available in the active edit view, fetch
  it once using the existing lore list endpoint and filter out proposed entries client-side
  or server-side based on the current response shape.
- Do not add a backend suggestion endpoint unless frontend-only matching proves too awkward.

**If a backend endpoint is preferred instead of frontend-only matching:**
- Add a non-persistent preview endpoint such as
  `POST /campaigns/{campaign_id}/lore/link-suggestions`.
- Request body:
  - `entry_id` optional, for excluding the current entry during edits.
  - `body` required.
- Response body:
  - Array of occurrence-level suggestions with destination entry metadata and replacement
    spans.
- The endpoint must not mutate lore content or store suggestion state.
- Even with a backend endpoint, accepted suggestions should still update the editor body
  before the normal save call.

**Files likely involved:**
- `webapp/frontend/src/pages/CampaignLore.jsx`
- `webapp/frontend/src/api/campaigns.js` if a suggestion endpoint is added
- `webapp/frontend/src/pages/CampaignLore.test.jsx`
- Possibly a new frontend helper file for text matching and body rewriting
- Backend files only if we choose the optional suggestion endpoint:
  `webapp/backend/app/routers/campaigns.py` and related tests

**Acceptance criteria:**
1. While creating or editing a wiki entry, the user can request or see link suggestions for
   the article body.
2. Suggestions are limited to approved entries in the same campaign.
3. Existing links are not suggested again.
4. Ambiguous matches are skipped rather than guessed.
5. Applying a suggestion updates the textarea body immediately using `[[Entry Title]]`.
6. Saving the entry persists the rewritten body through the existing lore save flow.
7. Mobile and desktop layouts both keep the suggestion UI usable without breaking the
   current editor flow.
8. The feature works for both manually created entries and manual edits of existing entries.

**Test coverage expectations:**
- Unit tests for the matching helper:
  - title match
  - alias match
  - case-insensitive match
  - word-boundary protection
  - skipping already-linked text
  - skipping ambiguous alias/title collisions
  - longest-match wins for overlaps
  - correct body rewrite for single apply and apply-all
- UI tests in `CampaignLore.test.jsx`:
  - suggestions render for matching body text
  - applying a suggestion updates the textarea
  - dismissed suggestions do not immediately reappear in the same edit session
  - saving after apply sends rewritten body text to `createLoreEntry` or `updateLoreEntry`

**Out of scope for the first slice:**
- Do not silently auto-link article text without user review.
- Do not treat text links and structured `LoreRelationship` edges as the same thing.
- Do not attempt broad semantic inference such as "the king" meaning a specific character
  unless that inference is explicit and low-risk.
- Do not expand this into a global Quest Board linking system outside the wiki.
- Do not edit or suggest links for sidebar fields, timeline events, summaries, journal
  entries, session notes, or bot proposal text in this slice.
- Do not introduce fuzzy matching, embeddings, typo tolerance, or LLM-based link inference.
- Do not add background jobs, caching layers, or persistent suggestion tables unless a later
  performance issue justifies them.

**Follow-on opportunities:**
- Reuse the same matching logic when reviewing LLM-generated lore proposals so proposed
  wiki text can arrive with suggested internal links.
- Add optional suggestions for creating or updating `LoreRelationship` records when a link
  strongly implies a relationship, but keep that as a separate confirmation step.
- Consider a passive article-view mode that highlights unlinked mentions for GMs or editors
  without changing the page automatically.
- Allow alias-preserving link syntax later if the renderer grows support for something like
  `[[Entry Title|Displayed Alias]]`.
- Expand suggestions beyond the body field to sidebar fields and timeline events once the
  core article-body workflow feels solid.

**Notes:**
- Alias support matters here because character pages may accumulate prior names and titles
  over time.
- A good default is to optimize for precision over recall: fewer, better suggestions are
  more useful than aggressively linking every possible noun phrase.
- The smallest viable implementation is likely a frontend helper plus tests, with no schema
  change and no backend endpoint.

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

**Priority:** `P4`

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

### Fourth Session Reminder Option

**Priority:** `P2`

**Why it matters:**
Current session reminders cover the day before, one hour before, and fifteen
minutes before a session. That works for short-term attendance nudges, but it
does not help groups who want an earlier planning reminder such as one week
before the session. The main value here is for Discord reminder workflows,
rather than recap or reminder emails.

**Scope:**
- Add support for an optional fourth reminder slot in session reminder settings.
- Make the fourth reminder configurable alongside the existing reminder timings.
- Ensure Discord reminder scheduling and delivery support the fourth reminder.
- Support a one-week-before reminder use case without removing or changing the
  current day-before, one-hour-before, and fifteen-minutes-before reminders.
- Ensure reminder delivery logic, validation, and UI copy all reflect the extra
  reminder consistently.

**Notes:**
- The main target use case is a week-before Discord planning reminder.
- This should remain optional so campaigns that only want three reminders keep
  the current simpler behavior.

---

### Recording and Transcript Search

**Priority:** `P2`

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

## Long-Term

### Character Timeline and Structured Sidebar Fields — Visibility and Relationships

**Priority:** `P3`

**Depends on:** Character Timeline and Structured Sidebar Fields (shipped — see ROADMAP-COMPLETED.md).

**Why it matters:**
The initial structured sidebar and timeline implementation covers public data only.
These follow-on slices add visibility control and richer relationship semantics.

**Remaining scope:**
- Visibility-aware structured fields beyond public wiki data, such as GM-only or
  player-private infobox/timeline items.
- Richer relationship-aware sidebar semantics: current-vs-historical field
  specialization and lightweight relationship-aware fields (allegiances, memberships,
  mentors, titles granted by, offices held under another lore entry).
- Deeper Foundry-oriented mapping once Phase 1 of FoundryVTT integration is stable.

**Notes:**
- Keep the model flexible enough to map into future Foundry character-sheet sync.
- A good long-term shape is "timeline event plus current snapshot" rather than only
  a flat bag of fields, since many character facts change over the life of a campaign.

---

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

**Priority:** `P2`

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
