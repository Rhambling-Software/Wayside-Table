import { request } from "./client.js";

// ── Prep without AI (#1858) ────────────────────────────────────────────
//
// NPCs, voices and random tables from lists that come with Wayside Table. An
// NPC, a voice and a kept table are runs, as the AI's are. GM-only.

const base = (campaignId) => `/api/campaigns/${campaignId}/prep-lists`;
const forSession = (sessionId) => (sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : "");

const post = (url, body) => request(url, { method: "POST", ...(body ? { body: JSON.stringify(body) } : {}) });

export const makeNpc = (campaignId, sessionId = null) => post(`${base(campaignId)}/npc${forSession(sessionId)}`);

export const makeVoice = (campaignId, entryId, sessionId = null) =>
  post(`${base(campaignId)}/voice${forSession(sessionId)}`, { entry_id: entryId });

/** Another line in place of one, in the run itself: its new output comes back. */
export const changeLine = (campaignId, runId, field) => post(`${base(campaignId)}/runs/${runId}/change`, { field });

/** `{ own, written }`, each `[{ id, name, results }]`. */
export const fetchTables = (campaignId) => request(`${base(campaignId)}/tables`, { cache: false });

export const saveTable = (campaignId, { id = null, name, results }) =>
  request(`${base(campaignId)}/tables${id ? `/${id}` : ""}`, {
    method: id ? "PUT" : "POST",
    body: JSON.stringify({ name, results }),
  });

export const deleteTable = (campaignId, id) => request(`${base(campaignId)}/tables/${id}`, { method: "DELETE" });

/** The table as a run, for a sheet or a shelf to hold. */
export const keepTable = (campaignId, id, sessionId = null) =>
  post(`${base(campaignId)}/tables/${id}/keep${forSession(sessionId)}`);
