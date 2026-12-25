import { request } from "./client.js";

// ── The shared screen (#1552, docs/design/shared-screen.md) ───────────────────
//
// Two callers with two kinds of identity. The screen itself has no user: it
// holds a secret and sends it as `X-Screen-Token`, so these calls send no
// cookie and a 401 means "this screen is unknown", not "your session expired"
// (which would redirect a TV to the sign-in page). The GM's calls are ordinary
// signed-in requests.

const asScreen = (token, options = {}) => ({
  auth: false,
  handleUnauthorized: false,
  cache: false,
  ...options,
  headers: { "X-Screen-Token": token },
});

/** Make a screen: `{screen_id, token, code, code_expires_at}`. */
export const createScreen = (signal) =>
  request("/api/screens", { method: "POST", auth: false, handleUnauthorized: false, signal });

/** What the screen shows now: `{paired: false, code, code_expires_at}` or `{paired: true, ...}`. */
export const fetchScreenMe = (token, signal) =>
  request("/api/screens/me", asScreen(token, { signal }));

/** The GM pairs a screen to a session by the code on it. */
export const pairScreen = (sessionId, code) =>
  request(`/api/sessions/${sessionId}/screens`, {
    method: "POST",
    body: JSON.stringify({ code }),
  });

/** `{screens: [{id, number, paired_at, last_seen_at}]}` */
export const fetchSessionScreens = (sessionId) =>
  request(`/api/sessions/${sessionId}/screens`, { cache: false });

export const unpairScreen = (sessionId, screenId) =>
  request(`/api/sessions/${sessionId}/screens/${screenId}`, { method: "DELETE" });

// ── Lines and veils on the screen (#1555, docs/design/turns-and-lines.md) ──────

/** Put the campaign's lines and veils up on the paired screens (409 while none is paired). */
export const showLinesOnScreen = (sessionId) =>
  request(`/api/sessions/${sessionId}/screens/lines`, { method: "POST" });

/** Take them down again. */
export const takeLinesDown = (sessionId) =>
  request(`/api/sessions/${sessionId}/screens/lines`, { method: "DELETE" });

// ── A break (#1555) ──────────────────────────────────────────────────────────

/** The table is on a break: the paired screens say so. */
export const startBreak = (sessionId) => request(`/api/sessions/${sessionId}/break`, { method: "POST" });

/** The break is over. */
export const endBreak = (sessionId) => request(`/api/sessions/${sessionId}/break`, { method: "DELETE" });
