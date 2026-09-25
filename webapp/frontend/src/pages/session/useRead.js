import { useCallback, useEffect, useState } from "react";
import { useAsync } from "../../ui/index.js";

/**
 * A read that keeps its last good answer (the GM's Review tab, #730): a
 * re-read after an action replaces it when it lands, and a re-read that fails
 * leaves what was there — no error takes away what the page already shows.
 * `status` is `done` once there is an answer, `failed` only when there never
 * was one.
 *
 * `set` replaces the answer with one the page already has — a write that
 * answers with the whole of what this reads (the saved corrections' PUT).
 * With no `arg` nothing is read, and there is no answer.
 */
export function useRead(fn, arg) {
  const reader = useAsync(fn);
  const { run } = reader;
  const [kept, setKept] = useState({ arg: null, value: undefined });
  const load = useCallback(async () => {
    if (!arg) return undefined;
    const value = await run(arg);
    if (value !== undefined) setKept({ arg, value });
    return value;
  }, [arg, run]);
  useEffect(() => {
    if (!arg) return;
    run(arg).then((value) => {
      if (value !== undefined) setKept({ arg, value });
    });
  }, [arg, run]);
  const set = useCallback((value) => setKept({ arg, value }), [arg]);
  const value = kept.arg === arg ? kept.value : undefined;
  return {
    value,
    status: value !== undefined ? "done" : reader.failed ? "failed" : "busy",
    error: reader.error,
    load,
    set,
  };
}
