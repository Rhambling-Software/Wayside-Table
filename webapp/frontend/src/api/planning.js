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

// ── Name generator ────────────────────────────────────────────────────────────

export const triggerNamePrefetch = (campaignId) =>
  request(`/api/campaigns/${campaignId}/planning/prefetch-names`, { method: "POST" });

export const getCachedNameOptions = (campaignId, category) =>
  request(`/api/campaigns/${campaignId}/planning/names/${category}`);

export const saveCanonicalName = (sessionId, data) =>
  request(`/api/sessions/${sessionId}/canonical-names`, {
    method: "POST",
    body: JSON.stringify(data),
  });

// ── Arc board ─────────────────────────────────────────────────────────────────

export const fetchArcs = (campaignId) =>
  request(`/api/campaigns/${campaignId}/planning/arcs`);

export const createArc = (campaignId, data) =>
  request(`/api/campaigns/${campaignId}/planning/arcs`, {
    method: "POST",
    body: JSON.stringify(data),
  });

export const updateArc = (campaignId, arcId, data) =>
  request(`/api/campaigns/${campaignId}/planning/arcs/${arcId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });

export const deleteArc = (campaignId, arcId) =>
  request(`/api/campaigns/${campaignId}/planning/arcs/${arcId}`, { method: "DELETE" });

// ── Beat notes ────────────────────────────────────────────────────────────────

export const updateBeatNotes = (campaignId, sessionId, beat_notes) =>
  request(`/api/campaigns/${campaignId}/planning/sessions/${sessionId}/beat-notes`, {
    method: "PATCH",
    body: JSON.stringify({ beat_notes }),
  });

// ── Plot threads ──────────────────────────────────────────────────────────────

export const fetchThreads = (campaignId) =>
  request(`/api/campaigns/${campaignId}/planning/threads`);

export const createThread = (campaignId, data) =>
  request(`/api/campaigns/${campaignId}/planning/threads`, {
    method: "POST",
    body: JSON.stringify(data),
  });

export const updateThread = (campaignId, threadId, data) =>
  request(`/api/campaigns/${campaignId}/planning/threads/${threadId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });

export const deleteThread = (campaignId, threadId) =>
  request(`/api/campaigns/${campaignId}/planning/threads/${threadId}`, { method: "DELETE" });
