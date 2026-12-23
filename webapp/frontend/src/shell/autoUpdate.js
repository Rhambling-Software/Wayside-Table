/**
 * Pick up a waiting version at a safe moment, without Reload (#1341).
 *
 * `pwaUpdate.js` says a new build is waiting; this decides when to apply it.
 * It knows nothing about the service worker: it is handed `{ ready, apply }`,
 * so tests drive it with fakes and fake timers.
 *
 * A safe moment (UP1) is an in-app route change, the tab becoming hidden, or
 * two minutes with no input — and only when nothing is unsaved
 * (`hasUnsavedWork`, `hasTypedText`), the connection is up, and the person is not on the table
 * or a live session's page (UP2). The banner (UP3) is the fallback, shown
 * only once the update has waited half an hour without one.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { hasTypedText, hasUnsavedWork, watchTyping } from "../hooks/unsavedWork.js";

export const IDLE_MS = 120000;
export const BANNER_AFTER_MS = 1800000;
/** Set right before an automatic apply, read and cleared on the next load (UP4). */
export const UPDATED_FLAG = "qb_auto_updated";

const INPUT_EVENTS = ["pointerdown", "pointermove", "keydown", "wheel", "touchstart"];

/** The table, or the page of the session that is being played (UP2). */
export function isHeldPage(pathname, liveSessionId) {
  if (!pathname) return false;
  if (/^\/sessions\/[^/]+\/table(\/|$)/.test(pathname)) return true;
  if (liveSessionId == null) return false;
  const live = `/sessions/${liveSessionId}`;
  return pathname === live || pathname.startsWith(`${live}/`);
}

/** Read the "we just updated" flag without clearing it. Storage may be unavailable. */
export function peekUpdatedFlag() {
  try {
    return window.sessionStorage.getItem(UPDATED_FLAG) === "1";
  } catch {
    return false;
  }
}

export function clearUpdatedFlag() {
  try {
    window.sessionStorage.removeItem(UPDATED_FLAG);
  } catch {
    /* nothing to clear */
  }
}

function markUpdated() {
  try {
    window.sessionStorage.setItem(UPDATED_FLAG, "1");
  } catch {
    /* storage refused: the update still goes ahead, only the notice is lost */
  }
}

/**
 * @returns `{ showBanner }` — true once the update has waited `BANNER_AFTER_MS`.
 */
export function useAutoUpdate({ ready, apply, pathname, liveSessionId }) {
  const [waitedLong, setWaitedLong] = useState(false);
  const applied = useRef(false);
  const latest = useRef({});
  const idleTimer = useRef(null);
  const firstPath = useRef(pathname);

  useEffect(() => {
    latest.current = { ready, apply, pathname, liveSessionId };
  });

  // Tries to apply; true if it did.
  const tryApply = useCallback(() => {
    const { ready: r, apply: go, pathname: p, liveSessionId: live } = latest.current;
    if (!r || applied.current || !go) return false;
    if (typeof navigator !== "undefined" && navigator.onLine === false) return false;
    if (isHeldPage(p, live) || hasUnsavedWork() || hasTypedText()) return false;
    applied.current = true;
    markUpdated();
    go();
    return true;
  }, []);

  // From the start, not from when an update is waiting: what was typed before
  // it arrived counts too.
  useEffect(() => watchTyping(), []);

  // The banner's clock starts when the update starts waiting.
  useEffect(() => {
    if (!ready) return undefined;
    const t = setTimeout(() => setWaitedLong(true), BANNER_AFTER_MS);
    return () => clearTimeout(t);
  }, [ready]);

  // A route change.
  useEffect(() => {
    if (pathname === firstPath.current) return;
    firstPath.current = pathname;
    tryApply();
  }, [pathname, tryApply]);

  // The tab being hidden, and two minutes without input.
  useEffect(() => {
    if (!ready) return undefined;
    const onVisibility = () => {
      if (document.visibilityState === "hidden") tryApply();
    };
    const arm = () => {
      clearTimeout(idleTimer.current);
      idleTimer.current = setTimeout(() => {
        // Still blocked (unsaved, or a held page): look again after another quiet spell.
        if (!tryApply()) arm();
      }, IDLE_MS);
    };
    document.addEventListener("visibilitychange", onVisibility);
    for (const name of INPUT_EVENTS) window.addEventListener(name, arm, { passive: true });
    arm();
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      for (const name of INPUT_EVENTS) window.removeEventListener(name, arm);
      clearTimeout(idleTimer.current);
    };
  }, [ready, tryApply]);

  return { showBanner: Boolean(ready) && waitedLong };
}
