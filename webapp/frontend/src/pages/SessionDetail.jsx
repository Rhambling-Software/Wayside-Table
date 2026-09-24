/**
 * SessionDetail — detail page for a single game session.
 *
 * **Since lane 4's second page PR (#730) it draws only a played session**:
 * every other status is `pages/session/`'s. The vote's grid and "Are you
 * in?" left with them, and much of what is below — the slate, the
 * reschedule — is no longer reachable here; it goes with the page when the
 * Read and Review tabs replace it.
 *
 * GMs see additional controls:
 *   - Confirm tentative sessions (no slot selection needed)
 *   - Confirm vote-mode sessions by clicking "Confirm this slot" on the winner
 *   - Cancel any session that hasn't completed (proposed, confirmed, or in progress)
 *   - Reschedule a confirmed session directly, or reopen it for a fresh vote
 *   - Add/edit post-session notes
 *   - Start and stop the live recording, and watch what the bot is capturing
 *     (RecordingPanel, #386 — formerly a separate "Recording Dashboard" page)
 *
 * Data is loaded sequentially: session first, then members + votes in parallel
 * (because the member list requires the campaign_id from the session).
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useAuth } from "../hooks/useAuth.jsx";
import { useUnsavedChangesPrompt } from "../hooks/useUnsavedChangesWarning.jsx";
import { fetchCampaign, fetchMembers } from "../api/campaigns.js";
import { formatSessionTime, zonedNaiveToUtcIso } from "../utils/datetime.js";
import { whenText } from "../utils/when.js";
import {
  addTimeslot,
  applyAttendanceProposals,
  approveSessionContent,
  cancelSession,
  completeSession,
  confirmSession,
  dismissAttendanceProposals,
  fetchAttendance,
  fetchAttendanceProposals,
  fetchLatestSummarisationRun,
  fetchMyNotes,
  fetchSession,
  fetchSessionEventLog,
  fetchSummaryRecomposeStatus,
  fetchVotes,
  generateLoreProposals,
  recomposeSummary,
  removeTimeslot,
  reopenForVoting,
  restorePreviousSummary,
  retryAudio,
  setAttendance as apiSetAttendance,
  unapproveSessionContent,
  updateSession,
  upsertMyNote,
} from "../api/sessions.js";
import { fetchSessionGold, fetchSessionLoot, fetchSessionXp } from "../api/loot.js";
import DateTimePicker from "../components/DateTimePicker.jsx";
import InlineError from "../components/InlineError.jsx";
import { SeriesUnderTitle } from "../components/SeriesManager.jsx";
import ColdOpenPanel from "../components/ColdOpenPanel.jsx";
import PostSessionChecklist from "../components/PostSessionChecklist.jsx";
import ProcessingQueueNote from "../components/ProcessingQueueNote.jsx";
import RecordingPanel from "../components/RecordingPanel.jsx";
import ElapsedTimer, { AUDIO_PIPELINE_HINT } from "../components/ElapsedTimer.jsx";
import SessionHighlights from "../components/SessionHighlights.jsx";
import TitleSuggestions from "../components/TitleSuggestions.jsx";
import { useDeclareCampaign } from "../components/CampaignContext.jsx";
import { HIGHLIGHTS, HOME, THE_EVENTS, WHO_WAS_THERE } from "../vocabulary.js";
import { Banner, Busy, Button, Icon, Modal, Section, Textarea, useAsync } from "../ui/index.js";

const MODE_LABELS = { vote: "Vote", direct: "Direct", tentative: "Tentative" };
const STATUS_CLASSES = {
  proposed:  "bg-blue-100 text-blue-800 dark:bg-blue-900/50 dark:text-blue-300",
  confirmed: "bg-green-100 text-green-800 dark:bg-green-900/50 dark:text-green-300",
  completed: "bg-gray-800 text-gray-400",
  cancelled: "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-400",
};

/** Session/slot time in the campaign zone, with an explicit zone label. */
function fmt(iso, timeZone) {
  return formatSessionTime(iso, timeZone);
}

/** Format an ISO erasure timestamp for display (#118). */
function fmtErasedAt(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleString(undefined, {
    year: "numeric", month: "short", day: "numeric",
  });
}

/** Format a Date as YYYYMMDDTHHMMSSZ for Google Calendar URLs. */
function fmtGcal(date) {
  return date.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
}

function googleCalendarUrl(session) {
  const start = new Date(session.confirmed_time);
  const end = new Date(start.getTime() + 4 * 60 * 60 * 1000); // +4h default
  const params = new URLSearchParams({
    action: "TEMPLATE",
    text: session.title || "Game Session",
    dates: `${fmtGcal(start)}/${fmtGcal(end)}`,
    details: session.description || "",
  });
  return `https://calendar.google.com/calendar/render?${params.toString()}`;
}

const AUDIO_STATUS_LABELS = {
  processing: { label: "Processing…", cls: "bg-yellow-100 text-yellow-800 dark:bg-yellow-900/50 dark:text-yellow-300" },
  ready:      { label: "Ready for review", cls: "bg-blue-100 text-blue-800 dark:bg-blue-900/50 dark:text-blue-300" },
  failed:     { label: "Processing failed", cls: "bg-red-100 text-red-800 dark:bg-red-900/50 dark:text-red-300" },
  trashed:    { label: "Approved (in trash)", cls: "bg-gray-800 text-gray-400" },
  approved:   { label: "Approved", cls: "bg-green-100 text-green-800 dark:bg-green-900/50 dark:text-green-300" },
};

const LORE_STATUS_LABELS = {
  pending:    { label: "Looking for wiki updates…",     cls: "bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-300" },
  extracting: { label: "Reading the transcript…",       cls: "bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-300" },
  matching:   { label: "Matching against the wiki…",    cls: "bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-300" },
  ready:      { label: "Suggested wiki updates ready",  cls: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/50 dark:text-emerald-300" },
  failed:     { label: "Wiki suggestions failed",       cls: "bg-red-100 text-red-800 dark:bg-red-900/50 dark:text-red-300" },
};

const LORE_STATUS_IN_PROGRESS = new Set(["pending", "extracting", "matching"]);

// Mirrors LORE_GENERATION_STALE_AFTER in routers/sessions.py. The backend is
// the authority — it 409s a run it still considers live — so a drift between
// the two costs a rejected click with a clear message, never a duplicate run.
const LORE_STALE_AFTER_MS = 30 * 60 * 1000;

// The event-log kind for what is not part of the story: the table running the
// game (#596), or talk that is not about the game at all (#603) —
// `beat_service.TABLE_ADMIN` on the backend. The only kind the log treats
// differently; every other kind, known or not, is an ordinary row.
const TABLE_ADMIN_KIND = "table_admin";

// A GM's corrections to the events behind a summary (#424). The regenerate is
// one compose call, not a pipeline, so a few seconds between polls is plenty.
const RECOMPOSE_POLL_MS = 3000;
// MAX_REWRITE_CHARS in schemas/session_beat.py — the backend refuses longer.
const REWRITE_MAX_CHARS = 500;
const STRUCK = "struck";
const REWRITTEN = "rewritten";
// The per-event actions: present, reachable, and out of the way of reading.
const QUIET_ACTION =
  "text-xs text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 hover:underline underline-offset-2 transition";
// The tag a pending correction puts on its row until the regenerate (#424, #607).
const PENDING_TAG =
  "ml-1.5 rounded bg-blue-100 dark:bg-blue-900/40 px-1 py-0.5 text-[10px] uppercase tracking-wide text-blue-700 dark:text-blue-300";
// `beat_service.STORY_KINDS` on the backend: every kind but table_admin. What a
// table note can be marked as when it turns out to be part of the story (#607).
const STORY_KINDS = ["combat", "decision", "reveal", "travel", "social", "other"];
const DEFAULT_STORY_KIND = "other";

/** True when a lore run is in flight but has shown no sign of life in a while.
 *
 * The re-run action used to be hidden for every in-progress state, so a run
 * killed mid-flight left the session unreachable from the GM's chair (#416).
 * A null stamp means "no progress reported since the column existed" and is
 * read as still-running, matching the backend's guard.
 */
function loreRunHasStalled(session) {
  if (!LORE_STATUS_IN_PROGRESS.has(session?.lore_generation_status)) return false;
  const progress = session?.lore_generation_progress_at;
  if (!progress) return false;
  return Date.now() - new Date(progress).getTime() > LORE_STALE_AFTER_MS;
}

/**
 * D22's guard, as a component of its own so the section can leave it out:
 * inside the Review tab (`only`) the tab owns the page's one guard — the
 * router consults only one — and this section hands its unsaved work up to
 * it instead.
 */
function LegacyLeaveGuard({ unsaved }) {
  useUnsavedChangesPrompt(unsaved.length > 0, unsaved.length === 1 ? unsaved[0] : undefined);
  return null;
}

/**
 * `part="events"` (#730): only the events the summary was built from, open,
 * with their corrections and the regenerate that applies them — what the
 * Review tab does not draw yet. The rest of this section (the state, the
 * approval, the summary, the transcript) is the Review tab's own there.
 */
function AudioStatusSection({ session, isGm, onAction, part = null, refreshKey = 0, onUnsaved, onRecompose }) {
  const eventsOnly = part === "events";
  const [transcriptOpen, setTranscriptOpen] = useState(false);
  const [busy, setBusy] = useState(null); // "approve" | "unapprove" | "retry" | "lore" | "save"
  const [actionError, setActionError] = useState(null);
  const [editingSummary, setEditingSummary] = useState(false);
  const [summaryDraft, setSummaryDraft] = useState("");
  const [editingTranscript, setEditingTranscript] = useState(false);
  const [transcriptDraft, setTranscriptDraft] = useState("");
  const [fetchedRun, setFetchedRun] = useState(null);
  const [eventLog, setEventLog] = useState(null);
  const [logOpen, setLogOpen] = useState(false);
  const [adminOpen, setAdminOpen] = useState(false);
  // Corrections held on this screen until the GM regenerates (#424, #607),
  // keyed by beat id, one key per kind of correction: `{ strike: true }` on its
  // own (a strike excludes the rest), or any of `rewrite` (the corrected text),
  // `relabel` (the new kind) and `emphasis` (true to emphasise, false to take
  // off an emphasis the run already has). Client-side on purpose: nothing is
  // written until a new summary is asked for, and a regenerate that fails
  // leaves them here to try again.
  const [corrections, setCorrections] = useState({});
  // The event whose story-kind picker is open (#607), and the kind chosen in it.
  const [relabelling, setRelabelling] = useState(null);
  const [relabelKind, setRelabelKind] = useState(DEFAULT_STORY_KIND);
  const storyPickerRef = useRef(null);
  const [editingBeat, setEditingBeat] = useState(null);
  const [editText, setEditText] = useState("");
  const [recompose, setRecompose] = useState(null);
  // Bumped when a regenerate or a restore finishes, so the run and the log are
  // read again even if the new summary happens to read the same as the old.
  const [logVersion, setLogVersion] = useState(0);
  // Provenance is only ever shown to a GM looking at a summary, so with either
  // of those untrue there is nothing to show — a fact about the session on
  // screen rather than a value the fetch has to go back and clear (#182).
  const summaryRun = isGm && session.summary ? fetchedRun : null;
  // The same shape, for the same reason (#568): with no summary on the page
  // there is nothing for a log to be a log of, and an empty list renders
  // nothing at all rather than an empty heading.
  const events = session.summary ? (eventLog?.events ?? []) : [];
  // The table running the game rather than the game (#596): a rules call, a
  // token moved on the map, "what do you do?". Verified, so listed, but folded
  // behind one quiet line — they are not what the session was about, and
  // unfolded they read as if they were. Matched on this one kind only, so a
  // kind this build has never heard of renders as an ordinary row.
  const adminCount = events.filter((event) => event.kind === TABLE_ADMIN_KIND).length;
  // A struck event is shown to its GM, struck through, but it is no longer one
  // of the session's events, so it is not counted as one (#424).
  const struckCount = events.filter(
    (event) => event.kind !== TABLE_ADMIN_KIND && event.gm_action === STRUCK,
  ).length;
  const storyCount = events.length - adminCount - struckCount;
  // Every pending correction counts, several on one event included (#607).
  const correctionCount = Object.values(corrections).reduce(
    (total, pending) => total + Object.keys(pending).length,
    0,
  );
  // A regenerate still running refuses a second request; a stale one does not,
  // so the controls come back for it. "Stale" is the backend's call.
  const recomposeRunning = recompose?.status === "pending" && !recompose?.stale;
  const canCorrect = isGm && Boolean(eventLog?.run_id) && !recomposeRunning;
  // The run behind this summary kept the one it replaced, and that is not the
  // summary already on the page.
  const canRestore =
    isGm &&
    Boolean(summaryRun?.recomposed_from_run_id) &&
    summaryRun?.previous_summary != null &&
    summaryRun.previous_summary !== session.summary;

  // The run behind the current summary, for its provenance (#358). GM-only —
  // the endpoint is, because a failed beat can quote transcript content — and
  // absent for any session summarised before runs were recorded. A rejection
  // therefore means "no record", never an error worth putting on the page.
  useEffect(() => {
    if (!isGm || !session.summary) return undefined;
    let cancelled = false;
    (async () => {
      try {
        const run = await fetchLatestSummarisationRun(session.id);
        if (!cancelled) setFetchedRun(run || null);
      } catch {
        if (!cancelled) setFetchedRun(null);
      }
    })();
    return () => { cancelled = true; };
  }, [isGm, session.id, session.summary, logVersion]);

  // Everything that happened, for the disclosure under the summary (#568). The
  // summary is composed from at most 30 events so it stays readable; this is
  // the complete list, so nothing a session produced lives only in a paragraph
  // that had room for it.
  //
  // Not gated on `isGm`, unlike the run above: the endpoint is member-readable
  // because `summary` is, and it carries only verified events. The one reason
  // not to ask is that there is no summary on the page to hang a log under — a
  // fact about the session, so no fetch and nothing to clear afterwards.
  useEffect(() => {
    if (!session.summary) return undefined;
    let cancelled = false;
    (async () => {
      try {
        const log = await fetchSessionEventLog(session.id);
        if (!cancelled) setEventLog(log || null);
      } catch {
        // "No log" is the normal answer for a session summarised before beats
        // were recorded, and a failed read is indistinguishable from it here.
        // Either way there is nothing to show, and nothing worth an error on a
        // page about something else.
        if (!cancelled) setEventLog(null);
      }
    })();
    return () => { cancelled = true; };
  }, [session.id, session.summary, logVersion]);

  // Where a regenerate is, for a GM (#424). Read on arrival, so a GM who comes
  // back while one runs sees it, and so a failure stays on the page until the
  // next regenerate replaces it — the way a failed lore run does.
  useEffect(() => {
    if (!isGm || !session.summary) return undefined;
    let cancelled = false;
    (async () => {
      try {
        const next = await fetchSummaryRecomposeStatus(session.id);
        if (!cancelled) setRecompose(next || null);
      } catch {
        if (!cancelled) setRecompose(null);
      }
    })();
    return () => { cancelled = true; };
    // `refreshKey`: the Review tab started or finished one of its own.
  }, [isGm, session.id, session.summary, refreshKey]);

  // While one runs, poll it. Done means a new summary and a new log, and the
  // corrections that produced them are spent. Failed means the summary was left
  // alone, so the corrections stay on screen to try again.
  useEffect(() => {
    if (!isGm || !recomposeRunning) return undefined;
    const interval = setInterval(() => {
      fetchSummaryRecomposeStatus(session.id)
        .then((next) => {
          if (next?.status === "done") {
            setCorrections({});
            setEditingBeat(null);
            setRelabelling(null);
            setLogVersion((version) => version + 1);
            onAction();
          }
          setRecompose(next || null);
        })
        .catch(() => {});
    }, RECOMPOSE_POLL_MS);
    return () => clearInterval(interval);
  }, [isGm, recomposeRunning, session.id, onAction]);

  // The story-kind picker takes focus when it opens (#607), so a keyboard user
  // who pressed "Mark as story" lands in it rather than where the button was.
  useEffect(() => {
    if (relabelling) storyPickerRef.current?.focus();
  }, [relabelling]);

  // #410/#464 — both editors hold their draft in component state, so leaving
  // discarded it. Compared against what the session actually holds, so merely
  // opening an editor is not "unsaved".
  //
  // The prompt variant covers both exits: a tab close or reload (beforeunload)
  // and a click on the nav bar or the Back button, which the browser never
  // sees. The latter needs a data router, which App.jsx now mounts (#464).
  const unsaved = [
    editingSummary && summaryDraft !== (session?.summary || "") && "the summary",
    editingTranscript && transcriptDraft !== (session?.transcript || "") && "the transcript",
    // Pending event corrections are unsaved work too (#424): they live only
    // here until the GM regenerates.
    correctionCount > 0 && "the corrections",
  ].filter(Boolean);
  // D22's sentence names what would be lost; with more than one of them
  // unsaved at once, "this page" is the honest name. Inside the Review tab it
  // is handed up to the tab's own guard instead (see `LegacyLeaveGuard`).
  const unsavedName = unsaved.length === 1 ? unsaved[0] : unsaved.length ? "this page" : null;
  useEffect(() => {
    if (!onUnsaved) return undefined;
    onUnsaved(unsavedName);
    return () => onUnsaved(null);
  }, [onUnsaved, unsavedName]);

  const status = session.audio_processing_status;
  const hasAudioData = status || session.summary || session.transcript;
  const showForGm = isGm && ["confirmed", "in_progress", "completed"].includes(session.status);
  if (!hasAudioData && !showForGm) return null;

  const statusMeta = AUDIO_STATUS_LABELS[status] ?? null;

  const handleApprove = async () => {
    const confirmMsg =
      status === "ready"
        ? "Approve the transcript? The audio file will be moved to trash (recoverable for 7 days)."
        : "Approve this summary? It will be posted to Discord and any quotes will be published to players.";
    if (!confirm(confirmMsg)) return;
    setBusy("approve");
    setActionError(null);
    try {
      await approveSessionContent(session.id);
      onAction();
    } catch (e) {
      setActionError(e.message);
    } finally {
      setBusy(null);
    }
  };

  const handleUnapprove = async () => {
    if (!confirm("Withdraw approval so you can correct the summary? Quotes will be unpublished from players until you approve again.")) return;
    setBusy("unapprove");
    setActionError(null);
    try {
      await unapproveSessionContent(session.id);
      onAction();
    } catch (e) {
      setActionError(e.message);
    } finally {
      setBusy(null);
    }
  };

  const handleRetry = async () => {
    setBusy("retry");
    setActionError(null);
    try {
      await retryAudio(session.id);
      onAction();
    } catch (e) {
      setActionError(e.message);
    } finally {
      setBusy(null);
    }
  };

  const handleGenerateLore = async () => {
    setBusy("lore");
    setActionError(null);
    try {
      await generateLoreProposals(session.id);
      onAction(); // refresh session so lore_generation_status updates
    } catch (e) {
      setActionError(e.message);
    } finally {
      setBusy(null);
    }
  };

  const handleSaveEdit = async (field, value, onDone) => {
    setBusy("save");
    setActionError(null);
    try {
      // #403 — expected_updated_at guards against two GMs (or a GM racing
      // process_audio) clobbering each other's edit. onAction() below
      // refetches the session, so the prop carries the new token for the
      // next edit with no extra bookkeeping here.
      await updateSession(session.id, { [field]: value, expected_updated_at: session.updated_at });
      onDone();
      onAction();
    } catch (e) {
      setActionError(e.message);
    } finally {
      setBusy(null);
    }
  };

  // ── Correcting the events behind the summary (#424, #607) ──────────────────
  // One pending correction of one kind on one event; `undefined` takes it back.
  const setPending = (beatId, update) =>
    setCorrections((current) => {
      const merged = { ...(current[beatId] ?? {}), ...update };
      for (const key of Object.keys(merged)) {
        if (merged[key] === undefined) delete merged[key];
      }
      const next = { ...current };
      if (Object.keys(merged).length > 0) next[beatId] = merged;
      else delete next[beatId];
      return next;
    });

  // A strike stands alone: a struck event is not narrated whatever else is
  // pending for it, and the backend refuses the combination.
  const strikeEvent = (beatId) =>
    setCorrections((current) => ({ ...current, [beatId]: { strike: true } }));

  const undoCorrection = (beatId, key) => setPending(beatId, { [key]: undefined });

  const startCorrecting = (event) => {
    setEditingBeat(event.beat_id);
    setEditText(corrections[event.beat_id]?.rewrite ?? event.summary);
  };

  const saveCorrection = (event) => {
    const text = editText.trim();
    setEditingBeat(null);
    if (!text) return;
    // Saving the wording it already has is not a correction.
    setPending(event.beat_id, { rewrite: text === event.summary ? undefined : text });
  };

  // A table note is never narrated, so an emphasis pending for the event goes
  // with it — the backend refuses the pair. One the run already has, the
  // backend drops by itself.
  const markTableNote = (event) =>
    setPending(event.beat_id, { relabel: TABLE_ADMIN_KIND, emphasis: undefined });

  const openStoryPicker = (event) => {
    setRelabelKind(DEFAULT_STORY_KIND);
    setRelabelling(event.beat_id);
  };

  const markStory = (event) => {
    setPending(event.beat_id, { relabel: relabelKind });
    setRelabelling(null);
  };

  // Emphasise, or take off an emphasis the run already has.
  const toggleEmphasis = (event) =>
    setPending(event.beat_id, { emphasis: !event.emphasised });

  const handleRegenerate = async () => {
    // What is replaced (hand edits included), and that it can be had back.
    // Approval does not block this — it mirrors a hand edit — but the copy
    // already in Discord will not follow, and the way to repost is the
    // withdraw action this section already has.
    const lines = [
      "Regenerate the summary from the corrected events?",
      "",
      "This replaces the current summary, including any edits made by hand. " +
        "The current summary is kept, and you can restore it afterwards.",
    ];
    if (session.content_approved_at) {
      lines.push(
        "",
        "This summary is approved, so the copy already posted to Discord will " +
          'not change. To repost it, use "Withdraw approval" and then approve ' +
          "the new summary.",
      );
    }
    if (!confirm(lines.join("\n"))) return;
    setBusy("recompose");
    setActionError(null);
    try {
      // One entry per pending correction, in the shape the endpoint takes.
      const payload = Object.entries(corrections).flatMap(([beatId, pending]) => {
        if (pending.strike) return [{ beat_id: beatId, action: "strike" }];
        const entries = [];
        if (pending.rewrite != null) {
          entries.push({ beat_id: beatId, action: "rewrite", summary: pending.rewrite });
        }
        if (pending.relabel) {
          entries.push({ beat_id: beatId, action: "relabel", kind: pending.relabel });
        }
        if (pending.emphasis != null) {
          entries.push({
            beat_id: beatId,
            action: pending.emphasis ? "emphasise" : "unemphasise",
          });
        }
        return entries;
      });
      setRecompose(await recomposeSummary(session.id, eventLog.run_id, payload));
      // The Review tab around it says where the regenerate is (`only`).
      onRecompose?.();
    } catch (e) {
      setActionError(e.message);
    } finally {
      setBusy(null);
    }
  };

  const handleRestore = async () => {
    if (
      !confirm(
        "Restore the summary from before it was regenerated? This replaces the " +
          "current summary, including any edits made to it since.",
      )
    )
      return;
    setBusy("restore");
    setActionError(null);
    try {
      await restorePreviousSummary(session.id, summaryRun.id);
      setLogVersion((version) => version + 1);
      onAction();
    } catch (e) {
      setActionError(e.message);
    } finally {
      setBusy(null);
    }
  };

  const counts = session.transcript_feedback_counts;
  const hasFeedback = counts && (counts.accurate + counts.issues + counts.wrong > 0);

  // The events, and the regenerate that applies their corrections: drawn in
  // this section, and on their own inside the Review tab (`part="events"`).
  const eventsJsx = (
    <>
      {/* Everything that happened, under the summary (#568).

          The summary is written from at most 30 events so that "3-6 paragraphs"
          and "represent every event" stop contradicting each other. This is the
          rest of them — verified, timestamped, and rendered in code rather than
          written by a model, so a capped summary costs nothing.

          Collapsed by default: the summary is what a GM reads, and a
          fifty-line list above the transcript would bury it. A real <button>
          with aria-expanded rather than a clickable div, so it is reachable and
          announced. Absent entirely when there are no verified events. */}
      {events.length > 0 && (
        <div>
          {eventsOnly ? (
            // On the Review tab the events are the work, so they are open,
            // with the count above them (SE-069).
            <p className="text-sm text-gray-500 dark:text-gray-400">
              {storyCount} {storyCount === 1 ? "event" : "events"}
            </p>
          ) : (
            <button
              type="button"
              onClick={() => setLogOpen((open) => !open)}
              aria-expanded={logOpen}
              className="flex items-center gap-1.5 text-xs text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 transition"
            >
              <span aria-hidden="true">{logOpen ? "▾" : "▸"}</span>
              Everything that happened ({storyCount}{" "}
              {storyCount === 1 ? "event" : "events"})
            </button>
          )}
          {(logOpen || eventsOnly) && (
            <>
              {/* One quiet line for the table notes — rules calls, token moves,
                  chatter (#596, #603) — above the rows so
                  it is seen before the list is scrolled. Opening it puts each
                  note back in its own place in the timeline rather than in a
                  separate list, because "the GM moved my token" is only
                  meaningful next to what happened either side of it. */}
              {adminCount > 0 && (
                <button
                  type="button"
                  onClick={() => setAdminOpen((open) => !open)}
                  aria-expanded={adminOpen}
                  className="mt-2 flex items-center gap-1.5 text-xs text-gray-400 hover:text-gray-600 dark:text-gray-600 dark:hover:text-gray-400 transition"
                >
                  <span aria-hidden="true">{adminOpen ? "▾" : "▸"}</span>
                  {adminCount} table {adminCount === 1 ? "note" : "notes"}
                </button>
              )}
              <ol className="mt-2 space-y-1.5">
                {events.map((event, index) => {
                  const isAdmin = event.kind === TABLE_ADMIN_KIND;
                  if (isAdmin && !adminOpen) return null;
                  // What this GM has done to the event on this screen but not
                  // yet sent (#424, #607), over what the run already recorded.
                  const pending = event.beat_id ? corrections[event.beat_id] : undefined;
                  const storedStruck = event.gm_action === STRUCK;
                  // Struck as the regenerate will see it: struck now, or struck
                  // before and not being rewritten back.
                  const struck =
                    Boolean(pending?.strike) || (storedStruck && pending?.rewrite == null);
                  const shown = pending?.rewrite ?? event.summary;
                  const editing = editingBeat != null && editingBeat === event.beat_id;
                  const picking = relabelling != null && relabelling === event.beat_id;
                  // A table note once regenerated, a pending relabel included.
                  // It is never narrated, so its label is the only thing about
                  // it a correction can usefully change.
                  const willBeNote = (pending?.relabel ?? event.kind) === TABLE_ADMIN_KIND;
                  const correctable = canCorrect && Boolean(event.beat_id);
                  return (
                    <li
                      key={event.beat_id ?? `${event.timestamp}-${index}`}
                      className={`flex gap-3 text-sm${isAdmin ? " opacity-70" : ""}`}
                    >
                      {/* Monospaced and tabular so the stamps line up into a
                          column a reader can scan down. */}
                      <span className="shrink-0 font-mono text-xs tabular-nums text-gray-500 dark:text-gray-500 pt-0.5">
                        {event.timestamp}
                      </span>
                      <span
                        className={`min-w-0 flex-1 ${
                          isAdmin
                            ? "text-gray-500 dark:text-gray-400"
                            : "text-gray-700 dark:text-gray-300"
                        }`}
                      >
                        {isAdmin && (
                          <span className="mr-1.5 rounded bg-gray-100 dark:bg-gray-800 px-1 py-0.5 text-[10px] uppercase tracking-wide text-gray-500">
                            table
                          </span>
                        )}
                        <span className="font-medium">
                          {event.actors?.length ? event.actors.join(", ") : "Unclear"}
                        </span>
                        {" — "}
                        {editing ? (
                          <span className="mt-1.5 block space-y-1.5">
                            <textarea
                              value={editText}
                              onChange={(e) => setEditText(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === "Escape") setEditingBeat(null);
                              }}
                              maxLength={REWRITE_MAX_CHARS}
                              rows={2}
                              aria-label={`Corrected text for the event at ${event.timestamp}`}
                              className="w-full rounded-lg bg-gray-800 border border-gray-700 px-2 py-1 text-sm text-gray-200 resize-y focus:outline-none focus:border-blue-500"
                            />
                            <span className="flex gap-2">
                              <button
                                type="button"
                                onClick={() => saveCorrection(event)}
                                disabled={!editText.trim()}
                                className="rounded-lg bg-blue-700 px-2.5 py-1 text-xs font-medium hover:bg-blue-600 disabled:opacity-50 transition"
                              >
                                Save correction
                              </button>
                              <button
                                type="button"
                                onClick={() => setEditingBeat(null)}
                                className="rounded-lg border border-gray-700 px-2.5 py-1 text-xs font-medium text-gray-400 hover:text-gray-200 transition"
                              >
                                Cancel
                              </button>
                            </span>
                          </span>
                        ) : (
                          <span
                            className={
                              struck ? "line-through text-gray-500 dark:text-gray-400" : undefined
                            }
                          >
                            {shown}
                          </span>
                        )}
                        {pending?.strike && (
                          <span className="sr-only"> (will be struck)</span>
                        )}
                        {pending?.rewrite != null && !editing && (
                          <span className={PENDING_TAG}>edited</span>
                        )}
                        {pending?.relabel && (
                          <span className={PENDING_TAG}>
                            {pending.relabel === TABLE_ADMIN_KIND
                              ? "→ table note"
                              : `→ story: ${pending.relabel}`}
                          </span>
                        )}
                        {pending?.emphasis === true && (
                          <span className={PENDING_TAG}>→ emphasised</span>
                        )}
                        {pending?.emphasis === false && (
                          <span className={PENDING_TAG}>→ not emphasised</span>
                        )}
                        {/* What the GM did on an earlier regenerate (#607). GM-only
                            twice over: the backend sends these fields only to a
                            GM, and they are drawn only for one. */}
                        {isGm && event.emphasised && (
                          <span className="ml-1.5 text-amber-500" title="Emphasised by GM">
                            <span aria-hidden="true">★</span>
                            <span className="sr-only">Emphasised by GM</span>
                          </span>
                        )}
                        {isGm && event.original_kind && (
                          <span className="ml-1.5 text-xs text-gray-500">
                            was:{" "}
                            {event.original_kind === TABLE_ADMIN_KIND
                              ? "table note"
                              : event.original_kind}
                          </span>
                        )}
                        {isGm && storedStruck && !pending && (
                          <span className="ml-1.5 rounded bg-gray-100 dark:bg-gray-800 px-1 py-0.5 text-[10px] uppercase tracking-wide text-gray-500">
                            struck by GM
                          </span>
                        )}
                        {/* The original wording, a keypress away rather than on
                            the page, so the log still reads as the session. */}
                        {isGm && event.gm_action === REWRITTEN && (
                          <details className="mt-0.5 text-xs text-gray-500">
                            <summary className="cursor-pointer select-none">
                              Corrected by GM
                            </summary>
                            <span className="block">Originally: {event.original_summary}</span>
                          </details>
                        )}
                      </span>
                      {correctable && !editing && (
                        <span className="flex shrink-0 flex-wrap items-start justify-end gap-x-2 gap-y-1 pt-0.5">
                          {picking ? (
                            // A table note brought into the story needs a story
                            // kind (#607): "other" unless the GM picks one.
                            <span className="flex items-center gap-1.5">
                              <select
                                ref={storyPickerRef}
                                value={relabelKind}
                                onChange={(e) => setRelabelKind(e.target.value)}
                                onKeyDown={(e) => {
                                  if (e.key === "Escape") setRelabelling(null);
                                }}
                                aria-label={`Story kind for the event at ${event.timestamp}`}
                                className="rounded border border-gray-300 dark:border-gray-700 bg-transparent px-1 py-0.5 text-xs text-gray-600 dark:text-gray-300"
                              >
                                {STORY_KINDS.map((kind) => (
                                  <option key={kind} value={kind}>
                                    {kind}
                                  </option>
                                ))}
                              </select>
                              <button
                                type="button"
                                onClick={() => markStory(event)}
                                aria-label={`Apply the story kind for the event at ${event.timestamp}`}
                                className={QUIET_ACTION}
                              >
                                Apply
                              </button>
                              <button
                                type="button"
                                onClick={() => setRelabelling(null)}
                                aria-label={`Cancel marking the event at ${event.timestamp} as story`}
                                className={QUIET_ACTION}
                              >
                                Cancel
                              </button>
                            </span>
                          ) : pending?.strike ? (
                            <button
                              type="button"
                              onClick={() => undoCorrection(event.beat_id, "strike")}
                              aria-label={`Undo the strike at ${event.timestamp}`}
                              className={QUIET_ACTION}
                            >
                              Undo strike
                            </button>
                          ) : (
                            <>
                              {!willBeNote && !storedStruck && (
                                <button
                                  type="button"
                                  onClick={() => strikeEvent(event.beat_id)}
                                  aria-label={`Strike the event at ${event.timestamp}`}
                                  className={QUIET_ACTION}
                                >
                                  Strike
                                </button>
                              )}
                              {pending?.rewrite != null ? (
                                <button
                                  type="button"
                                  onClick={() => undoCorrection(event.beat_id, "rewrite")}
                                  aria-label={`Undo the correction at ${event.timestamp}`}
                                  className={QUIET_ACTION}
                                >
                                  Undo edit
                                </button>
                              ) : (
                                !willBeNote && (
                                  <button
                                    type="button"
                                    onClick={() => startCorrecting(event)}
                                    aria-label={`Correct the event at ${event.timestamp}`}
                                    className={QUIET_ACTION}
                                  >
                                    Correct
                                  </button>
                                )
                              )}
                              {/* Story ↔ table note (#607). A struck event is not
                                  narrated either way, so it is not offered. */}
                              {pending?.relabel ? (
                                <button
                                  type="button"
                                  onClick={() => undoCorrection(event.beat_id, "relabel")}
                                  aria-label={`Undo the relabel at ${event.timestamp}`}
                                  className={QUIET_ACTION}
                                >
                                  Undo relabel
                                </button>
                              ) : (
                                !struck &&
                                (isAdmin ? (
                                  <button
                                    type="button"
                                    onClick={() => openStoryPicker(event)}
                                    aria-label={`Mark the event at ${event.timestamp} as story`}
                                    className={QUIET_ACTION}
                                  >
                                    Mark as story
                                  </button>
                                ) : (
                                  <button
                                    type="button"
                                    onClick={() => markTableNote(event)}
                                    aria-label={`Mark the event at ${event.timestamp} as a table note`}
                                    className={QUIET_ACTION}
                                  >
                                    Mark as table note
                                  </button>
                                ))
                              )}
                              {/* The summary must include it (#607). Only for an
                                  event that will be narrated. */}
                              {pending?.emphasis != null ? (
                                <button
                                  type="button"
                                  onClick={() => undoCorrection(event.beat_id, "emphasis")}
                                  aria-label={`Undo the emphasis at ${event.timestamp}`}
                                  className={QUIET_ACTION}
                                >
                                  Undo emphasis
                                </button>
                              ) : (
                                !willBeNote &&
                                !struck && (
                                  <button
                                    type="button"
                                    onClick={() => toggleEmphasis(event)}
                                    aria-label={`${
                                      event.emphasised ? "Un-emphasise" : "Emphasise"
                                    } the event at ${event.timestamp}`}
                                    className={QUIET_ACTION}
                                  >
                                    {event.emphasised ? "Un-emphasise" : "Emphasise"}
                                  </button>
                                )
                              )}
                            </>
                          )}
                        </span>
                      )}
                    </li>
                  );
                })}
              </ol>
            </>
          )}
        </div>
      )}
    </>
  );
  const regenerateJsx = (
    <>
      {/* A regenerate from corrected events (#424): the corrections waiting to
          be sent, and the job once it has been asked for. GM-only, like every
          other control that changes the summary. */}
      {/* Inside the Review tab, where a regenerate is is said by the tab's
          own summary section, so only the button is here. */}
      {isGm &&
        (correctionCount > 0 ||
          (!eventsOnly &&
            (recompose?.status === "pending" || recompose?.status === "failed"))) && (
          <div className="space-y-2 rounded-lg border border-gray-200 dark:border-gray-800 px-3 py-2">
            {recomposeRunning && !eventsOnly && (
              <div>
                <p className="text-xs text-gray-600 dark:text-gray-400">
                  Regenerating the summary from the corrected events…
                </p>
                <ElapsedTimer since={recompose.requested_at} hint="usually a minute or two" />
              </div>
            )}
            {recompose?.status === "pending" && recompose?.stale && !eventsOnly && (
              <p className="text-xs text-amber-700 dark:text-amber-300">
                This regenerate has shown no result for a long while. It can be started again.
              </p>
            )}
            {recompose?.status === "failed" && !eventsOnly && (
              <p className="text-xs text-red-600 dark:text-red-400">
                Regenerating the summary failed
                {recompose.error ? `: ${recompose.error}` : "."} The summary was not changed.
              </p>
            )}
            {correctionCount > 0 && (
              <button
                type="button"
                onClick={handleRegenerate}
                disabled={busy === "recompose" || recomposeRunning}
                className="rounded-lg border border-blue-700 px-3 py-1.5 text-xs font-medium text-blue-700 dark:text-blue-300 hover:bg-blue-50 dark:hover:bg-blue-950/40 disabled:opacity-50 transition"
              >
                {busy === "recompose"
                  ? "Queuing…"
                  : `Regenerate summary (${correctionCount} ${
                      correctionCount === 1 ? "correction" : "corrections"
                    })`}
              </button>
            )}
          </div>
        )}
    </>
  );

  if (eventsOnly) {
    return (
      <div className="space-y-4">
        {actionError && (
          <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
            {actionError}
          </p>
        )}
        {events.length > 0 ? (
          eventsJsx
        ) : (
          <p className="text-sm text-gray-500 dark:text-gray-400">
            No events were kept for this summary.
          </p>
        )}
        {regenerateJsx}
      </div>
    );
  }

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
      {!onUnsaved && <LegacyLeaveGuard unsaved={unsaved} />}
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400">Transcript &amp; Summary</h3>
        <div className="flex items-center gap-2 flex-wrap">
          {statusMeta && (
            <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${statusMeta.cls}`}>
              {statusMeta.label}
            </span>
          )}
          {session.transcript_updated_at && (
            <span className="text-xs text-gray-500 dark:text-gray-600">
              {new Date(session.transcript_updated_at).toLocaleString(undefined, {
                month: "short", day: "numeric", year: "numeric",
                hour: "2-digit", minute: "2-digit",
              })}
            </span>
          )}
        </div>
      </div>

      {actionError && (
        <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
          {actionError}
        </p>
      )}

      {/* "Processing…" and nothing else, indefinitely, is indistinguishable
          from a hang (#381). Anchored on the hand-off stamp (#534); the
          `updated_at` fallback only covers a backend older than that column,
          where an unrelated edit resets it and the timer under-reports. */}
      {status === "processing" && (
        <ElapsedTimer
          since={session.audio_processing_started_at ?? session.updated_at}
          hint={AUDIO_PIPELINE_HINT}
        />
      )}

      <ProcessingQueueNote wait={session.processing_wait} />

      {session.lore_generation_status && (() => {
        const loreMeta = LORE_STATUS_LABELS[session.lore_generation_status];
        return (
          <div className="flex items-center gap-3 flex-wrap">
            {loreMeta && (
              <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${loreMeta.cls}`}>
                {loreMeta.label}
              </span>
            )}
            {session.lore_generation_status === "ready" && (
              <Link
                to={`/campaigns/${session.campaign_id}/wiki/proposals`}
                className="text-xs text-emerald-400 underline hover:text-emerald-300"
              >
                Review suggestions →
              </Link>
            )}
            {session.lore_generation_status === "failed" && session.lore_generation_error && (
              <span className="text-xs text-red-400">{session.lore_generation_error}</span>
            )}
          </div>
        );
      })()}

      {/* Error details for failed state */}
      {status === "failed" && session.audio_processing_error && (
        <p className="text-xs text-red-400 bg-red-900/20 rounded-lg px-3 py-2">
          Error: {session.audio_processing_error}
        </p>
      )}

      {/* #402 — the countdown before retention removes the recording for good.
          Previously visible only in the admin console, so the GM whose session
          it is had no way to see it. Shown to any member: it is a fact about
          their own session, and the one who notices may not be the GM. */}
      {session.audio_permanent_deletion_at && (
        <p className="text-xs text-amber-300 bg-amber-900/20 rounded-lg px-3 py-2">
          This recording is in the trash and will be permanently deleted on{" "}
          <strong>
            {new Date(session.audio_permanent_deletion_at).toLocaleString(undefined, {
              month: "short", day: "numeric", year: "numeric",
              hour: "2-digit", minute: "2-digit",
            })}
          </strong>
          {session.audio_processing_error
            ? " — transcription failed for this session, so the recording is the only copy of it."
            : "."}{" "}
          An admin can restore it before then.
        </p>
      )}

      {/* Feedback tally — GM only, shown while content approval is pending */}
      {isGm && session.summary && !session.content_approved_at && hasFeedback && (
        <div className="flex items-center gap-4 text-sm">
          <span className="text-xs text-gray-500 dark:text-gray-500 uppercase tracking-wide font-medium">Party feedback:</span>
          <span title="Accurate">👍 {counts.accurate}</span>
          <span title="Minor issues">⚠️ {counts.issues}</span>
          <span title="Inaccurate">❌ {counts.wrong}</span>
        </div>
      )}

      {/* GM actions */}
      {isGm && (
        <div className="flex items-center gap-2 flex-wrap">
          {session.summary && !session.content_approved_at && (
            <button
              onClick={handleApprove}
              disabled={busy === "approve"}
              className="rounded-lg bg-green-700 px-3 py-1.5 text-xs font-medium hover:bg-green-600 disabled:opacity-50 transition"
            >
              {busy === "approve" ? "Approving…" : "Approve summary"}
            </button>
          )}
          {session.content_approved_at && (
            <span className="flex items-center gap-2 text-xs text-gray-500 dark:text-gray-600">
              ✓ Approved{" "}
              {new Date(session.content_approved_at).toLocaleString(undefined, {
                month: "short", day: "numeric", year: "numeric",
                hour: "2-digit", minute: "2-digit",
              })}
              <button
                onClick={handleUnapprove}
                disabled={busy === "unapprove"}
                className="text-gray-500 hover:text-gray-300 underline disabled:opacity-50 transition"
              >
                {busy === "unapprove" ? "Withdrawing…" : "Withdraw approval"}
              </button>
            </span>
          )}
          {status === "failed" && (
            <button
              onClick={handleRetry}
              disabled={busy === "retry"}
              className="rounded-lg bg-yellow-700 px-3 py-1.5 text-xs font-medium hover:bg-yellow-600 disabled:opacity-50 transition"
            >
              {busy === "retry" ? "Queuing…" : "Retry processing"}
            </button>
          )}
          {(session.summary || session.transcript) &&
            (!LORE_STATUS_IN_PROGRESS.has(session.lore_generation_status) ||
              loreRunHasStalled(session)) && (
            <button
              onClick={handleGenerateLore}
              disabled={busy === "lore"}
              title={
                loreRunHasStalled(session)
                  ? "This run has shown no progress for a while — start it again"
                  : undefined
              }
              className="rounded-lg border border-amber-700 px-3 py-1.5 text-xs font-medium text-amber-300 hover:border-amber-600 hover:bg-amber-950/40 disabled:opacity-50 transition"
            >
              {busy === "lore"
                ? "Queuing…"
                : loreRunHasStalled(session)
                ? "Looks stuck — run again"
                : session.lore_generation_status
                ? "Look for wiki updates again"
                : "Suggest wiki updates"}
            </button>
          )}
        </div>
      )}

      {/* Recorded before per-speaker tracks shared a session clock (#320/#328).
          The content is still substantially useful — the events happened — but
          their order and some attributions are wrong, and the source audio is
          gone so it cannot be reprocessed. Shown to everyone, not just GMs:
          players read these recaps too. */}
      {session.pre_timeline_fix && (session.summary || session.transcript) && (
        <div className="mb-4 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 dark:border-amber-700/60 dark:bg-amber-900/20">
          <p className="text-xs text-amber-800 dark:text-amber-300">
            <span className="font-medium">Recorded before a timeline fix.</span>{" "}
            This session was captured before per-speaker audio shared a common
            clock, so the order of events and some action attributions in the
            summary and transcript may be wrong. The original audio is no longer
            available, so it cannot be re-processed.
          </p>
        </div>
      )}

      {/* Written under providers that could not do everything asked of them
          (#358). Deliberately the same shape as the timeline marker above: both
          say "this content is real but was produced under a known limitation",
          and a GM should be able to recognise that at a glance rather than
          having to read two different-looking notices. The titles only — the
          consequences are a paragraph each and live in Admin → Bot Settings. */}
      {summaryRun?.capability_gaps?.length > 0 && session.summary && (
        <div className="mb-4 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 dark:border-amber-700/60 dark:bg-amber-900/20">
          <p className="text-xs text-amber-800 dark:text-amber-300">
            <span className="font-medium">Summarised under a limited configuration:</span>{" "}
            {summaryRun.capability_gaps.map((gap) => gap.title).join("; ")}. An
            admin can see what each of these means, and how to close it, under
            Admin → Bot Settings.
          </p>
        </div>
      )}

      {/* Summary — visible to all members when present; GMs can always add/edit */}
      {(session.summary || showForGm) && (
        <div>
          <div className="flex items-center justify-between mb-2">
            <p className="text-xs font-medium text-gray-500 dark:text-gray-500 uppercase tracking-wide">
              Session Summary
            </p>
            <div className="flex items-center gap-3">
              {/* The way back from a regenerate (#424) — the #401 rule that
                  nothing a GM wrote disappears without one. */}
              {canRestore && !editingSummary && (
                <button
                  onClick={handleRestore}
                  disabled={busy === "restore"}
                  className="text-xs text-gray-500 hover:text-gray-300 disabled:opacity-50 transition"
                >
                  {busy === "restore" ? "Restoring…" : "Restore the summary from before"}
                </button>
              )}
              {isGm && !editingSummary && (
                <button
                  onClick={() => { setSummaryDraft(session.summary || ""); setEditingSummary(true); }}
                  className="text-xs text-gray-500 hover:text-gray-300 transition"
                >
                  {session.summary ? "Edit" : "Add summary"}
                </button>
              )}
            </div>
          </div>
          {editingSummary ? (
            <div className="space-y-2">
              <textarea
                value={summaryDraft}
                onChange={(e) => setSummaryDraft(e.target.value)}
                rows={10}
                placeholder="Write a summary of what happened this session…"
                className="w-full rounded-lg bg-gray-800 border border-gray-700 px-3 py-2 text-sm text-gray-200 font-sans resize-y focus:outline-none focus:border-blue-500"
              />
              <div className="flex gap-2">
                <button
                  onClick={() => handleSaveEdit("summary", summaryDraft, () => setEditingSummary(false))}
                  disabled={busy === "save"}
                  className="rounded-lg bg-blue-700 px-3 py-1.5 text-xs font-medium hover:bg-blue-600 disabled:opacity-50 transition"
                >
                  {busy === "save" ? "Saving…" : "Save"}
                </button>
                <button
                  onClick={() => setEditingSummary(false)}
                  disabled={busy === "save"}
                  className="rounded-lg border border-gray-700 px-3 py-1.5 text-xs font-medium text-gray-400 hover:text-gray-200 disabled:opacity-50 transition"
                >
                  Cancel
                </button>
              </div>
            </div>
          ) : session.summary ? (
            <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">{session.summary}</p>
          ) : (
            <p className="text-sm text-gray-500 dark:text-gray-600 italic">No summary yet.</p>
          )}
        </div>
      )}

      {eventsJsx}

      {regenerateJsx}

      {/* Full transcript — GM only */}
      {session.transcript && (
        <div>
          <div className="flex items-center justify-between">
            <button
              onClick={() => setTranscriptOpen((o) => !o)}
              className="flex items-center gap-1.5 text-xs text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 transition"
            >
              <span>{transcriptOpen ? "▾" : "▸"}</span>
              {transcriptOpen ? "Hide full transcript" : "Show full transcript"}
            </button>
            {isGm && session.transcript && !session.content_approved_at && transcriptOpen && !editingTranscript && (
              <button
                onClick={() => { setTranscriptDraft(session.transcript); setEditingTranscript(true); }}
                className="text-xs text-gray-500 hover:text-gray-300 transition"
              >
                Edit
              </button>
            )}
          </div>
          {transcriptOpen && (
            editingTranscript ? (
              <div className="mt-3 space-y-2">
                <textarea
                  value={transcriptDraft}
                  onChange={(e) => setTranscriptDraft(e.target.value)}
                  rows={20}
                  className="w-full rounded-lg bg-gray-900 border border-gray-700 px-3 py-2 text-xs text-gray-300 font-mono resize-y focus:outline-none focus:border-blue-500"
                />
                <div className="flex gap-2">
                  <button
                    onClick={() => handleSaveEdit("transcript", transcriptDraft, () => setEditingTranscript(false))}
                    disabled={busy === "save"}
                    className="rounded-lg bg-blue-700 px-3 py-1.5 text-xs font-medium hover:bg-blue-600 disabled:opacity-50 transition"
                  >
                    {busy === "save" ? "Saving…" : "Save"}
                  </button>
                  <button
                    onClick={() => setEditingTranscript(false)}
                    disabled={busy === "save"}
                    className="rounded-lg border border-gray-700 px-3 py-1.5 text-xs font-medium text-gray-400 hover:text-gray-200 disabled:opacity-50 transition"
                  >
                    Cancel
                  </button>
                </div>
              </div>
            ) : (
              <pre className="mt-3 text-xs text-gray-600 dark:text-gray-400 whitespace-pre-wrap font-mono bg-gray-200/40 dark:bg-gray-800/60 rounded-lg p-4 overflow-x-auto">
                {session.transcript}
              </pre>
            )
          )}
        </div>
      )}
    </section>
  );
}

/**
 * Cancelling, with the drawing's words (SESS-2 "Cancelling", D101): what it
 * costs, and a reason "for the people you are telling" that goes into the
 * email and the Discord notice and stays on the session. The reason is
 * optional; leaving it empty cancels without one.
 */
function CancelSession({ session, timeZone, onClose, onDone }) {
  const [reason, setReason] = useState("");
  const day = session.confirmed_time
    ? new Date(session.confirmed_time).toLocaleDateString(undefined, {
        weekday: "long",
        ...(timeZone ? { timeZone } : {}),
      })
    : null;
  const cancel = useAsync(async () => {
    await cancelSession(session.id, reason);
    onDone();
  });
  return (
    <Modal
      open
      onClose={onClose}
      title={day ? `Cancel ${day}’s session?` : "Cancel this session?"}
      actions={
        <>
          <Button onClick={onClose} disabled={cancel.busy}>
            Keep it
          </Button>
          <Button variant="danger" busy={cancel.busy} onClick={() => cancel.run()}>
            Cancel the session
          </Button>
        </>
      }
    >
      <p>
        Everyone who said yes is told, on Discord and by email if they asked for it. The notes and
        the times stay, so you can put it back on the calendar later.
      </p>
      <Textarea
        label="Why, for the people you are telling"
        placeholder="Three of us are out and I have no voice"
        value={reason}
        maxLength={500}
        rows={2}
        disabled={cancel.busy}
        onChange={(e) => setReason(e.target.value)}
      />
      {cancel.failed && (
        <p className="form__err" role="alert">
          <Icon name="warning" /> It was not cancelled —{" "}
          {cancel.error?.message ?? "the server did not answer"}. It is still on.
        </p>
      )}
    </Modal>
  );
}

/**
 * `only` (#730, lane 4): the GM's new Review tab draws still to do, the
 * recording and the summary itself, and hands the rest to this page until the
 * next page PR draws it too. Given a list of section names — `events`, `who`,
 * `highlights` — this renders those and nothing else, each under the heading
 * and id the Review tab's Contents lists, and leaves the frame to the page it
 * is inside (it declares nothing). `refreshKey` reads the session again when
 * the Review tab changed something these sections show; `onChanged` tells it
 * when these did; `onUnsaved` hands up what they hold unsaved, because the
 * router listens to one leave guard, and the Review tab owns it.
 */
export default function SessionDetail({ only = null, refreshKey = 0, onChanged, onUnsaved } = {}) {
  const { id } = useParams();
  const { user } = useAuth();
  const navigate = useNavigate();

  const [session, setSession] = useState(null);
  const [campaign, setCampaign] = useState(null);
  const [members, setMembers] = useState([]);
  const [votes, setVotes] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [actionError, setActionError] = useState(null);
  // The cancel dialog (D101), which asks why before it cancels.
  const [cancelling, setCancelling] = useState(false);
  // Try again, for the Review tab's sections when their first read failed.
  const [attempt, setAttempt] = useState(0);

  // GM session-notes form (stored on the session object)
  const [editingNotes, setEditingNotes] = useState(false);
  const [notes, setNotes] = useState("");
  const [savingNotes, setSavingNotes] = useState(false);

  // GM inline-edit form (title / description)
  const [editingSession, setEditingSession] = useState(false);
  const [editForm, setEditForm] = useState({ title: "", description: "" });
  const [savingSession, setSavingSession] = useState(false);

  // Reschedule form (confirmed sessions only)
  const [editingTime, setEditingTime] = useState(false);
  const [rescheduleTime, setRescheduleTime] = useState("");
  const [savingTime, setSavingTime] = useState(false);

  // Reopen-for-voting form (confirmed/in-progress sessions only)
  const [editingReopen, setEditingReopen] = useState(false);
  const [reopenTimes, setReopenTimes] = useState(["", ""]);
  const [savingReopen, setSavingReopen] = useState(false);

  // Per-user notes (one private, one public for GMs)
  const [myNotes, setMyNotes] = useState([]);
  const [editingPrivate, setEditingPrivate] = useState(false);
  const [privateInput, setPrivateInput] = useState("");
  const [savingPrivate, setSavingPrivate] = useState(false);
  const [editingPublic, setEditingPublic] = useState(false);
  const [publicInput, setPublicInput] = useState("");
  const [savingPublic, setSavingPublic] = useState(false);
  // A 409 on note save (#403) — someone else's write landed first. Kept
  // separate from actionError so it renders next to the note that conflicted
  // rather than as a page-wide banner, and so it never auto-discards what's
  // still typed in the textarea.
  const [noteConflict, setNoteConflict] = useState(null); // { visibility, message } | null

  // Attendance (completed sessions, GM only)
  const [attendance, setAttendance] = useState([]);
  const [attendanceBusy, setAttendanceBusy] = useState(null); // user_id being updated

  // Attendance auto-fill proposals (completed sessions, GM only) — #114
  const [attendanceProposals, setAttendanceProposals] = useState({
    proposals: [],
    unmatched_speakers: [],
  });
  const [applyingProposals, setApplyingProposals] = useState(false);
  const [dismissingProposals, setDismissingProposals] = useState(false);
  const [proposalsResult, setProposalsResult] = useState(null);
  const [proposalsError, setProposalsError] = useState(null);
  // Distinct from proposalsError, which is about applying or dismissing them.
  // This one is about not being able to *read* them: the whole banner is
  // conditional on there being proposals, so a failed read rendered as a
  // session the recording had nothing to say about (#377).
  const [proposalsLoadError, setProposalsLoadError] = useState(null);

  // Loot / XP / gold recorded for this session (#112) — read-only here; the
  // campaign-level ledger (LootLedger, on CampaignDetail) owns editing.
  const [sessionLoot, setSessionLoot] = useState([]);
  const [sessionXp, setSessionXp] = useState([]);
  const [sessionGold, setSessionGold] = useState([]);
  // Same shape of lie as the attendance banner: the panel only renders when
  // one of the three lists is non-empty, so a failed read looked like a
  // session where nothing was awarded (#377).
  const [lootError, setLootError] = useState(null);

  // Editing a live slate one slot at a time (#371). Until now the only way to
  // change the options on an open vote was "Reopen for voting", which replaces
  // the slate and throws away every vote already cast — so a GM who simply
  // wanted to offer one more evening had to ask everybody to vote again.
  const [addingSlot, setAddingSlot] = useState(false);
  const [newSlotTime, setNewSlotTime] = useState("");
  const [slateBusy, setSlateBusy] = useState(false);
  const [slateError, setSlateError] = useState(null);

  const isGm = members.some((m) => m.user_id === user?.id && m.role === "gm");

  // The URL says nothing about which campaign this session belongs to, so tell
  // the nav bar once the session is loaded (#378). It has no cheaper way to
  // know, and we already have the answer. The session itself goes with it, so
  // the crumb can say "Session 14" (#760).
  // Drawn inside the Review tab (`only`), the page around it has declared
  // itself already — with its own headings — and this must not overwrite it.
  useDeclareCampaign(only ? null : session?.campaign_id, only ? null : session);

  useEffect(() => {
    fetchSession(id)
      .then((s) => {
        setSession(s);
        setNotes(s.session_notes ?? "");
        setEditForm({ title: s.title ?? "", description: s.description ?? "" });
        return Promise.all([
          fetchMembers(s.campaign_id),
          fetchVotes(s.id),
          fetchMyNotes(s.id),
          // Campaign timezone is the canonical scheduling zone (#95); the
          // session response doesn't carry it, so load the campaign for it.
          fetchCampaign(s.campaign_id).catch(() => null),
        ]);
      })
      .then(([m, v, notes, camp]) => {
        setMembers(m);
        setCampaign(camp);
        setVotes(v);
        setMyNotes(notes ?? []);
        const priv = (notes ?? []).find((n) => n.visibility === "private");
        const pub = (notes ?? []).find((n) => n.visibility === "public");
        setPrivateInput(priv?.content ?? "");
        setPublicInput(pub?.content ?? "");
        return fetchAttendance(id).catch(() => []);
      })
      .then((att) => {
        setAttendance(att ?? []);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
    // `refreshKey`: read again when the Review tab around it says so (`only`);
    // `attempt`: its Try again.
  }, [id, refreshKey, attempt]);

  // Attendance auto-fill proposals (completed sessions, GM only) — GM-only
  // endpoint (#114), so only fetch when both conditions the attendance
  // section itself gates on are true.
  const loadProposals = useCallback(
    (signal) => {
      return fetchAttendanceProposals(id, signal ? { signal } : {})
        .then((data) => {
          setAttendanceProposals(data ?? { proposals: [], unmatched_speakers: [] });
          setProposalsResult(null);
          setProposalsError(null);
          // Cleared by the read that worked rather than by the one about to
          // start, so this is not a setState an effect performs (#182).
          setProposalsLoadError(null);
        })
        .catch((e) => {
          if (e.name === "AbortError") return;
          setProposalsLoadError(e.message);
        });
    },
    [id],
  );

  useEffect(() => {
    if (!isGm || session?.status !== "completed") return undefined;
    const controller = new AbortController();
    loadProposals(controller.signal);
    return () => controller.abort();
  }, [isGm, session?.status, loadProposals]);

  // Loot / XP / gold recorded for this session (#112), read-only.
  const loadLoot = useCallback(
    (signal) => {
      const opts = signal ? { signal } : {};
      return Promise.all([
        fetchSessionLoot(id, opts),
        fetchSessionXp(id, opts),
        fetchSessionGold(id, opts),
      ])
        .then(([loot, xp, gold]) => {
          setSessionLoot(loot ?? []);
          setSessionXp(xp ?? []);
          setSessionGold(gold ?? []);
          // Cleared on success, not before the attempt — see loadProposals.
          setLootError(null);
        })
        .catch((e) => {
          if (e.name === "AbortError") return;
          setLootError(e.message);
        });
    },
    [id],
  );

  useEffect(() => {
    const controller = new AbortController();
    loadLoot(controller.signal);
    return () => controller.abort();
  }, [loadLoot]);

  // Auto-refresh session every 5 s while the audio pipeline is processing
  useEffect(() => {
    if (session?.audio_processing_status !== "processing") return;
    const interval = setInterval(() => {
      fetchSession(id).then(setSession).catch(() => {});
    }, 5000);
    return () => clearInterval(interval);
  }, [id, session?.audio_processing_status]);

  // Auto-refresh session every 5 s while lore generation is pending
  useEffect(() => {
    if (!LORE_STATUS_IN_PROGRESS.has(session?.lore_generation_status)) return;
    const interval = setInterval(() => {
      fetchSession(id).then(setSession).catch(() => {});
    }, 5000);
    return () => clearInterval(interval);
  }, [id, session?.lore_generation_status]);

  const handleConfirm = async (slotId = null) => {
    // slotId is null for tentative sessions; for vote-mode the GM passes the winning slot.
    setActionError(null);
    try {
      const updated = await confirmSession(id, slotId);
      setSession(updated);
    } catch (e) {
      setActionError(e.message);
    }
  };

  const handleCancel = () => {
    setActionError(null);
    setCancelling(true);
  };

  const handleComplete = async () => {
    if (!confirm("Mark this session as completed?")) return;
    setActionError(null);
    try {
      const updated = await completeSession(id);
      setSession(updated);
    } catch (e) {
      setActionError(e.message);
    }
  };

  const handleSaveNotes = async (e) => {
    e.preventDefault();
    setSavingNotes(true);
    try {
      const updated = await updateSession(id, { session_notes: notes });
      setSession(updated);
      setEditingNotes(false);
    } catch (e) {
      setActionError(e.message);
    } finally {
      setSavingNotes(false);
    }
  };

  const handleSaveSession = async (e) => {
    e.preventDefault();
    setSavingSession(true);
    try {
      const updated = await updateSession(id, {
        title: editForm.title || null,
        description: editForm.description || null,
      });
      setSession(updated);
      setEditingSession(false);
    } catch (e) {
      setActionError(e.message);
    } finally {
      setSavingSession(false);
    }
  };

  const handleReschedule = async (e) => {
    e.preventDefault();
    if (!rescheduleTime) return;
    setSavingTime(true);
    try {
      const updated = await updateSession(id, {
        // The picker value is wall-clock time in the campaign zone; convert it
        // to the correct UTC instant rather than the browser's zone (#95).
        reschedule_time: zonedNaiveToUtcIso(rescheduleTime, campaign?.timezone),
      });
      setSession(updated);
      setEditingTime(false);
      setRescheduleTime("");
    } catch (e) {
      setActionError(e.message);
    } finally {
      setSavingTime(false);
    }
  };

  const setReopenTime = (idx, val) =>
    setReopenTimes((prev) => { const next = [...prev]; next[idx] = val; return next; });
  const addReopenTimeSlot = () =>
    setReopenTimes((prev) => [...prev, ""]);
  const removeReopenTimeSlot = (idx) =>
    setReopenTimes((prev) => prev.filter((_, i) => i !== idx));

  const handleReopenForVoting = async (e) => {
    e.preventDefault();
    const times = reopenTimes.filter(Boolean);
    if (times.length < 2) {
      // The same sentence the session form says when a vote is offered fewer
      // than two times (`SE-019`, CAMP-3 — `TOO_FEW_TIMES` in
      // `pages/SessionForm.jsx`). Written out rather than imported: this page
      // and that one are separate lazily-loaded chunks, and one short sentence
      // is a cheaper duplicate than the whole form on every session page.
      setActionError("Offer at least two times, or choose “I know the time”.");
      return;
    }
    setSavingReopen(true);
    setActionError(null);
    try {
      const updated = await reopenForVoting(
        id,
        // Picker values are campaign-zone wall-clock times (#95).
        times.map((t) => zonedNaiveToUtcIso(t, campaign?.timezone))
      );
      setSession(updated);
      setEditingReopen(false);
      setReopenTimes(["", ""]);
    } catch (e) {
      setActionError(e.message);
    } finally {
      setSavingReopen(false);
    }
  };

  // ── Editing an open slate one slot at a time (#371) ────────────────────────
  //
  // `addTimeslot` / `removeTimeslot` have existed in the API client since the
  // beginning and were called from nowhere, so the destructive reopen was the
  // only route. Both refetch the session and the votes afterwards, because the
  // backend also tells the bot to rebuild the Discord poll and the page should
  // agree with what the channel is about to show.
  const reloadSlate = async () => {
    const [refreshed, freshVotes] = await Promise.all([
      fetchSession(id),
      fetchVotes(id).catch(() => votes),
    ]);
    setSession(refreshed);
    setVotes(freshVotes ?? []);
  };

  const handleAddTimeslot = async (e) => {
    e.preventDefault();
    if (!newSlotTime) return;
    setSlateBusy(true);
    setSlateError(null);
    try {
      // Picker values are campaign-zone wall-clock times (#95).
      await addTimeslot(id, zonedNaiveToUtcIso(newSlotTime, campaign?.timezone));
      await reloadSlate();
      setNewSlotTime("");
      setAddingSlot(false);
    } catch (err) {
      setSlateError(err.message);
    } finally {
      setSlateBusy(false);
    }
  };

  const handleRemoveTimeslot = async (slot) => {
    // Naming the number is the point: removing a slot deletes the votes on it,
    // and "are you sure?" does not tell a GM what they are about to discard.
    const cast = votes.filter((v) => v.time_slot_id === slot.id).length;
    const question = cast
      ? `Remove this time? ${cast} vote${cast === 1 ? "" : "s"} already cast for it will be deleted.`
      : "Remove this time from the vote?";
    if (!window.confirm(question)) return;

    setSlateBusy(true);
    setSlateError(null);
    try {
      await removeTimeslot(id, slot.id);
      await reloadSlate();
    } catch (err) {
      setSlateError(err.message);
    } finally {
      setSlateBusy(false);
    }
  };

  const handleSaveNote = async (visibility, content, setSaving, setEditing) => {
    setSaving(true);
    setNoteConflict(null);
    try {
      // expected_updated_at (#403) is whatever this note carried as last
      // loaded — from the initial fetch, or from a prior save's response.
      const current = myNotes.find((n) => n.visibility === visibility);
      const saved = await upsertMyNote(id, content, visibility, current?.updated_at);
      setMyNotes((prev) => {
        const next = prev.filter((n) => n.visibility !== visibility);
        return [...next, saved];
      });
      setEditing(false);
    } catch (e) {
      if (e.status === 409) {
        // Someone else's write landed first. Leave the textarea and editing
        // state alone — the user's typed text must not vanish silently; only
        // "Reload" (handleReloadNote) replaces it, and only on request.
        setNoteConflict({ visibility, message: e.message });
      } else {
        setActionError(e.message);
      }
    } finally {
      setSaving(false);
    }
  };

  /** Reload one note from the server after a 409, discarding the unsaved
   *  draft on request (#403) — never done automatically. */
  const handleReloadNote = async (visibility, setInput) => {
    try {
      const notes = await fetchMyNotes(id);
      setMyNotes(notes ?? []);
      const note = (notes ?? []).find((n) => n.visibility === visibility);
      setInput(note?.content ?? "");
      setNoteConflict(null);
    } catch (e) {
      setActionError(e.message);
    }
  };

  const handleToggleAttendance = async (userId, currentAttended) => {
    setAttendanceBusy(userId);
    try {
      const updated = await apiSetAttendance(id, userId, !currentAttended);
      setAttendance((prev) =>
        prev.map((a) => (a.user_id === userId ? { ...a, attended: updated.attended } : a))
      );
      // The Review tab around it counts who was there in its lead (`only`).
      onChanged?.();
    } catch (e) {
      setActionError(e.message);
    } finally {
      setAttendanceBusy(null);
    }
  };

  const handleApplyProposals = async () => {
    setApplyingProposals(true);
    setProposalsError(null);
    try {
      const result = await applyAttendanceProposals(id);
      setProposalsResult(
        `Applied ${result.applied}, skipped ${result.skipped_existing} already-set`
      );
      setAttendanceProposals({ proposals: [], unmatched_speakers: [] });
      const att = await fetchAttendance(id).catch(() => []);
      setAttendance(att ?? []);
      onChanged?.();
    } catch (e) {
      setProposalsError(e.message);
    } finally {
      setApplyingProposals(false);
    }
  };

  const handleDismissProposals = async () => {
    setDismissingProposals(true);
    setProposalsError(null);
    try {
      await dismissAttendanceProposals(id);
      setAttendanceProposals({ proposals: [], unmatched_speakers: [] });
      setProposalsResult(null);
    } catch (e) {
      setProposalsError(e.message);
    } finally {
      setDismissingProposals(false);
    }
  };

  // Inside the Review tab, the page around it is already there: loading is a
  // line, and a failure says the rest of the page is fine.
  if (only && !session) {
    if (loading) return <Busy>Loading the rest of the review…</Busy>;
    return (
      <Banner
        kind="warn"
        title="The events, who was there and the highlights would not load"
        actions={
          <Button
            size="sm"
            onClick={() => {
              setError(null);
              setLoading(true);
              setAttempt((n) => n + 1);
            }}
          >
            Try again
          </Button>
        }
      >
        The rest of the page is fine.
      </Banner>
    );
  }

  if (loading) {
    return (
      <div className="flex h-screen items-center justify-center bg-white dark:bg-gray-950">
        <p className="text-gray-500">Loading…</p>
      </div>
    );
  }

  // (Inside the Review tab a read again that failed keeps what is on screen.)
  if (!only && (error || !session)) {
    return (
      <div className="flex h-screen flex-col items-center justify-center bg-white dark:bg-gray-950 gap-4">
        <p className="text-red-400">{error ?? "Session not found."}</p>
        <Link to="/dashboard" className="text-sm text-indigo-600 dark:text-indigo-400 hover:underline">
          {HOME}
        </Link>
      </div>
    );
  }

  // Derived booleans used to control which UI sections and GM actions are visible
  const isProposed = session.status === "proposed";
  const isConfirmed = session.status === "confirmed";
  const isScheduled = ["confirmed", "in_progress", "completed"].includes(session.status);
  const isVote = session.scheduling_mode === "vote";
  const isTentative = session.scheduling_mode === "tentative";
  // Canonical scheduling zone (#95), which times are entered in.
  const campaignTz = campaign?.timezone;
  const timeZoneHint = campaignTz
    ? `Enter times in campaign time (${campaignTz})`
    : "Enter times in your device's timezone";

  // Who was there — the recording's proposals, then the list — as one block,
  // because the Review tab draws it on its own in `only` mode as well.
  const attendanceBlock = (
    <>
            {/* Attendance auto-fill banner — GM only, completed sessions (#114) */}
            {isGm &&
              session.status === "completed" &&
              (attendanceProposals.proposals.length > 0 ||
                attendanceProposals.unmatched_speakers.length > 0 ||
                proposalsResult) && (
                <section className="rounded-xl border border-indigo-800 bg-indigo-950/30 p-5">
                  <h3 className="text-sm font-medium text-indigo-300 mb-3">Attendance auto-fill</h3>
                  {proposalsError && (
                    <p className="mb-3 rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
                      {proposalsError}
                    </p>
                  )}
                  {proposalsResult ? (
                    <p className="text-sm text-gray-300">{proposalsResult}</p>
                  ) : (
                    <>
                      <p className="text-sm text-gray-300 mb-3">
                        Recording detected {attendanceProposals.proposals.length} attendee
                        {attendanceProposals.proposals.length === 1 ? "" : "s"} — apply?
                      </p>
                      {attendanceProposals.proposals.length > 0 && (
                        <ul className="space-y-1.5 mb-3">
                          {attendanceProposals.proposals.map((p) => (
                            <li key={p.user_id} className="flex items-center justify-between gap-2 text-sm">
                              <span className="truncate">{p.display_name}</span>
                              <span className="shrink-0 rounded-full bg-gray-800 text-gray-400 px-2 py-0.5 text-xs">
                                {p.source === "spoke" ? "spoke" : "in channel, silent"}
                              </span>
                            </li>
                          ))}
                        </ul>
                      )}
                      {attendanceProposals.unmatched_speakers.length > 0 && (
                        <p className="text-xs text-gray-500 dark:text-gray-600 mb-3">
                          Unmatched speakers (no linked account):{" "}
                          {attendanceProposals.unmatched_speakers.join(", ")}
                        </p>
                      )}
                      <div className="flex gap-2">
                        <button
                          type="button"
                          onClick={handleApplyProposals}
                          disabled={
                            applyingProposals ||
                            dismissingProposals ||
                            attendanceProposals.proposals.length === 0
                          }
                          className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                        >
                          {applyingProposals ? "Applying…" : "Apply"}
                        </button>
                        <button
                          type="button"
                          onClick={handleDismissProposals}
                          disabled={applyingProposals || dismissingProposals}
                          className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition"
                        >
                          {dismissingProposals ? "…" : "Dismiss"}
                        </button>
                      </div>
                    </>
                  )}
                </section>
              )}

            {/* Attendance — GM only. Available from the moment a session is
                under way, not only once it is completed: the recording page
                that folded into this one (#386) showed a roster of its own
                during play, and marking someone off as they arrive is the
                natural time to do it. */}
            {isGm && ["in_progress", "completed"].includes(session.status) && (
              <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5">
                <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400 mb-3">Attendance</h3>
                {/* The auto-fill banner above only exists when there are
                    proposals, so a failed read left no trace at all — it
                    looked like a recording that recognised nobody (#377). */}
                <InlineError
                  className="mb-3"
                  message={
                    proposalsLoadError
                      ? "Couldn't check the recording for who was here."
                      : null
                  }
                  onRetry={() => loadProposals()}
                />
                {attendance.length === 0 ? (
                  <p className="text-sm text-gray-500 dark:text-gray-600">No attendance data.</p>
                ) : (
                  <ul className="space-y-2">
                    {attendance.map((a) => {
                      const member = members.find((m) => m.user_id === a.user_id);
                      return (
                        <li key={a.user_id} className="flex items-center justify-between gap-2">
                          <span className="text-sm truncate">{member?.display_name ?? a.user_id}</span>
                          <button
                            onClick={() => handleToggleAttendance(a.user_id, a.attended)}
                            disabled={attendanceBusy === a.user_id}
                            className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium transition ${
                              a.attended
                                ? "bg-green-100 text-green-800 hover:bg-green-200 dark:bg-green-900/50 dark:text-green-300 dark:hover:bg-green-900/70"
                                : "bg-gray-200 text-gray-700 hover:bg-gray-300 dark:bg-gray-800 dark:text-gray-400 dark:hover:bg-gray-700"
                            }`}
                          >
                            {attendanceBusy === a.user_id ? "…" : a.attended ? "Present" : "Absent"}
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </section>
            )}
    </>
  );

  // Inside the Review tab: the sections it names and nothing else, each under
  // the heading and id its Contents lists (#730). Until the next page PR
  // draws them, these are still this page's own.
  if (only) {
    const refetch = () => fetchSession(id).then(setSession).catch(() => {});
    return (
      <div className="sess-legacy">
        {only.includes("events") && (
          <Section id="events" title={<><Icon name="events" /> {THE_EVENTS}</>}>
            <AudioStatusSection
              session={session}
              isGm={isGm}
              part="events"
              refreshKey={refreshKey}
              onUnsaved={onUnsaved}
              onRecompose={onChanged}
              onAction={() => {
                refetch();
                onChanged?.();
              }}
            />
          </Section>
        )}
        {only.includes("who") && (
          <Section id="who" title={<><Icon name="attendance" /> {WHO_WAS_THERE}</>}>
            {actionError && (
              <p className="mb-3 rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-sm text-red-300">
                {actionError}
              </p>
            )}
            <div className="space-y-6">{attendanceBlock}</div>
          </Section>
        )}
        {only.includes("highlights") && (
          <Section id="highlights" title={<><Icon name="highlights" /> {HIGHLIGHTS}</>}>
            {/* Read again when the Review tab approved or withdrew: that is
                what publishes the drafts, or takes them back. */}
            <SessionHighlights key={refreshKey} sessionId={id} isGm={isGm} />
          </Section>
        )}
      </div>
    );
  }

  return (
    <div className="bg-white dark:bg-gray-950 text-gray-900 dark:text-white">
      {/* Header */}
      <header className="border-b border-gray-200 dark:border-gray-800 px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-4">
          <Link to={`/campaigns/${session.campaign_id}`} className="text-gray-500 hover:text-gray-900 dark:hover:text-white transition text-sm">
            ← Campaign
          </Link>
          <span className="text-gray-400 dark:text-gray-700">/</span>
          <span className="font-semibold">{session.title ?? "Untitled Session"}</span>
          {/* Prep's way in from the session it is about (#374). Prep was
              reachable only from the campaign page and the nav bar, and landed
              on a campaign-wide picker that had already defaulted to the wrong
              session — so the GM looking at Tuesday had to find Tuesday again.
              This carries the session with it. */}
          {isGm && (
            <Link
              to={`/campaigns/${session.campaign_id}/planning?tool=session_prep&session=${session.id}`}
              className="rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-indigo-500 transition"
            >
              Prep this session
            </Link>
          )}
          {isGm && (
            <Link
              to={`/sessions/${session.id}/shelf`}
              className="rounded-lg border border-gray-300 dark:border-gray-700 px-2.5 py-0.5 text-xs text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500 hover:text-gray-900 dark:hover:text-white transition"
            >
              Shelf →
            </Link>
          )}
          {/* Every member, not just the GM — this is the players' way in (#245). */}
          <Link
            to={`/sessions/${session.id}/table`}
            className="rounded-lg border border-gray-300 dark:border-gray-700 px-2.5 py-0.5 text-xs text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500 hover:text-gray-900 dark:hover:text-white transition"
          >
            At the table →
          </Link>
        </div>
      </header>

      {/* "Previously on" for everyone at the table, not just the GM (#388).
          Only while it is still useful — before and during play — and folded
          rather than dismissed, so putting it aside is not permanent. Renders
          nothing when there is nothing to recap. */}
      {(isConfirmed || session.status === "in_progress") && (
        <ColdOpenPanel sessionId={id} collapsible />
      )}

      <main className="mx-auto max-w-7xl px-4 py-6">
        {actionError && (
          <p className="mb-6 rounded-lg bg-red-900/40 border border-red-800 px-4 py-2 text-sm text-red-300">
            {actionError}
          </p>
        )}

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-[320px_minmax(0,1fr)] xl:grid-cols-[320px_minmax(0,1fr)_300px] items-start">

          {/* ── LEFT RAIL ────────────────────────────────────────────────── */}
          <div className="space-y-6 lg:sticky lg:top-6">
            {/* Session header card */}
            <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-6">
              {editingSession ? (
                <form onSubmit={handleSaveSession} className="space-y-3">
                  <input
                    placeholder="Session title (optional)"
                    value={editForm.title}
                    onChange={(e) => setEditForm((f) => ({ ...f, title: e.target.value }))}
                    className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                  <TitleSuggestions
                    campaignId={session.campaign_id}
                    isGm={isGm}
                    onSelect={(title) => setEditForm((f) => ({ ...f, title }))}
                  />
                  <textarea
                    placeholder="Description (optional)"
                    rows={2}
                    value={editForm.description}
                    onChange={(e) => setEditForm((f) => ({ ...f, description: e.target.value }))}
                    className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
                  />
                  <div className="flex gap-2 justify-end">
                    <button type="button" onClick={() => setEditingSession(false)} className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:border-gray-400 dark:hover:border-gray-500 transition">Cancel</button>
                    <button type="submit" disabled={savingSession} className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition">{savingSession ? "Saving…" : "Save"}</button>
                  </div>
                </form>
              ) : (
                <>
                  <div className="flex items-start justify-between gap-4">
                    <div className="flex-1">
                      <h2 className="text-xl font-bold">{session.title ?? "Untitled Session"}</h2>
                      {/* The rule that put this evening on the board, and the
                          two things a GM does to it from here (`IS-368`,
                          `SE-024`): manage the series where the series is
                          managed, or take this one session out of it. Draws
                          nothing at all for a session no series made. */}
                      <SeriesUnderTitle
                        session={session}
                        isGm={isGm}
                        routed={(href) => ({
                          href,
                          onClick: (e) => {
                            e.preventDefault();
                            navigate(href);
                          },
                        })}
                        onChanged={() =>
                          setSession((prev) => (prev ? { ...prev, series_id: null } : prev))
                        }
                      />
                      {session.description && (
                        <p className="mt-2 text-sm text-gray-700 dark:text-gray-300">{session.description}</p>
                      )}
                    </div>
                    <div className="flex flex-col items-end gap-2 shrink-0">
                      <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${STATUS_CLASSES[session.status]}`}>
                        {session.status.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())}
                      </span>
                      <span className="rounded-full bg-gray-200 dark:bg-gray-800 px-2.5 py-0.5 text-xs text-gray-600 dark:text-gray-400">
                        {MODE_LABELS[session.scheduling_mode]}
                      </span>
                    </div>
                  </div>

                  {/* The time — the reader's own, with its abbreviation (D17).
                      The "your time" second line went with
                      `viewerSecondaryTime` (#730): one time, not two. */}
                  {session.confirmed_time && (
                    <div className="mt-4 text-sm text-green-800 dark:text-green-300 font-medium">
                      <p>
                        {isScheduled ? "Confirmed:" : "Tentative:"} {whenText(session.confirmed_time)}
                      </p>
                    </div>
                  )}

                  {/* At-risk warning (#104) — confirmed session likely below the
                      campaign's minimum-players quorum. */}
                  {session.at_risk && (
                    <div className="mt-3 rounded-lg border border-amber-800 bg-amber-950/40 px-3 py-2">
                      <p className="text-sm font-medium text-amber-300">
                        ⚠️ At risk — likely below the campaign's minimum players
                      </p>
                    </div>
                  )}

                  {/* Reschedule / reopen-for-voting (confirmed or in-progress sessions) */}
                  {isGm && (isConfirmed || session.status === "in_progress") && (
                    <div className="mt-3">
                      {editingTime ? (
                        <form onSubmit={handleReschedule} className="flex items-center gap-2 flex-wrap">
                          <DateTimePicker
                            value={rescheduleTime}
                            onChange={setRescheduleTime}
                            hint={timeZoneHint}
                          />
                          <button type="submit" disabled={savingTime} className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition">{savingTime ? "…" : "Reschedule"}</button>
                          <button type="button" onClick={() => setEditingTime(false)} className="text-xs text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 transition">Cancel</button>
                        </form>
                      ) : editingReopen ? (
                        <form onSubmit={handleReopenForVoting} className="space-y-2">
                          <p className="text-xs text-gray-500 dark:text-gray-500">Propose 2–5 new times for the group to vote on. {timeZoneHint}.</p>
                          {reopenTimes.map((t, idx) => (
                            <div key={idx} className="flex items-center gap-2">
                              <DateTimePicker value={t} onChange={(v) => setReopenTime(idx, v)} />
                              {reopenTimes.length > 2 && (
                                <button type="button" onClick={() => removeReopenTimeSlot(idx)} className="text-gray-500 dark:text-gray-600 hover:text-red-400 text-xs transition">✕</button>
                              )}
                            </div>
                          ))}
                          {reopenTimes.length < 5 && (
                            <button type="button" onClick={addReopenTimeSlot} className="text-xs text-indigo-600 dark:text-indigo-400 hover:text-indigo-700 dark:hover:text-indigo-300 transition">+ Add time slot</button>
                          )}
                          <div className="flex items-center gap-2">
                            <button type="submit" disabled={savingReopen} className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition">{savingReopen ? "…" : "Reopen for Voting"}</button>
                            <button type="button" onClick={() => { setEditingReopen(false); setReopenTimes(["", ""]); }} className="text-xs text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 transition">Cancel</button>
                          </div>
                        </form>
                      ) : (
                        <div className="flex items-center gap-3">
                          <button onClick={() => setEditingTime(true)} className="text-xs text-indigo-600 dark:text-indigo-400 hover:text-indigo-700 dark:hover:text-indigo-300 transition">Reschedule</button>
                          <button onClick={() => setEditingReopen(true)} className="text-xs text-indigo-600 dark:text-indigo-400 hover:text-indigo-700 dark:hover:text-indigo-300 transition">Reopen for voting</button>
                        </div>
                      )}
                    </div>
                  )}

                  {/* GM actions */}
                  {isGm && (
                    <div className="mt-4 flex gap-2 flex-wrap">
                      <button
                        onClick={() => setEditingSession(true)}
                        className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:border-gray-400 dark:hover:border-gray-500 transition"
                      >
                        Edit
                      </button>
                      {isProposed && isTentative && (
                        <button
                          onClick={() => handleConfirm(null)}
                          className="rounded-lg bg-green-700 px-3 py-1.5 text-sm font-medium hover:bg-green-600 transition"
                        >
                          Confirm Session
                        </button>
                      )}
                      {(isConfirmed || session.status === "in_progress") && (
                        <button
                          onClick={handleComplete}
                          className="rounded-lg bg-emerald-700 px-3 py-1.5 text-sm font-medium hover:bg-emerald-600 transition"
                          title="Mark this session as completed"
                        >
                          Complete Session
                        </button>
                      )}
                      {(isProposed || isConfirmed || session.status === "in_progress") && (
                        <button
                          onClick={handleCancel}
                          className="rounded-lg border border-red-900 px-3 py-1.5 text-sm text-red-400 hover:border-red-700 transition"
                        >
                          Cancel Session
                        </button>
                      )}
                      {/* Taking a session out of its series is one line under
                          the title now, beside managing the series itself
                          (`IS-368`, `SE-024`) — and asks with a dialog that
                          says what happens rather than with the browser's
                          `confirm`. */}
                    </div>
                  )}
                  {cancelling && (
                    <CancelSession
                      session={session}
                      timeZone={campaign?.timezone}
                      onClose={() => setCancelling(false)}
                      onDone={() => navigate(`/campaigns/${session.campaign_id}`)}
                    />
                  )}
                </>
              )}
            </section>
          </div>

          {/* ── MIDDLE COLUMN ─────────────────────────────────────────────── */}
          <div className="min-w-0 space-y-6">
            {/* "Are you in?" (#370) and the vote's grid are the new session
                page's now (#730): this page only draws a played session, which
                has neither. */}

            {/* Erasure notices (#118) — transparency notice for all members. */}
            {Array.isArray(session.erasure_notes) && session.erasure_notes.length > 0 && (
              <section className="rounded-xl border border-amber-800 bg-amber-950/30 p-4 space-y-2">
                <h3 className="text-sm font-medium text-amber-300">Recordings erased</h3>
                <ul className="space-y-1">
                  {session.erasure_notes.map((note, idx) => (
                    <li key={idx} className="text-sm text-amber-100/80">
                      {note.note}
                      {note.erased_at && (
                        <span className="text-xs text-amber-200/60"> — {fmtErasedAt(note.erased_at)}</span>
                      )}
                    </li>
                  ))}
                </ul>
              </section>
            )}

            {/* Everything true *now* about the recording (#386): is the bot
                capturing, for how long, who it can hear, and Start/Stop. It
                used to be a separate page a GM had to leave this one for, and
                one that could not be reached at all before a session was
                confirmed. GM-only — every endpoint behind it is. */}
            <RecordingPanel
              session={session}
              isGm={isGm}
              campaign={campaign}
              onSessionChange={() => fetchSession(id).then(setSession).catch(() => {})}
            />

            <AudioStatusSection
              session={session}
              isGm={isGm}
              onAction={() => fetchSession(id).then(setSession).catch(() => {})}
            />

            {/* All six post-session tasks in one place (#380) — the two the
                section above reports, plus the four that used to report
                nowhere. Renders nothing until something has been recorded. */}
            <PostSessionChecklist session={session} isGm={isGm} />

            {/* Quotes & memorable moments (#116) */}
            <SessionHighlights sessionId={id} isGm={isGm} />

            {/* Time slots */}
            <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5">
              <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400 mb-4">
                {isVote ? "Proposed Time Slots" : "Scheduled Time"}
              </h3>

              {session.time_slots.length === 0 ? (
                <p className="text-sm text-gray-500 dark:text-gray-600">No time slots yet.</p>
              ) : (
                <ul className="space-y-2">
                  {session.time_slots.map((slot) => {
                    const isWinner =
                      isScheduled &&
                      session.confirmed_time &&
                      new Date(slot.proposed_time).getTime() ===
                        new Date(session.confirmed_time).getTime();

                    return (
                      <li
                        key={slot.id}
                        className={`flex items-center justify-between rounded-lg px-4 py-3 ${
                          isWinner
                            ? "border border-green-300 dark:border-green-800 bg-green-50 dark:bg-green-900/20"
                            : "bg-gray-200/40 dark:bg-gray-800/60"
                        }`}
                      >
                        <span className="text-sm">{fmt(slot.proposed_time, campaignTz)}</span>
                        <div className="flex items-center gap-3">
                          {isWinner && (
                            <span className="text-xs text-green-800 dark:text-green-300 font-medium">Confirmed</span>
                          )}
                          {isGm && isProposed && isVote && (
                            <button
                              onClick={() => handleConfirm(slot.id)}
                              className="text-xs text-indigo-600 dark:text-indigo-400 hover:text-indigo-700 dark:hover:text-indigo-300 transition"
                            >
                              Confirm this slot
                            </button>
                          )}
                          {/* Never offered down to one option: a vote with a
                              single time is not a vote, and the GM who wants
                              that outcome should confirm the slot instead. */}
                          {isGm && isProposed && isVote && session.time_slots.length > 2 && (
                            <button
                              onClick={() => handleRemoveTimeslot(slot)}
                              disabled={slateBusy}
                              aria-label={`Remove ${fmt(slot.proposed_time, campaignTz)}`}
                              className="text-xs text-gray-500 dark:text-gray-600 hover:text-red-400 transition disabled:opacity-50"
                            >
                              Remove
                            </button>
                          )}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}

              {/* Add one option to an open vote without discarding it (#371).
                  The alternative on this page is "Reopen for voting", which
                  replaces the slate and deletes every vote already cast. */}
              {isGm && isProposed && isVote && (
                <div className="mt-3">
                  {slateError && (
                    <p className="mb-2 text-xs text-red-400">{slateError}</p>
                  )}
                  {addingSlot ? (
                    <form onSubmit={handleAddTimeslot} className="flex flex-wrap items-center gap-2">
                      <DateTimePicker value={newSlotTime} onChange={setNewSlotTime} />
                      <button
                        type="submit"
                        disabled={slateBusy || !newSlotTime}
                        className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                      >
                        {slateBusy ? "Adding…" : "Add"}
                      </button>
                      <button
                        type="button"
                        onClick={() => { setAddingSlot(false); setNewSlotTime(""); setSlateError(null); }}
                        className="text-xs text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 transition"
                      >
                        Cancel
                      </button>
                    </form>
                  ) : session.time_slots.length < 5 ? (
                    <button
                      onClick={() => setAddingSlot(true)}
                      className="text-xs text-indigo-600 dark:text-indigo-400 hover:text-indigo-700 dark:hover:text-indigo-300 transition"
                    >
                      + Add another time option
                    </button>
                  ) : (
                    <p className="text-xs text-gray-500 dark:text-gray-600">
                      A vote can offer at most 5 times.
                    </p>
                  )}
                </div>
              )}
            </section>

            {/* Session notes */}
            <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5">
              <div className="flex items-center justify-between mb-3">
                <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400">Session Notes</h3>
                {isGm && !editingNotes && (
                  <button
                    onClick={() => setEditingNotes(true)}
                    className="text-xs text-indigo-600 dark:text-indigo-400 hover:text-indigo-700 dark:hover:text-indigo-300 transition"
                  >
                    {session.session_notes ? "Edit" : "Add notes"}
                  </button>
                )}
              </div>

              {editingNotes ? (
                <form onSubmit={handleSaveNotes} className="space-y-2">
                  <textarea
                    rows={4}
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    placeholder="Post-session notes, recap, highlights…"
                    className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
                  />
                  <div className="flex gap-2 justify-end">
                    <button
                      type="button"
                      onClick={() => setEditingNotes(false)}
                      className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition"
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      disabled={savingNotes}
                      className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                    >
                      {savingNotes ? "Saving…" : "Save"}
                    </button>
                  </div>
                </form>
              ) : session.session_notes ? (
                <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">{session.session_notes}</p>
              ) : (
                <p className="text-sm text-gray-500 dark:text-gray-600">No notes yet.</p>
              )}
            </section>

            {/* Loot & XP this session (#112) — read-only summary; editing lives
                on the campaign's Loot & XP ledger. */}
            {(lootError || sessionLoot.length > 0 || sessionXp.length > 0 || sessionGold.length > 0) && (
              <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-3">
                <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400">Loot & XP this session</h3>
                {/* Without this the panel is simply absent, which reads as
                    "nothing was awarded tonight" (#377). */}
                <InlineError
                  message={lootError ? "Couldn't load this session's loot and XP." : null}
                  onRetry={() => loadLoot()}
                />
                {sessionLoot.length > 0 && (
                  <div>
                    <p className="text-xs font-medium text-gray-500 dark:text-gray-500 uppercase tracking-wide mb-1">Loot</p>
                    <ul className="space-y-1 text-sm">
                      {sessionLoot.map((entry) => (
                        <li key={entry.id} className="flex items-center justify-between gap-2">
                          <span>{entry.name}{entry.qty > 1 ? ` ×${entry.qty}` : ""}</span>
                          <span className="text-xs text-gray-500">
                            {entry.est_value ? `${entry.est_value}${entry.currency ? ` ${entry.currency}` : ""} — ` : ""}
                            {entry.holder_user_id
                              ? members.find((m) => m.user_id === entry.holder_user_id)?.display_name ?? "Unknown"
                              : "Party pool"}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {sessionXp.length > 0 && (
                  <div>
                    <p className="text-xs font-medium text-gray-500 dark:text-gray-500 uppercase tracking-wide mb-1">XP</p>
                    <ul className="space-y-1 text-sm">
                      {sessionXp.map((award) => (
                        <li key={award.id} className="flex items-center justify-between gap-2">
                          <span>
                            {award.scope === "party"
                              ? "Party"
                              : members.find((m) => m.user_id === award.member_user_id)?.display_name ?? "Unknown"}
                          </span>
                          <span className="font-medium">{award.amount} XP</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {sessionGold.length > 0 && (
                  <div>
                    <p className="text-xs font-medium text-gray-500 dark:text-gray-500 uppercase tracking-wide mb-1">Gold</p>
                    <ul className="space-y-1 text-sm">
                      {sessionGold.map((entry) => {
                        const isNegative = String(entry.amount).trim().startsWith("-");
                        return (
                          <li key={entry.id} className="flex items-center justify-between gap-2">
                            <span>{entry.description || "—"}</span>
                            <span className={isNegative ? "text-red-400" : "text-green-400"}>
                              {isNegative ? entry.amount : `+${entry.amount}`}
                              {entry.currency ? ` ${entry.currency}` : ""}
                            </span>
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                )}
              </section>
            )}

            {/* Per-user notes — private panel (all users) */}
            {(() => {
              const privateNote = myNotes.find((n) => n.visibility === "private");
              return (
                <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5">
                  <div className="flex items-center justify-between mb-3">
                    <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400">My Notes
                      <span className="ml-2 text-xs rounded-full bg-gray-200 dark:bg-gray-800 text-gray-500 dark:text-gray-500 px-2 py-0.5">Private</span>
                    </h3>
                    {!editingPrivate && (
                      <button
                        onClick={() => setEditingPrivate(true)}
                        className="text-xs text-indigo-600 dark:text-indigo-400 hover:text-indigo-700 dark:hover:text-indigo-300 transition"
                      >
                        {privateNote ? "Edit" : "Add note"}
                      </button>
                    )}
                  </div>
                  {editingPrivate ? (
                    <form
                      onSubmit={(e) => { e.preventDefault(); handleSaveNote("private", privateInput, setSavingPrivate, setEditingPrivate); }}
                      className="space-y-2"
                    >
                      {noteConflict?.visibility === "private" && (
                        <div className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300 space-y-1.5">
                          <p>{noteConflict.message}</p>
                          <button
                            type="button"
                            onClick={() => handleReloadNote("private", setPrivateInput)}
                            className="font-medium underline hover:text-red-200 transition"
                          >
                            Reload from server (replaces what you've typed here)
                          </button>
                        </div>
                      )}
                      <textarea
                        rows={4}
                        autoFocus
                        value={privateInput}
                        onChange={(e) => setPrivateInput(e.target.value)}
                        placeholder="Your private notes for this session…"
                        className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
                      />
                      <div className="flex gap-2 justify-end">
                        <button
                          type="button"
                          onClick={() => { setEditingPrivate(false); setPrivateInput(privateNote?.content ?? ""); setNoteConflict(null); }}
                          className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition"
                        >
                          Cancel
                        </button>
                        <button
                          type="submit"
                          disabled={savingPrivate}
                          className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                        >
                          {savingPrivate ? "Saving…" : "Save"}
                        </button>
                      </div>
                    </form>
                  ) : privateNote?.content ? (
                    <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">{privateNote.content}</p>
                  ) : (
                    <p className="text-sm text-gray-500 dark:text-gray-600">No private notes yet.</p>
                  )}
                </section>
              );
            })()}

            {/* Public note panel — GM only */}
            {isGm && (() => {
              const publicNote = myNotes.find((n) => n.visibility === "public");
              return (
                <section className="rounded-xl border border-amber-900/40 bg-gray-50 dark:bg-gray-900 p-5">
                  <div className="flex items-center justify-between mb-3">
                    <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400">GM Notes
                      <span className="ml-2 text-xs rounded-full bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-300 px-2 py-0.5">Public — shared with players</span>
                    </h3>
                    {!editingPublic && (
                      <button
                        onClick={() => setEditingPublic(true)}
                        className="text-xs text-indigo-600 dark:text-indigo-400 hover:text-indigo-700 dark:hover:text-indigo-300 transition"
                      >
                        {publicNote ? "Edit" : "Add note"}
                      </button>
                    )}
                  </div>
                  {editingPublic ? (
                    <form
                      onSubmit={(e) => { e.preventDefault(); handleSaveNote("public", publicInput, setSavingPublic, setEditingPublic); }}
                      className="space-y-2"
                    >
                      {noteConflict?.visibility === "public" && (
                        <div className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300 space-y-1.5">
                          <p>{noteConflict.message}</p>
                          <button
                            type="button"
                            onClick={() => handleReloadNote("public", setPublicInput)}
                            className="font-medium underline hover:text-red-200 transition"
                          >
                            Reload from server (replaces what you've typed here)
                          </button>
                        </div>
                      )}
                      <textarea
                        rows={4}
                        autoFocus
                        value={publicInput}
                        onChange={(e) => setPublicInput(e.target.value)}
                        placeholder="Notes to share with all players in the campaign journal…"
                        className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
                      />
                      <div className="flex gap-2 justify-end">
                        <button
                          type="button"
                          onClick={() => { setEditingPublic(false); setPublicInput(publicNote?.content ?? ""); setNoteConflict(null); }}
                          className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition"
                        >
                          Cancel
                        </button>
                        <button
                          type="submit"
                          disabled={savingPublic}
                          className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-medium hover:bg-amber-500 disabled:opacity-50 transition"
                        >
                          {savingPublic ? "Saving…" : "Save"}
                        </button>
                      </div>
                    </form>
                  ) : publicNote?.content ? (
                    <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">{publicNote.content}</p>
                  ) : (
                    <p className="text-sm text-gray-500 dark:text-gray-600">No public notes yet.</p>
                  )}
                </section>
              );
            })()}
          </div>

          {/* ── RIGHT RAIL ────────────────────────────────────────────────── */}
          <div className="space-y-6 xl:sticky xl:top-6">
            {attendanceBlock}

            {/* Add to calendar — any session with a scheduled time.
                Google was the only option, which is a hard stop for anyone on
                Apple, Outlook or Thunderbird (#389). The .ics is a plain
                download from the backend rather than a blob built here, so the
                event's times are computed once, server-side, from the same
                fields the feed and the emailed invites use — and the endpoint
                is offered on exactly the condition this section is. */}
            {session.confirmed_time && (
              <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5">
                <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400 mb-3">Add to Calendar</h3>
                <div className="flex flex-wrap items-center gap-2">
                  <a
                    href={googleCalendarUrl(session)}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-2 rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500 hover:text-gray-900 dark:hover:text-white transition"
                  >
                    Google Calendar →
                  </a>
                  <a
                    href={`/api/sessions/${session.id}/calendar.ics`}
                    download
                    className="inline-flex items-center gap-2 rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500 hover:text-gray-900 dark:hover:text-white transition"
                  >
                    Download .ics
                  </a>
                </div>
                <p className="mt-2 text-xs text-gray-500 dark:text-gray-600">
                  The .ics works with Apple Calendar, Outlook and anything else
                  that reads calendar files.
                </p>
              </section>
            )}
          </div>

        </div>
      </main>
    </div>
  );
}
