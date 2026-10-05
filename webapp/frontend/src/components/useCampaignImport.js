/**
 * An import, from the upload to its answer (#1054, D281).
 *
 * The server takes the file and answers at once with a job; its worker reads
 * the file in the background. This is the state both import forms draw
 * (`pages/NewCampaign.jsx`, `pages/admin/AdminImport.jsx`):
 *
 *   idle → sending → waiting → reading → done | failed
 *
 * `sending` is the upload itself. `waiting` is the file on the server with
 * the worker not yet on it, and `reading` the worker on it: both are the
 * job's own states (`waiting`, `working`), asked for every two seconds. The
 * asking stops while the tab is hidden and starts again when it is shown, and
 * stops for good when the form goes away; the import does not.
 *
 * **Coming back.** The form asks for the person's latest import when it
 * opens. One still under way is picked up where it is. One that ended while
 * they were away is shown once: the answer is the only place that says which
 * files and sheets did not come over. "Once" is this browser's to remember
 * (`localStorage`), so a form opened a second time starts clean; the server
 * stops offering an ended import after a day in any case.
 *
 * `done` hands back exactly what the import answered before #1054, and
 * `failed` an error of the same shape a refused request gives (`status`,
 * `body.detail`), so the banners that drew them are unchanged.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { announceApiWrite } from "../api/client.js";
import { fetchImportJob, fetchLatestImportJob, importCampaign } from "../api/campaigns.js";

/** How often a job under way is asked after. */
export const IMPORT_POLL_MS = 2000;

const SEEN_KEY = "qb.import.seen";

function seen(jobId) {
  try {
    return localStorage.getItem(SEEN_KEY) === jobId;
  } catch {
    return false;
  }
}

function markSeen(jobId) {
  try {
    localStorage.setItem(SEEN_KEY, jobId);
  } catch {
    // No storage: the same answer may be shown again on the way back in.
  }
}

const ended = (job) => job?.status === "done" || job?.status === "failed";

/** A failed job as the error a refused request would have been. */
function jobError(job) {
  const error = new Error(job.detail ?? "Import failed");
  error.status = job.status_code ?? 500;
  error.body = { detail: job.detail };
  // The sentence is the server's own, written for the person importing,
  // whatever the status: `ImportFailedBanner` shows it.
  error.fromJob = true;
  return error;
}

/** What a job means for the form. */
function fromJob(job) {
  if (job.status === "done") return { phase: "done", jobId: null, result: job.result, error: null };
  if (job.status === "failed") return { phase: "failed", jobId: null, result: null, error: jobError(job) };
  return {
    phase: job.status === "working" ? "reading" : "waiting",
    jobId: job.id,
    result: null,
    error: null,
  };
}

const IDLE = { phase: "idle", jobId: null, result: null, error: null };

export function useCampaignImport() {
  const [state, setState] = useState(IDLE);
  // Whether the import on screen was found on the way in, not started here.
  const [found, setFound] = useState(false);
  const live = useRef(true);
  // The phase as of the last change, for the answers that arrive later and
  // must not write over something newer.
  const phaseNow = useRef("idle");
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);

  const show = useCallback((next) => {
    phaseNow.current = next.phase;
    setState(next);
  }, []);

  const settle = useCallback(
    (job) => {
      if (ended(job)) {
        markSeen(job.id);
        // The new campaign is in the list now, not when the upload was taken:
        // tell the readers of the list (the shell's Contents).
        if (job.status === "done") announceApiWrite("POST", "/api/campaigns/import");
      }
      show(fromJob(job));
    },
    [show],
  );

  /* Coming back: is there an import of mine to show? */
  useEffect(() => {
    let asked = true;
    fetchLatestImportJob()
      .then((job) => {
        if (!asked || !job) return;
        if (ended(job) && seen(job.id)) return;
        if (phaseNow.current !== "idle") return; // one was started meanwhile
        setFound(true);
        settle(job);
      })
      .catch(() => {
        // Not being able to ask is not an import failing: the form is clean.
      });
    return () => {
      asked = false;
    };
  }, [settle]);

  /* Follow a job under way. */
  const { jobId } = state;
  useEffect(() => {
    if (!jobId) return undefined;
    let stopped = false;
    let timer = null;
    let asking = false;

    const later = (ms) => {
      clearTimeout(timer);
      timer = setTimeout(ask, ms);
    };

    async function ask() {
      timer = null;
      if (stopped || asking || document.visibilityState === "hidden") return;
      asking = true;
      let job = null;
      let gone = false;
      try {
        job = await fetchImportJob(jobId);
      } catch (error) {
        // A job that is no longer there has no answer to wait for. Anything
        // else (the network, a restart) is asked again.
        gone = error?.status === 404;
      }
      asking = false;
      if (stopped) return;
      if (gone) {
        show({
          phase: "failed",
          jobId: null,
          result: null,
          error: Object.assign(new Error("Import failed"), { status: 500, body: null }),
        });
        return;
      }
      if (job) settle(job);
      if (!job || !ended(job)) later(IMPORT_POLL_MS);
    }

    const onVisibility = () => {
      if (document.visibilityState === "hidden") clearTimeout(timer);
      else later(0);
    };
    document.addEventListener("visibilitychange", onVisibility);
    later(IMPORT_POLL_MS);
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [jobId, settle, show]);

  const run = useCallback(
    async (file) => {
      setFound(false);
      show({ phase: "sending", jobId: null, result: null, error: null });
      try {
        const job = await importCampaign(file);
        if (live.current) settle(job);
      } catch (error) {
        if (live.current) show({ phase: "failed", jobId: null, result: null, error });
      }
    },
    [settle, show],
  );

  const { phase } = state;
  return {
    phase,
    /** The upload is on its way: the button is busy. */
    sending: phase === "sending",
    /** The file is on the server and not yet answered for. */
    underWay: phase === "waiting" || phase === "reading",
    busy: phase === "sending" || phase === "waiting" || phase === "reading",
    imported: phase === "done" ? state.result : null,
    failed: phase === "failed",
    error: state.error,
    found,
    run,
  };
}
