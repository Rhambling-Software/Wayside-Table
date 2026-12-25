/**
 * A new version that landed mid-visit (PUB-7, `SH-013`).
 *
 * What was already here, and is not changed: the app is route-split, so a tab
 * left open across a deploy asks for a chunk whose hash no longer exists on
 * the server. Vite fires `vite:preloadError` when that import 404s, and
 * `main.jsx` has reloaded once on it — time-guarded, so a chunk that is
 * genuinely missing cannot spin — since long before this lane. The service
 * worker is the other half (`vite.config.js`): `registerType: "autoUpdate"`
 * with `skipWaiting`, so the precache is never a build behind the page.
 *
 * What was missing is that none of it **said anything**. The reload was
 * silent, and a page that blanks and comes back by itself reads as a fault.
 * `SH-013` is the sentence: *Wayside Table has been updated. Fetching the new
 * version…*, on the same plain wait screen every other wait uses, while the
 * reload it announces is already in flight.
 *
 * This is not D13. That is the *quiet* notice for a version that is ready but
 * not needed yet — nothing is broken, nothing must happen now — and it belongs
 * to lane 8. This one is the opposite case: the files the page is asking for
 * are gone, so it is not a choice and there is nothing to dismiss.
 *
 * The state is a module-level store rather than React state because the event
 * arrives from outside React, on `window`, possibly before the tree that will
 * draw it has mounted. `App` subscribes with `useSyncExternalStore`.
 *
 * The reload is queued with a timeout rather than called on the spot, so the
 * screen is painted first. Either way the old document goes on painting until
 * the new one commits, which is several hundred milliseconds of network away —
 * but "render, then navigate" is the order this promises, and it should not
 * depend on how React happens to schedule.
 */

import { hasUnsavedWork } from "./hooks/unsavedWork.js";

/** The one sentence of `SH-013`, exported so the page and its test agree. */
export const FETCHING_NEW_VERSION = "Wayside Table has been updated. Fetching the new version…";

/** How long a reload must be ago before another one is allowed. */
const GUARD_MS = 10000;
const GUARD_KEY = "qb_preload_reload_at";

let fetching = false;
const watchers = new Set();

export function isFetchingNewVersion() {
  return fetching;
}

export function subscribeNewVersion(onChange) {
  watchers.add(onChange);
  return () => watchers.delete(onChange);
}

// Storage can be refused outright. The reload then goes ahead with the time
// kept in the history entry, which a reload keeps too, so it can't loop.
function lastReload(win) {
  try {
    return Number(win.sessionStorage.getItem(GUARD_KEY) || 0);
  } catch {
    return Number(win.history?.state?.[GUARD_KEY] || 0);
  }
}

function noteReload(win, now) {
  try {
    win.sessionStorage.setItem(GUARD_KEY, String(now));
  } catch {
    win.history?.replaceState({ ...win.history.state, [GUARD_KEY]: now }, "");
  }
}

/**
 * Listen for a chunk that is no longer on the server, and reload once.
 *
 * Called from `main.jsx`. `win` is injectable so the guard and the ordering
 * can be tested without touching the real `location`.
 */
export function watchForNewVersion(win = window) {
  win.addEventListener("vite:preloadError", () => {
    // Offline, every chunk not yet fetched fails, and a reload would swap a
    // working page for the browser's own error. With an editor unsaved, it
    // would take the text (#1755). The error boundary gets both.
    if (win.navigator?.onLine === false || hasUnsavedWork()) return;
    const now = Date.now();
    const last = lastReload(win);
    // Already reloaded a moment ago: the chunk is missing for some other
    // reason, and a second reload would only start a loop. The error boundary
    // gets it, which is the honest answer.
    if (now - last <= GUARD_MS) return;
    noteReload(win, now);

    fetching = true;
    for (const watcher of watchers) watcher();
    win.setTimeout(() => win.location.reload(), 0);
  });
}
