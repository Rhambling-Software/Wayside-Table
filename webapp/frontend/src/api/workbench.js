import { request } from "./client.js";

// ── GM Workbench generation history (#138) ─────────────────────────────────────
//
// The persistence + async-status surface the GM Workbench polls. Tools (#136)
// write generation runs here; this client reads the history and pins/unpins/
// deletes rows. Campaign-scoped and GM-only on the server.

export const fetchWorkbenchHistory = (campaignId, { tool_id, pinned } = {}) => {
  const params = new URLSearchParams();
  if (tool_id) params.set("tool_id", tool_id);
  if (pinned != null) params.set("pinned", String(pinned));
  const qs = params.toString();
  return request(
    `/api/campaigns/${campaignId}/workbench/history${qs ? `?${qs}` : ""}`,
  );
};

export const pinResult = (campaignId, resultId) =>
  request(`/api/campaigns/${campaignId}/workbench/history/${resultId}/pin`, {
    method: "POST",
  });

export const unpinResult = (campaignId, resultId) =>
  request(`/api/campaigns/${campaignId}/workbench/history/${resultId}/unpin`, {
    method: "POST",
  });

export const deleteResult = (campaignId, resultId) =>
  request(`/api/campaigns/${campaignId}/workbench/history/${resultId}`, {
    method: "DELETE",
  });
