import { request } from "./client.js";

// ── GM Workbench tool generation (#136 endpoint; first tool #141) ──────────────
//
// Run a registered workbench tool and get its GenerationResult back
// (`{ id, tool_id, params, output, status, error, ... }`). Sync tools resolve
// to `ready`/`failed` inline; async tools return `pending` and are polled via
// the history surface. `params` is validated against the tool's input model on
// the server (422 on failure). Campaign-scoped and GM-only.
export const generateWorkbenchTool = (campaignId, toolId, params = {}) =>
  request(`/api/campaigns/${campaignId}/workbench/${toolId}/generate`, {
    method: "POST",
    body: JSON.stringify(params),
  });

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

/**
 * Poll a single generation result by id (#158 — the first ASYNC Workbench
 * tool). Async tools return `pending` from `generateWorkbenchTool` and the
 * caller polls this endpoint until `status` is `ready` (has `output`) or
 * `failed` (has `error`). `cache: false` is required, not cosmetic — the
 * shared client's GET dedup cache (15s TTL) would otherwise serve the same
 * stale `pending` body back to every poll inside that window and the caller
 * would never observe the transition to `ready`/`failed` (see `fetchMe` in
 * auth.js for the same pattern).
 */
export const fetchWorkbenchResult = (campaignId, resultId) =>
  request(`/api/campaigns/${campaignId}/workbench/history/${resultId}`, {
    cache: false,
  });

// ── Instant-draw tools (#155) — a prefetched Redis pool, zero-latency draws ────
//
// Some Workbench tools (e.g. "instant_npc") keep a small background-warmed
// pool of pre-generated items so a GM can draw one instantly mid-session
// instead of waiting on an LLM call. `drawWorkbenchItem` pops one item off
// the pool (or triggers inline generation if the pool is cold — `item` may
// come back `null` if that also produced nothing); `triggerWorkbenchPrefetch`
// fires a background top-up and does not wait for it to finish.

export const drawWorkbenchItem = (campaignId, toolId) =>
  request(`/api/campaigns/${campaignId}/workbench/${toolId}/draw`, { method: "POST" });

export const triggerWorkbenchPrefetch = (campaignId, toolId) =>
  request(`/api/campaigns/${campaignId}/workbench/${toolId}/prefetch`, { method: "POST" });
