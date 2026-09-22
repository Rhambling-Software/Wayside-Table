/**
 * Polling that stops when nobody is looking.
 *
 * The shell asks two questions on a timer — how many notifications are unread,
 * and whether a session is in progress — and a tab left open on a second
 * monitor for a working day would otherwise ask them 1,500 times for nobody.
 * So both go through `usePoll`, which runs while `document.visibilityState` is
 * "visible" and stops when it is not, and asks again the moment the tab comes
 * back rather than waiting out the rest of the interval. Coming back to a stale
 * answer is the one thing a poll must not do.
 *
 * The callback is held in a ref so that a fresh closure each render does not
 * restart the timer; only `ms` and `on` do.
 */

import { useEffect, useRef, useSyncExternalStore } from "react";

export function usePoll(run, ms, { on = true } = {}) {
  const latest = useRef(run);
  // In an effect, not in render: a ref written during render is a lie about
  // when it changed, and the compiler's rules say so.
  useEffect(() => {
    latest.current = run;
  });

  useEffect(() => {
    if (!on) return undefined;
    let timer = null;
    const tick = () => latest.current?.();
    const stop = () => {
      if (timer == null) return;
      clearInterval(timer);
      timer = null;
    };
    const start = () => {
      if (timer != null) return;
      tick();
      timer = setInterval(tick, ms);
    };
    const onVisibility = () => (document.visibilityState === "hidden" ? stop() : start());

    onVisibility();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      stop();
    };
  }, [ms, on]);
}

/* ── The clock on the live bar ─────────────────────────────────────────────
 *
 * A bar that claims to be recording has to show something running, so the
 * elapsed time ticks every second. It is an external store, like `Busy`'s: one
 * interval for however many readers, a snapshot in whole seconds so a render
 * never reads the time itself, and — as above — no ticking while the tab is
 * hidden, because nobody is watching the seconds go by on a tab they cannot
 * see.
 */

function subscribeSeconds(onChange) {
  let timer = null;
  const stop = () => {
    if (timer == null) return;
    clearInterval(timer);
    timer = null;
  };
  const start = () => {
    if (timer != null) return;
    timer = setInterval(onChange, 1000);
  };
  const onVisibility = () => {
    if (document.visibilityState === "hidden") stop();
    else {
      start();
      // The clock was stopped, so the reader is looking at a stale figure
      // until the next tick. Catch it up now.
      onChange();
    }
  };
  onVisibility();
  document.addEventListener("visibilitychange", onVisibility);
  return () => {
    document.removeEventListener("visibilitychange", onVisibility);
    stop();
  };
}

const seconds = () => Math.floor(Date.now() / 1000);

/** The current time in whole seconds, re-rendering the caller once a second. */
export function useSeconds() {
  return useSyncExternalStore(subscribeSeconds, seconds, seconds);
}

/**
 * "1:42:17" — hours always, as a recorder's clock does. A figure that gains a
 * field partway through the evening is a figure that jumps, and this one sits
 * beside a pulsing dot that is already saying "still going".
 */
export function hms(ms) {
  const total = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return `${h}:${pad(m)}:${pad(s)}`;
}
