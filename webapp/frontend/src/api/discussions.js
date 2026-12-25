/**
 * Discussions (lane 7, #733, #654): the board, a thread, and the Talk tabs.
 *
 * The contract is `docs/API.md` → "Discussions". Two things about it every
 * caller relies on:
 *
 * - **A thread or post the reader can't see is a 404**, the same as one that
 *   does not exist. A page says "not here" for both and never guesses which.
 * - **Showing a thread marks it read** (an explicit `POST .../read`, not the
 *   GET: #1163), so the Contents' count can fall. The frame hears that through
 *   `onTalkRead` (below).
 *
 * Reads are uncached: the board is opened because someone wants to know what
 * is new *now*, and the client's 15-second cache would answer a reply and the
 * list read after it from one response.
 */

import { request } from "./client.js";

const json = (method, body) => ({ method, body: JSON.stringify(body) });

/* ── The board ──────────────────────────────────────────────────────────── */

/**
 * `filters`: `{ kind, state, session_id, lore_entry_id, plot_thread_id,
 * cursor, limit }`, any of them.
 */
export function fetchThreads(campaignId, filters = {}, options = {}) {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(filters)) {
    if (v !== undefined && v !== null && v !== "") params.set(k, String(v));
  }
  const q = params.toString();
  return request(`/api/campaigns/${campaignId}/discussions${q ? `?${q}` : ""}`, {
    ...options,
    cache: false,
  });
}

export const startThread = (campaignId, body) =>
  request(`/api/campaigns/${campaignId}/discussions`, json("POST", body));

/**
 * `{ discussions_unread, about: { threads, open } | null, safety_waiting }`.
 * With `session_id` or `lore_entry_id`, `about` counts that one thing's Talk.
 */
export function fetchTalkCounts(campaignId, about = {}, options = {}) {
  const params = new URLSearchParams();
  if (about.session_id) params.set("session_id", about.session_id);
  if (about.lore_entry_id) params.set("lore_entry_id", about.lore_entry_id);
  const q = params.toString();
  return request(`/api/campaigns/${campaignId}/talk-counts${q ? `?${q}` : ""}`, {
    ...options,
    cache: false,
  });
}

/* ── A thread ───────────────────────────────────────────────────────────── */

export async function fetchThread(threadId, options = {}) {
  return request(`/api/discussions/${threadId}`, { ...options, cache: false });
}

/**
 * Mark a thread read (`POST /api/discussions/{id}/read`, #1163). The page
 * calls it once, when the thread is shown. A failure is swallowed: not being
 * able to clear the dot must never break the thread. `upTo` is when the newest
 * post on the page was written: one that came since stays unread (#1665).
 */
export async function markThreadRead(threadId, campaignId, upTo) {
  try {
    await request(`/api/discussions/${threadId}/read`, json("POST", { up_to: upTo ?? null }));
    announceRead(campaignId);
  } catch {
    // The thread stays unread; the page is fine.
  }
}

export const updateThread = (threadId, body) => request(`/api/discussions/${threadId}`, json("PATCH", body));

/** Who a change of audience lets in and shuts out. Changes nothing. */
export const previewAudienceChange = (threadId, audience) =>
  request(`/api/discussions/${threadId}/audience-change`, json("POST", { audience }));

/** Whether a GM's note for `audience` would reach outside the thread (IS-145). */
export const checkNoteAudience = (threadId, audience) =>
  request(`/api/discussions/${threadId}/audience-check`, json("POST", { audience }));

export const replyToThread = (threadId, body) =>
  request(`/api/discussions/${threadId}/posts`, json("POST", body));

export const markAnswer = (threadId, postId) =>
  request(`/api/discussions/${threadId}/answer`, json("POST", { post_id: postId }));

export const setVerdict = (threadId, verdict) =>
  request(`/api/discussions/${threadId}/verdict`, json("POST", { verdict }));

export const lockThread = (threadId, locked) =>
  request(`/api/discussions/${threadId}/${locked ? "lock" : "unlock"}`, { method: "POST" });

export const deleteThread = (threadId) => request(`/api/discussions/${threadId}`, { method: "DELETE" });

export const restoreThread = (threadId) =>
  request(`/api/discussions/${threadId}/restore`, { method: "POST" });

export const followThread = (threadId, following) =>
  request(`/api/discussions/${threadId}/follow`, json("PUT", { following }));

/* ── A post ─────────────────────────────────────────────────────────────── */

export const editPost = (postId, body) => request(`/api/discussion-posts/${postId}`, json("PATCH", { body }));

export const hidePost = (postId, hidden) =>
  request(`/api/discussion-posts/${postId}/${hidden ? "hide" : "unhide"}`, { method: "POST" });

export const deletePost = (postId) => request(`/api/discussion-posts/${postId}`, { method: "DELETE" });

/** `{ target: "new", title, entry_type }` or `{ target: "section", lore_entry_id, heading }`. */
export const makeCanon = (postId, body) =>
  request(`/api/discussion-posts/${postId}/canon`, json("POST", body));

/* ── Telling the frame a thread was read ────────────────────────────────── */

const readListeners = new Set();

/** Subscribe to "a thread in this campaign was just read". Returns the unsubscribe. */
export function onTalkRead(listener) {
  readListeners.add(listener);
  return () => {
    readListeners.delete(listener);
  };
}

function announceRead(campaignId) {
  for (const listener of readListeners) {
    try {
      listener(campaignId);
    } catch {
      // A listener's failure is its own business, never the page's.
    }
  }
}

/** Whether a successful write to `path` can change the Talk counts. */
export const changesTalk = (path) =>
  /^\/api\/(?:discussions|discussion-posts)\//.test(path) ||
  /^\/api\/campaigns\/[^/?]+\/discussions(?:\?.*)?$/.test(path);
