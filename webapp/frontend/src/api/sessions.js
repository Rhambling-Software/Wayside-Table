/**
 * Session, time-slot, and vote API client.
 *
 * All requests include credentials (the qb_session cookie) and expect JSON.
 * Non-OK responses throw an Error with the backend's `detail` message.
 */

/**
 * Shared fetch wrapper for session/timeslot/vote endpoints.
 *
 * @param {string} path - Absolute URL path
 * @param {RequestInit} options - Merged into the fetch options
 * @returns {Promise<any>} Parsed JSON body, or null for 204 No Content
 * @throws {Error} With the backend's detail message on non-OK responses
 */
async function request(path, options = {}) {
  const response = await fetch(path, {
    credentials: "include",
    headers: { "Content-Type": "application/json", ...options.headers },
    ...options,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail ?? `Request failed: ${response.status}`);
  }
  if (response.status === 204) return null;
  return response.json();
}

/**
 * Fetch a paginated list endpoint, returning both the items and the total.
 *
 * Reads the `X-Total-Count` response header (see docs/API.md). Falls back to
 * the returned array length when the header is absent.
 *
 * @param {string} path - Absolute URL path
 * @returns {Promise<{items: any[], total: number}>}
 */
async function requestList(path) {
  const response = await fetch(path, {
    credentials: "include",
    headers: { "Content-Type": "application/json" },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail ?? `Request failed: ${response.status}`);
  }
  const items = await response.json();
  const header = response.headers.get("X-Total-Count");
  const total = header == null ? items.length : Number(header);
  return { items, total };
}

// ── Sessions ──────────────────────────────────────────────────────────────────

export const fetchSessions = (campaignId) =>
  request(`/api/campaigns/${campaignId}/sessions`);

/**
 * Paginated session list. Returns `{ items, total }` so callers can implement
 * "Load more". Defaults match the backend (limit 200, offset 0).
 */
export const fetchSessionsPage = (campaignId, { limit = 200, offset = 0 } = {}) =>
  requestList(
    `/api/campaigns/${campaignId}/sessions?limit=${limit}&offset=${offset}`,
  );

export const fetchSession = (sessionId) =>
  request(`/api/sessions/${sessionId}`);

export const createSession = (campaignId, data) =>
  request(`/api/campaigns/${campaignId}/sessions`, {
    method: "POST",
    body: JSON.stringify(data),
  });

export const updateSession = (sessionId, data) =>
  request(`/api/sessions/${sessionId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });

export const cancelSession = (sessionId) =>
  request(`/api/sessions/${sessionId}`, { method: "DELETE" });

export const confirmSession = (sessionId, timeSlotId = null) =>
  request(`/api/sessions/${sessionId}/confirm`, {
    method: "POST",
    body: JSON.stringify({ time_slot_id: timeSlotId }),
  });

export const completeSession = (sessionId) =>
  request(`/api/sessions/${sessionId}/complete`, { method: "POST" });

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

export const saveCanonicalName = (sessionId, data) =>
  request(`/api/sessions/${sessionId}/canonical-names`, {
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

// ── Session notes ──────────────────────────────────────────────────────────────

export const fetchMyNotes = (sessionId) =>
  request(`/api/sessions/${sessionId}/my-notes`);

export const upsertMyNote = (sessionId, content, visibility = "private") =>
  request(`/api/sessions/${sessionId}/my-note`, {
    method: "PUT",
    body: JSON.stringify({ content, visibility }),
  });

// ── Attendance ──────────────────────────────────────────────────────────────────

export const fetchAttendance = (sessionId) =>
  request(`/api/sessions/${sessionId}/attendance`);

export const setAttendance = (sessionId, userId, attended) =>
  request(`/api/sessions/${sessionId}/attendance/${userId}`, {
    method: "PUT",
    body: JSON.stringify({ attended }),
  });

// ── Audio pipeline — GM actions ────────────────────────────────────────────────

export const approveAudio = (sessionId) =>
  request(`/api/sessions/${sessionId}/audio/approve`, { method: "POST" });

export const retryAudio = (sessionId) =>
  request(`/api/sessions/${sessionId}/audio/retry`, { method: "POST" });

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

export const sendTestEmail = () =>
  request("/api/admin/settings/notifications/test-email", { method: "POST" });

// ── Admin recordings ────────────────────────────────────────────────────────────

export const fetchAdminRecordings = () =>
  request("/api/admin/recordings");

export const adminRestoreAudio = (sessionId) =>
  request(`/api/admin/sessions/${sessionId}/audio/restore`, { method: "POST" });

export const adminRetryAudio = (sessionId) =>
  request(`/api/admin/sessions/${sessionId}/audio/retry`, { method: "POST" });

export const fetchAudioRetention = () =>
  request("/api/admin/settings/audio-retention");

export const setAudioRetention = (days) =>
  request("/api/admin/settings/audio-retention", {
    method: "PUT",
    body: JSON.stringify({ days }),
  });

// ── Admin backup ─────────────────────────────────────────────────────────────

export const fetchBackupConfig = () =>
  request("/api/admin/backup/config");

export const saveBackupConfig = (data) =>
  request("/api/admin/backup/config", {
    method: "PUT",
    body: JSON.stringify(data),
  });

export const fetchBackupLogs = () =>
  request("/api/admin/backup/logs");

export const triggerBackup = () =>
  request("/api/admin/backup/run", { method: "POST" });

// ── Admin lore pipeline ───────────────────────────────────────────────────────

export const fetchLorePipelineMode = () =>
  request("/api/admin/settings/lore-pipeline");

export const setLorePipelineMode = (mode) =>
  request("/api/admin/settings/lore-pipeline", {
    method: "PUT",
    body: JSON.stringify({ mode }),
  });
