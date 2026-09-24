/**
 * After the session: the GM's Review tab, part one (SESS-4; the drawing's
 * `reviewDoc`; D27, D28, D31, D51, D95, D96; #730, lane 4).
 *
 * `/sessions/:id/review`, the GM's alone (a player is sent to Read). Under the
 * head and the Read | Review tabs:
 *
 * - **The saved corrections**, when there are any (D31): a banner at the top,
 *   with Rewrite the summary and Discard.
 * - **Still to do**: the checklist (D28), and the shelf the night left.
 * - **The recording**: its state, what the table said (D96), the one
 *   approval while approving will bin the audio (D95), who the recording
 *   heard and the full transcript.
 * - **The summary**: edit it, rewrite it, approve it or withdraw approval,
 *   and every version of it (D51).
 *
 * **The rest is the old page's, for now.** The events it was built from, who
 * was there and the highlights are the next page PR's; until it lands they
 * are the old `SessionDetail`'s own, drawn below in `only` mode — those three
 * sections and nothing else, under the headings (and ids) the Contents lists
 * — so a GM loses nothing on the way.
 *
 * **One approval** (D95): one button and one request, `POST /approve`,
 * placed where the session's state calls for it (`approvalPlace`), with one
 * question that names every consequence in its real numbers. A failure is
 * said where the button was, with nothing moved.
 *
 * **Leaving** (D22): an unsaved edit to the summary or the transcript — or a
 * correction the old events section is still holding — asks first. One guard
 * for the whole page, because the router consults only one.
 */

import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Busy, Icon, Section, useAsync, useLeaveGuard } from "../../ui/index.js";
import { clearApiCache } from "../../api/client.js";
import {
  approveSessionContent,
  discardPendingCorrections,
  fetchPendingCorrections,
  fetchSessionEventLog,
  fetchSpeakerStats,
  fetchSummaryRecomposeStatus,
  fetchSummaryVersions,
  recomposeFromSaved,
  recomposeSummary,
  unapproveSessionContent,
} from "../../api/sessions.js";
import { fetchSessionHighlights } from "../../api/highlights.js";
import { fetchShelf } from "../../api/shelf.js";
import { STILL_TO_DO, THE_RECORDING, THE_SUMMARY } from "../../vocabulary.js";
import { useMinute } from "../../utils/when.js";
import PendingBanner from "./PendingBanner.jsx";
import ReviewRecording from "./ReviewRecording.jsx";
import ReviewSummary from "./ReviewSummary.jsx";
import StillToDo from "./StillToDo.jsx";
import { POLL_MS } from "./ReadView.jsx";
import { approvalPlace, rewriteState } from "./review.js";
import { ApproveQuestion, DiscardQuestion, RewriteQuestion, WithdrawQuestion } from "./reviewForms.jsx";
import { usePoll } from "./usePoll.js";
import { stillWorking } from "./read.js";

/* The old page, for the three sections the next page PR draws. Its own chunk. */
const SessionDetail = lazy(() => import("../SessionDetail.jsx"));

/** How often a running rewrite is asked where it is — the old page's pace. */
export const RECOMPOSE_POLL_MS = 3000;
/** The old page's sections still drawn under Review, until the next page PR. */
export const LEGACY_SECTIONS = ["events", "who", "highlights"];

const LORE_RUNNING = new Set(["pending", "extracting", "matching"]);
const TABLE_ADMIN = "table_admin";

/**
 * A read that keeps its last good answer: a re-read after an action replaces
 * it when it lands, and a re-read that fails leaves what was there (no error
 * takes away what the page already shows). `status` is `done` once there is
 * an answer, `failed` only when there never was one.
 */
function useRead(fn, arg) {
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
  const value = kept.arg === arg ? kept.value : undefined;
  return {
    value,
    status: value !== undefined ? "done" : reader.failed ? "failed" : "busy",
    error: reader.error,
    load,
  };
}

export default function ReviewView({ session, members, me, head, lead, tabs, routed, data, onChanged }) {
  const id = session.id;
  const now = useMinute();

  const pending = useRead(fetchPendingCorrections, id);
  const versions = useRead(fetchSummaryVersions, id);
  const recompose = useRead(fetchSummaryRecomposeStatus, id);
  const log = useRead(fetchSessionEventLog, id);
  const shelf = useRead(fetchShelf, id);
  const highlights = useRead(fetchSessionHighlights, id);
  const speakers = useRead(fetchSpeakerStats, session.transcript ? id : null);

  // The old sections below are told to read again when something here
  // changed what they show (an approval publishes the highlights; a rewrite
  // is a new set of events).
  const [legacyKey, setLegacyKey] = useState(0);
  const bumpLegacy = () => setLegacyKey((k) => k + 1);

  const { load: loadPending } = pending;
  const { load: loadVersions } = versions;
  const { load: loadLog } = log;
  const { load: loadRecompose } = recompose;
  const { load: loadHighlights } = highlights;
  const { run: readAttendance } = data.attendance;

  /** Read the session, and everything here that follows from it, again. */
  const refresh = useCallback(async () => {
    const fresh = await onChanged();
    loadPending();
    loadVersions();
    loadLog();
    return fresh;
  }, [onChanged, loadPending, loadVersions, loadLog]);

  /** Something changed in the old sections: read what here depends on it. */
  const fromLegacy = useCallback(async () => {
    await refresh();
    loadRecompose();
    loadHighlights();
    readAttendance(id);
  }, [refresh, loadRecompose, loadHighlights, readAttendance, id]);

  // While the recording is worked on, or wiki updates are looked for, read the
  // session again now and then, so the checklist and the state line move.
  usePoll(
    stillWorking(session) || LORE_RUNNING.has(session.lore_generation_status),
    onChanged,
    POLL_MS,
  );

  /* ── What the page asks ────────────────────────────────────────────── */
  // "approve" | "withdraw" | "rewrite" | "discard"
  const [asking, setAsking] = useState(null);

  /* ── Unsaved edits (D22) ───────────────────────────────────────────── */
  const [summaryDraft, setSummaryDraft] = useState(null);
  const [transcriptDraft, setTranscriptDraft] = useState(null);
  const [legacyUnsaved, setLegacyUnsaved] = useState(null);
  const unsaved = [
    summaryDraft != null && summaryDraft !== (session.summary ?? "") && "the summary",
    transcriptDraft != null && transcriptDraft !== (session.transcript ?? "") && "the transcript",
    legacyUnsaved,
  ].filter(Boolean);
  useLeaveGuard(unsaved.length > 0, unsaved.length === 1 ? unsaved[0] : undefined);

  /* ── A rewrite ─────────────────────────────────────────────────────── */
  const set = pending.value;
  const pendingCount = set?.corrections?.length ?? 0;
  const useSaved = pendingCount > 0 && !set?.stale;
  const mine = (set?.corrections ?? []).every((c) => !c.created_by || c.created_by.id === me);
  const state = rewriteState(recompose.value);
  const events = (log.value?.events ?? []).filter(
    (e) => e.kind !== TABLE_ADMIN && e.gm_action !== "struck",
  ).length;
  // A rewrite that finished while this page watched it, and how many saved
  // corrections it applied — said once, and gone on the next visit.
  const [doneHere, setDoneHere] = useState(null);
  const applying = useRef(0);

  usePoll(
    state === "running",
    async () => {
      const next = await recompose.load();
      if (next?.status !== "done") return;
      // The summary changed on the server, not through a request of ours, so
      // nothing has cleared what the client remembers of it.
      clearApiCache();
      const applied = applying.current;
      applying.current = 0;
      setDoneHere({ corrected: applied > 0, applied });
      await refresh();
      bumpLegacy();
    },
    RECOMPOSE_POLL_MS,
  );

  const start = useAsync(async (saved) => {
    const runId = saved ? set?.base_run_id : log.value?.run_id;
    if (!runId) throw new Error("There are no events to rewrite from.");
    if (saved) await recomposeFromSaved(id, runId);
    else await recomposeSummary(id, runId, []);
    applying.current = saved ? pendingCount : 0;
    setDoneHere(null);
    setAsking(null);
    await recompose.load();
    bumpLegacy();
    return true;
  });

  const rewrite = {
    state,
    recompose: recompose.value,
    events,
    doneHere: state === "done" ? doneHere : null,
    busy: start.busy,
    ask: () => {
      start.reset();
      setAsking("rewrite");
    },
    again: () => start.run(useSaved),
    startFailed: start.failed && asking !== "rewrite",
    startError: start.error,
    why:
      !useSaved && log.status === "done" && !log.value?.run_id
        ? "There are no events to rewrite from."
        : undefined,
  };

  /* ── One approval (D95) ────────────────────────────────────────────── */
  const drafts = (highlights.value ?? []).filter((h) => !h.approved).length;
  const approving = useAsync(async () => {
    try {
      await approveSessionContent(id);
    } catch (e) {
      // Approved already — by another GM, or another tab. Nothing failed; the
      // page only has to catch up.
      if (e?.status !== 409) throw e;
    }
    await refresh();
    highlights.load();
    bumpLegacy();
    return true;
  });
  const approve = {
    place: approvalPlace(session),
    busy: approving.busy,
    failed: approving.failed,
    why:
      state === "running"
        ? "Not while the summary is being rewritten."
        : !(session.summary ?? "").trim()
          ? "There is no summary to approve yet."
          : summaryDraft != null
            ? "Save or cancel your edit to the summary first."
            : undefined,
    ask: () => setAsking("approve"),
    retry: approving.retry,
  };

  const withdraw = useAsync(async () => {
    await unapproveSessionContent(id);
    setAsking(null);
    await refresh();
    highlights.load();
    bumpLegacy();
    return true;
  });

  const discard = useAsync(async () => {
    await discardPendingCorrections(id);
    setAsking(null);
    await pending.load();
    return true;
  });

  return (
    <>
      {head(lead)}
      {tabs}

      <PendingBanner
        pending={pending}
        me={me}
        now={now}
        // Corrections are made in the events, which the next page PR draws;
        // until then every set here was found on arrival.
        fresh={false}
        applied={doneHere?.applied && state === "done" ? doneHere.applied : 0}
        onRewrite={rewrite.ask}
        onDiscard={() => {
          discard.reset();
          setAsking("discard");
        }}
      />

      <Section first id="todo" title={<><Icon name="prep" /> {STILL_TO_DO}</>}>
        <StillToDo session={session} shelf={shelf.value} routed={routed} onChanged={onChanged} />
      </Section>

      <Section id="recording" title={<><Icon name="record" /> {THE_RECORDING}</>}>
        <ReviewRecording
          session={session}
          members={members}
          speakers={speakers}
          approve={approve}
          transcriptDraft={transcriptDraft}
          setTranscriptDraft={setTranscriptDraft}
          onChanged={refresh}
        />
      </Section>

      <Section id="summary" title={<><Icon name="recap" /> {THE_SUMMARY}</>}>
        <ReviewSummary
          session={session}
          me={me}
          draft={summaryDraft}
          setDraft={setSummaryDraft}
          approve={approve}
          rewrite={rewrite}
          versions={versions}
          onChanged={async () => {
            const fresh = await refresh();
            bumpLegacy();
            return fresh;
          }}
          onPutBack={async () => {
            await refresh();
            bumpLegacy();
          }}
          onWithdraw={() => {
            withdraw.reset();
            setAsking("withdraw");
          }}
        />
      </Section>

      <Suspense fallback={<Busy>Loading the rest of the review…</Busy>}>
        <SessionDetail
          only={LEGACY_SECTIONS}
          refreshKey={legacyKey}
          onChanged={fromLegacy}
          onUnsaved={setLegacyUnsaved}
        />
      </Suspense>

      {asking === "approve" && (
        <ApproveQuestion
          open
          session={session}
          drafts={drafts}
          busy={approving.busy}
          onKeep={() => setAsking(null)}
          onApprove={() => {
            // The question closes; what happens next is said where the
            // button was — done, or "did not go through" with Try again.
            setAsking(null);
            approving.run();
          }}
        />
      )}
      {asking === "withdraw" && (
        <WithdrawQuestion
          open
          busy={withdraw.busy}
          error={withdraw.failed ? withdraw.error : null}
          onKeep={() => setAsking(null)}
          onWithdraw={() => withdraw.run()}
        />
      )}
      {asking === "rewrite" && (
        <RewriteQuestion
          open
          session={session}
          count={useSaved ? pendingCount : 0}
          mine={mine}
          busy={start.busy}
          error={start.failed ? start.error : null}
          onKeep={() => {
            start.reset();
            setAsking(null);
          }}
          onRewrite={() => start.run(useSaved)}
        />
      )}
      {asking === "discard" && (
        <DiscardQuestion
          open
          count={pendingCount}
          busy={discard.busy}
          error={discard.failed ? discard.error : null}
          onKeep={() => setAsking(null)}
          onDiscard={() => discard.run()}
        />
      )}
    </>
  );
}
