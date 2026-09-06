/**
 * RecordingDashboard — live recording monitor and audio processing status for GMs.
 *
 * Uses GET /api/sessions/:id/record/stream (SSE) with record/live fallback to show:
 *   - Whether a voice recording is currently active
 *   - Elapsed recording time and per-speaker audio captured
 *   - Voice-channel members who are present but not captured yet
 *   - Audio processing status (processing / ready / failed / approved)
 *   - Approve / Retry transcript actions
 *
 * Three connection states, not two (#377). "We asked and the answer was no"
 * and "we could not ask" are different facts, and this page used to render
 * them identically: a failed `fetchRecordingLive` set `{ active: false }`, so
 * a dropped wifi link mid-session redrew the page as "No active recording",
 * with a Start button, while the bot was still recording in Discord. A GM
 * reading that has every reason to hit Start and start a second capture.
 *
 * So `live` now holds the last thing the server actually said (null until it
 * says anything), and `connection` says whether we are still hearing from it.
 * A failed read never overwrites the last known state; it raises "Connection
 * lost, retrying…" over it, with how long ago that state was true. Any
 * successful read or SSE event clears it. Where nothing has ever been read the
 * page says "Unknown" rather than guessing at "Idle".
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import {
  approveAudio,
  completeSession,
  fetchAttendance,
  fetchRecordingLive,
  fetchSession,
  retryAudio,
  setAttendance,
  startRecording,
  stopRecording,
} from "../api/sessions.js";
import { useDeclareCampaign } from "../components/CampaignContext.jsx";
import ElapsedTimer, {
  AUDIO_PIPELINE_HINT,
  formatElapsed,
  useElapsed,
} from "../components/ElapsedTimer.jsx";

function fmtDuration(totalSeconds) {
  const h = Math.floor(totalSeconds / 3600);
  const m = Math.floor((totalSeconds % 3600) / 60);
  const s = totalSeconds % 60;
  const mm = String(m).padStart(2, "0");
  const ss = String(s).padStart(2, "0");
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

const AUDIO_STATUS = {
  processing: { label: "Processing…",         cls: "bg-yellow-900/50 text-yellow-300" },
  ready:      { label: "Ready for review",     cls: "bg-blue-900/50 text-blue-300"   },
  failed:     { label: "Processing failed",    cls: "bg-red-900/50 text-red-300"     },
  trashed:    { label: "Approved (in trash)",  cls: "bg-gray-800 text-gray-400"      },
  approved:   { label: "Approved",             cls: "bg-green-900/50 text-green-300" },
};

/**
 * "Connection lost, retrying…", with how stale what is on screen has become.
 * `since` is when the last good reading arrived, or null if there has never
 * been one — the clock is the point, so a GM can tell a two-second blip from a
 * page that has been lying to them for ten minutes.
 */
function ConnectionLostNote({ since }) {
  const seconds = useElapsed(since);
  return (
    <div
      role="status"
      className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 dark:border-amber-700/60 dark:bg-amber-900/20"
    >
      <p className="text-xs text-amber-800 dark:text-amber-300">
        <span className="font-medium">Connection lost, retrying…</span>{" "}
        {since
          ? `Showing the last reading, from ${formatElapsed(seconds)} ago.`
          : "Nothing has been heard from the recorder yet."}
      </p>
    </div>
  );
}

export default function RecordingDashboard() {
  const { id } = useParams();

  const [session, setSession]         = useState(null);
  // The last thing the server actually said about the recording. Never written
  // from a failure — see the header note (#377).
  const [live, setLive]               = useState(null);
  // "connecting" until the first answer, then "ok" / "lost".
  const [connection, setConnection]   = useState("connecting");
  const [lastGoodAt, setLastGoodAt]   = useState(null); // ms, or null
  const [loading, setLoading]         = useState(true);
  const [pageError, setPageError]     = useState(null);
  const [actionBusy, setActionBusy]   = useState(null); // "approve" | "retry" | "start" | "stop"
  const [actionError, setActionError] = useState(null);
  const [endSessionOnStop, setEndSessionOnStop] = useState(false);
  const [attendance, setAttendanceList] = useState([]);
  const [attendanceBusy, setAttendanceBusy] = useState(null); // user_id being toggled

  const eventSourceRef = useRef(null);
  const reconnectTimerRef = useRef(null);
  const liveRef = useRef(null);

  // The URL carries a session id, not a campaign id — tell the nav bar which
  // campaign this belongs to once we know (#378).
  useDeclareCampaign(session?.campaign_id);

  // Load session and attendance once on mount
  useEffect(() => {
    Promise.all([fetchSession(id), fetchAttendance(id).catch(() => [])])
      .then(([s, att]) => { setSession(s); setAttendanceList(att ?? []); })
      .catch((e) => setPageError(e.message))
      .finally(() => setLoading(false));
  }, [id]);

  useEffect(() => {
    liveRef.current = live;
  }, [live]);

  // Memoised on `id` so the SSE effect below can depend on it without tearing
  // down and rebuilding the EventSource on every render.
  const refreshSession = useCallback(
    () => fetchSession(id).then(setSession).catch(() => {}),
    [id],
  );

  // Load the latest live status, then subscribe for push updates.
  useEffect(() => {
    let cancelled = false;

    const applyLiveUpdate = (nextLive) => {
      const previousLive = liveRef.current;
      setLive(nextLive);
      setConnection("ok");
      setLastGoodAt(Date.now());

      const previousActive = previousLive?.active === true;
      const nextActive = nextLive?.active === true;
      if (previousLive && previousActive !== nextActive) {
        refreshSession();
      }
    };

    const loadLive = () =>
      fetchRecordingLive(id)
        .then((nextLive) => {
          if (!cancelled) applyLiveUpdate(nextLive);
        })
        // Deliberately does not touch `live`: a read we could not make says
        // nothing about whether the bot is recording, and the last state we
        // did read is the best answer available until the next one lands.
        .catch(() => {
          if (!cancelled) setConnection("lost");
        });

    const closeStream = () => {
      if (eventSourceRef.current) {
        eventSourceRef.current.close();
        eventSourceRef.current = null;
      }
    };

    const connect = () => {
      if (typeof EventSource === "undefined") return;
      closeStream();

      const source = new EventSource(`/api/sessions/${id}/record/stream`);
      eventSourceRef.current = source;

      source.addEventListener("recording", (event) => {
        try {
          applyLiveUpdate(JSON.parse(event.data));
        } catch {
          // Ignore malformed SSE payloads and wait for the next good event.
        }
      });

      source.onerror = () => {
        closeStream();
        if (cancelled) return;
        loadLive();
        if (reconnectTimerRef.current) {
          clearTimeout(reconnectTimerRef.current);
        }
        reconnectTimerRef.current = setTimeout(connect, 2000);
      };
    };

    loadLive().finally(() => {
      if (!cancelled) connect();
    });

    return () => {
      cancelled = true;
      if (reconnectTimerRef.current) {
        clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
      closeStream();
    };
  }, [id, refreshSession]);

  const handleStart = async () => {
    setActionBusy("start");
    setActionError(null);
    try {
      await startRecording(id);
    } catch (e) {
      setActionError(e.message);
    } finally {
      setActionBusy(null);
    }
  };

  const handleStop = async () => {
    setActionBusy("stop");
    setActionError(null);
    try {
      await stopRecording(id);
      if (endSessionOnStop) {
        const updated = await completeSession(id);
        setSession(updated);
      }
    } catch (e) {
      setActionError(e.message);
    } finally {
      setActionBusy(null);
    }
  };

  const handleApprove = async () => {
    if (!confirm("Approve the transcript? The audio file will be moved to trash.")) return;
    setActionBusy("approve");
    setActionError(null);
    try {
      await approveAudio(id);
      await refreshSession();
    } catch (e) {
      setActionError(e.message);
    } finally {
      setActionBusy(null);
    }
  };

  const handleRetry = async () => {
    setActionBusy("retry");
    setActionError(null);
    try {
      await retryAudio(id);
      await refreshSession();
    } catch (e) {
      setActionError(e.message);
    } finally {
      setActionBusy(null);
    }
  };

  const handleToggleAttendance = async (userId, currentAttended) => {
    setAttendanceBusy(userId);
    try {
      const updated = await setAttendance(id, userId, !currentAttended);
      setAttendanceList((prev) =>
        prev.map((a) => (a.user_id === userId ? { ...a, attended: updated.attended } : a))
      );
    } catch (e) {
      setActionError(e.message);
    } finally {
      setAttendanceBusy(null);
    }
  };

  // ── Render ─────────────────────────────────────────────────────────────────

  if (loading) {
    return (
      <div className="flex h-screen items-center justify-center bg-white dark:bg-gray-950">
        <p className="text-gray-500">Loading…</p>
      </div>
    );
  }

  if (pageError || !session) {
    return (
      <div className="flex h-screen flex-col items-center justify-center bg-white dark:bg-gray-950 gap-4">
        <p className="text-red-400">{pageError ?? "Session not found."}</p>
        <Link to="/dashboard" className="text-sm text-indigo-400 hover:underline">
          Back to dashboard
        </Link>
      </div>
    );
  }

  const audioStatus = session.audio_processing_status;
  const statusMeta  = AUDIO_STATUS[audioStatus] ?? null;
  const isLive      = live?.active === true;
  // Has the server ever told us either way? Without this, "we have not heard"
  // renders as "not recording" (#377).
  const stateKnown  = live !== null;
  const connectionLost = connection === "lost";
  const speakers    = live?.speakers ?? [];
  const uncapturedMembers = live?.uncaptured_members ?? [];
  // Live capture tripwire (#327). Every track is placed against one session
  // wall clock and padded through silence, so track_seconds must stay level
  // with elapsed_seconds for everyone. When per-speaker tracks lost their
  // shared clock (#320), this pair diverged on screen for months with nothing
  // comparing them. Tolerate a minute of slack for jitter and rounding, and
  // only judge once there is enough elapsed time for the ratio to mean anything.
  const laggingSpeakers = isLive && (live?.elapsed_seconds ?? 0) > 120
    ? speakers.filter(
        (s) =>
          typeof s.track_seconds === "number" &&
          s.track_seconds < live.elapsed_seconds - 60,
      )
    : [];

  return (
    <div className="bg-white dark:bg-gray-950 text-gray-900 dark:text-white">
      <header className="border-b border-gray-200 dark:border-gray-800 px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-4">
          <Link
            to={`/sessions/${id}`}
            className="text-gray-500 hover:text-gray-900 dark:hover:text-white transition text-sm"
          >
            ← Session
          </Link>
          <span className="text-gray-400 dark:text-gray-700">/</span>
          <span className="font-semibold">Recording Dashboard</span>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 space-y-6">
        {/* Session title */}
        <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5">
          <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
            <div>
              <p className="text-xs font-medium uppercase tracking-[0.2em] text-gray-500 dark:text-gray-500">
                Session Recording
              </p>
              <h1 className="mt-1 text-xl font-semibold">{session.title ?? "Untitled Session"}</h1>
            </div>
            <div className="flex flex-wrap gap-2">
              {statusMeta && (
                <span className={`rounded-full px-2.5 py-1 text-xs font-medium ${statusMeta.cls}`}>
                  {statusMeta.label}
                </span>
              )}
              <span className={`rounded-full px-2.5 py-1 text-xs font-medium ${isLive ? "bg-red-900/50 text-red-300" : "bg-gray-200 text-gray-600 dark:bg-gray-800 dark:text-gray-400"}`}>
                {isLive ? "Live" : stateKnown ? "Idle" : "Unknown"}
              </span>
            </div>
          </div>
        </section>

        {/* ── Live status panel ─────────────────────────────────────── */}
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
          <div className="min-w-0 space-y-6">
        <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
          <div className="flex items-center gap-3">
            {isLive ? (
              <span className="relative flex h-3 w-3">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-red-400 opacity-75" />
                <span className="relative inline-flex rounded-full h-3 w-3 bg-red-500" />
              </span>
            ) : (
              <span className="h-3 w-3 rounded-full bg-gray-600" />
            )}
            <h3 className="text-sm font-medium text-gray-900 dark:text-white">
              {isLive
                ? "Recording in progress"
                : stateKnown
                  ? "No active recording"
                  : "Recording status unknown"}
            </h3>
          </div>

          {connectionLost && <ConnectionLostNote since={lastGoodAt} />}

          {isLive && (
            <>
              <div className="flex items-center gap-4">
                <div>
                  <p className="text-xs text-gray-500 dark:text-gray-500 uppercase tracking-wide mb-0.5">Elapsed</p>
                  <p className="text-2xl font-mono font-semibold tabular-nums">
                    {fmtDuration(live.elapsed_seconds)}
                  </p>
                </div>
                {live.session_title && live.session_title !== "Unknown Session" && (
                  <div>
                    <p className="text-xs text-gray-500 dark:text-gray-500 uppercase tracking-wide mb-0.5">Session</p>
                    <p className="text-sm">{live.session_title}</p>
                  </div>
                )}
              </div>

              {laggingSpeakers.length > 0 && (
                <div className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 dark:border-amber-700/60 dark:bg-amber-900/20">
                  <p className="text-xs text-amber-800 dark:text-amber-300">
                    <span className="font-medium">Recording timeline is falling behind.</span>{" "}
                    {laggingSpeakers.map((s) => s.display_name).join(", ")}{" "}
                    {laggingSpeakers.length === 1 ? "has" : "have"} less audio on
                    the timeline than the session has been running. Every track
                    should stay level with the elapsed time — if this persists,
                    stop and report it before relying on the transcript.
                  </p>
                </div>
              )}

              {speakers.length > 0 && (
                <div>
                  <p className="text-xs text-gray-500 dark:text-gray-500 uppercase tracking-wide mb-2">
                    Speakers ({speakers.length})
                  </p>
                  <ul className="space-y-2">
                    {speakers.map((s, i) => (
                      <li key={s.user_id ?? i} className="flex items-center justify-between gap-3 rounded-lg bg-gray-200/40 px-3 py-2 dark:bg-gray-800/60">
                        <span className="text-sm">{s.display_name}</span>
                        <span className="text-xs font-mono text-gray-500 dark:text-gray-400">
                          {fmtDuration(s.seconds_captured)} captured
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {uncapturedMembers.length > 0 && (
                <div>
                  <p className="text-xs text-gray-500 dark:text-gray-500 uppercase tracking-wide mb-2">
                    Present, not captured yet ({uncapturedMembers.length})
                  </p>
                  <ul className="space-y-2">
                    {uncapturedMembers.map((m, i) => (
                      <li key={m.user_id ?? i} className="flex items-center justify-between gap-3 rounded-lg bg-gray-200/40 px-3 py-2 dark:bg-gray-800/60">
                        <span className="text-sm">{m.display_name}</span>
                        <span className="rounded-full bg-gray-200 px-2 py-0.5 text-xs text-gray-600 dark:bg-gray-800 dark:text-gray-400">
                          Waiting for audio
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {speakers.length === 0 && uncapturedMembers.length === 0 && (
                <p className="text-sm text-gray-500 dark:text-gray-600">
                  No audio captured yet — waiting for speakers.
                </p>
              )}

            </>
          )}

          {actionError && (
            <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
              {actionError}
            </p>
          )}

          <div className="space-y-2">
            {isLive && (
              <label className="flex items-center gap-2 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={endSessionOnStop}
                  onChange={(e) => setEndSessionOnStop(e.target.checked)}
                  className="rounded border-gray-600 bg-gray-800 text-amber-500 focus:ring-amber-500"
                />
                <span className="text-xs text-gray-400">End session when stopping recording</span>
              </label>
            )}
            <div className="flex gap-2 flex-wrap">
              {!isLive && (
                <button
                  onClick={handleStart}
                  disabled={!!actionBusy}
                  className="rounded-lg bg-red-700 px-3 py-1.5 text-xs font-medium hover:bg-red-600 disabled:opacity-50 transition"
                >
                  {actionBusy === "start" ? "Starting…" : "▶ Start Recording"}
                </button>
              )}
              {isLive && (
                <button
                  onClick={handleStop}
                  disabled={!!actionBusy}
                  className="rounded-lg bg-gray-700 px-3 py-1.5 text-xs font-medium hover:bg-gray-600 disabled:opacity-50 transition"
                >
                  {actionBusy === "stop" ? "Stopping…" : "⏹ Stop Recording"}
                </button>
              )}
            </div>
          </div>

          {!isLive && stateKnown && !audioStatus && (
            <p className="text-xs text-gray-500 dark:text-gray-600">
              Join a voice channel in Discord first, then click Start Recording.
            </p>
          )}
        </section>

        {/* ── Attendance roster ─────────────────────────────────────── */}
        {attendance.length > 0 && (
          <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-3">
            <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400">
              Attendance
              <span className="ml-2 text-xs text-gray-500 dark:text-gray-600 font-normal">
                {attendance.filter((a) => a.attended).length}/{attendance.length} confirmed
              </span>
            </h3>
            <ul className="space-y-2">
              {attendance.map((a) => (
                <li key={a.user_id} className="flex items-center justify-between">
                  <span className="text-sm text-gray-700 dark:text-gray-300">{a.display_name}</span>
                  <button
                    onClick={() => handleToggleAttendance(a.user_id, a.attended)}
                    disabled={attendanceBusy === a.user_id}
                    className={`flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium transition disabled:opacity-50 ${
                      a.attended
                        ? "bg-green-900/50 text-green-300 hover:bg-green-900"
                        : "bg-gray-200 dark:bg-gray-800 text-gray-500 hover:bg-gray-700 hover:text-gray-300"
                    }`}
                  >
                    {attendanceBusy === a.user_id ? "…" : a.attended ? "✓ Here" : "Absent"}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}

        {/* ── Processing status panel ───────────────────────────────── */}
        {(audioStatus || session.summary || session.transcript) && (
          <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400">
                Transcript &amp; Summary
              </h3>
              {statusMeta && (
                <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${statusMeta.cls}`}>
                  {statusMeta.label}
                </span>
              )}
            </div>

            {actionError && (
              <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
                {actionError}
              </p>
            )}

            {audioStatus === "failed" && session.audio_processing_error && (
              <p className="text-xs text-red-400 bg-red-900/20 rounded-lg px-3 py-2">
                Error: {session.audio_processing_error}
              </p>
            )}

            {audioStatus === "processing" && (
              <div className="space-y-1">
                <p className="text-sm text-gray-500 dark:text-gray-400">
                  Transcription and summarisation are running. This page will update automatically.
                </p>
                {/* `updated_at` is the closest thing the session carries to a
                    "processing started" stamp — the pipeline sets the status
                    and nothing else writes while it runs. An unrelated edit
                    would reset it, so this can under-report; it never
                    over-reports, which is the safe direction for a number a GM
                    reads as "should I retry yet?" (#381). */}
                <ElapsedTimer since={session.updated_at} hint={AUDIO_PIPELINE_HINT} />
              </div>
            )}

            {/* GM actions */}
            <div className="flex gap-2 flex-wrap">
              {audioStatus === "ready" && (
                <button
                  onClick={handleApprove}
                  disabled={actionBusy === "approve"}
                  className="rounded-lg bg-green-700 px-3 py-1.5 text-xs font-medium hover:bg-green-600 disabled:opacity-50 transition"
                >
                  {actionBusy === "approve" ? "Approving…" : "Approve transcript"}
                </button>
              )}
              {audioStatus === "failed" && (
                <button
                  onClick={handleRetry}
                  disabled={actionBusy === "retry"}
                  className="rounded-lg bg-yellow-700 px-3 py-1.5 text-xs font-medium hover:bg-yellow-600 disabled:opacity-50 transition"
                >
                  {actionBusy === "retry" ? "Queuing…" : "Retry processing"}
                </button>
              )}
            </div>

            {session.summary && (
              <div>
                <p className="text-xs text-gray-500 dark:text-gray-500 uppercase tracking-wide mb-2">
                  Session Summary
                </p>
                <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">
                  {session.summary}
                </p>
              </div>
            )}
          </section>
        )}
          </div>

          <div className="space-y-6 lg:sticky lg:top-6">
            <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-3">
              <h3 className="text-sm font-medium text-gray-600 dark:text-gray-400">Session Context</h3>
              <div className="space-y-2 text-sm text-gray-600 dark:text-gray-400">
                <p>
                  Recording state:
                  <span className="ml-2 font-medium text-gray-800 dark:text-gray-200">
                    {isLive
                      ? "Live in Discord"
                      : stateKnown
                        ? "Not currently recording"
                        : "Unknown — no answer from the server yet"}
                  </span>
                </p>
                <p>
                  Transcript status:
                  <span className="ml-2 font-medium text-gray-800 dark:text-gray-200">
                    {statusMeta?.label ?? "No audio uploaded yet"}
                  </span>
                </p>
                {!isLive && !audioStatus && (
                  <p className="rounded-lg bg-gray-100 px-3 py-2 text-xs dark:bg-gray-800">
                    Start recording after everyone is in the voice channel to capture speaker attribution more reliably.
                  </p>
                )}
              </div>
            </section>
          </div>
        </div>
      </main>
    </div>
  );
}
