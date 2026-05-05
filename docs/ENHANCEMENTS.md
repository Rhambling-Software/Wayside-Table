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

### Lore Pipeline Step 4c: Player-Editable Entries

**Priority:** `P1`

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

**Clarifications for player characters:**
- `player_character` entries should gain an explicit ownership model.
- A player-character entry should be able to link to one or more owning campaign members.
- Ownership should support at least two roles: `primary` and `secondary`.
- Primary owners can view and edit the public page, relationships, and player-private notes.
- Secondary owners can edit the public page and relationships, but cannot view or edit
  player-private notes.
- Secondary owners should not be told that player-private notes exist.
- The GM always has full access.
- If a player leaves the campaign, they should lose access by virtue of no longer being a
  campaign member.
- The campaign member's assigned character can act as the default ownership hint, but wiki
  entry ownership must still be editable directly so unusual cases such as one player running
  multiple characters remain supported.
- When the GM assigns or changes a campaign member's character from the main campaign page,
  that flow should either create a matching `player_character` wiki entry or offer a way to
  link the member to an existing one.
- If a new wiki page is created from that flow, it should start with the character name,
  controlling player, pronouns, and ownership link.
- The main campaign page should show the assigned character name as a direct link to the linked
  `player_character` wiki page when one exists.
- Owners of a `player_character` entry, and the GM, can directly edit that entry's public
  fields without going through the proposal queue.
- Direct owner edits should include at least the character page title, pronouns, and public
  `body`.
- `player_character` entries should gain a separate player-private notes field visible only to
  the owning player(s) and the GM.
- The owning player(s) and the GM can freely edit player-private notes.
- `gm_notes` remains GM-only and separate from player-private notes.
- Other players can still propose edits to the public page through the normal review flow, but
  cannot view or edit player-private notes.
- Session-driven LLM lore proposals should continue to work for `player_character` entries as
  well, with proposed updates landing in the public character page content rather than in
  player-private notes.
- Owners of a `player_character` entry should be allowed to edit relationships on that entry.

**Character name history:**
- If an owning player or GM renames a `player_character` entry, the previous public name should
  be preserved as an alias rather than overwritten without history.
- Aliases should track the session/date range when that name or title was in use.
- The initial assumption for a first rename is that the old name covered the first recorded
  session through the most recent past session, unless an earlier rename already narrowed that
  range.
- This same mechanism should support status changes such as new titles, marriages, or other
  in-world renamings.

**History, search, and export:**
- All wiki pages should have full edit history, including player-private notes, so accidental
  deletions or unwanted edits can be recovered.
- GM search should include player-private character notes.
- Primary owners should be able to search their own player-private character notes.
- GM/admin campaign exports should include all private notes and wiki-private content, including
  player-private character notes.

**Foundry note:**
- Do not scope Foundry sync into the first implementation, but design ownership and
  player-private notes so they can later attach cleanly to a Foundry-linked character sheet.

**Implementation slices:**
- `Done:` Ownership and private-note data model.
  Includes explicit player-character owners, primary/secondary roles, player-private notes,
  permission-aware lore responses, and member-to-wiki link storage.
- `Done:` Player-character editing permissions.
  Owners can edit their own player-character pages, primary owners can access private notes,
  and secondary owners remain unable to view those notes.
- `Done:` GM owner-management UI.
  GMs can view, add, remove, and re-role primary/secondary owners on player-character pages.
- `Done:` Campaign member to wiki linking UX.
  The campaign-page character editor should explicitly support "create new page" versus
  "link existing page" instead of relying only on automatic matching.
- `Done:` Character assignment sync rules.
  Define how member `character_name` and pronouns interact with an already-linked wiki page,
  and when assignment updates should rename or only relink.
- `Done:` Private-note history and restore UX.
  Primary owners should be able to review and recover private-note history without exposing
  GM-only fields.
- `Done:` Private-note search behavior.
  Verify and polish GM search across private notes, primary-owner self-search, and complete
  invisibility for secondary owners.
- `Done:` Relationship editing polish for owners.
  Ensure the owner-facing relationship UI and error handling feel coherent outside a GM-only
  workflow.
- `Done:` Campaign-page character link discoverability.
  Improve the campaign-member UI so linked wiki pages and missing links are both obvious.
- `Done:` LLM proposal compatibility for player characters.
  Verify that session-driven lore proposals continue to update public player-character pages
  cleanly without crossing into private-note content.
- `Done:` Export and import completeness.
  Finish the end-to-end behavior for owner data, private notes, and member-to-page links in
  campaign exports and imports.
- `Done:` Alias and name-history implementation.
  Build the non-destructive rename flow, alias storage, and effective date/session ranges.
- `Done:` Character timeline and structured sidebar follow-on.
  Add public structured sidebar fields and public timeline events to `player_character`
  wiki entries, including editor support, article rendering, history, and export/import
  persistence. Treat this as the first implementation slice rather than the final state of
  the broader structured-character model.

### Wiki Enhancement: Auto-suggest linking to other pages

**Priority:** `P2`

**Why it matters:**
The wiki is much more useful when entries are easy to navigate as a connected graph
instead of isolated pages. When a writer mentions another character, settlement,
organization, item, or event in an article, Quest Board should help turn that mention
into an internal wiki link rather than relying on manual copy/paste and memory.

**Scope:**
- While editing a wiki entry, detect likely references to other approved wiki entries in
  the same campaign based on title and known aliases.
- Offer suggested internal links for those matches in a lightweight review flow rather
  than silently rewriting article text.
- Make it easy to accept a suggestion with one click and insert or apply the link in the
  article body.
- Support suggestions both for full titles and for known aliases where ambiguity is low.
- Show enough context in the suggestion UI that the user can tell which destination page
  will be linked.
- Prefer campaign-local wiki links only; do not suggest links to content outside the
  campaign wiki.
- Work for manually edited articles first; LLM-generated or bot-proposed wiki content can
  use the same suggestion mechanism later.

**Out of scope for the first slice:**
- Do not silently auto-link article text without user review.
- Do not treat text links and structured `LoreRelationship` edges as the same thing.
- Do not attempt broad semantic inference such as "the king" meaning a specific character
  unless that inference is explicit and low-risk.
- Do not expand this into a global Quest Board linking system outside the wiki.

**Follow-on opportunities:**
- Reuse the same matching logic when reviewing LLM-generated lore proposals so proposed
  wiki text can arrive with suggested internal links.
- Add optional suggestions for creating or updating `LoreRelationship` records when a link
  strongly implies a relationship, but keep that as a separate confirmation step.
- Consider a passive article-view mode that highlights unlinked mentions for GMs or editors
  without changing the page automatically.

**Notes:**
- Alias support matters here because character pages may accumulate prior names and titles
  over time.
- A good default is to optimize for precision over recall: fewer, better suggestions are
  more useful than aggressively linking every possible noun phrase.

---


## Frontend

### Session Dashboard Responsive Layout

**Priority:** `P1`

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

### Character Timeline and Structured Sidebar Fields

**Priority:** `P3`

**Why it matters:**
Player-character pages will eventually need to represent more than a block of prose.
Names, titles, allegiances, ranks, offices, marriages, affiliations, and similar
character facts often change over time, and those changes are easier to browse,
search, and sync when they are structured instead of buried in narrative text.
This item is specifically about the campaign wiki representation of player characters,
not a general-purpose character system for the rest of Quest Board.

**Scope:**
- Add a structured sidebar or infobox model for `player_character` entries.
- Support fields such as current title, aliases, affiliations, rank, status, and
  other campaign-relevant identity markers.
- Let structured fields carry effective date or session ranges where appropriate.
- Build on the alias/name-history work so character renames and title changes can
  become part of a broader character timeline.
- Allow timeline facts to reference the session, milestone, or manual edit that
  introduced the change, so provenance is visible later.
- Support both current-state fields and historical entries, so the sidebar can show
  who a character is now without losing prior identities or offices.
- Decide which structured fields are always public, which may be GM-only, and which
  may eventually support player-private visibility for character-specific secrets.
- Make structured fields compatible with LLM proposal/review workflows where useful,
  especially for public facts surfaced in recorded sessions.
- Keep structured fields and the prose article in sync conceptually without forcing
  every fact to be duplicated in both places.
- Consider lightweight relationship-aware fields such as allegiances, memberships,
  mentors, titles granted by, or offices held under another lore entry.
- Render the structured data clearly alongside the main wiki article content.
- Keep the model flexible enough to map into future Foundry character-sheet sync.

**Implementation status:**
- `Done:` Public structured sidebar fields and public timeline events stored directly on
  player-character wiki entries.
- `Done:` Wiki editor support for adding and editing structured sidebar rows and timeline
  events, including session and milestone provenance links.
- `Done:` Article rendering, version history snapshots, and export/import persistence for
  structured sidebar and timeline data.
- `Later:` Visibility-aware structured fields beyond public wiki data, such as GM-only or
  player-private infobox/timeline items.
- `Later:` Richer relationship-aware sidebar semantics, current-vs-historical field
  specialization, and deeper Foundry-oriented mapping.

**Notes:**
- This is intentionally a follow-on item after the ownership/private-notes work in
  Lore Pipeline Step 4c.
- The likely UI direction is a sidebar/infobox treatment rather than mixing these
  fields directly into the article body.
- This should stay scoped to wiki/article presentation and lore structure unless a
  later roadmap item explicitly expands it into other parts of the app.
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
