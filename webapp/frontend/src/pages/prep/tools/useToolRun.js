/**
 * One tool's run, from the margin (PREP-2): made for this sheet's session,
 * inline or queued, and what it made.
 *
 *   state   "idle" | "busy" | "done" | "failed"
 *   output  what the tool made, once it is done
 *   runId   the run behind it (History's row; what Insert keeps)
 *   since   when this run started, for Busy's clock (PR-145)
 *   error   the failure's words (PR-147)
 *
 * A queued tool (the arc suggester) is polled until it lands; a drawn one
 * (Instant NPC) pops the warm pool and is a run too (#693). `initialRun` is
 * History's Re-open (PR-015): the run's output, shown again.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { drawWorkbenchItem, fetchWorkbenchResult, generateWorkbenchTool } from "../../../api/workbench.js";
import { failure } from "./PrepTools.jsx";

const POLL_MS = 2000;
const POLL_MAX = 90; // three minutes, then it says so rather than spin for ever
const POLL_MISSES = 3; // checks in a row that may fail before the run is given up on

export function useToolRun({ campaignId, sessionId, toolId, mode = "sync", initialRun = null }) {
  const [state, setState] = useState(() => ({
    status: initialRun?.output ? "done" : "idle",
    output: initialRun?.output ?? null,
    runId: initialRun?.id ?? null,
    since: null,
    error: null,
  }));
  const timer = useRef(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      if (timer.current) clearTimeout(timer.current);
    };
  }, []);

  const set = useCallback((next) => {
    if (alive.current) setState((s) => ({ ...s, ...next }));
  }, []);

  const poll = useCallback(
    (id) => {
      let tries = 0;
      let misses = 0;
      const tick = async () => {
        tries += 1;
        try {
          const r = await fetchWorkbenchResult(campaignId, id);
          misses = 0;
          if (r.status === "ready") return set({ status: "done", output: r.output, runId: r.id });
          if (r.status === "failed") return set({ status: "failed", error: r.error || failure(null) });
          if (tries >= POLL_MAX) {
            return set({ status: "failed", error: "It is taking longer than it should. It will be in History when it lands." });
          }
          if (alive.current) timer.current = setTimeout(tick, POLL_MS);
        } catch (e) {
          misses += 1;
          // The run goes on at the server: one missed check doesn't end it.
          const refused = e?.status >= 400 && e.status < 500;
          if (refused || misses >= POLL_MISSES) return set({ status: "failed", error: failure(e) });
          if (alive.current) timer.current = setTimeout(tick, POLL_MS);
        }
      };
      timer.current = setTimeout(tick, POLL_MS);
    },
    [campaignId, set],
  );

  /** Run it: `params` for a generated tool, nothing for a drawn one. Answers what an inline tool made. */
  const go = useCallback(
    async (params = {}) => {
      if (timer.current) clearTimeout(timer.current);
      set({ status: "busy", since: Date.now(), error: null });
      try {
        if (mode === "draw") {
          const drawn = await drawWorkbenchItem(campaignId, toolId, sessionId);
          if (!drawn?.item) return set({ status: "empty", output: null, runId: null });
          return set({ status: "done", output: drawn.item, runId: drawn.result_id ?? null });
        }
        const run = await generateWorkbenchTool(campaignId, toolId, params, sessionId);
        if (run.status === "ready") {
          set({ status: "done", output: run.output, runId: run.id });
          return run.output;
        }
        if (run.status === "failed") return set({ status: "failed", error: run.error || failure(null) });
        set({ runId: run.id });
        poll(run.id);
      } catch (e) {
        set({ status: "failed", error: failure(e) });
      }
    },
    [campaignId, sessionId, toolId, mode, poll, set],
  );

  /** Run one of the tools that need no AI (#1858): `make` answers a finished run. */
  const make = useCallback(
    async (ask) => {
      if (timer.current) clearTimeout(timer.current);
      set({ status: "busy", since: Date.now(), error: null });
      try {
        const run = await ask();
        set({ status: "done", output: run.output, runId: run.id });
      } catch (e) {
        set({ status: "failed", error: e?.message || "Wayside Table couldn’t make it. Try again." });
      }
    },
    [set],
  );

  /** Put a result in by hand (a reroll that changed one part of it). */
  const patch = useCallback((output) => set({ output }), [set]);

  return { ...state, go, make, patch };
}
