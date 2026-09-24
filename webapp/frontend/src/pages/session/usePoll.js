import { useEffect, useRef } from "react";

/**
 * Call `fn` every `ms` while `active` — the Review tab's rewrite and the
 * recording it is waiting on (#730). The latest `fn` is the one called, so a
 * caller can pass an inline function without restarting the clock.
 *
 * Its own module so a test can drive the clock by hand — replace it with one
 * that keeps `fn` and call it — rather than waiting on real time or faking
 * the timers (#803).
 */
export function usePoll(active, fn, ms) {
  const latest = useRef(fn);
  useEffect(() => {
    latest.current = fn;
  });
  useEffect(() => {
    if (!active) return undefined;
    const t = setInterval(() => latest.current(), ms);
    return () => clearInterval(t);
  }, [active, ms]);
}
