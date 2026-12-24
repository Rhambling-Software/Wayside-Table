/**
 * Campaign API client.
 *
 * All requests include credentials (the qb_session cookie) and expect JSON.
 * Non-OK responses throw an Error whose message comes from the backend's
 * `detail` field, making it safe to display directly in the UI.
 */

import { request, requestList, requestUpload } from "./client.js";

const BASE = "/api/campaigns";

export const fetchCampaigns = (options = {}) => request(BASE, options);

/**
 * The writes that can change what `fetchCampaigns` returns for the person
 * making them: making, importing or joining one; renaming or deleting one;
 * archiving, restoring or undeleting it; leaving it; a role changing (the
 * owner stepping down to Player is their own row); and taking ownership.
 *
 * The shell's Contents reads the list again after any of these (B11). Named
 * rather than "anything under `/api/campaigns`", because a wiki edit or a
 * note's autosave is a write under that prefix too, and asking for the whole
 * list after each of them would be a request for nothing.
 */
const LIST_WRITE =
  /^\/api\/campaigns(?:\/(?:join|import)|\/[^/?]+(?:\/(?:archive|restore|undelete|ownership\/accept|members\/me|members\/[^/?]+\/role))?)?(?:\?.*)?$/;

/** Whether a successful write to `path` can have changed the campaign list. */
export const changesCampaignList = (path) => LIST_WRITE.test(path);

/**
 * Send a Quest Board export zip to be imported (#1054). The server takes the
 * file and answers at once with the import's job, `{ id, status, ... }`; its
 * worker reads the file in the background, and `fetchImportJob` follows it.
 * A file the server will not take at all (too large, not a zip, the server
 * busy) is refused here, as it always was.
 */
export async function importCampaign(file) {
  const form = new FormData();
  form.append("file", file);
  return requestUpload(`${BASE}/import`, form, {
    errorMessage: "Import failed",
  });
}

/**
 * Where an import has got to: `status` is `waiting`, `working`, `done` (with
 * `result`: `{ id, name, unlinked_member_count, ... }`, the new campaign and
 * what did not come with it) or `failed` (with `detail`, the server's
 * sentence, and `status_code`). Never from the cache: it is asked to see
 * whether it has changed.
 */
export const fetchImportJob = (jobId, options = {}) =>
  request(`${BASE}/import/jobs/${jobId}`, { cache: false, ...options });

/**
 * The signed-in person's own latest import: one under way, or one that ended
 * in the last day. `null` when there is none.
 */
export const fetchLatestImportJob = (options = {}) =>
  request(`${BASE}/import/jobs/latest`, { cache: false, ...options });

export const fetchCampaign = (id, options = {}) => request(`${BASE}/${id}`, options);

export const createCampaign = (data) =>
  request(BASE, { method: "POST", body: JSON.stringify(data) });

export const updateCampaign = (id, data) =>
  request(`${BASE}/${id}`, { method: "PATCH", body: JSON.stringify(data) });

/**
 * What a retention pair the GM has typed would take, before it is saved (#778).
 *
 * `proposal` is `{ audio_mode, audio_days, transcript_mode, transcript_months }`
 * — the four retention fields exactly as the settings page would PATCH them;
 * a null one is "the instance's" and is left off. Answers
 * `{ audio: [...], transcripts: [...] }`, each a list of `{ id, title, date }`,
 * from the nightly sweep's own selection. An over-cap pair is a 400 carrying
 * the same sentence the PATCH would. Never cached: the answer changes every
 * night, and the moment anything is saved.
 */
export const previewRetention = (campaignId, proposal, { signal } = {}) => {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(proposal)) {
    if (value !== null && value !== undefined && value !== "") params.set(key, String(value));
  }
  const query = params.toString();
  return request(`${BASE}/${campaignId}/retention-preview${query ? `?${query}` : ""}`, {
    signal,
    cache: false,
  });
};

/**
 * Test one side of a campaign's Discord wiring and get the real answer (#369).
 *
 * `target` is "channel" or "webhook" — they are independent routes to Discord
 * and fail for unrelated reasons, so they are tested separately. The optional
 * values let a GM check what is currently typed into the edit form before
 * saving it. Resolves to `{ ok: true }` or `{ ok: false, error }`; the request
 * itself only rejects on a transport/auth failure.
 */
export const testCampaignDiscord = (id, body) =>
  request(`${BASE}/${id}/discord-test`, {
    method: "POST",
    body: JSON.stringify(body),
  });

/**
 * Settings → Discord's server picker (D226): `{ linked, guilds: [{id, name,
 * member_count}] }`. `linked` is this GM's own verified Discord link — never
 * the campaign's — so the same answer comes back regardless of which of a
 * GM's campaigns asked. `linked: false` means no bot call was even made; the
 * page's typed-ID fields are the only way in for that GM.
 */
export const fetchDiscordGuilds = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/discord-guilds`, { ...options, cache: false });

/**
 * The channel and voice-channel pickers, for one of the guilds
 * `fetchDiscordGuilds` listed: `{ linked, text_channels, voice_channels }`,
 * each `[{id, name}]`, already filtered to what the bot can see.
 */
export const fetchDiscordChannels = (campaignId, guildId, options = {}) =>
  request(`${BASE}/${campaignId}/discord-guilds/${guildId}/channels`, {
    ...options,
    cache: false,
  });

export const archiveCampaign = (id) =>
  request(`${BASE}/${id}/archive`, { method: "POST" });

export const restoreCampaign = (id) =>
  request(`${BASE}/${id}/restore`, { method: "POST" });

// The backend requires the campaign's exact name as `confirm_name` (#405) — the
// modal is the ergonomics, that check is the guarantee.
export const deleteCampaign = (id, confirmName) =>
  request(`${BASE}/${id}?confirm_name=${encodeURIComponent(confirmName)}`, {
    method: "DELETE",
  });

export const listCampaignTrash = () => request(`${BASE}/trash/mine`);

// `/undelete`, not `/restore` — the latter already means un-archive.
export const undeleteCampaign = (id) =>
  request(`${BASE}/${id}/undelete`, { method: "POST" });

// Redeems an invite (#643). Resolves to `{ outcome, campaign_id,
// campaign_name }`, where outcome is "joined", "requested" (waiting for the
// GM's approval — not a member yet) or "already_member".
export const joinCampaign = (inviteCode) =>
  request(`${BASE}/join`, {
    method: "POST",
    body: JSON.stringify({ invite_code: inviteCode }),
  });

export const fetchMembers = (id, options = {}) => request(`${BASE}/${id}/members`, options);
export const fetchUnlinkedMembers = (id, options = {}) =>
  request(`${BASE}/${id}/unlinked-members`, options);
export const assignUnlinkedMember = (campaignId, unlinkedMemberId, userId) =>
  request(`${BASE}/${campaignId}/unlinked-members/${unlinkedMemberId}/assign`, {
    method: "POST",
    body: JSON.stringify({ user_id: userId }),
  });

export const searchNonMembers = (campaignId, q, options = {}) =>
  request(`${BASE}/${campaignId}/members/search?q=${encodeURIComponent(q)}`, options);

export const searchSessionMemory = (campaignId, q, { includeTranscripts = false } = {}) => {
  const params = new URLSearchParams({ q });
  if (includeTranscripts) params.set("include_transcripts", "true");
  return request(`${BASE}/${campaignId}/search?${params.toString()}`);
};

export const addMember = (campaignId, userId) =>
  request(`${BASE}/${campaignId}/members`, {
    method: "POST",
    body: JSON.stringify({ user_id: userId }),
  });

export const updateMember = (campaignId, userId, data) =>
  request(`${BASE}/${campaignId}/members/${userId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });

export const removeMember = (campaignId, userId) =>
  request(`${BASE}/${campaignId}/members/${userId}`, { method: "DELETE" });

export const leaveCampaign = (campaignId) =>
  request(`${BASE}/${campaignId}/members/me`, { method: "DELETE" });

// ── Ownership (#644) ───────────────────────────────────────────────────────────
// The owner is a property of the campaign (`campaign.owner`, `campaign.is_owner`),
// not a role. Only the owner sets roles or offers ownership; only the person an
// offer names can accept or decline it.

/** Make a member a GM or a player. Resolves to the updated member row. */
export const setMemberRole = (campaignId, userId, role) =>
  request(`${BASE}/${campaignId}/members/${userId}/role`, {
    method: "PUT",
    body: JSON.stringify({ role }),
  });

/**
 * The pending ownership offer, or null. Null for any member who is neither the
 * owner nor the recipient, so the page can ask on every load.
 */
export const fetchOwnershipOffer = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/ownership/offer`, options);

export const offerOwnership = (campaignId, userId) =>
  request(`${BASE}/${campaignId}/ownership/offer`, {
    method: "POST",
    body: JSON.stringify({ user_id: userId }),
  });

export const cancelOwnershipOffer = (campaignId) =>
  request(`${BASE}/${campaignId}/ownership/offer`, { method: "DELETE" });

/** Resolves to the campaign, now owned by the caller. */
export const acceptOwnershipOffer = (campaignId) =>
  request(`${BASE}/${campaignId}/ownership/accept`, { method: "POST" });

export const declineOwnershipOffer = (campaignId) =>
  request(`${BASE}/${campaignId}/ownership/decline`, { method: "POST" });

// ── Characters (#330) ──────────────────────────────────────────────────────────
// A member can run more than one character. `fetchMembers` already embeds each
// member's `characters` array (`MemberResponse.characters`), so there is no
// standalone `fetchCharacters` — these four cover create/edit/delete/activate.

export const createCharacter = (campaignId, userId, data) =>
  request(`${BASE}/${campaignId}/members/${userId}/characters`, {
    method: "POST",
    body: JSON.stringify(data),
  });

export const updateCharacter = (campaignId, userId, characterId, data) =>
  request(`${BASE}/${campaignId}/members/${userId}/characters/${characterId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });

export const deleteCharacter = (campaignId, userId, characterId) =>
  request(`${BASE}/${campaignId}/members/${userId}/characters/${characterId}`, {
    method: "DELETE",
  });

export const activateCharacter = (campaignId, userId, characterId) =>
  request(`${BASE}/${campaignId}/members/${userId}/characters/${characterId}/activate`, {
    method: "POST",
  });

/**
 * What erasing a member's recordings would remove, counted by the erase's own
 * plan (#778): `{ sessions, recordings, transcripts, quotes }`. Not cached —
 * it is read as the confirmation opens, and an erase changes it.
 */
export const fetchMemberRecordings = (campaignId, memberUserId, options = {}) =>
  request(`${BASE}/${campaignId}/members/${memberUserId}/recordings`, {
    cache: false,
    ...options,
  });

/**
 * Erase a member's transcript lines, voice recordings, and attributed quotes
 * across the campaign (#118). GM-of-campaign or instance-admin only. Runs
 * async in the background — the 202 response just confirms it was queued.
 * Recaps and summaries are left as written (D94, #797) — there is nothing
 * left to configure, so this takes no body.
 */
export const eraseMemberRecordings = (campaignId, memberUserId) =>
  request(`${BASE}/${campaignId}/members/${memberUserId}/erase-recordings`, {
    method: "POST",
  });

export const fetchNextSession = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/next-session`, options);

/**
 * This week, in one read (CAMP-1, #729).
 *
 *   GET /api/campaigns/{id}/this-week
 *     → { session, roster, at_risk, last_time, gm }
 *
 * The page's three questions — when, who is coming, and what still needs doing
 * — answered together, where drawing them from what existed was five or six
 * requests before the page could say anything.
 *
 * Three things are deliberately *not* on it, and the page must not work around
 * their absence (`app/schemas/this_week.py` says why):
 *
 * - **The tally, the member count and your own answer.** All three are the
 *   roster read one way; two copies of a fact can disagree and one cannot.
 * - **Whether the bot is recording.** `fetchCampaignLive` owns that and is
 *   polled; a second answer to the same question would be stale half the time.
 * - **The campaign itself** — its name, system, description and zone are
 *   `fetchCampaign`, which this page asks for anyway.
 *
 * `gm` is null for a player rather than an empty object, so `Boolean(gm)` is
 * the role test this page uses.
 */
export const fetchThisWeek = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/this-week`, options);

/**
 * Whether anything is happening right now, for the shell's live bar (SH-6).
 *
 *   GET /api/campaigns/{id}/live
 *     → { session: { id, number, title, status, started_at } | null,
 *         recording: { state: "recording" | "stale" | "none", since,
 *                      last_heard_at } }
 *
 * The two facts are independent (IS-306): a table can sit down and never start
 * the bot, and the bot can drop out while the session carries on. Which is why
 * `recording.state` is its own word rather than a boolean on the session.
 *
 * Uncached: it is polled every 30 seconds and the whole point of it is to be
 * current, so the shared client's 15-second GET cache would answer every other
 * poll from the last one. A 404 (it lands with the backend's own PR) means no
 * bar at all.
 */
export const fetchCampaignLive = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/live`, { ...options, cache: false });

export const fetchCampaignNotes = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/my-notes`, options);

// Session title suggestions (#23)

/**
 * Read stored thematic session-title suggestions. Instant — reads a stored
 * value, no LLM wait. Any campaign member may call this.
 */
export const fetchSessionTitleSuggestions = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/session-title-suggestions`, options);

/**
 * Enqueue background regeneration of session-title suggestions. GM-only
 * (403 otherwise). Returns immediately; the new suggestions appear on a
 * later `fetchSessionTitleSuggestions` call once the worker finishes.
 */
export const regenerateSessionTitleSuggestions = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/session-title-suggestions/generate`, {
    ...options,
    method: "POST",
  });

// Milestones

export const fetchMilestones = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/milestones`, options);

export const createMilestone = (campaignId, data) =>
  request(`${BASE}/${campaignId}/milestones`, {
    method: "POST",
    body: JSON.stringify(data),
  });

export const updateMilestone = (campaignId, milestoneId, data) =>
  request(`${BASE}/${campaignId}/milestones/${milestoneId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });

export const deleteMilestone = (campaignId, milestoneId) =>
  request(`${BASE}/${campaignId}/milestones/${milestoneId}`, { method: "DELETE" });

// The timeline (D47, CAMP-6)

/**
 * The campaign's sessions, milestones and wiki events as one list, newest
 * first (`GET /api/campaigns/{id}/timeline`, #729).
 *
 * `kinds` is a comma-separated subset of `session,milestone,wiki`; omit it for
 * all three. The server rejects a kind it does not know rather than quietly
 * returning everything, so a typo here is a 400 and not a silent no-op.
 *
 * Three things about an entry, from `app/schemas/timeline.py`:
 *
 * - **`id` is a string, and sometimes composite.** A wiki event is
 *   `"{entry_id}:{event_id}"` and a generated NPC reappearance is
 *   `"npc:{npc_id}:{session_id}"`. It is a React key, never a primary key.
 * - **`editable` is the reader's answer**, already: true only for a GM, and
 *   only for a milestone with a row behind it. It is what decides whether Edit
 *   and Remove are drawn (D36) — do not re-derive it.
 * - **Visibility is filtered on the server**, by the reader, so a `gm` wiki
 *   event never arrives here. Nothing in the answer wants hiding again.
 */
export const fetchTimeline = (campaignId, { kinds } = {}, options = {}) =>
  request(
    `${BASE}/${campaignId}/timeline${kinds ? `?kinds=${encodeURIComponent(kinds)}` : ""}`,
    options,
  );

export const fetchCampaignAnalytics = (campaignId) =>
  request(`${BASE}/${campaignId}/analytics`);

export const generateAnalyticsShareToken = (campaignId) =>
  request(`${BASE}/${campaignId}/analytics/share-token`, { method: "POST" });

export const revokeAnalyticsShareToken = (campaignId) =>
  request(`${BASE}/${campaignId}/analytics/share-token`, { method: "DELETE" });

export const fetchPublicAnalytics = (shareToken) =>
  request(`/public/analytics/${shareToken}`, { auth: false });

// Lore entries / wiki

export const fetchLoreEntries = (campaignId, { search, entryType } = {}, options = {}) => {
  const params = new URLSearchParams();
  if (search) params.set("search", search);
  if (entryType) params.set("entry_type", entryType);
  const qs = params.toString();
  return request(`${BASE}/${campaignId}/lore${qs ? `?${qs}` : ""}`, options);
};

/**
 * Paginated lore/wiki entry list. Returns `{ items, total }` so callers can
 * implement "Load more". Defaults match the backend (limit 200, offset 0).
 */
export const fetchLoreEntriesPage = (
  campaignId,
  { search, entryType, limit = 200, offset = 0 } = {},
  options = {},
) => {
  const params = new URLSearchParams();
  if (search) params.set("search", search);
  if (entryType) params.set("entry_type", entryType);
  params.set("limit", String(limit));
  params.set("offset", String(offset));
  return requestList(`${BASE}/${campaignId}/lore?${params.toString()}`, options);
};

/**
 * A single lore entry, rendered for this reader (lane 8 PR P2). `asUser` /
 * `asCharacter` are "See it as…" (IS-128, GM only) — the server answers as
 * that reader, or whoever plays that character now, would be answered,
 * including its own 403 when the page isn't shared with them.
 */
export const fetchLoreEntry = (campaignId, entryId, { asUser, asCharacter, signal, fresh } = {}) => {
  const params = new URLSearchParams();
  if (asUser) params.set("as_user", asUser);
  if (asCharacter) params.set("as_character", asCharacter);
  const qs = params.toString();
  // `fresh`: the editor's read, which a save's `base_version_id` comes from,
  // is never answered out of the read cache.
  const options = fresh ? { signal, cache: false } : { signal };
  return request(`${BASE}/${campaignId}/lore/${entryId}${qs ? `?${qs}` : ""}`, options);
};

export const createLoreEntry = (campaignId, data) =>
  request(`${BASE}/${campaignId}/lore`, {
    method: "POST",
    body: JSON.stringify(data),
  });

export const updateLoreEntry = (campaignId, entryId, data) =>
  request(`${BASE}/${campaignId}/lore/${entryId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });

/** A former name's audience (#1377, GM): `body` is `{audience}`. */
export const updateLoreAlias = (campaignId, entryId, aliasId, body) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/aliases/${aliasId}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

/** Forget a former name (#1377, GM); answers 204. */
export const deleteLoreAlias = (campaignId, entryId, aliasId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/aliases/${aliasId}`, { method: "DELETE" });

/** A type's suggested facts for the editor (#1279); known values only with `entryId`. */
export const fetchSuggestedFacts = (campaignId, type, entryId, { signal } = {}) => {
  const params = new URLSearchParams({ type });
  if (entryId) params.set("entry_id", entryId);
  return request(`${BASE}/${campaignId}/wiki/suggested-facts?${params.toString()}`, { signal });
};

/**
 * Facts the sessions may have changed (#1280, D323 to D326), GM only.
 * `{suggestions: [{id, label, old_value, value, quote, speaker, at_seconds,
 * status, written, entry: {id, title, entry_type, type_label}, session: {id,
 * number, title}}]}`, pending only, newest session first.
 */
export const fetchFactSuggestions = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/wiki/fact-suggestions`, { ...options, cache: false });

/**
 * Write the fact as the GM's own (D324). `value` is the GM's own wording
 * ("Change it…"); leave it out to use the suggestion as it stands. Answers
 * `{suggestion, sidebar_fields, version_id}`: the page's facts and version
 * after the write, so an open editor can carry on without a conflict.
 */
export const applyFactSuggestion = (campaignId, suggestionId, value) =>
  request(`${BASE}/${campaignId}/wiki/fact-suggestions/${suggestionId}/use`, {
    method: "POST",
    body: JSON.stringify(value === undefined ? {} : { value }),
  });

/** Take a used suggestion back (409 when the fact was edited since). */
export const undoFactSuggestion = (campaignId, suggestionId) =>
  request(`${BASE}/${campaignId}/wiki/fact-suggestions/${suggestionId}/undo`, { method: "POST" });

/** "Not this one": set the suggestion aside for good. */
export const dismissFactSuggestion = (campaignId, suggestionId) =>
  request(`${BASE}/${campaignId}/wiki/fact-suggestions/${suggestionId}/dismiss`, { method: "POST" });

export const deleteLoreEntry =(campaignId, entryId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}`, { method: "DELETE" });

export const fetchLoreProposals = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/lore/proposals`, options);

/**
 * The same queue, counted (WK-005, the Contents' number): `{items, total}`
 * from `X-Total-Count`, asking for one row only.
 */
export const countLoreProposals = (campaignId, options = {}) =>
  requestList(`${BASE}/${campaignId}/lore/proposals?limit=1`, options);

/**
 * Players' suggested edits waiting for a GM (IS-054, lane 8 PR 2a, GM only),
 * oldest first: each a draft (`mode: "suggestion"`) with `entry_title`,
 * `entry_type`, `suggested_by: {user_id, name}` and `page_changed_since`.
 * Reviewed, accepted and discarded through the page's `/drafts/{id}` routes.
 * There is no read of one suggestion by id: the draft page finds its own in
 * this list.
 */
export const fetchLoreSuggestions = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/lore/suggestions`, options);

export const approveLoreEntry = (campaignId, entryId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/approve`, { method: "POST" });

export const fetchLoreVersions = (campaignId, entryId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/versions`);

/**
 * Roll a lore entry back to an earlier version (#408, lane 8 PR P2): the
 * server's own restore, which snapshots the current state first so the
 * restore is itself undoable — never the old plain PATCH the pre-lane-8
 * article page did instead (the survey's "never called" bug).
 */
export const restoreLoreVersion = (campaignId, entryId, versionId, { ifVersionId = null } = {}) =>
  request(
    `${BASE}/${campaignId}/lore/${entryId}/versions/${versionId}/restore` +
      (ifVersionId ? `?if_version_id=${encodeURIComponent(ifVersionId)}` : ""),
    { method: "POST" },
  );

/**
 * Wiki health's "Link it" (D301, GM only): link the first plain mention of
 * page `toId` in page `fromId`'s text, as the GM's own edit. Answers
 * `{from, to, written, version_id, undo_version_id}`; 409 when the mention is
 * no longer there (nothing changed), 422 when the name can't be written from
 * here. Undo is `restoreLoreVersion(…, undo_version_id, {ifVersionId:
 * version_id})`, refused with a 409 if the page has changed since.
 */
export const linkWikiMention = (campaignId, fromId, toId) =>
  request(`${BASE}/${campaignId}/lore/${fromId}/link-mention`, {
    method: "POST",
    body: JSON.stringify({ to: toId }),
  });

/** Entries in the trash, with when each is gone for good (WIKI-18, GM only). */
export const fetchLoreTrash = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/lore-trash`, options);

/** Take a lore entry back out of the trash (WIKI-18, #408, GM only). */
export const undeleteLoreEntry = (campaignId, entryId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/restore`, { method: "POST" });

/**
 * Merge another page's body and links into this one (IS-060, GM only).
 * Starts a review draft; nothing changes until it is approved.
 */
export const startLoreMerge = (campaignId, entryId, fromEntryId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/merge`, {
    method: "POST",
    body: JSON.stringify({ from_entry_id: fromEntryId }),
  });

/** An item page's "Who has had it" (IS-121). */
export const fetchLoreEntryCustody = (campaignId, entryId, options = {}) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/custody`, options);

export const fetchLoreOwners = (campaignId, entryId, options = {}) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/owners`, options);

export const replaceLoreOwners = (campaignId, entryId, data) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/owners`, {
    method: "PUT",
    body: JSON.stringify(data),
  });

export const regenerateLoreSummary = (campaignId, entryId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/regenerate-summary`, { method: "POST" });

/**
 * Recent changes (IS-051, D60): `GET /{id}/wiki/recent`, one feed filtered
 * per reader — the top of it is WIKI-1's "Recently revealed or updated"
 * (lane 8 PR P1); the full page with its filters is WIKI-17 (P2).
 * `{ items: [{id, kind, lore_entry_id, title, actor_id, session_id,
 * created_at, is_gm_only}], next_cursor }`.
 */
export const fetchWikiRecent = (campaignId, { filter, cursor, limit, signal } = {}) => {
  const params = new URLSearchParams();
  if (filter) params.set("filter", filter);
  if (cursor) params.set("cursor", cursor);
  if (limit) params.set("limit", String(limit));
  const qs = params.toString();
  return request(`${BASE}/${campaignId}/wiki/recent${qs ? `?${qs}` : ""}`, { signal });
};

/**
 * Wiki health (IS-055 to IS-060), GM only: `{wanted, unlinked_mentions,
 * possible_duplicates, orphans, stale}`, each a list. WIKI-1's fold shows
 * only the five counts; the full lists are WIKI-16 (P4).
 */
export const fetchWikiHealth = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/wiki/health`, options);

/**
 * Settings → Wiki (CAMP-14, lane 8 PR 2a): who may edit, who may add pictures
 * and files (`media_add_mode`: "editors" or "gm_only", #1181), and the
 * campaign's reputation levels. `{edit_mode, media_add_mode,
 * reputation_levels: [{id, position, name}],
 * reputation_levels_are_default, viewer_may_create}`.
 */
export const fetchWikiSettings = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/wiki/settings`, options);

export const updateWikiSettings = (campaignId, data) =>
  request(`${BASE}/${campaignId}/wiki/settings`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });

/**
 * What a new page of each kind starts with (IS-046): `[{entry_type, text,
 * is_default}]`, rendered for this reader (a player starting a page gets the
 * template without its GM blocks).
 */
export const fetchWikiTemplates = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/wiki/templates`, options);

export const setWikiTemplate = (campaignId, entryType, text) =>
  request(`${BASE}/${campaignId}/wiki/templates/${entryType}`, {
    method: "PUT",
    body: JSON.stringify({ text }),
  });

export const resetWikiTemplate = (campaignId, entryType) =>
  request(`${BASE}/${campaignId}/wiki/templates/${entryType}`, { method: "DELETE" });

// ── Wiki LLM drafts (rephrase / merge review pipeline) ────────────────────────

/**
 * List npc/creature entries eligible for the stat-conversion wizard (#145).
 * GM-only. Returns `[{id, title, entry_type}]` — entries whose campaign links a
 * schema-bearing system covering their type and that have no `stats` yet. The
 * backend returns `[]` when the campaign has no linked system/schema.
 */
export const fetchConvertStatsQueue = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/wiki/convert-stats/queue`, options);

// `mode` selects which LLM pipeline to run: "rephrase" (default), "merge",
// "expand_backstory", "generate_statblock", or "convert_stats". The last three
// are only valid for npc/creature entries — the backend 400s otherwise.
// "convert_stats" (#145) additionally requires the campaign to link a system
// whose active schema covers the entry type; it maps existing prose into a
// stat block for review and never rewrites the body.
export const startLoreDraft = (
  campaignId,
  entryId,
  { directives = null, sourceProposalId = null, mode = "rephrase" } = {},
) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/drafts`, {
    method: "POST",
    body: JSON.stringify({
      directives,
      source_proposal_id: sourceProposalId,
      mode,
    }),
  });

export const fetchLoreDraft = (campaignId, entryId, options = {}) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/draft`, options);

// `data` is passed through verbatim, so it also accepts `current_sidebar_fields`
// (a list of {label, value, visibility}) for generate_statblock drafts and
// `current_stats` ({ values, visibility }) for the schema-targeted stat drafts
// (#213), in addition to current_title/current_pronouns/current_body.
export const patchLoreDraft = (campaignId, entryId, draftId, data) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/drafts/${draftId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });

export const iterateLoreDraft = (campaignId, entryId, draftId, comments) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/drafts/${draftId}/iterate`, {
    method: "POST",
    body: JSON.stringify({ comments }),
  });

/**
 * Accept a draft. `ifVersionId` is the page's `version_id` as the GM has it on
 * screen: 409 when the page has moved on from it, and nothing changes.
 */
export const approveLoreDraft = (campaignId, entryId, draftId, { ifVersionId } = {}) =>
  request(
    `${BASE}/${campaignId}/lore/${entryId}/drafts/${draftId}/approve${ifVersionId ? `?if_version_id=${ifVersionId}` : ""}`,
    { method: "POST" },
  );

export const discardLoreDraft = (campaignId, entryId, draftId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/drafts/${draftId}`, {
    method: "DELETE",
  });

/**
 * Reset a draft stuck in `generating` (#416). 409 if it isn't `generating`,
 * or if it hasn't been generating long enough yet — the backend's detail
 * message tells the GM how much longer to wait.
 */
export const resetLoreDraft = (campaignId, entryId, draftId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/drafts/${draftId}/reset`, {
    method: "POST",
  });

/**
 * Land pre-generated text into an existing entry as a review draft (#141).
 * The reusable "append a Prep generator's output to an entry" action:
 * seeds a `ready` draft (no LLM call) whose body is the entry's body + `text`,
 * for GM review/approve in the wiki draft rail — the entry is never
 * auto-written. GM-only; 409 if the entry already has a draft.
 */
export const startAppendDraft = (campaignId, entryId, text) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/append-draft`, {
    method: "POST",
    body: JSON.stringify({ text }),
  });

export const uploadLoreImage = (campaignId, entryId, file) => {
  const form = new FormData();
  form.append("file", file);
  // Don't set Content-Type — the browser sets it automatically with the boundary.
  return requestUpload(`${BASE}/${campaignId}/lore/${entryId}/image`, form);
};

/**
 * A file attached to a page (lane 8 PR 5): `{id, lore_entry_id, kind, bytes,
 * pages, created_at}`. Never a public address: it is read back through
 * `/api/campaigns/:cid/files/:id`, which checks the reader against the
 * page's audience on every request. The editor's pasted pictures use it
 * (IS-044), so a picture on a GM-only page is as private as the page.
 */
export const uploadLoreAttachment = (campaignId, entryId, file) => {
  const form = new FormData();
  form.append("file", file);
  return requestUpload(`${BASE}/${campaignId}/lore/${entryId}/attachments`, form);
};

/** Where an attachment is read from (the authorised files route). */
export const loreFileUrl = (campaignId, attachmentId) => `${BASE}/${campaignId}/files/${attachmentId}`;

/**
 * One heading's section of a page, as this reader reads it (IS-048):
 * `{index, level, title, text, version_id}`. Saved back with
 * `updateLoreEntry(…, {section, text, base_version_id})`.
 */
export const fetchLoreSection = (campaignId, entryId, index, options = {}) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/sections/${index}`, { ...options, cache: false });

/** What a name means to this reader (D72): `{name, pages: [{id, title,
 * entry_type, summary}]}`, or a 404 when it means nothing they can see. */
export const fetchLoreByName = (campaignId, name, options = {}) =>
  request(`${BASE}/${campaignId}/lore/by-name/${encodeURIComponent(name)}`, options);

/** "Make one of these the page '<name>' opens" (D72, GM only); a null
 * `entryId` goes back to listing them all. */
export const setLoreNameTarget = (campaignId, name, entryId) =>
  request(`${BASE}/${campaignId}/lore/name-targets`, {
    method: "PUT",
    body: JSON.stringify({ name, entry_id: entryId }),
  });

export const importLoreImageFromUrl = (campaignId, entryId, url) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/image/from-url`, {
    method: "POST",
    body: JSON.stringify({ url }),
  });

/**
 * Bring a picture in from a web address (#1181): the server downloads it
 * once and stores it as a picture on this page. Answers 201 with the
 * attachment and `url`, the stored address to write into the text in place
 * of the outside one. 422 is a refused fetch (the plain reason is the
 * message), 429 the fetch limit, 503 the limiter being down, 403 where only
 * the GMs may add pictures. Only https addresses are fetched.
 */
export const bringPictureIn = (campaignId, entryId, url) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/attachments/from-url`, {
    method: "POST",
    body: JSON.stringify({ url }),
  });

/**
 * Wiki health's "Bring it in" (#1181, GM only): download the page's outside
 * pictures (one, when `url` is given) and rewrite its text to the stored
 * copies as the GM's own edit. Answers `{page, brought_in, failed, remaining,
 * version_id, undo_version_id}`; Undo is `restoreLoreVersion(…,
 * undo_version_id, {ifVersionId: version_id})`, as for "Link it".
 */
export const bringPicturesIn = (campaignId, entryId, url = null) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/bring-pictures-in`, {
    method: "POST",
    body: JSON.stringify(url ? { url } : {}),
  });

export const deleteLoreImage = (campaignId, entryId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/image`, { method: "DELETE" });

// Lore relationships

export const fetchRelationships = (campaignId, { entryId } = {}) => {
  const params = new URLSearchParams();
  if (entryId) params.set("entry_id", entryId);
  const qs = params.toString();
  return request(`${BASE}/${campaignId}/lore/relationships${qs ? `?${qs}` : ""}`);
};

export const fetchRelationshipProposals = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/lore/relationships/proposals`, options);

export const createRelationship = (campaignId, data) =>
  request(`${BASE}/${campaignId}/lore/relationships`, {
    method: "POST",
    body: JSON.stringify(data),
  });

export const updateRelationship = (campaignId, relationshipId, data) =>
  request(`${BASE}/${campaignId}/lore/relationships/${relationshipId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });

export const deleteRelationship = (campaignId, relationshipId) =>
  request(`${BASE}/${campaignId}/lore/relationships/${relationshipId}`, { method: "DELETE" });

export const approveRelationship = (campaignId, relationshipId) =>
  request(`${BASE}/${campaignId}/lore/relationships/${relationshipId}/approve`, { method: "POST" });

// Campaign storyline

export const fetchStoryline = (campaignId) =>
  request(`${BASE}/${campaignId}/storyline`);

export const updateStoryline = (campaignId, data) =>
  request(`${BASE}/${campaignId}/storyline`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });

export const regenerateStoryline = (campaignId) =>
  request(`${BASE}/${campaignId}/storyline/regenerate`, { method: "POST" });

export const appendStorylineChapter = (campaignId) =>
  request(`${BASE}/${campaignId}/storyline/append`, { method: "POST" });

/**
 * Download a campaign data export as a zip file.
 *
 * The browser makes the download itself, from a link (#991 part 2): an export
 * can be a gigabyte, and fetching it as a blob held all of it in the page's
 * memory before a byte reached the disk. The server names the file
 * (`Content-Disposition`) and says how long it is, so the browser shows its
 * own progress.
 *
 * A link cannot report a failure back, so the campaign is asked for first:
 * a session that has ended, a campaign that is gone or a server that is not
 * answering rejects here, and the button shows it as it always did. A failure
 * while the server builds the file is the browser's failed download.
 */
export async function exportCampaign(campaignId) {
  await request(`${BASE}/${campaignId}`, { cache: false, errorMessage: "Export failed" });
  const a = document.createElement("a");
  a.href = `${BASE}/${campaignId}/export`;
  // Empty: a download, named by the server.
  a.download = "";
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
}

/**
 * Languages a campaign may pin its transcription to (#419).
 *
 * Served rather than hardcoded here because the list is a safety boundary, not
 * a preference: a language the alignment step has no model for makes the
 * transcription service fail on every span, so the UI must never offer one the
 * backend would reject.
 */
export const fetchTranscriptionLanguages = () =>
  request(`${BASE}/transcription-languages`);

// ── Per-campaign AI providers (#128) ───────────────────────────────────────────
//
// A GM can point their campaign at their own transcription and LLM endpoints
// and pay their own bill, when the instance allows it. Every one of these 403s
// while the admin switch is off, which is why the UI reads the instance
// settings endpoint rather than probing here and interpreting the error code.
//
// Nothing in this group ever carries a key back — the responses say
// `llm_api_key_set` / `asr_api_key_set` and nothing more — so there is no
// "current value" to prefill a password field with, by design.

export const fetchCampaignAiSettings = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/ai-settings`, options);

export const saveCampaignAiSettings = (campaignId, data) =>
  request(`${BASE}/${campaignId}/ai-settings`, {
    method: "PUT",
    body: JSON.stringify(data),
  });

export const clearCampaignAiSettings = (campaignId) =>
  request(`${BASE}/${campaignId}/ai-settings`, { method: "DELETE" });

export const testCampaignLlm = (campaignId) =>
  request(`${BASE}/${campaignId}/ai-settings/test-llm`, { method: "POST" });

export const testCampaignAsr = (campaignId) =>
  request(`${BASE}/${campaignId}/ai-settings/test-asr`, { method: "POST" });

// ── Starting a campaign from another (#125) ─────────────────────────────────

/** What the dialog offers: the pages by kind, maps, packs, people, wording. */
export const fetchCampaignSetup = (campaignId, options = {}) =>
  request(`${BASE}/${campaignId}/setup`, { cache: false, ...options });

/**
 * "Save the setup as a file": the server builds a zip from the choices, and
 * the browser saves it. A POST, so it goes through `request` as a blob and the
 * download is made from an object URL.
 */
export async function saveSetupFile(campaignId, choices, fileName = "campaign-setup.zip") {
  const blob = await request(`${BASE}/${campaignId}/setup-file`, {
    method: "POST",
    body: JSON.stringify(choices),
    responseType: "blob",
    errorMessage: "The file was not made",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fileName;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

/** Start the clone. Answers 202 with a job; follow it with `fetchImportJob`. */
export const cloneCampaign = (campaignId, body) =>
  request(`${BASE}/${campaignId}/clone`, { method: "POST", body: JSON.stringify(body) });

/** "Not now" on the suggestion to archive a played one-shot. */
export const dismissArchiveSuggestion = (campaignId) =>
  request(`${BASE}/${campaignId}/archive-suggestion/dismiss`, { method: "POST" });
