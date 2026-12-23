/**
 * When an editor that saves itself saves (D40, #1748): the sheet editor
 * (`pages/sheet/useSheetEditor.js`) and the prep sheet
 * (`pages/prep/useSheet.js`) share this, and each brings its own reducer for
 * what a save means.
 *
 * - **Typing** saves `debounce` after it stops. **A failed save** tries again
 *   with a back-off, unless it was a refusal (`retryable: false`).
 * - **Going away** (the tab hidden, the page left) and **coming back online**
 *   send what is waiting at once.
 * - **One save at a time.** Everything above goes through `flush`, which waits
 *   for the save on its way and then sends what was typed after it, on the
 *   version that save came back with.
 *
 * The reducer's state must hold `save` (`saving`, `failed` and `conflict` are
 * the words read here), `failures` and `retryable`.
 */

import { useCallback, useEffect, useLayoutEffect, useReducer, useRef } from "react";

const BACKOFF_MAX = 30_000;

/**
 * `useReducer`, with the state readable at once: `now()` has every
 * action already, before React renders it and after the page is gone. A save
 * that waits for another needs both.
 */
export function useLatestReducer(reducer, initial) {
  const [state, send] = useReducer(reducer, initial);
  const latest = useRef(state);
  useLayoutEffect(() => {
    latest.current = state;
  }, [state]);
  const dispatch = useCallback(
    (action) => {
      latest.current = reducer(latest.current, action);
      send(action);
    },
    [reducer],
  );
  const now = useCallback(() => latest.current, []);
  // `send` is for a dispatch made while rendering, where a ref may not be written.
  return { state, now, dispatch, send };
}

/**
 * @param state, now  from `useLatestReducer`
 * @param canSave   (state) => is there something to send, and may it be sent now
 * @param send      async (state) => dispatches the start and the outcome
 * @param pending   changes with every edit; falsy when nothing is waiting
 * @param onLeft    (state when the page was left) => called once what was waiting has gone
 */
export function useAutosave({ state, now, canSave, send, pending, debounce, enabled = true, onLeft = null }) {
  const inFlight = useRef(null);

  /** Save now, and wait for it: also for one already on its way. Answers how things stand then. */
  const flush = useCallback(async () => {
    while (inFlight.current) await inFlight.current;
    if (canSave(now())) {
      inFlight.current = send(now()).finally(() => {
        inFlight.current = null;
      });
      await inFlight.current;
    }
    return now().save;
  }, [canSave, send, now]);

  const { save, failures, retryable } = state;
  useEffect(() => {
    if (!enabled || !pending) return undefined;
    if (save === "saving" || save === "conflict") return undefined;
    if (save === "failed" && !retryable) return undefined;
    const delay = save === "failed" ? Math.min(BACKOFF_MAX, 2000 * 2 ** Math.max(0, failures - 1)) : debounce;
    const timer = setTimeout(flush, delay);
    return () => clearTimeout(timer);
  }, [enabled, pending, save, failures, retryable, debounce, flush]);

  useEffect(() => {
    const onVisibility = () => {
      if (document.visibilityState === "hidden") flush();
    };
    window.addEventListener("online", flush);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.removeEventListener("online", flush);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [flush]);

  /* Leaving the page sends it anyway, and only leaving does. */
  const leaving = useRef(null);
  useLayoutEffect(() => {
    leaving.current = { flush, onLeft };
  });
  useEffect(
    () => () => {
      const left = now();
      const { flush: sendRest, onLeft: after } = leaving.current;
      sendRest().then(() => after?.(left));
    },
    [now],
  );

  return flush;
}
