/**
 * Campaign API client.
 *
 * All requests include credentials (the qb_session cookie) and expect JSON.
 * Non-OK responses throw an Error whose message comes from the backend's
 * `detail` field, making it safe to display directly in the UI.
 */

const BASE = "/api/campaigns";

/**
 * Shared fetch wrapper for campaign endpoints.
 *
 * @param {string} path - Absolute URL path (e.g. "/api/campaigns/123")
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

export const fetchCampaigns = () => request(BASE);

/**
 * Import a campaign from a Quest Board export zip.
 * Returns { id, name, unlinked_member_count }.
 */
export async function importCampaign(file) {
  const form = new FormData();
  form.append("file", file);
  const response = await fetch(`${BASE}/import`, {
    method: "POST",
    credentials: "include",
    body: form,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail ?? `Import failed: ${response.status}`);
  }
  return response.json();
}

export const fetchCampaign = (id) => request(`${BASE}/${id}`);

export const createCampaign = (data) =>
  request(BASE, { method: "POST", body: JSON.stringify(data) });

export const updateCampaign = (id, data) =>
  request(`${BASE}/${id}`, { method: "PATCH", body: JSON.stringify(data) });

export const archiveCampaign = (id) =>
  request(`${BASE}/${id}/archive`, { method: "POST" });

export const restoreCampaign = (id) =>
  request(`${BASE}/${id}/restore`, { method: "POST" });

export const deleteCampaign = (id) =>
  request(`${BASE}/${id}`, { method: "DELETE" });

export const joinCampaign = (inviteCode) =>
  request(`${BASE}/join`, {
    method: "POST",
    body: JSON.stringify({ invite_code: inviteCode }),
  });

export const regenerateInviteCode = (id) =>
  request(`${BASE}/${id}/invite/regenerate`, { method: "POST" });

export const fetchMembers = (id) => request(`${BASE}/${id}/members`);
export const fetchUnlinkedMembers = (id) => request(`${BASE}/${id}/unlinked-members`);
export const assignUnlinkedMember = (campaignId, unlinkedMemberId, userId) =>
  request(`${BASE}/${campaignId}/unlinked-members/${unlinkedMemberId}/assign`, {
    method: "POST",
    body: JSON.stringify({ user_id: userId }),
  });

export const searchNonMembers = (campaignId, q) =>
  request(`${BASE}/${campaignId}/members/search?q=${encodeURIComponent(q)}`);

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

export const fetchNextSession = (campaignId) =>
  request(`${BASE}/${campaignId}/next-session`);

export const fetchCampaignNotes = (campaignId) =>
  request(`${BASE}/${campaignId}/my-notes`);

// Milestones

export const fetchMilestones = (campaignId) =>
  request(`${BASE}/${campaignId}/milestones`);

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

export const fetchCampaignAnalytics = (campaignId) =>
  request(`${BASE}/${campaignId}/analytics`);

export const generateAnalyticsShareToken = (campaignId) =>
  request(`${BASE}/${campaignId}/analytics/share-token`, { method: "POST" });

export const revokeAnalyticsShareToken = (campaignId) =>
  request(`${BASE}/${campaignId}/analytics/share-token`, { method: "DELETE" });

export const fetchPublicAnalytics = (shareToken) =>
  fetch(`/public/analytics/${shareToken}`, { headers: { "Content-Type": "application/json" } })
    .then(async (r) => {
      if (!r.ok) {
        const body = await r.json().catch(() => ({}));
        throw new Error(body.detail ?? `Request failed: ${r.status}`);
      }
      return r.json();
    });

// Lore entries / wiki

export const fetchLoreEntries = (campaignId, { search, entryType } = {}) => {
  const params = new URLSearchParams();
  if (search) params.set("search", search);
  if (entryType) params.set("entry_type", entryType);
  const qs = params.toString();
  return request(`${BASE}/${campaignId}/lore${qs ? `?${qs}` : ""}`);
};

/**
 * Paginated lore/wiki entry list. Returns `{ items, total }` so callers can
 * implement "Load more". Defaults match the backend (limit 200, offset 0).
 */
export const fetchLoreEntriesPage = (
  campaignId,
  { search, entryType, limit = 200, offset = 0 } = {},
) => {
  const params = new URLSearchParams();
  if (search) params.set("search", search);
  if (entryType) params.set("entry_type", entryType);
  params.set("limit", String(limit));
  params.set("offset", String(offset));
  return requestList(`${BASE}/${campaignId}/lore?${params.toString()}`);
};

export const fetchLoreEntry = (campaignId, entryId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}`);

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

export const deleteLoreEntry = (campaignId, entryId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}`, { method: "DELETE" });

export const fetchLoreProposals = (campaignId) =>
  request(`${BASE}/${campaignId}/lore/proposals`);

export const approveLoreEntry = (campaignId, entryId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/approve`, { method: "POST" });

export const fetchLoreVersions = (campaignId, entryId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/versions`);

export const fetchLoreOwners = (campaignId, entryId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/owners`);

export const replaceLoreOwners = (campaignId, entryId, data) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/owners`, {
    method: "PUT",
    body: JSON.stringify(data),
  });

export const regenerateLoreSummary = (campaignId, entryId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/regenerate-summary`, { method: "POST" });

// ── Wiki LLM drafts (rephrase / merge review pipeline) ────────────────────────

export const startLoreDraft = (campaignId, entryId, { directives = null, sourceProposalId = null } = {}) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/drafts`, {
    method: "POST",
    body: JSON.stringify({
      directives,
      source_proposal_id: sourceProposalId,
    }),
  });

export const fetchLoreDraft = (campaignId, entryId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/draft`);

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

export const approveLoreDraft = (campaignId, entryId, draftId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/drafts/${draftId}/approve`, {
    method: "POST",
  });

export const discardLoreDraft = (campaignId, entryId, draftId) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/drafts/${draftId}`, {
    method: "DELETE",
  });

export const uploadLoreImage = async (campaignId, entryId, file) => {
  const form = new FormData();
  form.append("file", file);
  // Don't set Content-Type — the browser sets it automatically with the boundary.
  const response = await fetch(`${BASE}/${campaignId}/lore/${entryId}/image`, {
    method: "POST",
    credentials: "include",
    body: form,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail ?? `Request failed: ${response.status}`);
  }
  return response.json();
};

export const importLoreImageFromUrl = (campaignId, entryId, url) =>
  request(`${BASE}/${campaignId}/lore/${entryId}/image/from-url`, {
    method: "POST",
    body: JSON.stringify({ url }),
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

export const fetchRelationshipProposals = (campaignId) =>
  request(`${BASE}/${campaignId}/lore/relationships/proposals`);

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
 * Triggers a browser download rather than returning parsed JSON.
 */
export async function exportCampaign(campaignId, campaignName) {
  const response = await fetch(`${BASE}/${campaignId}/export`, {
    credentials: "include",
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail ?? `Export failed: ${response.status}`);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${campaignName.replace(/[^\w\s\-]/g, "").trim().replace(/\s+/g, "_") || "campaign"}_export.zip`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
