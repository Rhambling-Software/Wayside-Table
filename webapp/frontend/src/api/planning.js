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

export const triggerNamePrefetch = (campaignId) =>
  request(`/api/campaigns/${campaignId}/planning/prefetch-names`, { method: "POST" });

export const getCachedNameOptions = (campaignId, category) =>
  request(`/api/campaigns/${campaignId}/planning/names/${category}`);

export const saveCanonicalName = (sessionId, data) =>
  request(`/api/sessions/${sessionId}/canonical-names`, {
    method: "POST",
    body: JSON.stringify(data),
  });
