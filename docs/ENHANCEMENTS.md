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

## Recommended execution order

| # | Item | Priority | Size | Why this position |
|---|------|----------|------|-------------------|
| 1 | Fix: summary-approval blank message | P1 | XS | Root cause identified; tiny surgical fix |
| 2 | Fix: proposed-session post delay | P1 | S–M | User-visible regression; needs telemetry first |
| 3 | Wiki LLM Drafts — Foundation | P1 | M | Unblocks #4 and #6; pure backend, shippable via Swagger |
| 4 | Wiki LLM Drafts — GM Rephrase + Review UI | P1 | M | Depends on #3; the user-visible feature |
| 5 | Investigate: `character_lore_entry_id` null after assign | P2 | M | Two failing tests + silent data loss bug |
| 6 | Wiki LLM Drafts — Migrate Proposal Approval | P2 | S | Behavior change to shipped flow; review in isolation |
| 7 | Fourth Session Reminder Option | P2 | S | Small, additive, well-scoped |
| 8 | Recording and Transcript Search | P2 | M | High user value, no new infra needed |
| 9 | FoundryVTT Phase 1 (`actor_to_member` only) | P2 | L | High value but big — do after smaller P2s |
| 10+ | P3/P4 backlog | P3–P4 | varies | Don't pull forward |

**Execution rules for whoever picks this up:**
- One roadmap item per PR.
- Cross-component changes (bot + backend that share an API contract) go in one PR — see root `CLAUDE.md`.
- After each shipped item, move it to `docs/ROADMAP-COMPLETED.md` and add a `CHANGELOG.md` entry.
- Migration discipline: every schema change → new Alembic revision; never edit existing ones; import every new model in `models/__init__.py`.

---

## Near-Term

### Bug: Session summary not re-posted to Discord after GM approval

**Priority:** `P1`

**Symptom:** After the GM approves a session audio recording, a Discord embed is posted but it is **blank** — no session name, no summary, no campaign name. The original (pre-approval) summary embed posts correctly.

**Root cause (identified):** Payload shape mismatch.

The bot's `on_bot_notify` dispatcher reads `extra = payload.get("extra") or {}` at [bot/questboard_bot/cogs/notifications.py:159](../bot/questboard_bot/cogs/notifications.py#L159) and passes only `extra` to handlers. All other events (e.g. `session_summarised` at [webapp/backend/app/tasks/reminder_tasks.py:1555-1559](../webapp/backend/app/tasks/reminder_tasks.py#L1555-L1559)) nest their fields under `"extra": {...}`.

But `approve_audio` at [webapp/backend/app/routers/sessions.py:458-469](../webapp/backend/app/routers/sessions.py#L458-L469) puts `title`, `summary`, `campaign_name`, and `summary_discord_message_id` at the **top level** of the payload — so `extra` is `{}`, and `_handle_summary_approved` falls back to `"Untitled Session"` / `""` defaults, producing the blank embed.

**Fix:** In [sessions.py:458-469](../webapp/backend/app/routers/sessions.py#L458-L469), nest the four fields inside an `"extra"` key. Keep `event_type`, `session_id`, `guild_id`, `channel_id` at top level:

```python
await publish_bot_event_async({
    "event_type": "session_summary_approved",
    "session_id": str(session_id),
    "guild_id": campaign.guild_id,
    "channel_id": campaign.notification_channel_id,
    "extra": {
        "title": session_title or "Untitled Session",
        "campaign_name": campaign.name,
        "summary": session_summary or "",
        "summary_discord_message_id": summary_msg_id,
    },
})
```

**Verification:** Approve a recorded session in the GM UI; confirm the green "Session Summary Approved — *title*" embed posts with summary body, and the original draft embed is deleted. Add a unit test mocking `publish_bot_event_async`, capturing the dict, asserting the `extra` shape — the bug exists *because* nobody asserted on payload shape.

**Don't:** Pursue the guild_id / notification_channel_id guard-condition angle. The user confirmed a message *did* arrive, just empty — guards are working.

---

### Bug: Vote-mode session proposal not posted to Discord (delayed)

**Priority:** `P1`

**Symptom:** When a GM creates a vote-mode session, the Discord embed eventually posts, but with a long delay (~30 min observed) instead of near-instant.

**Important: the user's hypothesis is wrong.** The dispatch path is *already designed to be near-instant* — there is no scheduled job involved. The path is:

`create_session` → `send_session_proposed.delay()` (Celery)
→ `publish_bot_event()` (Redis pub/sub on `qb:bot:notifications`)
→ bot's `listen_for_bot_notifications` ([bot/questboard_bot/services/redis_bus.py:42-82](../bot/questboard_bot/services/redis_bus.py#L42-L82))
→ `bot.dispatch("bot_notify", payload)` → `_handle_proposed`.

The only periodic beat task is `poll_session_reminders` (every 60s) — it does **not** deliver `session_proposed` events. So the real delay cause is one of:

1. **Celery worker queue is backed up** (long-running tasks blocking the queue — e.g. a slow `process_audio` ahead of it).
2. **Celery worker isn't running / has crashed**, and the task only fires after a worker restart.
3. **Bot's Redis subscriber was disconnected** when the event was published. Pub/sub is fire-and-forget; the retry/reconnect at [redis_bus.py:71-77](../bot/questboard_bot/services/redis_bus.py#L71-L77) backs off up to 30s and any publishes during that window are lost forever.

**Investigate before changing code:**

1. Reproduce by creating a vote-mode session with `docker compose logs -f backend bot redis` running. Note timestamps of:
   - "Sending session_proposed" (add this log line if missing)
   - The Redis `PUBLISH qb:bot:notifications` line
   - The bot's "Subscribed to Redis channel" message
   - The bot's "Posted session_proposed" log
2. `docker compose exec backend celery -A app.tasks.celery_app inspect active` and `inspect reserved` — check for backlog.
3. `redis-cli pubsub numsub qb:bot:notifications` while the bot is running — should be `1`. If `0`, the bot's subscriber is dead.

**Likely fix (only after confirming cause):** Add an HTTP fallback so `send_session_proposed` mirrors the "bot notification routing pattern" from [webapp/CLAUDE.md](../webapp/CLAUDE.md): POST to `{bot_url}/notify` with `X-Bot-Key`, fall through to webhook on failure. This eliminates pub/sub as a single point of delivery. Pattern to copy: `poll_session_reminders` fall-through at [reminder_tasks.py:1137](../webapp/backend/app/tasks/reminder_tasks.py#L1137).

**Don't:** Add a periodic catch-up poll. The user explicitly asked to avoid that complexity, and pub/sub + HTTP fallback already covers the failure modes.

**Relevant code:**
- [webapp/backend/app/services/session_service.py:194-214](../webapp/backend/app/services/session_service.py#L194-L214) — dispatches `send_session_proposed.delay(...)`
- [webapp/backend/app/tasks/reminder_tasks.py:1280-1311](../webapp/backend/app/tasks/reminder_tasks.py#L1280-L1311) — task body, publishes pub/sub
- [bot/questboard_bot/cogs/notifications.py](../bot/questboard_bot/cogs/notifications.py) — `_handle_proposed`

---

### Investigate: character_lore_entry_id lost on unlinked member assignment

**Priority:** `P2`

**Context:** Two backend tests remain failing (`test_gm_can_assign_unlinked_member_to_real_user`,
`test_import_preserves_member_stub_character_lore_link`). Both fail because after
`assign_unlinked_member` commits, the new `CampaignMember.character_lore_entry_id` comes back
`NULL` from the DB — even though it was set correctly before the commit.

**Production impact:** When a GM assigns an imported member stub to a real user, the character's
lore entry link silently drops. Only triggered by the campaign import → member assignment flow.

**Investigation order (cheapest first):**

1. **Inspect the SQL.** Set `echo=True` on the test engine in [webapp/backend/tests/conftest.py](../webapp/backend/tests/conftest.py), run only the failing test, grep for any `UPDATE campaign_members SET character_lore_entry_id = NULL`. This tells you whether the null happens Python-side or DB-side.
2. **Check the FK definition** on `campaign_members.character_lore_entry_id`. If it's `ON DELETE SET NULL` referencing `lore_entries`, and any code path is deleting/replacing a lore entry during the assign flow, that's the cause. The column likely originated in migration `930af97f5798` or a successor.
3. **Look for ORM cascades / event listeners** on `UnlinkedMember` deletion — `cascade="all, delete-orphan"` or a `before_flush` listener that touches `CampaignMember`.
4. **Check refresh semantics.** `db.refresh(member)` after a commit re-loads from DB; if step 1 shows the column truly is `NULL` in DB, refresh just confirms it.

**Fix shape (likely):** Either remove the offending cascade, OR explicitly re-set `member.character_lore_entry_id = stub.character_lore_entry_id` *after* the stub deletion and before commit. **Don't** paper over it with a re-fetch — find why it's being nulled.

**Relevant code:** [webapp/backend/app/services/campaign_service.py](../webapp/backend/app/services/campaign_service.py) → `assign_unlinked_member` (~L283). See [TEST_FIX_STATUS.md](../TEST_FIX_STATUS.md) for full investigation notes.

---

### Wiki LLM Drafts — Foundation

**Priority:** `P1`

**Size:** M

**Why it matters:**
Two existing/desired flows want a "review the LLM's output before persisting" gate:
1. **GM-triggered rephrase** of a wiki article (new feature) — see [Wiki LLM Drafts — GM Rephrase + Review UI](#wiki-llm-drafts--gm-rephrase--review-ui).
2. **Bot lore proposal approval** ([WikiProposals.jsx](../webapp/frontend/src/pages/WikiProposals.jsx)) — currently merges synchronously on click via [`approve_lore_proposal`](../webapp/backend/app/services/lore_service.py#L323) with no chance to review or edit before the merged body overwrites the entry.

This item builds the shared backend mechanism that both flows plug into. Ship it standalone (no UI) — it is exercisable via Swagger and unblocks the other two items.

**Scope:**

1. **New table `lore_entry_drafts`** (one draft at a time per entry, enforced by a unique index on `lore_entry_id`):
   - `id` (UUID), `lore_entry_id` (FK), `source_proposal_id` (nullable FK to a `lore_entries` row that is itself a bot proposal — used by the proposal-migration item)
   - `current_title`, `current_body`, `current_pronouns`, `current_sidebar_fields` (JSONB), `current_timeline_events` (JSONB)
   - `status` (enum: `generating` / `ready` / `failed`)
   - `iteration_count` (int), `last_directive` (text, nullable — the GM's most recent comment to the LLM), `last_error` (text, nullable)
   - `requested_by` (FK users), `requested_at`, `updated_at`
   - New Alembic revision; import the new model in `models/__init__.py`.

2. **Two LLM prompt templates** in [audio_service.py](../webapp/backend/app/services/audio_service.py) (or a new `lore_prompts.py` if cleaner) with **explicit formatting/link preservation rules**:
   - New `_LORE_REPHRASE_SYSTEM_PROMPT`: rephrase/clean up an existing entry without changing meaning. Accepts optional GM directives and an optional iteration comment.
   - **Updated** `_LORE_MERGE_SYSTEM_PROMPT` ([audio_service.py:112-124](../webapp/backend/app/services/audio_service.py#L112-L124)): currently says "preserve all existing content" but does not call out wiki-links or markdown specifically. Both prompts must add these clauses verbatim:
     > Preserve every wiki link of the form `[[Title]]` and `[[Title|Display]]` exactly as written — do not rename, remove, or reformat them.
     > Preserve all markdown formatting: headers (`#`–`####`), bullet/numbered lists, **bold**, *italics*, blockquotes, horizontal rules, tables, images, code blocks, and `[text](url)` links.
     > Never invent facts not present in the input.

3. **Service layer** in `lore_service.py` (or new `draft_service.py`):
   - `start_rephrase_draft(entry, directives)` — creates a draft row in `generating`, queues the Celery task, returns the row.
   - `start_merge_draft(target_entry, source_proposal, ...)` — same but seeded with target body + proposal body (used by the proposal-migration item later).
   - `iterate_draft(draft, comments)` — sets status back to `generating`, queues a Celery task with `current_body + comments`.
   - `apply_draft_inline_edit(draft, updates)` — GM-side edits to the draft fields (no LLM call).
   - `approve_draft(draft, editor_id)` — calls existing [`update_lore_entry`](../webapp/backend/app/services/lore_service.py#L389) (which already snapshots a `LoreEntryVersion`), then deletes the draft and (if present) the `source_proposal_id` entry. **Reuse the existing version snapshot logic — do not write a new one.**
   - `discard_draft(draft)` — delete row.

4. **Celery task** in [reminder_tasks.py](../webapp/backend/app/tasks/reminder_tasks.py) or a new `lore_tasks.py`: takes `draft_id`, loads draft + entry, calls the configured LLM via [`generate_structured_text`](../webapp/backend/app/services/audio_service.py), writes the result into `current_body`, sets `status=ready` (or `failed` with `last_error`). The synchronous-on-approve pattern from `approve_lore_proposal` is wrong for this — Ollama can take 10–30s per turn.

5. **New endpoints** under the existing campaign router (`require_gm` dependency on all of them):
   ```
   POST   /api/campaigns/{cid}/lore/{entry_id}/drafts            body: {directives?: str, source_proposal_id?: uuid}
   GET    /api/campaigns/{cid}/lore/{entry_id}/draft             returns current draft or 404
   PATCH  /api/campaigns/{cid}/lore/{entry_id}/drafts/{did}      GM inline edits to draft fields
   POST   /api/campaigns/{cid}/lore/{entry_id}/drafts/{did}/iterate   body: {comments: str}
   POST   /api/campaigns/{cid}/lore/{entry_id}/drafts/{did}/approve   → 200 with the updated LoreEntry
   DELETE /api/campaigns/{cid}/lore/{entry_id}/drafts/{did}
   ```
   - 409 from `POST /drafts` if a draft already exists for the entry (one-at-a-time, per design).
   - All draft mutations bump `updated_at` so the frontend can poll.

6. **Tests:**
   - Service: start_rephrase → fake LLM → approve → verify `LoreEntryVersion` snapshot exists and entry body == draft body.
   - Service: iterate increments `iteration_count` and replays through the LLM.
   - Service: approve deletes both the draft and any `source_proposal_id` entry.
   - Router: `POST /drafts` 409 when a draft already exists.
   - Prompt: snapshot test confirming the rephrase prompt contains the wiki-link and markdown preservation clauses (regression guard for the user's "don't strip my links" requirement).

**Don't:**
- Don't persist intermediate LLM iterations in their own table — only the current draft body. The user confirmed this.
- Don't allow more than one draft per entry — keep it one-at-a-time. Confirmed by the user.
- Don't call `update_lore_entry` from anywhere except `approve_draft` in this feature; the existing `LoreEntryVersion` snapshot inside it is the single write point.
- Don't merge synchronously inside the approve endpoint. The LLM call is the Celery task; approve only persists the already-`ready` draft.

**Dependencies:** none. This ships before any UI.

**Relevant code (for the implementer):**
- [lore_service.py:323-373](../webapp/backend/app/services/lore_service.py#L323-L373) — current `approve_lore_proposal`; logic to lift into the new draft pipeline (but do not delete it yet — the proposal-migration item handles that)
- [audio_service.py:643-678](../webapp/backend/app/services/audio_service.py#L643-L678) — `merge_lore_entry_body`; the LLM call shape to mirror
- [lore_entry_version.py](../webapp/backend/app/models/lore_entry_version.py) — existing version snapshot, reused by approve
- [settings_service.py](../webapp/backend/app/services/settings_service.py) — `LLMConfig` retrieval pattern

---

### Wiki LLM Drafts — GM Rephrase + Review UI

**Priority:** `P1`

**Size:** M

**Depends on:** Wiki LLM Drafts — Foundation

**Why it matters:**
GMs want to clean up or rephrase a wiki article through the LLM, but only after reviewing the output — and want the option to either edit the result inline or send it back with comments for another pass. Today the only LLM-touch on the wiki is during bot-proposal approval, and there is no review gate at all.

**Scope:**

1. **New "Rephrase with LLM" button** on the wiki article read view at [WikiArticle.jsx:~1198](../webapp/frontend/src/pages/WikiArticle.jsx#L1198), gated by the existing `isGm` check (mirror [WikiArticle.jsx:1519-1525](../webapp/frontend/src/pages/WikiArticle.jsx#L1519-L1525) — the delete button pattern). Clicking it opens a small modal with an optional "directives" textarea ("e.g. tighten the prose; expand the temple section"). Submitting calls `POST /drafts`.

2. **New DraftReview UI** (new page or a modal — page is probably cleaner given the side-by-side diff):
   - Loads via `GET /lore/{entry_id}/draft`. Polls every 2s while `status=generating`.
   - Side-by-side or stacked diff: current body (read-only) vs. proposed body (editable textarea). Use the same `[[wiki-link]]` rendering pipeline as the read view ([WikiArticle.jsx:206-279](../webapp/frontend/src/pages/WikiArticle.jsx#L206-L279)) on the rendered preview pane.
   - Three actions:
     - **Approve** → `POST /drafts/{did}/approve` → redirect back to the article (now showing the new version).
     - **Send back to LLM with comments** → opens an inline comment textarea, then `POST /drafts/{did}/iterate`. UI returns to the loading state.
     - **Discard** → confirm dialog → `DELETE /drafts/{did}`.
   - Inline edits to title/pronouns/body autosave via `PATCH /drafts/{did}` (debounced).

3. **Banner on the wiki article read view** when a draft exists for that entry: "An LLM draft for this article is awaiting review — [Open review →]". Only visible to GMs.

4. **API client functions** in [frontend/src/api/campaigns.js](../webapp/frontend/src/api/campaigns.js): `startRephraseDraft`, `getCurrentDraft`, `patchDraft`, `iterateDraft`, `approveDraft`, `discardDraft`.

5. **Tests:** Vitest component test for the gating (Rephrase button only renders for GM); one test confirming the polling stops when status hits `ready` or `failed`.

**Don't:**
- Don't auto-open the review UI on draft creation — the LLM call is async; let the user navigate to the banner when ready.
- Don't render the wiki-link preview on the editable side; only on the read-only side. The editor is plain markdown text. (Same as the existing edit mode at [WikiArticle.jsx:~1500](../webapp/frontend/src/pages/WikiArticle.jsx).)
- Don't support multiple drafts per entry — see foundation item.

**Verification (manual):**
- GM presses Rephrase → banner appears, draft generates, review page shows the LLM output → GM edits inline, presses Approve → new `LoreEntryVersion` row exists, body matches the GM's edited text, the entry's edit-history UI ([WikiArticle.jsx:1848-1881](../webapp/frontend/src/pages/WikiArticle.jsx#L1848-L1881)) shows the new version.
- Same flow but with "Send back with comments" → confirms the directive reached the LLM (check `iteration_count == 2` in DB) and a new draft body returned.
- Inspect a rephrased article that originally contained `[[Some Other Page]]` — the link must still be present and resolvable (regression guard for the user's preservation requirement).

---

### Wiki LLM Drafts — Migrate Proposal Approval to Draft Pipeline

**Priority:** `P2`

**Size:** S

**Depends on:** Wiki LLM Drafts — Foundation, Wiki LLM Drafts — GM Rephrase + Review UI

**Why it matters:**
Today, approving a bot lore proposal at [WikiProposals.jsx](../webapp/frontend/src/pages/WikiProposals.jsx) calls [`approve_lore_proposal`](../webapp/backend/app/services/lore_service.py#L323-L373) which runs `merge_lore_entry_body` synchronously and overwrites the target entry's body in one step — the GM never gets to see the merged result before it persists. Routing this through the same draft pipeline gives the same review/edit/iterate gate as the GM-triggered rephrase, which is what the user actually wants.

**Scope:**

1. Change [WikiProposals.jsx](../webapp/frontend/src/pages/WikiProposals.jsx) approve action: instead of calling the existing approve endpoint directly, call `POST /lore/{target_entry_id}/drafts` with `source_proposal_id` set to the proposal's id, then redirect to the DraftReview page from the previous item.

2. **Edge case — proposal has no target** (`proposed_for_entry_id is null`, i.e. it's a brand-new entry, not a merge): keep the current direct-approve behavior in this case. There is nothing to merge into. Branch on `proposed_for_entry_id` in the frontend; only route through the draft pipeline when it's set.

3. **Backend cleanup:** once approval routes through the draft pipeline, the LLM merge call inside [`approve_lore_proposal`](../webapp/backend/app/services/lore_service.py#L323-L373) is dead code for the merge case. Either:
   - Delete the merge branch from `approve_lore_proposal` and have it only handle the new-entry case, **or**
   - Keep `approve_lore_proposal` as a fallback for direct API callers and just stop calling it from the frontend for the merge case.
   Recommend the first — fewer code paths, clearer ownership of "where does the LLM merge happen".

4. Tests: integration test that approving a proposal with `proposed_for_entry_id` set creates a draft (not a version), and a separate approve-draft call creates the version and deletes the proposal.

**Don't:**
- Don't ship this before the foundation and UI items — there's no review surface for the GM to land on.
- Don't change the bot-side proposal creation flow — only the GM-side approval.
- Don't migrate the new-entry case (no target) into the draft pipeline. There's nothing to review-vs.-existing; the proposal *is* the new content. Keep it direct.

**Verification:** Approve a bot proposal that targets an existing entry → DraftReview opens with the LLM-merged body shown next to the existing body → GM optionally edits, then approves → entry is updated with a new version, proposal row is gone, no orphaned drafts remain.

---

### FoundryVTT Character Sheet Integration

**Priority:** `P3`

**Superseded by:** FoundryVTT Bidirectional Integration (see Long-Term section).
This item is retained as the minimum viable slice of the larger project.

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

**Implementation note:** This is mostly a UI/validation change, **not** a delivery-pipeline change. `campaign.reminder_offsets_minutes` is already a JSONB list, and `poll_session_reminders` ([reminder_tasks.py:1029+](../webapp/backend/app/tasks/reminder_tasks.py#L1029)) already iterates over it generically. The pipeline doesn't care how many entries there are.

**Steps:**

1. Find the validator that caps the list length at 3 (likely in `webapp/backend/app/schemas/campaign.py` and/or a service); raise the cap to 4.
2. Update the campaign settings UI in `webapp/frontend/src/pages/` (search "reminder_offsets" or the existing 3-slot form) to render a 4th optional slot. Empty/null = unused.
3. Keep the default for new campaigns at 3 — don't auto-add a fourth.
4. UI copy: "Optional fourth reminder (e.g., one week before)".
5. Tests: one campaign-create test asserting 4 offsets are accepted, one asserting 5+ are rejected.

**Don't:**
- Hardcode "1 week" anywhere — it's just another configurable offset.
- Change the existing three reminder defaults.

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

**Approach:** Postgres full-text search. No new infra; scales fine for self-hosted. Don't reach for Elasticsearch / pgvector yet.

**Steps:**

1. Add a `tsvector` generated column on `sessions` derived from `summary` + `transcript`. Keep them as **separate** generated columns (or a single column with explicit weighting) so visibility rules can scope which is searched.
2. GIN index on the tsvector column(s).
3. New endpoint: `GET /api/campaigns/{campaign_id}/search?q=...&include_transcripts=bool`. Summaries searchable by all members; transcripts GM-only. Reuse `require_campaign_member` / `require_gm` and branch the query based on the caller's role.
4. Response shape: `[{session_id, session_title, occurred_at, snippet}]`. Use `ts_headline` for snippets.
5. Frontend: search box on the campaign sidebar; result list links to the session page with the term highlighted.

**Visibility rule (per roadmap):** transcript search GM-only, summary search all members. Enforce in the router.

**Don't:** Add lore/journal search in this slice. Roadmap says "consider whether search should *eventually* compose with lore" — keep first cut to summary + transcript.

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
  **Mirror the existing `BOT_API_KEY` storage pattern in `app_settings`** rather
  than introducing a new encryption scheme just for this.
- The foundryvtt-rest-api module has historically been sensitive to Foundry
  core version upgrades. Document the tested module + core version pair and
  flag compatibility as a maintenance concern when either is updated.
- Phase 3 and 4 items depend on operating experience with the Phase 1/2
  surface. Do not commit to their scope until Phase 2 is stable.

**Critical sequencing for Phase 1:** Do step 1 (install module) and step 3
(connection health check) **first and against the real production Foundry
instance**, before writing adapter code. The REST module is documented as
version-sensitive — confirm it works on the actual target instance before
sinking adapter time.

**Smallest valid Phase 1 ship:** server URL + API key + system selector +
health check + `pf2e` adapter's `actor_to_member` only + manual refresh button +
last-synced timestamp. **Skip** auto-sync schedules and the `generic` adapter —
the roadmap puts `generic` in Phase 2 for good reason: without one real adapter
shipped, the interface shape is still speculative.

**Dependencies:**
- Existing `character_sheet_url` / `character_sheet_notes` fields on CampaignMember
- ThreeHats/foundryvtt-rest-api module installed and reachable from the backend
- NPC generation feature (for Phase 2)
- Lore entry storage (for Phase 3)

---

See `docs/ROADMAP-COMPLETED.md` for the completed roadmap archive and
`CHANGELOG.md` for release detail.
