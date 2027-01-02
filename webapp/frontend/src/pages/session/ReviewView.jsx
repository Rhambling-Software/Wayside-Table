/**
 * After the session: the GM's Review tab (SESS-4; the drawing's `reviewDoc`;
 * D22, D27, D28, D31, D51, D95, D96, D104; #730, lane 4).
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
 * - **The events it was built from**: each one struck, reworded, moved in or
 *   out of the story or emphasised — saved as it is made (D31), for the next
 *   rewrite to apply — and where in the transcript it came from (D104).
 * - **Who was there**: from the recording or by hand, and who played whom.
 * - **Highlights**: added, edited and deleted before approval publishes them.
 *
 * **One approval** (D95): one button and one request, `POST /approve`,
 * placed where the session's state calls for it (`approvalPlace`), with one
 * question that names every consequence in its real numbers. A failure is
 * said where the button was, with nothing moved.
 *
 * **Leaving** (D22): an unsaved edit to the summary or the transcript, or a
 * rewording of an event still being typed, asks first. One guard for the
 * whole page, because the router consults only one. A correction itself needs
 * none: it is saved when it is made.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Icon, Section, useAsync, useLeaveGuard } from "../../ui/index.js";
import { clearApiCache } from "../../api/client.js";
import {
  approveSessionContent,
  discardPendingCorrections,
  fetchAttendance,
  fetchLatestSummarisationRun,
  fetchPendingCorrections,
  fetchSessionEventLog,
  fetchSpeakerStats,
  fetchNewSummary,
  fetchSummaryRecomposeStatus,
  summarizeAgain,
  fetchSummaryVersions,
  fetchTranscriptVersions,
  fetchProcessAgain,
  recomposeFromSaved,
  recomposeSummary,
  savePendingCorrections,
  unapproveSessionContent,
} from "../../api/sessions.js";
import { fetchSessionFeedback } from "../../api/feedback.js";
import { fetchSessionHighlights } from "../../api/highlights.js";
import { fetchShelf } from "../../api/shelf.js";
import {
  HIGHLIGHTS,
  STARS_AND_WISHES,
  STILL_TO_DO,
  THE_EVENTS,
  THE_RECORDING,
  THE_SUMMARY,
  WHO_WAS_THERE,
} from "../../vocabulary.js";
import { reasonText, useCampaignAi } from "../../hooks/useCampaignAi.js";
import { useMinute } from "../../utils/when.js";
import PlayTimeline from "./PlayTimeline.jsx";
import PendingBanner from "./PendingBanner.jsx";
import ReviewEvents from "./ReviewEvents.jsx";
import ReviewFeedback from "./ReviewFeedback.jsx";
import ReviewHighlights from "./ReviewHighlights.jsx";
import ReviewRecording from "./ReviewRecording.jsx";
import ReviewStory from "./ReviewStory.jsx";
import ReviewSummary from "./ReviewSummary.jsx";
import ReviewWho from "./ReviewWho.jsx";
import AiNeeds from "../../components/AiNeeds.jsx";
import StillToDo from "./StillToDo.jsx";
import { POLL_MS, leadFor } from "./ReadView.jsx";
import { approvalPlace, reviewSections, rewriteState } from "./review.js";
import {
  ApproveQuestion,
  DiscardQuestion,
  RewriteQuestion,
  SummarizeAgainQuestion,
  WithdrawQuestion,
} from "./reviewForms.jsx";
import { usePoll } from "./usePoll.js";
import { useRead } from "./useRead.js";
import { stillWorking } from "./read.js";

/** How often a running rewrite is asked where it is — the old page's pace. */
export const RECOMPOSE_POLL_MS = 3000;

const LORE_RUNNING = new Set(["pending", "extracting", "matching"]);
const TABLE_ADMIN = "table_admin";

export default function ReviewView({ session, members, me, head, tabs, routed, onChanged }) {
  const id = session.id;
  const now = useMinute();

  const ai = useCampaignAi(session.campaign_id);
  const pending = useRead(fetchPendingCorrections, id);
  const versions = useRead(fetchSummaryVersions, id);
  // The transcript's last five (#1491), and whether Process again is open. A
  // binned transcript's versions are not read, as its text is not.
  const transcriptVersions = useRead(
    fetchTranscriptVersions,
    session.transcript && !session.transcript_trashed_at ? id : null,
  );
  const processAgain = useRead(fetchProcessAgain, session.audio_processing_status ? id : null);
  const newSummary = useRead(fetchNewSummary, session.summary ? id : null);
  const recompose = useRead(fetchSummaryRecomposeStatus, id);
  const log = useRead(fetchSessionEventLog, id);
  // The run behind the summary, for the events that did not check out. A
  // session summarised before runs were kept has none (a 404), which is "no
  // record", never an error on the page.
  const run = useRead(fetchLatestSummarisationRun, session.summary ? id : null);
  const shelf = useRead(fetchShelf, id);
  const highlights = useRead(fetchSessionHighlights, id);
  const attendance = useRead(fetchAttendance, id);
  const feedback = useRead(fetchSessionFeedback, id);
  const speakers = useRead(fetchSpeakerStats, session.transcript ? id : null);

  const { load: loadPending } = pending;
  const { load: loadVersions } = versions;
  const { load: loadTranscriptVersions } = transcriptVersions;
  const { load: loadProcessAgain } = processAgain;
  const { load: loadNewSummary } = newSummary;
  const { load: loadLog } = log;
  const { load: loadRun } = run;

  // The poll reads only the session: when what Process again and the
  // transcript's versions follow from changes under it (a run finishing, an
  // approval, the bin), read them again too. Not on the first render, which
  // useRead has already read.
  const followed = [
    session.audio_processing_status,
    session.content_approved_at,
    session.transcript_trashed_at,
    session.transcript_updated_at,
  ].join("|");
  const lastFollowed = useRef(followed);
  useEffect(() => {
    if (lastFollowed.current === followed) return;
    lastFollowed.current = followed;
    loadProcessAgain();
    loadNewSummary();
    loadTranscriptVersions();
  }, [followed, loadProcessAgain, loadNewSummary, loadTranscriptVersions]);

  /** Read the session, and everything here that follows from it, again. */
  const refresh = useCallback(async () => {
    const fresh = await onChanged();
    loadPending();
    loadVersions();
    loadTranscriptVersions();
    loadProcessAgain();
    loadNewSummary();
    loadLog();
    loadRun();
    return fresh;
  }, [
    onChanged,
    loadPending,
    loadVersions,
    loadTranscriptVersions,
    loadProcessAgain,
    loadNewSummary,
    loadLog,
    loadRun,
  ]);

  // While the recording is worked on, or wiki updates are looked for, read the
  // session again now and then, so the checklist and the state line move.
  usePoll(
    stillWorking(session) || LORE_RUNNING.has(session.lore_generation_status),
    onChanged,
    POLL_MS,
  );

  /* ── What the page asks ────────────────────────────────────────────── */
  // "approve" | "withdraw" | "rewrite" | "summarize" | "discard"
  const [asking, setAsking] = useState(null);

  /* ── Unsaved edits (D22) ───────────────────────────────────────────── */
  const [summaryDraft, setSummaryDraft] = useState(null);
  const [transcriptDraft, setTranscriptDraft] = useState(null);
  const [rewording, setRewording] = useState(null);
  const unsaved = [
    summaryDraft != null && summaryDraft !== (session.summary ?? "") && "the summary",
    transcriptDraft != null && transcriptDraft !== (session.transcript ?? "") && "the transcript",
    rewording,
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
      // The saved corrections are spent, and the events are the new run's.
      await refresh();
      highlights.load();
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
    // With AI features off, the summary can only be edited by hand (#1857).
    off: !ai.on,
    why: ai.writing
      ? reasonText(ai.writing)
      : !useSaved && log.status === "done" && !log.value?.run_id
        ? "There are no events to rewrite from."
        : undefined,
  };

  /* ── Summarize the transcript again (#1868) ─────────────────────────── */
  const summarizing = useAsync(async () => {
    try {
      await summarizeAgain(id);
    } catch (e) {
      // Refused: what it was refused for is read again.
      if (e?.status === 409) await refresh();
      throw e;
    }
    setDoneHere(null);
    setAsking(null);
    await refresh();
    return true;
  });
  const summarize = {
    offered: ai.on && Boolean(newSummary.value?.allowed) && state !== "running",
    // An approved session is finished: nothing is said about it.
    edited: ai.on && Boolean(newSummary.value?.transcript_edited) && !session.content_approved_at,
    reason: newSummary.value?.reason,
    busy: summarizing.busy,
    why: (ai.recording ?? ai.writing)
      ? reasonText(ai.recording ?? ai.writing)
      : transcriptDraft != null
        ? "Save or cancel your edit to the transcript first."
        : summaryDraft != null
          ? "Save or cancel your edit to the summary first."
          : undefined,
    ask: () => {
      summarizing.reset();
      setAsking("summarize");
    },
  };

  /* ── Correcting the events (D31) ───────────────────────────────────── */
  // Saved one at a time, in the order they were made: each answer is the
  // whole set, so two in flight at once could land out of order and the
  // older would overwrite the newer.
  const saving = useRef(Promise.resolve());
  const [madeHere, setMadeHere] = useState(false);
  const { set: setPending, load: reloadPending } = pending;
  const { load: loadRecompose } = recompose;
  const saveCorrections = useCallback(
    (beatId, items) => {
      const job = saving.current.then(() => savePendingCorrections(id, beatId, items));
      saving.current = job.catch(() => {});
      return job.then(
        (next) => {
          setPending(next);
          setMadeHere(true);
          return next;
        },
        (e) => {
          // A rewrite started, or the set went stale, somewhere else: read it
          // again, so the banner says which.
          if (e?.status === 409) {
            reloadPending();
            loadRecompose();
          }
          throw e;
        },
      );
    },
    [id, setPending, reloadPending, loadRecompose],
  );
  const blocked = state === "running" ? "running" : set?.stale ? "stale" : null;

  // An event's citation opens the transcript at its line (D104).
  const [jump, setJump] = useState(null);
  const canCiteTranscript = Boolean((session.transcript ?? "").trim());
  const cite = useCallback((t) => setJump((j) => ({ t, n: (j?.n ?? 0) + 1 })), []);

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
    return true;
  });

  const discard = useAsync(async () => {
    await discardPendingCorrections(id);
    setAsking(null);
    setMadeHere(false);
    await pending.load();
    return true;
  });

  const lead = leadFor(session, members, {
    attendance: { status: attendance.status, result: attendance.value },
  });

  const drawn = new Set(reviewSections(session, { ai: ai.on }).map((s) => s.id));

  return (
    <>
      {head(lead)}
      {tabs}

      {/* Once for the whole page; a button far below it says why again. */}
      <AiNeeds reason={ai.recording ?? ai.writing} />

      <PendingBanner
        pending={pending}
        me={me}
        now={now}
        fresh={madeHere}
        applied={doneHere?.applied && state === "done" ? doneHere.applied : 0}
        onRewrite={ai.on ? rewrite.ask : null}
        why={ai.writing ? reasonText(ai.writing) : undefined}
        onDiscard={() => {
          discard.reset();
          setAsking("discard");
        }}
      />

      <ReviewStory session={session} onSaved={onChanged} />

      <Section first id="todo" title={<><Icon name="prep" /> {STILL_TO_DO}</>}>
        <StillToDo session={session} shelf={shelf.value} routed={routed} onChanged={onChanged} />
      </Section>

      {drawn.has("recording") && (
      <Section id="recording" title={<><Icon name="record" /> {THE_RECORDING}</>}>
        <ReviewRecording
          session={session}
          members={members}
          me={me}
          speakers={speakers}
          ai={ai}
          approve={approve}
          processAgain={processAgain}
          summarize={summarize}
          losses={run.value?.transcription_losses}
          transcriptVersions={transcriptVersions}
          transcriptDraft={transcriptDraft}
          setTranscriptDraft={setTranscriptDraft}
          jump={jump}
          onChanged={refresh}
        />
      </Section>
      )}

      <PlayTimeline sessionId={id} onJump={canCiteTranscript ? cite : undefined} />

      <Section id="summary" title={<><Icon name="recap" /> {THE_SUMMARY}</>}>
        <ReviewSummary
          session={session}
          me={me}
          draft={summaryDraft}
          setDraft={setSummaryDraft}
          approve={approve}
          rewrite={rewrite}
          summarize={summarize}
          versions={versions}
          run={run.value}
          onChanged={refresh}
          onPutBack={refresh}
          onWithdraw={() => {
            withdraw.reset();
            setAsking("withdraw");
          }}
        />
      </Section>

      {drawn.has("events") && (
      <Section id="events" title={<><Icon name="events" /> {THE_EVENTS}</>}>
        <ReviewEvents
          sessionId={id}
          log={log}
          run={run}
          pending={pending}
          blocked={blocked}
          canCite={Boolean((session.transcript ?? "").trim())}
          onCite={cite}
          onSave={saveCorrections}
          onUnsaved={setRewording}
        />
      </Section>
      )}

      <Section id="who" title={<><Icon name="attendance" /> {WHO_WAS_THERE}</>}>
        <ReviewWho session={session} members={members} attendance={attendance} speakers={speakers} />
      </Section>

      <Section id="highlights" title={<><Icon name="highlights" /> {HIGHLIGHTS}</>}>
        <ReviewHighlights session={session} members={members} read={highlights} />
      </Section>

      <Section id="feedback" title={<><Icon name="recap" /> {STARS_AND_WISHES}</>}>
        <ReviewFeedback read={feedback} />
      </Section>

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
      {asking === "summarize" && (
        <SummarizeAgainQuestion
          open
          busy={summarizing.busy}
          error={summarizing.failed ? summarizing.error : null}
          onKeep={() => setAsking(null)}
          onGo={() => summarizing.run()}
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
