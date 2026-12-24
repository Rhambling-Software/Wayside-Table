/**
 * useAsync — every async call site shows progress and a next action on
 * failure (the brief §8). This is the state machine behind that rule; `Busy`
 * and `Banner` draw it.
 *
 *   const save = useAsync(async (draft) => api.put(draft));
 *   save.run(draft);
 *   save.status   "idle" | "busy" | "done" | "failed"
 *   save.error    the thrown error while failed
 *   save.result   the resolved value while done (and after, with `keep`)
 *   save.since    when the current run started (for Busy's clock)
 *   save.retry()  run again with the last arguments
 *   save.reset()  back to idle
 *
 * `{ keep: true }` is for a page that asks again for what it already shows: the
 * last result stays while the next run is on its way, and if that run fails,
 * so the page isn't taken away and mounted again under the reader (#1718).
 *
 * A run that finishes after the component unmounted, or after a newer run
 * started, is dropped rather than written, so a stale answer never overwrites
 * a fresh one. `run` resolves to `undefined` for a run that a newer one (or
 * `reset`) has overtaken, so a caller that writes the answer into its own
 * state can't draw it over the newer one either (#941, after #932).
 */

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

export function useAsync(fn, { immediate = false, args = [], keep = false } = {}) {
  const [state, setState] = useState({ status: "idle", error: null, result: undefined, since: null });
  const seq = useRef(0);
  const alive = useRef(true);
  const last = useRef(args);
  const fnRef = useRef(fn);

  // The latest fn, read at run time rather than captured at mount, so a
  // caller can pass an inline function without the hook going stale. A layout
  // effect, so it is in place before the page is painted: a press straight
  // after a render would otherwise run the function of the render before.
  useLayoutEffect(() => {
    fnRef.current = fn;
  });

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const run = useCallback(async (...a) => {
    const id = ++seq.current;
    last.current = a;
    const kept = (was) => (keep ? was.result : undefined);
    setState((was) => ({ status: "busy", error: null, result: kept(was), since: Date.now() }));
    try {
      const result = await fnRef.current(...a);
      if (id !== seq.current) return undefined;
      if (alive.current) setState({ status: "done", error: null, result, since: null });
      return result;
    } catch (error) {
      if (alive.current && id === seq.current) {
        setState((was) => ({ status: "failed", error, result: kept(was), since: null }));
      }
      return undefined;
    }
  }, [keep]);

  const retry = useCallback(() => run(...last.current), [run]);
  const reset = useCallback(() => {
    seq.current++;
    setState({ status: "idle", error: null, result: undefined, since: null });
  }, []);

  // An immediate run starts on the next tick, after the first paint, so the
  // page shows before its data is asked for.
  useEffect(() => {
    if (!immediate) return undefined;
    const t = setTimeout(() => run(...last.current), 0);
    return () => clearTimeout(t);
  }, [immediate, run]);

  return { ...state, run, retry, reset, busy: state.status === "busy", failed: state.status === "failed" };
}
