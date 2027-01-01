/**
 * Session, time-slot, and vote API client.
 *
 * All requests include credentials (the qb_session cookie) and expect JSON.
 * Non-OK responses throw an Error with the backend's `detail` message.
 */

import { request, requestList } from "./client.js";

// ── Sessions ──────────────────────────────────────────────────────────────────

export const fetchSessions = (campaignId, options = {}) =>
  request(`/api/campaigns/${campaignId}/sessions`, options);

/**
 * Paginated session list. Returns `{ items, total }` so callers can implement
 * "Load more". Defaults match the backend (limit 200, offset 0).
 */
export const fetchSessionsPage = (campaignId, { limit = 200, offset = 0 } = {}, options = {}) =>
  requestList(
    `/api/campaigns/${campaignId}/sessions?limit=${limit}&offset=${offset}`,
    options,
  );

export const fetchSession = (sessionId) =>
  request(`/api/sessions/${sessionId}`);

/** A GM's "Keep" on the span Foundry's clock suggested (#1382, D388). */
export const dismissFoundrySpan = (sessionId) =>
  request(`/api/sessions/${sessionId}/foundry/span/dismiss`, { method: "POST" });

export const createSession = (campaignId, data) =>
  request(`/api/campaigns/${campaignId}/sessions`, {
    method: "POST",
    body: JSON.stringify(data),
  });

// `data` is forwarded as-is, so a caller doing a full-replace write (summary,
// transcript, session_notes) can include `expected_updated_at` (#403) to make
// it a conditional write — no signature change needed here for that.
export const updateSession = (sessionId, data) =>
  request(`/api/sessions/${sessionId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });

// Cancelling says why when the GM does (D101). The reason goes to the people
// told — the email and the Discord notice — and stays on the session.
export const cancelSession = (sessionId, reason = "") =>
  request(`/api/sessions/${sessionId}/cancel`, {
    method: "POST",
    body: JSON.stringify({ reason: reason.trim() || null }),
  });

// Deleting a session nothing has happened on (D298, #1156): removed for good,
// nobody told. A session with anything on it is refused (409) and can only be
// cancelled. `DELETE /api/sessions/:id` still cancels.
export const deleteSession = (sessionId) =>
  request(`/api/sessions/${sessionId}/delete`, { method: "POST" });

export const confirmSession = (sessionId, timeSlotId = null) =>
  request(`/api/sessions/${sessionId}/confirm`, {
    method: "POST",
    body: JSON.stringify({ time_slot_id: timeSlotId }),
  });

export const completeSession = (sessionId) =>
  request(`/api/sessions/${sessionId}/complete`, { method: "POST" });

// Reversible transitions (#416) — undo a completed/cancelled session, or
// withdraw content approval, when the GM made the call too early.
export const uncompleteSession = (sessionId) =>
  request(`/api/sessions/${sessionId}/uncomplete`, { method: "POST" });

export const uncancelSession = (sessionId) =>
  request(`/api/sessions/${sessionId}/uncancel`, { method: "POST" });

/**
 * What moving a session to `to` would take with it, before the GM saves (#804,
 * D99): `{ moves: [{ number, title, from, to }], stopped_at: { number, title,
 * when, reason } | null }`. Nothing is written. Uncached: the answer depends on
 * a time the GM is still choosing.
 */
export const fetchReschedulePreview = (sessionId, to) =>
  request(`/api/sessions/${sessionId}/reschedule-preview?to=${encodeURIComponent(to)}`, {
    cache: false,
  });

export const reopenForVoting = (sessionId, proposedTimes) =>
  request(`/api/sessions/${sessionId}/reopen-for-voting`, {
    method: "POST",
    body: JSON.stringify({ proposed_times: proposedTimes }),
  });

export const generateLoreProposals = (sessionId) =>
  request(`/api/sessions/${sessionId}/lore-proposals/generate`, { method: "POST" });

export const generateNameOptions = (sessionId, data) =>
  request(`/api/sessions/${sessionId}/name-options/generate`, {
    method: "POST",
    body: JSON.stringify(data),
  });

// ── Time slots ────────────────────────────────────────────────────────────────

export const addTimeslot = (sessionId, proposedTime) =>
  request(`/api/sessions/${sessionId}/timeslots`, {
    method: "POST",
    body: JSON.stringify({ proposed_time: proposedTime }),
  });

export const removeTimeslot = (sessionId, slotId) =>
  request(`/api/sessions/${sessionId}/timeslots/${slotId}`, { method: "DELETE" });

// ── Votes ──────────────────────────────────────────────────────────────────────

export const fetchVotes = (sessionId) =>
  request(`/api/sessions/${sessionId}/votes`);

export const submitVote = (sessionId, slotId, availability) =>
  request(`/api/sessions/${sessionId}/timeslots/${slotId}/vote`, {
    method: "PUT",
    body: JSON.stringify({ availability }),
  });

export const deleteVote = (sessionId, slotId) =>
  request(`/api/sessions/${sessionId}/timeslots/${slotId}/vote`, { method: "DELETE" });

// ── Session notes (D30, D97) ───────────────────────────────────────────────────
//
// One notes model, three audiences: "mine" (just me and the GM), "table" and
// "gm" (GMs only). `{mine, table}` for a player, plus `{gm, players}` for a GM;
// each note is `{content, updated_at, updated_by}` or null.
export const fetchSessionNotes = (sessionId) =>
  request(`/api/sessions/${sessionId}/notes`, { cache: false });

// expectedUpdatedAt is required, and null means "there was no note": a save
// over someone else's newer note is a 409 whose body carries theirs as
// `current`. source "moved" marks the Sessions list's "Move these notes".
export const saveSessionNote = (
  sessionId,
  audience,
  content,
  expectedUpdatedAt = null,
  source = "edit",
) =>
  request(`/api/sessions/${sessionId}/notes/${audience}`, {
    method: "PUT",
    body: JSON.stringify({ content, expected_updated_at: expectedUpdatedAt, source }),
  });

// Table mode's quick note (IS-381, D112): one line added to the end of a note,
// a GM's to the GMs' note and a player's to their own. The server stamps it
// "[h:mm:ss] " while this session is recording, and answers
// `{line, stamped_at_seconds, audience, note}`. A blank line is a 422.
export const addQuickNote = (sessionId, text) =>
  request(`/api/sessions/${sessionId}/notes/quick`, {
    method: "POST",
    body: JSON.stringify({ text }),
  });

// ── Foundry play record (#1382) ───────────────────────────────────────────────

/**
 * The session's play events, in time order: `{id, kind, at, offset_s,
 * actor_name, user_name, summary, data, audience}`. A player gets only the
 * public ones; an empty list means no Foundry play was recorded.
 */
export const fetchSessionPlay = (sessionId) => request(`/api/sessions/${sessionId}/play`);

// ── Attendance ──────────────────────────────────────────────────────────────────

export const fetchAttendance = (sessionId) =>
  request(`/api/sessions/${sessionId}/attendance`);

export const setAttendance = (sessionId, userId, attended) =>
  request(`/api/sessions/${sessionId}/attendance/${userId}`, {
    method: "PUT",
    body: JSON.stringify({ attended }),
  });

// ── RSVP (#370) — member-facing, self-service ──────────────────────────────────
//
// Distinct from the attendance calls above, which are the GM's after-the-fact
// record. These write the same row's `rsvp_status`, which is also what a
// ✅/❌ reaction on the Discord session_confirmed embed writes.

export const fetchRsvps = (sessionId, options = {}) =>
  request(`/api/sessions/${sessionId}/rsvps`, options);

export const setMyRsvp = (sessionId, status) =>
  request(`/api/sessions/${sessionId}/rsvp`, {
    method: "PUT",
    body: JSON.stringify({ status }),
  });

// Remind who hasn't answered (D302, #1158) — GM-only. The server answers
// `{ reminded, via, at }`, or a 409 whose `detail` is the sentence to show.
export const remindUnanswered = (sessionId) =>
  request(`/api/sessions/${sessionId}/remind-unanswered`, { method: "POST" });

// ── Attendance auto-fill proposals (#114) — GM-only ────────────────────────────

export const fetchAttendanceProposals = (sessionId, options = {}) =>
  request(`/api/sessions/${sessionId}/attendance-proposals`, options);

export const applyAttendanceProposals = (sessionId, options = {}) =>
  request(`/api/sessions/${sessionId}/attendance-proposals/apply`, {
    ...options,
    method: "POST",
  });

export const dismissAttendanceProposals = (sessionId, options = {}) =>
  request(`/api/sessions/${sessionId}/attendance-proposals`, {
    ...options,
    method: "DELETE",
  });

// ── Content approval — independent of audio retention state ───────────────
//
// `POST /sessions/:id/audio/approve` is a deprecated shim for the endpoint
// below and had exactly one caller, the recording page that folded into the
// session page (#386). No wrapper for it here: the shim exists for old
// clients, and this is not one.

export const approveSessionContent = (sessionId) =>
  request(`/api/sessions/${sessionId}/approve`, { method: "POST" });

// Withdraw approval (#416) — reopens the summary/quotes for correction.
export const unapproveSessionContent = (sessionId) =>
  request(`/api/sessions/${sessionId}/unapprove`, { method: "POST" });

// "Does this look right?" (D96, #810) — any member's own answer about a
// summary nobody has approved yet: `accurate`, `issues` or `wrong`. Answering
// again replaces it; the DELETE takes it back. Both answer 409 once the GM has
// approved, and while there is no summary. The caller's answer comes back on
// the session as `my_feedback`; the tally is the GM's.
export const setMyTranscriptFeedback = (sessionId, rating) =>
  request(`/api/sessions/${sessionId}/transcript-feedback`, {
    method: "PUT",
    body: JSON.stringify({ rating }),
  });

export const clearMyTranscriptFeedback = (sessionId) =>
  request(`/api/sessions/${sessionId}/transcript-feedback`, { method: "DELETE" });

export const retryAudio = (sessionId) =>
  request(`/api/sessions/${sessionId}/audio/retry`, { method: "POST" });

// Process again (#1491) — GM-only. Whether it is open, why not, and about how
// long it takes: `{ allowed, reason, estimate_minutes }`. Uncached: it follows
// the session's state.
export const fetchProcessAgain = (sessionId) =>
  request(`/api/sessions/${sessionId}/audio/reprocess`, { cache: false });

// Run the recording through again. 409 carries the reason it was refused. The
// transcript and summary showing now are kept as versions.
export const processAgain = (sessionId) =>
  request(`/api/sessions/${sessionId}/audio/reprocess`, { method: "POST" });

// Summarize the transcript again (#1868) — GM-only. `{ allowed, reason,
// transcript_edited }`: the last is true when the events and the summary follow
// the text from before a GM's edit. Uncached, like the one above.
export const fetchNewSummary = (sessionId) =>
  request(`/api/sessions/${sessionId}/summary/from-transcript`, { cache: false });

// Find the events again in the transcript as it is, and write a new summary.
export const summarizeAgain = (sessionId) =>
  request(`/api/sessions/${sessionId}/summary/from-transcript`, { method: "POST" });

// Take a transcript back out of the bin (#680) — the campaign's GMs. Answers
// `{ returns_to_bin }`: true when the campaign still keeps transcripts for
// less time than this one is old, so the nightly clean-up bins it again.
export const restoreTranscript = (sessionId) =>
  request(`/api/sessions/${sessionId}/transcript/restore`, { method: "POST" });

// The run behind the current summary (#332, #358) — GM-only, and 404s for a
// session summarised before runs were recorded, or one with no run yet. That
// 404 is an answer, not a failure: it resolves to `null` ("no run"), so no
// caller treats it as an error. Any other failure still rejects.
export const fetchLatestSummarisationRun = (sessionId) =>
  request(`/api/sessions/${sessionId}/summarisation-runs/latest`).catch((err) => {
    if (err?.status === 404) return null;
    throw err;
  });

// Everything that happened, timestamped (#568). Member-readable, exactly like
// the summary it sits under — and it answers 200 with an empty list for a
// session that was never summarised, so a caller never has to read a rejection
// as "no log".
export const fetchSessionEventLog = (sessionId) =>
  request(`/api/sessions/${sessionId}/event-log`);

// Correct the events behind a summary and compose it again (#424) — GM-only.
// `corrections` is `[{ beat_id, action: "strike" | "rewrite", summary? }]`; an
// empty list is a plain regenerate. Answers 202 with the job's status, which is
// then polled below.
export const recomposeSummary = (sessionId, runId, corrections) =>
  request(`/api/sessions/${sessionId}/summarisation-runs/${runId}/recompose`, {
    method: "POST",
    body: JSON.stringify({ corrections }),
  });

// Where the recompose job is: `{ status, error, requested_at, run_id, stale }`.
// Uncached: this is polled, and the client's short GET cache would otherwise
// answer every poll inside its TTL with the first "pending" it saw.
export const fetchSummaryRecomposeStatus = (sessionId) =>
  request(`/api/sessions/${sessionId}/summary-recompose`, { cache: false });

// Compose the summary again from the session's *saved* corrections (D31,
// #808) rather than a list sent with the request. `runId` is the run they
// were made against (`base_run_id`); the job deletes them once the new summary
// is saved, and keeps them if it fails. 409 when they were made against a
// summary that has been replaced since.
export const recomposeFromSaved = (sessionId, runId) =>
  request(`/api/sessions/${sessionId}/summarisation-runs/${runId}/recompose`, {
    method: "POST",
    body: JSON.stringify({ use_pending: true }),
  });

// The corrections waiting to be applied (D31, #808) — GM-only, and shared by
// every GM of the campaign: `{ base_run_id, stale, corrections: [{ beat_id,
// action, summary, kind, created_by: { id, name }, created_at, updated_at }],
// updated_at }`. `stale` means the summary was written again since they were
// made; they can then only be discarded. Uncached: another GM may have added
// to them since the last read.
export const fetchPendingCorrections = (sessionId) =>
  request(`/api/sessions/${sessionId}/pending-corrections`, { cache: false });

// Replace one event's saved corrections (D31, #808) — the unit one click
// changes — and get the whole set back, in the shape above. `corrections` is
// `[{ action, summary?, kind? }]`, at most one of each action; an empty list
// clears the event, which is how Undo works. 409 while a rewrite runs or when
// the set belongs to an older summary; 422 with a sentence when the set, with
// this change, is one a rewrite would refuse.
export const savePendingCorrections = (sessionId, beatId, corrections) =>
  request(`/api/sessions/${sessionId}/pending-corrections/${beatId}`, {
    method: "PUT",
    body: JSON.stringify({ corrections }),
  });

// Who an event can be given when a GM rewords it (#1190) — GM-only:
// `{ people: [{ name, kind: "character" | "member" | "npc", detail }] }`,
// characters first, at most 40. `q` may be empty. Abortable, uncached.
export const fetchEventPeople = (sessionId, q = "", { signal } = {}) =>
  request(`/api/sessions/${sessionId}/event-people?q=${encodeURIComponent(q)}`, { cache: false, signal });

// Discard every saved correction on the session (D31). Idempotent.
export const discardPendingCorrections = (sessionId) =>
  request(`/api/sessions/${sessionId}/pending-corrections`, { method: "DELETE" });

// Every version the summary has held, newest (showing) first (D51, #808) —
// GM-only: `[{ id, source, created_at, created_by: { id, name } | null,
// restored_from_id, showing, preview, correction_count, run_id }]`. `source`
// is pipeline | rewrite | gm_edit | put_back | import | legacy.
export const fetchSummaryVersions = (sessionId) =>
  request(`/api/sessions/${sessionId}/summary-versions`, { cache: false });

// Show an earlier version again (D51). `expectedUpdatedAt` is the session's
// #403 token: 409 when somebody changed the session since it was read, or
// while a rewrite is running. `{ changed, version, updated_at }`.
export const putBackSummaryVersion = (sessionId, versionId, expectedUpdatedAt) =>
  request(`/api/sessions/${sessionId}/summary-versions/${versionId}/put-back`, {
    method: "POST",
    body: JSON.stringify({ expected_updated_at: expectedUpdatedAt }),
  });

// The last five versions of the transcript, newest (showing) first (#1491) —
// GM-only: `[{ id, source, created_at, created_by, restored_from_id, showing,
// preview }]`. `source` is pipeline | gm_edit | put_back | import | erasure |
// legacy. 409 while the transcript is in the bin.
export const fetchTranscriptVersions = (sessionId) =>
  request(`/api/sessions/${sessionId}/transcript-versions`, { cache: false });

// Show an earlier transcript again, with the session's #403 token: 409 when
// somebody changed the session since it was read, or while the recording is
// being processed. `{ changed, version, updated_at }`.
export const putBackTranscriptVersion = (sessionId, versionId, expectedUpdatedAt) =>
  request(`/api/sessions/${sessionId}/transcript-versions/${versionId}/put-back`, {
    method: "POST",
    body: JSON.stringify({ expected_updated_at: expectedUpdatedAt }),
  });

// Who the recording heard, and how much (#335, API-025) — GM-only:
// `[{ track_owner_id, speaker_label, segment_count, spoken_seconds,
// first_seconds, last_seconds }]`, in the order they first spoke. Empty for a
// session recorded before the rows were kept.
export const fetchSpeakerStats = (sessionId) =>
  request(`/api/sessions/${sessionId}/transcript-qa/speakers`);

// Who played whom at this session (IS-236 to IS-238, #730) — GM-only: per
// member with a character, `{ user_id, character_id, pinned, characters: [{
// id, name, pronouns, is_active }] }`. `character_id` is the pin, or else their
// active character. Uncached: the pin below changes it.
export const fetchCharacterPins = (sessionId) =>
  request(`/api/sessions/${sessionId}/character-overrides`, { cache: false });

// Pin which character a member played at this session; null unpins, back to
// their active character (#330). 204.
export const pinCharacter = (sessionId, userId, characterId) =>
  request(`/api/sessions/${sessionId}/character-overrides/${userId}`, {
    method: "PUT",
    body: JSON.stringify({ character_id: characterId }),
  });

export const fetchRecordingLive = (sessionId) =>
  request(`/api/sessions/${sessionId}/record/live`);

export const startRecording = (sessionId) =>
  request(`/api/sessions/${sessionId}/record/start`, { method: "POST" });

export const stopRecording = (sessionId) =>
  request(`/api/sessions/${sessionId}/record/stop`, { method: "POST" });

// ── Admin ───────────────────────────────────────────────────────────────────────

export const fetchAdminUserDetail = (userId) =>
  request(`/api/admin/users/${userId}/details`);

export const fetchNotificationSettings = () =>
  request("/api/admin/settings/notifications");

export const saveNotificationSettings = (data) =>
  request("/api/admin/settings/notifications", {
    method: "PUT",
    body: JSON.stringify(data),
  });

/**
 * Send a test email (admin only). With `typed`, sends through exactly what
 * is in the form now — saved or not (A10, D147, lane 9 page 4c): `{host,
 * port, username, password, from_address, use_tls}`. Without it, sends
 * through the stored config, as before. Runs inline and answers
 * `{sent, error}` rather than queuing.
 */
export const sendTestEmail = (typed) =>
  request("/api/admin/settings/notifications/test-email", {
    method: "POST",
    ...(typed ? { body: JSON.stringify(typed) } : {}),
  });

// ── Admin recordings ────────────────────────────────────────────────────────────

// Polled while anything is processing, so never from the 15-second cache.
export const fetchAdminRecordings = () =>
  request("/api/admin/recordings", { cache: false });

export const adminRestoreAudio = (sessionId) =>
  request(`/api/admin/sessions/${sessionId}/audio/restore`, { method: "POST" });

// What failed or is stuck (#1396), and what an administrator can do about it.
export const fetchProblems = () => request("/api/admin/problems", { cache: false });

export const adminProcessAgain = (sessionId) =>
  request(`/api/admin/sessions/${sessionId}/audio/reprocess`, { method: "POST" });

export const adminStopProcessing = (sessionId) =>
  request(`/api/admin/sessions/${sessionId}/audio/stop`, { method: "POST" });

export const adminNewSummary = (sessionId) =>
  request(`/api/admin/sessions/${sessionId}/summary/rewrite`, { method: "POST" });

export const adminSuggestAgain = (sessionId) =>
  request(`/api/admin/sessions/${sessionId}/wiki-suggestions`, { method: "POST" });

export const fetchAudioRetention = () =>
  request("/api/admin/settings/audio-retention");

export const setAudioRetention = (days) =>
  request("/api/admin/settings/audio-retention", {
    method: "PUT",
    body: JSON.stringify({ days }),
  });

// ── Admin retention policy (#119) ───────────────────────────────────────────

export const fetchRetentionPolicy = () =>
  request("/api/admin/settings/retention");

export const updateRetentionPolicy = (data) =>
  request("/api/admin/settings/retention", {
    method: "PUT",
    body: JSON.stringify(data),
  });

/**
 * Which campaigns a proposed instance cap would newly catch (IS-311, lane 9
 * page 4b) — `GET /admin/settings/retention/preview`, run before a save that
 * tightens (or otherwise changes) the cap so the confirm can name them first.
 * Any of the four fields left `undefined` keeps today's stored cap for that
 * one field, the same "omitted means unchanged" rule the PUT itself follows.
 */
export const previewRetentionCap = ({
  audioMode,
  audioDays,
  transcriptMode,
  transcriptMonths,
  maxAudioMode,
  maxAudioDays,
  maxTranscriptMode,
  maxTranscriptMonths,
} = {}) => {
  const params = new URLSearchParams();
  if (audioMode != null) params.set("audio_mode", audioMode);
  if (audioDays != null) params.set("audio_days", String(audioDays));
  if (transcriptMode != null) params.set("transcript_mode", transcriptMode);
  if (transcriptMonths != null) params.set("transcript_months", String(transcriptMonths));
  if (maxAudioMode != null) params.set("max_audio_mode", maxAudioMode);
  if (maxAudioDays != null) params.set("max_audio_days", String(maxAudioDays));
  if (maxTranscriptMode != null) params.set("max_transcript_mode", maxTranscriptMode);
  if (maxTranscriptMonths != null) params.set("max_transcript_months", String(maxTranscriptMonths));
  const qs = params.toString();
  return request(`/api/admin/settings/retention/preview${qs ? `?${qs}` : ""}`, { cache: false });
};

// ── Admin backup ─────────────────────────────────────────────────────────────

export const fetchBackupConfig = () =>
  request("/api/admin/backup/config");

export const saveBackupConfig = (data) =>
  request("/api/admin/backup/config", {
    method: "PUT",
    body: JSON.stringify(data),
  });

// Polled for a run that has just been queued, and the shared client caches a
// GET for 15 s, which is most of the window a backup takes to appear.
export const fetchBackupLogs = () =>
  request("/api/admin/backup/logs", { cache: false });

export const triggerBackup = () =>
  request("/api/admin/backup/run", { method: "POST" });

/**
 * Read the newest successful backup back with `pg_restore --list` (#728,
 * `IS-252`), or a named one with `logId`.
 *
 * **It reads the archive; it does not restore it** — a recorded departure from
 * PUB-8's drawing, which says "check it restores". A restore rehearsal from a
 * web request is a much larger and riskier thing than reading a table of
 * contents, so the wording everywhere above this call says "read it back" and
 * claims no more.
 *
 * `{ verified: false }` always carries one sentence in `detail`, and a backup
 * that has been shipped off-host is one of them: its local path is not
 * recoverable from `backup_logs.destination` once rclone has redacted it
 * (#414), so the answer is an honest "no local copy was found to read back"
 * rather than a guess. That is #753, and the page says so rather than hiding it.
 */
export const verifyBackup = (logId = null) =>
  request("/api/admin/backup/verify", {
    method: "POST",
    body: JSON.stringify(logId ? { log_id: logId } : {}),
  });

// ── Admin audit log (#120) ──────────────────────────────────────────────────────

/**
 * Paginated audit log. Returns `{ entries, total }` — `total` is read from
 * the `X-Total-Count` response header by the shared `requestList` helper.
 * Only params that are actually provided are sent (empty/`undefined` values
 * are omitted rather than sent as blank query params).
 *
 * `actor`/`campaign` are AD-134's name filters (case-insensitive, contains):
 * distinct from `actorId`/`campaignId`, which stay for anything that already
 * links by id. `category` is one of `audit_service.CATEGORY_EVENT_PREFIXES`
 * ("accounts", "content", "retention_and_backup", "settings"); "Anything" is
 * simply omitting it.
 */
export const fetchAuditLog = (
  { limit, offset, event, actorId, campaignId, actor, campaign, category, since, until } = {},
  options = {},
) => {
  const params = new URLSearchParams();
  if (limit != null) params.set("limit", String(limit));
  if (offset != null) params.set("offset", String(offset));
  if (event) params.set("event", event);
  if (actorId) params.set("actor_id", actorId);
  if (campaignId) params.set("campaign_id", campaignId);
  if (actor) params.set("actor", actor);
  if (campaign) params.set("campaign", campaign);
  if (category) params.set("category", category);
  if (since) params.set("since", since);
  if (until) params.set("until", until);
  const qs = params.toString();
  return requestList(`/api/admin/audit-log${qs ? `?${qs}` : ""}`, options).then(
    ({ items, total }) => ({ entries: items, total }),
  );
};
