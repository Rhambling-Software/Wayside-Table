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

### Wiki IA Cleanup: Remove List-Style Wiki Views

**Priority:** `P1`

**Why it matters:**
The current wiki information architecture mixes two different mental models:
1. a Wikipedia-style article browser
2. a generic expandable list of entries

That split is confusing. The dedicated `/wiki/entries` page reads like an admin
index rather than a living in-world reference, and it makes wiki navigation feel
like CRUD over records instead of reading and editing articles. The intended
direction is that the wiki should behave like a wiki everywhere in the app, not
like a collapsible list of database rows.

**Current implementation context:**
- `CampaignStoryline.jsx` is the current wiki landing page at `/campaigns/:id/wiki`.
- `CampaignWiki.jsx` is the current "entries" page at `/campaigns/:id/wiki/entries`.
- `WikiArticle.jsx` is already the closest thing to the desired interaction model.
- `CampaignDetail.jsx` still exposes a list/chip-based wiki preview inside the
  main campaign dashboard.
- Various buttons and links still route users into `/wiki/entries`, including
  entry-management and edit affordances.

**Product decision for this slice:**
- Remove list-format wiki browsing from user-facing app flows.
- Remove the dedicated `/campaigns/:id/wiki/entries` destination as a normal
  navigation target.
- Make article browsing happen through the full wiki experience only:
  storyline landing page, article pages, sidebar category navigation, and
  article search/navigation patterns that feel wiki-native.

**Scope:**
1. Remove `CampaignWiki.jsx` as a user-facing wiki surface.
2. Retire `/campaigns/:id/wiki/entries` as a primary route.
3. Replace all internal links that currently send users to `/wiki/entries`
   with one of:
   - `/campaigns/:id/wiki` for "open the wiki"
   - `/campaigns/:id/wiki/:entryId` for "open this article"
   - a dedicated article-creation or article-edit route once that exists
4. Remove accordion/list presentation of lore entries from all normal browsing
   flows. Entries should no longer appear as expandable cards or grouped row
   lists anywhere in the app.
5. Preserve category-based discovery, but move it into wiki-native surfaces:
   - left sidebar category browser
   - article-to-article linking
   - search that jumps to article pages rather than expanding rows in place
6. Decide what to do with existing deep links to `/wiki/entries`:
   - preferred default: redirect to `/campaigns/:id/wiki`
   - optional enhancement: preserve query intent when possible
     Example: `/wiki/entries?edit=123` could eventually redirect to
     `/wiki/123/edit` once the article editor exists.
7. Update breadcrumbs, CTA copy, and empty states so they consistently talk
   about opening or editing the wiki, not browsing an entries list.

**Implementation guidance:**
- Treat this as an information-architecture cleanup first, not a data-model
  project. No schema changes should be necessary.
- Prefer deleting or bypassing list UI over re-skinning it.
- If temporary compatibility is needed, keep a redirect route rather than
  keeping the list page alive behind a different button.
- Audit all routes and buttons that currently assume "wiki management happens on
  the entries page."

**Files likely involved:**
- `webapp/frontend/src/App.jsx`
- `webapp/frontend/src/pages/CampaignWiki.jsx`
- `webapp/frontend/src/pages/CampaignStoryline.jsx`
- `webapp/frontend/src/pages/WikiArticle.jsx`
- `webapp/frontend/src/pages/CampaignDetail.jsx`
- related frontend tests and docs

**Acceptance criteria:**
1. There is no normal user flow in which wiki entries are browsed in a
   collapsible list or list-detail format.
2. `/campaigns/:id/wiki/entries` is no longer a destination users are expected
   to visit directly.
3. Wiki browsing happens through the full wiki/article experience only.
4. Existing article links continue to work.
5. Navigation labels and CTAs no longer imply that the wiki is an "entries"
   management screen.

**Notes:**
- This item is intentionally about browsing/navigation structure, not the edit
  UI itself. Editing is specified separately below.
- A redirect from the old route is strongly preferred over a hard 404 so old
  bookmarks do not become dead ends.

---

### Wiki Editing UX: Article-Native Wikipedia-Style Editor

**Priority:** `P1`

**Depends on:** Wiki IA Cleanup: Remove List-Style Wiki Views

**Why it matters:**
If the wiki is meant to feel like Wikipedia, editing should happen from the
article context, not from a detached entries-management screen. A user should
read a page, click `Edit`, and land in an editing interface that still feels
like they are editing that article, not manipulating a record in a dropdown
list.

**Goal for this slice:**
- Move wiki editing to an article-native interface.
- Eliminate the pattern where editing a page requires going back to a generic
  entries index.
- Make the edit experience feel recognisably Wikipedia-inspired: article-first,
  focused, and clearly separated from list-management UI.

**Recommended product shape:**
- Reading route remains article-first:
  `/campaigns/:id/wiki/:entryId`
- Editing gets its own article-scoped route:
  `/campaigns/:id/wiki/:entryId/edit`
- New entries get a dedicated wiki-native creation route rather than opening in
  a list manager:
  `/campaigns/:id/wiki/new`

**Editor UX requirements:**
1. `Edit` from an article page opens an article editor, not the old entries page.
2. The editor layout should visually derive from the article layout:
   - retain wiki breadcrumbs
   - retain clear page identity/title context
   - avoid card-list or accordion framing
3. The editing experience should feel like a full-page composition surface.
4. The user should be able to save and return to the article they were editing.
5. The user should be able to cancel and return to the read view without route
   confusion or stale state.
6. The editor should support at least the current public wiki-editing fields
   that users expect to maintain on a page:
   - entry type
   - title
   - pronouns where applicable
   - article body
   - existing structured article metadata already exposed on the article page
     such as sidebar fields / timeline data, either in the same screen or in a
     clearly related editing panel
7. Existing link-suggestion tooling for article body text should be preserved
   and moved into this new editor rather than left behind on a deleted list page.

**Layout guidance:**
- Prefer a two-mode article page model:
  - read mode
  - edit mode
- The edit mode can be:
  - a dedicated route with a distinct page component, or
  - a route-controlled mode inside `WikiArticle.jsx`
- Recommended default: route-controlled mode with a dedicated edit URL, so the
  browser history, reload behavior, and deep-linking are all explicit.
- Keep the page wide enough for long-form writing.
- Avoid modal editing for full article edits.
- Avoid side-by-side row management UI or collapsible cards.

**Functional requirements:**
1. Editing an article must not require visiting `/wiki/entries`.
2. Creating a new article must not require visiting `/wiki/entries`.
3. Save should continue to use the existing lore create/update APIs if possible.
4. Permissions must remain unchanged:
   - GMs keep full wiki edit access where they have it today
   - owner/player rules for player-character pages must continue to apply
5. Existing article URL links must remain stable after edit unless the route is
   intentionally title-independent (which it currently is by ID).
6. If title changes, internal link rendering should continue to resolve through
   entry IDs/backend associations as it does now, without depending on the
   deleted entries page.

**Migration / compatibility notes:**
- Any current `Edit` buttons that point to `/wiki/entries?edit=...` should be
  moved to the new article edit route.
- If a temporary compatibility shim is needed, it should redirect to
  `/campaigns/:id/wiki/:entryId/edit`.
- Do not preserve the old UI just to avoid moving tests; update the tests.

**Files likely involved:**
- `webapp/frontend/src/pages/WikiArticle.jsx`
- `webapp/frontend/src/pages/CampaignStoryline.jsx`
- `webapp/frontend/src/pages/CampaignLore.jsx` if its remaining edit logic is
  migrated or deleted
- `webapp/frontend/src/App.jsx`
- related tests for wiki navigation and edit permissions

**Acceptance criteria:**
1. Clicking `Edit` on a wiki article opens a Wikipedia-style article editing
   interface, not an entries list page.
2. There is a dedicated article-scoped route for editing.
3. Creating a new wiki page also uses a wiki-native full-page editor.
4. The old list-based edit flow is completely removed from normal use.
5. Link suggestions and existing save behavior continue to work inside the new
   editor.

**Open design decisions to resolve during implementation:**
- Whether structured sidebar fields and timeline events should be edited in the
  exact same screen as body text on day one, or whether the first slice should
  move body/title editing first and fold structured metadata in immediately
  after.
- Whether the edit surface should expose a preview tab / preview mode similar to
  wiki software, or remain plain edit-only for the first pass.

---

### Campaign Dashboard Wiki Card Simplification

**Priority:** `P2`

**Depends on:** Wiki IA Cleanup: Remove List-Style Wiki Views

**Why it matters:**
The current wiki box on the main campaign dashboard mixes a tab label, a chip
list of categories/counts, and an `Open full wiki` button. That preview makes
the wiki feel like a mini index embedded inside the dashboard, which reinforces
the same list-management confusion as the standalone entries page.

**Product decision for this slice:**
- The dashboard should not contain a list-style preview of wiki entries or wiki
  categories.
- The dashboard's wiki affordance should act as a launcher into the full wiki.
- Opening the wiki from the dashboard should open the full wiki in a new tab.
- Remove the dashboard-level `+ New entry` shortcut entirely. New article
  creation should happen from inside the wiki itself.

**Scope:**
1. Remove the category chips / entry-count list treatment from the wiki box in
   `CampaignDetail.jsx`.
2. Remove any embedded list-preview or pseudo-index behavior from the dashboard
   wiki panel.
3. Make the wiki affordance itself clearer and simpler. Recommended default:
   - clicking the `Wiki` tab/label opens `/campaigns/:id/wiki` in a new tab
   - do not keep a dashboard-level `+ New entry` shortcut
4. If the current Journal/Wiki tabbed panel no longer makes sense once the wiki
   preview is removed, redesign that panel rather than leaving an empty shell.
   Reasonable options:
   - keep Journal preview in-panel and turn Wiki into a launcher tab
   - replace the wiki tab contents with a short explanatory launcher card
   - split Journal preview and Wiki launcher into clearly different controls
5. Ensure keyboard/middle-click/open-in-new-tab behaviors are natural for the
   wiki launcher.

**UX requirements:**
- The dashboard should not pretend to be a wiki browser.
- Opening the wiki from the dashboard should feel like entering a larger
  dedicated workspace.
- The change should reduce confusion, not merely hide some chips while keeping
  the same underlying mental model.

**Files likely involved:**
- `webapp/frontend/src/pages/CampaignDetail.jsx`
- `webapp/frontend/src/pages/CampaignDetail.test.jsx`
- possibly shared button/link components if a new-tab launcher pattern is added

**Acceptance criteria:**
1. The campaign dashboard no longer shows a list/chip preview of the wiki.
2. Clicking `Wiki` from the dashboard opens the full wiki in a new tab.
3. The dashboard no longer exposes the old embedded wiki list behavior.
4. There is no `+ New entry` shortcut on the dashboard; new-entry creation is
   initiated from within the full wiki experience.

**Notes:**
- This item is intentionally about the dashboard entry point only.
- It should be implemented after the wiki has a stable non-list destination to
  open.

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
