/**
 * ElapsedTimer — "how long has this been going, and how long should it take?" (#381).
 *
 * Every long-running thing in this app said the same word and nothing else:
 * "Processing…", "Generating…", indefinitely. A spinner with no clock is
 * indistinguishable from a hang after about ninety seconds, which is roughly
 * when a GM decides the thing is broken and hits Retry — putting a second job
 * into the queue that was the actual delay. Two numbers fix that: how long it
 * has been, which proves the page is alive, and how long it usually takes,
 * which is the only thing that makes the first number mean anything.
 *
 * `since` is when the work started, if the caller knows. Where it does not —
 * the audio pipeline records no start time on the session — pass the closest
 * honest thing and say so in the hint, or pass nothing and the timer counts
 * from mount. It never counts down and never claims to know more than it does.
 */

import { useEffect, useMemo, useState } from "react";

/**
 * Typical durations, in one place so two screens describing the same pipeline
 * cannot quote different numbers at the same GM.
 *
 * These are deliberately typical rather than measured. A deployment's real
 * figure is on **Admin → AI** (the preflight panel extrapolates it from that
 * install's own last ten runs — `preflight_service.measure_realtime_factor`),
 * and per-run queue estimates come from the backend as `processing_wait`. What
 * belongs next to a spinner is the order of magnitude, hedged, so a GM can tell
 * "still going" from "stuck" without being handed a precise number that is
 * wrong on their hardware.
 */
export const AUDIO_PIPELINE_HINT =
  "usually 2–5 minutes for a 3-hour session, longer when other recordings are queued";

/** Fallback for a Prep tool that declares no `busyHint` of its own. */
export const WORKBENCH_HINT = "usually a few seconds";

/** Whole seconds as "45s" / "3m 05s" / "1h 12m". */
export function formatElapsed(totalSeconds) {
  const s = Math.max(0, Math.floor(totalSeconds));
  if (s < 60) return `${s}s`;
  const minutes = Math.floor(s / 60);
  if (minutes < 60) return `${minutes}m ${String(s % 60).padStart(2, "0")}s`;
  return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, "0")}m`;
}

/** Seconds since `since` (an ISO string or ms), ticking once a second. */
export function useElapsed(since) {
  // Reading the clock is not something a render may do — a re-render would
  // move the origin. Both fallbacks ("no start time" and "not a date") mean
  // "count from mount", so mount is when the clock is read, once, in a state
  // initialiser.
  const [mountedAt] = useState(() => Date.now());
  const start = useMemo(() => {
    if (since == null) return mountedAt;
    const t = typeof since === "number" ? since : new Date(since).getTime();
    return Number.isNaN(t) ? mountedAt : t;
  }, [since, mountedAt]);
  const [now, setNow] = useState(() => Date.now());

  // The interval is the only thing that moves `now`. It used to also be read
  // once synchronously here, which was redundant — the initialiser above has
  // already read it — and cost a cascading render on every mount.
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [start]);

  // Clamp: a clock skewed ahead of the server would otherwise count backwards.
  return Math.max(0, Math.floor((now - start) / 1000));
}

export default function ElapsedTimer({
  since = null,
  hint = null,
  label = "Elapsed",
  className = "text-xs text-gray-500 dark:text-gray-500",
}) {
  const seconds = useElapsed(since);
  return (
    <p className={className} data-testid="elapsed-timer">
      {label} {formatElapsed(seconds)}
      {hint ? ` · ${hint}` : ""}
    </p>
  );
}
