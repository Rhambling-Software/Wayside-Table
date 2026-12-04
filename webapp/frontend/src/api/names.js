// ── Built-in name generator (#1257) ──────────────────────────────────────────
//
// Every shape the Names drawer assumes of the server is here, in one place.
//
//   GET  /api/campaigns/{cid}/names/styles?kind=<lore_type>
//        -> { kind, styles: [{ id, label, blurb }], ai_configured }
//   a names run, body { kind, style, count: 10 }
//        -> options [{ name, description: "" }] (+ result_id)
//        on a sheet: POST /api/sessions/{sid}/name-options/generate
//        on Planning: POST /api/campaigns/{cid}/workbench/names/generate
//   POST /api/campaigns/{cid}/names/describe { kind, style, name }
//        -> { description }; 409 when the campaign has no AI.

import { request } from "./client.js";
import { generateNameOptions } from "./sessions.js";
import { generateWorkbenchTool } from "./workbench.js";

export const NAMES_PER_SET = 10;

export const fetchNameStyles = (campaignId, kind) =>
  request(`/api/campaigns/${campaignId}/names/styles?kind=${encodeURIComponent(kind)}`, { cache: false });

/** A set of names. On a sheet it is the session's names run; on Planning, the campaign's. */
export async function makeNameSet(campaignId, sessionId, { kind, style }) {
  const body = { kind, style, count: NAMES_PER_SET };
  if (sessionId) return generateNameOptions(sessionId, body);
  const run = await generateWorkbenchTool(campaignId, "names", body);
  return { options: run.output?.options ?? [], result_id: run.id };
}

/** One line about a chosen name. Answers 409 when the campaign has no AI. */
export const describeName = (campaignId, { kind, style, name, pronouns }) =>
  request(`/api/campaigns/${campaignId}/names/describe`, {
    method: "POST",
    // The pronouns the roll chose, when it chose some (#1378), so the line
    // is written with them.
    body: JSON.stringify(pronouns ? { kind, style, name, pronouns } : { kind, style, name }),
  });
