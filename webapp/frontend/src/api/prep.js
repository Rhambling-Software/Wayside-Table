import { request } from "./client.js";

// ── The prep sheet (lane 6, #732, D38–D41, PREP-1) ──────────────────────────
//
// One sheet per session, the campaign's GMs' (P7). It is made on its first
// save; until then it reads at `version` 0 with nothing on it but the
// session's beats. `version` is the autosave's conflict token (D40): it moves
// only for what a GM types (what they want, the beats, an edit of the plan),
// so the plan landing, an item going in or a pin changing never sets off a
// conflict in another window.

const post = (path, body) =>
  request(path, {
    method: "POST",
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });

/** The sheet. Never from the cache: a second window is the whole point of D40. */
export const fetchPrepSheet = (sessionId, options = {}) =>
  request(`/api/sessions/${sessionId}/prep`, { cache: false, ...options });

/**
 * Autosave: only the fields sent are written, on `expected_version`. A plan
 * edit also sends `plan_drafted_at`, the draft it was made on. A 409's body
 * (`err.body`) is `{ detail, current }`, the sheet as the other window left it.
 */
export const savePrepSheet = (sessionId, changes) =>
  request(`/api/sessions/${sessionId}/prep`, {
    method: "PATCH",
    body: JSON.stringify(changes),
  });

// ── The plan (D38) ───────────────────────────────────────────────────────────

/** Draft, Redraft and Try again: a 202 with the sheet, `plan_run` pending. */
export const draftPlan = (sessionId) => post(`/api/sessions/${sessionId}/prep/plan`);

/** "Use this draft": a finished plan run made for this session goes back in. */
export const adoptPlanDraft = (sessionId, resultId) =>
  post(`/api/sessions/${sessionId}/prep/plan/use`, { result_id: resultId });

/** One scene, secret or NPC onto this session's shelf (IS-330). Answers the sheet. */
export const planPartToShelf = (sessionId, { part, index, sceneId = null }) =>
  post(`/api/sessions/${sessionId}/prep/plan/shelf`, { part, index, scene_id: sceneId });

// ── What is kept in it (D39) ─────────────────────────────────────────────────

/** Insert into sheet: `{ kind, generation_result_id | lore_entry_id | reference_entry_id }`. */
export const insertPrepItem = (sessionId, body) =>
  post(`/api/sessions/${sessionId}/prep/items`, body);

/** For later (IS-352, P11): the same bodies, with no session. */
export const keepForLater = (campaignId, body) =>
  post(`/api/campaigns/${campaignId}/prep/later`, body);

export const fetchLater = (campaignId) =>
  request(`/api/campaigns/${campaignId}/prep/later`, { cache: false });

/** "Move to Session 14's sheet": only something kept For later moves. */
export const moveToSheet = (itemId, sessionId) =>
  request(`/api/prep-items/${itemId}`, {
    method: "PATCH",
    body: JSON.stringify({ session_id: sessionId }),
  });

/** Remove, with an undo. Both answer the item. */
export const removePrepItem = (itemId) =>
  request(`/api/prep-items/${itemId}`, { method: "DELETE" });
export const restorePrepItem = (itemId) => post(`/api/prep-items/${itemId}/restore`);

/** Pin (and Pin again) and Unpin, at the item's own sheet. Answer the item. */
export const pinPrepItem = (itemId) => post(`/api/prep-items/${itemId}/pin`);
export const unpinPrepItem = (itemId) => post(`/api/prep-items/${itemId}/unpin`);

/** Add to shelf, in a scene or none (TB-085). Answers the item. */
export const shelvePrepItem = (itemId, sceneId = null) =>
  post(`/api/prep-items/${itemId}/shelf`, { scene_id: sceneId });

// ── Carried forward: a pin from an earlier sheet, acted on at this one ──────

const pinPath = (sessionId, pinId, what) =>
  `/api/sessions/${sessionId}/prep/pins/${pinId}/${what}`;

/** Ends the pin at this sheet. Answers the sheet. */
export const unpinCarried = (sessionId, pinId) => post(pinPath(sessionId, pinId, "unpin"));
/** Unpin's undo: the same pin, open-ended again. Answers the sheet. */
export const pinCarriedAgain = (sessionId, pinId) =>
  post(pinPath(sessionId, pinId, "pin-again"));
/** The pin rides the shelves from this session on (P3). Answers the sheet. */
export const shelveCarried = (sessionId, pinId, sceneId = null) =>
  post(pinPath(sessionId, pinId, "shelf"), { scene_id: sceneId });
