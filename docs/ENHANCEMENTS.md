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

See `docs/ROADMAP-COMPLETED.md` for the completed roadmap archive and
`CHANGELOG.md` for release detail.
