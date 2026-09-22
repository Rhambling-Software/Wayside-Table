/**
 * Busy — a line that says what is happening while it happens.
 *
 * "Loading your campaigns…", "Drafting from the sheet above · 0:24 · usually
 * under a minute". It is a polite live region, so assistive technology hears
 * it once; the elapsed time is aria-hidden so it is not read out every second.
 *
 *   since    a Date or epoch ms; when given, the elapsed time ticks beside the text
 *   usually  "usually under a minute": the expectation, so waiting has a shape
 */

import { useSyncExternalStore } from "react";
import { cx } from "../cx.js";
import "./Busy.css";

function mmss(ms) {
  const s = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/* The clock is an external store: one interval per subscriber, a snapshot in
   whole seconds, so a render never reads the time itself. */
function subscribeSeconds(onChange) {
  const t = setInterval(onChange, 1000);
  return () => clearInterval(t);
}
const seconds = () => Math.floor(Date.now() / 1000);
const noop = () => () => {};

export function useElapsed(since) {
  const active = since != null;
  const now = useSyncExternalStore(active ? subscribeSeconds : noop, seconds, seconds);
  if (!active) return null;
  const start = since instanceof Date ? since.getTime() : since;
  return mmss(now * 1000 - start);
}

export function Busy({ children, since, usually, className, ...rest }) {
  const elapsed = useElapsed(since);
  return (
    <p className={cx("busy", className)} role="status" aria-live="polite" {...rest}>
      <span className="spin" aria-hidden="true" />
      <span>{children}</span>
      {elapsed && (
        <span className="busy__meta" aria-hidden="true">
          · <span className="tnum">{elapsed}</span>
          {usually && <> · {usually}</>}
        </span>
      )}
      {!elapsed && usually && <span className="busy__meta">· {usually}</span>}
    </p>
  );
}
