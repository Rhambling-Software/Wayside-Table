# Quest Board Completed Roadmap

This file keeps a short record of notable roadmap items that have shipped.

It is intentionally selective.

- Open work is tracked in [Forgejo milestones and issues](https://git.rhoving.com/rbrooks/Wayside-Table/milestones).
- Use `CHANGELOG.md` for detailed release history.

---

## Completed Highlights

### Core Scheduling and Campaign Management

- OIDC authentication, with an optional `INVITE_CODE` registration gate that a
  working campaign invite link also satisfies (#643)
- Campaign invite links that expire, can be limited to a number of uses and
  revoked, with optional GM approval of new members (#643)
- Campaign CRUD, membership, GM/player roles, and leave-campaign flow
- Vote, direct, and tentative scheduling modes
- Voting grid, score calculation, best-slot highlighting, and vote auto-close
- Configurable reminders and automatic session completion
- Optional fourth session reminder: campaign settings now support up to four
  reminder offsets while preserving the existing three-reminder default; the
  backend accepts four offsets and rejects five or more.
- Session detail completion controls with backend-aligned eligibility handling
- Session dashboard responsive layout with mobile single-column fallback and
  multi-column left/main/right rails on larger screens
- Calendar exports and next-session countdowns
- Campaign archive mode with GM archive, admin restore, archived dashboard
  separation, and clear archived-state labeling

### Notifications and Bot Foundations

- Discord webhook notifications with campaign and global configuration
- Discord bot integration, bot API key flow, and bot-routed notifications
- Vote-mode session proposal delivery now posts directly to the bot's
  `/notify` endpoint when `bot_url` is configured, falling back to Redis
  pub/sub only if HTTP delivery fails so a temporarily disconnected Redis
  subscriber no longer loses the proposal event.
- Vote non-responder reminders: vote-mode sessions now schedule a default-on,
  one-time three-day nudge for still-proposed sessions; linked Discord players
  who have not voted on any proposed slot are pinged through the bot, while
  unlinked non-responders are included by name for GM context.
- Reaction voting, attendance RSVP reactions, and Discord account linking
- `/next`, `/recap`, `/note`, and `/ask` Discord commands
- Voice recording upload pipeline, attributed transcripts, summary feedback, and
  session summarisation notifications

### Campaign Memory and Reference Tools

- Session notes, campaign journal, attendance tracking, and milestones
- Session summary and transcript search: campaign pages include a compact
  session search panel backed by Postgres full-text search; summaries are
  available to all members, transcript matching is GM-only, and snippets link
  back to the matching session.
- Campaign wiki / lore entries
- Bot-proposed lore additions and updates with GM review, approval, and
  version-safe edits against existing lore
- Lore type expansion from 6 to 13 categories (player_character, npc,
  settlement, country, geography, organization, deity, business,
  historical_event, artifact, creature, concept, document)
- Lore pipeline Step 3: multi-pass chunked extraction (Option D) — transcript
  chunked into overlapping segments, parallel per-chunk LLM extract, LLM
  deduplication, parallel per-category match against existing wiki, final
  consolidation; intermediate results checkpointed in `lore_extract_cache` so
  no work is lost on failure; admin toggle for single-pass fallback;
  `extracting`/`matching` sub-states visible to the GM
- Lore pipeline Step 4 (wiki redesign): dedicated `/campaigns/:id/wiki` route
  with Wikipedia-style sidebar category navigation, GM notes fully invisible to
  players, per-entry AI summary, `LoreSessionAppearance` join table, NPC
  tracker merged into lore as `entry_type=npc`
- Lore pipeline Step 4b (entry relationships): `LoreRelationship` table with
  directed labelled edges and optional inverse labels, GM CRUD inline on each
  wiki entry, bot auto-proposes relationships after the lore pipeline runs,
  GM review queue for relationship proposals alongside entry proposals
- Lore pipeline Step 4d (Wikipedia-style article view): per-entry URL routing
  at `/campaigns/:id/wiki/:entryId`, three-column layout (collapsible left
  category browser, article body, right infobox), `[[Entry Title]]` inline link
  syntax rendering as React Router links between articles, infobox with GM-editable
  image URL, type, pronouns, labelled relationship links, and session appearance
  links; `image_url` column on `lore_entries`; single-entry API endpoint bundling
  entry + relationship stubs + session stubs; entry titles in list and NPC card
  views link directly to article pages
- Re-post approved summary to Discord: `summary_discord_message_id` stored on
  session after bot posts the draft embed; `approve_audio` fires
  `session_summary_approved` bot event; bot deletes draft and reposts clean
  approved embed without feedback reactions; `NotFound`/`Forbidden` handled
  gracefully
- Session summary approval payload hardening: `session_summary_approved` bot
  events now nest title, campaign name, summary, and draft message id under
  `extra`, matching the bot dispatcher contract and preventing blank approved
  summary embeds.
- Campaign journal auto-update: `generate_journal_entry` Celery task produces
  a single-paragraph public `SessionNote` (attributed to the GM) via LLM after
  transcript approval; idempotent (skips if public note already exists);
  `backfill_journal_entries` task queued on worker startup catches sessions
  summarised before this feature shipped; `journal_entry_enabled` boolean on
  `Campaign` (default false) gates generation; GM toggles it in campaign
  settings; backfill respects the flag (migration `w3x4y5z6a7b8`)
- Full campaign storyline: `CampaignStoryline` model (one row per campaign)
  with `body`, `last_updated_session_id`, and `generated_at`; storyline is
  built by concatenating session summaries in chronological order, each
  formatted as `Chapter N — Title`; no LLM call — reliable at any session
  count; auto-rebuilt whenever a session summary is saved (manually or via
  the audio pipeline); GM can manually edit or trigger a full regenerate;
  `narrative_style` on `Campaign` reserved for future summary-generation
  tone control; storyline replaces card list as wiki landing at
  `/campaigns/:id/wiki`; entry browser at `/campaigns/:id/wiki/entries`
- Wiki IA cleanup: `/campaigns/:id/wiki/entries` is now a legacy redirect to
  `/campaigns/:id/wiki`; user-facing wiki navigation no longer exposes an
  "All entries" destination; category browsing happens through the wiki
  sidebar and article pages; article edit affordances route to dedicated
  article edit URLs instead of the old entries page
- Campaign dashboard wiki simplification: the campaign dashboard no longer
  embeds a list-style wiki preview; the wiki tab acts as a launcher into the
  full wiki workspace, opens the wiki in a new tab, and removes the old
  dashboard-level `+ New entry` shortcut
- Lore entry image upload: GM can attach images to wiki entries via file
  upload or URL import directly from the article infobox; two-tab picker
  (Upload file / Import URL) with preview and Remove button; file upload
  validates MIME type via `python-magic` (header bytes, not extension),
  re-encodes through Pillow (strips EXIF, neutralises polyglot files), GIF
  animation preserved; URL import is `https`-only with RFC 1918/loopback
  SSRF blocklist and DNS rebinding guard (resolved before and after fetch);
  files stored under campaign-scoped paths on a shared Docker volume; nginx
  serves `/media/` with `default-src 'none'` CSP and immutable cache
  headers; `MEDIA_ROOT` / `MEDIA_URL` / `MEDIA_MAX_UPLOAD_BYTES` config
- NPC tracker removal: standalone NPC tracker replaced by `entry_type=npc`
  lore entries; `npcs` and `npc_appearances` tables dropped
- Lore full-text search
- Lore entry version history and restore flow
- Wiki editor link suggestions: create/edit forms in `CampaignLore.jsx` can
  manually refresh body-link suggestions against approved same-campaign entries,
  skip ambiguous alias/title collisions and already-linked text, show
  occurrence-level context, apply one or all suggestions into `[[Entry Title]]`
  syntax before save, and keep suggestion state invalidated when the body
  changes so stale spans are never applied
- Campaign export
- Campaign import and restore: lossless zip format (`data.json` + human-readable
  Markdown); always creates a new campaign; importing user becomes GM; original
  members restored as unlinked stubs the GM assigns to real accounts; covers all
  content (sessions, notes, attendance, lore with gm_notes/relationships/appearances,
  NPCs, milestones, storyline); atomic failure with descriptive errors; available
  to any GM from the Dashboard and to admins from the Admin panel
- Imported member assignment now preserves player-character wiki links even when
  the imported stub's direct character FK is missing but an exact matching
  preserved lore-owner row identifies the character page.
- Campaign analytics, including public share links
- Lore pipeline Step 4c (player-editable entries): ownership data model with primary/secondary
  roles and player-private notes; permission-aware API responses; player and owner editing
  flows; GM owner-management UI; campaign-page character editor with explicit create/link
  options; character assignment sync rules (rename vs. relink); private-note history and
  restore UX; private-note search (GM full, primary-owner self, secondary invisible); owner
  relationship editing; campaign-page character link discoverability; LLM proposal
  compatibility for player-character pages; export/import completeness for owner data and
  private notes; alias and name-history with non-destructive rename and effective
  date/session ranges; public structured sidebar fields and timeline events with editor
  support, article rendering, version history, and export/import persistence
- Visibility-aware structured character data: sidebar fields and timeline events
  now support public, GM-only, and player-private visibility; API responses,
  article/version views, and lore search respect the viewer's GM/owner role;
  player edits preserve hidden GM items; export/import schema `7` preserves
  structured item visibility.
- GM Campaign Planning Workspace: GM-only `/campaigns/:id/planning` route with four panels —
  name generator (with Redis-cached background pre-generation via Celery, 2-hour TTL,
  per-campaign Redis lock to prevent duplicate tasks), arc board (CRUD + reorder for
  `campaign_arcs` with planned/active/concluded status), session beat planner (GM notes
  attached to a session before it runs), and plot thread tracker (open threads linked to
  sessions and lore entries); name generator removed from session detail page
- Wiki article-native editor: article edit and create flows move to
  `/campaigns/:id/wiki/:entryId/edit` and `/campaigns/:id/wiki/new`; route-controlled
  read/edit modes inside `WikiArticle.jsx`; editor preserves breadcrumbs, page identity,
  and wiki context with no card-list or accordion framing; all public fields (title, entry
  type, pronouns, body, GM notes, private character notes for player characters) are
  editable inline; link suggestions carry over from the old form; article body rendered as
  Markdown with a formatting toolbar (bold, italic, underline, headings H1–H3, bullet and
  numbered lists, external links, inline images, tables); `[[Entry Title]]` wiki-link
  syntax continues to work inside Markdown body text; private character notes scoped
  exclusively to `player_character` entries
- Lore proposal review queue restored: bot-generated entry and relationship
  proposals moved from dead `CampaignWiki.jsx` into `CampaignStoryline.jsx`
  (the active wiki landing at `/campaigns/:id/wiki`); GMs can approve, edit,
  and discard entry proposals and approve/discard relationship proposals
  directly from the wiki landing page; `CampaignWiki.jsx` deleted
- Wiki LLM draft review pipeline: `lore_entry_drafts` stores one in-progress
  LLM draft per article; GM-triggered rephrase and bot proposal merges now run
  asynchronously through Celery, preserve wiki links and markdown in prompts,
  show a dedicated draft review page, support inline edits, feedback iterations,
  approval with `LoreEntryVersion` snapshots, and discard.

### Live-Play Tooling

- GM Workbench (v3.10.0): GM Planning became a unified generation surface — a tool
  registry behind one generalized `POST …/workbench/{tool}/generate` endpoint (sync
  or async via Celery), a persistent per-campaign `GenerationResult` scratchpad with
  retention pruning, and eight campaign-grounded tools (read-aloud descriptions,
  rumor mill, random tables, loot parcels, instant NPCs with a background-warmed
  pool, NPC voice cues, session prep sheets, recurring-series title suggestions).
  Every result routes through the existing draft-review rail, so nothing
  auto-overwrites canon.
- Session Reference Shelf (v3.11.0): a per-session, GM-only board of reference cards
  — GM Workbench output and pinned wiki entries — that a GM keeps open during play.
  Cards hold the position they are dropped in and are never auto-reflowed; they show
  a glance-compressed face with detail one tap away, accrue "tonight" notes, and can
  be promoted to a large "now playing" spotlight. Ctrl-K opens a fuzzy quick-switcher
  over the shelf then the wiki, and number keys stage the cards on screen.
- Scene packs: cards carry a free-text scene tag, and the board swaps between named
  scenes in one tap. Swapping *hides* cards rather than moving them, so each scene
  keeps the exact layout the GM left it in.
- Reveal-to-table: each card carries a player-safe layer distinct from its GM-only
  content, shown to players in Quest Board (`/sessions/:id/table`) or as a Discord
  embed. When the GM has not authored one, the server derives a conservative default
  from read-aloud fields and public summaries only — never GM notes or secrets — and
  refuses to reveal rather than guess. Reveals are frozen at the moment of showing,
  can be revoked, and survive their card being discarded. Surfaces are a dispatch
  registry, so a future one (a Foundry scene) is an entry rather than a branch.
- Carry-forward pins: a pinned card rides forward onto every later session as an
  interval over the campaign's session timeline. Wiki cards render live; generated
  cards stay frozen. Completing a session harvests each wiki card's notes into that
  entry's GM notes; cancelling prunes untouched carried cards; unpinning migrates
  notes off the dropped cards rather than losing them.
- End-of-session sweep: one triage pass over every card touched tonight — promote to
  the wiki through an AI clean-up draft, carry forward, or discard.
- Warm cold-open: the shelf opens with the previous session's recap, the plot threads
  still open, and a count of cards carried in. All derived on read, and the recap
  steps over cancelled and unsummarised sessions to find the last one with something
  to say.
- AI story-arc suggester: reads recent sessions, arcs, threads, and wiki entries to
  propose candidate campaign arcs in the Workbench result rail; accepting one creates
  a `CampaignArc`.

### Admin and Operations

- Notification settings UI, SMTP configuration, and recap email opt-ins
- Bot settings UI
- Recording admin console and transcript approval flow
- Recording dashboard refinements: live status now shows captured speakers and
  voice-channel members who are present but have not produced audio yet.
- Recording dashboard SSE: live recording status now streams over Server-Sent
  Events from `GET /api/sessions/{id}/record/stream`, replacing the old
  2-second dashboard polling loop while keeping a fetch-based reconnect
  fallback.
- Redis pub/sub bot messaging: backend notification events publish to Redis
  instead of POSTing to the bot, the bot subscribes and dispatches the same
  notification payloads, and live recording status is published to
  `recording:{guild_id}` with a cached backend status fallback.
- Scheduled database backups and backup log UI
- Guarded production migration workflow: `make backup-now` and
  `make migrate-safe` now run an explicit DB preflight, take an immediate
  `pg_dump` snapshot, and then apply Alembic migrations.
- Security hardening for verified Discord links, backup path scoping, audio path
  validation, reduced bot secret exposure, and proxy-aware rate limiting

### Export and Restore Hardening

- Campaign export/import schema `3`: lore/wiki image files are now bundled into
  the export zip and restored on import instead of preserving only the
  `image_url` string.
- NPC tracker schema repair at head: idempotent migration restores
  `npcs`/`npc_appearances` from lore data if a database reached head without
  those tables, preventing export/runtime failures on drifted installs.

### Frontend Quality and Regression Coverage

- Vitest + React Testing Library frontend test stack
- Full page regression coverage: Dashboard, CampaignDetail, SessionDetail,
  CampaignLore, Admin, Profile, Login, AuthGuard (75 tests across 8 files)
- GM-vs-player permission tests across all major pages
- API error state and loading state coverage
- Forgejo CI workflow (`.forgejo/workflows/ci.yml`) running frontend and
  backend tests on every push and pull request to main

---

## Archived Planning Sources

The following planning files were retired during roadmap cleanup because they
had become historical or duplicated completed work:

- `todo.md`
- `docs/quest-board-plan.md`
- `docs/BotBuildPlan.md`
- `docs/questboard-improvements.md`

Historical implementation detail for shipped work remains available in
`CHANGELOG.md` and the git history.
