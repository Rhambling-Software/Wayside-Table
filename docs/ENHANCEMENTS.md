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

### ~~Wikipedia-Style Article View (Step 4d)~~ — shipped

**Priority:** `P2`

**Depends on:** ~~Step 4 (Wiki Redesign)~~ — shipped. ~~Step 4b (Entry Relationships)~~ — shipped.

**Why it matters:**
The current wiki is a filterable card list. The goal is a true campaign encyclopedia where every lore entry is a navigable article — with an infobox, clickable cross-references, and a collapsible category browser — so players and GMs can explore the campaign world the way they'd explore Wikipedia.

**Scope:**

1. **Per-entry URL routing** — each lore entry gets its own addressable route, e.g. `/campaigns/:id/wiki/:entry_id`. Navigating to an entry renders the article view. The sidebar category browser remains the primary way to enter the wiki; clicking an entry navigates to its article URL instead of expanding a card.

2. **Article layout** — three-column Wikipedia-style layout:
   - **Left sidebar**: collapsible sections for each lore type (NPC, Business, Country, Geography, etc.) listing all entries of that type. Acts as a category browser / table of contents for the wiki. Currently active article is highlighted.
   - **Main content area**: the entry's `body` rendered with inline hyperlinks (see point 4). Title, pronouns, and type badge at the top.
   - **Right infobox**: a callout box (Wikipedia sidebar panel) showing art/image if available, quick facts (type, pronouns, location, organization, etc.), relationships (labelled edges to/from this entry with clickable names), and the list of sessions this entry appeared in (linked to session pages).

3. **Image/art support** — add an optional `image_url` (or file upload) field to `LoreEntry` so GMs can attach art or a reference image to any entry. Shown at the top of the right infobox. Backend migration + new upload or URL field. Start with URL input; consider file upload as a follow-on.

4. **Inline hyperlinks in body text** — body text is currently plain prose. Add a lightweight link syntax (e.g. `[[Entry Title]]` or `[[entry_id|Display Text]]`) that the frontend resolves into clickable links pointing to the linked entry's article URL. When an NPC's body mentions a business they own, the GM can link it; clicking it navigates to that business's article. Unresolved links (entry not found) render as plain text or a dimmed "stub" style. Consider a GM-facing link picker to avoid manual ID entry.

5. **Relationship display in infobox** — the infobox shows outgoing and incoming relationships grouped by label. Each related entry name is a clickable link to that entry's article. This is the primary way relationships become navigable (e.g. "Owner of → The Rusty Flagon" is clickable).

6. **Session appearance links** — the infobox lists sessions this entry appeared in. Each session title is linked to that session's detail page.

7. **Back-navigation and breadcrumbs** — browser back works naturally since each article is a real URL. Add a breadcrumb or "← All [Type]" link at the top of the article view to return to the category list.

**Backend changes:**
- New `image_url` (nullable text) column on `lore_entries` (one migration).
- New `GET /api/campaigns/{id}/lore/{entry_id}` single-entry endpoint that returns full entry + relationships + session appearances + related entry titles in one response (avoids N+1 on link rendering).
- Existing endpoints are otherwise unchanged.

**Frontend changes:**
- New route `/campaigns/:id/wiki/:entry_id` → `WikiArticle` component (or page).
- `CampaignWiki` sidebar refactored to navigate to article URLs instead of expanding cards.
- `WikiArticle` component: header, body renderer (link syntax → `<Link>` elements), right infobox, left sidebar (shared with list view).
- Body renderer: parse `[[...]]` tokens, resolve against a fetched entry map, render as React Router `<Link>` or plain text if unresolved.

**Notes:**
- The card list view can remain as the default landing when no entry is selected — it's still useful for browsing.
- The `[[Entry Title]]` link syntax is a GM-authored convention; the bot's lore pipeline does not need to produce links initially. Links can be added manually as the wiki matures.
- Image support ships as a plain `image_url` field (GM can enter a URL in the infobox). Full upload pipeline is tracked under Lore Entry Image Upload below.
- Mobile: infobox collapses below the article body; left sidebar becomes a drawer or top-of-page dropdown.

---

### Lore Entry Image Upload

**Priority:** `P2`

**Depends on:** Wikipedia-Style Article View (Step 4d) — for the infobox surface where images are shown.

**Why it matters:**
GMs want to attach character art, location artwork, and reference images to lore entries. Images make the wiki feel like a real campaign encyclopedia rather than a text database. Supporting both file upload and URL import means GMs aren't locked into one workflow.

**Scope:**

1. **Storage backend** — store uploaded images on the server filesystem (or an S3-compatible bucket if configured). Each image is stored under a campaign-scoped path (`/media/campaigns/{campaign_id}/lore/{entry_id}/{filename}`) to keep files organized and make access control straightforward. Add a `MEDIA_ROOT` / `MEDIA_URL` config pair to the env template.

2. **Upload path (file from disk):**
   - New endpoint: `POST /api/campaigns/{campaign_id}/lore/{entry_id}/image` — accepts `multipart/form-data`, GM-only.
   - Backend validates MIME type against an allowlist (`image/jpeg`, `image/png`, `image/webp`, `image/gif`) using `python-magic` (reads file header bytes, not just the extension) to prevent extension-spoofing attacks.
   - Enforce a max file size (e.g. 8 MB) before reading the body.
   - Strip EXIF metadata from uploaded images using `Pillow` before saving, to avoid leaking GPS coordinates or device info embedded in photos.
   - Re-encode the image through `Pillow` rather than saving raw bytes, so malformed or polyglot files (e.g. an image with embedded scripts) are neutralized.
   - Respond with the stored `image_url` so the frontend can update the entry record immediately.

3. **URL import path (download from external URL):**
   - New endpoint: `POST /api/campaigns/{campaign_id}/lore/{entry_id}/image/from-url` — accepts `{"url": "..."}`, GM-only.
   - Backend fetches the URL server-side (never passes the URL to the browser to fetch). Uses an allowlist of permitted schemes (`https` only — no `http`, `file`, `data`, `ftp`).
   - Enforce a timeout and max response size before reading the body.
   - Validate the resolved IP of the target host against an SSRF blocklist: reject RFC 1918 ranges (10.x, 172.16–31.x, 192.168.x), loopback (127.x), link-local (169.254.x), and the Docker bridge network range. Resolve the hostname before connecting and check again after to guard against DNS rebinding.
   - Once downloaded, apply the same MIME validation, EXIF strip, and Pillow re-encode pipeline as the upload path before saving.
   - Respond with the stored `image_url`.

4. **Delete path:** `DELETE /api/campaigns/{campaign_id}/lore/{entry_id}/image` — removes the stored file and clears `image_url` on the entry. GM-only.

5. **`lore_entries` schema** — `image_url` is already noted in Step 4d as a nullable text column. This item owns that migration and the serving URL. The column stores the internal media URL, not the original external URL.

6. **Static file serving** — serve `/media/` through the backend (or nginx in production) with a `Content-Disposition: inline` header and a strict `Content-Security-Policy` that prevents the browser from executing any scripts embedded in a served file.

7. **Frontend** — image picker UI in the lore entry edit form: two tabs — "Upload from computer" (file input) and "Import from URL" (text field + fetch button). Show a thumbnail preview after upload. Show a remove button if an image is already set.

**Security summary (non-negotiable):**
- MIME type checked by file header (`python-magic`), not file extension.
- Pillow re-encode breaks polyglot/embedded-script files.
- EXIF strip before save.
- URL import: `https`-only, SSRF IP blocklist (RFC 1918 + loopback + link-local), max size + timeout, post-download same pipeline as upload.
- Files served with restrictive CSP; no user-controlled filenames in served paths.
- GM-only write access; campaign-scoped storage paths.

**Notes:**
- If S3-compatible storage is configured, the upload and URL-import endpoints write to the bucket instead of disk; the delete endpoint removes from the bucket. Keep the local-disk path as the default so the feature works without external dependencies.
- Animated GIFs are supported (Pillow preserves frames on re-encode). SVG is explicitly excluded — SVG is XML and can contain embedded scripts; it cannot be safely neutralized by Pillow.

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

### ~~Full Campaign Summary/Storyline~~ — shipped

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

5. **Frontend — wiki landing page:** The storyline replaces the current card list as the default view when navigating to `/campaigns/:id/wiki`. The left category sidebar remains so users can browse to individual article pages, but the main content area on landing shows the storyline prose rather than a grid of entry cards. Entry cards are retired from the wiki entirely — the category sidebar links navigate directly to article URLs (Step 4d style), and there is no intermediate card list step.

6. **Frontend — storyline layout:** Clean readable prose, similar to the article body view. All campaign members can read. GM sees "Edit", "Regenerate chapter" (append next session), and "Full regenerate" (rebuild from scratch) controls. If no storyline exists yet, show a placeholder prompt for the GM to generate the first one.

**Notes:**
- Append-only is the default to keep LLM costs low on long campaigns; full regenerate is available for when the GM wants a fresh pass or changes the narrative style.
- GM edits are freeform — the next append will incorporate the edited text as-is as the "prior story so far."
- Retiring the card list is intentional — the article view (Step 4d) and the category sidebar together replace the browsing role the cards used to serve. The search bar can move into the sidebar or the storyline landing header.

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
- lore pipeline step 4b (entry relationships): LoreRelationship table, directed labelled edges with optional inverse label, GM CRUD, bot auto-proposal after lore pipeline runs, GM review queue for relationship proposals, relationship chips shown inline on each wiki entry
- lore pipeline step 4d (Wikipedia-style article view): per-entry URL routing at /wiki/:entryId, three-column layout (left category browser, article body, right infobox), [[Entry Title]] inline link syntax, infobox with image URL, relationships, session appearances, collapsible sidebar sections
- full campaign summary/storyline: CampaignStoryline model + Alembic migration, update_campaign_storyline Celery task (append-only by default, full-regenerate on demand), GM narrative style picker, GM edit/regenerate/append controls, storyline replaces card list as wiki landing at /wiki, /wiki/entries for entry browser, auto-triggered after process_audio summarisation

See `docs/ROADMAP-COMPLETED.md` for the condensed completed roadmap archive and
`CHANGELOG.md` for release detail.
